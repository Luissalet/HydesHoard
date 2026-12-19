"""The talking-head adapter, run by the real worker with the engine's interpreter and a pipeline double.

No model, picture or voice of anyone is used: the double draws gradients and the audio is a sine tone.
Set HYDE_TEST_ENGINE_PYTHON to the engine environment's interpreter (it needs numpy, OpenCV and torch).
"""
import base64
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time

import pytest

from hyde_hoard.avatar_engine import AvatarEngine
from .test_avatar_worker import frames, remote

ENGINE_PYTHON = os.environ.get("HYDE_TEST_ENGINE_PYTHON", "")
ADAPTER = Path(__file__).resolve().parents[1] / "hyde_hoard" / "avatar_ditto.py"
DOUBLE = Path(__file__).with_name("ditto_double")
# The end of input is answered once the last frame is drawn, which on a busy CPU takes a while.
INPUT_END_SECONDS = 60
pytestmark = pytest.mark.skipif(not Path(ENGINE_PYTHON).is_file(), reason="HYDE_TEST_ENGINE_PYTHON is not set")
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def engine_python(*args, cwd):
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": "-1"}
    result = subprocess.run([ENGINE_PYTHON, "-I", "-B", *map(str, args)], cwd=cwd, env=env, capture_output=True,
                            text=True, timeout=180, creationflags=_HIDDEN)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def build_root(tmp_path, mode="good"):
    root = tmp_path / "engine"
    shutil.copytree(DOUBLE, root / "code", ignore=shutil.ignore_patterns("make_checkpoints.py", "__pycache__"))
    engine_python(DOUBLE / "make_checkpoints.py", root, mode, cwd=tmp_path)
    reference = tmp_path / "synthetic-face.png"
    reference.write_bytes(b"synthetic reference placeholder")
    return root, reference


def probe(root):
    return json.loads((root / "probe.json").read_text(encoding="utf-8"))


def start(tmp_path, root, reference, tuning=None):
    # Most checks follow every frame at 25 per second; the shipped defaults are checked on their own.
    engine = AvatarEngine(tmp_path / "worker", ENGINE_PYTHON, str(ADAPTER), reference=str(reference),
                          engine_root=str(root), startup_timeout=120,
                          tuning={"EVERY": "1", "ADAPT": "0"} if tuning is None else tuning)
    first = engine.start()
    deadline = time.monotonic() + 180
    state = first
    while state["state"] == "warming" and time.monotonic() < deadline:
        time.sleep(0.5)
        state = engine.status()
    return engine, first, state


def tone(rate, seconds, frequency=440.0):
    count = int(rate * seconds)
    return struct.pack(f"<{count}h", *(int(9000 * math.sin(2 * math.pi * frequency * i / rate)) for i in range(count)))


def push_all(client, job_id, pcm, rate, step):
    samples = len(pcm) // 2
    for sequence, offset in enumerate(range(0, samples, step)):
        part = pcm[offset * 2:(offset + step) * 2]
        client.post(f"/avatar/jobs/{job_id}/chunks", json={
            "sequence": sequence, "offset_samples": offset, "samples": len(part) // 2,
            "data_base64": base64.b64encode(part).decode()}).raise_for_status()


def jpeg_size(data):
    index = data.index(b"\xff\xc0")
    height, width = struct.unpack(">HH", data[index + 5:index + 9])
    return width, height


def create(client, job_id, rate):
    return client.post("/avatar/jobs", json={"job_id": job_id, "avatar_id": "demo", "playback_id": "p" + job_id[:4],
                                             "sample_rate": rate, "width": 320, "height": 240})


def test_adapter_streams_jpeg_frames_timed_by_source_sample(tmp_path):
    root, reference = build_root(tmp_path)
    revision = "f"*32
    (tmp_path/"worker").mkdir()
    (tmp_path/"worker"/"learning.json").write_text(json.dumps({
        "root":str(tmp_path), "motion_python":ENGINE_PYTHON, "ditto":str(root)}))
    (tmp_path/revision).mkdir()
    (tmp_path/revision/"motion.json").write_text(json.dumps({"version":1, "weights":[[.05]*48]*40}))
    index = tmp_path/"active.json"
    index.write_text(json.dumps({"motion":{"id":revision}}))
    engine, first, state = start(tmp_path, root, reference)
    try:
        assert first["state"] in ("warming", "running"), engine.log_file.read_text(errors="replace")
        assert first["choices"] == ["avatar_ditto", "numbered"]
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        loaded = probe(root)
        assert loaded["torch_first"] is True and loaded["net"] == "blocked"
        assert loaded["weights"] == [["layer.weight"]] and loaded["registrations"] == 1
        with remote(engine) as client:
            assert client.get("/health").json()["engine_state"]["state"] == "ready"
            for job_id in ("a" * 32, "b" * 32):
                create(client, job_id, 24000).raise_for_status()
                push_all(client, job_id, tone(24000, 2.0), 24000, 4800)
                client.post(f"/avatar/jobs/{job_id}/input-end", json={}, timeout=INPUT_END_SECONDS).raise_for_status()
                events = frames(client, job_id)
                assert events[0]["format"] == "jpeg" and events[-1]["state"] == "complete"
                pictures = events[1:-1]
                assert [item["sample"] for item in pictures] == [960 * k for k in range(50)]
                image = base64.b64decode(pictures[7]["data_base64"])
                assert image.startswith(b"\xff\xd8\xff") and len(image) <= 24 * 1024
                assert jpeg_size(image) == (320, 240)
                assert probe(root)["motion_frames"] == (50 if job_id.startswith("a") else 0)
                index.write_text("{}")  # restore stock motion on the next reply, keeping the worker warm
        done = probe(root)
        # 12 silent chunks of context come first, then the audio.
        assert done["chunks"] == 23 and done["frames"] == 55 and done["online"] is True and done["n_d"] == -1
        assert done["blend_ok"] is True and done["registrations"] == 1
        assert not list((tmp_path / "worker").glob("*.mp4"))
    finally:
        engine.stop()


