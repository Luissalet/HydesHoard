"""Map a numeric speech sample to playback speed and pauses at clause boundaries."""

import re
from typing import Literal

from pydantic import Field, model_validator

from .models import StrictModel


class Cadence(StrictModel):
    version: Literal["hoard.cadence/v1"]
    words_per_minute: float = Field(gt=0, allow_inf_nan=False)
    median_pause_seconds: float | None = Field(gt=0, allow_inf_nan=False)
    pause_count: int = Field(ge=0)
    words: int = Field(ge=1)

    @model_validator(mode="after")
    def check_pauses(self):
        if self.pause_count >= self.words or bool(self.pause_count) != (self.median_pause_seconds is not None):
            raise ValueError("Inconsistent pause statistics")
        return self

    def playback(self) -> dict:
        # The source rate excludes long pauses. Insert those separately in the speech request.
        return {
            "speed": round(min(1.35, max(0.75, self.words_per_minute / 150)), 3),
            "pause_ms": round(min(1.5, self.median_pause_seconds or 0) * 1000),
        }

    def spoken_text(self, text: str) -> str:
        pause_ms = self.playback()["pause_ms"]
        if not pause_ms or "[[" in text:
            return text  # Leave existing speech markup intact.
        # Prefer sentence endings. Avoid splitting numbered list prefixes.
        breaks = [m.start() for m in re.finditer(r"(?<=[.!?…])(?<!\d\.)\s+(?=\S)", text)]
        if not breaks:
            breaks = [m.start() for m in re.finditer(r"(?<=[,;])\s+(?=\S)", text)]
        if not breaks:
            return text
        # Round half up, without forcing a pause in every short reply.
        expected = (len(text.split()) * self.pause_count + self.words // 2) // self.words
        count = min(8, len(breaks), expected)
        marker = f" [[pause:{pause_ms}ms]]"
        count = min(count, (20_000 - len(text)) // len(marker))
        # Work backwards so insertions do not move the remaining boundaries.
        for i in reversed(range(count)):
            at = breaks[(2 * i + 1) * len(breaks) // (2 * count)]
            text = text[:at] + marker + text[at:]
        return text
