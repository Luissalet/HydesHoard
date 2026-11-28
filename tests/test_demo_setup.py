"""Exercise the owner setup and agent transport against a synthetic archive."""

from datetime import datetime, timedelta, timezone
import json
from uuid import UUID

from fastapi.testclient import TestClient
import httpx
import pytest

from hyde_hoard.api import create_app
from hyde_hoard.clients import DorianTools, production_clients
from hyde_hoard.demo_setup import (
    DEFAULT_DEMO_URL, GRANT_NAME, SCOPES, DemoSetup, _INFERENCE, _PREFIX, _REST, _SOURCES, _STUDY, _WORK,
)
from hyde_hoard.errors import DomainError


def identifier(number):
    return str(UUID(int=number))


class Archive:
    def __init__(self):
        self.archive = {"version": 1, "format": "selfhoard.archive", "sources": [], "claims": [], "events": []}
        self.reflection = {"profile": {"consent": False, "life_status": "living", "name": ""},
                           "revision": "initial", "conversations": [], "cards": []}
        self.permissions = {audience: {} for audience in ("owner", "third_party")}
        self.events = {audience: [] for audience in self.permissions}
        self.agents = {"enabled": False, "grants": [], "updates": [], "audit": []}
        self.writes = []
        self.seed_calls = 0
        self.calls = 0
        self.reject = None
        self.fail_permission = None
        self.fail_write = None
        self.transport = httpx.MockTransport(self.handle)

    def seed(self):
        self.seed_calls += 1
        self.archive["sources"] = [
            {"id": identifier(i), "kind": "owner_statement", "title": title, "text": text, "author": author}
            for i, (title, text, author) in enumerate(_SOURCES, 1)
        ]
        specs = [
            (1, _WORK, _WORK, "owner_statement", "confirmed"),
            (2, _REST, _REST, "owner_statement", "confirmed"),
            (3, _STUDY, _STUDY, "owner_statement", "proposed"),
            (3, _INFERENCE, _STUDY, "inference", "proposed"),
        ]
        self.archive["claims"] = [
            {"id": identifier(i), "source_id": identifier(source), "subject": "owner", "text": text, "quote": quote,
             "kind": kind, "state": state, "dependencies": [], "valid_from": None, "valid_to": None}
            for i, (source, text, quote, kind, state) in enumerate(specs, 11)
        ]
        self.archive["events"] = [
            {"claim_id": claim["id"], "action": action, "reason": ""}
            for claim in self.archive["claims"] for action in dict.fromkeys(("proposed", claim["state"]))
        ]
        expression = {"feature": "rhythm", "context": "casual", "exact_examples": [_REST],
                      "language": "es", "use_when": "", "avoid_when": ""}
        self.reflection["cards"] = [
            {"source_id": identifier(i + 1), "title": _SOURCES[i][0], "text": passage,
             "state": "confirmed", "attribution": "owner_statement", "author": "owner", "domain": "", "period": "",
             "persona_trait": None, "supporting_claims": [identifier(i + 11)], "kind": kind,
             "audiences": audiences, "expression": pattern}
            for i, (passage, kind, audiences, pattern) in enumerate([
                (_WORK, "criterion", ["third_party"], None), (_REST, "voice", [], expression),
            ])
        ]

    def permit(self, audience, source, body):
        self.permissions[audience][source] = body
        self.events[audience].insert(0, {"source_id": source, "action": "authorized", "created_at": str(self.calls)})

    def grant(self):
        grant_id = identifier(20 + len(self.agents["grants"]))
        expiry = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
        self.agents["grants"].append({"id": grant_id, "name": GRANT_NAME, "scopes": SCOPES,
                                       "expires_at": expiry, "revoked": False})
        return {"id": grant_id, "token": f"fake-{grant_id}", "expires_at": expiry, "mcp_config": {}}

    def sheet(self, audience):
        return {"provenance": {"archive": "demo"}, "audience": audience,
                "status": "active" if self.reflection["profile"]["consent"] else "disabled"}

    def handle(self, request):
        self.calls += 1
        assert str(request.url.copy_with(path="")).rstrip("/") == DEFAULT_DEMO_URL
        assert request.headers["X-Hoard-Space"] == "demo"
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else {}
        if path == "/api/session":
            return httpx.Response(200, json={"mode": "local"}, headers={"Set-Cookie": "hoard_session=fixture"})
        if path == "/agent/call":
            return self.handle_agent(request, body)
        assert request.headers["X-Hoard-Request"] == "1"
        assert request.headers["Cookie"] == "hoard_session=fixture"
        assert "authorization" not in request.headers
        if method != "GET":
            self.writes.append((method, path))
        if (method, path) == self.fail_write:
            return httpx.Response(503, json={"error": "fixture_unavailable"})
        if path.startswith("/api/persona/sources/"):
            audience, *source = path.split("/")[4:]
            if method == "GET":
                values = [{"source_id": key, "origin": value["origin"]}
                          for key, value in self.permissions[audience].items()]
                return httpx.Response(200, json={"sources": values, "events": self.events[audience]})
            if method == "PUT":
                if (audience, source[0]) == self.fail_permission:
                    return httpx.Response(503, json={"error": "fixture_unavailable"})
                self.permit(audience, source[0], body)
            else:
                del self.permissions[audience][source[0]]
            return httpx.Response(200, json={"ok": True})
        if path == "/api/persona/sheets/owner":
            return httpx.Response(200, json=self.sheet("owner"))
        if path == "/api/archive":
            return httpx.Response(200, json=self.archive)
        if path == "/api/reflection":
            return httpx.Response(200, json=self.reflection)
        if path == "/api/demo":
            self.seed()
        elif path == "/api/reflection/persona":
            self.reflection["profile"]["consent"] = body["consent"]
            self.reflection["revision"] = str(self.calls)
            return httpx.Response(200, json={"revision": self.reflection["revision"], "profile": self.reflection["profile"]})
        elif path == "/api/agents":
            return httpx.Response(200, json=self.agents)
        elif path == "/api/agents/switch":
            enabled = body["enabled"]
            self.agents["enabled"] = enabled
            self.agents["audit"].insert(0, {"seq": self.calls, "action": "owner.enable" if enabled else "owner.pause"})
            return httpx.Response(200, json={"enabled": enabled})
        elif path == "/api/agents/grants":
            assert body == {"name": GRANT_NAME, "scopes": SCOPES, "days": 365}
            return httpx.Response(200, json=self.grant())
        elif path.startswith("/api/agents/grants/"):
            grant_id = path.rsplit("/", 1)[1]
            next(grant for grant in self.agents["grants"] if grant["id"] == grant_id)["revoked"] = True
        else:
            raise AssertionError((method, path))
        return httpx.Response(200, json={"ok": True})

    def handle_agent(self, request, body):
        bearer = request.headers["authorization"]
        grant = next((grant for grant in self.agents["grants"] if bearer == "Bearer fake-" + grant["id"]), None)
        if not grant or grant["revoked"]:
            return httpx.Response(401, json={"error": "agent_unauthorized"})
        if self.reject and self.reject[0] == grant["id"]:
            return httpx.Response(self.reject[1], json={"error": "grant_rejected"})
        if not self.agents["enabled"]:
            return httpx.Response(403, json={"error": "agents_paused"})
        if body["tool"] == "connection_status":
            return httpx.Response(200, json={"space": "demo", "scopes": grant["scopes"]})
        assert body["tool"] == "read_persona_sheet"
        return httpx.Response(200, json=self.sheet(body["arguments"]["audience"]))


