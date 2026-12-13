import json

from hyde_hoard.cadence import Cadence
from hyde_hoard.voice import Voice

from .test_conversation import AGENT, HEADERS, turn
from .test_voice import GRANT, PROFILE, agent, live, settings, voice_rig

URL = "/api/voice/cadence"
PROFILE_DATA = {"version": "hoard.cadence/v1", "words_per_minute": 180.0,
                "median_pause_seconds": 0.65, "pause_count": 1, "words": 10}


def test_owner_can_apply_and_remove_cadence_without_changing_voice_or_text(voice_rig):
    client, requests, _, prefs = voice_rig
    settings(client, voice_profile=PROFILE).raise_for_status()
    assert client.put(URL, headers=AGENT, json=PROFILE_DATA).status_code == 401
    assert client.delete(URL, headers=AGENT).status_code == 401
    client.put(URL, headers=HEADERS, json=PROFILE_DATA).raise_for_status()
    client.put("/api/voice/settings", headers=HEADERS, json={"dictation_pause_ms": 1200}).raise_for_status()
    assert Voice(prefs).settings()["cadence"] == PROFILE_DATA
    status = agent(client, "hyde_status").json()["voice"]
    assert status["cadence_playback"] == {"speed": 1.2, "pause_ms": 650}
    reply = agent(client, "hyde_reply", message="¿Qué harías?", speak=True).raise_for_status().json()
    body = json.loads(requests[-1].content)
    assert body["profile"] == GRANT and body["speed"] == 1.2
    assert body["text"] == "Por partes. [[pause:650ms]] Primero comprobaría la medida."
    assert "[[" not in reply["text"]
    assert client.get("/api/audit").json()["turns"][0]["text"] == reply["text"]
    assert turn(client, speak=True, audience="third_party").json()["voice"]["state"] == "blocked"
    client.delete(URL, headers=HEADERS).raise_for_status()
    assert agent(client, "hyde_status").json()["voice"]["cadence_playback"] is None
    plain = turn(client, speak=True).raise_for_status().json()
    body = json.loads(requests[-1].content)
    assert body["text"] == plain["text"] and "speed" not in body and body["profile"] == GRANT


def test_cadence_keeps_cues_disclosure_and_voice_fallback(voice_rig):
    client, requests, flags, _ = voice_rig
    client.put(URL, headers=HEADERS, json=PROFILE_DATA).raise_for_status()
    settings(client).raise_for_status()
    live(client, speak=True)
    bodies = [json.loads(r.content) for r in requests if r.method == "POST"]
    assert bodies[0]["text"] == "Un momento." and "speed" not in bodies[0]
    assert bodies[1]["speed"] == 1.2
    turn(client, speak=True, audience="third_party").raise_for_status()
    assert json.loads(requests[-1].content)["text"].startswith("Soy un doble digital.\n\nPor partes.")
    settings(client, voice_profile=PROFILE).raise_for_status()
    flags["profile_denied"] = True
    reply = turn(client, speak=True).raise_for_status().json()
    assert reply["voice"]["warning"]["code"] == "voice_profile_fallback"
    assert json.loads(requests[-1].content)["text"] == json.loads(requests[-2].content)["text"]


def test_invalid_profile_does_not_replace_previous_timing(voice_rig):
    client, _, _, prefs = voice_rig
    client.put(URL, headers=HEADERS, json=PROFILE_DATA).raise_for_status()
    for fields in ({"version": "other"}, {"audio": "not a statistic"}, {"words_per_minute": -1},
                   {"words_per_minute": "150"}, {"pause_count": True}, {"words": 1}, {"pause_count": 0},
                   {"median_pause_seconds": None}, {"median_pause_seconds": 0}):
        assert client.put(URL, headers=HEADERS, json={**PROFILE_DATA, **fields}).status_code == 422
    assert Voice(prefs).settings()["cadence"] == PROFILE_DATA


def test_sparse_pauses_and_half_up_rounding():
    sparse = Cadence(**{**PROFILE_DATA, "words": 500})
    assert sparse.spoken_text("Hola. Buenos días.") == "Hola. Buenos días."
    regular = Cadence(**PROFILE_DATA)
    assert regular.spoken_text("Hola. ¿Cómo estás hoy?") == "Hola. ¿Cómo estás hoy?"
    assert regular.spoken_text("Hola. ¿Cómo estás esta tarde?") == "Hola. [[pause:650ms]] ¿Cómo estás esta tarde?"


def test_limits_and_pause_placement():
    cadence = Cadence(**{**PROFILE_DATA, "words_per_minute": 267.4, "median_pause_seconds": 1.976})
    assert cadence.playback() == {"speed": 1.35, "pause_ms": 1500}
    assert cadence.spoken_text("1. Hola, ¿cómo estás hoy?") == "1. Hola, [[pause:1500ms]] ¿cómo estás hoy?"
    assert cadence.spoken_text("Una. Dos. " * 100).count("[[pause:1500ms]]") == 8
    assert len(cadence.spoken_text("Una. " * 4000)) == 20_000
    marked = "Una. [[pause:250ms]] Dos."
    assert cadence.spoken_text(marked) == marked
    slow = Cadence(**{**PROFILE_DATA, "words_per_minute": 40, "median_pause_seconds": None, "pause_count": 0})
    assert slow.playback() == {"speed": 0.75, "pause_ms": 0}
    assert slow.spoken_text("Uno. Dos.") == "Uno. Dos."
