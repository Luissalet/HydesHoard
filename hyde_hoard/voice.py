"""Connect Hyde's optional speech features to the local voice service."""

from asyncio import Event
from base64 import b64decode
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from struct import iter_unpack
from threading import RLock
from time import monotonic
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .avatar import AvatarSession, mouth_cues
from .cadence import Cadence
from .clients import local_url
from .conversation import AUDIO_POLICY, COPY, TurnTiming
from .errors import DomainError
from .dictation import hint, words
from .prosody import fingerprint
from .hoard_link.atomic import read_json, write_bytes_atomic, write_json_atomic
from .models import Language, StrictModel, Turn, VoiceProfileId

MAX_RECORDING_BYTES = 12 * 1024 * 1024
RECORDING_SUFFIXES = {
    "audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/wav": ".wav",
}
_JOB_TTL = 1800
_JOB_ID = re.compile(r"^[0-9a-f]{32}$")
_ACKNOWLEDGEMENT = {"es": "Un momento.", "en": "One moment."}
_AUDIBLE_RMS = 104  # About -50 dBFS in signed PCM16.
_STREAM_FIELDS = {
    "start": ("encoding", "sample_rate", "channels", "buffer_target_ms"),
    "audio": ("offset_frames", "frames", "data_base64"),
    "end": ("state", "truncated", "reason"),
}


class _ProfileUnavailable(Exception):
    """The voice service can no longer use this profile for the job."""


_FALLBACK_NOTICE = {
    "code": "voice_profile_fallback",
    "message": "Your voice is unavailable. This reply uses the default voice.",
    "message_es": "Tu voz no está disponible. Esta respuesta usa la voz por defecto.",
}
_INTERRUPTED_NOTICE = {
    "code": "voice_profile_interrupted",
    "message": "Your voice became unavailable. The default voice will be used next if needed.",
    "message_es": "Tu voz dejó de estar disponible. Si sigue así, el próximo turno usará la voz por defecto.",
}


