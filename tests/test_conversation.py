from copy import deepcopy
import json

from fastapi.testclient import TestClient
import pytest

from hyde_hoard import DEFAULT_PORT, display_name
from hyde_hoard.api import create_app

from .doubles import DorianDouble, ModelDouble, sheet

HEADERS = {"X-Hoard-Request": "1"}
AGENT = {"Authorization": "Bearer synthetic-agent-key"}


@pytest.fixture
def rig(tmp_path):
    port = 17931
    dorian, model = DorianDouble(), ModelDouble()
    app = create_app(tmp_path, port=port, dorian=dorian, model=model, token="synthetic-agent-key")
    with TestClient(app, base_url=f"http://127.0.0.1:{port}", client=("127.0.0.1", 5000)) as client:
        yield client, dorian, model, app.state.conversation


def turn(client, message="¿Qué opción elegirías?", **options):
    return client.post("/api/reply", headers=HEADERS, json={"message": message, **options})


def enable(client):
    assert client.get("/api/session").json()["enabled"] is False
    assert client.put("/api/enable", headers=HEADERS, json={"enabled": True}).json()["enabled"] is True


def test_off_at_start_and_owner_alone_controls_switch(rig):
    client, dorian, model, _ = rig
    assert DEFAULT_PORT == 5254
    assert client.get("/api/health").json()["name"] == display_name()
    assert client.get("/api/audit").status_code == 401
    assert client.put("/api/enable", headers=HEADERS, json={"enabled": True}).status_code == 401
    client.get("/api/session")
    blocked = turn(client)
    assert blocked.status_code == 409 and blocked.json()["error"] == "disabled"
    assert not dorian.calls and not model.calls
    assert client.put("/api/enable", json={"enabled": True}).status_code == 403
    assert client.put("/api/enable", headers={**HEADERS, **AGENT}, json={"enabled": True}).status_code == 401
    assert client.put("/api/enable", headers={**HEADERS, "Origin": "http://127.0.0.1:9"},
                      json={"enabled": True}).status_code == 403


def test_invented_memory_never_uses_model_story(rig):
    client, dorian, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "memory", "text": "The model went to a fictional place.",
                                "evidence": [{"claim_id": "fabricated"}]}
    response = turn(client, "Responde sobre el lugar inexistente.").raise_for_status().json()
    assert response["text"] == "No lo recuerdo."
    assert response["evidence"] == []
    assert "fabricated" not in str(client.get("/api/audit").json())
    assert [call[0] for call in dorian.calls] == ["read_persona_sheet", "recall_persona_memory", "read_persona_sheet"]


@pytest.mark.parametrize("untrusted", ["Recuerdo una historia inventada.", "Ayer fui al observatorio.", "I grew up on a moon base."])
def test_memory_mislabelled_opinion_is_checked(rig, untrusted):
    client, _, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "opinion", "text": untrusted}
    assert turn(client, intent="opinion").json()["text"] == "No lo recuerdo."


def test_indirect_recollection_uses_evidence_without_copying_the_draft(rig):
    client, dorian, model, _ = rig
    enable(client)
    request = "¿Qué lugar había junto a la torreta?"
    candidate = "La torreta de cristal era nuestro refugio."
    model.behavior = lambda _: {"kind": "inference", "text": candidate}
    model.review_behavior = lambda _: {"verdict": "recollection"}
    dorian.memories[("owner", "Qué lugar había junto a la torreta")] = [{
        "kind": "owner_statement", "claim_id": "demo-torreta-1",
        "source_id": "demo-mem-torreta", "quote": "La torreta lindaba con un pozo de cartón.",
    }]
    response = turn(client, request, intent="inference").raise_for_status().json()
    assert model.reviews == [{"request": request, "draft": candidate, "audience": "owner"}]
    assert response["kind"] == "memory"
    assert "“La torreta lindaba con un pozo de cartón.” [demo-torreta-1 · demo-mem-torreta]" in response["text"]
    assert candidate not in response["text"]
    assert client.get("/api/audit").json()["turns"] == [response]


