import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from hyde_hoard.hoard_link import copilot_stdlib


INFO = "/api/copilot/info"
PANEL = "/api/copilot/panel.js"
CAPABILITIES = "/api/hoard-copilot/capabilities"
PC = "http://127.0.0.2:57001"
REMOTE = "http://qa.invalid:57002"


class Handler:
    def __init__(self, path, method, body):
        self.path = path
        self.command = method
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = BytesIO(body)
        self.wfile = BytesIO()
        self.status = None
        self.response_headers = {}

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.response_headers[key] = value

    def end_headers(self):
        pass

    def json(self):
        return json.loads(self.wfile.getvalue())


@pytest.fixture
def rig(tmp_path, monkeypatch):
    backend = SimpleNamespace(base=PC, now=0, discoveries=[], probes=[], relayed=[])
    relay = copilot_stdlib.CopilotRelay("qa", tmp_path, app_name="QA Hoard", token="", env={}, faustus_urls=[PC])

    def discover(*args, **kwargs):
        backend.discoveries.append(backend.base)
        return [backend.base]

    def open_upstream(request, **kwargs):
        if request.full_url.endswith(CAPABILITIES):
            backend.probes.append(request.full_url)
            response = BytesIO(b'{"contract_version":"qa/v1"}')
        else:
            backend.relayed.append(request.full_url)
            response = BytesIO(b"synthetic relay response")
        response.status = 200
        response.headers = {}
        return response

    def request(path, method="GET", body=b""):
        handler = Handler(path, method, body)
        assert relay.handle(handler)
        return handler

    monkeypatch.setattr(copilot_stdlib.where, "faustus_urls", discover)
    monkeypatch.setattr(copilot_stdlib.where, "forget", lambda: None)
    monkeypatch.setattr(copilot_stdlib, "time", SimpleNamespace(monotonic=lambda: backend.now))
    monkeypatch.setattr(relay._opener, "open", open_upstream)
    return backend, relay, request


def publication(response, destination, base=None):
    assert response.status == 200
    info = response.json()
    assert info["destination"] == destination
    assert info["settings_url"] == (base + "/studio/settings" if base else None)
    return info


@pytest.mark.parametrize("query", ["", "?recheck=0", "?recheck=false", "?recheck=OFF"])
def test_plain_info_is_local_even_when_cold(rig, query):
    backend, relay, request = rig
    assert publication(request(INFO + query), "unknown") == {
        "app_id": "qa", "app_name": "QA Hoard", "data_space_id": relay.space_id,
        "panel_url": PANEL, "server": "/", "tool_server_id": "qa",
        "settings_url": None, "destination": "unknown",
    }
    assert backend.discoveries == backend.probes == []


@pytest.mark.parametrize("query", ["?recheck=", "?recheck=invalid"])
def test_invalid_recheck_is_rejected_without_discovery(rig, query):
    backend, _, request = rig
    assert request(INFO + query).status == 422
    assert backend.discoveries == backend.probes == []


@pytest.mark.parametrize(("base", "destination"), [
    (PC, "pc"), ("http://localhost.:57001", "pc"), ("http://[::1]:57001", "pc"), (REMOTE, "remote"),
])
def test_recheck_ignores_cache_and_plain_info_retains_expired_publication(rig, base, destination):
    backend, _, request = rig
    assert request(PANEL).status == 200
    backend.base = base
    publication(request(INFO + "?recheck=0&recheck=TRUE"), destination, base)
    backend.now = 21
    publication(request(INFO), destination, base)
    assert backend.probes == [PC + CAPABILITIES, base + CAPABILITIES]
    assert request(PANEL).status == 200
    assert backend.probes[-1] == base + CAPABILITIES
    assert len(backend.probes) == 3


def test_head_info_can_recheck_and_has_no_body(rig):
    backend, _, request = rig
    backend.base = REMOTE
    head = request(INFO + "?recheck=yes", "HEAD")
    assert head.status == 200
    assert head.wfile.getvalue() == b""
    assert int(head.response_headers["Content-Length"]) > 0
    assert backend.probes == [REMOTE + CAPABILITIES]
    publication(request(INFO), "remote", REMOTE)


@pytest.mark.parametrize("old_finishes_first", [False, True])
@pytest.mark.parametrize("new_online", [True, False])
def test_overlapping_rechecks_keep_the_newest_completed_result(rig, monkeypatch, old_finishes_first, new_online):
    backend, relay, request = rig
    old_base, old_dest = PC, "pc"
    new_base, new_dest = REMOTE, "remote"
    if old_finishes_first:
        old_base, old_dest, new_base, new_dest = new_base, new_dest, old_base, old_dest
    backend.base = old_base
    old_entered, new_entered = Event(), Event()
    old_release, new_release = Event(), Event()
    original = relay._opener.open

    def hold_capabilities(upstream, **kwargs):
        if upstream.full_url == old_base + CAPABILITIES:
            old_entered.set()
            assert old_release.wait(8)
        elif upstream.full_url == new_base + CAPABILITIES:
            new_entered.set()
            assert new_release.wait(8)
            if not new_online:
                raise OSError("synthetic outage")
        return original(upstream, **kwargs)

    monkeypatch.setattr(relay._opener, "open", hold_capabilities)
    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(request, INFO + "?recheck=1")
        try:
            assert old_entered.wait(5)
            backend.base = new_base
            newer = pool.submit(request, INFO + "?recheck=1")
            assert new_entered.wait(5)
            if old_finishes_first:
                old_release.set()
                publication(old.result(timeout=5), old_dest, old_base)

            new_release.set()
            result = newer.result(timeout=5)
            if new_online:
                publication(result, new_dest, new_base)
            else:
                assert result.status == 503
            old_release.set()
            if not old_finishes_first:
                result = old.result(timeout=5)
                if new_online:
                    publication(result, new_dest, new_base)
                else:
                    assert result.status == 503
        finally:
            old_release.set()
            new_release.set()

    if new_online:
        publication(request(INFO), new_dest, new_base)
        body = b'{"path":"/api/chat/qa"}'
        assert request("/api/copilot/proxy", "POST", body).status == 200
        assert backend.relayed == [new_base + "/api/chat/qa"]
    else:
        publication(request(INFO), "unknown")
        assert request(PANEL).status == 503
        assert backend.relayed == []


def test_late_relay_failure_preserves_a_new_publication_of_the_same_url(rig, monkeypatch):
    backend, relay, request = rig
    publication(request(INFO + "?recheck=1"), "pc", PC)
    entered, release = Event(), Event()
    original = relay._opener.open

    def hold_relay(upstream, **kwargs):
        if urlsplit(upstream.full_url).path == "/api/hoard-copilot/panel.js" and not entered.is_set():
            entered.set()
            assert release.wait(8)
            raise OSError("synthetic late relay outage")
        return original(upstream, **kwargs)

    monkeypatch.setattr(relay._opener, "open", hold_relay)
    with ThreadPoolExecutor(max_workers=1) as pool:
        older = pool.submit(request, PANEL)
        try:
            assert entered.wait(5)
            publication(request(INFO + "?recheck=1"), "pc", PC)
        finally:
            release.set()
        assert older.result(timeout=5).status == 503

    publication(request(INFO), "pc", PC)
    assert request(PANEL).status == 200
    assert backend.probes == [PC + CAPABILITIES] * 2
