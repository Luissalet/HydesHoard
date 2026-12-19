"""Mirror scheduled speech input to an optional local avatar worker."""

import asyncio
from base64 import b64decode
from contextlib import suppress
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from .clients import local_url

_ROUTE = re.compile(r"/(?:api/avatar|api/apps/[a-z0-9_-]{1,64}/stream/avatar)")
_MAX_FRAME_LINE = 40 * 1024
_MAX_EVENTS = 4096 + 2  # start, the worker's block limit, end
_ENGINE_EVENTS = ("start", "audio", "end")
_MOUTH_SHAPES = frozenset(("rest", "MBP", "FV", "A", "E", "I", "O", "U", "L", "S", "T", "K"))


def mouth_cues(event: dict) -> list:
    """Keep only ordered changes in this PCM block. Invalid cues never interrupt speech."""
    cues = event.get("visemes")
    offset, frames = event.get("offset_frames"), event.get("frames")
    if not isinstance(cues, list) or len(cues) > 128 or type(offset) is not int or type(frames) is not int:
        return []
    checked = []
    previous = offset - 1
    for cue in cues:
        if not isinstance(cue, dict):
            return []
        frame, shape = cue.get("frame"), cue.get("shape")
        if (type(frame) is not int or not previous < frame < offset + frames
                or not isinstance(shape, str) or shape not in _MOUTH_SHAPES):
            return []
        checked.append({"frame": frame, "shape": shape})
        previous = frame
    return checked


FRAME_SIDE = 512
_MAX_IDLE_FRAMES = 150
_BASE64 = re.compile(r"[A-Za-z0-9+/]+=*")
_MAX_IMAGE_BYTES = 24 * 1024  # the worker's frame limit
_SIGNATURES = {"png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff"}
# The worker takes replies up to 120 s and answers the end of input when the last frame is drawn.
INPUT_END_TIMEOUT = httpx.Timeout(2, read=180)


class AvatarLink:
    def __init__(self, url: str, token_file: Path, *, transport=None):
        parsed = urlsplit(url)
        if parsed.query or parsed.fragment or not _ROUTE.fullmatch(parsed.path):
            raise ValueError("Invalid avatar route.")
        self.url = local_url(f"{parsed.scheme}://{parsed.netloc}") + parsed.path
        self.token_file = token_file
        self.transport = transport

    @classmethod
    def from_env(cls, app_token_file: Path):
        if os.environ.get("HYDE_AVATAR_ENABLED") != "1":
            return None
        url = os.environ.get("HYDE_AVATAR_URL", "").rstrip("/")
        token = Path(os.environ.get("HYDE_AVATAR_TOKEN_FILE") or app_token_file)
        try:
            return cls(url, token)
        except ValueError:
            return None

    def client(self) -> httpx.AsyncClient:
        token = self.token_file.read_text(encoding="utf-8-sig").strip()
        if not token or not token.isascii():
            raise ValueError("Invalid avatar credential.")
        return httpx.AsyncClient(base_url=self.url, headers={"Authorization": f"Bearer {token}"},
                                 timeout=httpx.Timeout(2, read=12), trust_env=False, transport=self.transport)

    def session(self, playback_id: str):
        return AvatarSession(self, playback_id)

    async def idle(self) -> dict | None:
        """The engine's resting loop (the avatar blinking and breathing), checked before it reaches the page."""
        try:
            async with self.client() as client:
                response = await client.get("idle", timeout=httpx.Timeout(2, read=10))
                if response.status_code != 200:
                    return None
                data = response.json()
        except (OSError, ValueError, httpx.HTTPError):
            return None
        if not isinstance(data, dict) or data.get("format") not in ("jpeg", "png"):
            return None
        frames, frame_ms = data.get("frames"), data.get("frame_ms")
        if (type(frame_ms) is not int or not 40 <= frame_ms <= 200 or not isinstance(frames, list)
                or not 1 <= len(frames) <= _MAX_IDLE_FRAMES):
            return None
        signature = _SIGNATURES[data["format"]]
        for item in frames:  # the same checks the worker applies to every frame, after decoding
            if not isinstance(item, str) or not 0 < len(item) <= _MAX_FRAME_LINE or not _BASE64.fullmatch(item):
                return None
            try:
                image = b64decode(item, validate=True)
            except (ValueError, TypeError):
                return None
            if not 0 < len(image) <= _MAX_IMAGE_BYTES or not image.startswith(signature):
                return None
        return {"format": data["format"], "frame_ms": frame_ms, "frames": frames}


