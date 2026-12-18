"""Stand-in for the talking-head pipeline: same interface, no models, synthetic frames only.

It records what the adapter did into ``probe.json`` beside ``code`` so tests can check it.
"""
import json
import os
import queue
import socket
import sys
import threading

TORCH_FIRST = "torch" in sys.modules  # the adapter must import torch before the pipeline
import numpy as np
import torch
from core.atomic_components.cfg import parse_cfg
from core.utils.blend import blend_images_cy

PROBE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "probe.json")
# Optional per-job settings written by a test: {"texture": "noise" | "binary" | "smooth", "fail_at_chunk": n}
CONTROL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "control.json")


def _texture(name):
    """Synthetic pictures that are hard to compress: none of them shows a person."""
    if name == "noise":
        return np.random.default_rng(7).integers(0, 256, (1024, 1024, 3), dtype=np.uint8)
    if name == "binary":  # black and white pixels, the hardest case seen in review
        return np.repeat(255 * np.random.default_rng(17).integers(0, 2, (640, 640, 1), dtype=np.uint8), 3, axis=2)
    if name == "smooth":
        return np.tile(np.linspace(0, 255, 1024, dtype=np.uint8)[None, :, None], (1024, 1, 3))
    return None


def probe(**values):
    data = json.load(open(PROBE, encoding="utf-8")) if os.path.exists(PROBE) else {}
    data.update(values)
    with open(PROBE, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


class VideoWriterByImageIO:
    """The real writer encodes a file; the adapter must replace it."""

    def __init__(self, path, fps=25, **kwargs):
        with open(path, "wb") as handle:
            handle.write(b"written")

    def __call__(self, image, fmt="bgr"):
        pass

    def close(self):
        pass


class _Box:
    pass


class _Session:
    def get_providers(self):
        return ["CPUExecutionProvider"]


class _Wav2Feat:
    def __init__(self):
        self.w2f = _Box()
        self.w2f.hubert = _Box()
        self.w2f.hubert.model = _Box()
        self.w2f.hubert.model.session = _Session()

    def wav2feat(self, audio, sr=16000):
        return np.zeros((int(np.ceil(len(audio) / sr * 25)), 4), dtype=np.float32)


def _frame(number):
    h = w = 256
    mask = np.tile(np.linspace(0, 1, w, dtype=np.float32), (h, 1))
    warped = np.full((h, w, 3), 200.7, dtype=np.float32)
    base = np.full((h, w, 3), (number * 7) % 256, dtype=np.uint8)
    result = np.empty((h, w, 3), dtype=np.uint8)
    blend_images_cy(mask, warped, base, result)
    expected = np.clip(mask[..., None] * warped + (1 - mask[..., None]) * base, 0, 255).astype(np.uint8)
    return result, bool((result == expected).all())


class StreamSDK:
    def __init__(self, cfg_pkl, data_root, **kwargs):
        config = parse_cfg(cfg_pkl, data_root)
        loaded = []
        for name in sorted(os.listdir(os.path.join(data_root, "models"))):
            loaded.append(sorted(torch.load(os.path.join(data_root, "models", name), map_location="cpu")))
        try:
            socket.create_connection(("203.0.113.1", 9), timeout=0.5).close()
            net = "open"
        except OSError as error:
            net = "blocked" if "disabled" in str(error) else "error"
        probe(torch_first=TORCH_FIRST, net=net, config=sorted(config), weights=loaded, registrations=0)
        self.default_kwargs = {}
        self.audio2motion = _Box()
        self.audio2motion.valid_clip_len, self.audio2motion.overlap_v2 = 70, 10
        self.wav2feat = _Wav2Feat()
        self.avatar_registrar = self._register

    def _register(self, source, **kwargs):
        data = json.load(open(PROBE, encoding="utf-8"))
        probe(registrations=data["registrations"] + 1, register_kwargs=sorted(kwargs))
        return {"source": source}

    def setup(self, source_path, output_path, **kwargs):
        probe(setup_kwargs={key: kwargs[key] for key in ("max_size", "sampling_timesteps") if key in kwargs})
        self.source_info = self.avatar_registrar(source_path, max_dim=kwargs.get("max_size", 1920), n_frames=-1,
                                                 crop_scale=2.3,
                                                 crop_vx_ratio=0, crop_vy_ratio=-0.125, crop_flag_do_rot=True)
        self.online_mode = kwargs.get("online_mode", False)
        self.writer = VideoWriterByImageIO(output_path + ".tmp.mp4")
        self.stop_event = threading.Event()
        self.worker_exception = None
        # Like the real pipeline: motion goes through this queue on its way to the drawing stages.
        self.warp_f3d_queue = queue.Queue()
        self.chunks = 0
        self.made = 0
        self.features = self.audio2motion.overlap_v2
        self.blend_ok = True
        control = json.load(open(CONTROL, encoding="utf-8")) if os.path.exists(CONTROL) else {}
        self.texture = _texture(control.get("texture"))
        self.fail_at_chunk = control.get("fail_at_chunk")
        self.thread_list = [threading.Thread(target=self._writer_worker, daemon=True)]
        for thread in self.thread_list:
            thread.start()

    def setup_Nd(self, N_d, fade_in=-1, fade_out=-1, ctrl_info=None):
        self.N_d = N_d
        self.ctrl_info = ctrl_info
        self.motion_frames = 0

    def run_chunk(self, audio_chunk, chunksize=(3, 5, 2)):
        if len(audio_chunk) != 6480 or audio_chunk.dtype != np.float32:
            raise ValueError("bad chunk")
        self.chunks += 1
        if self.fail_at_chunk is not None and self.chunks >= self.fail_at_chunk:
            raise RuntimeError("synthetic engine failure")
        for _ in range(chunksize[1]):
            # Like the real online mode: features start after overlap_v2 silent ones, and the first
            # valid_clip_len features only give context, so they never become frames.
            self.features += 1
            if self.features > self.audio2motion.valid_clip_len:
                if self.ctrl_info is not None and self.ctrl_info.get(self.made, {}).get("delta_pitch"):
                    self.motion_frames += 1
                self.warp_f3d_queue.put(self.made)
                self.made += 1

    def _writer_worker(self):
        try:
            while not self.stop_event.is_set():
                try:
                    item = self.warp_f3d_queue.get(timeout=0.2)
                except queue.Empty:
                    continue
                if item is None:
                    break
                if self.texture is not None:
                    image = self.texture
                else:
                    image, ok = _frame(item)
                    self.blend_ok &= ok
                self.writer(image, fmt="rgb")
        except Exception as error:
            self.worker_exception = error
            self.stop_event.set()

    def close(self):
        self.warp_f3d_queue.put(None)
        for thread in self.thread_list:
            thread.join()
        probe(chunks=self.chunks, frames=self.made, online=self.online_mode, n_d=self.N_d,
              blend_ok=self.blend_ok, motion_frames=self.motion_frames)
        if self.worker_exception is not None:
            raise self.worker_exception