def test_motion_preview_with_real_transport_and_synthetic_frames(tmp_path):
    import wave
    from .test_motion_learning import enabled
    from .test_studio import connect, OWNER, AGENT

    root, reference = build_root(tmp_path)
    app = enabled(tmp_path)
    studio = app.state.studio
    client = connect(app)
    key, revision = "a"*32, "b"*32
    url = "/api/studio/learning/"
    studio.root.mkdir(exist_ok=True, parents=True)
    studio.path(key, ".take.json").write_text(json.dumps(dict(id=key, mode="read", created="1", lang="en")))
    with wave.open(str(studio.path(key, ".wav")), "wb") as file:
        file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        file.writeframes(tone(24000, 4))
    assert client.post(url+"compare", headers=OWNER, json=dict(id=key)).status_code == 409
    (tmp_path/"worker").mkdir()
    (tmp_path/"worker"/"learning.json").write_bytes((tmp_path/"learning.json").read_bytes())
    (studio.learning.root/revision).mkdir()
    (studio.learning.root/revision/"motion.json").write_text(json.dumps({"version":1,"weights":[[.05]*48]*40}))
    studio.learning.publish("motion", dict(id=revision, keys=[]))
    engine, _, state = start(tmp_path, root, reference)
    try:
        assert state["state"] == "running"
        studio.learning.renderer = engine
        assert client.post(url+"compare", headers=AGENT, json=dict(id=key)).status_code == 401
        assert client.put(url+"gestures", headers=AGENT, json=dict(enabled=False)).status_code == 401
        result = client.put(url+"gestures", headers=OWNER, json=dict(enabled=False)).raise_for_status().json()
        assert result["motion"]["active"] and not result["motion"]["enabled"]
        pair = client.post(url+"compare", headers=OWNER, json=dict(id=key))
        assert pair.status_code == 200, (pair.text[:120], engine.log_file.read_text(errors="replace")[-800:])
        data = pair.json()
        assert data["rate"] == 24000 and base64.b64decode(data["audio"])[44:] == tone(24000, 3)
        assert len(data["base"]) == len(data["personal"]) == 75
        assert [f[0] for f in data["base"]] == [f[0] for f in data["personal"]]
        assert probe(root)["motion_frames"] == 75
        assert not studio.learning.active["motion"]["enabled"]
        assert client.put(url+"gestures", headers=OWNER, json=dict(enabled=True)).json()["motion"]["enabled"]
    finally:
        engine.stop()


def test_cancel_releases_the_engine_for_the_next_job(tmp_path):
    root, reference = build_root(tmp_path)
    engine, _, state = start(tmp_path, root, reference)
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            create(client, "c" * 32, 16000).raise_for_status()
            push_all(client, "c" * 32, tone(16000, 0.6), 16000, 3200)
            busy = create(client, "d" * 32, 16000)  # one job at a time, and that is not an engine failure
            assert (busy.status_code, busy.json()["detail"]) == (409, "engine_busy")
            client.delete(f"/avatar/jobs/{'c' * 32}").raise_for_status()
            deadline = time.monotonic() + 10
            while (status := create(client, "e" * 32, 16000).status_code) != 201 and time.monotonic() < deadline:
                time.sleep(0.2)
            assert status == 201
    finally:
        engine.stop()


@pytest.mark.parametrize("mode, marker", [("evil_cfg", "cfg-ran.txt"), ("evil_pth", "pth-ran.txt")])
def test_unsafe_pickles_fail_the_engine_without_running(tmp_path, mode, marker):
    root, reference = build_root(tmp_path, mode)
    engine, _, state = start(tmp_path, root, reference)
    try:
        assert "UnpicklingError" in state.pop("detail")
        assert state == {"state": "failed", "engine": "avatar_ditto", "reason": "engine_failed",
                         "choices": ["avatar_ditto", "numbered"]}
        assert engine.process is None and engine.link() is None
        assert not (root / marker).exists()
        assert "AVATAR_ENGINE_FAILED" in engine.log_file.read_text(errors="replace")
    finally:
        engine.stop()


def test_resampler_is_streaming_and_accurate(tmp_path):
    script = tmp_path / "resample_check.py"
    script.write_text(f"""
import importlib.util, json, numpy as np
spec = importlib.util.spec_from_file_location("adapter", {str(ADAPTER)!r})
adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
rate = 24000
t = np.arange(rate * 2) / rate
source = (0.4 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
whole = adapter.Resampler(rate); one = np.concatenate([whole.feed(source), whole.flush()])
parts = adapter.Resampler(rate)
pieces = [parts.feed(source[i:i + 1234]) for i in range(0, len(source), 1234)] + [parts.flush()]
many = np.concatenate(pieces)
k = np.arange(len(one)) / 16000
ideal = 0.4 * np.sin(2 * np.pi * 440 * k)
inner = slice(200, len(one) - 200)
same = adapter.Resampler(16000); copy = np.concatenate([same.feed(source[:500]), same.flush()])
print(json.dumps({{"len": len(one), "chunked_equal": bool(np.allclose(one, many, atol=1e-5)),
                  "error": float(np.abs(one[inner] - ideal[inner]).max()),
                  "identity": bool(np.allclose(copy, source[:500], atol=1e-6))}}))
""", encoding="utf-8")
    result = json.loads(engine_python(script, cwd=tmp_path).strip().splitlines()[-1])
    assert abs(result["len"] - 32000) <= 1
    assert result["chunked_equal"] and result["identity"]
    assert result["error"] < 0.02

