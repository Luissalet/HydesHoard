"""Talking-head engine for the avatar worker, built on the Ditto online pipeline.

This file runs inside the engine's own environment (``AVATAR_ENGINE_ROOT`` holds ``code`` and
``checkpoints``), never inside Hyde. It is loaded by ``avatar_worker.py --engine <this file>``.

Safety rules kept here, whatever the engine code does:
- torch is imported before ONNX Runtime, so ONNX Runtime finds the CUDA and cuDNN libraries;
- ``torch.load`` always runs with ``weights_only=True``;
- the configuration pickle is opened with an unpickler that only admits numpy arrays;
- outbound connections are refused (only loopback is allowed, for the worker itself);
- the compiled blend extension is replaced by an equivalent numpy blend;
- frames never touch the disk: the video writer is replaced by an in-memory sink.
"""

import importlib.util
import os
from pathlib import Path
import pickle
import socket
import sys
import random
from contextlib import ExitStack
import threading
import time
import types
import collections
from queue import Empty as QueueEmpty

DITTO_RATE = 16_000
DITTO_FPS = 25
LEAD = 3 * 640          # silent context the pipeline expects before the first chunk
HOP = 5 * 640           # new audio per chunk
WINDOW = 10 * 640 + 80  # samples per chunk (6 480)
MAX_JPEG = 24 * 1024
IDLE_SIDE = 512        # resting loop: square frames, shown while the avatar is not speaking
IDLE_SECONDS = 6
IDLE_SETTLE_FRAMES = 10  # skip the first 400 ms of generated motion
# Speech is turned into features only this far ahead of the frames already drawn. The voice arrives about four
# times faster than it plays; processing all of it at once held the shared card while the first frames waited
# (measured: first frame about 0.9 s later). Keeping a steady lead spreads that work along the reply.
AHEAD_SECONDS = 3.6
FEED_WAIT = 15
# A frame is drawn only if it can be ready CADENCE_MARGIN_MS before the moment it will be shown; the page starts
# the voice PLAYBACK_LEAD_MS after the first frame (Hyde's VIDEO_LEAD_MS). Never more than MAX_STEP motion frames
# (160 ms) without a picture: the page keeps each frame up a little longer (HOLD_SECONDS in static/avatar.js).
PLAYBACK_LEAD_MS = 800
CADENCE_MARGIN_MS = 300  # starting margin; it grows when a frame comes close and shrinks slowly when all is early
CADENCE_MARGIN_MAX_MS = 1500
MAX_STEP = 4
LATE_LIMIT_MS = 150  # the most a drawn frame may trail its voice
CFG_NAME = ("ditto_cfg", "v0.4_hubert_cfg_pytorch.pkl")
WEIGHTS_DIR = "ditto_pytorch"
# The pipeline's queues, first to last: a stopped stage may be stuck putting into one of them.
PIPELINE_QUEUES = ("audio2motion_queue", "motion_stitch_queue", "warp_f3d_queue", "decode_f3d_queue",
                   "putback_queue", "writer_queue")
SETTLE_NOTICE_SECONDS = 60
# Speed settings (environment of the engine process, set by Hyde from HYDE_AVATAR_STEPS / _SIZE / _EVERY).
# Measured on one 16 GB card at 512 px: 50 diffusion steps draw about 9 frames per second, 10 steps about 11;
# drawing one frame in two (motion still computed at 25 per second) is what keeps up with the voice.
TUNING = {"steps": (10, 1, 50), "size": (512, 256, 1920), "every": (2, 1, 3), "adapt": (1, 0, 1)}
# adapt=1: draw fewer frames when they would be late (the default); adapt=0: always one in ``every``.
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_PICKLE_GLOBALS = {
    ("numpy._core.multiarray", "_reconstruct"),
    ("numpy.core.multiarray", "_reconstruct"),
    ("numpy", "ndarray"),
    ("numpy", "dtype"),
}


class RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in _PICKLE_GLOBALS:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"Global not allowed in the engine configuration: {module}.{name}")


def load_config(path):
    with open(path, "rb") as handle:
        return RestrictedUnpickler(handle).load()


def block_network() -> None:
    """Refuse every outbound connection except loopback, in this process only."""
    if getattr(socket.socket.connect, "_avatar_guard", False):
        return
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex

    def allowed(address) -> bool:
        return isinstance(address, tuple) and str(address[0]) in _LOOPBACK

    def guarded_connect(self, address):
        if not allowed(address):
            raise OSError("Network access is disabled for the avatar engine.")
        return connect(self, address)

    def guarded_connect_ex(self, address):
        if not allowed(address):
            raise OSError("Network access is disabled for the avatar engine.")
        return connect_ex(self, address)

    guarded_connect._avatar_guard = True
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    os.environ.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})