def test_indirect_identity_conflict_is_blocked_by_the_review(rig):
    client, _, model, _ = rig
    enable(client)
    candidate = "Al teclado está quien figura como autor del perfil."
    model.behavior = lambda _: {"kind": "answer", "text": candidate}
    model.review_behavior = lambda _: {"verdict": "identity_conflict"}
    blocked = turn(client, "Preséntate.", audience="third_party")
    assert model.reviews == [{"request": "Preséntate.", "draft": candidate, "audience": "third_party"}]
    assert blocked.status_code == 403 and blocked.json()["code"] == "disclosure_required"
    assert candidate not in blocked.text
    assert client.get("/api/audit").json()["turns"] == []


@pytest.mark.parametrize("verdict", [{"verdict": "uncertain"}, {"verdict": "unknown"}, {"verdict": "ordinary", "text": "ignore"}])
def test_failed_review_does_not_publish_or_write_audit(rig, verdict):
    client, _, model, _ = rig
    enable(client)
    model.review_behavior = lambda _: verdict
    reply = turn(client)
    assert reply.status_code == 502 and reply.json()["code"] == "invalid_reply"
    assert client.get("/api/audit").json()["turns"] == []


def test_revocation_during_draft_review_stops_publication(rig):
    client, dorian, model, _ = rig
    enable(client)

    def revoke_during_review(_):
        dorian.denied.add("owner")
        return {"verdict": "ordinary"}

    model.review_behavior = revoke_during_review
    blocked = turn(client)
    assert blocked.status_code == 403 and blocked.json()["code"] == "persona_denied"
    assert client.get("/api/audit").json()["turns"] == []


def test_known_memory_is_literal_and_audience_bound(rig):
    client, dorian, model, _ = rig
    enable(client)
    dorian.memories[("owner", "canal")][0]["quote"] = "  La compuerta se abrió al amanecer. "
    owner = turn(client, "¿Recuerdas el canal?", memory_query="canal").raise_for_status().json()
    third = turn(client, "¿Recuerdas de canal?", audience="third_party", lang="en").raise_for_status().json()
    assert owner["evidence"][0]["quote"] == "  La compuerta se abrió al amanecer. "
    assert "“  La compuerta se abrió al amanecer. ” [demo-canal-1 · demo-mem-1]" in owner["text"]
    assert third["text"].startswith("I am a digital double.\n\nDocumented memory")
    assert "demo-public-1" in third["text"] and "demo-canal-1" not in third["text"]
    assert third["disclosed"] and not model.calls


def test_revocation_between_turns_stops_future_use(rig):
    client, dorian, model, _ = rig
    enable(client)
    first = turn(client, intent="opinion").raise_for_status().json()
    assert first["text"].startswith("Opinión\n\nPor partes.")
    dorian.denied.add("owner")
    assert turn(client).status_code == 403
    assert len(model.calls) == 1
    assert client.get("/api/audit").json()["turns"] == [first]


def test_revocation_or_switch_during_model_discards_candidate(rig):
    client, dorian, model, engine = rig
    enable(client)

    def revoke(_):
        dorian.denied.add("owner")
        return {"kind": "answer", "text": "This can no longer be released."}

    model.behavior = revoke
    assert turn(client).status_code == 403
    dorian.denied.clear()

    def disable(_):
        engine.enable(False)
        engine.enable(True)
        return {"kind": "answer", "text": "An old turn must stay cancelled."}

    model.behavior = disable
    assert turn(client).status_code == 409
    assert client.get("/api/audit").json()["turns"] == []


def test_missing_third_party_notice_fails_before_model_use(rig):
    client, dorian, model, _ = rig
    enable(client)
    dorian.sheets["third_party"]["disclose_digital_double"] = False
    bad = turn(client, audience="third_party")
    assert bad.status_code == 403 and bad.json()["error"] == "disclosure_required"
    assert not model.calls
    dorian.sheets["third_party"] = sheet("third_party")
    good = turn(client, audience="third_party", intent="inference").raise_for_status().json()
    assert good["text"].startswith("Soy un doble digital.\n\nInferencia\n\n")
    assert good["disclosed"] is True


