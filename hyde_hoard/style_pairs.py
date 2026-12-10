"""Style judgments that Dorian asks for (``compare_style_pair``).

Dorian sends the owner's literal excerpts and two replies by reference. Hyde reads the two replies (Dorian's own
``read_comparison_input`` for its items, Atlas for files), asks the local model which reply is closer to the excerpts,
files the judgment as a JSON file in the Atlas project of the request and answers with a receipt that points to that
exact file revision. The same request id always gives the same receipt (``family_delivery_get``).
"""

import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import threading
from typing import Callable, Literal

import httpx
from pydantic import Field

from .clients import local_url
from .errors import DomainError
from .hoard_link import fam_open, family
from .models import StrictModel

OPERATION = "compare_style_pair"
JUDGMENT = {
    "type": "object",
    "properties": {"chosen": {"type": "string", "enum": ["left", "right", "tie"]}, "reason": {"type": "string"}},
    "required": ["chosen", "reason"],
}
INSTRUCTIONS = (
    "You compare two replies against literal excerpts written by one person. Choose the reply whose wording, "
    "rhythm, register, humor and turns of phrase are closer to the excerpts: left, right, or tie when neither is "
    "closer. Judge style only, not facts or quality. Give the reason in one or two short sentences, in the language "
    "of the excerpts. Answer with a JSON object {\"chosen\": \"left\"|\"right\"|\"tie\", \"reason\": \"...\"}."
)
MAX_TEXT = 6000


class Ref(StrictModel):
    uri: str = Field(min_length=1, max_length=2000)
    revision: str = Field(max_length=300)
    locator: str | None = Field(default=None, max_length=500)


class Example(StrictModel):
    source: Ref
    excerpt: str = Field(max_length=8000)


class Pair(StrictModel):
    left: Ref
    right: Ref


class StylePayload(StrictModel):
    prompt: str = Field(default="", max_length=4000)
    examples: list[Example] = Field(default_factory=list, max_length=50)
    variants: Pair


class StyleRequest(StrictModel):
    v: Literal[1]
    request_id: str = Field(min_length=1, max_length=200)
    flow_id: str = Field(min_length=1, max_length=200)
    origin: Ref
    scope: dict[str, str]
    project: Ref
    payload: StylePayload


class DeliveryQuery(StrictModel):
    request_id: str = Field(min_length=1, max_length=200)


class Unavailable(Exception):
    def __init__(self, code: str, retryable: bool = True):
        super().__init__(code)
        self.code, self.retryable = code, retryable


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def failure(request_id: str, code: str, retryable: bool = False) -> dict:
    return {"status": "failed", "request_id": request_id, "code": code, "retryable": retryable}


class DorianInputs:
    """Reads a variant through Dorian's own agent call, with a grant the owner gives Hyde in Dorian (Agents, scope
    "evidence.read", one per space). Dorian does not take calls through the hub, so the grant is the only way in.
    The credential file is ``<dir>/<space>.json`` with ``{"url", "token"}``, the format Dorian's grants use."""

    def __init__(self, folder: Path, transport: httpx.BaseTransport | None = None):
        self.folder = folder
        self.transport = transport

    def read(self, space: str, request_id: str, ref: dict) -> str:
        path = self.folder / f"{space}.json"
        try:
            credential = json.loads(path.read_text(encoding="utf-8-sig"))
            root, token = local_url(credential["url"]), credential["token"]
        except (OSError, ValueError, TypeError, KeyError):
            raise Unavailable("dorian_grant_missing") from None
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, transport=self.transport) as client:
                answer = client.post(root + "/agent/call", headers={"Authorization": f"Bearer {token}"},
                                     json={"tool": "read_comparison_input",
                                           "arguments": {"request_id": request_id, "ref": ref}},
                                     timeout=httpx.Timeout(10, connect=2))
        except httpx.HTTPError:
            raise Unavailable("dorian_unavailable") from None
        if answer.status_code in (401, 403):
            raise Unavailable("dorian_grant_refused")
        if answer.status_code == 404:
            raise Unavailable("comparison_input_missing", retryable=False)
        try:
            item = answer.json()
        except ValueError:
            item = None
        text = item.get("text") if isinstance(item, dict) and answer.status_code == 200 else None
        if not isinstance(text, str):
            raise Unavailable("dorian_unavailable")
        return text


