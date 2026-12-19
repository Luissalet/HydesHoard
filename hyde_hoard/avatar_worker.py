"""Standalone avatar worker that Hyde starts with an engine's own interpreter.

Only the standard library is used, so the worker runs inside any engine
environment without Hyde's dependencies. Offsets and frame positions count
source PCM samples.
"""

import argparse
from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import re
from struct import pack
import sys
import threading
import traceback
from time import monotonic
from zlib import compress, crc32

MAX_JOBS = 4
MAX_TRACKED_IDS = 1024
MAX_CHUNKS = 4096
MAX_CHUNK_SAMPLES = 65_536
MAX_SECONDS = 120  # a long spoken reply; frames are kept in memory (at most about 75 MB at 25 fps)
MAX_FRAME_BYTES = 24 * 1024
MAX_IDLE_FRAMES = 150
JPEG_MIN_SIDE = 128
JPEG_MAX_RATIO = 3
MAX_BODY = 256 * 1024
JOB_TTL = 120
STREAM_IDLE = 15
# While the cadence skips frames the engine still moves on: the stream says so every STREAM_KEEPALIVE seconds with a
# "progress" line (the page and Hyde's relay ignore it, and the relay's read timeout is shorter than STREAM_IDLE),
# and only STREAM_IDLE seconds without a frame or any engine progress end it.
STREAM_KEEPALIVE = 5
STREAM_WRITE_TIMEOUT = 15
SIGNATURES = {"png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff"}
_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_JOB = re.compile(r"[0-9a-f]{32}")
_ROUTE = re.compile(r"/api/avatar/jobs/([0-9a-f]{32})(/chunks|/input-end|/frames)?")
_OPEN = ("open", "finishing")