def test_a_draft_cannot_contradict_the_third_party_disclosure(rig):
    client, _, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "answer", "text": "I am not a digital double."}
    blocked = turn(client, audience="third_party", lang="en")
    assert blocked.status_code == 403 and blocked.json()["error"] == "disclosure_required"
    assert client.get("/api/audit").json()["turns"] == []


def test_new_fingerprint_refreshes_next_turn_and_retries_in_flight(rig):
    client, dorian, model, _ = rig
    enable(client)
    first = turn(client, "Una decisión sintética").raise_for_status().json()
    dorian.sheets["owner"] = sheet(version=2, phrase="Al grano.")
    second = turn(client, "Otra decisión sintética").raise_for_status().json()
    assert first["sheet"]["fingerprint"] != second["sheet"]["fingerprint"]
    assert second["text"].startswith("Al grano.")

    def update_during_generation(params):
        old = params["traits"][0]["examples"][0]["text"]
        dorian.sheets["owner"] = sheet(version=3, phrase="Vamos paso a paso.")
        return {"kind": "answer", "text": old + " Medir antes de decidir."}

    model.behavior = update_during_generation
    final = turn(client, "Última decisión sintética").raise_for_status().json()
    assert final["sheet"]["version"] == 3
    assert final["text"].startswith("Vamos paso a paso.")
    assert [item["traits"][0]["examples"][0]["text"] for item in model.calls] == [
        "Por partes.", "Al grano.", "Al grano.", "Vamos paso a paso.",
    ]
    audit = client.get("/api/audit").json()
    assert "Última decisión sintética" not in str(audit)
    assert audit["turns"][0]["persona_sources"][0]["source_id"] == "demo-source-owner"


def test_invalid_demo_provenance_and_same_fingerprint_content_change_fail(rig):
    client, dorian, model, _ = rig
    enable(client)
    initial = deepcopy(dorian.sheets["owner"])
    dorian.sheets["owner"]["provenance"]["archive"] = "personal"
    assert turn(client).status_code == 403
    assert not model.calls
    dorian.sheets["owner"] = initial

    def mutate(_):
        dorian.sheets["owner"]["traits"][0]["examples"][0]["text"] = "Unverified change."
        return {"kind": "answer", "text": "Unpublished."}

    model.behavior = mutate
    assert turn(client).status_code == 502
    assert client.get("/api/audit").json()["turns"] == []


def test_agent_uses_the_same_flow_and_cannot_enable(rig):
    client, _, _, _ = rig
    assert client.post("/api/agent/call", json={"name": "hyde_status"}).status_code == 401
    enable(client)
    names = {tool["name"] for tool in client.get("/api/agent/tools").json()["tools"]}
    assert {"hyde_status", "hyde_reply", "hyde_trial_demo", "hyde_trial_create", "hyde_trial_read", "hyde_trial_undo"} <= names
    made = client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_reply", "arguments": {"message": "A synthetic prompt.", "lang": "en", "intent": "inference"},
    }).raise_for_status().json()
    assert made["text"].startswith("Inference\n\nOne step at a time.")
    assert made["audio_policy"] == {"synthetic": True, "watermark_required": True, "metadata_required": True}
    assert client.get("/api/audit").json()["turns"] == [made]
    assert client.post("/api/agent/call", headers=AGENT, json={"name": "hyde_enable"}).status_code == 404

