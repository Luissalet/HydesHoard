"""Connect Hyde's optional speech features to the local voice service."""

from asyncio import Event
from base64 import b64decode
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from struct import iter_unpack
from threading import RLock
from time import monotonic
from uuid import uuid4

import httpx
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .clients import local_url
from .conversation import AUDIO_POLICY, COPY, TurnTiming
from .errors import DomainError
from .hoard_link.atomic import read_json, write_bytes_atomic, write_json_atomic
from .models import Language, StrictModel, Turn, VoiceProfileId

MAX_RECORDING_BYTES = 12 * 1024 * 1024
RECORDING_SUFFIXES = {
    "audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/wav": ".wav",
}
_JOB_TTL = 1800
_JOB_ID = re.compile(r"^[0-9a-f]{32}$")
_SPOKEN_IDS = re.compile(r"\b(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{32})\b", re.I)
_BRACKETS = str.maketrans("", "", "[]［］")
_ACKNOWLEDGEMENT = {"es": "Un momento.", "en": "One moment."}
_AUDIBLE_RMS = 104  # About -50 dBFS in signed PCM16.
_STREAM_FIELDS = {
    "start": ("encoding", "sample_rate", "channels", "buffer_target_ms"),
    "audio": ("offset_frames", "frames", "data_base64"),
    "end": ("state", "truncated", "reason"),
}


class VoiceSettings(StrictModel):
    enabled: bool = False
    voice_profile: VoiceProfileId = "default"
    acknowledge: bool = True


class VoiceGrant(StrictModel):
    profile_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    app_id: str = Field(pattern=r"^hyde$")
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)

    def headers(self) -> dict:
        return {"X-Voice-App": self.app_id, "X-Voice-Key": self.key}


@dataclass
class VoiceJob:
    upstream_id: str
    grant: VoiceGrant | None
    channel: str
    expires: float
    timing: TurnTiming | None
    lead: bool
    ended: Event = field(default_factory=Event)
    delivered: bool = False

    @property
    def path(self) -> str:
        return f"/api/voice/jobs/{self.upstream_id}"


def _json_line(data: dict) -> bytes:
    return (json.dumps(data, separators=(",", ":")) + "\n").encode("utf-8")


