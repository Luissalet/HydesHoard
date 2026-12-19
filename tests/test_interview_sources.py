"""Fictional owner data for the interview topic picker."""
from datetime import datetime, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import threading
import time

import pytest
import uvicorn

from hyde_hoard import interview_sources as feeds
from hyde_hoard.errors import DomainError
from .test_studio import AGENT, BASE, PORT, OWNER, make_app, connect


def configured(tmp_path, monkeypatch):
    cfg = {"watch": True, "book": True, "news": True}
    (tmp_path / "interview-sources.json").write_text(json.dumps(cfg))
    monkeypatch.setattr(feeds, "catalogue", lambda kind, _: [{"title": kind + label} for label in (" Alpha", " Beta")])
    monkeypatch.setattr(feeds, "headlines", lambda now: [
        dict(title="El museo propone abrir los domingos", link="https://elpais.com/cultura/museo", published=now-20)])
    app = make_app(tmp_path)
    app.state.studio.model = None
    return app


def test_private_picker_and_fallback(tmp_path, monkeypatch):
    app = configured(tmp_path, monkeypatch)
    client = connect(app)
    url = "/api/studio/guide"
    base = dict(mode="profile", lang="es")

    def get(**extra):
        return client.post(url, headers=OWNER, json={**base, **extra}).raise_for_status().json()

    assert {get(skip=n).get("source") for n in range(5)} == {*feeds.SOURCES, None}
    for kind in ("movie", "show", "book"):
        result = get(interest=kind)
        assert kind+" Alpha" in result["text"] and kind+" Beta" in result["text"]
        assert result["text"] != get(interest=kind, skip=1)["text"]
    assert get(interest="news")["link"].startswith("https://elpais.com/")
    assert client.post(url, headers=AGENT, json=base).status_code == 401
    assert client.post(url, headers=OWNER, json={**base, "interest":"anything"}).status_code == 422
    for name in ("hyde_studio_status", "hyde_studio_guide"):
        args = {} if name.endswith("status") else base
        result = client.post("/api/agent/call", headers=AGENT, json={"name":name, "arguments":args}).raise_for_status()
        assert "Alpha" not in result.text and "Beta" not in result.text and "museo" not in result.text
    def offline(*args):
        raise OSError("private")
    monkeypatch.setattr(feeds, "catalogue", offline)
    app.state.studio.interests.cache.clear()
    result = get(interest="book")
    assert result["unavailable"] == "book" and "private" not in result["text"] and result["text"]


def test_long_interview_uses_the_whole_catalogue_and_fresh_headlines(tmp_path, monkeypatch):
    sources = configured(tmp_path, monkeypatch).state.studio.interests
    titles = [f"Film {number}" for number in range(38)]
    monkeypatch.setattr(feeds, "catalogue", lambda *_: [dict(title=t) for t in titles])
    rows = []
    seen = set()
    while len(seen) < len(titles):
        lang = "es" if len(rows) % 2 else "en"
        result = sources.question("movie", lang, rows, 0)
        used = {t for t in titles if f"«{t}»" in result["text"] or f"“{t}”" in result["text"]}
        assert used and not seen.intersection(used)
        seen.update(used)
        rows.insert(0, dict(mode="profile", question=result["text"]))
    assert "Film 0" in sources.question("movie", "es", rows, 0)["text"]
    headline = sources.question("news", "es", rows, 0)
    rows.insert(0, dict(mode="profile", question=headline["text"]))
    assert sources.question("news", "es", rows, 0) == {"unavailable": "news"}
    sources.cache["news"][1].append(dict(title="Abre una biblioteca en la plaza", published=time.time(),
                                         link="https://elpais.com/cultura/biblioteca"))
    assert sources.question("news", "es", rows, 0)["link"].endswith("/biblioteca")


@pytest.mark.parametrize("wrapped", [True, False])
def test_scope_and_read_only_queries(tmp_path, monkeypatch, wrapped):
    account = {"project": "a"*20, "owner": "01234567-1234-1234-1234-012345678901"}
    monkeypatch.setattr(feeds.shutil, "which", lambda _: "supabase")
    calls = []

    def sql(args, **kw):
        assert Path(kw["cwd"]).is_dir() and not kw.get("shell")
        query = args[-1]
        assert query.startswith("select ") and account["owner"] in query and ";" not in query
        calls.append(query)
        rows = [{"title": "Test"}]
        payload = {"rows": rows} if wrapped else rows
        return feeds.subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload).encode())

    monkeypatch.setattr(feeds.subprocess, "run", sql)
    for k in ("movie","show","book"):
        assert feeds.catalogue(k, account) == [{"title":"Test"}]
    assert "watched_at is not null" in calls[0]
    assert "watched_episodes > 0" in calls[1]
    assert "reading_status='read'" in calls[2]
    with pytest.raises(ValueError):
        feeds.catalogue("book", {**account, "owner": "invalid"})
    assert len(calls) == 3


def test_current_headlines_only():
    now = time.time()
    def entry(delta, host="elpais.com"):
        date = format_datetime(datetime.fromtimestamp(now+delta, timezone.utc))
        return f"<item><title>Se estrena un corto de animación</title><link>https://{host}/cultura/corto</link><pubDate>{date}</pubDate></item>"
    content = entry(-10) + entry(600) + entry(-3*86400) + entry(-60, "elpais.com.example.org")
    assert len(feeds.parse_headlines(f"<rss><channel>{content}</channel></rss>", now)) == 1

    class Model:
        def draft(self, messages, *args, **kw):
            assert messages[-1]["content"] == "Un corto"
            return {"question":"¿Pagarías por verlo en el cine?"}

    class Offline:
        def draft(self, *args, **kwargs):
            raise DomainError("model_unavailable",503)

    class Ranking:
        def draft(self, *args, **kwargs):
            return {"question":"¿Qué es lo mejor que te ha pasado en el cine?"}

    assert feeds.news_question(Ranking(), "Un corto", "es", "{}") == "Un corto."
    assert feeds.news_question(Model(), "Un corto", "es", "{}") == "Un corto. ¿Pagarías por verlo en el cine?"
    assert feeds.news_question(Offline(), "Un corto", "es", "{} ¿Lo verías?") == "Un corto. ¿Lo verías?"


def test_topics_in_chrome(tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    app = configured(tmp_path, monkeypatch)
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
            page.goto(BASE+"/#interview")
            page.wait_for_selector("#st-interest:visible")
            page.wait_for_function("document.querySelector('#st-text').textContent.includes('movie Alpha')")
            for kind in ("book","show","movie"):
                page.select_option("#st-interest", kind)
                page.wait_for_function("k=>document.querySelector('#st-text').textContent.includes(k+' Alpha')", arg=kind)
            page.select_option("#st-interest", "news")
            page.wait_for_selector("#st-source a:visible")
            assert page.locator("#st-source a").get_attribute("href") == "https://elpais.com/cultura/museo"
            assert "El País" in page.inner_text("#st-role")
            page.set_viewport_size(dict(width=390, height=850))
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            page.select_option("#st-interest", "situation")
            page.wait_for_selector("#st-source",state="hidden")
            assert page.evaluate("!document.querySelector('#st-video').srcObject")
            assert not errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
