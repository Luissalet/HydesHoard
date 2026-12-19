"""Exercise the Hub handoff with synthetic inventory and child processes only."""

from types import SimpleNamespace

import pytest

from hyde_hoard import admission, avatar_engine, learning
from .test_learning import UUID, state
from .test_motion_learning import dataset, enabled


class Child:
    pid = 123
    exit = None

    def poll(self):
        return self.exit

    def terminate(self):
        self.exit = 1

    def wait(self, timeout):
        return self.exit


@pytest.fixture
def rig(tmp_path, monkeypatch):
    studio = enabled(tmp_path).state.studio
    queue = studio.learning
    engine = queue.renderer
    gate = queue.gate
    engine.gpu = UUID
    gate.allowed = [UUID]
    hub, calls, workers = state(), [], []
    health = dict(engine_state={"state": "ready"}, busy=False)
    rows = dataset(60)
    monkeypatch.setattr(studio, "rows", lambda: rows)
    monkeypatch.setattr(learning.shutil, "disk_usage", lambda _: SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(engine, "_health", lambda *_: health)
    monkeypatch.setattr(admission, "telemetry", lambda: {UUID: (2, 15000, 0, 40)})

    def invoke(action="", **data):
        calls.append(action)
        if not action:
            return hub
        if action == "/request":
            assert data["gpu"] == 2 and data["owner"] == "hyde" and data["wait"] is False
            lease = dict(data, lease_id="managed", state="granted")
            hub["leases"].append(lease)
            return lease
        if action == "/bind-process":
            lease = hub["leases"][-1]
            lease.update(process_bound=True, pid=data["pid"])
            return dict(lease=lease, **lease)
        if action == "/release":
            hub["leases"].clear()
            return {}
        pytest.fail(action)

    def spawn(*args, **kwargs):
        assert kwargs["env"]["CUDA_VISIBLE_DEVICES"] == UUID
        workers.append(Child())
        return workers[-1]

    monkeypatch.setattr(avatar_engine.subprocess, "Popen", spawn)
    monkeypatch.setattr(gate, "hub", invoke)
    queue.changed.clear()
    return SimpleNamespace(**locals())


def idle(rig):
    assert rig.engine.start()["state"] == "running"
    assert rig.calls == ["", "/request", "", "/bind-process"]
    rig.engine.last_use -= 601
    rig.gate.idle_snapshot = rig.hub, admission.telemetry()
    rig.gate.reserve = lambda: None


def test_foreign_card_and_failed_bind(rig, monkeypatch):
    rig.engine.gpu = "GPU-unlisted"
    assert rig.engine.start()["reason"] == "card_unavailable"
    rig.engine.gpu = UUID
    rig.hub["gpus"][0]["index"] = 0
    assert rig.engine.start()["reason"] == "card_unavailable"
    assert not rig.workers
    rig.hub["gpus"][0]["index"] = 2
    monkeypatch.setattr(rig.gate, "bind", lambda *_: (_ for _ in ()).throw(RuntimeError("bind")))
    with pytest.raises(RuntimeError, match="bind"):
        rig.engine.start()
    assert rig.workers[0].poll() and rig.calls[-1] == "/release"


def test_must_own_an_idle_lease_and_have_work(rig):
    idle(rig)
    engine, gate = rig.engine, rig.gate
    engine.link()
    assert not engine.lend_idle()
    engine.last_use -= 601
    rig.health["busy"] = True
    assert not engine.lend_idle()
    rig.health["busy"] = False
    rig.hub["queue"].append({})
    assert not engine.lend_idle()
    rig.hub["queue"].clear()
    lease = rig.hub["leases"][0]
    lease["pid"] += 1
    assert not engine.lend_idle()
    lease["pid"] -= 1
    gate.candidate = ("GPU-other", 1)
    assert not engine.lend_idle()
    gate.candidate = None
    rig.rows.clear()
    assert rig.queue.tick() is None
    assert rig.workers[0].poll() is None


@pytest.mark.parametrize("event", ["conversation", "manual", "pause", "timeout", "deleted", "trained"])
def test_handoff_and_recovery(rig, event):
    idle(rig)
    engine, queue = rig.engine, rig.queue
    assert queue.tick() == 5
    assert engine.status()["state"] == "lent" and rig.workers[0].poll()
    rig.hub["leases"].clear()  # The Hub reaps its process-bound lease.
    if event == "conversation":
        engine.foreground()
        assert queue.changed.is_set()
    elif event == "manual":
        assert engine.start()["state"] == "returning"
    elif event == "pause":
        queue.control_queue(True)
    elif event == "timeout":
        engine.lent_at -= 241
    elif event == "deleted":
        rig.rows.clear()
    else:
        queue.gate.reserve = lambda: (UUID, 2, "training")
        queue.run = lambda *args: rig.calls.append("trained")
    rig.hub["queue"].append({})
    assert queue.tick() == 15
    if event == "trained":
        assert rig.calls[-3:-1] == ["trained", "/release"]
    assert engine.state == "returning" and len(rig.workers) == 1
    rig.hub["queue"].clear()
    assert queue.tick() == 3
    assert engine.status()["state"] == "running" and len(rig.workers) == 2
    assert rig.calls[-1] == "/bind-process"


@pytest.mark.parametrize("same", [True, False])
def test_start_after_training_was_admitted_with_engine_off(rig, same):
    queue, gate, engine = rig.queue, rig.gate, rig.engine
    gate.available = lambda: (UUID, 2)
    assert gate.reserve() is None
    gate.since -= 91
    if not same:
        engine.gpu = "GPU-other"

    def run(kind, batch, current):
        assert gate.training_uuid == current[0] == UUID
        result = engine.start()
        assert result["state"] == ("returning" if same else "failed")
        assert queue.changed.is_set() == same
        assert not rig.workers

    queue.run = run
    assert queue.tick() == (3 if same else 2)
    assert gate.training_uuid is None
    assert len(rig.workers) == int(same)
    if same:
        assert engine.status()["state"] == "running"
        assert rig.calls.index("/release") < rig.calls.index("/bind-process")


def test_stop_overrides_return_and_foreground_wins_probe_race(rig):
    idle(rig)
    engine = rig.engine
    engine._health = lambda *_: (engine.foreground(), rig.health)[1]
    assert not engine.lend_idle()
    engine._health = lambda *_: rig.health
    engine.last_use -= 601
    assert engine.lend_idle()
    engine.reclaim()
    engine.stop()
    assert engine.start(resume=True)["state"] == "stopped" and len(rig.workers) == 1
