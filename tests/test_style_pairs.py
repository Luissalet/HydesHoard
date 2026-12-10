import base64
from hashlib import sha256
import json

import httpx
from fastapi.testclient import TestClient

from hyde_hoard.api import create_app
from hyde_hoard.style_pairs import DorianRoute

AGENT = {"Authorization": "Bearer style-pair-test-token"}
LEFT = {"uri": "hoard://dorian/turn/synthetic-left", "revision": "r-left"}
RIGHT = {"uri": "hoard://atlas/file/synthetic-right", "revision": "sha256:" + "b" * 64}


class Model:
    def __init__(self):
        self.messages = []

    def draft(self, messages, schema, **_):
        self.messages.append(messages)
        return {"chosen": "left", "reason": "La izquierda corta las frases igual que los ejemplos."}


def envelope(request_id="synthetic-style-1"):
    return {
        "v": 1, "request_id": request_id, "flow_id": request_id,
        "origin": {"uri": "hoard://dorian/card/synthetic-card", "revision": "r-card"},
        "scope": {"sphere": "demo", "project": "synthetic-project"},
        "project": {"uri": "hoard://atlas/project/synthetic-project", "revision": "p1"},
        "payload": {"prompt": "Pregunta inventada.", "variants": {"left": LEFT, "right": RIGHT},
                    "examples": [{"source": {"uri": "hoard://dorian/source/s1", "revision": "d1"},
                                  "excerpt": "Bueno, vamos por partes."}]},
    }


def setup(tmp_path, dorian_down=False):
    """No grant file and no Atlas membership: Dorian's family route answers for its own request."""
    model, files, calls = Model(), {}, []

    def call(app, tool, args, **_):
        calls.append((app, tool))
        raise AssertionError("a request Dorian sent never reaches Atlas directly")

    def dorian(request):
        if dorian_down:
            raise httpx.ConnectError("down")
        body = json.loads(request.content)
        assert request.url.path == "/family/comparisons/call" and request.headers["X-Hoard-App"] == "hyde"
        assert "Authorization" not in request.headers and body["request_id"] == "synthetic-style-1"
        tool, args = body["tool"], body["arguments"]
        calls.append(("dorian", tool))
        if tool == "read_comparison_input":
            assert args == {"ref": LEFT}
            return httpx.Response(200, json={"ok": True, "result": {"ref": LEFT, "kind": "turn",
                                                                    "text": "Bueno, vamos por partes, sin prisa."}})
        if tool == "atlas_file_preview":
            assert args == {"file_id": "synthetic-right", "revision": RIGHT["revision"]}
            return httpx.Response(200, json={"ok": True, "result": {"state": "ready", "text": "Pues mira, depende."}})
        assert tool == "atlas_file_upload" and args["project_id"] == "synthetic-project"
        data = base64.b64decode(args["data"])
        files[args["upload_id"]] = data
        return httpx.Response(200, json={"ok": True, "result": {"ok": True, "file": {
            "id": "judgment-1", "uri": "hoard://atlas/file/judgment-1", "revision": "sha256:" + sha256(data).hexdigest()}}})

    app = create_app(tmp_path, port=17932, token="style-pair-test-token", model=model)
    pairs = app.state.style_pairs
    pairs.call, pairs.background = call, False
    pairs.inputs = DorianRoute("http://127.0.0.1:8741", transport=httpx.MockTransport(dorian))
    client = TestClient(app, base_url="http://127.0.0.1:17932", client=("127.0.0.1", 5000))
    return client, model, files, calls


def tool(client, name, arguments):
    return client.post("/api/agent/call", headers=AGENT, json={"name": name, "arguments": arguments}).raise_for_status().json()


def test_style_pair_is_judged_filed_in_atlas_and_kept_by_request_id(tmp_path):
    client, model, files, calls = setup(tmp_path)
    with client:
        receipt = tool(client, "compare_style_pair", envelope())
        assert receipt["status"] == "done" and receipt["request_id"] == "synthetic-style-1"
        ref = receipt["result"]
        assert ref["uri"] == "hoard://atlas/file/judgment-1" and receipt["outputs"] == [ref]
        data, = files.values()
        record = json.loads(data)
        assert record["variants"] == {"left": LEFT, "right": RIGHT} and record["chosen"] == "left"
        assert ref["revision"] == "sha256:" + sha256(data).hexdigest()
        details = receipt["details"]
        assert details["chosen"] == "left" and details["reason"]
        assert details["comparison"] == {"file": ref, "mime": "application/json",
                                         "sha256": sha256(data).hexdigest(), "size_bytes": len(data)}
        question = json.loads(model.messages[0][1]["content"])
        assert question["left"].startswith("Bueno") and question["right"] == "Pues mira, depende."
        assert question["excerpts"] == ["Bueno, vamos por partes."]

        assert tool(client, "compare_style_pair", envelope()) == receipt
        assert tool(client, "family_delivery_get", {"request_id": "synthetic-style-1"}) == receipt
        assert len(model.messages) == 1 and calls.count(("dorian", "atlas_file_upload")) == 1
        assert not [app for app, _ in calls if app != "dorian"]
        changed = envelope()
        changed["payload"]["prompt"] = "Otra."
        assert tool(client, "compare_style_pair", changed)["code"] == "request_mismatch"
        assert tool(client, "family_delivery_get", {"request_id": "unknown"}) == {"status": "missing", "request_id": "unknown"}


def test_dorian_not_answering_fails_retryably_and_names_it(tmp_path):
    client, model, _, _ = setup(tmp_path, dorian_down=True)
    with client:
        receipt = tool(client, "compare_style_pair", envelope())
        assert receipt == {"status": "failed", "request_id": "synthetic-style-1", "code": "dorian_unavailable",
                           "retryable": True}
        assert model.messages == []
