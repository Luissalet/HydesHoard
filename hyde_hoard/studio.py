"""Owner-only recordings and reversible references. No capture is initiated by the server."""

import base64
from array import array
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
from threading import RLock, Semaphore
from typing import Literal
from urllib.parse import unquote
from uuid import uuid4
import wave

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import Field, ValidationError

from .avatar_engine import AvatarEngine
from . import dictation, motion_preview, prosody
from .errors import DomainError
from .interview_sources import InterviewSources
from .learning import Learning, describe
from .hoard_link.atomic import read_json, write_bytes_atomic
from .models import StrictModel, Language
from .personal_interview import PersonalInterview, Topic
from .rehearsal import FollowUp, Guide, MOODS, Mood, Mode, suggest
from .voice import Voice, VoiceGrant, VoiceSettings

ID = re.compile("[a-f0-9]{32}")
MAX_CAPTURE = 20 * 1024 * 1024
MEDIA_SLOT = Semaphore(1)
TEST_TEXT = {"es": "Hola, hoy tenemos tiempo para hablar. ¿Qué te apetece hacer?",
             "en": "Hi, we have time to talk today. What would you like to do?"}


class Take(StrictModel):
    id: str = Field(pattern="^[a-f0-9]{32}$")


class Choose(StrictModel):
    channel: Literal["voice", "portrait", "motion"]
    id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    at: float | None = Field(default=None, ge=0, le=25)


class Adapt(StrictModel):
    enabled: bool


class Include(Take):
    enabled: bool


class Gesture(Take):
    enabled: bool


class Correction(Take):
    reference: str = Field(min_length=1, max_length=1000)


class Vocabulary(Take):
    terms: list[str] = Field(min_length=1, max_length=128)


class Cue(StrictModel):
    text: str = Field(min_length=1, max_length=260)
    lang: Language = "es"


class VoiceTest(Take):
    own_voice: Literal[True]
    transcript: str = Field(min_length=1, max_length=1000)
    practice: bool = False


class Proposal(Take):
    verbatim: Literal[True]
    topic: Topic
    text: str = Field(min_length=1, max_length=1000)


def private(path: Path, value) -> None:
    data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
    write_bytes_atomic(path, data, mode=0o600)


@contextmanager
def restore_on_error(*paths):
    previous = {}
    try:
        for path in paths:
            previous[path] = path.read_bytes() if path.is_file() else None
        yield
    except Exception as exc:
        for path, saved in previous.items():
            if saved is None:
                path.unlink(missing_ok=True)
            elif not path.exists() or path.read_bytes() != saved:
                write_bytes_atomic(path, saved, mode=0o600)
        if isinstance(exc, OSError):
            raise DomainError("studio_storage", 503) from None
        raise


def convert(blob: bytes, *options: str) -> bytes:
    """Read only the browser's WebM stream, with no files, playlists or network inputs."""
    try:
        with MEDIA_SLOT:
            process = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-filter_threads", "1",
                 "-protocol_whitelist", "pipe", "-f", "webm", "-i", "pipe:0", *options, "-threads", "2", "pipe:1"],
                input=blob, capture_output=True, timeout=40,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
            )
    except FileNotFoundError:
        raise DomainError("studio_ffmpeg", 503) from None
    except (OSError, subprocess.TimeoutExpired):
        raise DomainError("studio_media", 422) from None
    if process.returncode or not process.stdout:
        raise DomainError("studio_media", 422)
    return process.stdout


def boost_quiet_audio(blob: bytes) -> bytes:
    """Decode the entire take, preserving quiet edges. Limit the gain to 9 dB and avoid clipping."""
    pcm = convert(blob, "-vn", "-ac", "1", "-ar", "24000", "-t", "25", "-f", "s16le")
    samples = array("h", pcm)
    peak = max(map(abs, samples), default=0)
    if not peak:
        raise DomainError("no_speech", 422)
    gain = min(10 ** (9/20), 32767 / peak)
    result = BytesIO()
    with wave.open(result, "wb") as stream:
        stream.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        stream.writeframes(array("h", (round(s*gain) for s in samples)).tobytes())
    return result.getvalue()


