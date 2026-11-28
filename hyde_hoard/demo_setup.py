"""Prepare and undo the built-in synthetic archive through its owner API."""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from threading import RLock
from typing import Annotated

import httpx
from pydantic import Field, TypeAdapter, ValidationError

from .clients import SCOPE, configured_dorian_credential, demo_origin, read_dorian_credential
from .errors import DomainError
from .hoard_link.atomic import read_json, write_bytes_atomic, write_json_atomic
from .models import Audience, StrictModel

DEFAULT_DEMO_URL = "http://127.0.0.1:18743"
GRANT_NAME = "Hyde demo"
SCOPES = sorted(SCOPE.values())
HEADERS = {"X-Hoard-Space": "demo", "X-Hoard-Request": "1"}
RENEW_BEFORE = timedelta(days=30)

_WORK = "Prefiero trabajar con objetivos claros y libertad para decidir cómo alcanzarlos."
_REST = "Cuando necesito descansar, prefiero una ruta tranquila a un lugar muy concurrido."
_STUDY = "Me interesa aprender a dibujar, aunque todavía no he encontrado una rutina."
_PREFIX = "🧭 Nota de demostración.\r\n"
_INFERENCE = "Quizá el aprendizaje creativo necesite un espacio propio en su semana."
_SOURCES = (
    ("Una forma de trabajar · Ejemplo sintético", _PREFIX + _WORK, "owner"),
    ("Un fin de semana · Ejemplo sintético", _REST, "owner"),
    ("Una elección pendiente · Ejemplo sintético", _STUDY, "Participante sintético"),
)
Id = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
ID_ADAPTER = TypeAdapter(Id)


class PermissionChange(StrictModel):
    audience: Audience
    source_id: Id
    # A missing timestamp records an attempt whose ownership was never confirmed.
    authorized_at: str | None = None


class SetupState(StrictModel):
    url: str
    prepared: bool = False
    undoing: bool = False
    seeded: bool = False
    consent: bool = False
    consent_pending: bool = False
    consent_revision: str | None = None
    agents: bool = False
    switch_pending: bool = False
    switch_seq: int | None = None
    permissions: list[PermissionChange] = Field(default_factory=list)
    grant_id: Id | None = None
    expires_at: str | None = None
    grants_before: list[Id] | None = None


class Grant(StrictModel):
    id: Id
    token: str = Field(pattern=r"^[A-Za-z0-9_-]+$", repr=False)
    expires_at: str


def _require(condition):
    if not condition:
        raise DomainError("demo_archive_not_demo", 409)


def _expiry(value):
    if not value:
        return None
    try:
        date = datetime.fromisoformat(value)
        return date if date.utcoffset() is not None else None
    except ValueError:
        return None


