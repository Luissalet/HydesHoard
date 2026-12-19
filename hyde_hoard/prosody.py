"""Private, explicitly approved word cues for whole-utterance voice conditioning."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from uuid import uuid4
import wave

from pydantic import Field

from .dictation import WORDS, words
from .errors import DomainError
from .hoard_link.atomic import read_json, write_bytes_atomic
from .models import StrictModel, Language


class Phrase(StrictModel):
    text: str = Field(min_length=1, max_length=180)
    lang: Language = "es"


class Focus(StrictModel):
    example: str = Field(pattern="^[a-f0-9]{32}$")
    word: int = Field(ge=0, le=39)


class Bounds(StrictModel):
    id: str = Field(pattern="^[a-f0-9]{32}$")
    original: list[int] = Field(min_length=2, max_length=2)
    recording: list[int] = Field(min_length=2, max_length=2)


class Drill(StrictModel):
    word: str = Field(min_length=1, max_length=40)
    lang: Language = "es"


def drill(data):
    word = data.word.strip()
    if not WORDS.fullmatch(word):
        raise DomainError("invalid_fields", 422)
    if data.lang == "es":
        prompts = [f"Creo que la palabra que buscabas era {word}.",
                   f"¿Seguro que has dicho {word}? Me ha parecido oír otra cosa.",
                   f"¡Claro, {word}! Ahora entiendo lo que querías decir."]
    else:
        prompts = [f"I think the word you were looking for was {word}.",
                   f"Did you say {word}? I thought I heard something else.",
                   f"Of course, {word}! Now I see what you mean."]
    return {"lang": data.lang, "prompts": prompts}


def persist(path, value):
    data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
    write_bytes_atomic(path, data, mode=0o600)


def duration(wav):
    try:
        with wave.open(BytesIO(wav), "rb") as stream:
            n, rate = stream.getnframes(), stream.getframerate()
            if (stream.getnchannels() != 1 or stream.getsampwidth() != 2 or not 8000 <= rate <= 48000
                    or not .4 <= n / rate <= 25 or len(stream.readframes(n)) != n*2):
                raise ValueError
            return round(n * 1000 / rate)
    except (ValueError, EOFError, wave.Error, OSError):
        raise DomainError("studio_incomplete", 422) from None


def fingerprint(grant):
    return sha256(grant.profile_id.encode()).hexdigest()


def matching(row):
    """Only a confirmed, usable, verbatim reading qualifies for a private voice reference."""
    text = row.get("dictation", {}).get("reference", "")
    return bool(row.get("prosody") and row.get("training") and not row.get("excluded")
                and row["training"]["seconds"] >= 3 and
                words(text.casefold()) == words(row["script"].casefold()))


def interval(pair, length):
    start, end = pair
    if not 0 <= start <= end - 80 or end > length:
        raise DomainError("invalid_fields", 422)
    return list(pair)


class Examples:
    def __init__(self, base: Path):
        self.root = base / "prosody"

    def path(self, key, suffix):
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise DomainError("studio_missing", 404)
        return self.root / (key + suffix)

    def get(self, key):
        data = read_json(self.path(key, ".json"))
        if not data or not self.path(key, ".wav").is_file():
            raise DomainError("studio_missing", 404)
        return data

    def list(self):
        return [self.get(p.stem) for p in sorted(self.root.glob("*.json"), key=lambda p:p.stat().st_mtime)
                if re.fullmatch("[a-f0-9]{32}", p.stem) and p.with_suffix(".wav").is_file()]

    @staticmethod
    def validate(text):
        if not 2 <= len(words(text)) <= 40 or len(text) > 180:
            raise DomainError("studio_phrase", 422)

    def add(self, text, lang, wav, *, word=0, region=None):
        self.validate(text)
        if not 0 <= word < len(words(text)):
            raise DomainError("invalid_fields", 422)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        entry = dict(id=uuid4().hex, text=text.strip(), lang=lang, duration=duration(wav), word=word)
        if region is not None:
            entry["region"] = interval(region, entry["duration"])
        path = self.path(entry["id"], ".wav")
        persist(path, wav)
        try:
            persist(self.path(entry["id"], ".json"), entry)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return entry

    def bind(self, focus, lang):
        source = self.get(focus.example)
        tokens = words(source["text"])
        if source["lang"] != lang or focus.word >= len(tokens):
            raise DomainError("invalid_fields", 422)
        result = dict(example=focus.example, word=focus.word, label=tokens[focus.word])
        if focus.word == source["word"] and source.get("region"):
            result["original"] = source["region"]
        return source["text"], result

    def remove(self, key, rows):
        self.get(key)
        if any(r.get("prosody", {}).get("example") == key for r in rows):
            raise DomainError("studio_example_used", 409)
        self.path(key, ".json").unlink()
        self.path(key, ".wav").unlink(missing_ok=True)


def summarize(rows):
    pairs = [row for row in rows if row.get("prosody")]
    return dict(pairs=len(pairs), reviewed=sum(bool(row.get("dictation")) for row in pairs),
                marked=sum("recording" in row["prosody"] for row in pairs),
                preferences=sum(bool(row["prosody"].get("preferred")) for row in pairs))
