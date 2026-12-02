# -*- coding: utf-8 -*-
"""Banc mega-scenes : lanceur du VRAI serveur LuxCore, avec mesures.

Branche par CLARISSE_LUX_SERVER_SCRIPT (prise de banc du layer). Il :
  - redirige le journal du serveur (--log) vers MEGA_SERVER_LOG, pour ne pas
    melanger avec les autres sessions qui ecrivent %APPDATA%\\...\\luxcore_server.log ;
  - releve toutes les ~1 s la RAM du processus (octets prives, pic de travail)
    et sa VRAM dediee (compteur Windows « GPU Process Memory », seule mesure
    par processus sous WDDM : nvidia-smi y rend N/A), pics dans MEGA_SERVER_STATS ;
  - execute luxcore/server/lux_server.py tel quel (runpy), sans le modifier.
"""
import ctypes
import ctypes.wintypes
import json
import os
import runpy
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REAL = os.path.join(os.path.dirname(os.path.dirname(HERE)), "luxcore", "server", "lux_server.py")
STATS = os.environ.get("MEGA_SERVER_STATS")
LOG = os.environ.get("MEGA_SERVER_LOG")


class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def memory():
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD]
    ctypes.windll.psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PrivateUsage / 1048576.0, pmc.PeakWorkingSetSize / 1048576.0


def vram_mb(pid):
    try:
        out = subprocess.run(["typeperf", r"\GPU Process Memory(pid_%d*)\Dedicated Usage" % pid, "-sc", "1"],
                             capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
        rows = [l for l in out.splitlines() if l.startswith('"') and "PDH-CSV" not in l]
        vals = [float(v.strip('"')) for v in rows[0].split(",")[1:] if v.strip('"')]
        return sum(vals) / 1048576.0
    except Exception:  # noqa
        return -1.0


PEAK = {"pid": os.getpid(), "ram_private_mb": 0.0, "ram_peak_ws_mb": 0.0, "vram_mb": 0.0,
        "ram_samples": 0, "vram_samples": 0, "t0": time.time(), "vram_timeline": []}
LOCK = threading.Lock()


def dump():
    if not STATS:
        return
    with LOCK:
        try:
            with open(STATS + ".tmp", "w") as f:
                json.dump(PEAK, f)
            os.replace(STATS + ".tmp", STATS)
        except OSError:
            pass


def ram_sampler():
    """RAM : appel ctypes, toutes les 0,2 s."""
    while True:
        priv, ws = memory()
        with LOCK:
            PEAK["ram_private_mb"] = max(PEAK["ram_private_mb"], priv)
            PEAK["ram_peak_ws_mb"] = max(PEAK["ram_peak_ws_mb"], ws)
            PEAK["ram_samples"] += 1
        dump()
        time.sleep(0.2)


def vram_sampler():
    """VRAM : typeperf prend ~1 s par mesure ; on enchaine."""
    pid = os.getpid()
    while True:
        v = vram_mb(pid)
        with LOCK:
            PEAK["vram_mb"] = max(PEAK["vram_mb"], v)
            PEAK["vram_samples"] += 1
            PEAK["vram_timeline"].append([round(time.time() - PEAK["t0"], 1), round(v)])
            PEAK["vram_timeline"] = PEAK["vram_timeline"][-400:]
        dump()


args = sys.argv[1:]
if LOG:
    if "--log" in args:
        args[args.index("--log") + 1] = LOG
    else:
        args += ["--log", LOG]
sys.argv = [REAL] + args
sys.path.insert(0, os.path.dirname(REAL))
threading.Thread(target=ram_sampler, daemon=True).start()
threading.Thread(target=vram_sampler, daemon=True).start()
runpy.run_path(REAL, run_name="__main__")
