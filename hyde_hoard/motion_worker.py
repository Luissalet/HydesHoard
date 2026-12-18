"""Isolated CUDA training entry point. No webcam, microphone, downloads or rendering."""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time


def guard(folder, uuid):
    if (not re.fullmatch(r"GPU-[0-9a-f-]{36}", uuid)
            or os.environ.get("CUDA_VISIBLE_DEVICES") != uuid or os.name != "nt"):
        raise RuntimeError("unapproved device")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    mask, system = ctypes.c_size_t(), ctypes.c_size_t()
    process = ctypes.c_void_p(-1)
    if not kernel.GetProcessAffinityMask(process, ctypes.byref(mask), ctypes.byref(system)):
        raise OSError("affinity")
    bits = [1 << i for i in range(mask.value.bit_length()) if mask.value & (1 << i)]
    if not (kernel.SetProcessAffinityMask(process, ctypes.c_size_t(sum(bits[-2:])))
            and kernel.SetPriorityClass(process, 0x40)):
        raise OSError("priority")

    def watchdog():
        while True:
            try:
                if abs(time.time() - (folder / "alive").stat().st_mtime) > 24:
                    os._exit(75)
            except OSError:
                os._exit(75)
            time.sleep(2)

    threading.Thread(target=watchdog, daemon=True).start()


def extractor(root, ditto, torch):
    import cv2

    cv2.setNumThreads(1)
    ditto.block_network()
    ditto.force_weights_only(torch)
    sys.path.insert(0, str(root / "code"))
    from core.atomic_components import cfg, source2info
    from core.atomic_components.motion_stitch import bin66_to_degree

    cfg.load_pkl = ditto.load_config
    checkpoints = root / "checkpoints"
    args = cfg.parse_cfg(str(checkpoints.joinpath(*ditto.CFG_NAME)), str(checkpoints / ditto.WEIGHTS_DIR))[0]
    # Use the same alignment and latent space as the live engine. No texture model or renderer needed.
    face = source2info.Source2Info.__new__(source2info.Source2Info)
    for name, cls in (("insightface_det", source2info.InsightFaceDet),
                      ("landmark106", source2info.Landmark106), ("landmark203", source2info.Landmark203)):
        obj = cls(**args[name + "_cfg"])
        if obj.model.session.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("landmarks require CUDA")
        obj.model.session.disable_fallback()
        setattr(face, name, obj)
    face.motion_extractor = source2info.MotionExtractor(**args["motion_extractor_cfg"])
    if not next(face.motion_extractor.model.parameters()).is_cuda:
        raise RuntimeError("motion requires CUDA")

    def observe(rgb, landmarks):
        if landmarks is None:
            boxes, _ = face.insightface_det(rgb)
            if len(boxes) != 1 or boxes[0, 2] - boxes[0, 0] < 48:
                return None, None
            landmarks = face.landmark106(rgb, boxes[0])
        crop, _, landmarks = face._crop(rgb, landmarks, crop_flag_do_rot=False)
        motion = face._get_kp_info(face._img_crop_to_bchw256(crop))
        pose = [float(bin66_to_degree(motion[key]).item()) for key in ("pitch", "yaw", "roll")]
        return (pose, motion["exp"]), landmarks

    return observe


def decode(video, silent):
    """Match both streams to WebM time zero. Never use the separately trimmed dictation WAV."""
    import numpy as np

    def raw(options):
        return subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1", "-threads", "1",
             "-protocol_whitelist", "file,pipe", "-copyts", "-start_at_zero", "-f", "matroska,webm",
             "-i", video, "-t", "25", "-threads", "1", *options, "pipe:1"],
            timeout=40, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

    audio = None
    if not silent:
        samples = raw(["-vn", "-af", "aresample=16000:async=1:first_pts=0", "-ac", "1", "-f", "s16le"])
        audio = np.frombuffer(samples, dtype="<i2").astype(np.float32) / 32768
    frames = raw(["-an", "-vf", "fps=25/2:start_time=0,scale=384:384:force_original_aspect_ratio=decrease,"
                  "pad=384:384:(ow-iw)/2:(oh-ih)/2", "-pix_fmt", "rgb24", "-f", "rawvideo"])
    return np.frombuffer(frames, dtype=np.uint8).reshape(-1, 384, 384, 3), audio


