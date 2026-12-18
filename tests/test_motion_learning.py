"""Synthetic-only gesture learning and live controls. Never initialize CUDA or read a real profile."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from hyde_hoard import avatar_ditto, learning, motion_worker
from .test_studio import OWNER, AGENT, make_app, connect, save, clip


def enabled(tmp_path):
    learning.save(tmp_path/"learning.json", dict(root=str(tmp_path/"local"), hub_token_file="absent",
                  devices=[], motion_python="fake", ditto="fake"))
    return make_app(tmp_path)


def test_separate_video_consent_and_agent_aggregates(tmp_path, clip):
    app = enabled(tmp_path)
    studio = app.state.studio
    client = connect(app)
    voice = save(client, clip, "read")
    face = save(client, clip, "face")
    assert face["motion_source"] != voice["motion_source"]
    data = client.get("/api/studio/learning").json()
    assert data["motion"]["count"] == data["motion"]["gestures"] == 1
    assert data["asr"]["count"] == data["voice"]["count"] == 0
    url = "/api/studio/learning/motion"
    params = dict(id=voice["id"], enabled=False)
    assert client.put(url, headers=AGENT, json=params).status_code == 401
    assert client.put(url, headers=OWNER, json=params).json()["learning"]["motion"]["count"] == 0
    assert client.put(url, headers=OWNER, json=dict(params, enabled=True)).json()["learning"]["motion"]["count"] == 1
    result = client.post("/api/agent/call", headers=AGENT, json={"name":"hyde_studio_status"})
    assert result.json()["learning"]["motion"]["goal"] == 300
    assert "motion_source" not in result.text and all(r["motion_source"] not in result.text for r in (voice, face))
    # Consent to gesture learning never opts a silent take into idle playback.
    assert studio.idle() is None
    status = client.delete("/api/studio/takes/"+face["id"], headers=OWNER).json()
    assert status["learning"]["motion"]["gestures"] == 0


def dataset(n):
    return [dict(id=f"{i:032x}", seconds=20, motion_source=hashlib.sha256(str(i).encode()).hexdigest(),
                 mode="call") for i in range(n)]


def test_unique_split_and_silent_gestures(tmp_path):
    studio = enabled(tmp_path).state.studio
    rows = dataset(60)
    make = lambda: learning.samples(studio, rows, "motion")
    batch = make()
    assert len(learning.samples(studio, rows+rows, "motion")) == 60
    assert learning.plan(batch, "motion", {})["ready"]
    previous = {"keys":[s["key"] for s in batch]}
    assert learning.plan(batch, "motion", previous)["goal"] == 1320
    for row in rows:
        row["script"] = "One shared sentence."
    assert not learning.plan(make(), "motion", {})["ready"]
    for row in rows:
        row.update(mode="face")
    plan = learning.plan(make(), "motion", {})
    assert not plan["ready"] and plan["gestures"] == 60 and plan["seconds"] == 0


@pytest.mark.parametrize("after", [.3, .199, .17])
def test_gating_and_retirement(tmp_path, monkeypatch, after):
    studio = enabled(tmp_path).state.studio
    rows = dataset(60)
    monkeypatch.setattr(studio, "rows", lambda: rows)
    queue = studio.learning
    queue.changed.clear()
    reserved = ("GPU-rig", 2, "lease")
    released = []
    queue.gate = SimpleNamespace(reserve=lambda: reserved, release=released.append)
    monkeypatch.setattr(learning.shutil, "disk_usage", lambda _: SimpleNamespace(free=20*1024**3))

    def execute(folder, current):
        job = json.loads((folder/"job.json").read_text())
        assert job["kind"] == "motion" and job["uuid"] == reserved[0]
        assert "profile" not in job and all("text" not in item for item in job["samples"])
        learning.save(folder/"motion.json", {"version":1,"weights":[[0.]*48]*40})
        (folder/"tracks").mkdir()
        (folder/"tracks"/(rows[0]["motion_source"]+".npz")).touch()
        learning.save(folder/"result.json", dict(before=.2, after=after, trained=47, tested=13, rejected=[]))
        return True

    monkeypatch.setattr(queue, "execute", execute)
    assert queue.tick() == 2 and released == [reserved]
    assert ("motion" in queue.active) == (after < .198)
    assert queue.status(rows)["motion"]["last"]["tested"] == 13
    assert len(list((queue.root/"tracks").glob("*.npz"))) == 1
    assert queue.tick() is None
    rows[0]["motion_excluded"] = True
    queue.invalidate(rows)
    assert not queue.active and not queue.history and not list(queue.root.glob("*/motion.json"))
    assert not list((queue.root/"tracks").glob("*.npz"))


def test_decode_and_measure_synthetic_video(tmp_path, clip):
    np = pytest.importorskip("numpy")
    from hyde_hoard import motion_style as style
    file = tmp_path/"take.webm"
    file.write_bytes(clip)
    item = dict(video=str(file), silent=False)

    def observe(frame, previous):
        assert frame.shape == (384, 384, 3)
        return ([float(frame.mean()) % 3, 0., 0.], np.zeros((1,63))), []

    features, targets = motion_worker.measure(item, observe, style)
    assert 58 <= len(features) <= 64
    assert features.shape[1] == 8 and targets.shape == (len(features), style.OUTPUTS)
    assert motion_worker.measure(item, lambda *_: (None, None), style) is None
    silent, _ = motion_worker.measure(dict(item, silent=True), observe, style)
    assert not silent.any()


def test_live_motion_is_chunk_independent_and_preserves_lips(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    from hyde_hoard import motion_style as style
    rev = "c"*32
    model = tmp_path / rev / "motion.json"
    weights = np.random.default_rng(42).normal(size=(style.INPUTS,style.OUTPUTS)).astype(np.float32)
    learning.save(model, dict(version=1, weights=weights.tolist()))
    learning.save(tmp_path / "active.json", dict(motion=dict(id=rev)))
    monkeypatch.setenv("AVATAR_MOTION_DIR", str(tmp_path))
    live = avatar_ditto.motion_controls()
    audio = np.sin(np.arange(style.FRAME*30)*.22).astype(np.float32)
    for part in np.array_split(audio, 57):
        live.feed(part)
    offline = style.predict(style.context(style.acoustic(audio)), weights, np.zeros(style.OUTPUTS, dtype=np.float32))
    assert len(live) == 30
    for i, frame in enumerate(offline):
        ctrl = live.get(i)
        assert abs(ctrl["delta_pitch"]) <= style.LIMITS[0]
        assert np.isclose(ctrl["delta_yaw"], frame[1]*style.LIMITS[1], atol=1e-5)
        exp = ctrl["delta_exp"].reshape(21,3)
        assert not exp[[6,12,14,17,19,20]].any()
        assert np.allclose(exp[list(style.EXPRESSION)].ravel(), frame[3:] * style.LIMITS[3:])
    assert live[29]["delta_exp"].any()
    learning.save(model, dict(version=1, weights=[[float(0)]]))
    assert avatar_ditto.motion_controls() == {}
    learning.save(tmp_path/"active.json", dict(motion=dict(id="../other")))
    assert avatar_ditto.motion_controls() == {}


def test_wrong_mask_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    with pytest.raises(RuntimeError, match="unapproved device"):
        motion_worker.guard(tmp_path, "GPU-"+"f"*36)


def test_rejected_clips_never_advance_the_goal_or_retire_a_valid_revision(tmp_path):
    studio = enabled(tmp_path).state.studio
    queue = studio.learning
    rows = dataset(60)
    batch = learning.samples(studio, rows, "motion")
    trained = [s for s in batch if not s["holdout"]]
    held = [s for s in batch if s["holdout"]]
    usable = trained[:8] + held[:3]
    rejected = [item["key"] for item in batch if item not in usable]

    def finish(revision, items, dropped, incomplete=False):
        job = tmp_path / revision
        job.mkdir()
        learning.save(job / "result.json", dict(rejected=dropped, insufficient=incomplete,
                      before=.2, after=.17, tested=3, trained=12))
        learning.save(job / "motion.json", dict(version=1, weights=[[0.]*48]*40))
        queue.finish(dict(kind="motion", samples=items), job, revision*32)

    finish("a", batch, rejected)
    assert not queue.active and queue.status(rows)["motion"]["seconds"] == 220
    assert not queue.status(rows)["motion"]["ready"]
    # Four additional accepted clips reach 300 seconds, even with other rejected videos.
    more = learning.samples(studio, dataset(70)[60:], "motion")
    rows += dataset(70)[60:]
    finish("b", usable + more, [s["key"] for s in more[4:]])
    assert len(queue.active["motion"]["keys"]) == 15
    assert queue.status(rows)["motion"]["goal"] == 420
    old = queue.history["motion"].copy()
    rows[:] = [row for row in rows if row["motion_source"] != rejected[0]]
    queue.invalidate(rows)
    assert queue.active["motion"]["id"] == "b"*32
    assert queue.history["motion"]["score"] == old["score"]
    assert queue.status(rows)["motion"]["rejected"] == len(old["rejected"]) - 1
    # Insufficient new material preserves the prior 300 s and 120 s increment.
    new = dataset(76)[70:]
    rows.extend(new)
    finish("c", usable + more[:4] + learning.samples(studio, new, "motion"),
           [row["motion_source"] for row in new], True)
    assert queue.history["motion"]["keys"] == old["keys"]
    assert queue.status(rows)["motion"]["goal"] == 420
    assert not queue.status(rows)["motion"]["ready"]
