import json
import os
import subprocess

import httpx
import pytest
from fastapi.testclient import TestClient

from hyde_hoard.api import create_app
from hyde_hoard.models import Turn
from hyde_hoard.voice import Voice

from .doubles import DorianDouble, ModelDouble
from .test_conversation import AGENT, HEADERS, enable, turn

PORT = 17932
UPSTREAM_JOB = "a" * 32
FALLBACK_JOB = "d" * 32
PROFILE = "b" * 32
GRANT = {"profile_id": PROFILE, "app_id": "hyde", "key": "x" * 43}


@pytest.fixture
def voice_rig(tmp_path):
    requests = []
    flags = {"fail_voice": False, "fail_lead": False, "transcriptions": 0, "truncated": False, "audible": False}

    flags.update(profile_denied=False, profile_stream=None)

    def boltagon(request):
        requests.append(request)
        match request.method, request.url.path:
            case "GET", "/api/voice/status":
                return httpx.Response(200, json={"state": "ready", "active_job_id": UPSTREAM_JOB})
            case "POST", "/api/voice/speak":
                body = json.loads(request.content)
                if body.get("profile") and flags["profile_denied"]:
                    return httpx.Response(403, json={"detail": {"code": "profile_forbidden", "message": GRANT["key"]}})
                fail = flags["fail_voice"] or (flags["fail_lead"] and body["text"] == "Soy un doble digital.")
                job_id = FALLBACK_JOB if flags["profile_stream"] and not body.get("profile") else UPSTREAM_JOB
                return (httpx.Response(503, json={"error": "voice_worker_unavailable"}) if fail
                        else httpx.Response(200, json={"state": "queued", "job_id": job_id}))
            case "GET", path if path.endswith((f"/{UPSTREAM_JOB}/stream", f"/{FALLBACK_JOB}/stream")):
                mode = flags["profile_stream"] if path.endswith(f"/{UPSTREAM_JOB}/stream") else None
                if mode == "missing":
                    return httpx.Response(404, json={"detail": {"code": "voice_job_missing"}})
                if mode == "forbidden":
                    return httpx.Response(403, json={"detail": {"code": "profile_forbidden"}})
                events = [
                    {"type": "start", "encoding": "pcm_s16le", "channels": 1, "sample_rate": 24000},
                    {"type": "audio", "offset_frames": 0, "frames": 1,
                     "data_base64": "AAQ=" if flags["audible"] else "AAA="},
                    {"type": "end", "state": "succeeded", "path": "/private/voice-cache/test.wav",
                     "truncated": flags["truncated"]},
                ]
                if mode in ("before_audio", "after_audio"):
                    events = events[:1 if mode == "before_audio" else 2] + [{"type": "end", "state": "cancelled"}]
                return httpx.Response(200, text="".join(json.dumps(event) + "\n" for event in events))
            case "DELETE", path if path.endswith((UPSTREAM_JOB, FALLBACK_JOB)):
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


def test_dictation_pause_is_owner_controlled_and_visible_to_agents(voice_rig):
    client, _, _, prefs = voice_rig
    url = "/api/voice/settings"
    assert agent(client, "hyde_status").json()["voice"]["dictation_pause_ms"] == 0
    assert client.put(url, headers=AGENT, json={"dictation_pause_ms": 1200}).status_code == 401
    assert client.put(url, headers=HEADERS, json={"dictation_pause_ms": 20}).status_code == 422
    for pause in (1200, 2400, 0):
        client.put(url, headers=HEADERS, json={"dictation_pause_ms": pause}).raise_for_status()
        settings(client, enabled=False).raise_for_status()
        assert Voice(prefs).settings()["dictation_pause_ms"] == pause
        assert agent(client, "hyde_status").json()["voice"]["dictation_pause_ms"] == pause


def test_owner_can_import_a_grant_without_returning_the_key(voice_rig):
    client, requests, _, prefs = voice_rig
    imported = {**GRANT, "profile_id": "c" * 32, "key": "y" * 43}
    assert client.put("/api/voice/profile", headers=AGENT, json=imported).status_code == 401
    denied = client.put("/api/voice/profile", headers=HEADERS, json={**imported, "app_id": "other"})
    assert denied.status_code == 422 and imported["key"] not in denied.text
    saved = client.put("/api/voice/profile", headers=HEADERS, json=imported).raise_for_status().json()
    assert saved["profiles"] == ["default", imported["profile_id"]]
    assert imported["key"] not in json.dumps(saved)
    assert Voice(prefs).settings()["profiles"] == saved["profiles"]
    settings(client, voice_profile="own_voice").raise_for_status()
    assert turn(client, speak=True).raise_for_status().json()["voice"]["state"] == "queued"
    assert json.loads(requests[-1].content)["profile"] == imported


