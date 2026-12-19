"""One owner-requested preview. Reuse the warm worker, never store the rendered pair."""

import asyncio
from base64 import b64encode
from io import BytesIO
import json
from threading import Lock
from uuid import uuid4
import wave

from fastapi.concurrency import run_in_threadpool

from .errors import DomainError

RATE = 24000
LIMIT = RATE * 3
SLOT = Lock()


def source(studio, key):
    with studio.lock:
        row = studio.get(key)
        engine = studio.learning.renderer
        if not engine or row["mode"] == "face" or not studio.learning.active.get("motion"):
            raise DomainError("studio_motion", 409)
        link = engine.link()
        if not link or engine.engine != engine.primary or engine.name() != "avatar_ditto":
            raise DomainError("studio_engine", 409)
        try:
            with wave.open(str(studio.path(key, ".wav")), "rb") as audio:
                if audio.getparams()[:3] != (1, 2, RATE):
                    raise ValueError
                pcm = audio.readframes(LIMIT)
                if len(pcm) < RATE:
                    raise ValueError
        except (OSError, EOFError, wave.Error, ValueError):
            raise DomainError("studio_media", 422) from None
        return link, studio.learning.active["motion"]["id"], pcm


def encode(data):
    return b64encode(data).decode("ascii")


async def events(pcm):
    yield json.dumps(dict(type="start", sample_rate=RATE, channels=1, encoding="pcm_s16le"))
    for offset in range(0, len(pcm), 9600):
        chunk = pcm[offset:offset+9600]
        yield json.dumps(dict(type="audio", offset_frames=offset//2, frames=len(chunk)//2, data_base64=encode(chunk)))
    yield json.dumps(dict(type="end", state="succeeded"))


async def render(link, pcm, mode, request):
    session = link.session(uuid4().hex)
    session.comparison = mode
    frames = []
    try:
        async for _ in session.tap(events(pcm)):
            pass
        async for packet in session.frames():
            if await request.is_disconnected():
                break
            event = json.loads(packet)
            if event["type"] == "start" and event.get("format") != "jpeg":
                break
            if event["type"] == "frame":
                if len(frames) >= 80:
                    break
                frames.append([event["sample"], event["data_base64"]])
            if event["type"] == "end" and event["state"] == "complete" and frames:
                await session.sender
                return frames
        raise DomainError("studio_compare", 409)
    finally:
        session.stop()


async def compare(studio, key, request):
    if not SLOT.acquire(False):
        raise DomainError("studio_compare", 409)
    try:
        link, revision, pcm = await run_in_threadpool(source, studio, key)
        wav = BytesIO()
        with wave.open(wav, "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            file.writeframes(pcm)
        result = dict(rate=RATE, audio=encode(wav.getvalue()))
        for mode in ("base", "personal"):
            if await request.is_disconnected():
                raise DomainError("studio_compare", 409)
            result[mode] = await asyncio.wait_for(render(link, pcm, mode, request), 60)
            current, active, original = await run_in_threadpool(source, studio, key)
            if current.url != link.url or active != revision or original != pcm:
                raise DomainError("studio_motion", 409)
        return result
    except TimeoutError:
        raise DomainError("studio_compare", 504) from None
    finally:
        SLOT.release()
