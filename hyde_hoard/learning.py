"""Private learning queue for reviewed dictation and enrolled studio videos."""

from array import array
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Event, Thread
import time
from uuid import uuid4
import wave

from .admission import Admission
from .dictation import words
from .errors import DomainError
from .hoard_link.atomic import read_json, write_bytes_atomic

# First fit and amount of additional reviewed audio between subsequent fits.
GOALS = {"asr": (1800, 900), "voice": (3600, 1800), "motion": (300, 120)}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def save(path, data):
    write_bytes_atomic(path, json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), mode=0o600)


def describe(wav, text):
    with wave.open(BytesIO(wav), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (24000, 1, 2):
            return None
        pcm = array("h", audio.readframes(audio.getnframes()))
    seconds = len(pcm) / 24000
    if not 1 <= seconds <= 25 or not 1 <= len(words(text)) <= seconds * 6:
        return None
    if sum(x*x for x in pcm) / len(pcm) < 70**2 or sum(abs(x) >= 32760 for x in pcm) > len(pcm) * .01:
        return None
    return {"seconds": round(seconds, 3), "sha": hashlib.sha256(wav).hexdigest()}


def samples(studio, rows, kind):
    result, seen = [], set()
    for row in reversed(rows):
        if kind == "motion":
            sha = row.get("motion_source")
            if not sha or sha in seen or row.get("motion_excluded") or row["seconds"] < 1.5:
                continue
            seen.add(sha)
            silent = row["mode"] == "face"
            phrase = digest(" ".join(words(row["script"].casefold()))) if row.get("script") else sha
            result.append(dict(video=str(studio.path(row["id"], ".webm")), sha=sha, key=sha,
                               seconds=row["seconds"], silent=silent, phrase=phrase,
                               holdout=not silent and int(phrase[:8], 16) % 5 == 0))
            continue
        take = row.get("training")
        if not take or row.get("excluded") or row["mode"] == "face":
            continue
        if kind == "voice" and (row.get("voice_score") is None or take["seconds"] < 3):
            continue
        if take["sha"] in seen:
            continue
        seen.add(take["sha"])
        text = row["dictation"]["reference"]
        phrase = digest(" ".join(words(text.casefold())))
        # Repeated readings of the same words stay on the same side of the split.
        result.append(dict(take, wav=str(studio.path(row["id"], ".wav")), text=text, lang=row["lang"],
                           holdout=int(phrase[:8], 16) % 5 == 0, phrase=phrase,
                           key=digest(take["sha"] + row["lang"] + text)))
    return result


def plan(items, kind, last):
    first, increment = GOALS[kind]
    keys = {s["key"] for s in items}
    extra_info = {}
    if kind == "motion":
        rejected = set(last.get("rejected", []))
        items = [s for s in items if s["key"] not in rejected]
        extra_info.update(gestures=sum(s["silent"] for s in items), rejected=len(rejected))
        items = [s for s in items if not s["silent"]]
    seconds = round(sum(s["seconds"] for s in items), 3)
    held = {s["phrase"] for s in items if s["holdout"]}
    trained = {s["phrase"] for s in items if not s["holdout"]}
    previous = set(last.get("keys", []))
    extra = round(sum(s["seconds"] for s in items if s["key"] not in previous), 3)
    missing = max(0, first - seconds, (increment - extra) if previous and previous <= keys else 0)
    needed = (3, 8) if kind == "motion" else (5, 10)
    diverse = len(held) >= needed[0] and len(trained) >= needed[1]
    return dict(count=len(items), seconds=seconds, goal=math.ceil(seconds + missing), held=len(held),
                ready=not missing and diverse, diverse=diverse, **extra_info)


def environment(uuid):
    return os.environ | dict(CUDA_VISIBLE_DEVICES=uuid, CUDA_DEVICE_ORDER="PCI_BUS_ID", HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false",
        OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1",
        RAYON_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")


class Learning:
    def __init__(self, studio):
        self.studio = studio
        self.config = read_json(studio.root.parent / "learning.json", {})
        self.root = Path(self.config["root"]) if self.config else None
        self.motion = bool(self.root and self.config.get("ditto") and self.config.get("motion_python"))
        self.control = studio.root / "learning.json"
        self.paused = read_json(self.control, {}).get("paused", False)
        self.stop, self.changed = Event(), Event()
        self.thread = self.running = self.reason = None
        self.retry_at = 0.
        self.renderer = None
        if self.root:
            self.gate = Admission(self.config)
            if self.motion and studio.engine:
                self.renderer = studio.engine
                self.renderer.gate, self.renderer.wake = self.gate, self.changed
            self.root.mkdir(parents=True, exist_ok=True)
            self.index = self.root / "active.json"
            self.active = read_json(self.index, {})
            self.history = read_json(self.root / "scores.json", {})
            self.invalidate(studio.rows())

    def profile(self):
        grant = self.studio.voice._grant()
        return grant.profile_id if grant else None

    def invalidate(self, rows):
        if not self.root:
            return
        for kind in GOALS:
            keys = {s["key"] for s in samples(self.studio, rows, kind)}
            if kind == "motion":
                for track in (self.root / "tracks").glob("*.npz"):
                    if re.fullmatch("[0-9a-f]{64}", track.stem) and track.stem not in keys:
                        track.unlink(missing_ok=True)
            record = self.active.get(kind)
            if record and (not set(record["keys"]) <= keys or
                           (kind == "voice" and record["profile"] != self.profile())):
                self.publish(kind, None)
            last = self.history.get(kind)
            if kind == "motion" and last:
                # Discarded videos are not part of a trained revision. Keep their quality decisions
                # independent of the provenance of accepted videos.
                rejected = sorted(set(last.get("rejected", [])) & keys)
                if not set(last.get("keys", [])) <= keys:
                    replacement = dict(keys=self.active.get(kind, {}).get("keys", []), rejected=rejected)
                    if replacement["keys"] or rejected:
                        self.history[kind] = replacement
                    else:
                        self.history.pop(kind)
                    save(self.root / "scores.json", self.history)
                elif last.get("rejected", []) != rejected:
                    self.history[kind] = dict(last, rejected=rejected)
                    save(self.root / "scores.json", self.history)
                continue
            if last and (not set(last["keys"]) <= keys or
                         (kind == "voice" and last["profile"] != self.profile())):
                self.history.pop(kind)
                save(self.root / "scores.json", self.history)
        self.changed.set()

    def status(self, rows):
        if not self.root:
            return {"configured": False}
        result = dict(configured=True, paused=self.paused, running=self.running,
                      state="paused" if self.paused else self.reason or "collecting")
        if self.renderer:
            result["avatar"] = self.renderer.state
        for kind in GOALS:
            if kind == "motion" and not self.motion:
                continue
            last = self.history.get(kind, {})
            data = plan(samples(self.studio, rows, kind), kind, last)
            data["active"] = kind in self.active
            if kind == "motion" and data["active"]:
                data["enabled"] = self.active[kind].get("enabled", True)
            data["last"] = last.get("score")
            result[kind] = data
        return result

    def control_queue(self, paused, reset=False):
        with self.studio.lock:
            if not self.root:
                raise DomainError("studio_training", 409)
            save(self.control, {"paused": paused})
            self.paused = paused
            self.reason = None
            self.retry_at = 0.
            self.changed.set()
            if reset:
                for kind in list(self.active):
                    self.publish(kind, None)
                self.history = {}
                save(self.root / "scores.json", self.history)
            return self.status(self.studio.rows())

    def use_gestures(self, enabled):
        with self.studio.lock:
            if not self.motion or "motion" not in self.active:
                raise DomainError("studio_motion", 409)
            current = dict(self.active, motion=dict(self.active["motion"], enabled=enabled))
            save(self.index, current)
            self.active = current
            return self.status(self.studio.rows())

    def publish(self, kind, record):
        current = dict(self.active)
        old = current.pop(kind, None)
        if record:
            if kind == "motion" and old and not old.get("enabled", True):
                record = dict(record, enabled=False)
            current[kind] = record
        save(self.index, current)
        self.active = current
        if old and re.fullmatch("[a-f0-9]{32}", old["id"]):
            shutil.rmtree(self.root / old["id"], ignore_errors=True)

    def start(self):
        if self.root and not self.thread:
            self.thread = Thread(target=self.loop, name="studio-queue", daemon=True)
            self.thread.start()

    def close(self):
        self.stop.set()
        self.changed.set()
        if self.thread:
            self.thread.join(timeout=10)

    def loop(self):
        while not self.stop.is_set():
            try:
                self.changed.clear()
                interval = self.tick()
            except Exception:
                self.gate.candidate = None
                self.reason = "error"
                self.retry_at = time.monotonic() + 1800
                interval = 1800
                if self.renderer and self.renderer.reclaim():
                    interval = 30
            self.changed.wait(interval)

    def tick(self):
        engine = self.renderer
        if engine:
            if engine.state == "returning" or (engine.lent_at is not None and
                    (self.paused or time.monotonic() - engine.lent_at >= 240)):
                return self.restore()
            if engine.state == "warming":
                if engine.status()["state"] == "warming":
                    return 5
        wait = self.schedule()
        if engine and engine.lent_at is not None and self.reason != "waiting":
            return self.restore()
        return wait

    def restore(self):
        if self.stop.is_set() or not self.renderer.reclaim():
            return 2
        self.gate.candidate = None
        state = self.renderer.start(resume=True)["state"]
        return 15 if state == "returning" else 3

    def schedule(self):
        with self.studio.lock:
            if self.paused:
                return None
            if (wait := self.retry_at - time.monotonic()) > 0:
                return wait
            rows = self.studio.rows()
            for kind in GOALS:
                if kind == "motion" and not self.motion:
                    continue
                batch = samples(self.studio, rows, kind)
                if plan(batch, kind, self.history.get(kind, {}))["ready"]:
                    if kind != "voice" or self.profile():
                        break
            else:
                self.gate.candidate = None
                self.reason = None
                return None
        self.reason = "waiting"
        if shutil.disk_usage(self.root).free < 10 * 1024**3:
            self.reason = "disk"
            return 300
        current = self.gate.reserve()
        if not current:
            if self.renderer and not self.stop.is_set() and self.renderer.lend_idle():
                return 5
            return 30
        try:
            if not self.changed.is_set() and not self.stop.is_set():
                self.running, self.reason = kind, "training"
                self.run(kind, batch, current)
        finally:
            self.running, self.reason = None, None
            self.gate.release(current)
        return 2

    def run(self, kind, batch, current):
        revision = uuid4().hex
        folder = self.root / ("job-" + revision)
        folder.mkdir(mode=0o700)
        try:
            keys = ("ditto",) if kind == "motion" else ("whisper", "baseline", "qwen")
            job = {key: self.config[key] for key in keys}
            job.update(kind=kind, uuid=current[0], samples=batch)
            if kind == "motion":
                last = self.history.get(kind, {})
                rejected = set(last.get("rejected", []))
                job.update(samples=[item for item in batch if item["key"] not in rejected],
                           previous_keys=last.get("keys", []), goals=GOALS[kind])
            if kind == "voice":
                job["profile"] = self.profile()
                job["reference"] = str(Path(self.config["profiles"]) / job["profile"] / "reference.wav")
            if old := self.active.get(kind):
                path = self.root / old["id"]
                if kind == "motion":
                    path = path / "motion.json"
                elif kind == "voice":
                    path = path / "speaker.json"
                job["previous"] = str(path)
            save(folder / "job.json", job)
            if not self.execute(folder, current):
                return
            with self.studio.lock:
                if self.changed.is_set() or self.stop.is_set() or self.paused:
                    return
                if kind == "voice" and job["profile"] != self.profile():
                    return
                now = samples(self.studio, self.studio.rows(), kind)
                if now != batch:
                    return
                self.finish(job, folder, revision)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def execute(self, folder, current):
        alive = folder / "alive"
        alive.touch()
        if read_json(folder / "job.json", {}).get("kind") == "motion":
            python, worker = self.config["motion_python"], str(Path(__file__).with_name("motion_worker.py"))
        else:
            python, worker = self.config["python"], self.config["worker"]
        args = [python, "-I", "-B", worker, str(folder)]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "IDLE_PRIORITY_CLASS", 0)
        start = renewed = time.monotonic()
        child = subprocess.Popen(args, cwd=folder, env=environment(current[0]), creationflags=flags,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while child.poll() is None:
                if self.changed.wait(4) or self.stop.is_set() or not self.gate.available(current):
                    return False
                now = time.monotonic()
                if now - start > 7200:
                    raise TimeoutError
                if now - renewed > 35:
                    if not self.gate.renew(current):
                        return False
                    renewed = now
                alive.touch()
            if child.returncode:
                raise RuntimeError("training")
            return True
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=6)

    def finish(self, job, folder, revision):
        result = read_json(folder / "result.json")
        kind = job["kind"]
        record = dict(keys=[s["key"] for s in job["samples"]], profile=job.get("profile"))
        if kind == "motion":
            tracks = self.root / "tracks"
            tracks.mkdir(mode=0o700, exist_ok=True)
            for path in (folder / "tracks").glob("*.npz"):
                if path.stem in record["keys"] and re.fullmatch("[0-9a-f]{64}", path.stem):
                    path.replace(tracks / path.name)
            last = self.history.get(kind, {})
            rejected = set(result["rejected"]) | set(last.get("rejected", []))
            accepted = [item for item in job["samples"] if item["key"] not in rejected]
            record.update(keys=[s["key"] for s in accepted], rejected=sorted(rejected))
            if result.get("insufficient") or not plan(accepted, kind, last)["ready"]:
                self.history[kind] = dict(last, rejected=sorted(rejected))
                save(self.root / "scores.json", self.history)
                return
        before, after = float(result["before"]), float(result["after"])
        if not all(math.isfinite(x) and x >= 0 for x in (before, after)):
            raise ValueError("metric")
        score = dict(before=round(before, 6), after=round(after, 6), improved=after + 1e-5 < before,
                     tested=sum(s["holdout"] for s in job["samples"]))
        if kind == "motion":
            score.update(tested=result["tested"], trained=result["trained"],
                         improved=after + 1e-5 < .99 * before)
        if score["improved"]:
            target = self.root / revision
            if kind == "asr":
                model = folder / "model"
                if not all((model / name).is_file() for name in
                           ("model.bin", "config.json", "tokenizer.json", "preprocessor_config.json")):
                    raise ValueError("model")
                model.rename(target)
            else:
                target.mkdir(mode=0o700)
                name = "motion.json" if kind == "motion" else "speaker.json"
                save(target / name, read_json(folder / name))
            self.publish(kind, dict(record, id=revision))
        self.history[kind] = dict(record, score=score)
        save(self.root / "scores.json", self.history)