def _synthetic_sources(archive, reflection) -> dict[int, str]:
    """Recognize the literal seed and its evidence, never labels alone."""
    try:
        _require(archive["format"] == "selfhoard.archive" and archive["version"] == 1)
        profile = reflection["profile"]
        _require(isinstance(profile["consent"], bool) and profile.get("life_status") == "living")
        _require(all(value == "" for key, value in profile.items() if key not in ("consent", "life_status")))
        _require(reflection["conversations"] == [])
        rows = archive["sources"]
        if rows == []:
            _require(archive["claims"] == archive["events"] == reflection["cards"] == [])
            return {}
        _require(len(rows) == len(_SOURCES))
        sources = {}
        for row in rows:
            _require(row["kind"] == "owner_statement")
            signature = (row["title"], row["text"], row["author"])
            _require(signature in _SOURCES)
            sources[_SOURCES.index(signature)] = ID_ADAPTER.validate_python(row["id"])
        _require(len(sources) == len(set(sources.values())) == 3)
        passages = {value: index for index, value in sources.items()}
        expected = Counter((
            (0, _WORK, _WORK, "owner_statement", "confirmed"),
            (1, _REST, _REST, "owner_statement", "confirmed"),
            (2, _STUDY, _STUDY, "owner_statement", "proposed"),
            (2, _INFERENCE, _STUDY, "inference", "proposed"),
        ))
        actual = Counter()
        claims = {}
        for row in archive["claims"]:
            _require(row["subject"] == "owner" and row["valid_from"] is None and row["valid_to"] is None
                     and row["dependencies"] == [])
            index = passages[row["source_id"]]
            actual[index, row["text"], row["quote"], row["kind"], row["state"]] += 1
            claims[ID_ADAPTER.validate_python(row["id"])] = (index, row["state"])
        _require(actual == expected and len(claims) == 4)
        expected_events = {(key, action) for key, (_, state) in claims.items() for action in ("proposed", state)}
        events = {(row["claim_id"], row["action"]) for row in archive["events"] if row["reason"] == ""}
        _require(events == expected_events and len(archive["events"]) == len(expected_events))
        cards = {}
        for row in reflection["cards"]:
            index = passages[row["source_id"]]
            _require(index in (0, 1) and index not in cards and not row.get("style_proposal"))
            passage = (_WORK, _REST)[index]
            expression = row["expression"]
            _require(row["title"] == _SOURCES[index][0] and row["text"] == passage
                     and row["state"] == "confirmed" and row["attribution"] == "owner_statement"
                     and row["author"] == "owner" and row["domain"] == row["period"] == ""
                     and row.get("persona_trait") is None and len(row["supporting_claims"]) == 1
                     and claims[row["supporting_claims"][0]] == (index, "confirmed"))
            if index == 0:
                _require(row["kind"] == "criterion" and row["audiences"] == ["third_party"] and expression is None)
            else:
                _require(row["kind"] == "voice" and row["audiences"] == [] and expression["feature"] == "rhythm"
                         and expression["context"] == "casual" and expression["exact_examples"] == [_REST]
                         and expression["use_when"] == expression["avoid_when"] == "" and expression["language"] == "es")
            cards[index] = True
        _require(cards.keys() == {0, 1})
        return sources
    except (IndexError, KeyError, TypeError, ValidationError):
        raise DomainError("demo_archive_not_demo", 409) from None