def audio_clip(blob: bytes) -> tuple[bytes, float]:
    pcm = convert(blob, "-vn", "-ac", "1", "-ar", "24000", "-t", "25", "-f", "s16le")
    seconds = len(pcm) / 48000
    if seconds < 1:
        raise DomainError("studio_short", 422)
    # Do not train the voice prompt on the pause that ended a hands-free turn.
    start, end = speech_span(array("h", pcm))
    if end > start:
        pcm = pcm[max(0, start - 10)*960:(end + 10)*960]
    wav = BytesIO()
    with wave.open(wav, "wb") as out:
        out.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        out.writeframes(pcm)
    return wav.getvalue(), round(seconds, 3)


def picture_stats(blob: bytes) -> tuple[int, float, float]:
    """Compare exposure and local contrast, without claiming to measure facial similarity."""
    raw = convert(blob, "-an", "-t", "25", "-vf", "fps=4,crop=min(iw\\,ih):min(iw\\,ih),scale=64:64",
                  "-pix_fmt", "gray", "-f", "rawvideo")
    results = []
    for pos in range(0, len(raw) - 4095, 4096):
        frame = raw[pos:pos + 4096]
        centre = [frame[y*64+16:y*64+48] for y in range(12, 52)]
        light = sum(map(sum, centre)) / 1280
        detail = sum(abs(a - b) for row in centre for a, b in zip(row, row[1:])) / 1240
        results.append((round(min(100, detail * 7) * max(0, 1 - abs(light-128)/128)), pos / 16384, round(light)))
    if not results:
        raise DomainError("studio_media", 422)
    return max(results, key=lambda x: x[0])


