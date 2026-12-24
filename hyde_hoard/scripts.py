"""Scripts to say in front of a camera: texts of any app kept in blocks, with how long they last and how they went.

A block keeps its identity while it is edited, so a proposal or a measured rehearsal still points at it later.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import sqlite3
from threading import RLock, local
from uuid import uuid4

from .errors import DomainError
from .spoken import said_words

MAX_TEXT = 200_000
WORDS_PER_MINUTE = 150
KEPT_DAYS = 30
UNDO_STEPS = 60
KINDS = ("heading", "say", "cue")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_RULE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_CUE = re.compile(r"^\s*(?:>\s*)?[\[(](.{1,200}?)[\])]\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d{1,3}[.)])\s+")
_PAUSE = re.compile(r"\b(?:pausa|pause|silencio|silence)\b\D{0,12}(\d+(?:[.,]\d+)?)?", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?…]+(?:[.!?…]+[»”\")\]]*|$)")
_MARKS = re.compile(r"\*\*|__|`|~~|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def plain(text: str) -> str:
    """What is read aloud from a line with Markdown marks."""
    return " ".join(_MARKS.sub("", _LINK.sub(r"\1", text)).split())


def blocks_of(text: str) -> list[dict]:
    """Headings, stage directions in brackets and paragraphs to say. A rule or an empty line closes a paragraph."""
    found: list[dict] = []
    lines: list[str] = []
    fenced = False

    def close() -> None:
        said = plain(" ".join(lines))
        lines.clear()
        if said:
            found.append({"kind": "say", "text": said})

    for line in text.replace("\r\n", "\n").replace("\x00", "").split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            close()
            fenced = not fenced
        elif fenced:
            continue
        elif not line.strip() or _RULE.match(line):
            close()
        elif match := _HEADING.match(line):
            close()
            found.append({"kind": "heading", "text": plain(match[1])})
        elif match := _CUE.match(line):
            close()
            found.append({"kind": "cue", "text": plain(match[1])})
        else:
            if _BULLET.match(line):
                close()
                line = _BULLET.sub("", line)
            lines.append(line.lstrip("> \t"))
    close()
    return found


def markdown(blocks: list[dict]) -> str:
    shape = {"heading": "## {}", "cue": "[{}]", "say": "{}"}
    return "\n\n".join(shape[item["kind"]].format(item["text"]) for item in blocks) + "\n"


def sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.findall(text) if part.strip()]


def pause_ms(block: dict) -> int:
    if block["kind"] == "heading":
        return 700
    if block["kind"] == "say":
        return 350
    match = _PAUSE.search(block["text"])
    return round(min(60, float((match[1] or "2").replace(",", "."))) * 1000) if match else 0


def duration_ms(block: dict, wpm: float) -> int:
    said = len(said_words(block["text"])) if block["kind"] == "say" else 0
    return round(said * 60_000 / max(60, wpm)) + pause_ms(block)


def guess(text: str) -> str:
    """Spanish or English, by the small words that only one of them has."""
    found = re.findall(r"[a-záéíóúñü]+", text.casefold())
    spanish = sum(word in {"el", "la", "los", "las", "de", "que", "y", "en", "un", "una", "por", "con", "para", "es"} for word in found)
    english = sum(word in {"the", "of", "and", "to", "in", "is", "that", "for", "with", "it", "on", "you", "we", "this"} for word in found)
    return "en" if english > spanish else "es"


def keep_ids(before: list[dict], after: list[dict]) -> None:
    """The blocks of a text written again take the identity of the ones that they come from."""
    left = list(before)
    for block in after:
        exact = next((item for item in left if item["text"] == block["text"] and item["kind"] == block["kind"]), None)
        if exact:
            left.remove(exact)
            block["id"] = exact["id"]
    for block in after:
        if "id" in block:
            continue
        likeness, near = max(((SequenceMatcher(None, item["text"], block["text"], autojunk=False).ratio(), index)
                              for index, item in enumerate(left)), default=(0, None))
        block["id"] = left.pop(near)["id"] if likeness >= 0.55 else uuid4().hex[:8]


class ScriptLibrary:
    def __init__(self, folder: Path, *, rates=lambda: {}):
        self.path = folder / "scripts.db"
        self.rates = rates
        self._lock = RLock()
        self._open = local()
        self._ready = False

    @contextmanager
    def tx(self):
        """One transaction. Inside another one it is the same, so an agent's trial can be thrown away whole."""
        held = getattr(self._open, "db", None)
        if held is not None:
            yield held
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            try:
                if not self._ready:
                    self._prepare(db)
                self._open.db = db
                with db:
                    yield db
            finally:
                self._open.db = None
                db.close()

    def _prepare(self, db) -> None:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS scripts(id TEXT PRIMARY KEY, title TEXT NOT NULL, blocks TEXT NOT NULL, lang TEXT NOT NULL,
                target_s INTEGER, source TEXT, revision INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, updated TEXT NOT NULL, deleted TEXT);
            CREATE TABLE IF NOT EXISTS steps(id INTEGER PRIMARY KEY, script TEXT NOT NULL, title TEXT NOT NULL, blocks TEXT NOT NULL,
                target_s INTEGER, lang TEXT);
            CREATE TABLE IF NOT EXISTS rehearsals(id TEXT PRIMARY KEY, script TEXT NOT NULL, created TEXT NOT NULL, seconds REAL NOT NULL,
                report TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS steps_of ON steps(script, id);
            CREATE INDEX IF NOT EXISTS rehearsals_of ON rehearsals(script, created);
        """)
        limit = (datetime.now(timezone.utc) - timedelta(days=KEPT_DAYS)).isoformat()
        with db:
            if "lang" not in [column[1] for column in db.execute("PRAGMA table_info(steps)")]:
                db.execute("ALTER TABLE steps ADD COLUMN lang TEXT")
            for table in ("steps", "rehearsals"):
                db.execute(f"DELETE FROM {table} WHERE script IN (SELECT id FROM scripts WHERE deleted < ?)", (limit,))
            db.execute("DELETE FROM scripts WHERE deleted < ?", (limit,))
        self._ready = True

    def _row(self, script_id: str, *, deleted: bool = False) -> dict:
        with self.tx() as db:
            row = db.execute("SELECT * FROM scripts WHERE id=?", (str(script_id),)).fetchone()
        if row is None or (row["deleted"] and not deleted):
            raise DomainError("script_missing", 404)
        return dict(row)

    # ------------------------------------------------------------------ reading
    def pace(self, lang: str) -> int:
        """The speaker's own words per minute when there are takes to measure them, or an ordinary pace."""
        return int((self.rates() or {}).get(lang) or WORDS_PER_MINUTE)

    def _summary(self, row: dict, blocks: list[dict]) -> dict:
        wpm = self.pace(row["lang"])
        with self.tx() as db:
            tries, last = db.execute("SELECT count(*), max(created) FROM rehearsals WHERE script=?", (row["id"],)).fetchone()
        return {"id": row["id"], "uri": f"hoard://hyde/script/{row['id']}", "title": row["title"], "lang": row["lang"], "revision": row["revision"],
                "created": row["created"], "updated": row["updated"], "source": json.loads(row["source"] or "null"), "target_s": row["target_s"],
                "words": sum(len(said_words(item["text"])) for item in blocks if item["kind"] == "say"), "wpm": wpm,
                "seconds": round(sum(duration_ms(item, wpm) for item in blocks) / 1000),
                "excerpt": next((item["text"] for item in blocks if item["kind"] == "say"), "")[:160], "rehearsals": tries, "rehearsed": last}

    def listing(self, query: str = "", limit: int = 60, offset: int = 0) -> dict:
        if not self.path.exists():
            return {"items": [], "total": 0}
        where = "deleted IS NULL" + "".join(" AND (title LIKE ? ESCAPE '!' OR blocks LIKE ? ESCAPE '!')" for _ in query.split())
        # What is typed is text to find, not a pattern.
        words = [word.replace("!", "!!").replace("%", "!%").replace("_", "!_") for word in query.split()]
        values = [f"%{word}%" for word in words for _ in range(2)]
        with self.tx() as db:
            total = db.execute(f"SELECT count(*) FROM scripts WHERE {where}", values).fetchone()[0]
            rows = [dict(row) for row in db.execute(
                f"SELECT * FROM scripts WHERE {where} ORDER BY updated DESC LIMIT ? OFFSET ?", (*values, limit, offset))]
            return {"items": [self._summary(row, json.loads(row["blocks"])) for row in rows], "total": total}

    def view(self, script_id: str, *, private: bool = False) -> dict:
        """``private`` adds what was heard in the rehearsals: only the page of the owner asks for it."""
        with self.tx() as db:
            row = self._row(script_id)
            blocks, at = json.loads(row["blocks"]), 0
            summary = self._summary(row, blocks)
            tries = [dict(item) for item in db.execute(
                "SELECT id, created, seconds, report FROM rehearsals WHERE script=? ORDER BY created DESC LIMIT 20", (row["id"],))]
            undo = db.execute("SELECT 1 FROM steps WHERE script=? LIMIT 1", (row["id"],)).fetchone() is not None
        for block in blocks:
            block["at_ms"], block["ms"] = at, duration_ms(block, summary["wpm"])
            at += block["ms"]
            if block["kind"] == "say":
                block["sentences"] = sentences(block["text"])
        for item in tries:
            report = json.loads(item.pop("report"))
            if not private:
                report.pop("added", None)
                report["sentences"] = [{key: value for key, value in line.items() if key != "heard"} for line in report.get("sentences", ())]
            item.update(report)
        return {**summary, "blocks": blocks, "tries": tries, "can_undo": undo}

    def text(self, script_id: str, kind: str = "markdown") -> str:
        row = self._row(script_id)
        blocks = json.loads(row["blocks"])
        if kind == "plain":
            return "\n\n".join(item["text"] for item in blocks if item["kind"] != "cue") + "\n"
        return f"# {row['title']}\n\n{markdown(blocks)}"

    # ------------------------------------------------------------------ writing
    def create(self, text: str, *, title: str = "", lang: str | None = None, target_s: int | None = None, source: dict | None = None) -> dict:
        if len(text) > MAX_TEXT:
            raise DomainError("script_too_long", 413)
        blocks, title = blocks_of(text), " ".join(title.split())[:200]
        if not any(item["kind"] == "say" for item in blocks):
            raise DomainError("script_empty", 422)
        # The first heading is the title of the text, unless the title says otherwise.
        if blocks[0]["kind"] == "heading" and title.casefold() in ("", blocks[0]["text"].casefold()):
            title = blocks.pop(0)["text"][:200]
        title = title or " ".join(next(item["text"] for item in blocks if item["kind"] == "say").split()[:8]).rstrip(".,;:")
        for block in blocks:
            block["id"] = uuid4().hex[:8]
        key, at = uuid4().hex, now()
        with self.tx() as db:
            db.execute("INSERT INTO scripts(id,title,blocks,lang,target_s,source,created,updated) VALUES(?,?,?,?,?,?,?,?)",
                       (key, title, json.dumps(blocks, ensure_ascii=False), lang or guess(text), target_s,
                        json.dumps(source, ensure_ascii=False) if source else None, at, at))
            return self.view(key)

    def _write(self, script_id: str, *, title: str | None = None, blocks: list[dict] | None = None, target_s: int | None | bool = False,
               lang: str | None = None, revision: int | None = None) -> dict:
        """One step that can be undone. ``target_s`` is ``False`` to leave the length as it is and ``None`` to have none."""
        with self.tx() as db:
            row = self._row(script_id)
            if revision is not None and revision != row["revision"]:
                raise DomainError("script_changed", 409)
            if blocks is not None and not any(item["kind"] == "say" for item in blocks):
                raise DomainError("script_empty", 422)
            db.execute("INSERT INTO steps(script,title,blocks,target_s,lang) VALUES(?,?,?,?,?)", (row["id"], row["title"], row["blocks"], row["target_s"], row["lang"]))
            db.execute("DELETE FROM steps WHERE script=? AND id NOT IN (SELECT id FROM steps WHERE script=? ORDER BY id DESC LIMIT ?)",
                       (row["id"], row["id"], UNDO_STEPS))
            kept = row["blocks"] if blocks is None else json.dumps(
                [{key: item[key] for key in ("id", "kind", "text")} for item in blocks], ensure_ascii=False)
            db.execute("UPDATE scripts SET title=?, blocks=?, target_s=?, lang=?, revision=revision+1, updated=? WHERE id=?", (
                " ".join((title or "").split())[:200] or row["title"], kept, row["target_s"] if target_s is False else target_s,
                lang or row["lang"], now(), row["id"]))
            return self.view(script_id)

    def settings(self, script_id: str, *, title: str | None = None, target_s: int | None | bool = False, lang: str | None = None,
                 revision: int | None = None) -> dict:
        return self._write(script_id, title=title, target_s=target_s, lang=lang, revision=revision)

    def rewrite(self, script_id: str, text: str, *, revision: int | None = None) -> dict:
        """The whole text again. A block whose words are the same, or almost, keeps its identity."""
        if len(text) > MAX_TEXT:
            raise DomainError("script_too_long", 413)
        with self.tx():
            row, after = self._row(script_id), blocks_of(text)
            if after and after[0]["kind"] == "heading" and after[0]["text"].casefold() == row["title"].casefold():
                after.pop(0)
            keep_ids(json.loads(row["blocks"]), after)
            return self._write(script_id, blocks=after, revision=revision)

    def edit_block(self, script_id: str, block_id: str, *, text: str | None = None, kind: str | None = None, revision: int | None = None) -> dict:
        """New words for a block. Empty lines divide it and no words take it out."""
        with self.tx():
            blocks = json.loads(self._row(script_id)["blocks"])
            index = self._index(blocks, block_id)
            block = blocks[index]
            if kind in KINDS:
                block["kind"] = kind
            if text is not None:
                parts = [said for part in re.split(r"\n\s*\n", text) if (said := plain(part))]
                rest = [{"id": uuid4().hex[:8], "kind": block["kind"], "text": part} for part in parts[1:]]
                blocks[index:index + 1] = [{**block, "text": parts[0]}, *rest] if parts else []
            return self._write(script_id, blocks=blocks, revision=revision)

    def add_block(self, script_id: str, text: str, *, kind: str = "say", after: str | None = None, block_id: str | None = None,
                  revision: int | None = None) -> dict:
        """After the block ``after``, at the end without it, or at the start when it is empty."""
        if kind not in KINDS or not plain(text):
            raise DomainError("invalid_fields", 422)
        with self.tx():
            blocks = json.loads(self._row(script_id)["blocks"])
            index = len(blocks) if after is None else self._index(blocks, after) + 1 if after else 0
            blocks.insert(index, {"id": block_id or uuid4().hex[:8], "kind": kind, "text": plain(text)})
            return self._write(script_id, blocks=blocks, revision=revision)

    def replace_sentence(self, script_id: str, block_id: str, index: int, text: str, *, revision: int | None = None) -> dict:
        """One sentence of a block said another way, or taken out when ``text`` is empty."""
        with self.tx():
            blocks = json.loads(self._row(script_id)["blocks"])
            parts = sentences(blocks[self._index(blocks, block_id)]["text"])
            if not 0 <= index < len(parts):
                raise DomainError("script_changed", 409)
            parts[index] = plain(text)
            return self.edit_block(script_id, block_id, text=" ".join(filter(None, parts)), revision=revision)

    @staticmethod
    def _index(blocks: list[dict], block_id: str) -> int:
        for index, block in enumerate(blocks):
            if block["id"] == block_id:
                return index
        raise DomainError("script_block_missing", 404)

    def undo(self, script_id: str, *, revision: int | None = None) -> dict:
        """The last step, back. With ``revision``, only when nobody has changed the script since that one."""
        with self.tx() as db:
            row = self._row(script_id)
            if revision is not None and revision != row["revision"]:
                raise DomainError("script_changed", 409)
            step = db.execute("SELECT * FROM steps WHERE script=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
            if step is None:
                raise DomainError("nothing_to_undo", 409)
            db.execute("DELETE FROM steps WHERE id=?", (step["id"],))
            db.execute("UPDATE scripts SET title=?, blocks=?, target_s=?, lang=?, revision=revision+1, updated=? WHERE id=?",
                       (step["title"], step["blocks"], step["target_s"], step["lang"] or row["lang"], now(), row["id"]))
            return self.view(script_id)

    def delete(self, script_id: str) -> dict:
        with self.tx() as db:
            self._row(script_id)
            db.execute("UPDATE scripts SET deleted=? WHERE id=?", (now(), script_id))
        return {"deleted": script_id, "restore_days": KEPT_DAYS}

    def restore(self, script_id: str) -> dict:
        with self.tx() as db:
            self._row(script_id, deleted=True)
            db.execute("UPDATE scripts SET deleted=NULL WHERE id=?", (script_id,))
            return self.view(script_id)

    # ------------------------------------------------------------------ rehearsals
    def keep(self, script_id: str, seconds: float, report: dict) -> str:
        key = uuid4().hex
        with self.tx() as db:
            self._row(script_id)
            db.execute("INSERT INTO rehearsals VALUES(?,?,?,?,?)", (key, script_id, now(), round(seconds, 1), json.dumps(report, ensure_ascii=False)))
        return key

    def forget(self, script_id: str, rehearsal_id: str) -> dict:
        with self.tx() as db:
            if not db.execute("DELETE FROM rehearsals WHERE id=? AND script=?", (rehearsal_id, script_id)).rowcount:
                raise DomainError("script_missing", 404)
            return self.view(script_id, private=True)
