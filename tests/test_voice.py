import json

import httpx
import pytest
from fastapi.testclient import TestClient

from hyde_hoard.api import create_app
from hyde_hoard.voice import Voice

from .doubles import DorianDouble, ModelDouble
from .test_conversation import AGENT, HEADERS, enable, turn

PORT = 17932
UPSTREAM_JOB = "a" * 32
PROFILE = "b" * 32
GRANT = {"profile_id": PROFILE, "app_id": "hyde", "key": "x" * 43}


@pytest.fixture
def voice_rig(tmp_path):
    requests = []
    flags = {"fail_voice": False, "transcriptions": 0, "truncated": False}

    def boltagon(request):
        requests.append(request)
        match request.method, request.url.path:
            case "GET", "/api/voice/status":
                return httpx.Response(200, json={"state": "ready", "active_job_id": UPSTREAM_JOB})
            case "POST", "/api/voice/speak":
                return (httpx.Response(503, json={"error": "voice_worker_unavailable"}) if flags["fail_voice"]
                        else httpx.Response(200, json={"state": "queued", "job_id": UPSTREAM_JOB}))
            case "GET", path if path.endswith(f"/{UPSTREAM_JOB}/stream"):
                events = [
                    {"type": "start", "encoding": "pcm_s16le", "channels": 1, "sample_rate": 24000},
                    {"type": "audio", "offset_frames": 0, "frames": 1, "data_base64": "AAA="},
                    {"type": "end", "state": "succeeded", "path": "/private/voice-cache/test.wav",
                     "truncated": flags["truncated"]},
                ]
                return httpx.Response(200, text="".join(json.dumps(event) + "\n" for event in events))
            case "DELETE", path if path.endswith(UPSTREAM_JOB):
                return httpx.Response(200, json={"state": "cancelled"})
            case "POST", "/v1/audio/transcriptions":
                flags["transcriptions"] += 1
                if flags["transcriptions"] == 1:
                    return httpx.Response(503, json={"error": {"code": "transcription_unavailable"}})
                return httpx.Response(200, json={"text": "  ¿Qué opción elegirías?  "})
        raise AssertionError(request.url.path)

    grant_file = tmp_path / "grant.json"
    grant_file.write_text(json.dumps(GRANT), encoding="utf-8")
    prefs = tmp_path / "voice-settings.json"
    voice = Voice(prefs, "http://127.0.0.1:1", grant_file=grant_file, transport=httpx.MockTransport(boltagon))
    app = create_app(tmp_path, port=PORT, dorian=DorianDouble(), model=ModelDouble(), token="synthetic-agent-key",
                     voice=voice)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", client=("127.0.0.1", 5000)) as client:
        enable(client)
        yield client, requests, flags, prefs


def settings(client, enabled=True, voice_profile="default"):
    return client.put("/api/voice/settings", headers=HEADERS, json={"enabled": enabled, "voice_profile": voice_profile})


def agent(client, name, **arguments):
    return client.post("/api/agent/call", json={"name": name, "arguments": arguments}, headers=AGENT)


def test_owner_controls_persisted_profile_and_default_text_path(voice_rig):
    client, requests, _, prefs = voice_rig
    assert client.put("/api/voice/settings", headers=AGENT, json={"enabled": True}).status_code == 401
    assert turn(client, speak=True).json()["voice"] == {"state": "skipped", "reason": "voice_disabled"}
    assert settings(client, voice_profile=PROFILE).raise_for_status().json()["voice_profile"] == PROFILE
    assert Voice(prefs).settings()["enabled"] is True
    assert Voice(prefs).settings()["voice_profile"] == PROFILE
    assert "voice" not in turn(client).raise_for_status().json()
    assert all(request.method != "POST" for request in requests)
    status = agent(client, "hyde_status").raise_for_status().json()["voice"]
    assert status["enabled"] and status["available"] and status["state"] == "ready"
    assert "active_job_id" not in status


def test_owner_can_import_a_grant_without_returning_the_key(voice_rig):
    client, requests, _, prefs = voice_rig
    imported = {**GRANT, "profile_id": "c" * 32, "key": "y" * 43}
    assert client.put("/api/voice/profile", headers=AGENT, json=imported).status_code == 401
    assert client.put("/api/voice/profile", headers=HEADERS, json={**imported, "app_id": "other"}).status_code == 422
    saved = client.put("/api/voice/profile", headers=HEADERS, json=imported).raise_for_status().json()
    assert saved["profiles"] == ["default", imported["profile_id"]]
    assert imported["key"] not in json.dumps(saved)
    assert Voice(prefs).settings()["profiles"] == saved["profiles"]
    settings(client, voice_profile=imported["profile_id"]).raise_for_status()
    assert turn(client, speak=True).raise_for_status().json()["voice"]["state"] == "queued"
    assert json.loads(requests[-1].content)["profile"] == imported


