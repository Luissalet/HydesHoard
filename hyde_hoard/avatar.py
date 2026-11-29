"""Mirror scheduled speech input to an optional local avatar worker."""

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import httpx

from .clients import local_url

_ROUTE = re.compile(r"/(?:api/avatar|api/apps/[a-z0-9_-]{1,64}/stream/avatar)")
_JOB_ID = re.compile(r"[0-9a-f]{32}")
_MAX_FRAME_LINE = 40 * 1024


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


class AvatarSession:
    def __init__(self, link: AvatarLink, playback_id: str):
        self.link = link
        self.playback_id = playback_id
        self.remote_id = None
        self.ready = asyncio.Event()
        self.events: asyncio.Queue = asyncio.Queue(16)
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
        elif self.remote_id is not None:
            asyncio.create_task(self._cancel_remote())

    async def _cancel_remote(self) -> None:
        if self.remote_id is not None:
            with suppress(OSError, ValueError, httpx.HTTPError):
                async with self.link.client() as client:
                    await client.delete(f"jobs/{self.remote_id}", timeout=1)

    async def _send(self) -> None:
        done = False
        try:
            async with self.link.client() as client:
                start = await self.events.get()
                if start["type"] != "start" or start["encoding"] != "pcm_s16le" or start["channels"] != 1:
                    return
                created = await client.post("jobs", json={
                    "avatar_id": "demo", "playback_id": self.playback_id, "sample_rate": start["sample_rate"],
                })
                job_id = created.raise_for_status().json()["job_id"]
                if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
                    return
                self.remote_id = job_id
                self.ready.set()
                sequence = 0
                while True:
                    event = await self.events.get()
                    if event["type"] == "end":
                        if event["state"] == "succeeded" and not event.get("truncated"):
                            (await client.post(f"jobs/{job_id}/input-end", json={})).raise_for_status()
                            done = True
                        return
                    if event["type"] != "audio":
                        return
                    result = await client.post(f"jobs/{job_id}/chunks", json={
                        "sequence": sequence, "offset_samples": event["offset_frames"],
                        "samples": event["frames"], "data_base64": event["data_base64"],
                    })
                    result.raise_for_status()
                    sequence += 1
        except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
        finally:
            if not done:
                self.stopped = True
            self.ready.set()
            if not done:
                await self._cancel_remote()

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
            if self.remote_id is not None and not self.stopped:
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