def test_jpeg_frames_always_fit_the_worker_limit(tmp_path):
    """Every size a JPEG engine accepts (both sides 128..640, aspect within 1:3) on a grid, with hard textures."""
    script = tmp_path / "jpeg_check.py"
    script.write_text(f"""
import importlib.util, json, cv2, numpy as np
spec = importlib.util.spec_from_file_location("adapter", {str(ADAPTER)!r})
adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
noise = np.random.default_rng(7).integers(0, 256, (1024, 1024, 3), dtype=np.uint8)
smooth = np.tile(np.linspace(0, 255, 1024, dtype=np.uint8)[None, :, None], (1024, 1, 3))
# black and white pixels: the hardest case seen in review
binary = np.repeat(255 * np.random.default_rng(17).integers(0, 2, (640, 640, 1), dtype=np.uint8), 3, axis=2)
sides = list(range(128, 641, 64)) + [214, 640]
sizes = sorted({{(w, h) for w in sides for h in sides if max(w, h) <= 3 * min(w, h)}})
result = {{}}
for width, height in sizes:
    for name, image in (("noise", noise), ("smooth", smooth), ("binary", binary)):
        data = adapter.encode_jpeg(image, width, height)
        decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
        result[f"{{name}} {{width}}x{{height}}"] = [len(data) if data else None,
                                                  list(decoded.shape[:2]) if decoded is not None else None]
print(json.dumps(result))
""", encoding="utf-8")
    result = json.loads(engine_python(script, cwd=tmp_path).strip().splitlines()[-1])
    assert len(result) >= 3 * 50
    for key, (size, shape) in result.items():
        width, height = map(int, key.split()[1].split("x"))
        assert size is not None and size <= 24 * 1024 and shape is not None, key  # no size drops a frame
        assert aspect_kept(shape[1], shape[0], width, height), key
    assert result["smooth 512x512"][1] == [512, 512]  # a picture that fits keeps the requested size
    assert result["binary 640x640"][1][0] < 640  # one that does not fit arrives smaller instead of being dropped


def aspect_kept(got_width, got_height, width, height):
    return abs(got_width / got_height - width / height) <= 0.02 * width / height + 1 / got_height