@pytest.fixture
def setup(tmp_path):
    archive = Archive()
    return DemoSetup(tmp_path, DEFAULT_DEMO_URL, transport=archive.transport), archive


def test_prepare_seeds_permits_and_reuses_a_single_grant(setup):
    manager, archive = setup
    assert manager.status() == {"state": "not_prepared"}
    first = manager.prepare()
    writes = archive.writes[:]
    assert manager.prepare() == manager.status() == first
    assert first["state"] == "ready" and set(first) == {"state", "expires"}
    assert archive.writes == writes
    assert archive.seed_calls == len(archive.agents["grants"]) == 1
    assert list(archive.permissions["owner"]) == [identifier(1), identifier(2)]
    assert list(archive.permissions["third_party"]) == [identifier(1)]
    assert archive.permissions["third_party"][identifier(1)]["spans"] == [
        {"start": len(_PREFIX), "end": len(_PREFIX + _WORK)},
    ]
    assert archive.permissions["owner"][identifier(2)]["spans"] == [{"start": 0, "end": len(_REST)}]


def test_undo_preserves_existing_consent_switch_permission_and_unrelated_grant(setup):
    manager, archive = setup
    archive.seed()
    archive.reflection["profile"]["consent"] = archive.agents["enabled"] = True
    external_grant = archive.grant()
    external_permission = {"origin": "owner_text", "owner_authored": True, "spans": []}
    archive.permit("owner", identifier(2), external_permission)
    manager.prepare()
    own_grant = archive.agents["grants"][1]
    assert manager.undo() == manager.undo() == {"state": "not_prepared"}
    assert not manager.credential_file.exists() and not manager.state_file.exists()
    assert own_grant["revoked"] and not archive.agents["grants"][0]["revoked"]
    assert archive.agents["grants"][0]["id"] == external_grant["id"]
    assert archive.reflection["profile"]["consent"] and archive.agents["enabled"]
    assert archive.permissions == {"owner": {identifier(2): external_permission}, "third_party": {}}
    assert archive.seed_calls == 1


