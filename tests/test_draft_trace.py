from contextlib import closing
import json
import sqlite3
import sys

from fastapi.testclient import TestClient
import httpx
import pytest

from hyde_hoard import DEFAULT_PORT, __main__ as cli
from hyde_hoard.api import create_app
from hyde_hoard.clients import HubModel
from hyde_hoard.errors import DomainError

from .doubles import DorianDouble, ModelDouble, release_check, sheet


PORT = 17931
TASK = "Dame ideas para una reunión."
ADVICE = "Dame dos consejos para una reunión."
PRIVATE = "synthetic-discard-canary"
HEADERS = {"X-Hoard-Request": "1"}


def rows(app):
    path = app.state.conversation.audit.path
    with closing(sqlite3.connect(path)) as db:
        return db.execute("""
            SELECT turn_id, attempt, code, rule, form, item_count, has_quoted_phrase, length_chars
            FROM draft_attempt_discards ORDER BY seq
        """).fetchall()


def reply(app, message=TASK, **options):
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", client=("127.0.0.1", 5000)) as client:
        client.get("/api/session")
        client.put("/api/enable", headers=HEADERS, json={"enabled": True}).raise_for_status()
        return client.post("/api/reply", headers=HEADERS, json={"message": message, **options})


def make_app(tmp_path, model, dorian=None):
    return create_app(tmp_path / "data", port=PORT, model=model, dorian=dorian or DorianDouble(), token="test-token")


@pytest.mark.parametrize(("message", "raw", "rule", "shape"), [
    (ADVICE, {"kind": "answer", "text": f"Habla de «{PRIVATE}»."},
     "advice_list_shape", ("prose", 1, 1, len(f"Habla de «{PRIVATE}»."))),
    (ADVICE, ["Define una meta.", "Elige el sitio."],
     "advice_list_shape", ("list", 2, 0, len("Define una meta.Elige el sitio."))),
    (ADVICE, {"kind": "answer", "items": ["Define una meta."]},
     "advice_list_count", ("list", 1, 0, len("Define una meta."))),
    (ADVICE, {"kind": "answer", "items": ["Define una meta.", 3]},
     "advice_list_shape", ("list", 2, 0, len("Define una meta."))),
    (ADVICE, {"kind": "answer", "items": ["Define una meta.", "Y luego"]},
     "advice_list_item", ("list", 2, 0, len("Define una meta.Y luego"))),
    ("Dame doce consejos.", {"kind": "answer", "items": [("x" * 270) + "."] * 12},
     "advice_list_length", ("list", 12, 0, 271 * 12)),
    (TASK, {"kind": "wrong", "text": "| A | B |\n| --- | --- |\n| Yo | hablo |"},
     "draft_schema", ("table", 1, 0, len("| A | B |\n| --- | --- |\n| Yo | hablo |"))),
    (TASK, {"kind": "answer", "text": ""}, "draft_empty", ("prose", 0, 0, 0)),
    (TASK, {"kind": "answer", "text": "Abre el documento (sin cerrar"},
     "draft_incomplete", ("prose", 1, 0, len("Abre el documento (sin cerrar"))),
    ("Ayúdame a preparar dos pasos para una reunión.", {"kind": "answer", "text": "1. Define el objetivo."},
     "draft_count", ("list", 1, 0, len("1. Define el objetivo."))),
    ("Organiza una agenda para una reunión de 20 minutos.", {"kind": "answer", "blocks": [
        {"minutes": 1, "action": "Abre."}, {"minutes": 19, "action": "Cierra."},
    ]}, "draft_agenda", ("list", 2, 0, len("Abre.Cierra."))),
])
def test_draft_trace_generation_rules(tmp_path, message, raw, rule, shape):
    model = ModelDouble()
    model.behavior = lambda _: raw
    app = make_app(tmp_path, model)

    result = reply(app, message).raise_for_status().json()

    assert not model.reviews
    assert rows(app) == [(result["id"], n, "invalid_reply", rule, *shape) for n in (1, 2)]