class Failure(Exception):
    def __init__(self, code: str, status: int, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message


def line(event: dict) -> bytes:
    return (json.dumps(event, separators=(",", ":")) + "\n").encode("utf-8")


def _integer(data: dict, key: str, low: int, high: int, default=None) -> int:
    value = data.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise Failure("invalid_" + key, 422)
    return value


def parse_start(data) -> dict:
    allowed = {"job_id", "avatar_id", "playback_id", "sample_rate", "fps", "width", "height", "comparison"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise Failure("invalid_setup", 422)
    job_id = data.get("job_id")
    if "comparison" in data and data["comparison"] not in ("base", "personal"):
        raise Failure("invalid_setup", 422)
    if job_id is not None and (not isinstance(job_id, str) or not _JOB.fullmatch(job_id)):
        raise Failure("invalid_job_id", 422)
    for key in ("avatar_id", "playback_id"):
        if not isinstance(data.get(key), str) or not _ID.fullmatch(data[key]):
            raise Failure("invalid_" + key, 422)
    return {
        "job_id": job_id, "avatar_id": data["avatar_id"], "playback_id": data["playback_id"],
        **({"comparison": data["comparison"]} if "comparison" in data else {}),
        "sample_rate": _integer(data, "sample_rate", 8000, 96000),
        "fps": _integer(data, "fps", 1, 25, 25),
        "width": _integer(data, "width", 96, 640, 320),
        "height": _integer(data, "height", 64, 640, 320),
    }


def check_jpeg_size(setup: dict) -> None:
    """JPEG engines keep every frame under the size limit only for reasonable shapes: refuse the rest up front."""
    width, height = setup["width"], setup["height"]
    if min(width, height) < JPEG_MIN_SIDE or max(width, height) > JPEG_MAX_RATIO * min(width, height):
        raise Failure("unsupported_frame_size", 422,
                      f"This engine sends JPEG frames: both sides must be at least {JPEG_MIN_SIDE} px and the "
                      f"aspect within 1:{JPEG_MAX_RATIO}. Requested {width}x{height}.")


def parse_chunk(data) -> tuple[dict, bytes]:
    if not isinstance(data, dict) or set(data) - {"sequence", "offset_samples", "samples", "data_base64", "marks"}:
        raise Failure("invalid_chunk", 422)
    chunk = {
        "sequence": _integer(data, "sequence", 0, MAX_CHUNKS),
        "offset_samples": _integer(data, "offset_samples", 0, 96000 * MAX_SECONDS),
        "samples": _integer(data, "samples", 1, MAX_CHUNK_SAMPLES),
    }
    marks = data.get("marks", [])
    if not isinstance(marks, list) or len(marks) > 128:
        raise Failure("invalid_marks", 422)
    end = chunk["offset_samples"] + chunk["samples"]
    for mark in marks:
        if (not isinstance(mark, dict) or set(mark) != {"sample", "label"} or type(mark["sample"]) is not int
                or not chunk["offset_samples"] <= mark["sample"] < end
                or not isinstance(mark["label"], str) or not 1 <= len(mark["label"]) <= 32):
            raise Failure("invalid_pcm_or_marks", 422)
    chunk["marks"] = marks
    encoded = data.get("data_base64")
    if not isinstance(encoded, str) or len(encoded) > 4 * ((2 * MAX_CHUNK_SAMPLES + 2) // 3):
        raise Failure("invalid_pcm", 422)
    try:
        pcm = b64decode(encoded, validate=True)
    except (Base64Error, ValueError):
        raise Failure("invalid_pcm", 422) from None
    if len(pcm) != chunk["samples"] * 2:
        raise Failure("invalid_pcm_or_marks", 422)
    return chunk, pcm


# Synthetic engine: numbered frames prove transport, timing and cancellation.

_DIGITS = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")
_SEGMENTS = {"a": (1, 0, 5, 1), "b": (6, 1, 1, 4), "c": (6, 6, 1, 4), "d": (1, 10, 5, 1),
             "e": (0, 6, 1, 4), "f": (0, 1, 1, 4), "g": (1, 5, 5, 1)}


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return pack(">I", len(payload)) + kind + payload + pack(">I", crc32(kind + payload))


def numbered_png(width: int, height: int, index: int) -> bytes:
    stride = width + 1
    image = bytearray((b"\0" + b"\x20" * width) * height)
    number = str(index)
    scale = max(1, min(width // (len(number) * 11), height // 16))
    y_origin = max(0, (height - scale * 11) // 2)
    x_origin = max(0, (width - scale * (len(number) * 9 - 2)) // 2)
    for position, digit in enumerate(number):
        for segment in _DIGITS[int(digit)]:
            x, y, dx, dy = _SEGMENTS[segment]
            x_start = x_origin + (position * 9 + x) * scale
            for row in range(y_origin + y * scale, min(height, y_origin + (y + dy) * scale)):
                start = row * stride + 1 + x_start
                image[start:start + dx * scale] = b"\xe0" * (dx * scale)
    header = pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header)
            + _png_chunk(b"IDAT", compress(image)) + _png_chunk(b"IEND", b""))


class NumberedFrames:
    """Emit one numbered frame per video period of received audio."""

    FORMAT = "png"

    def __init__(self, setup: dict, reference, emit):
        self.setup = setup
        self.emit = emit
        self.number = 0

    def push(self, offset: int, samples: int, pcm: bytes, marks: list) -> None:
        end = offset + samples
        while (sample := self.number * self.setup["sample_rate"] // self.setup["fps"]) < end:
            self.emit(sample, numbered_png(self.setup["width"], self.setup["height"], self.number))
            self.number += 1

    def finish(self) -> None:
        pass

    def cancel(self) -> None:
        pass


def load_engine(spec: str):
    """Return the engine class: ``numbered`` or a Python file that defines ``Engine``.

    An engine is built as ``Engine(setup, reference, emit)`` and receives
    ``push(offset, samples, pcm, marks)``, ``finish()`` and ``cancel()``. It
    calls ``emit(sample, image)`` from any thread; ``finish`` returns only
    after its last frame was emitted.
    """
    if spec == "numbered":
        return NumberedFrames
    path = Path(spec).resolve(strict=True)
    loader = importlib.util.spec_from_file_location("hyde_avatar_engine", path)
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    engine = module.Engine
    if getattr(engine, "FORMAT", None) not in SIGNATURES:
        raise ValueError("The engine must declare FORMAT as png or jpeg.")
    return engine


class Job:
    def __init__(self, setup: dict, engine_class, reference):
        self.setup = setup
        self.format = engine_class.FORMAT
        self.cond = threading.Condition()
        self.input_lock = threading.Lock()
        self.chunks: list[bytes] = []
        self.frames: list[bytes] = []
        self.next_sample = 0
        self.last_frame = -1
        self.state = "open"
        self.touched = monotonic()
        self.streaming = False
        self.engine_stopped = False  # every end other than a finished reply stops the engine, exactly once
        self.engine = engine_class(setup, reference, self.emit)

    def wake(self) -> None:
        self.touched = monotonic()
        self.cond.notify_all()

    def emit(self, sample: int, image: bytes) -> None:
        with self.cond:
            if self.state not in _OPEN:
                return
            signature = SIGNATURES[self.format]
            if not (type(sample) is not int or not self.last_frame < sample < self.next_sample
                    or not isinstance(image, (bytes, bytearray)) or not 0 < len(image) <= MAX_FRAME_BYTES
                    or bytes(image[:len(signature)]) != signature
                    or len(self.frames) >= self.setup["fps"] * MAX_SECONDS):
                self.frames.append(line({
                    "type": "frame", "playback_id": self.setup["playback_id"], "sequence": len(self.frames),
                    "sample": sample, "data_base64": b64encode(bytes(image)).decode("ascii"),
                }))
                self.last_frame = sample
                self.wake()
                return
            self._close("error")
        self._stop_engine()
        raise ValueError("Invalid engine frame")

    def _close(self, state: str) -> None:
        self.state = state
        self.frames.clear()
        self.wake()

    def cancel(self, state: str = "cancelled") -> None:
        with self.cond:
            if self.state in ("open", "finishing", "complete"):
                self._close(state)
        self._stop_engine()  # also after an error the job reached on its own

    def _stop_engine(self) -> None:
        """Tell the engine to stop and give its card back; called outside ``cond``, at most once per job."""
        with self.cond:
            if self.engine_stopped:
                return
            self.engine_stopped = True
        try:
            self.engine.cancel()
        except Exception:
            traceback.print_exc()  # the job is closed either way; the cause stays in the worker log

    def receipt(self, *, duplicate: bool) -> dict:
        return {"duplicate": duplicate, "next_sequence": len(self.chunks), "next_offset_samples": self.next_sample}

    def push(self, chunk: dict, pcm: bytes) -> dict:
        end = chunk["offset_samples"] + chunk["samples"]
        digest = sha256(json.dumps(chunk, sort_keys=True).encode() + b"\0" + pcm).digest()
        with self.input_lock:
            with self.cond:
                if self.state in ("cancelled", "error"):
                    raise Failure("job_closed", 409)
                if chunk["sequence"] < len(self.chunks):
                    if digest != self.chunks[chunk["sequence"]]:
                        raise Failure("chunk_conflict", 409)
                    return self.receipt(duplicate=True)
                if self.state != "open":
                    raise Failure("job_closed", 409)
                if chunk["sequence"] != len(self.chunks) or chunk["offset_samples"] != self.next_sample:
                    raise Failure("chunk_gap", 409)
                if end > self.setup["sample_rate"] * MAX_SECONDS or len(self.chunks) >= MAX_CHUNKS:
                    raise Failure("input_limit", 413)
                self.chunks.append(digest)
                self.next_sample = end
            try:
                self.engine.push(chunk["offset_samples"], chunk["samples"], pcm, chunk["marks"])
            except Exception:
                traceback.print_exc()
                self.cancel("error")
                raise Failure("engine_failed", 502) from None
            with self.cond:
                if self.state != "open":
                    raise Failure("job_closed", 409)
                self.wake()
                return self.receipt(duplicate=False)

    def finish(self) -> dict:
        with self.input_lock:
            with self.cond:
                if self.state == "complete":
                    return {"state": self.state}
                if self.state != "open":
                    raise Failure("job_closed", 409)
                self.state = "finishing"
            try:
                self.engine.finish()
            except Exception:
                traceback.print_exc()
                self.cancel("error")
                raise Failure("engine_failed", 502) from None
            with self.cond:
                if self.state != "finishing":
                    raise Failure("job_closed", 409)
                self.state = "complete"
                self.wake()
                return {"state": self.state}

    def _engine_progress(self):
        """Motion frames the engine has drawn or skipped so far (None for an engine that does not count them)."""
        progress = getattr(self.engine, "progress", None)
        return progress if type(progress) is int else None

    def stream(self, write, *, start_response=None) -> None:
        cursor = 0
        playback_id = self.setup["playback_id"]
        with self.cond:
            if self.streaming:
                raise Failure("stream_in_use", 409)
            self.streaming = True
        try:
            if start_response is not None:
                start_response()
            write(line({"type": "start", "playback_id": playback_id, "format": self.format,
                        "sample_rate": self.setup["sample_rate"], "fps": self.setup["fps"]}))
            last_progress, idle_since = self._engine_progress(), monotonic()
            while True:
                expired = keepalive = False
                with self.cond:
                    if cursor >= len(self.frames) and self.state in _OPEN:
                        self.cond.wait(min(STREAM_KEEPALIVE, STREAM_IDLE))
                        if cursor >= len(self.frames) and self.state in _OPEN:
                            progress = self._engine_progress()
                            if progress is not None and progress != last_progress:
                                last_progress, idle_since, keepalive = progress, monotonic(), True
                            elif monotonic() - idle_since >= STREAM_IDLE:
                                self._close("error")
                                expired = True
                    packet = self.frames[cursor] if cursor < len(self.frames) else None
                    state = self.state
                if expired:
                    self._stop_engine()  # no frame and no progress for too long: the engine stops and frees the card
                if keepalive:
                    write(line({"type": "progress", "playback_id": playback_id}))
                if packet is not None:
                    cursor += 1
                    idle_since = monotonic()
                    write(packet)
                elif state not in _OPEN:
                    write(line({"type": "end", "playback_id": playback_id, "state": state}))
                    return
        finally:
            with self.cond:
                still_open = self.state in _OPEN
                if still_open:
                    self._close("cancelled")
                self.streaming = False
            if still_open:
                self._stop_engine()


class Worker:
    def __init__(self, token: str, engine_class, reference=None):
        if not token or not token.isascii():
            raise ValueError("An ASCII token is required.")
        self.token = token
        self.engine_class = engine_class
        self.reference = reference
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}
        self.retired: dict[str, tuple[float, dict | None, str]] = {}

    def authorized(self, header: str) -> bool:
        return header.isascii() and compare_digest(header, "Bearer " + self.token)

    def prune(self, now: float) -> None:
        for job_id, job in tuple(self.jobs.items()):
            if job.touched < now - JOB_TTL and not job.streaming:
                job.cancel()
                del self.jobs[job_id]
        for job_id, (expires, _setup, _state) in tuple(self.retired.items()):
            if expires <= now:
                del self.retired[job_id]

    def reserve(self) -> None:
        if len(self.jobs) + len(self.retired) >= MAX_TRACKED_IDS:
            raise Failure("identity_capacity", 429)

    def busy(self) -> bool:
        with self.lock:
            now = monotonic()
            return any(job.streaming or (job.state in _OPEN and job.touched >= now - JOB_TTL)
                       for job in self.jobs.values())

    def engine_state(self) -> dict:
        """``ready`` unless the engine reports otherwise (``warming`` while it loads, ``failed``)."""
        report = getattr(self.engine_class, "status", None)
        if report is None:
            return {"state": "ready"}
        try:
            state = report()
        except Exception:
            return {"state": "failed", "detail": "status_unavailable"}
        if not isinstance(state, dict) or state.get("state") not in ("stopped", "warming", "ready", "failed"):
            return {"state": "failed", "detail": "invalid_status"}
        result = {key: value for key, value in state.items()
                  if key in ("state", "detail", "warm_seconds") and isinstance(value, (str, int, float))}
        tuning = state.get("tuning")
        if isinstance(tuning, dict):  # the engine's speed settings, shown to the owner as they are in use
            result["tuning"] = {key: value for key, value in tuning.items()
                                if key in ("steps", "size", "every", "adapt") and type(value) is int}
        return result

    def idle(self) -> dict:
        """The engine's resting loop, checked like any frame; 404 when the engine has none."""
        report = getattr(self.engine_class, "idle", None)
        try:
            loop = report() if report is not None else None
        except Exception:
            loop = None
        if not isinstance(loop, dict) or loop.get("format") != self.engine_class.FORMAT:
            raise Failure("idle_unavailable", 404)
        frames, frame_ms = loop.get("frames"), loop.get("frame_ms")
        if (type(frame_ms) is not int or not 40 <= frame_ms <= 200 or not isinstance(frames, list)
                or not 1 <= len(frames) <= MAX_IDLE_FRAMES):
            raise Failure("idle_unavailable", 404)
        encoded, signature = [], SIGNATURES[self.engine_class.FORMAT]
        for image in frames:
            if (not isinstance(image, (bytes, bytearray)) or not 0 < len(image) <= MAX_FRAME_BYTES
                    or bytes(image[:len(signature)]) != signature):
                raise Failure("idle_unavailable", 404)
            encoded.append(b64encode(bytes(image)).decode("ascii"))
        return {"format": loop["format"], "frame_ms": frame_ms, "frames": encoded}

    def create(self, data) -> dict:
        setup = parse_start(data)
        if self.engine_class.FORMAT == "jpeg":
            check_jpeg_size(setup)
        if setup["avatar_id"] != "demo":
            raise Failure("avatar_missing", 404)
        engine_state = self.engine_state()["state"]
        if engine_state != "ready":
            raise Failure("engine_failed" if engine_state == "failed" else "engine_warming", 503)
        with self.lock:
            now = monotonic()
            self.prune(now)
            job_id = setup["job_id"] or os.urandom(16).hex()
            job = self.jobs.get(job_id)
            if job is not None:
                if job.setup != setup:
                    raise Failure("job_conflict", 409)
                return {"job_id": job_id, "state": job.state}
            if job_id in self.retired:
                # A cancellation may arrive before its create request: keep the mark, never start the engine.
                expires, previous, state = self.retired[job_id]
                if previous is not None and previous != setup:
                    raise Failure("job_conflict", 409)
                self.retired[job_id] = (expires, previous or setup, state)
                return {"job_id": job_id, "state": state}
            self.reserve()
            if len(self.jobs) >= MAX_JOBS:
                done = next((key for key, item in self.jobs.items()
                             if item.state not in _OPEN and not item.streaming), None)
                if done is None:
                    raise Failure("capacity", 429)
                previous = self.jobs.pop(done)
                if previous.setup["job_id"] is not None:
                    self.retired[done] = (now + JOB_TTL, previous.setup, previous.state)
            try:
                job = Job(setup, self.engine_class, self.reference)
            except Exception as error:
                if getattr(error, "avatar_code", None) == "engine_busy":
                    raise Failure("engine_busy", 409) from None  # expected: one job at a time
                traceback.print_exc()  # the worker log keeps the cause; the client gets a stable code
                raise Failure("engine_failed", 502) from None
            self.jobs[job_id] = job
            return {"job_id": job_id, "state": job.state}

    def get(self, job_id: str) -> Job:
        with self.lock:
            if job_id not in self.jobs:
                raise Failure("job_missing", 404)
            return self.jobs[job_id]

    def cancel(self, job_id: str) -> dict:
        with self.lock:
            now = monotonic()
            self.prune(now)
            job = self.jobs.get(job_id)
            if job is None:
                retired = self.retired.get(job_id)
                if retired is None:
                    self.reserve()
                if retired is None or retired[2] != "cancelled":
                    self.retired[job_id] = (now + JOB_TTL, retired[1] if retired else None, "cancelled")
                return {"state": "cancelled"}
        job.cancel()
        return {"state": job.state}


def make_handler(worker: Worker, engine_name: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "HydeAvatarWorker"
        sys_version = ""

        def log_message(self, *args) -> None:
            pass

        def reply(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def body(self):
            length = self.headers.get("Content-Length", "0")
            if not length.isdigit() or int(length) > MAX_BODY:
                raise Failure("body_too_large", 413)
            raw = self.rfile.read(int(length)) if int(length) else b"{}"
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise Failure("invalid_json", 422) from None

        def frames(self, job: Job) -> None:
            def start_response() -> None:
                self.connection.settimeout(STREAM_WRITE_TIMEOUT)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()

            def write(data: bytes) -> None:
                self.wfile.write(data)
                self.wfile.flush()

            try:
                job.stream(write, start_response=start_response)
            except OSError:
                pass

        def route(self, method: str) -> None:
            path = self.path.split("?", 1)[0]
            if not worker.authorized(self.headers.get("Authorization", "")):
                raise Failure("unauthorized", 401)
            if method == "POST" and path == "/api/shutdown":
                self.reply(200, {"state": "stopping"})
                return self.server.shutdown()
            if method == "GET" and path == "/api/health":
                return self.reply(200, {"service": "hyde-avatar-worker", "engine": engine_name,
                                        "busy": worker.busy(),
                                        "format": worker.engine_class.FORMAT,
                                        "engine_state": worker.engine_state()})
            if method == "GET" and path == "/api/avatar/idle":
                return self.reply(200, worker.idle())
            if method == "POST" and path == "/api/avatar/jobs":
                return self.reply(201, worker.create(self.body()))
            match = _ROUTE.fullmatch(path)
            if match is None:
                raise Failure("not_found", 404)
            job_id, action = match.groups()
            if method == "DELETE" and action is None:
                return self.reply(200, worker.cancel(job_id))
            if method == "POST" and action == "/chunks":
                chunk, pcm = parse_chunk(self.body())
                return self.reply(200, worker.get(job_id).push(chunk, pcm))
            if method == "POST" and action == "/input-end":
                self.body()
                return self.reply(200, worker.get(job_id).finish())
            if method == "GET" and action == "/frames":
                return self.frames(worker.get(job_id))
            raise Failure("not_found", 404)

        def handle_method(self, method: str) -> None:
            try:
                self.route(method)
            except Failure as failure:
                reply = {"detail": failure.code}
                if failure.message:
                    reply["message"] = failure.message
                self.reply(failure.status, reply)

        def do_GET(self):
            self.handle_method("GET")

        def do_POST(self):
            self.handle_method("POST")

        def do_DELETE(self):
            self.handle_method("DELETE")

    return Handler


def _watch_parent(pid: int) -> None:
    """Exit with Hyde, so an engine never keeps GPU memory after its owner is gone."""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            os._exit(3)
        kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        os._exit(0)
    import time

    while os.getppid() == pid:
        time.sleep(1)
    os._exit(0)


def limit_cpu() -> None:
    """Keep the Windows interpreter launched by the venv redirector within the selected CPU budget."""
    limit = os.environ.get("AVATAR_CPU_LIMIT", "")
    if os.name != "nt" or not limit.isdecimal() or not 1 <= int(limit) <= 64:
        return
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    process = ctypes.c_void_p(-1)
    mask, system = ctypes.c_size_t(), ctypes.c_size_t()
    kernel.SetPriorityClass(process, 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
    if kernel.GetProcessAffinityMask(process, ctypes.byref(mask), ctypes.byref(system)):
        bits = [1 << i for i in range(mask.value.bit_length()) if mask.value & (1 << i)]
        if len(bits) > int(limit):
            kernel.SetProcessAffinityMask(process, ctypes.c_size_t(sum(bits[-int(limit):])))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Local avatar frame worker for Hyde.")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--engine", default="numbered")
    parser.add_argument("--reference", default=None)
    parser.add_argument("--parent-pid", type=int, default=None)
    args = parser.parse_args(argv)
    limit_cpu()
    token = args.token_file.read_text(encoding="utf-8-sig").strip()
    engine_class = load_engine(args.engine)
    if args.parent_pid:
        threading.Thread(target=_watch_parent, args=(args.parent_pid,), daemon=True).start()
        # A Windows venv can interpose a launcher. The Hub reservation follows that exact PID.
        if os.name == "nt" and os.getppid() != args.parent_pid:
            threading.Thread(target=_watch_parent, args=(os.getppid(),), daemon=True).start()
    worker = Worker(token, engine_class, args.reference)
    warmup = getattr(engine_class, "warmup", None)
    if warmup is not None:
        # Load models in the background: health answers at once and reports ``warming`` until ready.
        threading.Thread(target=warmup, args=(args.reference,), name="avatar-warmup", daemon=True).start()
    name = "numbered" if args.engine == "numbered" else Path(args.engine).stem
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(worker, name))
    server.daemon_threads = True
    print("AVATAR_WORKER_READY", args.port, flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
