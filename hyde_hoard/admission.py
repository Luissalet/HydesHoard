"""Admission and continuing supervision for interruptible, local GPU work."""

import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import httpx

RESERVE_MB = 13824
IDLE_SECONDS = 90


def host_counters():
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    idle, system, user = (ctypes.c_ulonglong() for _ in range(3))
    if not kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user)):
        return None
    memory = (ctypes.c_uint64 * 8)()
    memory[0] = ctypes.sizeof(memory)
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(memory)) or memory[2] < 16 * 1024**3:
        return None
    return idle.value, system.value + user.value


def telemetry():
    binary = shutil.which("nvidia-smi")
    if not binary:
        return {}
    rows = subprocess.check_output(
        [binary, "--query-gpu=index,name,uuid,memory.free,utilization.gpu,temperature.gpu",
         "--format=csv,noheader,nounits"], text=True, timeout=4, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    result = {}
    for line in rows.splitlines():
        index, name, uuid, free, load, temp = [s.strip() for s in line.split(",")]
        if name == "NVIDIA GeForce RTX 5060 Ti" and int(index) > 0 and re.fullmatch("GPU-[0-9a-f-]{36}", uuid):
            result[uuid] = (int(index), int(free), int(load), int(temp))
    return result


def eligible(state, devices, allowed, current=None):
    if (not state.get("ok") or state.get("inventory_status") != "ready" or state.get("queue") != []
            or not state.get("inventory")):
        return None
    for card in state["gpus"]:
        uuid, index = card["uuid"], card["index"]
        if (index <= 0 or uuid not in allowed or uuid not in devices or card.get("protected")
                or (current and (uuid, index) != current[:2])):
            continue
        physical, free, utilization, temp = devices[uuid]
        if physical != index or temp >= (80 if current else 64):
            continue
        leases = [item for item in state["leases"] if item.get("gpu") == index]
        if current:
            if not any(item["lease_id"] == current[2] and item["state"] == "granted" for item in leases):
                continue
            leases = [item for item in leases if item["lease_id"] != current[2]]
            if free < 1500:
                continue
        elif min(free, card["available_mb"]) < RESERVE_MB or utilization > 8:
            continue
        # The Hub can hold a small service reservation even while the device is idle.
        if any(item["owner"] != "hub-service" for item in leases) or sum(item["vram_mb"] for item in leases) > 512:
            continue
        return uuid, index
    return None


class Admission:
    def __init__(self, config):
        self.allowed = config["devices"]
        self.token = Path(config["hub_token_file"])
        self.last = self.candidate = None
        self.since = 0.

    def hub(self, action="", **data):
        url = "http://127.0.0.1:8810/api/lease" + action
        headers = {"Authorization": "Bearer " + self.token.read_text(encoding="utf-8-sig").strip()}
        with httpx.Client(timeout=3., trust_env=False, follow_redirects=False, headers=headers) as client:
            response = client.post(url, json=data) if action else client.get(url)
            return response.raise_for_status().json()

    def available(self, current=None):
        now = host_counters()
        last, self.last = self.last, now
        if not now or not last:
            return None
        elapsed = now[1] - last[1]
        if elapsed <= 0 or (now[0] - last[0]) / elapsed < (.28 if current else .60):
            return None
        return eligible(self.hub(), telemetry(), self.allowed, current)

    def reserve(self):
        card = self.available()
        if not card or self.candidate != card:
            self.candidate, self.since = card, time.monotonic()
            return None
        if time.monotonic() - self.since < IDLE_SECONDS:
            return None
        self.candidate = None
        uuid, index = card
        result = self.hub("/request", owner="hyde", purpose="interruptible speech training",
                          vram_mb=RESERVE_MB, gpu=index, ttl_s=120, wait=False, pid=os.getpid())
        lease = result["lease_id"]
        current = (uuid, index, lease)
        try:
            if (result.get("state") == "granted" and result.get("gpu") == index
                    and eligible(self.hub(), telemetry(), self.allowed, current)):
                return current
        except Exception:
            self.release(current)
            raise
        self.release(current)
        return None

    def renew(self, current):
        answer = self.hub("/renew", lease_id=current[2], ttl_s=120)
        return answer.get("state") == "granted" and answer.get("gpu") == current[1]

    def release(self, current):
        self.hub("/release", lease_id=current[2])