@pytest.mark.parametrize(("lang", "disclosure"), [
    ("es", "Soy un doble digital."), ("en", "I am a digital double."),
])
def test_stock_third_party_stream_discloses_and_cancels(voice_rig, lang, disclosure):
    client, requests, flags, _ = voice_rig
    flags["truncated"] = True
    settings(client).raise_for_status()
    reply = turn(client, audience="third_party", lang=lang, speak=True).raise_for_status().json()
    job = reply["voice"]
    assert job["state"] == "queued"
    assert reply["text"].startswith(disclosure)
    spoken = json.loads(requests[-1].content)
    assert spoken["text"] == reply["text"] and spoken["voice"] == "default" and spoken["wait"] is False
    assert "profile" not in spoken
    assert client.get(job["stream_url"], headers=AGENT).status_code == 404
    stream = client.get(job["stream_url"]).raise_for_status()
    events = [json.loads(line) for line in stream.text.splitlines()]
    assert [event["type"] for event in events] == ["start", "audio", "end"]
    assert events[-1] == {"type": "end", "state": "succeeded", "truncated": True}
    assert client.delete(job["cancel_url"]).status_code == 403
    assert client.delete(job["cancel_url"], headers=HEADERS).raise_for_status().json() == {"state": "cancel_requested"}
    assert requests[-1].method == "DELETE"


def test_cloned_profile_blocked_for_third_party_and_granted_for_owner(voice_rig):
    client, requests, _, _ = voice_rig
    settings(client, voice_profile=PROFILE).raise_for_status()
    for call in (
        lambda: turn(client, audience="third_party", speak=True),
        lambda: agent(client, "hyde_reply", message="¿Qué opción elegirías?", audience="third_party",
                      speak=True, voice_profile=PROFILE),
    ):
        reply = call().raise_for_status().json()
        assert reply["text"].startswith("Soy un doble digital.")
        assert reply["voice"] == {"state": "blocked", "reason": "voice_profile_third_party_blocked"}
    assert all(request.method != "POST" for request in requests)

    owner = agent(client, "hyde_reply", message="¿Qué opción elegirías?", speak=True).raise_for_status().json()
    sent = json.loads(requests[-1].content)
    assert sent["profile"] == GRANT and sent["conversation_id"] == owner["id"]
    job = owner["voice"]
    assert job["stream_url"].startswith(f"http://127.0.0.1:{PORT}/")
    assert client.get(job["stream_url"]).status_code == 404
    assert client.get(job["stream_url"], headers=AGENT).is_success
    assert requests[-1].headers["x-voice-app"] == "hyde"
    assert requests[-1].headers["x-voice-key"] == GRANT["key"]
    assert agent(client, "hyde_voice_cancel", undo_token=job["undo_token"]).raise_for_status().json() == {
        "state": "cancel_requested",
    }
    assert requests[-1].headers["x-voice-key"] == GRANT["key"]
    assert GRANT["key"] not in json.dumps(owner)


def test_voice_failure_preserves_reply_and_audit(voice_rig):
    client, _, flags, _ = voice_rig
    settings(client).raise_for_status()
    flags["fail_voice"] = True
    reply = turn(client, speak=True).raise_for_status().json()
    assert reply.pop("voice") == {"state": "unavailable", "reason": "voice_unavailable"}
    assert reply["text"] and client.get("/api/audit").json()["turns"] == [reply]
    assert turn(client, speak=False).is_success


def test_transcription_forwards_binary_multipart_and_marks_one_retry(voice_rig):
    client, requests, flags, _ = voice_rig
    url = "/api/voice/transcribe?lang=es"
    microphone = {**HEADERS, "Content-Type": "audio/webm;codecs=opus"}
    clip = b"synthetic-recording-bytes"
    assert client.post(url, content=clip, headers={"Content-Type": "audio/webm"}).status_code == 403
    assert client.post(url, content=b"", headers=microphone).status_code == 422
    assert client.post(url, content=clip, headers={**HEADERS, "Content-Type": "text/plain"}).status_code == 415
    failed = client.post(url, content=clip, headers=microphone)
    assert failed.status_code == 503 and failed.json()["code"] == "transcription_retry"
    assert flags["transcriptions"] == 1
    assert client.post(url, content=clip, headers=microphone).raise_for_status().json() == {
        "text": "¿Qué opción elegirías?",
    }
    upload = requests[-1]
    assert upload.headers["content-type"].startswith("multipart/form-data;")
    assert b'filename="recording.webm"' in upload.content
    assert b"whisper-1" in upload.content and clip in upload.content
