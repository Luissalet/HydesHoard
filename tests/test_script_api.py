"""Scripts through the page, the agent tools, the proposals and the family's materials. Every text and voice is invented."""

import pytest
from fastapi.testclient import TestClient

from hyde_hoard.api import create_app
from hyde_hoard.errors import DomainError
from hyde_hoard.voice import Voice

PORT = 5254
AGENT = {"Authorization": "Bearer scripts-test"}
OWNER = {"X-Hoard-Request": "1"}
TEXT = "# Junta\n\nBuenas tardes. Hoy hablamos del huerto de la azotea.\n\n## Coste\n\nCuesta novecientos euros en total. Lo pagamos entre todos los vecinos."


class HeardVoice(Voice):
    """A recogniser that reads the words of the invented sound."""

    def transcribe(self, recording, mime, lang, *, prompt=None):
        text = recording.decode()
        if text == "-":
            raise DomainError("no_speech", 422)
        return text


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, port=PORT, token="scripts-test", voice=HeardVoice(tmp_path / "voice-settings.json"))
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", client=("127.0.0.1", 1)) as value:
        value.get("/api/session")
        yield value


def tool(client, name, status=200, headers=(), **arguments):
    response = client.post("/api/agent/call", headers={**AGENT, **dict(headers)}, json={"name": name, "arguments": arguments})
    assert response.status_code == status, response.text
    return response.json()


def rehearse(client, script, *phrases):
    begun = client.post(f"/api/scripts/{script}/rehearsals", headers=OWNER).json()
    at, seen = 0, []
    for phrase in phrases:
        seen.append(client.post(f"/api/scripts/rehearsals/{begun['id']}/speech?start_ms={at}&end_ms={at + 2000}", content=phrase.encode(),
                                headers={**OWNER, "Content-Type": "audio/wav"}).json())
        at += 2500
    return seen, client.post(f"/api/scripts/rehearsals/{begun['id']}/finish", headers=OWNER, json={"seconds": at / 1000}).json()


def test_a_rehearsal_follows_the_voice_and_the_agent_only_gets_measurements(client):
    made = client.post("/api/scripts", headers=OWNER, json={"text": TEXT, "target_s": 30}).json()
    seen, view = rehearse(client, made["id"], "buenas tardes hoy hablamos del huerto de la azotea", "-", "cuesta casi mil euros")
    assert seen[0]["place"]["block"] == made["blocks"][2]["id"] and seen[1]["text"] == ""
    tried = view["tries"][0]
    assert tried["target_s"] == 30 and tried["said"] == 2 and tried["changed"] == 1 and tried["unread"] == 1
    changed = next(item for item in tried["sentences"] if item["state"] == "changed")
    assert changed["heard"] == "cuesta casi mil euros"
    shown = tool(client, "script_get", id=made["id"])["tries"][0]
    assert shown["changed"] == 1 and "casi mil" not in str(shown)
    kept = client.put(f"/api/scripts/{made['id']}/sentence", headers=OWNER,
                      json={"block": changed["block"], "index": changed["index"], "text": "Cuesta casi mil euros en total."}).json()
    assert kept["blocks"][2]["text"].startswith("Cuesta casi mil euros en total. Lo pagamos")
    assert client.post(f"/api/scripts/rehearsals/{'0' * 32}/finish", headers=OWNER, json={"seconds": 1}).status_code == 404


def test_the_pages_are_for_the_owner(client):
    made = tool(client, "script_create", text=TEXT)
    client.cookies.clear()
    assert client.get(f"/api/scripts/{made['id']}").status_code == 401
    assert client.post("/api/scripts", headers=OWNER, json={"text": TEXT}).status_code == 401


def test_an_agent_proposes_and_the_person_decides_each_change(client):
    made = tool(client, "script_create", text=TEXT)
    uri, first, cost = made["uri"], made["blocks"][0]["id"], made["blocks"][2]["id"]
    who = {"X-Agent-Id": "ayudante", "X-Agent-Session": "s1"}
    opened = tool(client, "proposal_open", headers=who, uri=uri, request="Hazlo más corto")
    tool(client, "script_edit", headers=who, id=made["id"], block=first, text="Buenas tardes. Hoy, el huerto.")
    tool(client, "script_edit", headers=who, id=made["id"], action="add", after=cost, kind="cue", text="pausa 2 s")
    tool(client, "script_edit", headers=who, id=made["id"], action="settings", target_s=20)
    assert tool(client, "script_get", headers=who, id=made["id"])["blocks"][0]["text"] == "Buenas tardes. Hoy, el huerto."
    pid = opened.get("id") or opened["proposal"]["id"]
    tool(client, "proposal_ready", headers=who, proposal=pid, summary="Más corto")
    assert client.get(f"/api/scripts/{made['id']}").json()["blocks"][0]["text"] == made["blocks"][0]["text"]
    tool(client, "proposal_decide", proposal=pid, keep="all")
    after = client.get(f"/api/scripts/{made['id']}").json()
    assert after["blocks"][0]["text"] == "Buenas tardes. Hoy, el huerto." and after["target_s"] == 20
    assert [item["kind"] for item in after["blocks"]] == ["say", "heading", "say", "cue"]


def test_the_family_lists_reads_and_takes_scripts(client):
    made = tool(client, "script_create", text=TEXT, source={"uri": "hoard://cicero/deck/7", "title": "Azotea"})
    listed = client.get("/api/family/things", headers=AGENT).json()["things"]
    assert [item["title"] for item in listed] == ["Junta"] and listed[0]["made_from"] == "hoard://cicero/deck/7"
    shown = client.get("/api/family/things/preview", params={"uri": made["uri"]}, headers=AGENT).json()
    assert "huerto de la azotea" in str(shown["blocks"])


def test_a_document_becomes_a_script(client, tmp_path):
    file = tmp_path / "charla.md"
    file.write_text(TEXT, encoding="utf-8")
    assert tool(client, "script_create", path=str(file))["title"] == "charla"
    sent = client.post("/api/scripts/upload?name=charla.txt", headers=OWNER, content="Hola a todos.\n\nEmpezamos.".encode())
    assert [item["text"] for item in sent.json()["blocks"]] == ["Hola a todos.", "Empezamos."]
    assert tool(client, "script_create", 415, path=str(tmp_path / "x.exe"))["code"] == "script_document_type"
    assert tool(client, "script_create", 422)["code"] == "invalid_fields"


def test_the_shared_catalogue_keeps_the_tools_of_the_double(client):
    names = {item["name"] for item in client.get("/api/agent/tools").json()["tools"]}
    assert {"hyde_status", "hyde_reply", "script_create", "script_edit", "script_get", "proposal_open"} <= names


def pdf(*lines):
    """A PDF of one page, written by hand."""
    drawn = ("BT /F1 12 Tf 60 760 Td 16 TL " + " T* ".join(f"({line}) Tj" for line in lines) + " ET").encode()
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawn), drawn), b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, part)
    table = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % n for n in at)
    return out + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % table


def test_a_pdf_becomes_a_script(tmp_path):
    from hyde_hoard.script_api import read_document

    file = tmp_path / "Charla.pdf"
    file.write_bytes(pdf("Buenos dias a todos y gracias por venir esta tarde.", "Hoy os cuento como se seca un muro de adobe."))
    title, text = read_document(file)
    assert title == "Charla" and "Buenos dias a todos" in text and "muro de adobe" in text
