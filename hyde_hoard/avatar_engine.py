"""Start and stop the avatar worker as a child process with the engine's own interpreter."""

import os
from pathlib import Path
from secrets import token_urlsafe
import socket
import subprocess
import threading
import time

import httpx

from .avatar import AvatarLink
from .hoard_link.atomic import write_bytes_atomic

WORKER = Path(__file__).with_name("avatar_worker.py")
TUNING_NAMES = ("STEPS", "SIZE", "EVERY", "ADAPT")
_FLAGS = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
          if os.name == "nt" else 0)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AvatarEngine:
    """One worker process owned by Hyde: loopback only, own token, stopped with Hyde."""

    def __init__(self, data_dir: Path, python: str, engine: str = "numbered", *, reference: str | None = None,
                 gpu: str | None = None, engine_root: str | None = None, startup_timeout: float = 180,
                 transport=None, tuning: dict | None = None):
        if not Path(python).is_file():
            raise ValueError("The avatar interpreter does not exist.")
        if engine != "numbered" and not Path(engine).is_file():
            raise ValueError("The avatar engine file does not exist.")
        if engine_root is not None and not Path(engine_root).is_dir():
            raise ValueError("The avatar engine folder does not exist.")
        self.data_dir = Path(data_dir)
        self.python = str(python)
        self.primary = engine
        self.engine = engine  # the selected one: the primary engine or the numbered fallback
        self.reference = reference
        self.gpu = gpu
        self.engine_root = engine_root
        # Speed settings for the real engine (STEPS, SIZE, EVERY); the engine checks the ranges itself.
        self.tuning = {name: str(value) for name, value in (tuning or {}).items() if name in TUNING_NAMES}
        self.token: str | None = None
        self.engine_state: dict | None = None
        self.detail: str | None = None
        self.startup_timeout = startup_timeout
        self.transport = transport
        self.token_file = self.data_dir / "avatar-worker-token"
        self.log_file = self.data_dir / "avatar-worker.log"
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self.port: int | None = None
        self.state = "stopped"
        self.reason: str | None = None
        self.deadline: float | None = None  # the start, warming included, must end by then

    @classmethod
    def from_env(cls, data_dir: Path):
        python = os.environ.get("HYDE_AVATAR_PYTHON", "").strip()
        if not python:
            return None
        return cls(data_dir, python, os.environ.get("HYDE_AVATAR_ENGINE", "numbered").strip() or "numbered",
                   reference=os.environ.get("HYDE_AVATAR_REFERENCE") or None,
                   gpu=os.environ.get("HYDE_AVATAR_GPU") or None,
                   engine_root=os.environ.get("HYDE_AVATAR_ENGINE_ROOT") or None,
                   tuning={name: os.environ[f"HYDE_AVATAR_{name}"].strip() for name in TUNING_NAMES
                           if os.environ.get(f"HYDE_AVATAR_{name}", "").strip()})

    @staticmethod
    def _name(engine: str) -> str:
        return "numbered" if engine == "numbered" else Path(engine).stem

    def name(self) -> str:
        return self._name(self.engine)

    def status(self) -> dict:
        with self.lock:
            self._reap()
            self._refresh()
            return self.status_locked()

    def status_locked(self) -> dict:
        result = {"state": self.state, "engine": self.name()}
        if self.reason:
            result["reason"] = self.reason
        if self.detail and self.state == "failed":
            result["detail"] = self.detail
        if self.primary != "numbered":
            # The numbered engine stays selectable as a fallback next to the real one.
            result["choices"] = [self._name(self.primary), "numbered"]
        if self.engine_state and self.engine_state.get("warm_seconds") is not None:
            result["warm_seconds"] = self.engine_state["warm_seconds"]
        return result

    def _reap(self) -> None:
        if (self.process is not None and self.process.poll() is not None
                and self.state in ("running", "starting", "warming")):
            self.state, self.reason = "failed", "worker_exited"
            self.process = None
            self.detail = self._last_log_line()

    def _environment(self) -> dict:
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("HYDE_", "HOARD_", "BOLTAGON_", "CYRANO_", "DORIAN_", "AVATAR_"))}
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONUTF8": "1"})
        if self.engine != "numbered":  # the numbered test engine runs on the CPU with no engine settings
            if self.gpu:
                env.update({"CUDA_VISIBLE_DEVICES": self.gpu, "CUDA_DEVICE_ORDER": "PCI_BUS_ID",
                            "AVATAR_REQUIRE_GPU": "1"})
            if self.engine_root:
                env["AVATAR_ENGINE_ROOT"] = str(self.engine_root)
            env.update({f"AVATAR_{name}": value for name, value in self.tuning.items()})
        return env

    def _health(self) -> dict | None:
        try:
            with httpx.Client(timeout=2, trust_env=False, transport=self.transport) as client:
                response = client.get(f"http://127.0.0.1:{self.port}/api/health",
                                      headers={"Authorization": f"Bearer {self.token}"})
                body = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if response.status_code != 200 or not isinstance(body, dict) or body.get("service") != "hyde-avatar-worker":
            return None
        return body

    def _apply(self, health: dict) -> None:
        """Move between warming, running and failed from what the worker says about its engine."""
        engine_state = health.get("engine_state")
        engine_state = engine_state if isinstance(engine_state, dict) else {"state": "ready"}
        self.engine_state = engine_state
        if engine_state.get("state") == "ready":
            self.state, self.reason = "running", None
        elif engine_state.get("state") == "failed":
            self._terminate()
            self.state, self.reason = "failed", "engine_failed"
            detail = engine_state.get("detail")
            self.detail = detail[:300] if isinstance(detail, str) else None
        else:
            self.state, self.reason = "warming", None

    def _refresh(self) -> None:
        # While running too: an engine that reports failed (for example a stage that never ends) is ended here, so
        # the owner sees why and can start it again.
        if self.state not in ("warming", "running") or self.process is None:
            return
        health = self._health()
        if health is not None:
            self._apply(health)
        if self.state == "warming" and self.deadline is not None and time.monotonic() > self.deadline:
            # A load that hangs without failing must not hold the card and the panel forever.
            self._terminate()
            self.state, self.reason = "failed", "startup_timeout"

    def start(self, choice: str | None = None) -> dict:
        with self.lock:
            self._reap()
            wanted = "numbered" if choice == "numbered" else self.primary
            if wanted != self.engine:
                self._terminate()
                self.engine, self.state, self.reason, self.engine_state = wanted, "stopped", None, None
            if self.state in ("running", "warming"):
                return self.status_locked()
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.token = token_urlsafe(32)
            write_bytes_atomic(self.token_file, self.token.encode("ascii"), mode=0o600)
            self.port = free_port()
            command = [self.python, "-I", "-B", str(WORKER), "--port", str(self.port),
                       "--token-file", str(self.token_file), "--engine", self.engine,
                       "--parent-pid", str(os.getpid())]
            if self.reference and self.engine != "numbered":
                command += ["--reference", self.reference]
            self.state, self.reason, self.engine_state, self.detail = "starting", None, None, None
            with open(self.log_file, "ab") as log:
                self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                                cwd=str(self.data_dir), env=self._environment(),
                                                creationflags=_FLAGS, close_fds=True)
            deadline = self.deadline = time.monotonic() + self.startup_timeout
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    self.state, self.reason, self.process = "failed", "worker_exited", None
                    self.detail = self._last_log_line()
                    return self.status_locked()
                health = self._health()
                if health is not None:
                    # A model that is still loading answers "warming"; the panel polls until it is ready.
                    self._apply(health)
                    return self.status_locked()
                time.sleep(0.2)
            self._terminate()
            self.state, self.reason = "failed", "startup_timeout"
            return self.status_locked()

    def _terminate(self) -> None:
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        process.terminate()  # Only this PID: the worker has no children of its own to keep.
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)

    def _last_log_line(self) -> str | None:
        """The worker's last log line (usually the exception), so the owner sees why it stopped."""
        try:
            with open(self.log_file, "rb") as log:
                log.seek(max(0, log.seek(0, 2) - 4096))
                lines = [line.strip() for line in log.read().decode("utf-8", "replace").splitlines() if line.strip()]
        except OSError:
            return None
        return lines[-1][:300] if lines else None

    def stop(self) -> dict:
        with self.lock:
            self._terminate()
            self.state, self.reason, self.engine_state, self.detail = "stopped", None, None, None
            return self.status_locked()

    def link(self) -> AvatarLink | None:
        with self.lock:
            self._reap()  # no health call here: link() runs on the event loop; status() advances warming
            if self.state != "running" or self.port is None:
                return None
            return AvatarLink(f"http://127.0.0.1:{self.port}/api/avatar", self.token_file, transport=self.transport)


class MisconfiguredEngine:
    """Stands in when HYDE_AVATAR_* points at something missing: the panel says why, Hyde keeps working."""

    def __init__(self, detail: str, engine: str = "numbered"):
        self.detail = detail[:300]
        self.engine = engine

    def _status(self) -> dict:
        name = "numbered" if self.engine == "numbered" else Path(self.engine).stem
        return {"state": "failed", "engine": name, "reason": "engine_misconfigured", "detail": self.detail}

    def status(self) -> dict:
        return self._status()

    def start(self, choice: str | None = None) -> dict:
        return self._status()

    def stop(self) -> dict:
        return self._status()

    def link(self) -> None:
        return None
