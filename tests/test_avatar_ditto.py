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


def start(tmp_path, root, reference):
    engine = AvatarEngine(tmp_path / "worker", ENGINE_PYTHON, str(ADAPTER), reference=str(reference),
                          engine_root=str(root), startup_timeout=120)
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
                client.post(f"/avatar/jobs/{job_id}/input-end", json={}).raise_for_status()
                events = frames(client, job_id)
                assert events[0]["format"] == "jpeg" and events[-1]["state"] == "complete"
                pictures = events[1:-1]
                assert [item["sample"] for item in pictures] == [960 * k for k in range(50)]
                image = base64.b64decode(pictures[7]["data_base64"])
                assert image.startswith(b"\xff\xd8\xff") and len(image) <= 24 * 1024
                assert jpeg_size(image) == (320, 240)
        done = probe(root)
        # 12 silent chunks of context come first, then the audio.
        assert done["chunks"] == 23 and done["frames"] == 55 and done["online"] is True and done["n_d"] == -1
        assert done["blend_ok"] is True and done["registrations"] == 1
        assert not list((tmp_path / "worker").glob("*.mp4"))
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
    script = tmp_path / "jpeg_check.py"
    script.write_text(f"""
import importlib.util, json, cv2, numpy as np
spec = importlib.util.spec_from_file_location("adapter", {str(ADAPTER)!r})
adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
noise = np.random.default_rng(7).integers(0, 256, (1024, 1024, 3), dtype=np.uint8)
smooth = np.tile(np.linspace(0, 255, 1024, dtype=np.uint8)[None, :, None], (1024, 1, 3))
# black and white pixels: at 96 x 640 this does not fit even at quality 25 (about 25 KB)
binary = np.repeat(255 * np.random.default_rng(17).integers(0, 2, (640, 640, 1), dtype=np.uint8), 3, axis=2)
result = {{}}
# the corners of the sizes the worker accepts (width 96..640, height 64..640) and two in between
for width, height in ((512, 512), (96, 640), (100, 640), (640, 64), (96, 64), (640, 640)):
    for name, image in (("noise", noise), ("smooth", smooth), ("binary", binary)):
        data = adapter.encode_jpeg(image, width, height)
        decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
        result[f"{{name}} {{width}}x{{height}}"] = [len(data) if data else None,
                                                  list(decoded.shape[:2]) if decoded is not None else None]
print(json.dumps(result))
""", encoding="utf-8")
    result = json.loads(engine_python(script, cwd=tmp_path).strip().splitlines()[-1])
    for key, (size, shape) in result.items():
        width, height = map(int, key.split()[1].split("x"))
        assert size is not None and size <= 24 * 1024 and shape is not None, key  # no size drops a frame
        assert abs(shape[1] / shape[0] - width / height) <= 0.02 * width / height + 1 / shape[0], key  # aspect kept
    assert result["smooth 512x512"][1] == [512, 512]  # a picture that fits keeps the requested size
    assert result["binary 96x640"][1][1] < 96  # it used to be dropped; now it only arrives smaller