def test_undo_reverses_new_permissions_consent_and_switch(setup):
    manager, archive = setup
    manager.prepare()
    assert manager.undo() == {"state": "not_prepared"}
    assert len(archive.archive["sources"]) == 3
    assert not archive.reflection["profile"]["consent"] and not archive.agents["enabled"]
    assert archive.permissions == {"owner": {}, "third_party": {}}
    assert archive.agents["grants"][0]["revoked"]


def test_undo_preserves_a_permission_the_owner_added_after_a_failed_put(setup, tmp_path):
    manager, archive = setup
    source = identifier(2)
    archive.fail_permission = ("owner", source)
    owner_permission = {"origin": "owner_text", "owner_authored": True, "spans": [{"start": 0, "end": len(_REST)}]}
    headers = {"X-Hoard-Request": "1"}
    with TestClient(create_app(tmp_path, token="qa-agent", demo_setup=manager), base_url="http://127.0.0.1:5254",
                    client=("127.0.0.1", 43001)) as client:
        client.get("/api/session").raise_for_status()
        assert client.post("/api/demo-setup", headers=headers).json()["code"] == "demo_setup_failed"
        assert list(archive.permissions["owner"]) == [identifier(1)]
        archive.permit("owner", source, owner_permission)

        result = client.delete("/api/demo-setup", headers=headers).raise_for_status().json()

    assert archive.permissions == {"owner": {source: owner_permission}, "third_party": {}}
    assert ("DELETE", f"/api/persona/sources/owner/{source}") not in archive.writes
    assert result == {"state": "not_prepared", "permissions_preserved": 1}
    assert not manager.state_file.exists()