def visual(blob: bytes, second: float, motion: bool) -> bytes:
    crop = "crop=min(iw\\,ih):min(iw\\,ih),scale=640:640,setsar=1"
    if motion:
        return convert(blob, "-an", "-ss", str(second), "-t", "2", "-vf", crop + ",fps=25",
                       "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                       "-movflags", "frag_keyframe+empty_moov", "-f", "mp4")
    return convert(blob, "-an", "-ss", str(second), "-vf", crop, "-frames:v", "1",
                   "-q:v", "2", "-f", "mjpeg")


def clip_body(wav: bytes, text: str) -> dict:
    return {"audio": {"mime_type": "audio/wav", "data_base64": base64.b64encode(wav).decode()},
            "transcript": text}


def speech_span(samples):
    energy = [sum(x*x for x in samples[i:i+480])/480 for i in range(0, len(samples), 480)]
    threshold = max(120**2, max(energy, default=0) * .004)
    active = [i for i, value in enumerate(energy) if value > threshold]
    return (active[0], active[-1]+1) if active else (0, 0)


def rate(wav, text):
    """Approximate words/minute between the first and last audible 20 ms windows."""
    with wave.open(BytesIO(wav), "rb") as audio:
        start, end = speech_span(array("h", audio.readframes(audio.getnframes())))
    if end <= start or len(text.split()) < 4:
        return None
    seconds = (end - start) * .02
    wpm = round(60 * len(text.split()) / seconds)
    return wpm if 55 <= wpm <= 280 else None


class Studio:
    def __init__(self, data_dir: Path, voice: Voice, engine, model):
        self.root = data_dir / "studio"
        self.examples = prosody.Examples(self.root)
        self.voice, self.model = voice, model
        self.interview = PersonalInterview()
        self.interests = InterviewSources(data_dir)
        self.engine = engine if isinstance(engine, AvatarEngine) and engine.primary != "numbered" else None
        self.original = self.engine.reference if self.engine else None
        self.lock = RLock()
        self.selection = read_json(self.root / "selection.json", {})
        self.voice.use_vocabulary = bool(self.selection.get("vocabulary"))
        ref = self.selection.get("image")
        if ref and self.engine and ID.fullmatch(ref["id"]):
            target = self.visual_path(ref)
            if target.is_file():
                self.engine.reference = str(target)
        self.voice.studio_file = self.root / "active-voice.json"
        self.update_pace()
        self.learning = Learning(self)

    def update_pace(self):
        rows = self.rows()
        self.update_cues(rows)
        estimates = {}
        for language in ("es", "en"):
            rates = [row["wpm"] for row in rows if row["lang"] == language and row.get("wpm")]
            if len(rates) >= 2:
                estimates[language] = round(median(rates))
        self.rates = estimates
        self.voice.studio_speed = {
            lang: round(max(.75, min(1.35, wpm / 150)), 3) for lang, wpm in estimates.items()
        } if self.selection.get("adapt") else {}

    def update_cues(self, rows):
        cues = {}
        for row in rows:
            data = row.get("prosody", {})
            if data.get("preferred") and data.get("tried") and prosody.matching(row):
                try:
                    cues[row["lang"], data["label"].casefold(), data["preferred"]] = self.profile(row["id"])
                except DomainError:
                    continue
        self.voice.word_cues = cues

    def mark(self, data):
        with self.lock:
            row = self.get(data.id)
            if not (cue := row.get("prosody")):
                raise DomainError("invalid_fields", 422)
            source = self.examples.get(cue["example"])
            length = prosody.duration(self.path(data.id, ".wav").read_bytes())
            cue.update(original=prosody.interval(data.original, source["duration"]),
                       recording=prosody.interval(data.recording, length))
            private(self.path(data.id, ".take.json"), row)
            return self.status(owner=True)

    def prefer(self, data):
        with self.lock:
            row = self.get(data.id)
            if not (cue := row.get("prosody")):
                raise DomainError("invalid_fields", 422)
            if data.enabled:
                grant = self.voice._grant()
                if (not grant or self.voice.settings()["voice_profile"] != "own_voice" or
                        not cue.get("tried") or not prosody.matching(row)):
                    raise DomainError("studio_test_first", 409)
                base = prosody.fingerprint(grant)
                key = row["lang"], cue["label"].casefold(), base
                if key in self.voice.word_cues and cue.get("preferred") != base:
                    raise DomainError("studio_duplicate_word", 409)
                if self.profile(data.id).profile_id == grant.profile_id:
                    raise DomainError("studio_same_voice", 409)
                cue["preferred"] = base
            else:
                cue.pop("preferred", None)
            private(self.path(data.id, ".take.json"), row)
            self.update_cues(self.rows())
            return self.status(owner=True)

    def adapt(self, enabled, setting="adapt"):
        with self.lock:
            selection = {**self.selection, setting: enabled}
            private(self.root / "selection.json", selection)
            self.selection = selection
            self.voice.use_vocabulary = bool(selection.get("vocabulary"))
            self.update_pace()
            return self.status(owner=True)

    def gesture(self, key, enabled):
        with self.lock:
            row = self.get(key)
            if row["mode"] != "face":
                raise DomainError("studio_gesture", 422)
            path = self.path(key, ".idle.json")
            if enabled:
                blob = self.path(key, ".webm").read_bytes()
                video = convert(blob, "-an", "-t", "6", "-vf",
                                "fps=10,crop=min(iw\\,ih):min(iw\\,ih),scale=384:384",
                                "-q:v", "6", "-f", "mjpeg")
                frames = [base64.b64encode(frame).decode() for frame in
                          re.findall(b"\\xff\\xd8.*?\\xff\\xd9", video, re.S) if len(frame) <= 24576]
                if len(frames) < 8:
                    raise DomainError("studio_media", 422)
                private(path, frames)
            else:
                path.unlink(missing_ok=True)
            row["idle"] = enabled
            private(self.path(key, ".take.json"), row)
            return self.status(owner=True)

    def idle(self):
        # Pick the clearest approved example per expression, keeping the existing 150-frame budget.
        best = {}
        for row in self.rows():
            if row.get("idle") and row["image_score"] > best.get(row["mood"], {}).get("image_score", -1):
                best[row["mood"]] = row
        frames = []
        for row in best.values():
            clip = read_json(self.path(row["id"], ".idle.json"), [])
            length = min(len(clip), 150 // len(best))
            start = max(0, (len(clip) - length) // 2)
            frames.extend(clip[start:start+length])
        if frames:
            return {"format": "jpeg", "frame_ms": 100, "frames": frames}

    def path(self, key: str, suffix: str) -> Path:
        if not ID.fullmatch(key):
            raise DomainError("studio_missing", 404)
        return self.root / (key + suffix)

    def visual_path(self, ref):
        return self.path(ref["id"], ".mp4" if ref["channel"] == "motion" else ".jpg")

    def get(self, key):
        data = read_json(self.path(key, ".take.json"))
        if not data:
            raise DomainError("studio_missing", 404)
        return data

    def rows(self):
        rows = [read_json(p) for p in self.root.glob("*.take.json")]
        return sorted(filter(None, rows), key=lambda r: r["created"], reverse=True)

    def status(self, *, owner=False):
        rows = self.rows()
        counts = Counter(row["mood"] for row in rows)
        result = {"total": len(rows), "seconds": round(sum(row["seconds"] for row in rows), 1),
                  "counts": {key: counts[key] for key in MOODS}, "ffmpeg": bool(shutil.which("ffmpeg")),
                  "managed": self.engine is not None, "rates": self.rates,
                  "adapt": bool(self.selection.get("adapt")), "idle": sum(bool(r.get("idle")) for r in rows)}
        if owner:
            if self.learning.motion:
                rejected = set(self.learning.history.get("motion", {}).get("rejected", []))
                for row in rows:
                    row["motion_rejected"] = row.get("motion_source") in rejected
            with self.lock:
                result["examples"] = self.examples.list()
            for row in rows:
                if "prosody" in row:
                    row["prosody"]["eligible"] = prosody.matching(row)
            result.update(takes=rows, active=self.active(), test_text=TEST_TEXT)
        result["prosody"] = prosody.summarize(rows)
        result["interview_sources"] = self.interests.configured()
        result.update(dictation=dictation.summary(rows), vocabulary=self.voice.use_vocabulary,
                      learning=self.learning.status(rows))
        return result

    def active(self):
        selection = self.selection.copy()
        if not self.voice.studio_file.is_file():
            selection.pop("voice", None)
        return selection

    def guide(self, request: Guide):
        previous = getattr(request, "previous", None)
        last = self.get(previous) if previous and request.mode in ("call", "profile") else None
        if last and (last["mode"] != request.mode or last["lang"] != request.lang):
            last = None
        rows = self.rows()
        result = suggest(request, rows, self.model, last)
        if request.mode == "profile" and isinstance(request, FollowUp) and not result["follow_up"]:
            result.update(self.interview.question(request.lang, rows, request.skip))
            extra = self.interests.question(request.interest, request.lang, rows, request.skip, self.model)
            if extra:
                result.update(extra)
        if request.mode == "profile":
            result["mood"] = "neutral"
        return result

    def propose(self, data: Proposal):
        with self.lock:
            row = self.get(data.id)
            if row["mode"] != "profile" or not data.text.strip():
                raise DomainError("studio_interview_only", 422)
            if row.get("proposal"):
                return self.status(owner=True)
            if row.get("sending"):
                raise DomainError("studio_dorian_check", 409)
            path = self.path(data.id, ".take.json")
            row["sending"] = True
            private(path, row)
            try:
                receipt = self.interview.propose(data.id, data.topic, data.text.strip(), row["lang"])
            except DomainError as exc:
                if exc.code != "studio_dorian_check":
                    row.pop("sending")
                    private(path, row)
                raise
            row.pop("sending")
            row["proposal"] = {"id": receipt, "topic": data.topic, "text": data.text.strip()}
            if "dictation" not in row and "heard" in row and dictation.words(data.text):
                row["dictation"] = {"reference": data.text.strip(),
                                    "original": dictation.compare(data.text, row["heard"])}
            try:
                private(path, row)
            except OSError:
                raise DomainError("studio_dorian_check", 503) from None
            return self.status(owner=True)

    def upstream(self, path, body, *, reviewed_hearing=None):
        response = self.voice._request("POST", "/api/voice/" + path, json=body, timeout=65)
        if response.status_code == 422 and path == "profiles/takes/check":
            try:
                detail = response.json()["detail"]
                if detail["code"] == "profile_transcript_mismatch":
                    report = detail["details"]
                    # The owner corrected this exact recognition. Profile creation
                    # still validates audio quality, without repeating the same ASR veto.
                    if (reviewed_hearing and report["transcript"] == reviewed_hearing
                            and isinstance(report["quality"]["level_above_floor_db"], (float, int))):
                        return {"quality": report["quality"], "reviewed": True}
                    raise DomainError("studio_transcript_mismatch", 422)
            except (ValueError, KeyError, TypeError):
                raise DomainError("studio_check", 422) from None
        if not response.is_success:
            raise DomainError("studio_check" if response.status_code == 422 else "voice_unavailable", 422)
        try:
            return response.json()
        except ValueError:
            raise DomainError("voice_unavailable", 503) from None

    def capture(self, blob, mode, mood, lang, topic=None, question="", follow_up=False, focus=None):
        if focus:
            if mode != "read":
                raise DomainError("invalid_fields", 422)
            question, cue = self.examples.bind(focus, lang)
        if mode == "profile" and (not topic or not 1 <= len(question.strip()) <= 260):
            raise DomainError("invalid_fields", 422)
        if not blob.startswith(b"\x1aE\xdf\xa3"):
            raise DomainError("studio_media", 422)
        if mode == "face":
            # The gesture library is silent even if a different client supplied audio.
            blob = convert(blob, "-map", "0:v:0", "-map_metadata", "-1", "-an", "-t", "25",
                           "-c:v", "copy", "-f", "webm")
        score, second, light = picture_stats(blob)
        key = uuid4().hex
        row = dict(id=key, mode=mode, mood=mood, lang=lang, created=datetime.now(timezone.utc).isoformat(),
                   image_score=score, light=light, at=second, transcript="", voice_score=None, tested=False)
        if mode == "profile":
            row.update(topic=topic, question=question, follow_up=follow_up)
        elif mode == "read" and 0 < len(question) <= 260:
            row["script"] = question
            if focus:
                row["prosody"] = cue
        if mode == "face":
            raw = convert(blob, "-an", "-t", "25", "-vf", "fps=10,scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo")
            row["seconds"] = len(raw)/10
            if row["seconds"] < 1:
                raise DomainError("studio_short", 422)
        else:
            wav, row["seconds"] = audio_clip(blob)
            try:
                row["transcript"] = self.voice.transcribe(wav, "audio/wav", lang)[:1000]
                row["heard"] = row["transcript"]
                if row.get("script") and dictation.words(row["script"]):
                    row["preview"] = dictation.compare(row["script"], row["heard"])
                self.assess(row, wav, row["transcript"])
            except DomainError as exc:
                row["issue"] = exc.code
                if exc.code == "no_speech":
                    row.setdefault("heard", "")
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        try:
            if self.learning.motion:
                row["motion_source"] = hashlib.sha256(blob).hexdigest()
            with self.lock:
                if focus:
                    self.examples.get(focus.example)
                private(self.path(key, ".webm"), blob)
                if mode != "face":
                    private(self.path(key, ".wav"), wav)
                private(self.path(key, ".take.json"), row)
                # Publish this snapshot before another request can retire a preference.
                self.update_pace()
                if self.learning.motion:
                    self.learning.changed.set()
        except OSError:
            for ext in (".webm", ".wav"):
                self.path(key, ext).unlink(missing_ok=True)
            raise DomainError("studio_storage", 503) from None
        return row

    def quiet_candidate(self, data: Take):
        with self.lock:
            row = self.get(data.id)
            if row["mode"] == "face" or (row.get("issue") != "no_speech" and row.get("heard") != ""):
                raise DomainError("studio_no_reference", 422)
            blob = self.path(data.id, ".webm").read_bytes()
        wav = boost_quiet_audio(blob)
        return {"text": self.voice.transcribe(wav, "audio/wav", row["lang"], prompt="")[:1000]}

    def review_dictation(self, data: Correction):
        with self.lock:
            row = self.get(data.id)
            reference = data.reference.strip()
            if row["mode"] == "face" or not dictation.words(reference):
                raise DomainError("studio_no_reference", 422)
            wav = self.path(data.id, ".wav").read_bytes()
            if "heard" not in row:
                # Older voice auditions could already have overwritten the recognizer output.
                if row.get("issue") == "no_speech":
                    row["heard"] = ""
                elif row.get("prepared") or not row["transcript"]:
                    row["heard"] = self.voice.transcribe(wav, "audio/wav", row["lang"])[:1000]
                else:
                    row["heard"] = row["transcript"]
            previous = row.get("dictation", {})
            review = {"reference": reference, "original": dictation.compare(reference, row["heard"])}
            if previous.get("repeat"):
                review["repeat"] = {**previous["repeat"], **dictation.compare(reference, previous["repeat"]["text"])}
            row.update(dictation=review, wpm=rate(wav, reference))
            row["training"] = describe(wav, reference)
            if "prosody" in row and previous.get("reference") != reference:
                row["prosody"].pop("preferred", None)
                row["prosody"].pop("tried", None)
            private(self.path(data.id, ".take.json"), row)
            self.update_pace()
            self.learning.invalidate(self.rows())
            return self.status(owner=True)

    def include_motion(self, data: Include):
        with self.lock:
            row = self.get(data.id)
            if not self.learning.motion or row["seconds"] < 1.5:
                raise DomainError("studio_training", 409)
            if data.enabled and not row.get("motion_source"):
                video = self.path(data.id, ".webm").read_bytes()
                row["motion_source"] = hashlib.sha256(video).hexdigest()
            row["motion_excluded"] = not data.enabled
            private(self.path(data.id, ".take.json"), row)
            self.learning.invalidate(self.rows())
            return self.status(owner=True)

    def include(self, data: Include):
        with self.lock:
            row = self.get(data.id)
            if not row.get("training"):
                raise DomainError("studio_no_reference", 422)
            row["excluded"] = not data.enabled
            if not data.enabled and "prosody" in row:
                row["prosody"].pop("preferred", None)
            private(self.path(data.id, ".take.json"), row)
            self.update_cues(self.rows())
            self.learning.invalidate(self.rows())
            return self.status(owner=True)

    def dictation_action(self, data, *, retry=False):
        with self.lock:
            row = self.get(data.id)
            review = row.get("dictation")
            if not review or row["mode"] == "face":
                raise DomainError("studio_no_reference", 422)
            if retry:
                prompt = dictation.hint(self.voice) if self.voice.use_vocabulary else ""
                wav = self.path(data.id, ".wav").read_bytes()
                try:
                    result = self.voice.transcribe(wav, "audio/wav", row["lang"], prompt=prompt)[:1000]
                except DomainError as exc:
                    if exc.code != "no_speech":
                        raise
                    result = ""
                review["repeat"] = {**dictation.compare(review["reference"], result), "text": result,
                                    "hints": bool(prompt), "at": datetime.now(timezone.utc).isoformat()}
                private(self.path(data.id, ".take.json"), row)
            else:
                dictation.add_terms(self.voice, review, data.terms)
                return self.adapt(True, "vocabulary")
            return self.status(owner=True)

    def assess(self, row, wav, text):
        reviewed = (row.get("training") and not row.get("excluded")
                    and row.get("dictation", {}).get("reference") == text
                    and row["training"].get("sha") == hashlib.sha256(wav).hexdigest())
        result = self.upstream("profiles/takes/check", {
            "language": "es-ES" if row["lang"] == "es" else "en", "clip": clip_body(wav, text)},
            reviewed_hearing=row.get("heard") if reviewed else None)
        quality = result["quality"]
        row.update(voice_score=round(quality["level_above_floor_db"], 1), transcript=text, wpm=rate(wav, text))
        row.pop("issue", None)
        return not result.get("reviewed", False)

    def speech(self, text: str, lang: str, grant: VoiceGrant | None = None):
        body = {"text": text, "lang": "es-ES" if lang == "es" else "en", "wait": True}
        if grant:
            body.update(profile=grant.model_dump(), conversation_id=uuid4().hex)
        job = self.upstream("speak", body)
        if job.get("truncated") or job.get("state") != "succeeded" or not ID.fullmatch(job.get("job_id", "")):
            raise DomainError("studio_incomplete", 422)
        response = self.voice._request("GET", f"/api/voice/jobs/{job['job_id']}/audio",
                                       headers=grant.headers() if grant else {}, timeout=12)
        if not response.is_success or not response.content.startswith(b"RIFF"):
            raise DomainError("voice_unavailable", 503)
        return response.content

    def profile(self, key: str) -> VoiceGrant:
        saved = read_json(self.path(key, ".grant.json"), {})
        try:
            return VoiceGrant.model_validate(saved["grant"])
        except (KeyError, ValidationError):
            raise DomainError("studio_test_first", 409) from None

    def audition(self, data: VoiceTest):
        with self.lock:
            row = self.get(data.id)
            if row["mode"] == "face" or not data.transcript.strip():
                raise DomainError("studio_check", 422)
            key, text = data.id, data.transcript.strip()
            if data.practice and (not prosody.matching(row) or row["dictation"]["reference"] != text):
                raise DomainError("studio_practice_check", 409)
            secret = self.path(key, ".grant.json")
            # Reuse the authorized audio for a new practice reading after punctuation or case
            # corrections. A change to the actual words still requires a new recording.
            if (secret.exists() and text != row["transcript"] and
                    (not data.practice or dictation.words(text.casefold()) !=
                     dictation.words(row["transcript"].casefold()))):
                raise DomainError("studio_already_tested", 409)
            if not secret.exists():
                wav = self.path(key, ".wav").read_bytes()
                if row.get("issue") == "no_speech":
                    row.setdefault("heard", "")
                elif row["transcript"]:
                    row.setdefault("heard", row["transcript"])
                guided = self.assess(row, wav, text)
                saved = self.upstream("profiles/create", {
                    "language": "es-ES" if row["lang"] == "es" else "en",
                    "name": "Hyde " + row["mood"] + " " + key[:8],
                    "clips": [clip_body(wav, text)], "guided": guided, "allowed_apps": ["hyde"],
                    "consent": {"source": "own_voice", "who": "Voice owner", "confirmed": True,
                                "purpose": "private voice rehearsal and playback in Hyde"},
                })
                grant = next(g for g in saved["grants"] if g["app_id"] == "hyde")
                try:
                    private(secret, {"grant": grant, "undo_token": saved["undo_token"]})
                    row["prepared"] = True
                    private(self.path(key, ".take.json"), row)
                except OSError:
                    deleted = self.upstream("profiles/delete", {
                        "profile_id": grant["profile_id"], "undo_token": saved["undo_token"]})
                    if deleted.get("deleted"):
                        secret.unlink(missing_ok=True)
                    raise DomainError("studio_storage", 503) from None
                self.update_pace()
            phrase = row["script"] if data.practice else TEST_TEXT[row["lang"]]
            audio = self.speech(phrase, row["lang"], self.profile(key))
            if data.practice:
                row["prosody"]["tried"] = True
            row["tested"] = True
            private(self.path(key, ".take.json"), row)
            return audio

    def choose(self, data: Choose):
        with self.lock:
            row = self.get(data.id) if data.id else None
            selection = self.active()
            settings = self.root / "selection.json"
            if data.channel == "voice":
                with self.voice._lock, restore_on_error(self.voice.studio_file, self.voice.settings_file, settings):
                    old = self.voice.settings()
                    if row:
                        if not row["tested"]:
                            raise DomainError("studio_test_first", 409)
                        grant = self.profile(data.id)
                        if "voice" not in selection:
                            selection["previous"] = {k: old[k] for k in ("enabled", "voice_profile")}
                        selection["voice"] = data.id
                        private(self.voice.studio_file, grant.model_dump())
                        self.voice.save(VoiceSettings(enabled=True, voice_profile="own_voice"))
                    elif selection.pop("voice", None):
                        self.voice.studio_file.unlink(missing_ok=True)
                        self.voice.save(VoiceSettings(**selection.pop("previous")))
                    private(settings, selection)
            else:
                if not self.engine:
                    raise DomainError("studio_engine", 409)
                target = self.original
                if row:
                    motion = data.channel == "motion"
                    if motion and row["mode"] != "face":
                        raise DomainError("studio_gesture", 422)
                    at = data.at if data.at is not None else row["at"]
                    at = min(at, max(0, row["seconds"] - (2 if motion else .2)))
                    choice = {"id": data.id, "channel": data.channel, "at": at}
                    target = self.visual_path(choice)
                    blob = self.path(data.id, ".webm").read_bytes()
                    reference = visual(blob, at, motion)
                    selection["image"] = choice
                else:
                    selection.pop("image", None)
                with restore_on_error(settings, *([target] if row else [])):
                    if row:
                        private(target, reference)
                    private(settings, selection)
                    self.engine.stop()
                    self.engine.reference = str(target) if target else None
            self.selection = selection
            if data.channel == "voice":
                self.learning.invalidate(self.rows())
            return self.status(owner=True)

    def remove(self, key):
        with self.lock:
            self.get(key)
            active = self.active()
            if active.get("voice") == key or active.get("image", {}).get("id") == key:
                raise DomainError("studio_in_use", 409)
            saved = read_json(self.path(key, ".grant.json"))
            if saved:
                deleted = self.upstream("profiles/delete", {
                    "profile_id": saved["grant"]["profile_id"], "undo_token": saved["undo_token"]})
                if not deleted.get("deleted"):
                    raise DomainError("studio_delete", 503)
                self.path(key, ".grant.json").unlink()
            for suffix in (".webm", ".wav", ".jpg", ".mp4", ".idle.json", ".take.json"):
                self.path(key, suffix).unlink(missing_ok=True)
            self.update_pace()
            self.learning.invalidate(self.rows())
            return self.status(owner=True)


def register_studio(app, owner, studio: Studio):
    from fastapi import APIRouter

    routes = APIRouter(prefix="/api/studio", dependencies=[Depends(owner)])

    @routes.get("")
    def library():
        return studio.status(owner=True)

    @routes.get("/learning")
    def learning():
        return studio.learning.status(studio.rows())

    @routes.put("/learning")
    def configure(data: Adapt):
        return studio.learning.control_queue(not data.enabled)

    @routes.delete("/learning")
    def reset_learning():
        return studio.learning.control_queue(True, reset=True)

    @routes.put("/learning/include")
    def include(data: Include):
        return studio.include(data)

    @routes.put("/learning/motion")
    def motion(data: Include):
        return studio.include_motion(data)

    @routes.post("/learning/compare")
    async def compare(data: Take, request: Request):
        return await motion_preview.compare(studio, data.id, request)

    @routes.put("/learning/gestures")
    def gestures(data: Adapt):
        return studio.learning.use_gestures(data.enabled)

    @routes.post("/prosody/drill")
    def drill(data: prosody.Drill):
        return prosody.drill(data)

    @routes.post("/prosody")
    def create_example(data: prosody.Phrase):
        studio.examples.validate(data.text)
        grant = studio.voice._grant() if studio.voice.settings()["voice_profile"] == "own_voice" else None
        if not grant:
            raise DomainError("studio_own_voice", 409)
        with studio.lock:
            audio = studio.speech(data.text.strip(), data.lang, grant)
            return studio.examples.add(data.text, data.lang, audio)

    @routes.get("/prosody/{key}")
    def example(key: str):
        studio.examples.get(key)
        return FileResponse(studio.examples.path(key, ".wav"), media_type="audio/wav")

    @routes.delete("/prosody/{key}")
    def forget_example(key: str):
        with studio.lock:
            studio.examples.remove(key, studio.rows())
            return studio.status(owner=True)

    @routes.get("/takes/{key}/recording")
    def recording(key: str):
        if not studio.get(key).get("prosody"):
            raise DomainError("studio_missing", 404)
        return FileResponse(studio.path(key, ".wav"), media_type="audio/wav")

    @routes.put("/prosody/bounds")
    def mark_word(data: prosody.Bounds):
        return studio.mark(data)

    @routes.put("/prosody/preference")
    def preference(data: Include):
        return studio.prefer(data)

    @routes.post("/guide")
    def guide(data: FollowUp):
        return studio.guide(data)

    @routes.post("/say")
    def say(data: Cue):
        return Response(studio.speech(data.text, data.lang), media_type="audio/wav")

    @routes.post("/takes")
    async def record(request: Request, mode: Mode, mood: Mood, lang: Language, topic: Topic | None = None,
                     follow_up: bool = False, example: str | None = None, word: int | None = None):
        try:
            focus = prosody.Focus(example=example, word=word) if example is not None or word is not None else None
        except ValidationError:
            raise DomainError("invalid_fields", 422) from None
        buf = bytearray()
        async for part in request.stream():
            if len(buf) + len(part) > MAX_CAPTURE:
                raise DomainError("recording_too_large", 413)
            buf.extend(part)
        question = unquote(request.headers.get("X-Interview-Prompt", ""))
        return await run_in_threadpool(studio.capture, bytes(buf), mode, mood, lang, topic, question, follow_up, focus)

    @routes.post("/dorian")
    def propose(data: Proposal):
        return studio.propose(data)

    @routes.put("/dictation")
    def review(data: Correction):
        return studio.review_dictation(data)

    @routes.post("/dictation/retest")
    def retest(data: Take):
        return studio.dictation_action(data, retry=True)

    @routes.post("/dictation/quiet")
    def quiet(data: Take):
        return studio.quiet_candidate(data)

    @routes.post("/dictation/terms")
    def add_terms(data: Vocabulary):
        return studio.dictation_action(data)

    @routes.put("/dictation/vocabulary")
    def vocabulary(data: Adapt):
        return studio.adapt(data.enabled, "vocabulary")

    @routes.get("/takes/{key}")
    def replay(key: str):
        studio.get(key)
        return FileResponse(studio.path(key, ".webm"), media_type="video/webm")

    @routes.delete("/takes/{key}")
    def remove(key: str):
        return studio.remove(key)

    @routes.post("/audition")
    def audition(data: VoiceTest):
        return Response(studio.audition(data), media_type="audio/wav")

    @routes.post("/current")
    def current(data: Take):
        lang = studio.get(data.id)["lang"]
        grant = studio.voice._grant() if studio.voice.settings()["voice_profile"] != "default" else None
        return Response(studio.speech(TEST_TEXT[lang], lang, grant), media_type="audio/wav")

    @routes.put("/reference")
    def reference(data: Choose):
        return studio.choose(data)

    @routes.put("/pace")
    def pace(data: Adapt):
        return studio.adapt(data.enabled)

    @routes.put("/idle")
    def idle(data: Gesture):
        return studio.gesture(data.id, data.enabled)

    app.include_router(routes)