def jpeg_dimensions(data):
    """Width and height from the frame header, walking the JPEG segments (no image library on this side)."""
    position = 2
    while position + 9 < len(data):
        assert data[position] == 0xFF, "broken JPEG segment"
        marker = data[position + 1]
        length = struct.unpack(">H", data[position + 2:position + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", data[position + 5:position + 9])
            return width, height
        position += 2 + length
    raise AssertionError("no frame header")


def check_frames(events, width, height, rate, pushed):
    """Invariants for any job: frames in order, on the 25 fps grid, under the limit, valid, aspect kept."""
    assert events[0]["type"] == "start" and events[0]["format"] == "jpeg" and events[-1]["type"] == "end"
    pictures = events[1:-1]
    samples = [item["sample"] for item in pictures]
    assert samples == sorted(set(samples)) and all(s % (rate // 25) == 0 and s < pushed for s in samples)
    for item in pictures:
        image = base64.b64decode(item["data_base64"])
        assert image.startswith(b"\xff\xd8\xff") and len(image) <= 24 * 1024
        assert aspect_kept(*jpeg_dimensions(image), width, height)
    return events[-1]["state"], samples


def create_sized(client, job_id, rate, width, height):
    return client.post("/avatar/jobs", json={"job_id": job_id, "avatar_id": "demo", "playback_id": "p" + job_id[:4],
                                             "sample_rate": rate, "width": width, "height": height})


def create_when_free(client, job_id, rate, width, height):
    deadline = time.monotonic() + 15
    while True:
        response = create_sized(client, job_id, rate, width, height)
        if response.status_code != 409 or time.monotonic() > deadline:
            return response
        time.sleep(0.2)


def test_jpeg_engine_refuses_unreasonable_frame_sizes(tmp_path):
    root, reference = build_root(tmp_path)
    engine, _, state = start(tmp_path, root, reference)
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            for width, height in ((96, 640), (127, 300), (300, 127), (128, 385), (640, 128), (100, 100)):
                refused = create_sized(client, "f" * 32, 24000, width, height)
                assert refused.status_code == 422, (width, height)
                assert refused.json()["detail"] == "unsupported_frame_size"
                assert "128 px" in refused.json()["message"] and f"{width}x{height}" in refused.json()["message"]
            accepted = create_sized(client, "f" * 32, 24000, 128, 384)
            assert accepted.status_code == 201, accepted.text
            assert client.delete(f"/avatar/jobs/{'f' * 32}").json() == {"state": "cancelled"}
    finally:
        engine.stop()


def test_jpeg_contract_holds_for_sizes_textures_and_endings(tmp_path):
    """Property check over the accepted shapes: no frame dropped, byte limit, aspect, final state matches frames."""
    root, reference = build_root(tmp_path)
    control = root / "control.json"
    engine, _, state = start(tmp_path, root, reference)
    rate, step = 24000, 4800
    one_second = tone(rate, 1.0)
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            number = 0
            sizes = ((128, 128), (128, 384), (384, 128), (214, 640), (640, 214), (320, 240), (640, 640))
            for width, height in sizes:
                for texture in ("noise", "smooth", "binary"):
                    control.write_text(json.dumps({"texture": texture}), encoding="utf-8")
                    job_id = f"{number:032x}"
                    number += 1
                    assert create_when_free(client, job_id, rate, width, height).status_code == 201
                    push_all(client, job_id, one_second, rate, step)
                    ended = client.post(f"/avatar/jobs/{job_id}/input-end", json={}, timeout=INPUT_END_SECONDS)
                    assert ended.json() == {"state": "complete"}
                    final, samples = check_frames(frames(client, job_id), width, height, rate, rate)
                    assert final == "complete" and samples == [960 * k for k in range(25)], (width, height, texture)
            for width, height in ((640, 640), (128, 384)):
                control.write_text(json.dumps({"texture": "binary"}), encoding="utf-8")
                job_id = f"{number:032x}"
                number += 1
                assert create_when_free(client, job_id, rate, width, height).status_code == 201
                push_all(client, job_id, one_second[:rate], rate, step)  # half a second, then the owner stops
                assert client.delete(f"/avatar/jobs/{job_id}").json() == {"state": "cancelled"}
                final, _ = check_frames(frames(client, job_id), width, height, rate, rate // 2)
                assert final == "cancelled"
                control.write_text(json.dumps({"texture": "binary", "fail_at_chunk": 15}), encoding="utf-8")
                job_id = f"{number:032x}"
                number += 1
                assert create_when_free(client, job_id, rate, width, height).status_code == 201
                failed = None
                for sequence, offset in enumerate(range(0, rate, step)):
                    part = one_second[offset * 2:(offset + step) * 2]
                    failed = client.post(f"/avatar/jobs/{job_id}/chunks", json={
                        "sequence": sequence, "offset_samples": offset, "samples": len(part) // 2,
                        "data_base64": base64.b64encode(part).decode()})
                    if failed.status_code != 200:
                        break
                assert (failed.status_code, failed.json()["detail"]) == (502, "engine_failed")
                final, _ = check_frames(frames(client, job_id), width, height, rate, rate)
                assert final == "error"
            control.unlink()
            assert create_when_free(client, "e" * 32, rate, 320, 240).status_code == 201  # the engine is free again
        assert "synthetic engine failure" in engine.log_file.read_text(errors="replace")
    finally:
        engine.stop()


def test_default_speed_settings_draw_one_frame_in_two_on_the_25_grid(tmp_path):
    """Shipped defaults: 10 diffusion steps, 512 px, one frame in two drawn, each at its own audio sample."""
    root, reference = build_root(tmp_path)
    engine, _, state = start(tmp_path, root, reference, tuning={})
    rate = 24000
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            health = client.get("/health").json()["engine_state"]
            assert health["tuning"] == {"steps": 10, "size": 512, "every": 2, "adapt": 1}
            assert create(client, "c" * 32, rate).status_code == 201
            push_all(client, "c" * 32, tone(rate, 2.0), rate, 4800)
            ended = client.post(f"/avatar/jobs/{'c' * 32}/input-end", json={}, timeout=INPUT_END_SECONDS)
            assert ended.json() == {"state": "complete"}
            final, samples = check_frames(frames(client, "c" * 32), 320, 240, rate, 2 * rate)
            assert final == "complete" and samples == [1920 * k for k in range(25)]
        loaded = probe(root)
        assert loaded["setup_kwargs"] == {"max_size": 512, "sampling_timesteps": 10}
        assert loaded["registrations"] == 1  # the warm-up registration is reused by the job
    finally:
        engine.stop()


def test_speed_settings_reach_the_engine_and_bad_values_fall_back(tmp_path):
    root, reference = build_root(tmp_path)
    engine, _, state = start(tmp_path, root, reference, tuning={"STEPS": "20", "SIZE": "abc", "EVERY": "9"})
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            assert client.get("/health").json()["engine_state"]["tuning"] == {"steps": 20, "size": 512, "every": 2,
                                                                              "adapt": 1}
        log = engine.log_file.read_text(errors="replace")
        assert "AVATAR_SIZE='abc' ignored" in log and "AVATAR_EVERY='9' ignored" in log
    finally:
        engine.stop()


def test_hyde_reads_speed_settings_only_for_the_real_engine(tmp_path, monkeypatch):
    python = tmp_path / "python.exe"
    python.write_bytes(b"")
    monkeypatch.setenv("HYDE_AVATAR_PYTHON", str(python))
    monkeypatch.setenv("HYDE_AVATAR_ENGINE", str(ADAPTER))
    monkeypatch.setenv("HYDE_AVATAR_STEPS", " 15 ")
    monkeypatch.setenv("HYDE_AVATAR_EVERY", "1")
    monkeypatch.delenv("HYDE_AVATAR_SIZE", raising=False)
    engine = AvatarEngine.from_env(tmp_path / "data")
    env = engine._environment()
    assert env["AVATAR_STEPS"] == "15" and env["AVATAR_EVERY"] == "1" and "AVATAR_SIZE" not in env
    assert not any(key.startswith("HYDE_") for key in env)
    engine.engine = "numbered"
    assert not any(key in engine._environment() for key in ("AVATAR_STEPS", "AVATAR_EVERY"))


@pytest.mark.parametrize("every", [1, 2, 3])
def test_frames_keep_their_source_sample_at_any_fps_and_cadence(tmp_path, every):
    """Whole grid of accepted cadences x job fps. A drawn frame shows motion frame g = n * every of the engine's
    25 fps grid, so its sample is that instant; the job's fps only thins frames to one per slot."""
    root, reference = build_root(tmp_path)
    engine, _, state = start(tmp_path, root, reference, tuning={"EVERY": str(every), "ADAPT": "0"})
    rate, step = 24000, 4800
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            for number, fps in enumerate((25, 24, 20, 12, 7, 1)):
                job_id = f"{every:x}{number:031x}"
                response = client.post("/avatar/jobs", json={"job_id": job_id, "avatar_id": "demo",
                                                             "playback_id": "pgrid", "sample_rate": rate,
                                                             "fps": fps, "width": 320, "height": 240})
                deadline = time.monotonic() + 15
                while response.status_code == 409 and time.monotonic() < deadline:
                    time.sleep(0.2)
                    response = client.post("/avatar/jobs", json={"job_id": job_id, "avatar_id": "demo",
                                                                 "playback_id": "pgrid", "sample_rate": rate,
                                                                 "fps": fps, "width": 320, "height": 240})
                assert response.status_code == 201, response.text
                push_all(client, job_id, tone(rate, 2.0), rate, step)
                ended = client.post(f"/avatar/jobs/{job_id}/input-end", json={}, timeout=INPUT_END_SECONDS)
                assert ended.json() == {"state": "complete"}
                events = frames(client, job_id)
                assert events[-1]["state"] == "complete"
                samples = [item["sample"] for item in events[1:-1]]
                grid = rate // 25
                generated = [s // grid for s in samples]
                slots = [g * fps // 25 for g in generated]
                expected = sorted({g * fps // 25: g for g in reversed(range(0, 50, every))}.values())
                assert all(s % grid == 0 and s < 2 * rate for s in samples), (every, fps, samples)
                assert all(g % every == 0 for g in generated), (every, fps, generated)
                assert slots == sorted(set(slots)), (every, fps, slots)  # one frame per slot, in order
                assert generated == expected, (every, fps, generated, expected)  # first frame of each slot
    finally:
        engine.stop()


def test_warming_records_a_square_resting_loop(tmp_path):
    """The silent rehearsal leaves a few seconds of the avatar at rest, square, at the speaking frame rate."""
    root, reference = build_root(tmp_path)
    engine, _, state = start(tmp_path, root, reference, tuning={})
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            loop = client.get("/avatar/idle").json()
        assert loop["format"] == "jpeg" and loop["frame_ms"] == 80
        assert 2 <= len(loop["frames"]) <= 75
        for item in loop["frames"]:
            image = base64.b64decode(item)
            assert image.startswith(b"\xff\xd8\xff") and len(image) <= 24 * 1024
            assert jpeg_dimensions(image) == (512, 512)
    finally:
        engine.stop()


def test_cadence_sends_a_frame_only_if_it_can_be_shown_in_time(tmp_path):
    """The drawing cadence, run in the engine's interpreter on a fake clock: never denser than one in ``every``,
    the first frames at that rate, a frame skipped when the ones already on their way would make it late, and
    never more than MAX_STEP motion frames without a picture."""
    script = tmp_path / "cadence_check.py"
    script.write_text(f"""
import importlib.util, json
spec = importlib.util.spec_from_file_location("adapter", {str(ADAPTER)!r})
adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
now = [100.0]
adapter.time.monotonic = lambda: now[0]
class Queue:
    def __init__(self): self.items = []
    def put(self, item, *a, **k): self.items.append(item)
state = {{"first": None, "per_frame": 0.08, "margin": 0.3}}
target = Queue()
cadence = adapter.Cadence(target, 2, lambda: (state["first"], state["per_frame"], state["margin"]))
sent = lambda n: [cadence.put(("motion", k)) for k in range(n)] and None
sent(10)  # before the first frame: one in two
result = {{"before": [item[1] for item in target.items]}}
target.items.clear(); cadence.sent.clear()
state["first"] = now[0]  # first frame drawn now; frame g is shown at first + 0.8 + g / 25
for k in range(10, 60):  # plenty of time: still one in two
    cadence.put(("motion", k))
result["ahead"] = [item[1] for item in target.items]
target.items.clear(); cadence.sent.clear()
now[0] += 10.0  # far behind: every frame would be late
for k in range(60, 80):
    cadence.put(("motion", k))
result["behind"] = [item[1] for item in target.items]
target.items.clear(); cadence.sent.clear()
state["margin"] = 1.0  # a wide margin refuses the ordinary frames, the forced ones still fit within 150 ms
now[0] = state["first"] + 0.8 + cadence.count / 25 - 0.05  # the next motion frame is due in 50 ms
for k in range(100, 120):
    now[0] += 0.04
    cadence.put(("motion", k))
result["slightly"] = [item[1] for item in target.items]
cadence.put(None)
result["end"] = target.items[-1] is None
print(json.dumps(result))
""", encoding="utf-8")
    result = json.loads(engine_python(script, cwd=tmp_path).strip().splitlines()[-1])
    assert result["before"] == [0, 2, 4, 6, 8]
    assert result["ahead"] == list(range(10, 60, 2))
    assert result["behind"] == []  # far behind: no frame at all rather than lips that trail the voice
    slightly = result["slightly"]
    assert slightly and all(b - a == 4 for a, b in zip(slightly, slightly[1:]))  # no margin, still in time
    assert result["end"]  # the end of the motion always reaches the drawing stages


def test_a_cancelled_job_never_touches_the_engine_after_releasing_it(tmp_path):
    """Run in the engine's interpreter on a pipeline stand-in: a cancel while speech is being fed, while the end
    of a long reply waits for frames, or while its last chunk is going in, hands the shared engine to the next job
    only after this job stopped feeding it and every stage of it has ended (also a stage stuck on a full queue or
    slow to stop), and nothing of the cancelled job feeds or closes it afterwards. A drawn frame starts a feeding
    thread only when speech is waiting that now fits in the lead."""
    script = tmp_path / "cancel_check.py"
    script.write_text(f"""
import collections, importlib.util, json, threading, time
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", {str(ADAPTER)!r})
adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
adapter.FEED_WAIT = 30  # far beyond any scheduling delay: only a missed wake-up waits this long
result = {{}}

class Pipeline:
    def __init__(self):
        self.stop_event = threading.Event()
        self.thread_list, self.calls, self.closed, self.worker_exception = [], [], [], None
    def run_chunk(self, chunk, size):
        self.calls.append(time.monotonic())
        while not self.stop_event.is_set():  # the queue into the drawing stages is full
            time.sleep(0.01)
    def close(self):
        self.closed.append(time.monotonic())

class Busy:
    def __init__(self, check): self.check, self.at, self.state = check, None, None
    def release(self): self.at, self.state = time.monotonic(), self.check()

def job(pipeline, audio_windows, horizon):
    item = object.__new__(adapter.Engine)
    item.np, item.sdk = np, pipeline
    item.lock = threading.Lock(); item.run_lock = threading.Lock(); item.fed = threading.Condition(item.lock)
    item.feeding = item.closed = item.released = item.flushed = False
    item.progress = 0
    item.processed, item.drawn_until, item.horizon, item.produced = 0, -1, horizon, 0
    item.seen_until = -1
    item.cadence = type("Sent", (), {{"sent": collections.deque()}})()
    item.audio = np.zeros(int(adapter.WINDOW * audio_windows), dtype=np.float32)
    item.resampler = type("R", (), {{"flush": lambda self: np.zeros(0, dtype=np.float32)}})()
    return item

# 1. cancelled while a chunk of speech is on its way into the engine
pipeline = Pipeline()
feeding = job(pipeline, 4, 10 ** 9)
runner = threading.Thread(target=feeding._run, args=(False,), daemon=True); runner.start()
time.sleep(0.2)
adapter.RUNTIME.busy = Busy(lambda: {{"still_feeding": feeding.run_lock.locked(), "calls": len(pipeline.calls)}})
feeding.cancel()
deadline = time.monotonic() + 5
while adapter.RUNTIME.busy.at is None and time.monotonic() < deadline:
    time.sleep(0.01)
released = adapter.RUNTIME.busy.at
pipeline.stop_event.clear()  # the next job starts the engine again
time.sleep(0.5)
runner.join(5)
result["feed"] = {{"released": released is not None, **(adapter.RUNTIME.busy.state or {{}}),
                  "calls_after": sum(1 for at in pipeline.calls if released and at > released)}}

# 2. cancelled while the end of a long reply waits for frames to be drawn
pipeline = Pipeline()
ending = job(pipeline, 20, 0)
waiting = threading.Event()
class Watched(threading.Condition):
    def wait_for(self, *args, **kwargs):
        waiting.set()  # the finisher is now waiting for frames
        return super().wait_for(*args, **kwargs)
ending.fed = Watched(ending.lock)
adapter.RUNTIME.busy = Busy(lambda: None)
errors = []
def finish():
    try:
        ending.finish()
    except Exception as error:
        errors.append(repr(error))
started = time.monotonic()
finisher = threading.Thread(target=finish, daemon=True); finisher.start()
waiting.wait(10)  # cancel only once the finisher waits, however loaded the machine is
ending.cancel()
finisher.join(10)
time.sleep(0.3)
result["finish"] = {{"seconds": round(time.monotonic() - started, 2), "calls": len(pipeline.calls),
                    "closed": len(pipeline.closed), "released": adapter.RUNTIME.busy.at is not None}}

# 3. a drawn frame starts a feeding thread only when held-back speech now fits
class Queue:
    def put(self, item, *a, **k): pass
drawing = job(Pipeline(), 0, 10 ** 9)
drawing.cadence = adapter.Cadence(Queue(), 1, lambda: (None, 0.08, 0.3), adapt=False)
drawing.first_at = drawing.drawn_at = drawing.late_ms = None
drawing.per_frame, drawing.margin_ms, drawing.every = 0.08, 300, 1
drawing.rate, drawing.fps, drawing.last_index, drawing.received = 16000, 25, -1, 0
started_threads = []
drawing._backlog = lambda: started_threads.append(1)
for _ in range(5):
    drawing._frame(None)
idle = len(started_threads)
drawing.audio = np.zeros(adapter.WINDOW * 2, dtype=np.float32)
drawing._frame(None)
time.sleep(0.2)
result["spawn"] = {{"without_speech": idle, "with_speech": len(started_threads) - idle}}

# 4. cancelled while the last chunk is going in: the chunk lands after the stop and fills the first queue
import queue
class Bounded(Pipeline):
    def __init__(self):
        super().__init__()
        self.audio2motion_queue = queue.Queue(maxsize=1)
        self.entered = threading.Event()
    def run_chunk(self, chunk, size):
        self.calls.append(time.monotonic())
        self.entered.set()
        self.stop_event.wait(5)
        time.sleep(0.3)  # lands after the release had a first look at the queues
        self.audio2motion_queue.put_nowait("late chunk")
    def close(self):
        self.closed.append(time.monotonic())
        self.audio2motion_queue.put(None)  # like the engine: waits for room
pipeline = Bounded()
last = job(pipeline, 0.5, 10 ** 9)  # under one window: only the final flush feeds it
adapter.RUNTIME.busy = Busy(lambda: None)
finisher = threading.Thread(target=last.finish, daemon=True); finisher.start()
pipeline.entered.wait(5)
last.cancel()
deadline = time.monotonic() + 4
while adapter.RUNTIME.busy.at is None and time.monotonic() < deadline:
    time.sleep(0.02)
result["last_chunk"] = {{"released": adapter.RUNTIME.busy.at is not None, "closed": len(pipeline.closed),
                        "finished": not finisher.is_alive()}}

# 5. a stopped stage stuck putting into a full queue, then one that takes a while to end
class Staged(Pipeline):
    def __init__(self):
        super().__init__()
        self.writer_queue = queue.Queue(maxsize=1)
        self.writer_queue.put_nowait("frame")
        self.slow = threading.Event()
        def stuck():
            self.writer_queue.put("frame of the stopped job")  # its reader has stopped
        def slow():
            self.slow.wait(5)
        self.thread_list = [threading.Thread(target=stuck, daemon=True), threading.Thread(target=slow, daemon=True)]
        for thread in self.thread_list:
            thread.start()
pipeline = Staged()
stage = job(pipeline, 0, 10 ** 9)
adapter.RUNTIME.busy = Busy(lambda: [thread.is_alive() for thread in pipeline.thread_list])
stage.cancel()
time.sleep(1.0)
early = adapter.RUNTIME.busy.at is not None
pipeline.slow.set()
deadline = time.monotonic() + 4
while adapter.RUNTIME.busy.at is None and time.monotonic() < deadline:
    time.sleep(0.02)
result["stages"] = {{"released_while_running": early, "released": adapter.RUNTIME.busy.at is not None,
                    "alive_at_release": adapter.RUNTIME.busy.state}}

# 6. the worker rejects a frame: the job stops and gives the engine back by itself
pipeline = Pipeline()
rejected = job(pipeline, 0, 10 ** 9)
rejected.cadence = adapter.Cadence(Queue(), 1, lambda: (None, 0.08, 0.3), adapt=False)
rejected.first_at = rejected.drawn_at = rejected.late_ms = None
rejected.per_frame, rejected.margin_ms, rejected.every = 0.08, 300, 1
rejected.rate, rejected.fps, rejected.last_index, rejected.received = 16000, 25, -1, 10 ** 6
rejected.width = rejected.height = 64
def refuse(sample, image):
    raise ValueError("Invalid engine frame")
rejected.emit = refuse
adapter.encode_jpeg = lambda rgb, width, height: b"\\xff\\xd8\\xff synthetic"
adapter.RUNTIME.busy = Busy(lambda: None)
rejected._frame(None)
deadline = time.monotonic() + 3
while adapter.RUNTIME.busy.at is None and time.monotonic() < deadline:
    time.sleep(0.02)
result["rejected"] = {{"stopped": pipeline.stop_event.is_set(), "released": adapter.RUNTIME.busy.at is not None}}

# 7. a setup that fails after starting a stage: the stage ends before the engine is handed over
class Admission(Busy):
    def acquire(self, blocking=True): return True
class Failing(Pipeline):
    def setup(self, *a, **k):
        self.stop_event = threading.Event()
        self.marked = []
        def stage():
            self.stop_event.wait(5)
            time.sleep(0.3)  # still finishing a frame after the stop
            target = adapter.FrameSink.target
            if target is not None:
                self.marked.append(target)
        self.thread_list = [threading.Thread(target=stage, daemon=True)]
        self.thread_list[0].start()
        self.warp_f3d_queue = queue.Queue()
    def setup_Nd(self, **kwargs):
        raise RuntimeError("synthetic setup failure")
pipeline = Failing()
adapter.RUNTIME.state, adapter.RUNTIME.sdk = "ready", pipeline
adapter.RUNTIME.tuning = {{"steps": 10, "size": 512, "every": 2, "adapt": 1}}
adapter.RUNTIME.busy = Admission(lambda: [thread.is_alive() for thread in pipeline.thread_list])
picture = __import__("pathlib").Path("synthetic-reference.png"); picture.write_bytes(b"synthetic")
failed = None
try:
    adapter.Engine({{"sample_rate": 16000, "fps": 25, "width": 64, "height": 64}}, str(picture), lambda s, i: None)
except RuntimeError as error:
    failed = str(error)
deadline = time.monotonic() + 3
while adapter.RUNTIME.busy.at is None and time.monotonic() < deadline:
    time.sleep(0.02)
result["setup"] = {{"failed": failed, "stopped": pipeline.stop_event.is_set(), "released": adapter.RUNTIME.busy.at is not None,
                   "alive_at_release": adapter.RUNTIME.busy.state}}

# 8. a frame widens the lead while the feeder is deciding to stop: the feeder takes the new speech itself
pipeline = Pipeline()
pipeline.run_chunk = lambda chunk, size: pipeline.calls.append(time.monotonic())
widen = job(pipeline, 3, 0)
widen.horizon = adapter.WINDOW  # exactly one window fits for now
runs, original = [], widen._run
def run(final, more=None):
    runs.append(final)
    original(final, more)
    if len(runs) == 1:
        with widen.lock:
            widen.drawn_until += 40  # drawn meanwhile; it saw a feeder running and started none
widen._run = run
widen.feeding = True
widen._backlog()
result["widen"] = {{"runs": len(runs), "chunks": len(pipeline.calls), "feeding": widen.feeding}}

# 9. every frame is skipped for a while (the card paused): the lead still moves and speech keeps being fed
pipeline = Pipeline()
paused = job(pipeline, 3, 0)
paused.horizon = 0
feeders = []
paused._backlog = lambda: feeders.append(1)
woken = []
def waiter():
    with paused.lock:
        before = paused.progress
        woken.append(paused.fed.wait_for(lambda: paused.progress != before, 5))
watcher = threading.Thread(target=waiter, daemon=True); watcher.start()
time.sleep(0.2)
skip = adapter.Cadence(Queue(), 1, lambda: (100.0, 0.08, 0.3), adapt=True, skipped=paused._skipped)
skip.last, skip.count = 0, 40  # far behind: nothing will be drawn
adapter.time.monotonic = lambda: 10 ** 6
for _ in range(20):
    skip.put(("motion",))
watcher.join(5)
result["paused"] = {{"lead": paused.drawn_until, "feeders": len(feeders), "woken": woken}}

# 10. one frame in two is always skipped: a skip decided while older frames are still on their way to the screen
# does not move the lead; it moves as those frames are drawn
pipeline = Pipeline()
ahead = job(pipeline, 0, 0)
ahead._backlog = lambda: None
adapter.encode_jpeg = lambda rgb, width, height: b"jpeg"
ahead.emit = lambda sample, image: None
ahead.first_at = ahead.drawn_at = ahead.late_ms = None
ahead.per_frame, ahead.margin_ms, ahead.every, ahead.fps, ahead.rate = 0.08, 300, 2, 25, 16000
ahead.last_index, ahead.received, ahead.width, ahead.height = -1, 10 ** 9, 64, 64
ahead.cadence = adapter.Cadence(Queue(), 2, lambda: (None, 0.08, 0.3), adapt=True, skipped=ahead._skipped)
for _ in range(10):
    ahead.cadence.put(("motion",))
leads = [ahead.drawn_until]
for _ in range(5):
    ahead._frame(None)
    leads.append(ahead.drawn_until)
result["ahead"] = leads
print(json.dumps(result))
""", encoding="utf-8")
    result = json.loads(engine_python(script, cwd=tmp_path).strip().splitlines()[-1])
    assert result["feed"] == {"released": True, "still_feeding": False, "calls": 1, "calls_after": 0}, result
    finish = result["finish"]
    assert finish["seconds"] < 8 and finish["calls"] == 0 and finish["closed"] == 0 and finish["released"], result
    assert result["spawn"] == {"without_speech": 0, "with_speech": 1}, result
    assert result["last_chunk"] == {"released": True, "closed": 0, "finished": True}, result
    assert result["stages"] == {"released_while_running": False, "released": True,
                                "alive_at_release": [False, False]}, result
    assert result["rejected"] == {"stopped": True, "released": True}, result
    assert result["setup"] == {"failed": "synthetic setup failure", "stopped": True, "released": True,
                               "alive_at_release": [False]}, result
    assert result["paused"]["lead"] == 59 and result["paused"]["feeders"] == 1 and result["paused"]["woken"] == [True], result
    assert result["ahead"] == [-1, 1, 3, 5, 7, 9], result  # the lead follows the picture, not the motion
    assert result["widen"]["runs"] >= 2 and result["widen"]["chunks"] >= 2 and not result["widen"]["feeding"], result

@pytest.mark.parametrize("stop_at", ["none", "after_setup", "mid_push", "mid_finish", "after_finish", "frame_refused"])
def test_every_job_path_hands_the_engine_over_once_and_cleanly(tmp_path, stop_at):
    """The job state machine, walked whole on a running pipeline stand-in (stages on their own threads, bounded
    queues): admitted -> feeding -> drawing or skipping -> flushing -> handed over, and from any of those a stop
    (cancel, refused frame) -> settling -> handed over. Whatever the path: the engine is handed over exactly once,
    the next job is admitted afterwards and never before, and no picture of the first job reaches the second."""
    script = tmp_path / "machine_check.py"
    script.write_text(f"""
import importlib.util, json, queue, threading, time
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", {str(ADAPTER)!r})
adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
adapter.encode_jpeg = lambda rgb, width, height: b"\\xff\\xd8\\xff synthetic"
stop_at = {stop_at!r}

class Stages:
    def __init__(self):
        self.audio2motion = type("A", (), {{"valid_clip_len": 10, "overlap_v2": 10}})()
        self.stop_event = threading.Event()
        self.worker_exception = None
    def setup(self, *a, **k):
        self.stop_event = threading.Event()
        self.audio2motion_queue = queue.Queue(maxsize=4)
        self.warp_f3d_queue = queue.Queue(maxsize=8)
        self.thread_list = [threading.Thread(target=self._motion, daemon=True),
                            threading.Thread(target=self._draw, daemon=True)]
        for thread in self.thread_list:
            thread.start()
    def setup_Nd(self, **k):
        pass
    def _motion(self):
        while not self.stop_event.is_set():
            try:
                item = self.audio2motion_queue.get(timeout=0.05)
            except queue.Empty:
                continue
            for _ in range(2 if item is not None else 0):
                while not self.stop_event.is_set():
                    try:
                        self.warp_f3d_queue.put("motion", timeout=0.05)
                        break
                    except queue.Full:
                        continue
            if item is None:
                self.warp_f3d_queue.put(None)
                return
    def _draw(self):
        while not self.stop_event.is_set():
            try:
                item = self.warp_f3d_queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if item is None:
                return
            time.sleep(0.005)
            adapter.FrameSink()(np.zeros((8, 8, 3), dtype=np.uint8), fmt="rgb")
    def run_chunk(self, chunk, size):
        while not self.stop_event.is_set():
            try:
                self.audio2motion_queue.put(chunk, timeout=0.05)
                return
            except queue.Full:
                continue
    def close(self):
        self.audio2motion_queue.put(None)
        for thread in self.thread_list:
            thread.join()

handed = []
class Admission:
    def __init__(self): self.lock = threading.Lock()
    def acquire(self, blocking=True): return self.lock.acquire(blocking)
    def release(self): handed.append(time.perf_counter()); self.lock.release()
sdk = Stages()
adapter.RUNTIME.state, adapter.RUNTIME.sdk, adapter.RUNTIME.busy = "ready", sdk, Admission()
adapter.RUNTIME.tuning = {{"steps": 10, "size": 512, "every": 1, "adapt": 0}}
picture = __import__("pathlib").Path("synthetic-reference.png"); picture.write_bytes(b"synthetic")
setup = {{"sample_rate": 16000, "fps": 25, "width": 8, "height": 8}}
pcm = (np.sin(np.arange(16000) / 8) * 9000).astype("<i2").tobytes()
seen = {{"a": [], "b": []}}
def emit_a(sample, image):
    if stop_at == "frame_refused" and len(seen["a"]) >= 3:
        raise ValueError("refused")
    seen["a"].append((time.perf_counter(), sample))

a = adapter.Engine(setup, str(picture), emit_a)
if stop_at == "after_setup":
    a.cancel()
pushed = threading.Event()
def push_all():
    for k in range(4):
        try:
            a.push(4000 * k, 4000, pcm[8000 * k:8000 * (k + 1)], [])
        except RuntimeError:
            return
        if k == 1:
            pushed.set()
    pushed.set()
feeder = threading.Thread(target=push_all, daemon=True); feeder.start()
pushed.wait(10)
if stop_at == "mid_push":
    a.cancel()
feeder.join(10)
finisher = threading.Thread(target=lambda: (lambda: a.finish())() if not a.closed else None, daemon=True)
finisher.start()
if stop_at == "mid_finish":
    time.sleep(0.05)
    a.cancel()
finisher.join(20)
if stop_at == "after_finish":
    a.cancel()
deadline = time.perf_counter() + 20
b = None
while b is None and time.perf_counter() < deadline:
    try:
        b = adapter.Engine(setup, str(picture), lambda sample, image: seen["b"].append((time.perf_counter(), sample)))
    except adapter.EngineBusy:
        time.sleep(0.05)
created_b = time.perf_counter()
b.push(0, 8000, pcm[:16000], [])
b.finish()
time.sleep(0.3)
samples_b = [sample for _, sample in seen["b"]]
print(json.dumps({{
    "handed": len(handed), "b_admitted": b is not None,
    "handed_before_b": len(handed) >= 1 and handed[0] <= created_b,
    "a_after_b": sum(1 for at, _ in seen["a"] if at > created_b),
    "b_ordered": samples_b == sorted(set(samples_b)) and len(samples_b) > 0,
    "a_stopped": a.closed, "a_released": a.released,
}}))
""", encoding="utf-8")
    result = json.loads(engine_python(script, cwd=tmp_path).strip().splitlines()[-1])
    assert result == {"handed": 2, "b_admitted": True, "handed_before_b": True, "a_after_b": 0,
                      "b_ordered": True, "a_stopped": True, "a_released": True}, result
