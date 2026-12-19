"""Use synthetic histories and browser sessions for the owner-only chat."""
import json
import threading
import time

import pytest
import uvicorn

from hyde_hoard import interview_sources as feeds
from .test_studio import AGENT, BASE, PORT, OWNER, make_app, connect


class Model:
    def __init__(self):
        self.calls = []
        self.query = dict(sources=["movie"], action="recent", terms=[], limit=1)

    def draft(self, messages, schema, **options):
        self.calls.append(json.loads(messages[-1]["content"]))
        if "action" in schema["properties"]:
            return self.query.copy()
        if "picks" in schema["properties"]:
            return {"picks": [{"title": "LUNA AZUL", "reason": "Repetida."},
                              {"title": "Planeta blanco", "reason": "Es una comedia espacial."}]}
        return {"text": "Yo probaría una comedia espacial."}


@pytest.fixture
def activity(tmp_path, monkeypatch):
    (tmp_path / "interview-sources.json").write_text(json.dumps(dict(chat=True, watch=True, book=True, news=True)))
    records = {"movie": [dict(title="Sin fecha"), dict(title="Luna azul", date="2026-03-05", favorite=True)],
               "show": [dict(title="Amanecer", episodes=2)],
               "book": [dict(title="El árbol", rating=8.5), dict(title="El tren", rating=7.5)]}
    monkeypatch.setattr(feeds, "catalogue", lambda k, a: list(records[k]))
    monkeypatch.setattr(feeds, "headlines", lambda now: [
        dict(title="Inauguran un parque en la plaza", link="https://elpais.com/cultura/plaza", published=now-80)])
    app = make_app(tmp_path)
    model = Model()
    app.state.conversation.model = model
    return app, model, records


def test_refresh_lookup_and_live_reply(activity):
    app, model, rows = activity
    c = connect(app)
    query = {"message": "¿Qué película vi?", "activity": True}

    def reply():
        return c.post("/api/reply", headers=OWNER, json=query).raise_for_status().json()

    assert c.post("/api/reply", headers=OWNER, json=query).status_code == 409
    c.put("/api/enable", headers=OWNER, json={"enabled": True}).raise_for_status()
    first = reply()
    assert "Luna azul" in first["text"] and "Sin fecha" not in first["text"] and not first["evidence"]
    assert first["activity"][0]["source"] == "movie" and first["activity"][0]["checked_at"]
    rows["movie"].append(dict(title="Faro", date="2026-04-04"))
    assert "Faro" not in reply()["text"]
    c.post("/api/activity/refresh", headers=OWNER).raise_for_status()
    assert "Faro" in reply()["text"]
    model.query.update(sources=["book"], terms=["el arbol"], action="lookup")
    response = c.post("/api/reply/live", headers=OWNER, json={**query, "message": "¿Qué nota le puse al árbol?"})
    record = next(json.loads(line)["reply"] for line in response.iter_lines() if json.loads(line)["type"] == "reply")
    assert "El árbol" in record["text"] and "8,5 sobre 10" in record["text"] and "El tren" not in record["text"]
    model.query.update(sources=["show"], terms=[], action="favorites")
    assert "Amanecer" not in reply()["text"]
    model.query.update(action="lookup", terms=["Amanecer"])
    assert "2 episodios vistos" in reply()["text"]
    model.query.update(sources=["movie"], action="recommend", terms=[])
    recommendation = reply()
    assert recommendation["kind"] == "inference"
    assert "Planeta blanco" in recommendation["text"] and "LUNA AZUL" not in recommendation["text"]
    assert model.calls[-1]["activity"]["movie"][0]["favorite"]
    assert all("book" not in call.get("activity", {}) for call in model.calls)
    model.query.update(sources=["news"], action="opinion", terms=["plaza"])
    result = reply()
    assert result["kind"] == "opinion" and result["activity"][0]["links"][0]["link"].endswith("/plaza")
    assert "link" not in str(model.calls[-1])


def test_automatic_expiry_and_failure_do_not_present_stale_results(activity, monkeypatch):
    app, model, records = activity
    c = connect(app)
    c.put("/api/enable", headers=OWNER, json={"enabled": True}).raise_for_status()
    query = {"message": "¿Cuántas pelis he visto?", "activity": True}
    model.query["action"] = "count"
    def reply():
        return c.post("/api/reply", headers=OWNER, json=query).raise_for_status().json()
    now = time.time()
    monkeypatch.setattr(feeds, "time", type("Clock", (), {"time": lambda: now}))
    assert reply()["text"].endswith("2")
    records["movie"].append(dict(title="Faro", date="2026-03-10"))
    now += 301
    assert reply()["text"].endswith("3")
    def unavailable(*_):
        raise OSError("private")
    monkeypatch.setattr(feeds, "catalogue", unavailable)
    now += 301
    result = reply()
    assert "No he podido" in result["text"] and "private" not in str(result) and not result["activity"]