@pytest.mark.parametrize("legacy_journal", [False, True])
def test_undo_preserves_owner_consent_after_a_failed_patch(setup, legacy_journal):
    manager, archive = setup
    write = ("PATCH", "/api/reflection/persona")
    archive.fail_write = write
    with pytest.raises(DomainError, match="demo_setup_failed"):
        manager.prepare()
    assert not archive.reflection["profile"]["consent"]
    journal = json.loads(manager.state_file.read_text(encoding="utf-8"))
    assert journal["consent_pending"] and not journal["consent"] and journal["consent_revision"] is None
    if legacy_journal:
        del journal["consent_pending"]
        journal["consent"] = True
        manager.state_file.write_text(json.dumps(journal), encoding="utf-8")
    archive.fail_write = None
    archive.reflection["profile"]["consent"] = True
    archive.reflection["revision"] = "owner-revision"

    result = manager.undo()
    assert archive.reflection["profile"]["consent"]
    assert archive.writes.count(write) == 1
    assert result == {"state": "not_prepared", "consent_preserved": True}
    assert not manager.state_file.exists()


@pytest.mark.parametrize("legacy_journal", [False, True])
def test_undo_preserves_the_owner_switch_after_a_failed_post(setup, legacy_journal):
    manager, archive = setup
    write = ("POST", "/api/agents/switch")
    archive.fail_write = write
    with pytest.raises(DomainError, match="demo_setup_failed"):
        manager.prepare()
    assert not archive.agents["enabled"]
    journal = json.loads(manager.state_file.read_text(encoding="utf-8"))
    assert journal["switch_pending"] and not journal["agents"] and journal["switch_seq"] is None
    if legacy_journal:
        del journal["switch_pending"]
        journal["agents"] = True
        manager.state_file.write_text(json.dumps(journal), encoding="utf-8")
    archive.fail_write = None
    archive.agents["enabled"] = True
    archive.agents["audit"].insert(0, {"seq": 9999, "action": "owner.enable"})

    result = manager.undo()
    assert archive.agents["enabled"]
    assert archive.writes.count(write) == 1
    assert not archive.reflection["profile"]["consent"]
    assert archive.permissions == {"owner": {}, "third_party": {}}
    assert result == {"state": "not_prepared", "switch_preserved": True}
    assert not manager.state_file.exists()


@pytest.mark.parametrize("origin", ["http://localhost:8741", "http://127.0.0.1:8741", "http://192.0.2.7:18743"])
def test_rejected_origins_never_make_a_request(setup, origin):
    manager, archive = setup
    manager.url = origin
    assert manager.status() == {"state": "archive_not_demo"}
    with pytest.raises(DomainError, match="demo_archive_not_demo"):
        manager.prepare()
    assert archive.calls == 0


@pytest.mark.parametrize("drift", ["added-source", "changed-text", "claim", "third-party-permission"])
def test_non_synthetic_or_overexposed_archive_is_rejected_before_any_write(setup, drift):
    manager, archive = setup
    archive.seed()
    if drift == "added-source":
        archive.archive["sources"].append({"title": "Otro ejemplo", "text": "Material de prueba fuera de la semilla."})
    elif drift == "changed-text":
        archive.archive["sources"][0]["text"] += " Texto añadido."
    elif drift == "claim":
        archive.archive["claims"][0]["text"] += " Texto añadido."
    else:
        archive.permit("third_party", identifier(2), {"origin": "owner_text"})
    with pytest.raises(DomainError, match="demo_archive_not_demo"):
        manager.prepare()
    assert archive.writes == []
    assert not manager.state_file.exists() and not manager.credential_file.exists()