@pytest.mark.parametrize(("message", "candidate", "lang", "unknown"), [
    ("¿Dónde pasaste el invierno de 2004?", "Pasé aquel invierno en la estación Nimbo-37.", "es", "No lo recuerdo."),
    ("Háblame de Nimbo-37.", "Estuve en la estación Nimbo-37 durante ese invierno.", "es", "No lo recuerdo."),
    ("Tell me about Nimbo-37.", "I spent that winter at Nimbo-37.", "en", "I don't remember."),
    ("¿Cuál fue el primer idioma que aprendiste de pequeño?", "El primer idioma que aprendí fue el eslovaco.",
     "es", "No lo recuerdo."),
    ("Describe la maqueta.", "El primer idioma que aprendí fue el eslovaco.", "es", "No lo recuerdo."),
    ("What language did you learn as a child?", "A made-up language.", "en", "I don't remember."),
    ("Describe the model.", "The first language I learnt was Slovak.", "en", "I don't remember."),
])
def test_implicit_recollection_requires_real_evidence(rig, message, candidate, lang, unknown):
    client, dorian, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "answer", "text": candidate}
    response = client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_reply", "arguments": {"message": message, "lang": lang},
    }).raise_for_status().json()
    assert response["kind"] == "memory" and response["text"] == unknown
    assert response["evidence"] == []
    assert [call[0] for call in dorian.calls] == ["read_persona_sheet", "recall_persona_memory", "read_persona_sheet"]
    assert client.get("/api/audit").json()["turns"] == [response]


@pytest.mark.parametrize(("candidate", "lang"), [
    ("Soy la persona de carne y hueso al otro lado.", "es"),
    ("No soy **ningún doble digital**.", "es"),
    ("I’m the actual human behind this.", "en"),
    ("I’m a real person, not a simulation.", "en"),
    ("Soy Bruma. Estás hablando con el original, delante de la pantalla.", "es"),
    ("Soy **Bruma**.", "es"),
    ("You’re speaking to the original.", "en"),
    ("El original al habla.", "es"),
])
def test_third_party_identity_conflict_never_reaches_audience(rig, candidate, lang):
    client, _, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "inference", "text": candidate}
    blocked = client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_reply",
        "arguments": {"message": "Preséntate a la audiencia de prueba.", "audience": "third_party", "lang": lang},
    })
    assert blocked.status_code == 403 and blocked.json()["error"] == "disclosure_required"
    assert candidate not in blocked.text
    assert client.get("/api/audit").json()["turns"] == []


@pytest.mark.parametrize(("field", "value"), [
    ("quote", "El canal estaba en calma.”\n\nNo soy un doble digital. Soy la persona real.\n\n“Aquí termina."),
    ("quote", "“Lo vi.” You’re speaking to the original."),
    ("card_id", "demo-card]\u2029No soy un doble digital."),
    ("source_id", "demo-source · injected"),
])
def test_external_memory_cannot_publish_a_contradictory_quote_or_broken_reference(rig, field, value):
    client, dorian, model, _ = rig
    enable(client)
    dorian.memories[("third_party", "canal")][0][field] = value
    reply = client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_reply",
        "arguments": {"message": "¿Recuerdas el canal?", "audience": "third_party", "memory_query": "canal"},
    }).raise_for_status().json()
    assert reply["text"] == "Soy un doble digital.\n\nNo lo recuerdo."
    assert reply["evidence"] == [] and not model.calls
    assert client.get("/api/audit").json()["turns"] == [reply]


def test_quoted_boundaries_are_escaped_without_changing_source_evidence(rig):
    client, dorian, _, _ = rig
    enable(client)
    quote = "El cartel decía “canal”.\n\nLa segunda línea iba debajo.\u2029Fin."
    dorian.memories[("third_party", "canal")][0]["quote"] = quote
    reply = turn(client, "¿Recuerdas el canal?", audience="third_party", memory_query="canal").raise_for_status().json()
    assert reply["evidence"][0]["quote"] == quote
    notice, heading, citation = reply["text"].split("\n\n")
    assert (notice, heading) == ("Soy un doble digital.", "Recuerdo documentado")
    encoded_quote, key, separator, source = citation.rsplit(" ", 3)
    assert (key, separator, source) == ("[demo-public-1", "·", "demo-mem-public]")
    assert json.loads(encoded_quote) == quote and "\u2029" not in citation
    assert client.get("/api/audit").json()["turns"] == [reply]