def test_private_boundary_and_revocation(activity, tmp_path):
    app, model, _ = activity
    c = connect(app)
    c.put("/api/enable", headers=OWNER, json={"enabled": True}).raise_for_status()
    query = {"message": "¿Qué vi?", "activity": True}
    for path in ("/api/reply", "/api/reply/live"):
        assert c.post(path, headers=OWNER, json={**query, "audience": "third_party"}).status_code == 403
        assert c.post(path, headers=AGENT, json=query).status_code in (401, 403)
    assert c.post("/api/activity/refresh", headers=AGENT).status_code == 401
    assert c.post("/api/agent/call", headers=AGENT, json={"name":"hyde_reply","arguments":query}).status_code == 422
    assert not model.calls
    status = c.post("/api/agent/call", headers=AGENT, json={"name":"hyde_status","arguments":{}}).json()
    assert status["activity_sources"] == list(feeds.SOURCES) and "Luna" not in str(status)
    model.query["action"] = "opinion"
    def revoke(*args, **kwargs):
        if model.calls:
            (tmp_path / "interview-sources.json").write_text("{}")
        return Model.draft(model, *args, **kwargs)
    model.draft = revoke
    assert c.post("/api/reply", headers=OWNER, json=query).status_code == 409
    assert c.post("/api/reply", headers=OWNER, json=query).status_code == 403
    assert c.get("/api/audit", headers=OWNER).json()["turns"] == []


def test_context_does_not_follow_a_configuration_change(activity, tmp_path):
    app, model, _ = activity
    c = connect(app)
    c.put("/api/enable", headers=OWNER, json={"enabled": True}).raise_for_status()
    query = {"message": "¿Qué vi?", "activity": True}
    old = c.post("/api/reply", headers=OWNER, json=query).raise_for_status().json()
    follow = dict(query, previous={"request": "¿Qué vi?", "answer": old["text"]},
                  activity_context=old["activity_context"])
    (tmp_path / "interview-sources.json").write_text(json.dumps(dict(chat=True, watch=True)))
    c.post("/api/reply", headers=OWNER, json=follow).raise_for_status()
    assert model.calls[-1]["previous"] is None


def test_activity_browser(activity):
    pw = pytest.importorskip("playwright.sync_api")
    app, model, rows = activity
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        with pw.sync_playwright() as agent:
            browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
            page = browser.new_page(locale="es-ES")
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(BASE)
            page.wait_for_selector("#chat-source:visible")
            page.click("#enable")
            page.fill("#message", "¿Qué película vi?")
            page.click("#send")
            page.wait_for_selector("#turns .activity-source")
            assert "Luna azul" in page.inner_text("#turns") and "WatchHoard" in page.inner_text("#turns")
            page.fill("#message", "Borrador solo para mí")
            page.select_option("#audience", "third_party")
            assert not page.is_visible("#chat-source") and "Luna azul" not in page.inner_text("#turns")
            assert page.input_value("#message") == ""
            page.select_option("#audience", "owner")
            page.select_option("#chat-source", "demo")
            assert "Luna azul" not in page.inner_text("#turns")
            assert page.input_value("#message") == ""
            page.select_option("#chat-source", "activity")
            assert page.input_value("#message") == "Borrador solo para mí"
            for kind in rows:
                rows[kind].extend(dict(title="A" * 130 + str(i), date="2026-03-08", favorite=True,
                                       episodes=20) for i in range(8))
            page.click("#activity-refresh")
            page.wait_for_function("document.querySelector('#chat-status').textContent.includes('actualizados')")
            model.query.update(sources=list(rows), action="favorites", limit=8)
            page.fill("#message", "¿Y mis favoritos?")
            page.click("#send")
            page.wait_for_function("document.querySelector('#turns').textContent.length > 3500")
            assert model.calls[-1]["previous"]["request"] == "¿Qué película vi?"
            model.query.update(sources=["news"], action="recent")
            page.fill("#message", "¿Qué hay en portada?")
            page.click("#send")
            page.wait_for_selector("#turns .activity-source a")
            assert 3400 < len(model.calls[-1]["previous"]["answer"]) <= 3500
            page.evaluate("""() => {
                navigator.mediaDevices.getUserMedia = async () => {
                  const ctx = new AudioContext();
                  await ctx.resume();
                  const dest = ctx.createMediaStreamDestination();
                  const tone = ctx.createOscillator();
                  tone.connect(dest);
                  tone.start();
                  return dest.stream;
                };
            }""")
            pending = []
            page.route("**/api/voice/transcribe?*", lambda route: pending.append(route))
            page.click("#microphone")
            page.wait_for_selector('#microphone[aria-pressed="true"]')
            page.wait_for_timeout(250)
            with page.expect_request("**/api/voice/transcribe?*"):
                page.click("#microphone")
            page.select_option("#audience", "third_party")
            pending.pop().fulfill(json={"text": "Dictado privado"})
            page.wait_for_selector("#microphone:enabled")
            assert page.input_value("#message") == ""
            assert "Dictado privado" not in page.text_content("#unsent-drafts")
            page.select_option("#audience", "owner")
            assert "Dictado privado" in page.text_content("#unsent-drafts")
            page.set_viewport_size(dict(width=390, height=850))
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            assert not errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
