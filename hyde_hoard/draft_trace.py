"""Metadata for rejected model drafts and optional isolated QA capture."""

from dataclasses import dataclass
import json
from pathlib import Path
import re

from . import DEFAULT_PORT


CAPTURE_ENV = "HYDE_DEBUG_DISCARDED_DRAFTS_DIR"
_LIST_LINE = re.compile(r"^\s*(?:\d+[.)]|\(\d+\)|[-*+•])\s+\S")
_TABLE_SEPARATOR = re.compile(r"\s*:?-{3,}:?\s*")
_QUOTATION = re.compile(r"""«[^»\n]+»|“[^”\n]+”|"[^"\n]+"|‘[^’\n]+’|(?<!\w)'[^'\n]+'(?!\w)""")


@dataclass
class DraftAttempt:
    number: int
    raw: object = None
    rejected: bool = False

    def observe(self, raw: object) -> None:
        self.raw = raw


def _draft_shape(raw: object) -> tuple[str, int, list[str]]:
    if isinstance(raw, dict):
        items = raw.get("items")
        if not isinstance(items, list) and isinstance(blocks := raw.get("blocks"), list):
            return "list", len(blocks), [
                block["action"] for block in blocks if isinstance(block, dict) and isinstance(block.get("action"), str)
            ]
        raw = items if isinstance(items, list) else raw.get("text")
    if isinstance(raw, list):
        return "list", len(raw), [item for item in raw if isinstance(item, str)]
    if not isinstance(raw, str):
        return "unavailable", 0, []
    rows = [line.strip().strip("|").split("|") for line in raw.splitlines() if "|" in line]
    rows = [row for row in rows if len(row) > 1 and all(cell.strip() for cell in row)]
    separator = next((i for i, row in enumerate(rows) if all(_TABLE_SEPARATOR.fullmatch(cell) for cell in row)), None)
    if separator is not None and separator > 0:
        return "table", len(rows) - separator - 1, [raw]
    if len(rows) > 1:
        return "table", len(rows), [raw]
    count = sum(bool(_LIST_LINE.match(line)) for line in raw.splitlines())
    if count:
        return "list", count, [raw]
    return "prose", int(bool(raw.strip())), [raw]


def draft_metadata(raw: object) -> tuple[str, int, bool, int, list[str]]:
    form, count, parts = _draft_shape(raw)
    return form, count, any(_QUOTATION.search(part) for part in parts), sum(map(len, parts)), parts


def isolated_capture_dir(value: str, data_dir: Path | None, port: int | None) -> Path:
    if port is None or port == DEFAULT_PORT or not 0 < port < 65536 or data_dir is None:
        raise ValueError("Draft capture requires an explicit alternate --port and a new --data-dir.")
    output = Path(value)
    if not output.is_absolute():
        raise ValueError(f"{CAPTURE_ENV} must be an absolute path.")
    output, data_dir = output.resolve(), data_dir.resolve()
    if output == data_dir or output.parent != data_dir.parent:
        raise ValueError(f"{CAPTURE_ENV} must be a sibling of the isolated --data-dir.")
    if data_dir.exists() and (not data_dir.is_dir() or any(data_dir.iterdir())):
        raise ValueError("Draft capture requires an empty isolated --data-dir.")
    return output


def capture_rejected_draft(directory: Path, turn_id: str, attempt: int, rule: str, parts: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"{turn_id}-{attempt}.json").open("x", encoding="utf-8") as output:
        json.dump({"turn_id": turn_id, "attempt": attempt, "rule": rule, "text_parts": parts},
                  output)
        output.write("\n")
