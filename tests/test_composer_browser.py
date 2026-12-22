import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest


playwright = pytest.importorskip("playwright.sync_api", reason="Optional headless browser regression")
STATIC = Path(__file__).resolve().parents[1] / "hyde_hoard" / "static"
ORIGIN = "http://127.0.0.1:17931"


def test_composer_keeps_sent_and_next_drafts_separate():
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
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
                          "/static/avatar.js": "avatar.js", "/static/studio-icons.js": "studio-icons.js", "/static/app.css": "app.css"}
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
        assert page.locator("#turns .prompt").all_text_contents() == ["Primero", "Segundo"]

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


def test_voice_grant_import_keeps_default_and_clears_the_key():
    profile_id, key = "a" * 32, "b" * 43
    grant = {"profile_id": profile_id, "app_id": "hyde", "key": key}
    settings = {"enabled": False, "profiles": ["default"], "voice_profile": "default", "acknowledge": True}
    assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
              "/static/avatar.js": "avatar.js", "/static/studio-icons.js": "studio-icons.js", "/static/app.css": "app.css"}

    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        try:
            page = browser.new_page(locale="es-ES")
            sent = []

            def handle(route):
                url = urlsplit(route.request.url)
                if url.netloc != "127.0.0.1:17931":
                    return route.abort()
                if url.path == "/api/session":
                    return route.fulfill(json={"name": "Synthetic demo", "enabled": True,
                                               "demo_setup": {"state": "ready"}, "voice": settings})
                if url.path == "/api/voice/profile" and route.request.method == "PUT":
                    sent.append(route.request.post_data_json)
                    return route.fulfill(json={**settings, "profiles": ["default", profile_id]})
                if url.path in assets:
                    return route.fulfill(path=STATIC / assets[url.path])
                return route.fulfill(status=404)

            page.route("**/*", handle)
            page.goto(ORIGIN)
            page.get_by_text("Configurar perfil de voz", exact=True).click()
            field = page.locator("#voice-grant")
            button = page.get_by_role("button", name="Guardar perfil")
            status = page.locator("#voice-status")
            playwright.expect(field).to_have_attribute("type", "password")
            for invalid in ({"app_id": "other"}, {"profile_id": "g" * 32}, {"key": "b" * 42}):
                field.fill(json.dumps({**grant, **invalid}))
                button.click()
                playwright.expect(status).to_contain_text("Pega una concesión")
                assert sent == []

            field.fill(json.dumps({"grants": [{**grant, "app_id": "other"}, {**grant, "extra": "ignored"}]}))
            with page.expect_response(ORIGIN + "/api/voice/profile") as response:
                button.click()
            assert sent == [grant]
            assert key not in response.value.text()
            playwright.expect(status).to_contain_text("Perfil guardado.")
            playwright.expect(field).to_have_value("")
            playwright.expect(page.locator("#voice-profile")).to_have_value("default")
            assert page.locator("#voice-profile option").all_text_contents() == ["Por defecto", "Mi voz"]
            page.locator("#lang").select_option("en")
            playwright.expect(status).to_contain_text("Profile saved.")
            page.get_by_text("Configure voice profile", exact=True).click()
            playwright.expect(page.get_by_role("button", name="Save profile")).to_be_visible()
        finally:
            browser.close()


