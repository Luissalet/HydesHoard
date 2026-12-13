import asyncio
import json

import httpx
import pytest

from hyde_hoard.avatar import AvatarLink, mouth_cues
from hyde_hoard.avatar_ditto import Cadence
from hyde_hoard.models import Turn
from hyde_hoard.voice import Voice, VoiceSettings
from .test_avatar import SPEECH


@pytest.mark.parametrize("enabled,supported,audience,expected", [
    (True, True, "owner", True),
    (True, False, "owner", False),
    (False, True, "owner", None),
    (True, True, "third_party", None),
])
def test_only_owner_requests_cues_and_older_engines_still_speak(tmp_path, enabled, supported, audience, expected):
    requests = []

    def upstream(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"state": "ready", **({"lip_sync": True} if supported else {})})
        return httpx.Response(200, json={"job_id": "a" * 32, "state": "queued"})

    voice = Voice(tmp_path / "voice.json", "http://127.0.0.1:9", transport=httpx.MockTransport(upstream))
    voice.save(VoiceSettings(enabled=True, lip_sync=enabled))
    requests.clear()
    turn = Turn(message="Una prueba", speak=True, audience=audience, lang="es")
    receipt = voice.queue(turn, {"id": "test", "text": "Hola"}, "agent")
    assert receipt.get("lip_sync") is expected
    assert voice.job(receipt["job_id"], "agent").lip_sync is bool(expected)
    assert len(requests) == (1 if expected is None else 2)
    assert json.loads(requests[-1].content).get("lip_sync") is (True if expected else None)


@pytest.mark.parametrize("marks", [
    None, [{"shape": "MBP", "frame": 9}], [{"shape": "unknown", "frame": 10}],
    [{"shape": [], "frame": 10}], [{"shape": "O", "frame": 20}],
    [{"shape": "A", "frame": 13}, {"shape": "S", "frame": 12}],
    [{"shape": "MBP", "frame": 12}] * 129,
])
def test_invalid_cues_do_not_reach_the_avatar(marks):
    assert mouth_cues({"offset_frames": 10, "frames": 10, "visemes": marks}) == []


def test_audio_passes_unchanged_and_the_worker_gets_only_shape_and_time(tmp_path):
    posted = []

    async def worker(request):
        body = json.loads(request.content)
        if request.url.path.endswith("/jobs"):
            return httpx.Response(201, json={"job_id": body["job_id"], "state": "open"})
        if request.url.path.endswith("/chunks"):
            posted.append(body)
        return httpx.Response(200, json={"state": "open"})

    async def run():
        key = tmp_path / "key"
        key.write_text("synthetic")
        link = AvatarLink("http://127.0.0.1:9/api/avatar", key, transport=httpx.MockTransport(worker))
        session = link.session("synthetic")
        audio = {**SPEECH[1], "visemes": [{"frame": 0, "shape": "MBP", "extra": 1}, {"frame": 80, "shape": "A"}]}
        lines = [(json.dumps(event) + "\n").encode() for event in (SPEECH[0], audio, SPEECH[-1])]

        async def records():
            for line in lines:
                yield line

        assert [line async for line in session.tap(records())] == lines
        await session.sender

    asyncio.run(run())
    assert posted[0]["marks"] == [{"sample": 0, "label": "MBP"}, {"sample": 80, "label": "A"}]


def test_lip_contact_preserves_frame_budget_and_does_not_override_fixed_cadence():
    class Queue:
        def put(self, item):
            pass

    def selected(adaptive, shape):
        cadence = Cadence(Queue(), 2, lambda: (None, .08, .3), adapt=adaptive)
        cadence.mark_lips([{"sample": 2880, "label": shape}], 24000)
        for i in range(8):
            cadence.put(i)
        return list(cadence.sent)

    assert selected(True, "MBP") == selected(True, "FV") == [0, 3, 5, 7]
    assert selected(False, "MBP") == selected(True, "A") == [0, 2, 4, 6]