@pytest.mark.parametrize(("raw", "check", "code", "rule"), [
    ({"kind": "memory", "text": "Se me ocurrió."}, None, "memory_redirect", "draft_memory"),
    ({"kind": "answer", "text": "Recuerdo aquel detalle."}, None, "memory_redirect", "local_memory"),
    ({"kind": "answer", "text": "Aquella agenda era sencilla."}, release_check(autobiography="present"),
     "memory_redirect", "autobiography"),
    ({"kind": "answer", "text": "Compara las dos notas."}, release_check(autobiography="uncertain"),
     "invalid_reply", "autobiography_uncertain"),
    ({"kind": "answer", "text": "Compara las dos notas."}, release_check(identity_conflict="uncertain"),
     "invalid_reply", "identity_conflict"),
    ({"kind": "answer", "text": "Compara las dos notas."}, release_check(source_attribution="uncertain"),
     "invalid_reply", "source_attribution_uncertain"),
    ({"kind": "answer", "text": "Compara las dos notas."}, release_check(source_attribution="present"),
     "unsupported_citation", "source_attribution"),
    ({"kind": "answer", "text": "Compara las dos notas [1]."}, release_check(),
     "unsupported_citation", "citation_marker"),
    ({"kind": "answer", "text": "Compara las dos notas."}, {"wrong": True}, "invalid_reply", "verdict_schema"),
])
def test_draft_trace_keeps_the_specific_redirect_or_review_rule(tmp_path, raw, check, code, rule):
    model = ModelDouble()
    model.behavior = lambda _: raw
    if check is not None:
        model.review_behavior = lambda _: check
    app = make_app(tmp_path, model)

    result = reply(app).raise_for_status().json()

    assert rows(app) == [(result["id"], n, code, rule, "prose", 1, 0, len(raw["text"])) for n in (1, 2)]


@pytest.mark.parametrize("message,available,rule", [
    (TASK, False, "model_output"), (ADVICE, True, "advice_model_output"),
])
def test_draft_trace_keeps_partial_provider_payload_if_available(tmp_path, message, available, rule):
    def mock(request):
        title = json.loads(request.content)["json"]["title"]
        if title == "InputCheck":
            return httpx.Response(200, json={"ok": True, "json": {"memory_request": "absent", "task_request": True}})
        assert title in {"Draft", "CountedAdviceDraft"}
        return httpx.Response(200, json={
            "ok": True, "completed": False, "finish_reason": "length",
            "json": {"items": [f"Di «{PRIVATE}»"]} if available else None,
        })

    app = make_app(tmp_path, HubModel("http://127.0.0.1:17942", None, httpx.MockTransport(mock)))

    result = reply(app, message).raise_for_status().json()

    shape = ("list", 1, 1, len(f"Di «{PRIVATE}»")) if available else ("unavailable", 0, 0, 0)
    assert rows(app) == [(result["id"], n, "invalid_reply", rule, *shape) for n in (1, 2)]


def test_draft_trace_review_transport_survives_terminal_error(tmp_path):
    model = ModelDouble()
    model.behavior = lambda _: {"kind": "answer", "text": "Define una meta."}

    def unavailable(_):
        raise DomainError("model_unavailable", 503)

    model.review_behavior = unavailable
    app = make_app(tmp_path, model)

    result = reply(app)

    assert result.status_code == 503
    _, n, code, rule, *shape = rows(app).pop()
    assert (n, code, rule, *shape) == (1, "model_unavailable", "model_response", "prose", 1, 0, 16)


