"""Personal motion on Ditto's 25 Hz clock. Shared by the isolated fitter and live avatar."""

import json
from pathlib import Path
import re

import numpy as np


# Ditto drives mouth points 6, 12, 14, 17, 19, 20. Leave them completely untouched.
EYES = (11, 13, 15, 16, 18)
LIPS = (6, 12, 14, 17, 19, 20)
EXPRESSION = EYES + tuple(i for i in range(21) if i not in EYES + LIPS)
LIMITS = np.array([4., 5., 3.] + [.008] * 15 + [.003] * 30, dtype=np.float32)
FRAME = 640
LAGS = (0, 2, 5, 10, 20)
INPUTS = 8 * len(LAGS)
OUTPUTS = len(LIMITS)


def acoustic(audio):
    """Causal observations per 40 ms, identical for streaming and training."""
    frames = np.asarray(audio, dtype=np.float32).reshape(-1, FRAME)
    energy = np.sqrt(np.mean(frames**2, axis=1))
    volume = np.clip((np.log10(energy + 1e-6) + 3.2) / 2.5, 0., 1.)
    magnitude = np.abs(np.fft.rfft(frames * np.hanning(FRAME), axis=1))
    bands = np.stack([band.sum(axis=1) for band in np.split(magnitude[:, 2:], [6, 14, 34, 86], axis=1)], 1)
    bands *= (volume / (bands.sum(axis=1) + 1e-6))[:, None]
    # Normalized autocorrelation picks the periodicity of voiced syllables.
    spectrum = np.fft.rfft(frames - frames.mean(1, keepdims=True), n=1280, axis=1)
    corr = np.fft.irfft(spectrum * spectrum.conj(), axis=1)
    lag = np.argmax(corr[:, 40:235], axis=1) + 40
    voiced = np.clip(corr[np.arange(len(frames)), lag] / (corr[:, 0] + 1e-6), 0, 1) * volume
    return np.column_stack((volume, voiced, voiced * (40 / lag), bands)).astype(np.float32)


def context(features):
    return np.concatenate([np.pad(features, ((k, 0), (0, 0)))[:len(features)] for k in LAGS], 1)


def fit(spoken, gestures, torch, device):
    """Fit a low-rank motion basis and a regularized temporal regression entirely on the admitted device."""
    tensor = lambda x: torch.as_tensor(x, device=device, dtype=torch.float32)
    x = tensor(np.concatenate([pair[0] for pair in spoken]))
    y = tensor(np.concatenate([pair[1] for pair in spoken]))
    # Silent gestures describe which facial movements co-occur. They are never paired with invented speech.
    shapes = y.T @ y / len(y)
    if gestures:
        g = tensor(np.concatenate(gestures))
        shapes = shapes + .35 * (g.T @ g / len(g))
    _, axes = torch.linalg.eigh(shapes)
    basis = axes[:, -8:]
    # Zero input means zero offset. Refit from all retained examples so withdrawal is reversible.
    gram = x.T @ x / len(x)
    weights = torch.linalg.solve(gram + .0005 * torch.eye(INPUTS, device=device),
                                 x.T @ y @ basis / len(x)) @ basis.T
    result = weights.detach().cpu().numpy()
    if not np.isfinite(result).all():
        raise ValueError("motion weights")
    return result


def predict(features, weights, previous):
    # Bound and ease all offsets before adding them to the existing renderer.
    raw = np.clip(features @ weights, -1., 1.)
    for i, frame in enumerate(raw):
        previous = .68 * previous + .32 * frame
        raw[i] = previous
    return raw


def error(takes, weights):
    """Per-take normalized RMSE balancing head pose, eyes and remaining non-mouth points."""
    errors = []
    for features, truth in takes:
        predicted = predict(features, weights, np.zeros(OUTPUTS, dtype=np.float32))
        residual = (truth - predicted)**2
        errors.append(np.sqrt(.5 * residual[:, :3].mean() + .3 * residual[:, 3:18].mean()
                              + .2 * residual[:, 18:].mean()))
    return float(np.mean(errors))


def load(path):
    if path.stat().st_size > 100_000:
        raise ValueError("oversized motion model")
    raw = json.loads(path.read_text(encoding="utf-8"))
    weights = np.asarray(raw["weights"], dtype=np.float32)
    if (raw["version"] != 1 or weights.shape != (INPUTS, OUTPUTS)
            or not np.isfinite(weights).all() or np.max(np.abs(weights)) > 100):
        raise ValueError("invalid motion model")
    return weights


class Controls(dict):
    """Ditto reads ctrl_info.get(frame_index) from its audio-to-motion thread."""

    def __init__(self, weights):
        super().__init__()
        self.weights = weights
        self.pending = np.empty(0, dtype=np.float32)
        self.recent = np.zeros((max(LAGS), 8), dtype=np.float32)
        self.last = np.zeros(OUTPUTS, dtype=np.float32)
        self.index = 0

    def feed(self, audio, final=False):
        buffered = np.concatenate((self.pending, audio))
        if final and len(buffered) % FRAME:
            buffered = np.pad(buffered, (0, -len(buffered) % FRAME))
        n = len(buffered) // FRAME
        self.pending = buffered[n*FRAME:]
        if not n:
            return
        recent = np.vstack((self.recent, acoustic(buffered[:n*FRAME])))
        self.recent = recent[-max(LAGS):].copy()
        values = predict(context(recent)[-n:], self.weights, self.last)
        self.last = values[-1].copy()
        for row in values * LIMITS:
            exp = np.zeros((21, 3), dtype=np.float32)
            exp[list(EXPRESSION)] = row[3:].reshape(-1, 3)
            self[self.index] = dict(delta_pitch=row[0], delta_yaw=row[1], delta_roll=row[2],
                                    delta_exp=exp.reshape(1, 63))
            self.index += 1


def active(root, preview=False):
    """Check once per reply. Missing, retired or unreadable weights mean normal Ditto."""
    try:
        index = json.loads((Path(root) / "active.json").read_text(encoding="utf-8"))
        revision = index["motion"]["id"]
        if not preview and not index["motion"].get("enabled", True):
            return {}
        if re.fullmatch("[0-9a-f]{32}", revision):
            folder = Path(root) / revision
            if folder.resolve().parent == Path(root).resolve():
                return Controls(load(folder / "motion.json"))
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        pass
    return {}
