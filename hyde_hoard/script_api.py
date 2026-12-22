"""Pages, agent tools, materials and proposals of the scripts to rehearse.

A script is ordinary text and the family can read it. What somebody says while rehearsing is theirs: only the page of the
owner gets the words that were heard. Everybody else gets the measurements. No sound is kept.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import Field

from .errors import DomainError
from .hoard_link import fam_materials as fm
from .hoard_link import fam_proposals
from .hoard_link.agentkit import AppError, Tool, ann
from .models import Language, StrictModel
from .scripts import KINDS, MAX_TEXT, ScriptLibrary
from .spoken import Follower
from .voice import MAX_RECORDING_BYTES, RECORDING_SUFFIXES

DOCUMENTS = frozenset((".txt", ".md", ".markdown", ".html", ".htm", ".pdf", ".docx", ".odt", ".rtf", ".epub", ".pptx"))
MAX_FILE = 200 * 1024 * 1024
REHEARSAL_TTL_S = 3 * 3600
Kind = Literal["heading", "say", "cue"]


def read_document(path: str | Path, name: str = "") -> tuple[str, str]:
    """``(title, text)`` of a document, its sections as headings."""
    from .hoard_link.docs.readers_lite import read_any
    from .hoard_link.docs.textclean import decode_text

    file = Path(path)
    name = name or file.name
    suffix = Path(name).suffix.lower()
    if suffix not in DOCUMENTS:
        raise DomainError("script_document_type", 415)
    if not file.is_absolute() or not file.is_file() or file.stat().st_size > MAX_FILE:
        raise DomainError("script_document", 422)
    data = file.read_bytes()
    if suffix in (".txt", ".md", ".markdown"):
        return Path(name).stem, decode_text(data)
    try:
        found = read_any(name, data)
    except Exception as error:  # noqa: BLE001 - damaged documents fail in as many ways as there are formats
        raise DomainError("script_document", 422) from error
    parts = []
    for unit in found.get("units") or ():
        heading, text = str(unit.get("title") or "").strip(), str(unit.get("text") or "").strip()
        if text:
            parts.append(f"## {heading}\n\n{text}" if heading and not text.startswith(heading) else text)
    if not parts:
        raise DomainError("script_document_empty", 422)
    return str(found.get("title") or "").strip() or Path(name).stem, "\n\n".join(parts)


class ScriptRef(StrictModel):
    id: str = Field(min_length=1, max_length=64)


class ScriptCreate(StrictModel):
    text: str | None = Field(None, max_length=MAX_TEXT, description="Plain text or Markdown. Headings are sections and lines in [brackets] are directions, not said.")
    path: str | None = Field(None, max_length=4096, description="Absolute path of a document on this computer, instead of text.")
    title: str = Field("", max_length=300)
    lang: Language | None = Field(None, description="Read from the text when it is not given.")
    target_s: int | None = Field(None, ge=10, le=6 * 3600, description="How long it should last, in seconds.")
    source: dict[str, Any] | None = Field(None, description="Where it comes from: {uri, title?, revision?}.")

    def model_post_init(self, _) -> None:
        if (self.text is None) == (self.path is None):
            raise ValueError("Send text or path")


class ScriptList(StrictModel):
    query: str = Field("", max_length=200)
    limit: int = Field(30, ge=1, le=100)
    offset: int = Field(0, ge=0)


class ScriptPatch(StrictModel):
    title: str | None = Field(None, max_length=300)
    text: str | None = Field(None, max_length=MAX_TEXT)
    lang: Language | None = None
    target_s: int | None = Field(None, ge=0, le=6 * 3600, description="0 for none.")
    revision: int | None = None


class BlockPatch(StrictModel):
    text: str | None = Field(None, max_length=20_000)
    kind: Kind | None = None
    revision: int | None = None


class BlockNew(StrictModel):
    text: str = Field(min_length=1, max_length=20_000)
    kind: Kind = "say"
    after: str | None = Field(None, max_length=32)


class Sentence(StrictModel):
    block: str = Field(max_length=32)
    index: int = Field(ge=0)
    text: str = Field(max_length=4000)


class ScriptEdit(ScriptRef):
    action: Literal["edit", "add", "remove", "rewrite", "settings", "undo", "delete", "restore"] = "edit"
    block: str | None = Field(None, max_length=32, description="Block id for edit and remove.")
    text: str | None = Field(None, max_length=MAX_TEXT, description="New words of the block, or the whole text for rewrite.")
    kind: Kind | None = Field(None, description="say, heading, or cue for a direction that is not said.")
    after: str | None = Field(None, max_length=32, description="For add: the block before it. Empty for the start, left out for the end.")
    title: str | None = Field(None, max_length=300)
    target_s: int | None = Field(None, ge=0, le=6 * 3600, description="For settings: seconds it should last, 0 for none.")
    revision: int | None = Field(None, description="Detects a change made meanwhile.")


class ScriptExport(ScriptRef):
    format: Literal["md", "txt"] = "md"


class Placed(StrictModel):
    block: str = Field(max_length=32)
    index: int = Field(0, ge=0)


class Finished(StrictModel):
    seconds: float = Field(gt=0, le=24 * 3600)
    keep: bool = True


class Rehearsals:
    """The rehearsals under way. They live in memory until they are finished or left."""

    def __init__(self, library: ScriptLibrary, voice):
        self.library, self.voice = library, voice
        self.lock = Lock()
        self.open: dict[str, dict] = {}

    def start(self, script_id: str) -> dict:
        view = self.library.view(script_id)
        key, at = uuid4().hex, monotonic()
        follower = Follower(view["blocks"])
        with self.lock:
            self.open = {other: item for other, item in self.open.items() if at - item["at"] < REHEARSAL_TTL_S}
            self.open[key] = {"script": script_id, "lang": view["lang"], "follower": follower, "at": at, "lock": Lock(), "target_s": view["target_s"]}
        return {"id": key, "place": follower.place()}

    def get(self, key: str) -> dict:
        with self.lock:
            item = self.open.get(key)
        if item is None:
            raise DomainError("rehearsal_missing", 404)
        return item

    def hear(self, key: str, start_ms: int, end_ms: int, *, text: str | None = None, sound: bytes = b"", mime: str = "") -> dict:
        item = self.get(key)
        with item["lock"]:
            if text is None:
                try:
                    text = self.voice.transcribe(sound, mime, item["lang"])
                except DomainError as error:
                    if error.code != "no_speech":
                        raise
                    text = ""
            place = item["follower"].hear(text, start_ms, end_ms) if text.strip() else item["follower"].place()
            return {"text": text, "place": place}

    def finish(self, key: str, seconds: float, keep: bool) -> dict:
        item = self.get(key)
        with item["lock"]:
            report = {**item["follower"].report(seconds), "target_s": item["target_s"]}
        with self.lock:
            self.open.pop(key, None)
        if keep:
            self.library.keep(item["script"], seconds, report)
        return self.library.view(item["script"], private=True)


def edited(library: ScriptLibrary, args: ScriptEdit) -> dict:
    key, step = args.id, {"revision": args.revision}
    if args.action in ("edit", "remove") and not args.block or args.action in ("add", "rewrite") and not args.text:
        raise DomainError("invalid_fields", 422)
    if args.action == "edit":
        return library.edit_block(key, args.block, text=args.text, kind=args.kind, **step)
    if args.action == "add":
        return library.add_block(key, args.text, kind=args.kind or "say", after=args.after, **step)
    if args.action == "remove":
        return library.edit_block(key, args.block, text="", **step)
    if args.action == "rewrite":
        return library.rewrite(key, args.text, **step)
    if args.action == "settings":
        return library.settings(key, title=args.title, target_s=False if args.target_s is None else args.target_s or None, **step)
    return {"undo": library.undo, "delete": library.delete, "restore": library.restore}[args.action](key)


def created(library: ScriptLibrary, args: ScriptCreate) -> dict:
    title, text = read_document(args.path) if args.path is not None else ("", args.text)
    source = args.source or ({"title": Path(args.path).name} if args.path else None)
    return library.create(text, title=args.title or title, lang=args.lang, target_s=args.target_s, source=source)


def script_tools(library: ScriptLibrary) -> tuple[Tool, ...]:
    return (
        Tool("script_create", "Keep a text or a document as a script to rehearse in front of the camera, with its sections and how long it lasts / "
             "Guardar un texto o un documento como guion para ensayarlo.", ScriptCreate, ann(draft_safe=True), lambda _, args: created(library, args)),
        Tool("script_list", "List or search the scripts / Buscar guiones.", ScriptList, ann(read_only=True),
             lambda _, args: library.listing(args.query, args.limit, args.offset), fit_items=True),
        Tool("script_get", "Read a script by blocks with their times, and how each rehearsal went: length, pace, sentences that were skipped, "
             "changed or repeated. The words that were heard are not included / Leer un guion y sus ensayos.", ScriptRef, ann(read_only=True),
             lambda _, args: library.view(args.id), capped=False),
        Tool("script_edit", "Edit, add or remove a block, rewrite the text, change the title or the length wanted, undo, delete or restore. "
             "Open a proposal first to let the person decide each change / Editar un guion.", ScriptEdit, ann(), lambda _, args: edited(library, args), capped=False),
        Tool("script_export", "Get a script as Markdown or plain text / Obtener un guion como texto.", ScriptExport, ann(read_only=True),
             lambda _, args: {"text": library.text(args.id, "plain" if args.format == "txt" else "markdown")}, capped=False),
    )


# ---------------------------------------------------------------------- proposals
FIELDS = {"text": "texto", "kind": "clase"}


def _load(library: ScriptLibrary, script_id: str) -> dict | None:
    try:
        view = library.view(script_id)
    except DomainError:
        return None
    return {"title": view["title"], "target_s": view["target_s"] or 0,
            "blocks": [{key: item[key] for key in ("id", "kind", "text")} for item in view["blocks"]]}


def _apply(library: ScriptLibrary, ref: fam_proposals.Ref, value) -> None:
    parts, gone = ref.parts, value is fam_proposals.MISSING
    if parts == ("title",):
        library.settings(ref.id, title=value)
    elif parts == ("target_s",):
        library.settings(ref.id, target_s=None if gone else value or None)
    elif parts[:1] == ("blocks",) and len(parts) == 2:
        if gone:
            library.edit_block(ref.id, parts[1], text="")
        else:
            before = getattr(ref, "after", None)
            library.add_block(ref.id, value["text"], kind=value.get("kind") or "say", block_id=parts[1], after=before)
    elif parts[:1] == ("blocks",) and len(parts) == 3 and parts[2] in FIELDS:
        library.edit_block(ref.id, parts[1], **{parts[2]: value})
    else:
        raise AppError("unsupported", "That place of a script cannot be changed.")


def _label(doc: dict, path: str) -> str:
    parts = fam_proposals.split_path(path)
    if parts[:1] != ("blocks",) or len(parts) < 2:
        return {"title": "Título", "target_s": "Duración"}.get(path, path)
    section, number = "", 0
    for block in doc.get("blocks", ()):
        number += block["kind"] == "say"
        if block["kind"] == "heading":
            section, number = block["text"], 0
        if block["id"] == parts[1]:
            return section if block["kind"] == "heading" else f"{section or 'Comienzo'}, párrafo {number}" if block["kind"] == "say" else f"{section or 'Comienzo'}, indicación"
    return "Bloque nuevo"


def script_proposals(folder: Path, library: ScriptLibrary, tools: tuple[Tool, ...]) -> fam_proposals.Proposals:
    from .hoard_link.agentkit import call_tool

    proposals = fam_proposals.Proposals(folder, app="hyde", ctx=lambda: library, sandbox=lambda _: library.tx())
    proposals.kind("script", load=_load, apply=_apply, label=_label, title=lambda _, key: library.view(key)["title"], url=lambda key, _: f"/#scripts/{key}")
    proposals.tools(tools, call=lambda _, name, args: call_tool(tools, None, name, args, cap=False),
                    rehearse={"script_edit", "script_get", "script_list", "script_export"}, covers={"scripts", "steps"})
    return proposals


# ---------------------------------------------------------------------- materials
def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def install_materials(app, library: ScriptLibrary) -> None:
    def row(info: dict) -> dict:
        source = info["source"] or {}
        return fm.thing("script", info["id"], info["title"], updated=info["updated"], created=info["created"], revision=f"r{info['revision']}",
                        summary=f"{clock(info['seconds'])}, {info['excerpt']}", matched=True, **({"made_from": source["uri"]} if source.get("uri") else {}))

    def things(query: fm.Query) -> list[dict]:
        if not query.wants("script"):
            return []
        if query.id:
            try:
                return [row(library.view(query.id))]
            except DomainError:
                return []
        return [row(item) for item in library.listing(query.text, query.limit)["items"]]

    def preview(ref: fm.Ref):
        try:
            return [fm.text(library.text(ref.id), format="markdown")]
        except DomainError:
            return None

    def material(ref: fm.Ref, wanted: str):
        try:
            return fm.content(library.text(ref.id, "plain" if wanted == "text/plain" else "markdown"))
        except DomainError:
            return None

    fm.install_fastapi(app, "hyde", things=things, preview=preview, material=material)


# ---------------------------------------------------------------------- pages
def script_routes(library: ScriptLibrary, rehearsals: Rehearsals, owner) -> APIRouter:
    router = APIRouter(prefix="/api/scripts", dependencies=[Depends(owner)])

    @router.get("")
    def listing(query: str = Query("", max_length=200), limit: int = Query(100, ge=1, le=200)):
        return library.listing(query, limit)

    @router.post("")
    def create(data: ScriptCreate):
        return library.view(created(library, data)["id"], private=True)

    @router.post("/upload")
    async def upload(request: Request, name: str = Query(min_length=1, max_length=200)):
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > MAX_FILE:
                raise DomainError("script_document", 413)
            body.extend(part)

        def keep():
            with TemporaryDirectory(prefix="hyde-") as folder:
                file = Path(folder) / ("document" + Path(name).suffix.lower())
                file.write_bytes(body)
                title, text = read_document(file, Path(name).name)
            return library.view(library.create(text, title=title, source={"title": Path(name).name})["id"], private=True)

        return await run_in_threadpool(keep)

    @router.get("/{script_id}")
    def read(script_id: str):
        return library.view(script_id, private=True)

    def shown(script_id: str) -> dict:
        return library.view(script_id, private=True)

    @router.patch("/{script_id}")
    def patch(script_id: str, data: ScriptPatch):
        if data.text is not None:
            library.rewrite(script_id, data.text, revision=data.revision)
        given = data.model_fields_set & {"title", "lang", "target_s"}
        if given:
            library.settings(script_id, title=data.title, lang=data.lang, target_s=(data.target_s or None) if "target_s" in given else False,
                             revision=data.revision if data.text is None else None)
        return shown(script_id)

    @router.post("/{script_id}/blocks")
    def add(script_id: str, data: BlockNew):
        library.add_block(script_id, data.text, kind=data.kind, after=data.after)
        return shown(script_id)

    @router.put("/{script_id}/blocks/{block_id}")
    def edit(script_id: str, block_id: str, data: BlockPatch):
        library.edit_block(script_id, block_id, text=data.text, kind=data.kind, revision=data.revision)
        return shown(script_id)

    @router.put("/{script_id}/sentence")
    def sentence(script_id: str, data: Sentence):
        library.replace_sentence(script_id, data.block, data.index, data.text)
        return shown(script_id)

    @router.post("/{script_id}/undo")
    def undo(script_id: str, revision: int | None = None):
        library.undo(script_id, revision=revision)
        return shown(script_id)

    @router.delete("/{script_id}")
    def delete(script_id: str):
        return library.delete(script_id)

    @router.post("/{script_id}/restore")
    def restore(script_id: str):
        library.restore(script_id)
        return shown(script_id)

    @router.get("/{script_id}/file")
    def file(script_id: str, format: Literal["md", "txt"] = "md"):
        from urllib.parse import quote

        text = library.text(script_id, "plain" if format == "txt" else "markdown")
        name = quote(f"{library.view(script_id)['title'][:80]}.{format}")
        return Response(text, media_type="text/markdown" if format == "md" else "text/plain",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})

    @router.post("/{script_id}/rehearsals")
    def start(script_id: str):
        return rehearsals.start(script_id)

    @router.delete("/{script_id}/rehearsals/{rehearsal_id}")
    def forget(script_id: str, rehearsal_id: str):
        return library.forget(script_id, rehearsal_id)

    @router.post("/rehearsals/{key}/speech")
    async def speech(key: str, request: Request, start_ms: int = Query(ge=0), end_ms: int = Query(ge=0)):
        mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if mime not in RECORDING_SUFFIXES:
            raise DomainError("invalid_recording", 415)
        sound = bytearray()
        async for part in request.stream():
            if len(sound) + len(part) > MAX_RECORDING_BYTES:
                raise DomainError("recording_too_large", 413)
            sound.extend(part)
        if not sound:
            raise DomainError("invalid_recording", 422)
        return await run_in_threadpool(rehearsals.hear, key, start_ms, end_ms, sound=bytes(sound), mime=mime)

    @router.post("/rehearsals/{key}/move")
    def move(key: str, data: Placed):
        item = rehearsals.get(key)
        with item["lock"]:
            return {"place": item["follower"].move(data.block, data.index)}

    @router.post("/rehearsals/{key}/finish")
    def finish(key: str, data: Finished):
        return rehearsals.finish(key, data.seconds, data.keep)

    return router


__all__ = ["KINDS", "Rehearsals", "install_materials", "read_document", "script_proposals", "script_routes", "script_tools"]