@pytest.mark.parametrize("text,form,count", [
    (f"Recuerdo «{PRIVATE}».", "prose", 1),
    (f"1. Recuerdo «{PRIVATE}».\n2. Describe el contexto.", "list", 2),
    (f"| Persona | Acción |\n| --- | --- |\n| Yo | Recuerdo «{PRIVATE}» |", "table", 1),
])
@pytest.mark.parametrize("capture", [False, True])
def test_draft_trace_text_is_written_only_by_isolated_capture(tmp_path, monkeypatch, text, form, count, capture):
    model = ModelDouble()
    model.behavior = lambda _: {"kind": "answer", "text": text, "unrelated": "ignored-provider-field"}
    # Keep the observed shape even when an unexpected provider field invalidates the schema.
    output = tmp_path / "captures"
    if capture:
        monkeypatch.setenv("HYDE_DEBUG_DISCARDED_DRAFTS_DIR", str(output))
    else:
        monkeypatch.delenv("HYDE_DEBUG_DISCARDED_DRAFTS_DIR", raising=False)
    app_result = []
    monkeypatch.setattr(cli, "production_clients", lambda *args, **kwargs: (DorianDouble(), model))
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kwargs: app_result.append(app))
    monkeypatch.setattr(sys, "argv", ["hyde", "--isolated-qa", "--port", str(PORT),
                                      "--data-dir", str(tmp_path / "data")])

    assert cli.main() == 0
    app, = app_result
    result = reply(app).raise_for_status().json()

    assert rows(app) == [(result["id"], n, "invalid_reply", "draft_schema", form, count, 1, len(text))
                         for n in (1, 2)]
    files_with_text = [file for file in tmp_path.rglob("*") if file.is_file()
                       and PRIVATE.encode() in file.read_bytes()]
    if not capture:
        assert files_with_text == [] and not output.exists()
        return
    assert {file.parent for file in files_with_text} == {output}
    assert {file.name for file in files_with_text} == {f"{result['id']}-{n}.json" for n in (1, 2)}
    for file in files_with_text:
        assert json.loads(file.read_text(encoding="utf-8"))["text_parts"] == [text]
        assert "ignored-provider-field" not in file.read_text(encoding="utf-8")


def test_draft_trace_environment_alone_cannot_enable_capture(tmp_path, monkeypatch):
    output = tmp_path / "captures"
    monkeypatch.setenv("HYDE_DEBUG_DISCARDED_DRAFTS_DIR", str(output))
    model = ModelDouble()
    model.behavior = lambda _: {"kind": "answer", "text": f"Recuerdo {PRIVATE}."}
    apps = []
    monkeypatch.setattr(cli, "production_clients", lambda *args, **kwargs: (DorianDouble(), model))
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kwargs: apps.append(app))
    monkeypatch.setattr(sys, "argv", ["hyde", "--port", str(PORT), "--data-dir", str(tmp_path / "data")])

    assert cli.main() == 0
    reply(apps[0]).raise_for_status()

    assert rows(apps[0]) and not output.exists()
    assert all(PRIVATE.encode() not in file.read_bytes() for file in tmp_path.rglob("*") if file.is_file())


@pytest.mark.parametrize("invalid", ["default_port", "implicit_port", "implicit_data", "relative", "inside", "nonempty"])
def test_draft_trace_refuses_non_isolated_capture_at_startup(tmp_path, monkeypatch, invalid):
    data = tmp_path / "data"
    output = tmp_path / "captures"
    if invalid == "nonempty":
        data.mkdir()
        (data / "existing").write_text("existing", encoding="utf-8")
    if invalid == "inside":
        output = data / "captures"
    monkeypatch.setenv("HYDE_DEBUG_DISCARDED_DRAFTS_DIR", "relative" if invalid == "relative" else str(output))
    args = ["hyde", "--isolated-qa"]
    if invalid != "implicit_port":
        args += ["--port", str(DEFAULT_PORT if invalid == "default_port" else PORT)]
    if invalid != "implicit_data":
        args += ["--data-dir", str(data)]
    monkeypatch.setattr(sys, "argv", args)

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 2
    assert not output.exists()


