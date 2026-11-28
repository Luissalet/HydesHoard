from pathlib import Path
from urllib.parse import urlsplit

import pytest


playwright = pytest.importorskip("playwright.sync_api", reason="Optional headless browser regression")
STATIC = Path(__file__).resolve().parents[1] / "hyde_hoard" / "static"
ORIGIN = "http://127.0.0.1:17931"


def test_composer_keeps_sent_and_next_drafts_separate():
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio"])
        page = browser.new_page()
        pending = []
        sent = []

        def handle(route):
            url = urlsplit(route.request.url)
            if url.netloc != "127.0.0.1:17931":
                return route.abort()
            if url.path == "/api/reply":
                sent.append(route.request.post_data_json["message"])
                pending.append(route)
            elif url.path == "/api/session":
                route.fulfill(json={
                    "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                    "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                })
            else:
                assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
                          "/static/app.css": "app.css"}
                if url.path in assets:
                    route.fulfill(path=STATIC / assets[url.path])
                else:
                    route.fulfill(status=404)

        page.route("**/*", handle)
        page.goto(ORIGIN)
        box = page.locator("#message")
        send = page.locator("#send")
        status = page.locator("#chat-status")
        playwright.expect(send).to_be_enabled()

        def submit(text):
            box.fill(text)
            with page.expect_request(ORIGIN + "/api/reply"):
                send.click()
            playwright.expect(status).to_have_text("Preparando respuesta…")
            playwright.expect(box).to_have_value("")
            playwright.expect(box).to_be_editable()
            playwright.expect(send).to_be_disabled()

        def success(text):
            pending.pop(0).fulfill(json={"text": text, "evidence": [], "persona_sources": []})
            playwright.expect(page.locator("#turns")).to_contain_text(text)
            playwright.expect(send).to_be_enabled()

        def failure():
            pending.pop(0).fulfill(status=503, json={"code": "model_unavailable"})
            playwright.expect(send).to_be_enabled()

        submit("Primero")
        page.keyboard.type("Segundo")
        assert sent == ["Primero"]
        success("Respuesta al primero.")
        playwright.expect(box).to_have_value("Segundo")
        submit("Segundo")
        success("Respuesta al segundo.")
        playwright.expect(box).to_have_value("")
        assert sent == ["Primero", "Segundo"]
        assert page.locator("#turns .prompt").all_text_contents() == ["Tú · Primero", "Tú · Segundo"]

        submit("  Recuperar si falla  ")
        failure()
        playwright.expect(box).to_have_value("  Recuperar si falla  ")

        submit("Se queda aparte")
        page.keyboard.type("Siguiente borrador")
        failure()
        playwright.expect(box).to_have_value("Siguiente borrador")
        recovery = page.locator("#unsent-drafts")
        recovery.get_by_text("Mensaje sin enviar", exact=True).click()
        playwright.expect(recovery).to_contain_text("Se queda aparte")
        recovery.get_by_role("button", name="Recuperar mensaje").click()
        playwright.expect(box).to_have_value("Se queda aparte")
        playwright.expect(recovery).to_contain_text("Siguiente borrador")
        browser.close()
