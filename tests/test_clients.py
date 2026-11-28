import json

import httpx
import pytest

from hyde_hoard.clients import DorianTools, HubModel, local_url, production_clients
from hyde_hoard.errors import DomainError


@pytest.mark.parametrize("value", [
    "https://127.0.0.1:1", "http://198.51.100.1:12", "http://user@localhost:12",
    "http://127.0.0.1:12/path", "http://localhost:12?key=demo",
])
def test_clients_require_an_exact_loopback_origin(value):
    with pytest.raises(ValueError):
        local_url(value)


def test_dorian_bearer_and_demo_scope_checked_before_any_sheet(tmp_path):
    credential = tmp_path / "demo-agent.json"
    credential.write_text(json.dumps({"url": "http://127.0.0.1:17941", "token": "fake-dorian-bearer"}))
    calls = []
    status = {"space": "personal", "scopes": ["persona.owner.read"]}

    def handler(request):
        assert str(request.url) == "http://127.0.0.1:17941/agent/call"
        assert request.headers["authorization"] == "Bearer fake-dorian-bearer"
        data = json.loads(request.content)
        calls.append(data["tool"])
        if data["tool"] == "connection_status":
            return httpx.Response(200, json=status)
        assert data == {"tool": "read_persona_sheet", "arguments": {"audience": "owner"}}
        return httpx.Response(200, json={"schema_version": 1})

    client = DorianTools(credential, httpx.MockTransport(handler))
    with pytest.raises(DomainError, match="persona_denied"):
        client.call("read_persona_sheet", "owner")
    assert calls == ["connection_status"]
    status["space"] = "demo"
    with pytest.raises(DomainError, match="persona_denied"):
        client.call("read_persona_sheet", "third_party")
    assert client.call("read_persona_sheet", "owner") == {"schema_version": 1}


def test_model_uses_only_the_common_link_chat_route(tmp_path):
    token = tmp_path / "fake-hub-token"
    token.write_text("hub-fake-bearer")

    bodies = []

    def handler(request):
        assert str(request.url) == "http://127.0.0.1:17942/api/link/chat"
        assert request.headers["authorization"] == "Bearer hub-fake-bearer"
        body = json.loads(request.content)
        assert body["capability"] == "llm"
        assert body["json"] == {"type": "object"}
        bodies.append(body)
        return httpx.Response(200, json={"ok": True, "json": {"kind": "answer", "text": "Synthetic."}})

    model = HubModel("http://127.0.0.1:17942", token, httpx.MockTransport(handler))
    messages = [{"role": "user", "content": "Demo only"}]
    assert model.draft(messages, {"type": "object"}) == {"kind": "answer", "text": "Synthetic."}
    model.draft(messages, {"type": "object"}, timeout_s=15, max_tokens=256, effort="off")
    assert (bodies[0]["timeout_s"], bodies[0]["max_tokens"]) == (38, 450)
    assert "effort" not in bodies[0]
    assert (bodies[1]["timeout_s"], bodies[1]["max_tokens"], bodies[1]["effort"]) == (15, 256, "off")


@pytest.mark.parametrize("explicit_app_token", [False, True])
def test_model_sends_only_the_app_bearer(tmp_path, monkeypatch, explicit_app_token):
    monkeypatch.setenv("HOARD_HUB_URL", "http://127.0.0.1:17943")
    monkeypatch.delenv("HOARD_HUB_TOKEN_FILE", raising=False)
    monkeypatch.delenv("HYDE_TOKEN_FILE", raising=False)
    app_token = tmp_path / ("custom-token" if explicit_app_token else "mcp-token")
    if explicit_app_token:
        monkeypatch.setenv("HYDE_TOKEN_FILE", str(app_token))
    app_token.write_text("fake-app-token", encoding="utf-8")

    def handler(request):
        assert str(request.url) == "http://127.0.0.1:17943/api/link/chat"
        assert request.headers["authorization"] == "Bearer fake-app-token"
        return httpx.Response(200, json={"ok": True, "json": {"text": "Synthetic reply"}})

    _, model = production_clients(tmp_path)
    assert model.token_file == app_token
    client = HubModel(model.base_url, model.token_file, httpx.MockTransport(handler))
    assert client.draft([], {}) == {"text": "Synthetic reply"}
    monkeypatch.setenv("HOARD_HUB_TOKEN_FILE", str(tmp_path / "unused-hub-token"))
    assert production_clients(tmp_path)[1].token_file == app_token