def _windows_acl(path, command):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference = 'Stop'; " + command],
        env={**os.environ, "HYDE_TEST_ACL_PATH": str(path)}, creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else None


@pytest.mark.skipif(os.name != "nt", reason="Windows file ACL")
def test_import_protects_windows_grant_before_writing_and_after_replacement(voice_rig, monkeypatch):
    from hyde_hoard.hoard_link import _private_file_windows

    client, _, _, prefs = voice_rig
    grant_file = Voice(prefs).imported_grant_file

    def read_acl(path):
        return _windows_acl(path, r"""
            $acl = Get-Acl -LiteralPath $env:HYDE_TEST_ACL_PATH
            $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
            @{ protected = $acl.AreAccessRulesProtected
               account = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
               rules = @($rules | ForEach-Object {
                   @{ sid = $_.IdentityReference.Value; inherited = $_.IsInherited
                      allow = $_.AccessControlType -eq 'Allow'; rights = [int]$_.FileSystemRights }
               }) } | ConvertTo-Json -Depth 4 -Compress
        """)

    def assert_private(acl):
        assert acl["protected"]
        assert {rule["sid"] for rule in acl["rules"]} == {acl["account"], "S-1-5-18", "S-1-5-32-544"}
        assert all(rule["allow"] and not rule["inherited"] and rule["rights"] == 0x1F01FF for rule in acl["rules"])

    ordinary = grant_file.with_name("ordinary-file")
    ordinary.touch()
    assert not read_acl(ordinary)["protected"]

    open_private_file = _private_file_windows.open_private_file
    staged = []

    def check_before_write(path):
        fd = open_private_file(path)
        try:
            assert os.fstat(fd).st_size == 0
            assert_private(read_acl(path))
        except BaseException:
            os.close(fd)
            raise
        staged.append(path)
        return fd

    monkeypatch.setattr(_private_file_windows, "open_private_file", check_before_write)
    for grant in (GRANT, {**GRANT, "profile_id": "c" * 32, "key": "y" * 43}):
        client.put("/api/voice/profile", headers=HEADERS, json=grant).raise_for_status()
        assert_private(read_acl(grant_file))
        assert json.loads(grant_file.read_bytes()) == grant
    assert len(staged) == 2
    assert not list(grant_file.parent.glob(f"{grant_file.name}.*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="Windows file ACL")
@pytest.mark.parametrize("existing", [False, True])
def test_windows_acl_failure_does_not_save_grant(voice_rig, monkeypatch, existing):
    from hyde_hoard.hoard_link import _private_file_windows

    client, _, _, prefs = voice_rig
    grant_file = Voice(prefs).imported_grant_file
    if existing:
        client.put("/api/voice/profile", headers=HEADERS, json=GRANT).raise_for_status()
    # Simulate a filesystem that cannot enforce the DACL on a newly created file.
    monkeypatch.setattr(_private_file_windows._kernel, "GetVolumeInformationByHandleW", lambda *args: True)
    grant = {**GRANT, "profile_id": "c" * 32, "key": "y" * 43}
    response = client.put("/api/voice/profile", headers=HEADERS, json=grant)
    assert response.status_code == 503 and response.json()["code"] == "voice_settings_failed"
    assert grant["key"] not in response.text
    assert grant_file.exists() == existing
    if existing:
        assert json.loads(grant_file.read_bytes()) == GRANT
    assert not list(grant_file.parent.glob(f"{grant_file.name}.*.tmp"))


@pytest.mark.parametrize(("lang", "disclosure"), [
    ("es", "Soy un doble digital."), ("en", "You are speaking with a digital replica."),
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


def live(client, **arguments):
    response = client.post("/api/reply/live", headers=HEADERS, json={"message": "¿Qué opción elegirías?", **arguments})
    return [json.loads(line) for line in response.raise_for_status().iter_lines()]


def spoken(requests):
    return [json.loads(request.content)["text"] for request in requests if request.url.path == "/api/voice/speak"]


def test_owner_acknowledgement_is_fixed_for_text_and_recall(voice_rig):
    client, requests, _, _ = voice_rig
    assert settings(client).raise_for_status().json()["acknowledge"] is True
    events = live(client, speak=True)
    assert [event["type"] for event in events] == ["lead", "reply", "voice"]
    assert events[0]["kind"] == "acknowledgement"
    assert spoken(requests) == ["Un momento.", events[1]["reply"]["text"]]

    requests.clear()
    memory = live(client, speak=True, intent="memory")
    assert [event["type"] for event in memory] == ["lead", "reply", "voice"]
    assert memory[0]["kind"] == "acknowledgement"
    assert memory[1]["reply"]["timings_ms"]["generation"] is None
    assert spoken(requests) == ["Un momento.", "No lo recuerdo."]

    requests.clear()
    client.put("/api/voice/settings", headers=HEADERS, json={"acknowledge": False}).raise_for_status()
    assert settings(client).raise_for_status().json()["acknowledge"] is False
    events = live(client, speak=True, lang="en")
    assert [event["type"] for event in events] == ["reply", "voice"]
    assert len(spoken(requests)) == 1


def test_owner_cue_precedes_the_classifier(voice_rig):
    client, _, _, _ = voice_rig
    conversation = client.app.state.conversation
    steps = []

    def classify(_):
        steps.append("classifier")
        return {"memory_request": "absent"}

    conversation.model.classify_behavior = classify
    conversation.reply(Turn(message="¿Qué opción elegirías?"), on_lead=steps.append)
    assert steps == ["acknowledgement", "classifier"]
    assert len(conversation.model.reviews) == 1


def test_rejected_candidate_never_reaches_voice_or_audit(voice_rig):
    client, requests, _, _ = voice_rig
    model = client.app.state.conversation.model
    model.review_behavior = lambda _: {
        "autobiography": "absent", "identity_conflict": "uncertain", "source_attribution": "absent",
    }
    settings(client).raise_for_status()
    events = live(client, speak=True, audience="third_party", lang="en")
    assert [event["type"] for event in events] == ["lead", "reply", "voice"]
    fallback = "You are speaking with a digital replica.\n\nI don't remember."
    assert events[1]["reply"]["text"] == fallback
    assert len(model.reviews) == 2 and all(review["draft"] not in fallback for review in model.reviews)
    assert spoken(requests) == ["You are speaking with a digital replica.", fallback]
    assert client.get("/api/audit").json()["turns"][0]["text"] == fallback


def test_third_party_reply_keeps_disclosure_when_lead_fails_and_clone_remains_blocked(voice_rig):
    client, requests, flags, _ = voice_rig
    flags["fail_lead"] = True
    settings(client).raise_for_status()
    events = live(client, speak=True, audience="third_party")
    assert [event["type"] for event in events] == ["reply", "voice"]
    assert spoken(requests) == ["Soy un doble digital.", events[0]["reply"]["text"]]
    assert events[1]["voice"]["job_id"]
    requests.clear()
    settings(client, voice_profile=PROFILE).raise_for_status()
    events = live(client, speak=True, audience="third_party")
    assert [event["type"] for event in events] == ["reply", "voice"]
    assert events[1]["voice"]["reason"] == "voice_profile_third_party_blocked"
    assert spoken(requests) == []


def test_memory_citations_stay_in_audit_but_out_of_display_and_speech(voice_rig):
    client, requests, _, _ = voice_rig
    settings(client).raise_for_status()
    reply = turn(client, "¿Qué recuerdas del canal?", memory_query="canal", speak=True).raise_for_status().json()
    assert reply["text"].endswith("[demo-canal-1 · demo-mem-1]")
    assert reply["display_text"] == "Recuerdo documentado\n\n“La compuerta se abrió al amanecer.”"
    assert spoken(requests) == [reply["display_text"]]
    audited = client.get("/api/audit").json()["turns"][0]
    assert audited["text"] == reply["text"] and audited["evidence"] == reply["evidence"]


def test_stage_times_and_late_first_audio_are_available_to_agents_and_audit(voice_rig):
    client, _, flags, _ = voice_rig
    flags["audible"] = True
    settings(client).raise_for_status()
    reply = agent(client, "hyde_reply", message="¿Qué opción elegirías?", speak=True).raise_for_status().json()
    timings = reply["timings_ms"]
    assert all(timings[key] >= 0 for key in ("classifier", "generation", "verification", "publication", "text_ready"))
    assert timings["first_audio"] is None and timings["first_reply_audio"] is None
    stream = client.get(reply["voice"]["stream_url"], headers=AGENT).raise_for_status()
    first = next(json.loads(line)["timings_ms"] for line in stream.iter_lines() if '"type":"audio"' in line)
    assert first["first_audio"] == first["first_reply_audio"] >= timings["text_ready"]
    assert client.get("/api/audit").json()["turns"][0]["timings_ms"] == {**timings, **first}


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


def test_default_voice_keeps_the_original_request_and_receipt(voice_rig):
    client, requests, _, _ = voice_rig
    assert client.get("/api/session").json()["voice"]["voice_profile"] == "default"
    settings(client).raise_for_status()
    reply = turn(client, speak=True).raise_for_status().json()
    assert json.loads(requests[-1].content) == {
        "version": "cyrano.voice/v0", "text": reply["text"], "voice": "default", "lang": "es-ES", "wait": False,
    }
    assert "warning" not in reply["voice"] and "X-Voice-Key" not in requests[-1].headers


def test_missing_grant_uses_default_without_changing_the_preference(voice_rig):
    client, requests, _, prefs = voice_rig
    (prefs.parent / "grant.json").unlink()
    settings(client, voice_profile="own_voice").raise_for_status()
    assert client.get("/api/session").json()["voice"]["available"]
    reply = turn(client, speak=True).raise_for_status().json()
    assert reply["voice"]["warning"]["code"] == "voice_profile_fallback"
    assert "profile" not in json.loads(requests[-1].content)
    assert Voice(prefs).settings()["voice_profile"] == "own_voice"
    assert turn(client, speak=True, audience="third_party").json()["voice"]["state"] == "blocked"


def test_forbidden_profile_falls_back_and_checks_the_grant_again_next_turn(voice_rig, caplog):
    client, requests, flags, _ = voice_rig
    flags["profile_denied"] = True
    settings(client, voice_profile="own_voice").raise_for_status()
    for _ in range(2):
        reply = turn(client, speak=True).raise_for_status().json()
        profile_request, default_request = [json.loads(item.content) for item in requests[-2:]]
        assert profile_request["profile"] == GRANT
        assert "profile" not in default_request and "conversation_id" not in default_request
        warning = reply["voice"]["warning"]
        assert warning["code"] == "voice_profile_fallback"
        assert "default voice" in warning["message"] and "voz por defecto" in warning["message_es"]
        assert GRANT["key"] not in json.dumps(reply)
    assert GRANT["key"] not in caplog.text
    flags["profile_denied"] = False
    recovered = turn(client, speak=True).raise_for_status().json()
    assert "warning" not in recovered["voice"]
    assert json.loads(requests[-1].content)["profile"] == GRANT


@pytest.mark.parametrize("mode", ["missing", "forbidden", "before_audio"])
def test_revocation_before_pcm_streams_default_once(voice_rig, mode):
    client, requests, flags, _ = voice_rig
    flags["profile_stream"] = mode
    settings(client, voice_profile="own_voice").raise_for_status()
    job = turn(client, speak=True).raise_for_status().json()["voice"]
    assert "warning" not in job
    events = [json.loads(line) for line in client.get(job["stream_url"]).raise_for_status().iter_lines()]
    assert [event["type"] for event in events] == ["warning", "start", "audio", "end"]
    assert events[0]["warning"]["code"] == "voice_profile_fallback"
    assert events[-1]["state"] == "succeeded"
    assert requests[-3].headers["X-Voice-Key"] == GRANT["key"]
    assert "profile" not in json.loads(requests[-2].content)
    assert requests[-1].url.path.endswith(f"/{FALLBACK_JOB}/stream")
    assert "X-Voice-Key" not in requests[-1].headers and GRANT["key"] not in json.dumps(events)
    client.delete(job["cancel_url"], headers=HEADERS).raise_for_status()
    assert requests[-1].url.path.endswith(FALLBACK_JOB) and "X-Voice-Key" not in requests[-1].headers


def test_revocation_after_pcm_warns_without_replaying_the_reply(voice_rig):
    client, requests, flags, _ = voice_rig
    flags["profile_stream"] = "after_audio"
    settings(client, voice_profile="own_voice").raise_for_status()
    job = turn(client, speak=True).raise_for_status().json()["voice"]
    events = [json.loads(line) for line in client.get(job["stream_url"]).raise_for_status().iter_lines()]
    assert [event["type"] for event in events] == ["start", "audio", "end"]
    assert events[-1]["reason"] == events[-1]["warning"]["code"] == "voice_profile_interrupted"
    assert len(spoken(requests)) == 1
    flags["profile_denied"] = True
    upcoming = turn(client, speak=True).raise_for_status().json()["voice"]
    assert upcoming["warning"]["code"] == "voice_profile_fallback"
    assert len(spoken(requests)) == 3