class AvatarSession:
    def __init__(self, link: AvatarLink, playback_id: str):
        self.link = link
        self.playback_id = playback_id
        self.comparison = None
        self.remote_id = uuid4().hex
        self.create_started = False
        self.created = False
        self.canceller: asyncio.Task | None = None
        self.ready = asyncio.Event()
        # The voice service sends audio about four times faster than it plays (measured), so a whole reply can
        # queue up while the engine still takes the first blocks: room for every block the worker accepts.
        self.events: asyncio.Queue = asyncio.Queue(_MAX_EVENTS)
        self.sender: asyncio.Task | None = None
        self.stopped = False
        self.reading = False

    def stop(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        self.ready.set()
        if self.sender is not None and not self.sender.done():
            self.sender.cancel()
        self._drop_queued()
        self._cancel_if_started()

    def _drop_queued(self) -> None:
        """A stopped picture keeps none of the voice blocks it was given (they can add up to a whole reply)."""
        while True:
            try:
                self.events.get_nowait()
            except asyncio.QueueEmpty:
                return

    def _cancel_if_started(self) -> None:
        if self.create_started and self.canceller is None:
            self.canceller = asyncio.create_task(self._cancel_remote())

    async def _cancel_remote(self) -> None:
        with suppress(OSError, ValueError, httpx.HTTPError):
            async with self.link.client() as client:
                await client.delete(f"jobs/{self.remote_id}", timeout=1)

    async def _send(self) -> None:
        done = False
        try:
            async with self.link.client() as client:
                start = await self.events.get()
                while start["type"] == "warning":  # a notice before the voice (for example, a fallback voice)
                    start = await self.events.get()
                if start["type"] != "start" or start["encoding"] != "pcm_s16le" or start["channels"] != 1:
                    return
                self.create_started = True
                job_id = self.remote_id
                created = await client.post("jobs", json={
                    **({"comparison": self.comparison} if self.comparison else {}),
                    "job_id": job_id,
                    "avatar_id": "demo", "playback_id": self.playback_id, "sample_rate": start["sample_rate"],
                    # Square frames at the engine's working size: the panel shows the whole face, not a crop.
                    "width": FRAME_SIDE, "height": FRAME_SIDE,
                })
                receipt = created.raise_for_status().json()
                if receipt["job_id"] != job_id or receipt["state"] != "open":
                    return
                self.created = True
                self.ready.set()
                sequence = 0
                while True:
                    event = await self.events.get()
                    if event["type"] == "end":
                        if event["state"] == "succeeded" and not event.get("truncated"):
                            # the worker answers once the last frame is drawn, which may be long after the voice
                            (await client.post(f"jobs/{job_id}/input-end", json={},
                                               timeout=INPUT_END_TIMEOUT)).raise_for_status()
                            done = True
                        return
                    if event["type"] == "warning":
                        continue  # notices travel with the voice; the picture keeps going
                    if event["type"] != "audio":
                        return
                    chunk = {
                        "sequence": sequence, "offset_samples": event["offset_frames"],
                        "samples": event["frames"], "data_base64": event["data_base64"],
                    }
                    cues = mouth_cues(event)
                    if cues:
                        chunk["marks"] = [{"sample": cue["frame"], "label": cue["shape"]} for cue in cues]
                    result = await client.post(f"jobs/{job_id}/chunks", json=chunk)
                    result.raise_for_status()
                    sequence += 1
        except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
        finally:
            if not done:
                self.stopped = True
                self._drop_queued()
            self.ready.set()
            if not done:
                self._cancel_if_started()

    async def tap(self, records):
        if self.sender is not None or self.stopped:
            async for record in records:
                yield record
            return
        self.sender = asyncio.create_task(self._send())
        ended = False
        try:
            async for record in records:
                if not self.stopped:
                    try:
                        event = json.loads(record)
                        # Notices travel with the voice only: the engine needs start, audio and end, so the
                        # queue holds exactly what the worker accepts and no notice can fill it.
                        if event["type"] in _ENGINE_EVENTS:
                            self.events.put_nowait(event)
                        ended = event["type"] == "end"
                    except (asyncio.QueueFull, ValueError, KeyError, TypeError):
                        self.stop()
                yield record
        finally:
            if not ended:
                self.stop()

    async def frames(self):
        ended = False
        try:
            await asyncio.wait_for(self.ready.wait(), 6)
            if self.created and not self.stopped:
                async with self.link.client() as client:
                    async with client.stream("GET", f"jobs/{self.remote_id}/frames") as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if self.stopped or len(line) > _MAX_FRAME_LINE:
                                break
                            event = json.loads(line)
                            if event.get("playback_id") != self.playback_id:
                                break
                            yield (line + "\n").encode()
                            ended = event.get("type") == "end"
                            if ended:
                                return
        except (TimeoutError, OSError, httpx.HTTPError, ValueError, AttributeError):
            pass
        finally:
            self.reading = False
            if not ended:
                self.stop()
        yield (json.dumps({"type": "end", "state": "unavailable", "playback_id": self.playback_id}) + "\n").encode()