class DemoSetup:
    def __init__(self, data_dir: Path, url: str | None, *, external: Path | None = None, transport=None):
        self.url = url
        self.missing_external = external is not None and not external.is_file()
        self.external = None if self.missing_external else external
        self.credential_file = data_dir / "dorian-credential.json"
        self.state_file = data_dir / "demo-setup.json"
        self.transport = transport
        self._lock = RLock()

    @classmethod
    def from_env(cls, data_dir):
        return cls(data_dir, os.environ.get("HYDE_DORIAN_DEMO_URL", DEFAULT_DEMO_URL),
                   external=configured_dorian_credential())

    def _origin(self):
        try:
            return demo_origin(self.url)
        except ValueError:
            raise DomainError("demo_archive_not_demo", 409) from None

    def _read_state(self):
        if not self.state_file.exists():
            return None
        try:
            state = SetupState.model_validate(read_json(self.state_file))
        except ValidationError:
            raise DomainError("demo_setup_state_invalid", 409) from None
        if state.url != self._origin():
            raise DomainError("demo_archive_not_demo", 409)
        return state

    def _save(self, state):
        try:
            write_json_atomic(self.state_file, state.model_dump())
        except OSError:
            raise DomainError("demo_setup_save_failed", 503) from None

    @staticmethod
    def _request(client, method, path, *, missing_ok=False, **kwargs):
        try:
            response = client.request(method, path, **kwargs)
        except httpx.RequestError:
            raise DomainError("demo_archive_stopped", 503) from None
        if missing_ok and response.status_code == 404:
            return {}
        if response.status_code in (401, 403):
            raise DomainError("demo_setup_denied", 403)
        if response.status_code == 404 and method == "GET":
            raise DomainError("demo_archive_not_demo", 409)
        try:
            response.raise_for_status()
            body = response.json()
            if isinstance(body, dict):
                return body
        except (ValueError, httpx.HTTPStatusError):
            pass
        raise DomainError("demo_setup_failed", 502)

    @contextmanager
    def _owner(self, url, *, timeout=5):
        with httpx.Client(base_url=url, headers=HEADERS, trust_env=False, follow_redirects=False,
                          timeout=timeout, transport=self.transport) as client:
            session = self._request(client, "GET", "/api/session")
            _require(session.get("mode") == "local" and bool(client.cookies.get("hoard_session")))
            yield client

    def _inspect(self, client):
        sheet = self._request(client, "GET", "/api/persona/sheets/owner")
        self._check_sheet(sheet, "owner")
        archive = self._request(client, "GET", "/api/archive")
        reflection = self._request(client, "GET", "/api/reflection")
        return _synthetic_sources(archive, reflection), reflection, sheet

    def _agent(self, url, token, tool, **arguments):
        headers = {**HEADERS, "Authorization": f"Bearer {token}"}
        with httpx.Client(base_url=url, headers=headers, trust_env=False, follow_redirects=False,
                          timeout=3, transport=self.transport) as client:
            return self._request(client, "POST", "/agent/call", json={"tool": tool, "arguments": arguments})

    @staticmethod
    def _scope(connection, exact):
        scopes = connection.get("scopes")
        _require(connection.get("space") == "demo" and isinstance(scopes, list)
                 and all(scope in scopes for scope in SCOPES) and (not exact or len(scopes) == len(SCOPES)))

    @staticmethod
    def _check_sheet(sheet, audience):
        provenance = sheet.get("provenance")
        _require(isinstance(provenance, dict) and provenance.get("archive") == "demo"
                 and sheet.get("audience") == audience)

    def _check_grant(self, url, token):
        self._scope(self._agent(url, token, "connection_status"), exact=True)
        for audience in SCOPE:
            sheet = self._agent(url, token, "read_persona_sheet", audience=audience)
            self._check_sheet(sheet, audience)
            if sheet.get("status") != "active":
                raise DomainError("demo_setup_failed", 409)

    def status(self):
        with self._lock:
            if self.url is None and self.external is None:
                return {"state": "not_prepared"}
            try:
                if self.external:
                    url, token = read_dorian_credential(self.external)
                    self._scope(self._agent(url, token, "connection_status"), exact=False)
                    return {"state": "ready"}
                state = self._read_state()
                url = self._origin()
                with self._owner(url, timeout=1.5) as client:
                    _, _, sheet = self._inspect(client)
                if not self.credential_file.is_file():
                    return {"state": "expired" if state and state.prepared else "not_prepared"}
                if state and not state.prepared:
                    return {"state": "not_prepared"}
                if sheet.get("status") != "active":
                    return {"state": "not_prepared"}
                root, token = read_dorian_credential(self.credential_file)
                expiry = _expiry(state.expires_at) if state else None
                details = {"expires": state.expires_at} if expiry else {}
                if state:
                    _require(root == url)
                    if not expiry or expiry <= datetime.now(timezone.utc):
                        return {"state": "expired", **details}
                self._scope(self._agent(root, token, "connection_status"), exact=state is not None)
                return {"state": "ready", **details}
            except DomainError as exc:
                return {"state": {
                    "demo_archive_stopped": "archive_stopped",
                    "demo_setup_denied": "expired",
                    "persona_unconfigured": "not_prepared",
                }.get(exc.code, "archive_not_demo")}

    def _permissions(self, client, audience):
        return self._request(client, "GET", f"/api/persona/sources/{audience}")

    def _permission_snapshot(self, client, sources):
        result = {audience: self._permissions(client, audience) for audience in SCOPE}
        for audience, permissions in result.items():
            indices = (0, 1) if audience == "owner" else (0,)
            allowed = {sources[index] for index in indices if index in sources}
            _require(all(row["source_id"] in allowed and row["origin"] == "owner_text"
                         for row in permissions["sources"]))
        return result

    @staticmethod
    def _permission_event(permissions, source_id):
        return next((row for row in permissions["events"] if row["source_id"] == source_id), {})

    @staticmethod
    def _switch_event(agents):
        return next((row for row in agents["audit"] if row["action"] in ("owner.enable", "owner.pause")), {})

    @staticmethod
    def _matching_grants(agents):
        return [row["id"] for row in agents["grants"] if row["name"] == GRANT_NAME
                and sorted(row["scopes"]) == SCOPES and not row["revoked"]]

    def _revoke(self, client, grant_id):
        self._request(client, "DELETE", f"/api/agents/grants/{grant_id}", missing_ok=True)

    def _recover_grant(self, state, agents):
        if state.grants_before is None:
            return
        pending = set(self._matching_grants(agents)) - set(state.grants_before)
        # A lost POST response cannot distinguish our grant from a concurrent owner's grant.
        if pending:
            raise DomainError("demo_setup_conflict", 409)
        state.grants_before = None
        self._save(state)

    def _grant(self, client, state, agents, *, renew):
        expiry = _expiry(state.expires_at)
        if state.grant_id and not renew and expiry and expiry - datetime.now(timezone.utc) >= RENEW_BEFORE:
            try:
                root, token = read_dorian_credential(self.credential_file)
                _require(root == state.url)
                self._check_grant(root, token)
                return
            except DomainError as exc:
                if exc.code not in ("demo_setup_denied", "persona_unconfigured"):
                    raise
        self._recover_grant(state, agents)
        if state.grant_id:
            self._revoke(client, state.grant_id)
            state.grant_id = state.expires_at = None
        current = self._request(client, "GET", "/api/agents")
        state.grants_before = self._matching_grants(current)
        self._save(state)
        try:
            response = self._request(client, "POST", "/api/agents/grants", json={
                "name": GRANT_NAME, "scopes": SCOPES, "days": 365,
            })
            grant = Grant.model_validate({key: response[key] for key in Grant.model_fields})
        except (KeyError, ValidationError):
            raise DomainError("demo_setup_failed", 502) from None
        state.grant_id, state.expires_at = grant.id, grant.expires_at
        state.grants_before = None
        self._save(state)
        self._check_grant(state.url, grant.token)
        try:
            credential = json.dumps({"url": state.url, "token": grant.token}) + "\n"
            write_bytes_atomic(self.credential_file, credential.encode("utf-8"), mode=0o600)
        except OSError:
            raise DomainError("demo_setup_save_failed", 503) from None

    def prepare(self, *, renew=False):
        with self._lock:
            if self.external:
                raise DomainError("demo_external_credential", 409)
            url = self._origin()
            state = self._read_state()
            if state is None and self.credential_file.exists():
                raise DomainError("demo_external_credential", 409)
            if state and state.undoing:
                raise DomainError("demo_setup_undo_pending", 409)
            with self._owner(url) as client:
                sources, reflection, _ = self._inspect(client)
                agents = self._request(client, "GET", "/api/agents")
                _require(agents["updates"] == [])
                permissions = self._permission_snapshot(client, sources)
                state = state or SetupState(url=url)
                if renew:
                    if (not sources or not reflection["profile"]["consent"] or not agents["enabled"]
                            or any(len(value["sources"]) != (2 if audience == "owner" else 1)
                                   for audience, value in permissions.items())):
                        raise DomainError("persona_denied", 403)
                    self._grant(client, state, agents, renew=True)
                    return {"state": "ready", "expires": state.expires_at}
                if not sources:
                    state.seeded = True
                    self._save(state)
                    self._request(client, "POST", "/api/demo")
                    sources, reflection, _ = self._inspect(client)
                    _require(bool(sources))
                    permissions = self._permission_snapshot(client, sources)
                if not reflection["profile"]["consent"]:
                    state.consent, state.consent_pending, state.consent_revision = False, True, None
                    self._save(state)
                    changed = self._request(client, "PATCH", "/api/reflection/persona", json={"consent": True})
                    revision = changed.get("revision")
                    profile = changed.get("profile")
                    if (isinstance(revision, str) and revision and revision != reflection["revision"]
                            and isinstance(profile, dict) and profile.get("consent") is True):
                        state.consent, state.consent_pending, state.consent_revision = True, False, revision
                        self._save(state)
                for audience in SCOPE:
                    current = permissions[audience]
                    present = {item["source_id"] for item in current["sources"]}
                    targets = (0, 1) if audience == "owner" else (0,)
                    for index in targets:
                        source = sources[index]
                        if source in present:
                            continue
                        change = next((p for p in state.permissions if p.audience == audience and p.source_id == source), None)
                        if not change:
                            change = PermissionChange(audience=audience, source_id=source)
                            state.permissions.append(change)
                        change.authorized_at = None
                        self._save(state)
                        start = len(_PREFIX) if index == 0 else 0
                        self._request(client, "PUT", f"/api/persona/sources/{audience}/{source}", json={
                            "origin": "owner_text", "owner_authored": True,
                            "spans": [{"start": start, "end": len(_SOURCES[index][1])}],
                        })
                        event = self._permission_event(self._permissions(client, audience), source)
                        if event.get("action") == "authorized" and event != self._permission_event(current, source):
                            change.authorized_at = event.get("created_at")
                        self._save(state)
                if not agents["enabled"]:
                    previous_seq = self._switch_event(agents).get("seq")
                    state.agents, state.switch_pending, state.switch_seq = False, True, None
                    self._save(state)
                    changed = self._request(client, "POST", "/api/agents/switch", json={"enabled": True})
                    agents = self._request(client, "GET", "/api/agents")
                    event = self._switch_event(agents)
                    sequence = event.get("seq")
                    if (changed.get("enabled") is True and agents["enabled"] and event.get("action") == "owner.enable"
                            and isinstance(sequence, int) and (previous_seq is None or sequence > previous_seq)):
                        state.agents, state.switch_pending, state.switch_seq = True, False, sequence
                        self._save(state)
                self._grant(client, state, agents, renew=renew)
                state.prepared = True
                self._save(state)
                return {"state": "ready", "expires": state.expires_at}

    def before_turn(self):
        with self._lock:
            state = self._read_state()
            if not state:
                return
            if not state.prepared:
                raise DomainError("persona_unconfigured", 503)
            expiry = _expiry(state.expires_at)
            if not expiry or expiry - datetime.now(timezone.utc) < RENEW_BEFORE or not self.credential_file.is_file():
                self.prepare(renew=True)
            else:
                root, _ = read_dorian_credential(self.credential_file)
                _require(root == state.url)

    def replace_rejected(self, rejected_token):
        with self._lock:
            state = self._read_state()
            if not state or not state.prepared:
                return False
            root, current = read_dorian_credential(self.credential_file)
            _require(root == state.url)
            if current == rejected_token:
                self.prepare(renew=True)
            return True

    def undo(self):
        with self._lock:
            if self.external:
                raise DomainError("demo_external_credential", 409)
            state = self._read_state()
            if not state:
                return {"state": "not_prepared"}
            with self._owner(state.url) as client:
                sources, reflection, _ = self._inspect(client)
                agents = self._request(client, "GET", "/api/agents")
                _require(agents["updates"] == [])
                state.prepared, state.undoing = False, True
                self._save(state)
                self._recover_grant(state, agents)
                if state.grant_id:
                    self._revoke(client, state.grant_id)
                result = {"state": "not_prepared"}
                permissions_preserved = 0
                for change in reversed(state.permissions):
                    if change.source_id not in sources.values():
                        continue
                    current = self._permissions(client, change.audience)
                    present = {item["source_id"] for item in current["sources"]}
                    if change.source_id not in present:
                        continue
                    event = self._permission_event(current, change.source_id)
                    if (not change.authorized_at or event.get("action") != "authorized"
                            or event.get("created_at") != change.authorized_at):
                        permissions_preserved += 1
                        continue
                    self._request(client, "DELETE", f"/api/persona/sources/{change.audience}/{change.source_id}")
                if permissions_preserved:
                    result["permissions_preserved"] = permissions_preserved
                if reflection["profile"]["consent"] and (state.consent or state.consent_pending):
                    if (state.consent and not state.consent_pending and state.consent_revision
                            and state.consent_revision == reflection["revision"]):
                        self._request(client, "PATCH", "/api/reflection/persona", json={"consent": False})
                    else:
                        result["consent_preserved"] = True
                if agents["enabled"] and (state.agents or state.switch_pending):
                    latest = self._switch_event(agents)
                    if (state.agents and not state.switch_pending and state.switch_seq is not None
                            and latest.get("action") == "owner.enable" and latest.get("seq") == state.switch_seq):
                        self._request(client, "POST", "/api/agents/switch", json={"enabled": False})
                    else:
                        result["switch_preserved"] = True
                try:
                    self.credential_file.unlink(missing_ok=True)
                    self.state_file.unlink(missing_ok=True)
                except OSError:
                    raise DomainError("demo_setup_save_failed", 503) from None
                return result
