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
_FLAGS = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
          if os.name == "nt" else 0)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AvatarEngine:
    """One worker process owned by Hyde: loopback only, own token, stopped with Hyde."""

    def __init__(self, data_dir: Path, python: str, engine: str = "numbered", *, reference: str | None = None,
                 gpu: str | None = None, startup_timeout: float = 180, transport=None):
        if not Path(python).is_file():
            raise ValueError("The avatar interpreter does not exist.")
        if engine != "numbered" and not Path(engine).is_file():
            raise ValueError("The avatar engine file does not exist.")
        self.data_dir = Path(data_dir)
        self.python = str(python)
        self.engine = engine
        self.reference = reference
        self.gpu = gpu
        self.startup_timeout = startup_timeout
        self.transport = transport
        self.token_file = self.data_dir / "avatar-worker-token"
        self.log_file = self.data_dir / "avatar-worker.log"
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self.port: int | None = None
        self.state = "stopped"
        self.reason: str | None = None

    @classmethod
    def from_env(cls, data_dir: Path):
        python = os.environ.get("HYDE_AVATAR_PYTHON", "").strip()
        if not python:
            return None
        return cls(data_dir, python, os.environ.get("HYDE_AVATAR_ENGINE", "numbered").strip() or "numbered",
                   reference=os.environ.get("HYDE_AVATAR_REFERENCE") or None,
                   gpu=os.environ.get("HYDE_AVATAR_GPU") or None)

    def name(self) -> str:
        return "numbered" if self.engine == "numbered" else Path(self.engine).stem

    def status(self) -> dict:
        with self.lock:
            self._reap()
            return {"state": self.state, "engine": self.name(), **({"reason": self.reason} if self.reason else {})}

    def _reap(self) -> None:
        if self.process is not None and self.process.poll() is not None and self.state in ("running", "starting"):
            self.state, self.reason = "failed", "worker_exited"
            self.process = None

    def _environment(self) -> dict:
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("HYDE_", "HOARD_", "BOLTAGON_", "CYRANO_", "DORIAN_"))}
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONUTF8": "1"})
        if self.gpu:
            env["CUDA_VISIBLE_DEVICES"] = self.gpu
        return env

    def _healthy(self, token: str) -> bool:
        try:
            with httpx.Client(timeout=2, trust_env=False, transport=self.transport) as client:
                response = client.get(f"http://127.0.0.1:{self.port}/api/health",
                                      headers={"Authorization": f"Bearer {token}"})
                return response.status_code == 200 and response.json().get("service") == "hyde-avatar-worker"
        except (httpx.HTTPError, ValueError):
            return False

    def start(self) -> dict:
        with self.lock:
            self._reap()
            if self.state == "running":
                return {"state": self.state, "engine": self.name()}
            self.data_dir.mkdir(parents=True, exist_ok=True)
            token = token_urlsafe(32)
            write_bytes_atomic(self.token_file, token.encode("ascii"), mode=0o600)
            self.port = free_port()
            command = [self.python, "-I", "-B", str(WORKER), "--port", str(self.port),
                       "--token-file", str(self.token_file), "--engine", self.engine,
                       "--parent-pid", str(os.getpid())]
            if self.reference:
                command += ["--reference", self.reference]
            self.state, self.reason = "starting", None
            with open(self.log_file, "ab") as log:
                self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                                cwd=str(self.data_dir), env=self._environment(),
                                                creationflags=_FLAGS, close_fds=True)
            deadline = time.monotonic() + self.startup_timeout
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    self.state, self.reason, self.process = "failed", "worker_exited", None
                    return self.status_locked()
                if self._healthy(token):
                    self.state = "running"
                    return self.status_locked()
                time.sleep(0.2)
            self._terminate()
            self.state, self.reason = "failed", "startup_timeout"
            return self.status_locked()

    def status_locked(self) -> dict:
        return {"state": self.state, "engine": self.name(), **({"reason": self.reason} if self.reason else {})}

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

    def stop(self) -> dict:
        with self.lock:
            self._terminate()
            self.state, self.reason = "stopped", None
            return self.status_locked()

    def link(self) -> AvatarLink | None:
        with self.lock:
            self._reap()
            if self.state != "running" or self.port is None:
                return None
            return AvatarLink(f"http://127.0.0.1:{self.port}/api/avatar", self.token_file, transport=self.transport)