def atlas_text(call: Callable, ref: dict) -> str:
    address = fam_open.parse(ref["uri"])
    answer = call("atlas", "atlas_file_preview", {"file_id": address["id"], "revision": ref["revision"]}, timeout=10)
    result = answer.get("result") if isinstance(answer, dict) else None
    if not isinstance(answer, dict) or not answer.get("ok") or not isinstance(result, dict):
        raise Unavailable("atlas_unavailable")
    if result.get("state") not in ("ready", "partial") or not isinstance(result.get("text"), str):
        raise Unavailable("comparison_input_missing", retryable=False)
    return result["text"]


def atlas_upload(call: Callable, project_id: str, name: str, data: bytes, upload_id: str) -> dict:
    answer = call("atlas", "atlas_file_upload", {
        "project_id": project_id, "upload_id": upload_id, "name": name, "size": len(data), "offset": 0,
        "data": base64.b64encode(data).decode("ascii"),
    }, timeout=20)
    result = answer.get("result") if isinstance(answer, dict) else None
    file = result.get("file") if isinstance(result, dict) else None
    if not isinstance(answer, dict) or not answer.get("ok") or not isinstance(file, dict) or not file.get("id"):
        error = str((answer or {}).get("error") or (result or {}).get("error") or "") if isinstance(answer, dict) else ""
        raise Unavailable("atlas_project_access" if "member" in error else "atlas_unavailable")
    digest = sha256(data).hexdigest()
    revision = file.get("revision") or "sha256:" + digest
    if revision != "sha256:" + digest:
        raise Unavailable("atlas_revision_changed")
    return {"uri": file.get("uri") or f"hoard://atlas/file/{file['id']}", "revision": revision}