class Voice:
    def __init__(self, settings_file: Path, base_url: str | None = None, *,
                 grant_file: Path | None = None, transport: httpx.MockTransport | None = None):
        self.settings_file = settings_file
        self.imported_grant_file = settings_file.with_name("voice-profile-grant.json")
        self.grant_file = grant_file
        self.transport = transport
        self._lock = RLock()
        self._jobs: dict[str, VoiceJob] = {}
        try:
            self.base_url = local_url(base_url) if base_url else None
        except ValueError:
            self.base_url = None

    @classmethod
    def from_env(cls, data_dir: Path):
        grant = os.environ.get("HYDE_VOICE_PROFILE_GRANT_FILE")
        return cls(data_dir / "voice-settings.json", os.environ.get("CYRANO_URL", "http://127.0.0.1:5253"),
                   grant_file=Path(grant) if grant else None)

    def _grant(self) -> VoiceGrant | None:
        for file in (self.imported_grant_file, self.grant_file):
            if file is None:
                continue
            try:
                return VoiceGrant.model_validate(read_json(file))
            except ValidationError:
                pass
        return None

    def settings(self) -> dict:
        try:
            settings = VoiceSettings.model_validate(read_json(self.settings_file, {}))
        except ValidationError:
            settings = VoiceSettings()
        grant = self._grant()
        return {**settings.model_dump(), "profiles": ["default", grant.profile_id] if grant else ["default"]}

    def save(self, settings: VoiceSettings) -> dict:
        with self._lock:
            current = self.settings()
            if settings.voice_profile not in current["profiles"] and settings.voice_profile != current["voice_profile"]:
                raise DomainError("voice_profile_unavailable", 422)
            try:
                values = settings.model_dump(exclude_unset=True)
                write_json_atomic(self.settings_file, {**{key: current[key] for key in VoiceSettings.model_fields},
                                                       **values})
            except OSError:
                raise DomainError("voice_settings_failed", 503) from None
            return self.settings()

    def import_grant(self, grant: VoiceGrant) -> dict:
        with self._lock:
            try:
                write_bytes_atomic(self.imported_grant_file, grant.model_dump_json().encode("utf-8") + b"\n", mode=0o600)
            except OSError:
                raise DomainError("voice_settings_failed", 503) from None
            return self.settings()

    def _request(self, method: str, path: str, *, timeout: float = 3, **kwargs) -> httpx.Response:
        if not self.base_url:
            raise DomainError("voice_unavailable", 503)
        try:
            with httpx.Client(timeout=timeout, trust_env=False, transport=self.transport) as client:
                return client.request(method, self.base_url + path, **kwargs)
        except httpx.HTTPError:
            raise DomainError("voice_unavailable", 503) from None

    def status(self) -> dict:
        settings = self.settings()
        state = "unavailable"
        try:
            response = self._request("GET", "/api/voice/status", timeout=1)
            response.raise_for_status()
            reported = response.json()["state"]
            if reported in ("ready", "cold", "loading", "busy", "paused", "disabled", "error", "no_hub",
                            "closed", "stopping"):
                state = reported
        except (DomainError, httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
        return {**settings, "available": state in ("ready", "cold", "loading", "busy")
                and settings["voice_profile"] in settings["profiles"], "state": state}

    def queue(self, turn: Turn, reply: dict, channel: str, *, timing=None, disclosed=False) -> dict:
        text = reply.get("display_text", reply["text"])
        if disclosed:
            text = text.removeprefix(COPY[turn.lang]["double"] + "\n\n")
        # Evidence labels and presentation delimiters have no spoken form.
        text = _SPOKEN_IDS.sub("", text.translate(_BRACKETS))
        return self._queue(turn, channel, text, reply["id"], timing)

    def queue_lead(self, turn: Turn, channel: str, kind: str, timing: TurnTiming) -> dict:
        if kind == "acknowledgement" and not self.settings()["acknowledge"]:
            return {}
        text = COPY[turn.lang]["double"] if kind == "disclosure" else _ACKNOWLEDGEMENT[turn.lang]
        return self._queue(turn, channel, text, uuid4().hex, timing, lead=True)

    def _queue(self, turn: Turn, channel: str, text: str, turn_id: str,
               timing: TurnTiming | None, *, lead=False) -> dict:
        settings = self.settings()
        if not settings["enabled"]:
            return {"state": "skipped", "reason": "voice_disabled"}
        profile = turn.voice_profile or settings["voice_profile"]
        grant = None
        if profile != "default":
            if turn.audience == "third_party" and (
                AUDIO_POLICY["watermark_required"] or AUDIO_POLICY["metadata_required"]
            ):
                return {"state": "blocked", "reason": "voice_profile_third_party_blocked"}
            grant = self._grant()
            if not grant or grant.profile_id != profile:
                return {"state": "unavailable", "reason": "voice_profile_unavailable"}

        body = {"version": "cyrano.voice/v0", "text": text, "voice": "default",
                "lang": "es-ES" if turn.lang == "es" else "en", "wait": False}
        if grant:
            body.update(profile=grant.model_dump(), conversation_id=turn_id)
        try:
            response = self._request("POST", "/api/voice/speak", json=body)
            response.raise_for_status()
            data = response.json()
            upstream_id, state = data["job_id"], data["state"]
            if not _JOB_ID.fullmatch(upstream_id) or state not in ("queued", "running", "succeeded"):
                raise ValueError("invalid or failed voice job")
        except (DomainError, httpx.HTTPError, ValueError, TypeError, KeyError):
            return {"state": "unavailable", "reason": "voice_unavailable"}

        job_id = uuid4().hex
        now = monotonic()
        with self._lock:
            self._jobs = {key: job for key, job in self._jobs.items() if job.expires > now}
            self._jobs[job_id] = VoiceJob(upstream_id, grant, channel, now + _JOB_TTL, timing, lead)
        return {"state": state, "job_id": job_id, "stream_url": f"/api/voice/jobs/{job_id}/stream",
                "cancel_url": f"/api/voice/jobs/{job_id}", "undo_token": job_id}

    def job(self, job_id: str, channel: str) -> VoiceJob:
        with self._lock:
            job = self._jobs.get(job_id)
        if not job or job.channel != channel or job.expires <= monotonic():
            raise DomainError("voice_job_missing", 404)
        return job

    def cancel(self, job_id: str, channel: str) -> dict:
        job = self.job(job_id, channel)
        response = self._request("DELETE", job.path, headers=job.grant.headers() if job.grant else {})
        if response.status_code == 409:
            return {"state": "finished"}
        if response.status_code == 404:
            raise DomainError("voice_job_missing", 404)
        if not response.is_success:
            raise DomainError("voice_unavailable", 503)
        return {"state": "cancel_requested"}

    async def stream(self, job: VoiceJob) -> AsyncIterator[bytes]:
        heard = False
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(130, connect=3), trust_env=False,
                                         transport=self.transport) as client:
                async with client.stream("GET", self.base_url + job.path + "/stream",
                                         headers=job.grant.headers() if job.grant else {}) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        event = json.loads(line)
                        kind = event["type"]
                        if kind in _STREAM_FIELDS:
                            forwarded = {"type": kind, **{key: event[key] for key in _STREAM_FIELDS[kind]
                                                         if key in event}}
                            if kind == "audio" and not heard:
                                pcm = b64decode(event["data_base64"])
                                heard = bool(pcm) and len(pcm) % 2 == 0 and sum(n * n for (n,) in iter_unpack("<h", pcm)) >= (
                                    len(pcm) // 2 * _AUDIBLE_RMS ** 2
                                )
                                if heard and job.timing:
                                    forwarded["timings_ms"] = await run_in_threadpool(job.timing.heard, lead=job.lead)
                            if kind == "end":
                                job.delivered = heard and event.get("state") == "succeeded" and not event.get("truncated")
                            yield _json_line(forwarded)
                            if kind == "end":
                                return
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
        finally:
            job.ended.set()
        yield _json_line({"type": "end", "state": "error", "reason": "voice_unavailable"})

    def transcribe(self, recording: bytes, mime: str, lang: Language) -> str:
        try:
            response = self._request(
                "POST", "/v1/audio/transcriptions", timeout=52,
                files={"file": ("recording" + RECORDING_SUFFIXES[mime], recording, mime)},
                data={"model": "whisper-1", "language": lang},
            )
        except DomainError:
            raise DomainError("transcription_unavailable", 503) from None
        if response.status_code == 503:
            raise DomainError("transcription_retry", 503)
        if response.status_code in (401, 403, 404, 429) or response.status_code >= 500:
            raise DomainError("transcription_unavailable", 503)
        try:
            response.raise_for_status()
            text = response.json()["text"].strip()
        except (httpx.HTTPError, AttributeError, ValueError, TypeError, KeyError):
            raise DomainError("invalid_recording", 422) from None
        if not text:
            raise DomainError("no_speech", 422)
        return text