def force_weights_only(torch) -> None:
    original = torch.load
    if getattr(original, "_avatar_guard", False):
        return

    def load(*args, **kwargs):
        if kwargs.get("weights_only") is False:
            raise RuntimeError("Loading full pickles is disabled for the avatar engine.")
        kwargs["weights_only"] = True
        return original(*args, **kwargs)

    load._avatar_guard = True
    torch.load = load


def blend_images(mask_warped, frame_warped, frame_rgb, result) -> None:
    """Same arithmetic as the engine's compiled blend: mix, clip to 0..255, truncate to uint8."""
    import numpy as np

    mask = mask_warped.astype(np.float32)[..., None]
    mixed = mask * frame_warped.astype(np.float32) + (1.0 - mask) * frame_rgb.astype(np.float32)
    np.clip(mixed, 0, 255, out=mixed)
    result[...] = mixed.astype(np.uint8)


class FrameSink:
    """Stands in for the engine's video writer: frames go to the current job, never to a file."""

    target = None

    def __init__(self, *_args, **_kwargs):
        pass

    def __call__(self, image, fmt="bgr"):
        target = FrameSink.target
        if target is not None:
            target(image if fmt == "rgb" else image[..., ::-1])

    def close(self):
        pass


class Resampler:
    """Streaming conversion of mono float audio to 16 kHz: low-pass FIR, then linear interpolation."""

    def __init__(self, rate: int, taps: int = 63):
        import numpy as np

        self.np = np
        self.step = rate / DITTO_RATE
        if rate > DITTO_RATE:
            cutoff = 0.45 * DITTO_RATE / rate
            n = np.arange(taps) - (taps - 1) / 2
            kernel = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(taps)
            self.kernel = (kernel / kernel.sum()).astype(np.float32)
        else:
            self.kernel = np.ones(1, dtype=np.float32)
        self.delay = (len(self.kernel) - 1) // 2
        self.history = np.zeros(len(self.kernel) - 1, dtype=np.float32)
        self.filtered = np.zeros(0, dtype=np.float32)
        self.base = 0                   # absolute index of filtered[0]
        self.position = float(self.delay)  # next output, in filtered samples (compensates the FIR delay)

    def _filter(self, samples):
        np = self.np
        joined = np.concatenate([self.history, samples.astype(np.float32)])
        if len(joined) < len(self.kernel):  # nothing new to filter (e.g. flushing 16 kHz input)
            self.history = joined
            return
        if len(self.history):
            self.history = joined[-len(self.history):]
        out = np.convolve(joined, self.kernel[::-1], mode="valid").astype(np.float32)
        self.filtered = np.concatenate([self.filtered, out])

    def _take(self, final: bool):
        np = self.np
        last = self.base + len(self.filtered) - 1  # last available filtered index
        if final:
            # Every remaining position up to the last sample; the right neighbour is clamped.
            count = int((last - self.position) // self.step) + 1 if self.position <= last else 0
        else:
            # Only positions whose right neighbour already exists: position < last.
            count = int(np.ceil((last - self.position) / self.step)) if self.position < last else 0
        if count <= 0 or not len(self.filtered):
            return np.zeros(0, dtype=np.float32)
        where = self.position + self.step * np.arange(count) - self.base
        left = np.floor(where).astype(np.int64)
        right = np.minimum(left + 1, len(self.filtered) - 1)
        weight = (where - left).astype(np.float32)
        result = self.filtered[left] * (1 - weight) + self.filtered[right] * weight
        self.position += self.step * count
        drop = max(0, int(self.position) - self.base - 1)
        self.filtered = self.filtered[drop:]
        self.base += drop
        return result.astype(np.float32)

    def feed(self, samples):
        self._filter(samples)
        return self._take(final=False)

    def flush(self):
        self._filter(self.np.zeros(self.delay, dtype=self.np.float32))
        return self._take(final=True)


def encode_jpeg(rgb, width: int, height: int) -> bytes | None:
    """Centre-crop to the requested aspect, resize, and keep the JPEG under the worker's frame limit."""
    import cv2

    h, w = rgb.shape[:2]
    if w * height > h * width:
        crop = h * width // height
        rgb = rgb[:, (w - crop) // 2:(w - crop) // 2 + crop]
    else:
        crop = w * height // width
        rgb = rgb[(h - crop) // 2:(h - crop) // 2 + crop]
    bgr = cv2.cvtColor(cv2.resize(rgb, (width, height), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR)
    # Detailed portraits at 512 px rarely fit at high quality: lower the quality first, then the size.
    # Measured: stopping at quality 45 dropped 101 of 264 frames of a painted portrait. The size shrinks with
    # the requested aspect kept and no floor tied to the request limits: a 96 x 640 frame of fine texture
    # does not fit even at quality 25, and dropping it would leave the whole job without video.
    full, scale = bgr, 1.0
    while True:
        for quality in (85, 75, 65, 55, 45, 35, 25):
            ok, data = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok and len(data) <= MAX_JPEG:
                return data.tobytes()
        if min(bgr.shape[:2]) <= 8:
            return None  # unreachable in practice: an 8 px frame is far below the limit at any quality
        scale *= 0.8
        size = (max(8, round(width * scale)), max(8, round(height * scale)))
        bgr = cv2.resize(full, size, interpolation=cv2.INTER_AREA)


def tuning(environ=os.environ) -> dict:
    """Whole numbers within their range; anything else keeps the default (and says so in the log)."""
    result = {}
    for name, (default, low, high) in TUNING.items():
        raw = environ.get(f"AVATAR_{name.upper()}", "").strip()
        value = default
        if raw:
            try:
                value = int(raw)
            except ValueError:
                value = None
            if value is None or not low <= value <= high:
                print(f"AVATAR_{name.upper()}={raw!r} ignored: whole number from {low} to {high}; "
                      f"using {default}", file=sys.stderr, flush=True)
                value = default
        result[name] = value
    return result


class Cadence:
    """Wraps the queue into the drawing stages and decides which motion frames are drawn.

    Motion is still computed for every frame (it carries per-frame state such as blinks), so a drawn frame sits
    exactly where it would at 25 per second; the engine records which ones it sent. At most one frame in ``every``
    is drawn, and a frame is sent only if, behind the frames already on their way, it can be drawn before the
    moment it will be shown. When the card cannot keep up the picture gets fewer frames instead of falling
    behind the voice (measured: at one in two, a 32 s reply ended 3.8 s late). After MAX_STEP skipped frames one
    is sent even without the margin, so the face keeps moving, but never one that would be more than LATE_LIMIT_MS
    late: with the machine starved the forced frames alone outran it (measured: a 63 s reply ended minutes
    behind), and a still face is better than lips that do not match the voice."""

    def __init__(self, target, every: int, clock, adapt: bool = True, skipped=None):
        self.every, self.clock, self.adapt = every, clock, adapt  # clock(): (first frame, seconds per drawn frame, margin in s)
        self.skipped = skipped  # told about every motion frame that will never be drawn
        self.count, self.last = 0, None
        self.sent = collections.deque()
        self.put_original = target.put
        self.closures = set()

    def mark_lips(self, marks, rate: int) -> None:
        # Audio drives the actual facial motion. When subsampling, preserve a brief
        # lip contact by saving a drawing slot for its first 25 Hz motion frame.
        if self.adapt and self.every > 1:
            for mark in marks:
                if mark["label"] in ("MBP", "FV"):
                    self.closures.add((mark["sample"] * DITTO_FPS + rate - 1) // rate)

    def due(self, number: int) -> bool:
        if self.last is None:
            return True
        gap = number - self.last
        if gap < self.every:
            return False
        if not self.adapt:
            return True
        if gap < MAX_STEP and number not in self.closures and number + 1 in self.closures:
            return False
        first_at, per_frame, margin = self.clock()
        if first_at is None:
            return True
        ready = time.monotonic() + (len(self.sent) + 1) * per_frame
        shown = first_at + PLAYBACK_LEAD_MS / 1000 + number / DITTO_FPS
        if gap >= MAX_STEP:
            return ready <= shown + LATE_LIMIT_MS / 1000
        return ready <= shown - margin

    def put(self, item, *args, **kwargs):
        if item is not None:
            number, self.count = self.count, self.count + 1
            if not self.due(number):
                if self.skipped is not None:
                    self.skipped(number)
                return None
            self.last = number
            self.sent.append(number)
        return self.put_original(item, *args, **kwargs)


class EngineBusy(RuntimeError):
    """One job at a time: the worker answers 409 engine_busy instead of an engine failure."""

    avatar_code = "engine_busy"


class Runtime:
    """The loaded pipeline, shared by jobs one at a time. States: stopped, warming, ready, failed."""

    def __init__(self):
        self.state = "stopped"
        self.detail = None
        self.warm_seconds = None
        self.sdk = None
        self.tuning = tuning()
        self.busy = threading.Lock()
        self.guard = threading.Lock()
        self.sources = {}
        self.idle: list[bytes] = []

    def status(self) -> dict:
        result = {"state": self.state, "tuning": dict(self.tuning)}
        if self.detail:
            result["detail"] = self.detail
        if self.warm_seconds is not None:
            result["warm_seconds"] = self.warm_seconds
        return result

    def warm(self, reference=None) -> None:
        with self.guard:
            if self.state in ("warming", "ready"):
                return
            self.state, self.detail = "warming", None
        started = time.monotonic()
        try:
            self._load(reference)
        except Exception as error:  # reported through the worker's health, never raised into the server
            self.sdk = None
            self.state, self.detail = "failed", f"{type(error).__name__}: {error}"[:300]
            print("AVATAR_ENGINE_FAILED", self.detail, file=sys.stderr, flush=True)
            return
        self.warm_seconds = round(time.monotonic() - started, 1)
        self.state = "ready"
        print("AVATAR_ENGINE_READY", self.warm_seconds, flush=True)

    def _load(self, reference) -> None:
        root = Path(os.environ.get("AVATAR_ENGINE_ROOT", "")).resolve()
        code, checkpoints = root / "code", root / "checkpoints"
        config, weights = checkpoints.joinpath(*CFG_NAME), checkpoints / WEIGHTS_DIR
        if not (code.is_dir() and config.is_file() and weights.is_dir()):
            raise FileNotFoundError("AVATAR_ENGINE_ROOT must hold code and checkpoints")
        block_network()
        import torch  # first: it loads the CUDA and cuDNN libraries that ONNX Runtime needs on Windows
        import numpy as np

        force_weights_only(torch)
        if torch.cuda.is_available():
            torch.backends.cudnn.benchmark = True  # measured: about 17 % more frames per second
        if os.environ.get("AVATAR_REQUIRE_GPU") == "1" and not torch.cuda.is_available():
            raise RuntimeError("The configured GPU is not available")
        if str(code) not in sys.path:
            sys.path.insert(0, str(code))
        blend = types.ModuleType("core.utils.blend")
        blend.blend_images_cy = blend_images
        sys.modules["core.utils.blend"] = blend
        import core.atomic_components.cfg as cfg_module

        cfg_module.load_pkl = load_config
        import stream_pipeline_online as pipeline

        pipeline.VideoWriterByImageIO = FrameSink
        sdk = pipeline.StreamSDK(str(config), str(weights))
        providers = sdk.wav2feat.w2f.hubert.model.session.get_providers()
        if torch.cuda.is_available() and "CUDAExecutionProvider" not in providers:
            raise RuntimeError("ONNX Runtime fell back to the CPU")
        register = sdk.avatar_registrar
        sdk.avatar_registrar = lambda source, **kwargs: self._register(register, source, kwargs)
        # The first run on a new card compiles kernels (over a minute once); do it now, not mid-sentence.
        sdk.wav2feat.wav2feat(np.zeros(DITTO_RATE, dtype=np.float32), sr=DITTO_RATE)
        self.sdk = sdk
        if reference:
            # Same arguments StreamSDK.setup derives from its defaults, so the first job reuses this work.
            defaults = sdk.default_kwargs
            frames = defaults.get("template_n_frames", -1)
            self._register(register, str(reference), {
                "max_dim": self.tuning["size"],
                "n_frames": frames if frames > 0 else defaults.get("N_d", -1),
                "crop_scale": defaults.get("crop_scale", 2.3),
                "crop_vx_ratio": defaults.get("crop_vx_ratio", 0),
                "crop_vy_ratio": defaults.get("crop_vy_ratio", -0.125),
                "crop_flag_do_rot": defaults.get("crop_flag_do_rot", True),
            })
            self._rehearse(sdk, str(reference), np)

    def _rehearse(self, sdk, reference, np) -> None:
        """Run one silent job through the whole pipeline while warming and capture the resting loop.

        The first job on a fresh process tunes the GPU kernels for every shape it meets; measured in Hyde that
        took the job's creation past the 12 s Hyde waits for it, and the reply played without its picture."""
        settings = self.tuning
        idle, step, number = [], settings["every"], 0

        def keep(rgb):
            nonlocal number
            offset = number - IDLE_SETTLE_FRAMES
            number += 1
            if 0 <= offset < IDLE_SECONDS * DITTO_FPS and offset % step == 0:
                image = encode_jpeg(rgb, IDLE_SIDE, IDLE_SIDE)
                if image is not None:
                    idle.append(image)

        FrameSink.target = keep
        try:
            sdk.setup(reference, str(Path.cwd() / "avatar-frames.unused.mp4"), online_mode=True,
                      max_size=settings["size"], sampling_timesteps=settings["steps"])
            sdk.setup_Nd(N_d=-1, fade_in=-1, fade_out=-1, ctrl_info={})
            context = (sdk.audio2motion.valid_clip_len - sdk.audio2motion.overlap_v2) * (DITTO_RATE // DITTO_FPS)
            audio = np.zeros(LEAD + max(0, context) + (IDLE_SECONDS + 3) * DITTO_RATE, dtype=np.float32)
            position = 0
            while position < len(audio):
                chunk = audio[position:position + WINDOW]
                if len(chunk) < WINDOW:
                    chunk = np.pad(chunk, (0, WINDOW - len(chunk)))
                sdk.run_chunk(chunk, (3, 5, 2))
                position += HOP
            sdk.close()
        finally:
            FrameSink.target = None
        if sdk.worker_exception is not None:
            raise RuntimeError("The engine pipeline failed while warming") from sdk.worker_exception
        self.idle = idle

    def _register(self, register, source, kwargs):
        stat = os.stat(source)
        key = (os.path.abspath(source), stat.st_mtime_ns, stat.st_size, repr(sorted(kwargs.items())))
        if key not in self.sources:
            self.sources.clear()  # one reference at a time keeps memory bounded
            self.sources[key] = register(source, **kwargs)
        return self.sources[key]


RUNTIME = Runtime()


def motion_controls(preview=False):
    root = os.environ.get("AVATAR_MOTION_DIR")
    if not root:
        return {}
    # The worker loads this engine as an isolated file, outside the web application's package.
    path = Path(__file__).with_name("motion_style.py")
    spec = importlib.util.spec_from_file_location("hyde_motion_style", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.active(root, preview=preview)


def match_randomness(stack, np):
    """Same diffusion noise and blink schedule in both runs. The worker runs one job at a time."""
    import torch

    stack.callback(random.setstate, random.getstate())
    stack.callback(np.random.set_state, np.random.get_state())
    random.seed(41)
    np.random.seed(41)
    if hasattr(torch, "random"):
        stack.enter_context(torch.random.fork_rng(devices=[0] if torch.cuda.is_available() else []))
        torch.manual_seed(41)


class Engine:
    """One job on the shared pipeline. Its life, and the only ways through it:

    admitted (holds RUNTIME.busy, FrameSink sends frames here)
      -> feeding (push: speech becomes features, at most AHEAD_SECONDS ahead of the lead)
      -> drawing or skipping (each motion frame is drawn or skipped by the cadence; both move the lead)
      -> flushing (finish: the rest is fed, the pipeline is closed with run_lock held)
      -> flushed -> handed over (the only direct hand-over: nothing of the job is left running)
    any state before handed over -> stopped (cancel, refused frame, failed setup or flush: closed, stop_event set)
      -> settling (queues emptied until every stage, feed and close has ended; past SETTLE_NOTICE_SECONDS the
         engine reports failed/stage_stuck, and ready again if it ends) -> handed over
    Handing over happens once (released), and only then may the next job be admitted.

    PCM16 comes in at any rate; JPEG frames go out at the job's fps, timed by source sample.
    """

    FORMAT = "jpeg"

    @classmethod
    def warmup(cls, reference=None) -> None:
        RUNTIME.warm(reference)

    @classmethod
    def status(cls) -> dict:
        return RUNTIME.status()

    @classmethod
    def idle(cls) -> dict | None:
        """The resting loop recorded while warming: JPEG frames and how long each one stays on screen."""
        if RUNTIME.state != "ready" or not RUNTIME.idle:
            return None
        return {"format": "jpeg", "frame_ms": 1000 * RUNTIME.tuning["every"] // DITTO_FPS, "frames": list(RUNTIME.idle)}

    def __init__(self, setup: dict, reference, emit):
        import numpy as np

        if RUNTIME.state != "ready" or RUNTIME.sdk is None:
            raise RuntimeError("The engine is not ready")
        if not reference or not os.path.isfile(reference):
            raise FileNotFoundError("The avatar reference picture is missing")
        if not RUNTIME.busy.acquire(blocking=False):
            raise EngineBusy("The engine is busy with another job")
        self.np = np
        self.emit = emit
        self.rate, self.fps = setup["sample_rate"], setup["fps"]
        self.width, self.height = setup["width"], setup["height"]
        self.lock = threading.Lock()
        self.run_lock = threading.Lock()  # one feeder at a time: the request thread or the backlog thread
        self.fed = threading.Condition(self.lock)
        self.feeding = False
        self.feed_error = None  # a failure of the background feeder, reported by the next push or by finish
        self.processed = 0  # engine-rate samples already turned into features
        self.first_at = None  # when the first frame was drawn
        self.late_ms = None  # how late the last drawn frame is for its showing time (negative: early)
        self.per_frame = 0.08  # seconds per drawn frame while frames are queued (measured as it goes)
        self.margin_ms = CADENCE_MARGIN_MS
        self.drawn_at = None
        self.drawn_until = -1  # motion frames up to here are drawn or skipped with nothing older still drawing
        self.seen_until = -1  # last motion frame the cadence has decided on (sent or skipped)
        self.received = 0
        self.produced = 0
        self.progress = 0  # motion frames drawn or skipped so far
        self.last_index = -1
        self.closed = False
        self.flushed = False  # drawn to the end and the pipeline closed: nothing of it is left running
        self.released = False
        self.sdk = RUNTIME.sdk
        self.audio = np.zeros(0, dtype=np.float32)
        self.random_state = ExitStack()
        try:
            comparison = setup.get("comparison")
            if comparison:
                match_randomness(self.random_state, np)
            FrameSink.target = self._frame
            settings = RUNTIME.tuning
            self.every = settings["every"]
            self.sdk.setup(str(reference), str(Path.cwd() / "avatar-frames.unused.mp4"), online_mode=True,
                           max_size=settings["size"], sampling_timesteps=settings["steps"])
            queue = self.sdk.warp_f3d_queue
            self.cadence = Cadence(queue, self.every, lambda: (self.first_at, self.per_frame, self.margin_ms / 1000),
                                   adapt=bool(settings["adapt"]) and not comparison, skipped=self._skipped)
            queue.put = self.cadence.put
            self.personal = {} if comparison == "base" else motion_controls(preview=comparison == "personal")
            if comparison == "personal" and not hasattr(self.personal, "feed"):
                raise ValueError("No motion model")
            self.sdk.setup_Nd(N_d=-1, fade_in=-1, fade_out=-1, ctrl_info=self.personal)
            self.resampler = Resampler(self.rate)
            # In online mode the first window only gives context: its frames are never drawn. Feeding that much
            # silence first makes frame 0 match audio sample 0 (measured: without it, lips ran 2.4 s ahead).
            audio2motion = self.sdk.audio2motion
            context = (audio2motion.valid_clip_len - audio2motion.overlap_v2) * (DITTO_RATE // DITTO_FPS)
            self.audio = np.zeros(LEAD + max(0, context), dtype=np.float32)
            self.horizon = len(self.audio) + int(AHEAD_SECONDS * DITTO_RATE)
            self._run(final=False)  # the silence is known now: process it before the first word arrives
        except BaseException:
            self._release()  # not flushed: the stages this setup started are stopped and settled first
            raise

    def _stop(self) -> None:
        """Close the job and stop the pipeline (the caller holds ``self.lock``)."""
        self.closed = True
        event = getattr(self.sdk, "stop_event", None)
        if event is not None and not self.released:  # once released the engine belongs to the next job
            event.set()
        self.fed.notify_all()

    def _release(self) -> None:
        """Hand the shared engine to the next job, once nothing of this one can touch it any more.

        The only direct hand-over is after a flush that closed the pipeline; every other way out (cancel, error,
        a failed setup) stops the pipeline and settles it first."""
        with self.lock:
            if self.released:
                return
            stopped = not self.flushed
            if stopped:
                self._stop()
            self.released = True
        if stopped:
            threading.Thread(target=self._settle, name="avatar-settle", daemon=True).start()
            return
        with self.run_lock:
            pass  # a feed in progress ends first
        self._hand_over()

    def _settle(self) -> None:
        """After a stop: wait until no stage, feed or close of this job is left, then hand the engine over.

        A stopped stage can be stuck putting into a queue whose reader has stopped, and a close can be stuck
        putting its end mark into the first queue: emptying every queue, as often as needed, lets all of them end.
        There is no time limit on purpose: a stage still running could hand a frame to the next job."""
        sdk = self.sdk
        queues = [entry for entry in (getattr(sdk, name, None) for name in PIPELINE_QUEUES) if entry is not None]
        threads = list(getattr(sdk, "thread_list", ()))
        started, noticed = time.monotonic(), False
        while True:
            for entry in queues:
                while True:
                    try:
                        entry.get_nowait()
                    except QueueEmpty:
                        break
            if not any(thread.is_alive() for thread in threads) and self.run_lock.acquire(timeout=0.05):
                self.run_lock.release()
                break
            time.sleep(0.02)
            if not noticed and time.monotonic() - started > SETTLE_NOTICE_SECONDS:
                noticed = True
                print("avatar engine: a stopped stage has not ended yet; the engine stays busy", file=sys.stderr)
                with RUNTIME.guard:
                    if RUNTIME.state == "ready":  # visible to the owner, who can restart the engine
                        RUNTIME.state, RUNTIME.detail = "failed", "stage_stuck"
        if noticed:
            with RUNTIME.guard:
                if RUNTIME.state == "failed" and RUNTIME.detail == "stage_stuck":
                    RUNTIME.state, RUNTIME.detail = "ready", None
        self._hand_over()

    def _hand_over(self) -> None:
        if FrameSink.target == self._frame:
            FrameSink.target = None
        try:
            if hasattr(self, "random_state"):
                self.random_state.close()
        finally:
            RUNTIME.busy.release()

    def _frame(self, rgb) -> None:
        with self.lock:
            number, self.produced = self.produced, self.produced + 1
            self.progress += 1
            self.fed.notify_all()
            if self.closed:
                return
            # position of this frame on the engine's 25 fps motion grid, as the cadence sent it
            backlog = len(self.cadence.sent) > 1  # another frame was already waiting behind this one
            generated = self.cadence.sent.popleft() if self.cadence.sent else number * self.every
            now = time.monotonic()
            if self.first_at is None:
                self.first_at = now
            elif backlog and self.drawn_at is not None:
                self.per_frame = 0.8 * self.per_frame + 0.2 * (now - self.drawn_at)
            self.drawn_at = now
            self.late_ms = (now - self.first_at - PLAYBACK_LEAD_MS / 1000) * 1000 - generated * 1000 / DITTO_FPS
            # The drawing stages stall while the motion model computes a window, which a per-frame estimate cannot
            # see: widen the margin quickly when a frame comes within 150 ms of its moment, narrow it slowly.
            if self.late_ms > -150:
                self.margin_ms = min(CADENCE_MARGIN_MAX_MS, self.margin_ms + 150)
            elif self.late_ms < -(self.margin_ms + 400):
                self.margin_ms = max(CADENCE_MARGIN_MS, self.margin_ms - 5)
            self.seen_until = max(self.seen_until, generated)
            self._advance()
            # speech held back that now fits in the lead: turn it into features on another thread
            if not self.feeding and len(self.audio) >= WINDOW and self.processed + WINDOW <= self._limit():
                self.feeding = True
                threading.Thread(target=self._backlog, name="avatar-feed", daemon=True).start()
            index = generated * self.fps // DITTO_FPS  # slot on the job's own fps: at most one frame per slot
            sample = generated * self.rate // DITTO_FPS  # the source sample this frame shows
            if index <= self.last_index or sample >= self.received:
                return
            self.last_index = index
        image = encode_jpeg(rgb, self.width, self.height)
        if image is None:
            return
        try:
            self.emit(sample, image)
        except Exception:
            with self.lock:
                self._stop()
            self._release()  # a stopped job always gives the engine back, whoever notices the stop

    def _skipped(self, number: int) -> None:
        """A motion frame the cadence will not draw is done all the same: the lead moves past it, so speech keeps
        being turned into features while frames are skipped and drawing resumes once frames can be on time."""
        with self.lock:
            if self.closed or number <= self.seen_until:
                return
            self.seen_until = number
            self.progress += 1
            self._advance()
            self.fed.notify_all()
            if not self.feeding and len(self.audio) >= WINDOW and self.processed + WINDOW <= self._limit():
                self.feeding = True
                threading.Thread(target=self._backlog, name="avatar-feed", daemon=True).start()

    def _advance(self) -> None:
        """Move the lead to the last motion frame that is done (the caller holds ``self.lock``).

        A skipped frame is done only once every older frame sent to the drawing stages has been drawn: a skip
        decided while frames are still on their way must not let speech run ahead of what is on screen, or
        turning it into features takes the card from the frames being drawn (measured: one frame in two is
        always skipped, so counting those at once moved the lead a whole motion window ahead of the picture,
        the first frame came a second later and frames came late)."""
        sent = self.cadence.sent
        try:
            frontier = sent[0] - 1 if sent else self.seen_until
        except IndexError:  # defensive: frames leave ``sent`` only in _frame, under the same lock as this call
            frontier = self.seen_until
        if frontier > self.drawn_until:
            self.drawn_until = frontier

    def _limit(self) -> int:
        """Engine-rate samples that may be turned into features now: the lead plus what is already drawn."""
        return self.horizon + (self.drawn_until + 1) * (DITTO_RATE // DITTO_FPS)

    def _backlog(self) -> None:
        """As frames are drawn, turn the speech that was held back into features.

        The decision to stop is taken under the same lock a drawn frame uses to start a feeder, so a frame that
        widens the lead while this one is finishing is never lost."""
        while True:
            try:
                self._run(final=False)
            except Exception as error:
                with self.lock:
                    self.feeding = False
                    if self.feed_error is None:
                        self.feed_error = error
                return  # reported by the next push or by finish, which then stops the job
            with self.lock:
                if self.closed or len(self.audio) < WINDOW or self.processed + WINDOW > self._limit():
                    self.feeding = False
                    return

    def _run(self, final: bool, more=None) -> None:
        with self.run_lock:
            if self.closed:
                return  # a closed job never feeds the engine again
            failed = getattr(self, "feed_error", None)
            if failed is not None:  # speech the feeder could not turn into features: the job cannot complete
                raise RuntimeError("The engine pipeline failed") from failed
            if more is not None:
                if hasattr(getattr(self, "personal", None), "feed"):
                    self.personal.feed(more)
                self.audio = self.np.concatenate([self.audio, more])
            self._run_locked(final)

    def _run_locked(self, final: bool) -> None:
        np = self.np
        if final and hasattr(getattr(self, "personal", None), "feed"):
            self.personal.feed([], final=True)
        position = 0
        while len(self.audio) - position >= WINDOW or (final and position < len(self.audio)):
            if not final and self.processed + position + WINDOW > self._limit():
                break  # the drawn frames come first: the rest of the speech waits for them
            if self.closed:
                break
            chunk = self.audio[position:position + WINDOW]
            if len(chunk) < WINDOW:
                chunk = np.pad(chunk, (0, WINDOW - len(chunk)))
            self.sdk.run_chunk(chunk, (3, 5, 2))
            position += HOP
        done = min(position, len(self.audio))
        self.processed += done
        self.audio = self.audio[done:]
        if self.sdk.worker_exception is not None:
            raise RuntimeError("The engine pipeline failed") from self.sdk.worker_exception

    def push(self, offset: int, samples: int, pcm: bytes, marks: list) -> None:
        np = self.np
        with self.lock:
            if self.closed:
                raise RuntimeError("The job is closed")
            self.received = offset + samples
            if marks:
                self.cadence.mark_lips(marks, self.rate)
        source = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        self._run(final=False, more=self.resampler.feed(source))

    def finish(self) -> None:
        try:
            self._run(final=False, more=self.resampler.flush())
            # The reply may end long before it is drawn: keep the same lead until the rest fits, then close it.
            while True:
                with self.lock:
                    if self.closed or self.released:
                        break
                    left = self.processed + len(self.audio) - self._limit()
                    if left <= WINDOW:
                        break
                    drawn = self.progress  # frames drawn or skipped: either moves the lead
                    self.fed.wait_for(lambda: self.progress != drawn or self.closed, FEED_WAIT)
                    stalled = self.progress == drawn
                if stalled:
                    break  # no frame for FEED_WAIT seconds: process the rest anyway
                self._run(final=False)
            with self.run_lock:
                if self.closed:
                    return  # cancelled meanwhile: the pipeline is stopping, nothing to flush
                self._run_locked(final=True)
                if self.closed:
                    return  # stopped while flushing: the stopped stages are settled on release, never closed
                self.sdk.close()  # returns after the last frame went through the sink
                with self.lock:
                    self.closed = self.flushed = True  # drawn to the end: nothing may feed this pipeline again
        except BaseException:
            with self.lock:
                self._stop()  # a failed flush leaves no stage running for the next job
            raise
        finally:
            self._release()

    def cancel(self) -> None:
        with self.lock:
            self._stop()
        threading.Thread(target=self._release, name="avatar-cancel", daemon=True).start()