class StylePairs:
    """Receipts by request id in ``style-pairs.sqlite3``; the work runs in a background thread and a pending receipt
    left by a restart is picked up again by the next ``family_delivery_get``."""

    def __init__(self, data_dir: Path, model, *, call: Callable | None = None, inputs: DorianInputs | None = None,
                 background: bool = True):
        self.path = data_dir / "style-pairs.sqlite3"
        self.model = model
        self.call = call or family.call
        folder = os.environ.get("HYDE_DORIAN_COMPARISON_DIR")
        self.inputs = inputs or DorianInputs(Path(folder) if folder else data_dir / "dorian-comparisons")
        self.background = background
        self._running: set[str] = set()
        self._lock = threading.Lock()
        data_dir.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS deliveries(request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                          envelope TEXT NOT NULL, receipt TEXT NOT NULL, updated_at TEXT NOT NULL)""")

    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _row(self, request_id: str):
        with self._db() as db:
            return db.execute("SELECT * FROM deliveries WHERE request_id=?", (request_id,)).fetchone()

    def _save(self, request_id: str, receipt: dict) -> dict:
        with self._db() as db:
            db.execute("UPDATE deliveries SET receipt=?, updated_at=? WHERE request_id=?",
                       (canonical(receipt), datetime.now(timezone.utc).isoformat(), request_id))
        return receipt

    def receive(self, request: StyleRequest) -> dict:
        envelope = request.model_dump(exclude_none=True)
        fingerprint = sha256(canonical(envelope).encode()).hexdigest()
        pending = {"status": "pending", "request_id": request.request_id}
        with self._db() as db:
            db.execute("""INSERT OR IGNORE INTO deliveries(request_id, fingerprint, envelope, receipt, updated_at)
                          VALUES (?, ?, ?, ?, ?)""", (request.request_id, fingerprint, canonical(envelope),
                                                      canonical(pending), datetime.now(timezone.utc).isoformat()))
        row = self._row(request.request_id)
        if row["fingerprint"] != fingerprint:
            return failure(request.request_id, "request_mismatch")
        receipt = json.loads(row["receipt"])
        if receipt["status"] == "failed" and receipt.get("retryable"):
            receipt = self._save(request.request_id, pending)
        return self._resume(request.request_id, receipt)

    def delivery_get(self, request_id: str) -> dict:
        row = self._row(request_id)
        if row is None:
            return {"status": "missing", "request_id": request_id}
        return self._resume(request_id, json.loads(row["receipt"]))

    def _resume(self, request_id: str, receipt: dict) -> dict:
        if receipt["status"] != "pending":
            return receipt
        with self._lock:
            if request_id in self._running:
                return receipt
            self._running.add(request_id)
        if not self.background:
            return self._work(request_id)
        threading.Thread(target=self._work, args=(request_id,), name="hyde-style-pair", daemon=True).start()
        return receipt

    def _work(self, request_id: str) -> dict:
        try:
            envelope = json.loads(self._row(request_id)["envelope"])
            try:
                receipt = self._judge(envelope)
            except Unavailable as error:
                receipt = failure(request_id, error.code, error.retryable)
            except DomainError as error:
                receipt = failure(request_id, error.code, error.status >= 500)
            except Exception:  # noqa: BLE001 - a receipt always ends the request
                receipt = failure(request_id, "judgment_failed", True)
            return self._save(request_id, receipt)
        finally:
            with self._lock:
                self._running.discard(request_id)

    def _text(self, envelope: dict, ref: dict) -> str:
        address = fam_open.parse(ref["uri"])
        if not address:
            raise Unavailable("comparison_input_missing", retryable=False)
        if address["app"] == "dorian":
            text = self.inputs.read(envelope["scope"].get("sphere", "personal"), envelope["request_id"], ref)
        elif address["app"] == "atlas" and address["kind"] == "file":
            text = atlas_text(self.call, ref)
        else:
            raise Unavailable("comparison_input_unsupported", retryable=False)
        return text[:MAX_TEXT]

    def _judge(self, envelope: dict) -> dict:
        if self.model is None:
            raise Unavailable("model_unavailable")
        payload, request_id = envelope["payload"], envelope["request_id"]
        project = fam_open.parse(envelope["project"]["uri"])
        if not project or (project["app"], project["kind"]) != ("atlas", "project") or not project["id"]:
            raise Unavailable("atlas_project_missing", retryable=False)
        texts = {side: self._text(envelope, ref) for side, ref in payload["variants"].items()}
        question = {
            "question": payload.get("prompt", ""),
            "excerpts": [item["excerpt"][:MAX_TEXT] for item in payload.get("examples", [])],
            "left": texts["left"], "right": texts["right"],
        }
        draft = self.model.draft([
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": json.dumps(question, ensure_ascii=False)},
        ], JUDGMENT, timeout_s=90, max_tokens=700)
        chosen, reason = draft.get("chosen"), draft.get("reason")
        if chosen not in ("left", "right", "tie") or not isinstance(reason, str) or not reason.strip():
            raise Unavailable("invalid_judgment")
        record = {
            "v": 1, "kind": "style_judgment", "judge": "hyde", "request_id": request_id,
            "flow_id": envelope["flow_id"], "origin": envelope["origin"], "project": envelope["project"],
            "prompt": payload.get("prompt", ""), "examples": [item["source"] for item in payload.get("examples", [])],
            "variants": payload["variants"], "chosen": chosen, "reason": reason.strip(),
        }
        data = json.dumps(record, ensure_ascii=True, sort_keys=True, indent=1).encode("ascii")
        digest = sha256(data).hexdigest()
        ref = atlas_upload(self.call, project["id"], f"hyde-style-judgment-{digest[:12]}.json", data,
                           sha256(f"hyde:{OPERATION}:{request_id}:{digest}".encode()).hexdigest())
        return {
            "status": "done", "request_id": request_id, "result": ref, "outputs": [ref],
            "details": {
                "chosen": chosen, "reason": record["reason"], "variants": payload["variants"],
                "comparison": {"file": ref, "mime": "application/json", "sha256": digest, "size_bytes": len(data)},
            },
        }