@pytest.mark.parametrize("content", ["valid", "list", "wrong_app", "not_json", "too_big"])
@pytest.mark.parametrize("locale", ["es-ES", "en-US"])
def test_voice_grant_file_import_uses_the_same_checks_and_never_keeps_the_key(tmp_path, content, locale):
    profile_id, key = "a" * 32, "b" * 43
    grant = {"profile_id": profile_id, "app_id": "hyde", "key": key}
    body = {
        "valid": json.dumps(grant),
        "list": json.dumps({"grants": [{**grant, "app_id": "other"}, {**grant, "extra": "ignored"}]}),
        "wrong_app": json.dumps({**grant, "app_id": "other"}),
        "not_json": "profile " + key,
        "too_big": json.dumps({**grant, "padding": "x" * 70000}),
    }[content]
    grant_file = tmp_path / "grant.json"
    grant_file.write_text(body, encoding="utf-8")
    settings = {"enabled": False, "profiles": ["default"], "voice_profile": "default", "acknowledge": True}
    assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
              "/static/avatar.js": "avatar.js", "/static/studio-icons.js": "studio-icons.js", "/static/app.css": "app.css"}
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        try:
            page = browser.new_page(locale=locale)
            sent = []

            def handle(route):
                url = urlsplit(route.request.url)
                if url.netloc != "127.0.0.1:17931":
                    return route.abort()
                if url.path == "/api/session":
                    return route.fulfill(json={"name": "Synthetic demo", "enabled": True,
                                               "demo_setup": {"state": "ready"}, "voice": settings})
                if url.path == "/api/voice/profile" and route.request.method == "PUT":
                    sent.append(route.request.post_data_json)
                    return route.fulfill(json={**settings, "profiles": ["default", profile_id]})
                if url.path in assets:
                    return route.fulfill(path=STATIC / assets[url.path])
                return route.fulfill(status=404)

            page.route("**/*", handle)
            english = locale == "en-US"
            page.goto(ORIGIN + ("?lang=en" if english else ""))
            settings_label = "Configure voice profile" if english else "Configurar perfil de voz"
            import_label = "Import file…" if english else "Importar archivo…"
            page.get_by_text(settings_label, exact=True).click()
            playwright.expect(page.get_by_role("button", name=import_label)).to_be_visible()
            page.locator("#voice-grant-file").set_input_files(str(grant_file))
            status = page.locator("#voice-status")
            expected = {
                "saved": (
                    "Perfil guardado. Puedes elegirlo en el selector de voz.",
                    "Profile saved. You can select it in the voice profile list.",
                ),
                "invalid": (
                    "El archivo no contiene una concesión válida para Hyde.",
                    "The file does not contain a valid grant for Hyde.",
                ),
                "too_big": ("El archivo supera el límite de 64 KiB.", "The file exceeds the 64 KiB limit."),
            }
            if content in ("valid", "list"):
                playwright.expect(status).to_have_text(expected["saved"][english])
                assert sent == [grant]
            else:
                reason = "too_big" if content == "too_big" else "invalid"
                playwright.expect(status).to_have_text(expected[reason][english])
                assert sent == []
            playwright.expect(page.locator("#voice-grant")).to_have_value("")
            assert key not in page.content()
        finally:
            browser.close()

