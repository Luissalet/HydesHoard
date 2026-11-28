import json

import httpx
import pytest

from hyde_hoard.clients import DorianTools, HubModel, local_url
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


def test_real_archive_port_is_rejected_before_connecting(tmp_path):
    credential = tmp_path / "demo-agent.json"
    credential.write_text(json.dumps({"url": "http://127.0.0.1:8741", "token": "fake-dorian-bearer"}))

    def unexpected(request):
        raise AssertionError("Hyde must never contact the personal archive port")

    with pytest.raises(DomainError, match="persona_denied"):
        DorianTools(credential, httpx.MockTransport(unexpected)).call("read_persona_sheet", "owner")
