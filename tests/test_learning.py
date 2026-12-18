from io import BytesIO
import json
from types import SimpleNamespace
import wave

import pytest

from hyde_hoard import admission, learning
from .test_studio import AGENT, OWNER, connect, make_app


UUID = "GPU-" + "a"*36


def state():
    return dict(ok=True, inventory=True, inventory_status="ready", queue=[], leases=[],
                gpus=[dict(index=2, uuid=UUID, available_mb=15000, protected=False)])


def card(snapshot, index=2, free=15000, load=0, temp=45, current=None):
    return admission.eligible(snapshot, {UUID: (index, free, load, temp)}, [UUID], current)


def test_card_masks_and_preemption():
    data = state()
    assert card(data) == (UUID, 2)
    assert learning.environment(UUID)["CUDA_VISIBLE_DEVICES"] == UUID
    assert card(data, 0) is None and card(data, 1) is None
    assert card(data, load=9) is None and card(data, free=13000) is None
    assert card(data, temp=65) is None
    data["gpus"][0]["index"] = 0
    assert card(data, 0) is None
    data = state()
    data["leases"].append(dict(owner="hyde", gpu=2, vram_mb=8192, lease_id="x", state="granted"))
    assert card(data) is None
    current = (UUID, 2, "x")
    assert card(data, current=current, load=97, temp=70) == (UUID, 2)
    assert card(data, current=current, temp=81) is None
    data["queue"].append({})
    assert card(data, current=current) is None
    data["queue"].clear()
    data["leases"].clear()
    assert card(data, current=current) is None
    data["inventory_status"] = "stale"
    assert card(data) is None


def test_wrong_grant_released_and_dwell_required(monkeypatch, tmp_path):
    gate = admission.Admission({"devices":[UUID], "hub_token_file":str(tmp_path)})
    monkeypatch.setattr(gate, "available", lambda: (UUID, 2))
    events = []

    def hub(action, **data):
        events.append(action)
        return dict(state="granted", gpu=0, lease_id="unexpected")

    monkeypatch.setattr(gate, "hub", hub)
    assert gate.reserve() is None and not events
    gate.since -= 91
    assert gate.reserve() is None
    assert events == ["/request", "/release"]


def audio(amplitude):
    wav = BytesIO()
    with wave.open(wav, "wb") as file:
        file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        file.writeframes(learning.array("h", [amplitude, -amplitude]*24000).tobytes())
    return wav.getvalue()


def setup(tmp_path):
    options = dict(root=str(tmp_path / "weights"), devices=[UUID], hub_token_file="absent",
                   whisper="w", qwen="q", baseline="original")
    learning.save(tmp_path/"learning.json", options)
    return make_app(tmp_path)


def test_owner_opt_in_exclusion_pause_and_scope(tmp_path):
    app = setup(tmp_path)
    studio = app.state.studio
    client = connect(app)
    key = "a"*32
    wav = audio(400)
    assert not learning.describe(audio(0), "testing")
    assert not learning.describe(audio(32767), "testing")
    row = dict(id=key, mode="profile", mood="calm", lang="en", created="1", transcript="heard",
               heard="heard", seconds=2, dictation={"reference":"summary", "original":
               learning_original("summary")})
    learning.save(studio.path(key, ".take.json"), row)
    studio.path(key, ".wav").write_bytes(wav)
    url = "/api/studio/learning"
    assert client.get(url).json()["asr"]["count"] == 0
    assert client.put(url, headers=AGENT, json={"enabled": False}).status_code == 401
    assert client.delete(url, headers=AGENT).status_code == 401
    client.put("/api/studio/dictation", headers=OWNER, json=dict(id=key, reference="verbatim")).raise_for_status()
    response = client.post("/api/agent/call", headers=AGENT, json={"name":"hyde_studio_status"})
    assert response.json()["learning"]["asr"]["count"] == 1
    assert all(value not in response.text for value in ("verbatim", "heard", ".wav", key))
    for enabled in (False, True):
        reply = client.put(url+"/include", headers=OWNER, json=dict(id=key, enabled=enabled)).json()
        assert reply["learning"]["asr"]["count"] == int(enabled)
    assert client.put(url, headers=OWNER, json={"enabled":False}).json()["paused"]
    assert setup(tmp_path).state.studio.learning.paused
    assert not client.put(url, headers=OWNER, json={"enabled":True}).json()["paused"]
    client.delete("/api/studio/takes/"+key, headers=OWNER).raise_for_status()
    assert client.get(url).json()["asr"]["count"] == 0


def learning_original(text):
    from hyde_hoard.dictation import compare
    return compare(text, "heard")


def corpus(n=160):
    return [dict(id=f"{i:032x}", mode="read", voice_score=25, lang="en",
                 training=dict(sha=str(i), seconds=20), dictation={"reference":f"sample {i}"})
            for i in range(n)]


def test_repeated_phrases_and_repeated_audio(tmp_path):
    studio = setup(tmp_path).state.studio
    rows = corpus()
    for row in rows:
        row["dictation"]["reference"] = "Same phrase"
    batch = learning.samples(studio, rows + rows, "asr")
    assert len(batch) == len(rows)
    assert len({s["holdout"] for s in batch}) == 1
    assert not learning.plan(batch, "asr", {})["ready"]


@pytest.mark.parametrize("after", [.3, .1])
def test_queue_commit_rejection_and_erasure(tmp_path, monkeypatch, after):
    studio = setup(tmp_path).state.studio
    rows = corpus()
    monkeypatch.setattr(studio, "rows", lambda: rows)
    queue = studio.learning
    queue.changed.clear()
    released = []
    queue.gate = SimpleNamespace(reserve=lambda: (UUID, 2, "lease"), release=released.append)
    monkeypatch.setattr(learning.shutil, "disk_usage", lambda _: SimpleNamespace(free=20*1024**3))

    def execute(folder, current):
        job = json.loads((folder/"job.json").read_text())
        assert job["kind"] == "asr" and job["uuid"] == UUID
        assert 5 <= sum(item["holdout"] for item in job["samples"]) < 150
        (folder/"model").mkdir()
        for name in ("model.bin", "config.json", "tokenizer.json", "preprocessor_config.json"):
            (folder/"model"/name).touch()
        learning.save(folder/"result.json", {"before": .2, "after": after})
        return True

    monkeypatch.setattr(queue, "execute", execute)
    assert queue.tick() == 2 and released == [(UUID, 2, "lease")]
    assert not list(queue.root.glob("job-*"))
    assert ("asr" in queue.active) == (after < .2)
    assert queue.status(rows)["asr"]["goal"] == 4100
    assert queue.tick() is None
    queue.invalidate(rows[1:])
    assert not queue.active and not queue.history
    assert not list(queue.root.glob("*/model.bin"))


def test_active_job_killed_on_lease_loss(tmp_path, monkeypatch):
    queue = setup(tmp_path).state.studio.learning
    queue.config.update(python="isolated", worker="worker")
    queue.changed = SimpleNamespace(wait=lambda _: False)
    queue.gate = SimpleNamespace(available=lambda _: None)
    killed = []
    fake = SimpleNamespace(poll=lambda: None, kill=lambda: killed.append(1), wait=lambda timeout: 0)
    monkeypatch.setattr(learning.subprocess, "Popen", lambda *a, **k: fake)
    assert not queue.execute(tmp_path, (UUID, 2, "x")) and killed == [1]