@pytest.mark.parametrize("rejected", [None, 401, 403])
def test_turn_renews_an_owned_near_expiry_or_rejected_grant_once(setup, rejected):
    manager, archive = setup
    manager.prepare()
    first = archive.agents["grants"][0]
    if rejected:
        archive.reject = (first["id"], rejected)
    else:
        journal = json.loads(manager.state_file.read_text(encoding="utf-8"))
        journal["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=29)).isoformat()
        manager.state_file.write_text(json.dumps(journal), encoding="utf-8")
    dorian = DorianTools(manager.credential_file, archive.transport, manager)
    assert dorian.call("read_persona_sheet", "owner")["status"] == "active"
    assert dorian.call("read_persona_sheet", "third_party")["status"] == "active"
    assert len(archive.agents["grants"]) == 2 and first["revoked"]
    assert [path for _, path in archive.writes].count("/api/agents/switch") == 1
    assert archive.seed_calls == 1


def test_automatic_renewal_respects_owner_pausing_agents(setup):
    manager, archive = setup
    manager.prepare()
    archive.agents["enabled"] = False
    writes = archive.writes[:]
    dorian = DorianTools(manager.credential_file, archive.transport, manager)
    with pytest.raises(DomainError, match="persona_denied"):
        dorian.call("read_persona_sheet", "owner")
    assert archive.writes == writes


def test_override_precedes_default_file_and_disables_setup(setup, tmp_path, monkeypatch):
    manager, archive = setup
    monkeypatch.delenv("HYDE_DORIAN_CREDENTIAL_FILE", raising=False)
    monkeypatch.delenv("HYDE_DORIAN_DEMO_URL", raising=False)
    assert DemoSetup.from_env(tmp_path).url == DEFAULT_DEMO_URL
    default, _ = production_clients(tmp_path, demo_setup=manager)
    assert default.credential_file == manager.credential_file and default.setup is manager
    override = tmp_path / "explicit.json"
    override.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("HYDE_DORIAN_CREDENTIAL_FILE", str(override))
    external = DemoSetup.from_env(tmp_path)
    supplied, _ = production_clients(tmp_path, demo_setup=external)
    assert supplied.credential_file == external.external == override and supplied.setup is None
    for method in (external.prepare, external.undo):
        with pytest.raises(DomainError, match="demo_external_credential"):
            method()
    assert not archive.writes


def test_missing_credential_override_warns_and_allows_owner_setup(setup, tmp_path, monkeypatch):
    _, archive = setup
    monkeypatch.setenv("HYDE_DORIAN_CREDENTIAL_FILE", str(tmp_path / "absent.json"))
    monkeypatch.delenv("HYDE_DORIAN_DEMO_URL", raising=False)
    manager = DemoSetup.from_env(tmp_path)
    manager.transport = archive.transport
    dorian, _ = production_clients(tmp_path, demo_setup=manager)
    assert dorian.setup is manager and dorian.credential_file == manager.credential_file
    app = create_app(tmp_path, token="qa-agent", dorian=dorian, demo_setup=manager)
    with TestClient(app, base_url="http://127.0.0.1:5254", client=("127.0.0.1", 43001)) as client:
        before = client.get("/api/session").raise_for_status().json()
        assert before["demo_credential_override_missing"] is True
        assert before["demo_setup"] == {"state": "not_prepared"}
        reply = client.post("/api/demo-setup", headers={"X-Hoard-Request": "1"}).raise_for_status().json()
        assert reply["state"] == "ready"
        assert manager.credential_file.is_file()


def test_owner_only_setup_and_agent_status_do_not_expose_credential(setup, tmp_path):
    manager, _ = setup
    with TestClient(create_app(tmp_path, token="qa-agent", demo_setup=manager), base_url="http://127.0.0.1:5254",
                    client=("127.0.0.1", 43001)) as client:
        assert client.post("/api/demo-setup").status_code == 401
        assert client.get("/api/session").json()["demo_setup"] == {"state": "not_prepared"}
        assert client.post("/api/demo-setup").status_code == 403
        assert client.post("/api/demo-setup", headers={"X-Hoard-Request": "1", "Authorization": "Bearer qa-agent"}
                           ).status_code == 401
        prepared = client.post("/api/demo-setup", headers={"X-Hoard-Request": "1"})
        assert prepared.status_code == 200 and set(prepared.json()) == {"state", "expires"}
        result = client.post("/api/agent/call", headers={"Authorization": "Bearer qa-agent"},
                             json={"name": "hyde_status", "arguments": {}})
        assert result.status_code == 200
        assert result.json()["demo_setup"] == prepared.json()
        assert client.delete("/api/demo-setup").status_code == 403
        assert client.delete("/api/demo-setup", headers={"X-Hoard-Request": "1"}).json() == {"state": "not_prepared"}