def measure(sample, observe, style):
    import numpy as np

    try:
        frames, audio = decode(sample["video"], sample["silent"])
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    n = len(frames) * 2
    if audio is not None:
        n = min(n, len(audio) // style.FRAME)
        if not len(audio) or np.mean(audio**2) < 1e-5:
            return None
    if n < 36:
        return None
    observations, landmarks = [], None
    for i, frame in enumerate(frames):
        # Re-detect often to reject ambiguous subjects and reset drift.
        motion, landmarks = observe(frame, None if i % 6 == 0 else landmarks)
        if motion is None:
            return None
        pose, exp = motion
        expression = exp.reshape(21, 3)[list(style.EXPRESSION)].ravel()
        observations.append(np.concatenate([pose, expression]))
    raw = np.asarray(observations)
    if not np.isfinite(raw).all() or np.max(np.abs(raw[:, :3])) > 50:
        return None
    # Relative movement, not the person's resting face or the camera angle.
    raw = (raw - np.median(raw, axis=0)) / style.LIMITS
    aligned = np.stack([np.interp(np.arange(n), np.arange(len(raw))*2, channel) for channel in raw.T], 1)
    targets = np.clip(aligned, -1, 1).astype(np.float32)
    if np.std(targets, axis=0).max() < .02:
        return None
    features = style.acoustic(audio[:n*style.FRAME]) if audio is not None else np.zeros((n, 8), np.float32)
    return features, targets


def train(folder, job, observe, style, torch, device):
    import numpy as np

    spoken, held, gestures, rejected = [], [], [], []
    previous = set(job["previous_keys"])
    total = added = 0.
    phrases = {True: set(), False: set()}
    cache = folder.parent / "tracks"
    staged = folder / "tracks"
    staged.mkdir()
    for sample in job["samples"]:
        sha = sample["sha"]
        if not re.fullmatch("[a-f0-9]{64}", sha) or hashlib.sha256(Path(sample["video"]).read_bytes()).hexdigest() != sha:
            raise ValueError("video changed")
        name = sha + ".npz"
        if (cache / name).is_file():
            with np.load(cache / name, allow_pickle=False) as data:
                pair = data["features"], data["targets"]
        else:
            pair = measure(sample, observe, style)
            if pair is not None:
                np.savez(staged / name, features=pair[0], targets=pair[1])
        if pair is None:
            rejected.append(sha)
        elif sample["silent"]:
            gestures.append(pair[1])
        else:
            split = held if sample["holdout"] else spoken
            split.append((style.context(pair[0]), pair[1]))
            phrases[sample["holdout"]].add(sample["phrase"])
            total += sample["seconds"]
            if sample["key"] not in previous:
                added += sample["seconds"]
    report = dict(tested=len(held), rejected=rejected, trained=len(spoken), gestures=len(gestures))
    first, increment = job["goals"]
    if (len(phrases[True]) < 3 or len(phrases[False]) < 8 or round(total, 3) < first
            or (previous and round(added, 3) < increment)):
        return dict(report, insufficient=True)
    weights = style.fit(spoken, gestures, torch, device)
    path = folder / "motion.json"
    path.write_text(json.dumps({"version":1, "weights":weights.tolist()}, allow_nan=False), encoding="utf-8")
    before = style.error(held, np.zeros_like(weights))
    if job.get("previous"):
        before = min(before, style.error(held, style.load(Path(job["previous"]))))
    return dict(report, before=before, after=style.error(held, style.load(path)))


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    guard(folder, job["uuid"])
    import torch

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    if torch.cuda.device_count() != 1 or torch.cuda.get_device_name(0) != "NVIDIA GeForce RTX 5060 Ti":
        raise RuntimeError("GPU required")
    if str(torch.cuda.get_device_properties(0).uuid).lower().removeprefix("gpu-") != job["uuid"][4:]:
        raise RuntimeError("wrong GPU")
    torch.cuda.set_per_process_memory_fraction(.70, 0)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import avatar_ditto
    import motion_style

    observe = extractor(Path(job["ditto"]), avatar_ditto, torch)
    result = train(folder, job, observe, motion_style, torch, "cuda")
    (folder / "result.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