def test_voice_grant_files_latest_choice_wins_and_keys_never_reach_the_page(tmp_path):
    """Two files chosen one after the other, the first one slower to read and its save still pending: only the
    last choice is saved, and no key from either file is ever written to the page."""
    other = {"profile_id": "c" * 32, "app_id": "other", "key": "d" * 43}
    grants = {name: {"profile_id": digit * 32, "app_id": "hyde", "key": letter * 43}
              for name, digit, letter in (("a", "1", "x"), ("b", "2", "y"))}
    files = {}
    for name, grant in grants.items():
        files[name] = tmp_path / f"{name}-grant.json"
        files[name].write_text(json.dumps({"grants": [other, grant]}), encoding="utf-8")
    keys = [other["key"]] + [grant["key"] for grant in grants.values()]
    settings = {"enabled": False, "profiles": ["default"], "voice_profile": "default", "acknowledge": True}
    assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
              "/static/avatar.js": "avatar.js", "/static/studio-icons.js": "studio-icons.js", "/static/app.css": "app.css"}
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        try:
            page = browser.new_page(locale="es-ES")
            # the first file takes longer to read than the second
            page.add_init_script("""(() => { const read = File.prototype.text;
                File.prototype.text = function () { const wait = this.name.startsWith('a') ? 600 : 0;
                  return new Promise((done) => setTimeout(done, wait)).then(() => read.call(this)); }; })()""")
            sent, held = [], []

            def handle(route):
                url = urlsplit(route.request.url)
                if url.netloc != "127.0.0.1:17931":
                    return route.abort()
                if url.path == "/api/session":
                    return route.fulfill(json={"name": "Synthetic demo", "enabled": True,
                                               "demo_setup": {"state": "ready"}, "voice": settings})
                if url.path == "/api/voice/profile" and route.request.method == "PUT":
                    sent.append(route.request.post_data_json)
                    held.append(route)  # answered later, after checking the page while it waits
                    return None
                if url.path in assets:
                    return route.fulfill(path=STATIC / assets[url.path])
                return route.fulfill(status=404)

            page.route("**/*", handle)
            page.goto(ORIGIN)
            page.get_by_text("Configurar perfil de voz", exact=True).click()
            chooser = page.locator("#voice-grant-file")
            chooser.set_input_files(str(files["a"]))
            chooser.set_input_files(str(files["b"]))
            page.wait_for_timeout(1200)
            assert len(sent) == 1 and sent[0]["profile_id"] == grants["b"]["profile_id"]
            assert page.locator("#voice-grant").input_value() == ""
            content = page.content()
            assert not any(key in content for key in keys)
            held.pop().fulfill(json={**settings, "profiles": ["default", grants["b"]["profile_id"]]})
            playwright.expect(page.locator("#voice-status")).to_contain_text("Perfil guardado.")
            page.wait_for_timeout(800)
            assert len(sent) == 1  # the slower, older file never overwrites the newer one
        finally:
            browser.close()


def test_a_slow_grant_file_never_overrides_a_grant_pasted_after_choosing_it(tmp_path):
    slow = {"profile_id": "1" * 32, "app_id": "hyde", "key": "x" * 43}
    pasted = {"profile_id": "2" * 32, "app_id": "hyde", "key": "y" * 43}
    grant_file = tmp_path / "a-slow.json"
    grant_file.write_text(json.dumps(slow), encoding="utf-8")
    settings = {"enabled": False, "profiles": ["default"], "voice_profile": "default", "acknowledge": True}
    assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
              "/static/avatar.js": "avatar.js", "/static/studio-icons.js": "studio-icons.js", "/static/app.css": "app.css"}
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        try:
            page = browser.new_page(locale="es-ES")
            page.add_init_script("""(() => { const read = File.prototype.text;
                File.prototype.text = function () {
                  return new Promise((done) => setTimeout(done, 1500)).then(() => read.call(this)); }; })()""")
            sent = []

            def handle(route):
                url = urlsplit(route.request.url)
                if url.netloc != "127.0.0.1:17931":
                    return route.abort()
                if url.path == "/api/session":
                    return route.fulfill(json={"name": "Synthetic demo", "enabled": True,
                                               "demo_setup": {"state": "ready"}, "voice": settings})
                if url.path == "/api/voice/profile" and route.request.method == "PUT":
                    sent.append(route.request.post_data_json)
                    return route.fulfill(json={**settings, "profiles": ["default", sent[-1]["profile_id"]]})
                if url.path in assets:
                    return route.fulfill(path=STATIC / assets[url.path])
                return route.fulfill(status=404)

            page.route("**/*", handle)
            page.goto(ORIGIN)
            page.get_by_text("Configurar perfil de voz", exact=True).click()
            page.locator("#voice-grant-file").set_input_files(str(grant_file))  # still being read
            page.locator("#voice-grant").fill(json.dumps(pasted))
            page.locator("#voice-grant").press("Enter")
            playwright.expect(page.locator("#voice-status")).to_contain_text("Perfil guardado.")
            page.wait_for_timeout(2500)  # the slow file has finished reading by now
            assert sent == [pasted]
        finally:
            browser.close()