def test_hub_401_is_reported_as_authorization_failure():
    def handler(request):
        return httpx.Response(401, json={"error": "family bearer token required"})

    client = HubModel("http://127.0.0.1:17943", None, httpx.MockTransport(handler))
    with pytest.raises(DomainError, match="hub_authorization_required"):
        client.draft([], {})


@pytest.mark.parametrize("completion", [
    {"finish_reason": "length"}, {"finish_reason": "max_tokens"}, {"completed": False},
])
def test_model_rejects_incomplete_provider_output_even_if_json_parses(completion):
    def handler(_):
        return httpx.Response(200, json={"ok": True, **completion, "json": {
            "kind": "answer", "text": "Una frase completa. Luego prepara (",
        }})

    model = HubModel("http://127.0.0.1:17943", None, httpx.MockTransport(handler))
    with pytest.raises(DomainError, match="invalid_reply"):
        model.draft([], {})


def test_chat_and_recall_share_the_process_client_without_sharing_bearers(tmp_path, monkeypatch):
    monkeypatch.setenv("HOARD_HUB_URL", "http://localhost:17943")
    monkeypatch.delenv("HYDE_TOKEN_FILE", raising=False)
    monkeypatch.delenv("HYDE_DORIAN_CREDENTIAL_FILE", raising=False)
    (tmp_path / "mcp-token").write_text("app-bearer", encoding="utf-8")
    (tmp_path / "dorian-credential.json").write_text(json.dumps({
        "url": "http://127.0.0.1:17941", "token": "demo-bearer",
    }), encoding="utf-8")
    paths = []

    def handler(request):
        paths.append((request.url.port, request.url.path))
        assert request.url.host == "127.0.0.1"
        if request.url.port == 17943:
            assert request.headers["Authorization"] == "Bearer app-bearer"
            assert request.extensions["timeout"]["read"] == 13
            return httpx.Response(200, json={"ok": True, "json": {"text": "Synthetic"}})
        assert request.headers["Authorization"] == "Bearer demo-bearer"
        assert request.extensions["timeout"]["connect"] == 2
        body = json.loads(request.content)
        if body["tool"] == "connection_status":
            return httpx.Response(200, json={"space": "demo", "scopes": ["persona.owner.read"]})
        return httpx.Response(200, json={"status": "unknown", "evidence": []})

    with httpx.Client(trust_env=False, transport=httpx.MockTransport(handler)) as pool:
        dorian, model = production_clients(tmp_path, client=pool)
        assert dorian.client is model.client is pool
        assert model.draft([], {}, timeout_s=6)["text"] == "Synthetic"
        assert dorian.call("recall_persona_memory", "owner", query="canal")["status"] == "unknown"
        assert model.draft([], {}, timeout_s=6)["text"] == "Synthetic"
        assert not pool.is_closed
    assert paths == [(17943, "/api/link/chat"), (17941, "/agent/call"),
                     (17941, "/agent/call"), (17943, "/api/link/chat")]


def test_real_archive_port_is_rejected_before_connecting(tmp_path):
    credential = tmp_path / "demo-agent.json"
    credential.write_text(json.dumps({"url": "http://127.0.0.1:8741", "token": "fake-dorian-bearer"}))

    def unexpected(request):
        raise AssertionError("Hyde must never contact the personal archive port")

    with pytest.raises(DomainError, match="persona_denied"):
        DorianTools(credential, httpx.MockTransport(unexpected)).call("read_persona_sheet", "owner")