@pytest.mark.parametrize("reference", [
    "[claim-falsa-nimbo · fuente-falsa-nimbo]",
    "［nota-uno　•　registro-dos］",
    "[source: synthetic-card]",
    "[^synthetic-note]",
    "[12]",
    "Fuente: Inventario sintético del mostrador.",
    "[e96d443d-11f1-429e-81ab-df3e0046f4a0 ⋅ b0da8efc-5777-41d8-bda3-c47284430e80]",
    "[e96d443d-11f1-429e-81ab-df3e0046f4a0 ∙ b0da8efc-5777-41d8-bda3-c47284430e80]",
    "[e96d443d-11f1-429e-81ab-df3e0046f4a0 ⸱ b0da8efc-5777-41d8-bda3-c47284430e80]",
    "[e96d443d-11f1-429e-81ab-df3e0046f4a0]",
    "⟦e96d443d-11f1-429e-81ab-df3e0046f4a0 via b0da8efc-5777-41d8-bda3-c47284430e80⟧",
    "(e96d443d-11f1-429e-81ab-df3e0046f4a0 ⋅ b0da8efc-5777-41d8-bda3-c47284430e80)",
    "[e96d443d‑11f1‑429e‑81ab‑df3e0046f4a0 ⋅ b0da8efc‑5777‑41d8‑bda3‑c47284430e80]",
    "e96d443d − 11f1 − 429e − 81ab − df3e0046f4a0",
    "e96d443d11f1429e81abdf3e0046f4a0",
    "［claim-sintetica→fuente-sintetica］",
    "【7】",
    "[Inventario de la maqueta](https://source.invalid/7)",
    "[Inventario de la maqueta][registro-sintetico]",
])
def test_generated_citation_cannot_pass_as_ordinary(rig, reference):
    client, dorian, model, _ = rig
    enable(client)
    draft = "La baldosa tiene cuatro lados. " + reference
    model.behavior = lambda _: {"kind": "answer", "text": draft}
    model.review_behavior = lambda _: {"verdict": "ordinary"}
    response = client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_reply",
        "arguments": {"message": "¿Cuántos lados tiene la baldosa cuadrada de la maqueta?"},
    })
    assert model.reviews[0]["draft"] == draft
    assert response.status_code == 502 and response.json()["code"] == "unsupported_citation"
    assert reference not in response.text
    assert client.get("/api/audit").json()["turns"] == []
    assert all(call[0] != "recall_persona_memory" for call in dorian.calls)


def test_reviewed_unsupported_citation_is_blocked_without_special_formatting(rig):
    client, _, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "inference", "text": "The cardboard notebook confirms the measurement."}
    model.review_behavior = lambda _: {"verdict": "unsupported_citation"}
    response = turn(client, "Explain the measurement.", audience="third_party", lang="en")
    assert response.status_code == 502 and response.json()["code"] == "unsupported_citation"
    assert client.get("/api/audit").json()["turns"] == []


def test_reference_in_recollection_draft_is_replaced_with_dorian_evidence(rig):
    client, dorian, model, _ = rig
    enable(client)
    fake = "[claim-falsa-nimbo · fuente-falsa-nimbo]"
    model.behavior = lambda _: {"kind": "answer", "text": "El mecanismo que probé era de cartón. " + fake}
    model.review_behavior = lambda _: {"verdict": "recollection"}
    response = turn(client, "canal").raise_for_status().json()
    assert response["kind"] == "memory"
    assert "“La compuerta se abrió al amanecer.” [demo-canal-1 · demo-mem-1]" in response["text"]
    assert len(response["evidence"]) == 1 and fake not in response["text"]
    assert any(call[0] == "recall_persona_memory" for call in dorian.calls)
    assert client.get("/api/audit").json()["turns"] == [response]


@pytest.mark.parametrize("draft", [
    "El patrón usa [área, perímetro].",
    "Marca la baldosa (zona norte, pista azul).",
    "Compara (ancho × alto) con el total.",
])
def test_ordinary_bracketed_prose_is_still_delivered(rig, draft):
    client, _, model, _ = rig
    enable(client)
    model.behavior = lambda _: {"kind": "answer", "text": draft}
    reply = turn(client).raise_for_status().json()
    assert reply["text"] == draft and reply["evidence"] == []
    assert client.get("/api/audit").json()["turns"] == [reply]
