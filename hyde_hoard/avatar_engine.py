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
from .hoard_link.atomic import read_json, write_bytes_atomic

WORKER = Path(__file__).with_name("avatar_worker.py")
TUNING_NAMES = ("STEPS", "SIZE", "EVERY", "ADAPT")
_FLAGS = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
          if os.name == "nt" else 0)
LEND_AFTER = 600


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
        self._probes = 0  # health probes issued, and the newest one whose answer was applied
        self._applied_probe = 0
        self.lock = threading.Lock()
        self._retiring: threading.Event | None = None
        self._operation = 0
        self.process: subprocess.Popen | None = None
        self.port: int | None = None
        self.state = "stopped"
        self.reason: str | None = None
        self.deadline: float | None = None  # the start, warming included, must end by then
        self.gate = self.lease = self.wake = None
        self.last_use = time.monotonic()
        self.lent_at = None

    @classmethod
    def from_env(cls, data_dir: Path):
        python = os.environ.get("HYDE_AVATAR_PYTHON", "").strip()
        if not python:
            return None
        return cls(data_dir, python, os.environ.get("HYDE_AVATAR_ENGINE", "numbered").strip() or "numbered",
                   reference=os.environ.get("HYDE_AVATAR_REFERENCE") or None,
                   gpu=os.environ.get("HYDE_AVATAR_GPU") or None,
                   startup_timeout=360 if os.environ.get("HYDE_AVATAR_CPU_LIMIT") else 180,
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
            process = self.process
            if process is None or self.state not in ("warming", "running"):
                return self.status_locked()
            port, token = self.port, self.token
            self._probes += 1
            probe = self._probes
        return self._publish_health(process, self._health(port, token), probe)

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
        if self.process is None or self._retiring is not None or self.process.poll() is None:
            return
        self.process = None
        if self.state in ("running", "starting", "warming"):
            self.state, self.reason = "failed", "worker_exited"
            self.detail = self._last_log_line()

    def _environment(self) -> dict:
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("HYDE_", "HOARD_", "BOLTAGON_", "CYRANO_", "DORIAN_", "AVATAR_"))}
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONUTF8": "1"})
        if self.engine != "numbered":  # the numbered test engine runs on the CPU with no engine settings
            if self.gpu:
                env.update({"CUDA_VISIBLE_DEVICES": self.gpu, "CUDA_DEVICE_ORDER": "PCI_BUS_ID",
                            "AVATAR_REQUIRE_GPU": "1"})
                if limit := os.environ.get("HYDE_AVATAR_CPU_LIMIT"):
                    env["AVATAR_CPU_LIMIT"] = limit
            if self.engine_root:
                env["AVATAR_ENGINE_ROOT"] = str(self.engine_root)
                learning = read_json(self.data_dir / "learning.json", {})
                if learning.get("motion_python") and learning.get("ditto") and learning.get("root"):
                    env["AVATAR_MOTION_DIR"] = learning["root"]
            env.update({f"AVATAR_{name}": value for name, value in self.tuning.items()})
        return env

    def _health(self, port: int | None, token: str | None) -> dict | None:
        try:
            with httpx.Client(timeout=2, trust_env=False, transport=self.transport) as client:
                response = client.get(f"http://127.0.0.1:{port}/api/health",
                                      headers={"Authorization": f"Bearer {token}"})
                body = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if response.status_code != 200 or not isinstance(body, dict) or body.get("service") != "hyde-avatar-worker":
            return None
        return body

    def _publish_health(self, process, health: dict | None, probe: int | None = None) -> dict:
        retirement = None
        with self.lock:
            # The probe may have completed after a stop or a new child's publication.
            if self.process is not process or self._retiring is not None:
                return self.status_locked()
            # Or after a newer probe of the same child: an older answer never overrides it (a stage that was
            # stuck may have ended since, and the engine is ready again).
            if probe is not None and health is not None:  # a probe with no answer says nothing
                if probe <= self._applied_probe:
                    self._reap()  # an ignored answer still reports a worker that has exited meanwhile
                    return self.status_locked()
                self._applied_probe = probe
            self._reap()
            if self.process is not process:
                return self.status_locked()
            if health is not None:
                engine_state = health.get("engine_state")
                engine_state = engine_state if isinstance(engine_state, dict) else {"state": "ready"}
                if engine_state.get("state") == "ready":
                    if self.state != "running":
                        self.last_use = time.monotonic()
                    self.engine_state = engine_state
                    self.state, self.reason = "running", None
                elif engine_state.get("state") == "failed":
                    self.engine_state = engine_state
                    self.state, self.reason = "failed", "engine_failed"
                    detail = engine_state.get("detail")
                    self.detail = detail[:300] if isinstance(detail, str) else None
                    retirement = self._begin_retirement_locked()
                elif self.state != "running":
                    self.engine_state = engine_state
                    self.state, self.reason = "warming", None
            if (self.state in ("starting", "warming") and self.deadline is not None
                    and time.monotonic() >= self.deadline):
                # Stop a load that hung without reporting an error.
                self.state, self.reason = "failed", "startup_timeout"
                retirement = self._begin_retirement_locked()
            status = self.status_locked()
        if retirement is not None:
            self._finish_retirement(*retirement)
        return status

    def _spawn_locked(self, wanted: str):
        self.engine = wanted
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token = token_urlsafe(32)
        write_bytes_atomic(self.token_file, self.token.encode("ascii"), mode=0o600)
        self.port = free_port()
        command = [self.python, "-I", "-B", str(WORKER), "--port", str(self.port),
                   "--token-file", str(self.token_file), "--engine", self.engine,
                   "--parent-pid", str(os.getpid())]
        if self.reference and self.engine != "numbered":
            command += ["--reference", self.reference]
        self.lease = None
        if self.gate and wanted != "numbered":
            try:
                self.lease = self.gate.avatar(self.gpu)
            except Exception:
                pass  # An offline Hub must never turn into an unmanaged start.
            if not self.lease:
                return None
        try:
            with open(self.log_file, "ab") as log:
                self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                                cwd=str(self.data_dir), env=self._environment(),
                                                creationflags=_FLAGS, close_fds=True)
            if self.lease:
                self.gate.bind(self.lease, self.process.pid)
        except Exception:
            if self.process is not None:
                self._terminate(self.process)
                self.process = None
            if self.lease:
                lease, self.lease = self.lease, None
                self.gate.release(lease)
            raise
        self.state, self.reason, self.engine_state, self.detail = "starting", None, None, None
        self.deadline = time.monotonic() + self.startup_timeout
        return self.process, self.port, self.token, self.deadline

    def start(self, choice: str | None = None, *, resume=False) -> dict:
        wanted = "numbered" if choice == "numbered" else self.primary
        with self.lock:
            if resume:
                if self.state != "returning":
                    return self.status_locked()
            else:
                self._use_locked()
                if (wanted != "numbered" and self.gate and self.gpu and self.gate.training_uuid == self.gpu
                        and self.state in ("stopped", "failed")):
                    self.state, self.reason, self.lent_at = "returning", None, time.monotonic()
                    self.wake.set()
                if self.state == "returning" and wanted == self.primary:
                    return self.status_locked()
                self.lent_at = None
            self._operation += 1
            operation = self._operation
        while True:
            with self.lock:
                if operation != self._operation:
                    return self.status_locked()
                self._reap()
                pending = self._retiring
                retirement = None
                if pending is None:
                    if self.process is None:
                        spawned = self._spawn_locked(wanted)
                        if not spawned:
                            if not resume:
                                self.state, self.reason = "failed", "card_unavailable"
                            return self.status_locked()
                        self.lent_at = None
                        process, port, token, deadline = spawned
                        if resume:
                            self.state = "warming"
                            return self.status_locked()
                        break
                    if wanted == self.engine and self.state in ("starting", "warming", "running"):
                        return self.status_locked()
                    retirement = self._begin_retirement_locked()
                    self._reset_locked()
            if retirement is not None:
                self._finish_retirement(*retirement)
            else:
                pending.wait()  # A previous worker must release the card before a new child starts.

        # A warming reply is enough to return to the page. It will poll until the model is ready.
        while time.monotonic() < deadline:
            with self.lock:
                self._reap()
                if self.process is not process or self.state != "starting":
                    return self.status_locked()
            health = self._health(port, token)
            if health is not None:
                return self._publish_health(process, health)
            time.sleep(0.2)
        return self._publish_health(process, None)

    def _reset_locked(self) -> None:
        self.state, self.reason, self.engine_state, self.detail = "stopped", None, None, None
        self.deadline = None

    def _begin_retirement_locked(self):
        if self.process is None or self._retiring is not None:
            return None
        self._retiring = threading.Event()
        return self.process, self._retiring

    def _finish_retirement(self, process, finished: threading.Event) -> None:
        try:
            # Ask the interpreter itself to exit first. On Windows the Popen PID can be its venv
            # launcher, which holds the Hub lease until the interpreter has actually exited.
            if self.token and self.port and process.poll() is None:
                try:
                    with httpx.Client(timeout=1, trust_env=False, transport=self.transport) as client:
                        res = client.post(f"http://127.0.0.1:{self.port}/api/shutdown",
                                          headers={"Authorization": f"Bearer {self.token}"}, json={})
                    if res.status_code == 200:
                        process.wait(timeout=3)
                except (httpx.HTTPError, OSError, subprocess.TimeoutExpired):
                    pass
            self._terminate(process)
        finally:
            with self.lock:
                if self.process is process and process.poll() is not None:
                    self.process = None
                self._retiring = None
                finished.set()

    @staticmethod
    def _terminate(process) -> None:
        if process.poll() is not None:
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
            self._operation += 1
            if self.lent_at is not None:
                self.lent_at = None
                self.wake.set()
            retirement = self._begin_retirement_locked()
            pending = self._retiring if retirement is None else None  # another stop is already retiring it
            self._reset_locked()
            status = self.status_locked()
        if retirement is not None:
            self._finish_retirement(*retirement)
        elif pending is not None:
            pending.wait()  # answer "stopped" only once the worker has really exited
        return status

    def _use_locked(self):
        self.last_use = time.monotonic()
        if self.state == "lent":
            self.state = "returning"
            self.wake.set()

    def foreground(self):
        with self.lock:
            self._use_locked()

    def lend_idle(self):
        with self.lock:
            if (self.state != "running" or self.engine != self.primary or self._retiring
                    or not self.lease or time.monotonic() - self.last_use < LEND_AFTER
                    or not self.gate.can_lend(self.lease, self.process.pid)):
                return False
            process, port, token = self.process, self.port, self.token
        health = self._health(port, token)
        if not health or health.get("busy") is not False or health.get("engine_state", {}).get("state") != "ready":
            return False
        with self.lock:
            if (self.process is not process or self.state != "running" or self._retiring
                    or self.wake.is_set() or time.monotonic() - self.last_use < LEND_AFTER):
                return False
            self._operation += 1
            retirement = self._begin_retirement_locked()
            self._reset_locked()
            self.state, self.lent_at = "lent", time.monotonic()
        self._finish_retirement(*retirement)
        return True

    def reclaim(self):
        with self.lock:
            if self.state == "lent":
                self.state = "returning"
            return self.state == "returning"

    def link(self) -> AvatarLink | None:
        with self.lock:
            self._use_locked()
            self._reap()  # status() advances warming; link() only reads the published state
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