@pytest.mark.parametrize(("point", "expected_code", "expected_rule"), [
    ("generation", "disabled", "draft_disabled"),
    ("release", "disabled", "publication_access"),
    ("fingerprint", "persona_changed", "publication_fingerprint_changed"),
    ("sheet", "invalid_persona", "publication_sheet_changed"),
])
def test_draft_trace_records_candidates_lost_to_a_publication_guard(tmp_path, point, expected_code, expected_rule):
    model, dorian = ModelDouble(), DorianDouble()
    app = make_app(tmp_path, model, dorian)
    candidate = "Define una meta."

    def generate(_):
        if not rows(app):
            if point == "generation":
                app.state.conversation.enable(False)
            elif point == "fingerprint":
                dorian.sheets["owner"] = sheet(version=2, phrase="Al grano.")
            elif point == "sheet":
                dorian.sheets["owner"]["traits"][0]["examples"][0]["text"] = "Changed by the double."
        return {"kind": "answer", "text": candidate}

    def review(_):
        if point == "release":
            app.state.conversation.enable(False)
        return release_check()

    model.behavior, model.review_behavior = generate, review
    result = reply(app)

    assert result.status_code == {"generation": 409, "release": 409, "fingerprint": 200, "sheet": 502}[point]
    _, attempt, code, rule, *shape = rows(app).pop()
    assert (attempt, code, rule, *shape) == (1, expected_code, expected_rule, "prose", 1, 0, len(candidate))


@pytest.mark.parametrize(("stage", "code", "rule", "status"), [
    ("generation", "model_unavailable", "draft_transport", 503),
    ("generation", "unsupported_citation", "draft_validation", 200),
    ("candidate", "disclosure_required", "draft_identity_conflict", 403),
])
def test_draft_trace_records_pre_review_errors_even_without_a_published_turn(tmp_path, stage, code, rule, status):
    model = ModelDouble()
    candidate = "I am not a digital double."

    def generate(_):
        if stage == "generation":
            raise DomainError(code, 503 if code == "model_unavailable" else 502)
        return {"kind": "answer", "text": candidate}

    model.behavior = generate
    app = make_app(tmp_path, model)
    result = reply(app, audience="third_party", lang="en")

    assert result.status_code == status
    assert not model.reviews
    shape = ("prose", 1, 0, len(candidate)) if stage == "candidate" else ("unavailable", 0, 0, 0)
    n = 2 if status == 200 else 1
    assert [row[1:] for row in rows(app)] == [(i, code, rule, *shape) for i in range(1, n + 1)]


def test_draft_trace_keeps_discard_when_a_retry_succeeds(tmp_path):
    model = ModelDouble()
    rejected = f"Recuerdo «{PRIVATE}»."
    drafts = iter([{"kind": "answer", "items": [rejected]},
                   {"kind": "answer", "items": ["Define la meta.", "Elige el sitio."]}])
    model.behavior = lambda _: next(drafts)
    app = make_app(tmp_path, model)

    result = reply(app, ADVICE).raise_for_status().json()

    assert result["text"] == "1. Define la meta.\n2. Elige el sitio."
    assert rows(app) == [(result["id"], 1, "invalid_reply", "advice_list_count", "list", 1, 1, len(rejected))]


def test_draft_trace_explicit_factory_path_without_environment_cannot_write_text(tmp_path, monkeypatch):
    monkeypatch.delenv("HYDE_DEBUG_DISCARDED_DRAFTS_DIR", raising=False)
    model = ModelDouble()
    model.behavior = lambda _: {"kind": "answer", "text": f"Recuerdo {PRIVATE}."}
    capture = tmp_path / "captures"
    app = create_app(tmp_path / "data", port=PORT, model=model, dorian=DorianDouble(), token="test-token",
                     draft_capture_dir=capture)

    reply(app).raise_for_status()

    assert rows(app) and not capture.exists()
    assert all(PRIVATE.encode() not in file.read_bytes() for file in tmp_path.rglob("*") if file.is_file())


def test_draft_trace_factory_rejects_capture_on_default_port(tmp_path, monkeypatch):
    capture = tmp_path / "captures"
    data = tmp_path / "data"
    monkeypatch.setenv("HYDE_DEBUG_DISCARDED_DRAFTS_DIR", str(capture))

    with pytest.raises(ValueError, match="alternate --port"):
        create_app(data, draft_capture_dir=capture)

    assert not data.exists() and not capture.exists()