class VoiceSettings(StrictModel):
    enabled: bool = False
    voice_profile: VoiceProfileId | Literal["own_voice"] = "default"
    acknowledge: bool = True
    dictation_pause_ms: Literal[0, 1200, 2400] = 0
    cadence: Cadence | None = None
    lip_sync: bool = False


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
    default_request: dict | None = None
    cancel_requested: bool = False
    avatar: AvatarSession | None = None
    lip_sync: bool = False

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
        self.studio_file: Path | None = None
        self.studio_speed: dict[str, float] = {}
        self.word_cues = {}
        self.use_vocabulary = False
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
        for file in (self.studio_file, self.imported_grant_file, self.grant_file):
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
        return {**settings.model_dump(), "profiles": ["default", grant.profile_id] if grant else ["default"],
                "cadence_playback": settings.cadence.playback() if settings.cadence else None}

    def save(self, settings: VoiceSettings) -> dict:
        with self._lock:
            current = self.settings()
            if (settings.voice_profile != "own_voice" and settings.voice_profile not in current["profiles"]
                    and settings.voice_profile != current["voice_profile"]):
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
                if self.studio_file:
                    self.studio_file.unlink(missing_ok=True)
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
        supports_lips = False
        try:
            response = self._request("GET", "/api/voice/status", timeout=1)
            response.raise_for_status()
            status = response.json()
            reported = status["state"]
            supports_lips = status.get("lip_sync") is True
            if reported in ("ready", "cold", "loading", "busy", "paused", "disabled", "error", "no_hub",
                            "closed", "stopping"):
                state = reported
        except (DomainError, httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
        return {**settings, "available": state in ("ready", "cold", "loading", "busy"), "state": state,
                "lip_sync_available": supports_lips}

    def queue(self, turn: Turn, reply: dict, channel: str, *, timing=None, disclosed=False) -> dict:
        text = reply.get("display_text")
        if text is None:
            text = reply["text"]
            # Older replies can carry evidence labels inline at the ends of quote paragraphs.
            for reference in reply.get("evidence", ()):
                reference_id = reference.get("claim_id") or reference.get("card_id")
                source_id = reference.get("source_id")
                if reference_id and source_id:
                    label = f" [{reference_id} · {source_id}]"
                    text = re.sub(re.escape(label) + r"(?=\n\n|\Z)", "", text, count=1)
        if disclosed:
            text = text.removeprefix(COPY[turn.lang]["double"] + "\n\n")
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
        if profile != "default" and turn.audience == "third_party" and (
            AUDIO_POLICY["watermark_required"] or AUDIO_POLICY["metadata_required"]
        ):
            return {"state": "blocked", "reason": "voice_profile_third_party_blocked"}
        grant = self._grant() if profile != "default" else None
        if grant and profile not in ("own_voice", grant.profile_id):
            grant = None
        fallback = profile != "default" and grant is None
        original = grant
        if (grant and self.word_cues and not lead and profile == "own_voice"
                and turn.audience == "owner" and channel == "browser"):
            base = fingerprint(grant)
            for word in words(text.casefold()):
                preferred = self.word_cues.get((turn.lang, word, base))
                if preferred:
                    grant = preferred
                    break

        body = {"version": "cyrano.voice/v0", "text": text, "voice": "default",
                "lang": "es-ES" if turn.lang == "es" else "en", "wait": False}
        lips = settings["lip_sync"] and not lead and turn.audience == "owner"
        if lips and self.status()["lip_sync_available"]:
            body["lip_sync"] = True
        if settings["cadence"] and not lead:
            cadence = Cadence.model_validate(settings["cadence"])
            body["speed"] = settings["cadence_playback"]["speed"]
            disclosure = COPY[turn.lang]["double"] + "\n\n"
            prefix = disclosure if turn.audience == "third_party" and text.startswith(disclosure) else ""
            body["text"] = prefix + cadence.spoken_text(text[len(prefix):])
        elif grant and not lead and turn.audience == "owner" and turn.lang in self.studio_speed:
            body["speed"] = self.studio_speed[turn.lang]
        try:
            if grant:
                response = self._request("POST", "/api/voice/speak",
                                         json={**body, "profile": grant.model_dump(), "conversation_id": turn_id})
                if grant is not original and self._profile_denied(response):
                    grant = original
                    response = self._request("POST", "/api/voice/speak",
                                             json={**body, "profile": grant.model_dump(), "conversation_id": turn_id})
                if self._profile_denied(response):
                    grant = None
                    fallback = True
            if grant is None:
                response = self._request("POST", "/api/voice/speak", json=body)
            upstream_id, state = self._accepted_job(response)
        except (DomainError, httpx.HTTPError, ValueError, TypeError, KeyError):
            return {"state": "unavailable", "reason": "voice_unavailable"}

        job_id = uuid4().hex
        now = monotonic()
        with self._lock:
            self._jobs = {key: job for key, job in self._jobs.items() if job.expires > now}
            self._jobs[job_id] = VoiceJob(upstream_id, grant, channel, now + _JOB_TTL, timing, lead,
                                          default_request=body if grant else None, lip_sync=body.get("lip_sync", False))
        receipt = {"state": state, "job_id": job_id, "stream_url": f"/api/voice/jobs/{job_id}/stream",
                   "cancel_url": f"/api/voice/jobs/{job_id}", "undo_token": job_id}
        if lips:
            receipt["lip_sync"] = body.get("lip_sync", False)
        if fallback:
            receipt["warning"] = _FALLBACK_NOTICE
        return receipt

    @staticmethod
    def _accepted_job(response: httpx.Response) -> tuple[str, str]:
        response.raise_for_status()
        data = response.json()
        upstream_id, state = data["job_id"], data["state"]
        if not _JOB_ID.fullmatch(upstream_id) or state not in ("queued", "running", "succeeded"):
            raise ValueError("invalid or failed voice job")
        return upstream_id, state

    @staticmethod
    def _profile_denied(response: httpx.Response, *, streaming: bool = False) -> bool:
        if response.status_code == 403:
            code = "profile_forbidden"
        elif streaming and response.status_code == 404:
            code = "voice_job_missing"
        else:
            return False
        try:
            return response.json()["detail"]["code"] == code
        except (ValueError, KeyError, TypeError):
            return False

    def job(self, job_id: str, channel: str) -> VoiceJob:
        with self._lock:
            job = self._jobs.get(job_id)
        if not job or job.channel != channel or job.expires <= monotonic():
            raise DomainError("voice_job_missing", 404)
        return job

    def cancel(self, job_id: str, channel: str) -> dict:
        job = self.job(job_id, channel)
        with self._lock:
            job.cancel_requested = True
            path, headers = job.path, job.grant.headers() if job.grant else {}
        response = self._request("DELETE", path, headers=headers)
        if response.status_code == 409:
            return {"state": "finished"}
        if response.status_code == 404:
            raise DomainError("voice_job_missing", 404)
        if not response.is_success:
            raise DomainError("voice_unavailable", 503)
        return {"state": "cancel_requested"}

    async def _voice_events(self, client, job: VoiceJob):
        with self._lock:
            path, grant = job.path, job.grant
        async with client.stream("GET", self.base_url + path + "/stream",
                                 headers=grant.headers() if grant else {}) as response:
            if grant and response.status_code in (403, 404):
                await response.aread()
                if self._profile_denied(response, streaming=True):
                    raise _ProfileUnavailable
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                event = json.loads(line)
                if (grant and not job.cancel_requested and event.get("type") == "end"
                        and event.get("state") == "cancelled"):
                    raise _ProfileUnavailable
                yield event

    async def _fallback(self, client, job: VoiceJob) -> bool:
        with self._lock:
            body = job.default_request
            if job.cancel_requested or body is None:
                return False
            job.default_request = None

        response = await client.post(self.base_url + "/api/voice/speak", json=body, timeout=3)
        upstream_id, _ = self._accepted_job(response)
        with self._lock:
            if not job.cancel_requested:
                job.upstream_id, job.grant = upstream_id, None
                return True
        await client.delete(self.base_url + f"/api/voice/jobs/{upstream_id}", timeout=3)
        return False

    async def stream(self, job: VoiceJob) -> AsyncIterator[bytes]:
        heard = False
        sent_audio = False
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(130, connect=3), trust_env=False,
                                         transport=self.transport) as client:
                while not job.cancel_requested:
                    pending_start = None
                    try:
                        async with aclosing(self._voice_events(client, job)) as events:
                            async for event in events:
                                kind = event["type"]
                                if kind not in _STREAM_FIELDS:
                                    continue
                                forwarded = {"type": kind, **{key: event[key] for key in _STREAM_FIELDS[kind]
                                                             if key in event}}
                                if kind == "start" and job.grant:
                                    # The fallback can have a different format. Send only the start that precedes its audio.
                                    pending_start = forwarded
                                    continue
                                if kind == "audio":
                                    if job.lip_sync:
                                        forwarded["visemes"] = mouth_cues(event)
                                        if event.get("lip_sync_error"):
                                            forwarded["lip_sync_error"] = "alignment_unavailable"
                                    if pending_start:
                                        yield _json_line(pending_start)
                                        pending_start = None
                                    sent_audio = True
                                    if not heard:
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
                        break
                    except _ProfileUnavailable:
                        if job.cancel_requested:
                            break
                        if sent_audio:
                            yield _json_line({"type": "end", "state": "error", "reason": _INTERRUPTED_NOTICE["code"],
                                              "warning": _INTERRUPTED_NOTICE})
                            return
                        if not await self._fallback(client, job):
                            break
                        yield _json_line({"type": "warning", "warning": _FALLBACK_NOTICE})
        except (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError):
            pass
        finally:
            job.ended.set()
        yield _json_line({"type": "end", "state": "error", "reason": "voice_unavailable"})

    def transcribe(self, recording: bytes, mime: str, lang: Language, *, prompt: str | None = None) -> str:
        if prompt is None and self.use_vocabulary:
            try:
                prompt = hint(self)
            except DomainError:
                prompt = ""  # The vocabulary service is optional for ordinary dictation.
        try:
            response = self._request(
                "POST", "/v1/audio/transcriptions", timeout=52,
                files={"file": ("recording" + RECORDING_SUFFIXES[mime], recording, mime)},
                data={"model": "whisper-1", "language": lang, **({"prompt": prompt} if prompt else {})},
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
