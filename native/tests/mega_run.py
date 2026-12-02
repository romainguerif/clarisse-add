# -*- coding: utf-8 -*-
"""Banc mega-scenes : LayerLux + vrai serveur LuxCore contre le raytracer natif.

    python tests/mega_run.py [cas ...]          (Python 3.13)

Sans argument : tous les cas de CASES. Pour chaque cas et chaque moteur, lance
cnode sur mega_scene.py, avec le vrai serveur derriere mega_server_wrap.py, et
rassemble dans native/build/mega_out/<cas>_<moteur>/ :
  result.json (temps, RAM cnode), server_stats.json (RAM/VRAM du serveur),
  server.log (journal du serveur), layer.log (lignes du layer pour ce cas),
  cnode.log. Resume dans native/build/mega_out/summary.jsonl.
cnode (et son arbre de processus, donc le serveur) est tue par PID au-dela du
delai -- jamais par nom.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.dirname(HERE)
CLARISSE = r"C:\Program Files\Isotropix\Clarisse 5.0 SP14\Clarisse"
OUT = os.path.join(NATIVE, "build", "mega_out")
LAYER_LOG = os.path.join(os.environ["APPDATA"], "Isotropix", "Clarisse", "luxcore_layer.log")

# nom : (niveaux, spans du prototype, spans de la grille unique, delai s)
CASES = {
    "base":        ("1", 22, 0, 300),
    "i1e4_p1k":    ("10000", 22, 0, 600),
    "i1e5_p1k":    ("100000", 22, 0, 900),
    "i1e6_p1k":    ("1000000", 22, 0, 1200),
    "i1e7_p1k":    ("10000000", 22, 0, 1800),
    "i1e4_p100k":  ("10000", 224, 0, 900),
    "i1e5_p100k":  ("100000", 224, 0, 1200),
    "nest2_1e6":   ("1000,1000", 22, 0, 1200),
    "nest3_1e6":   ("100,100,100", 22, 0, 1200),
    "nest3_1e7":   ("100,100,1000", 22, 0, 1800),
    "u1m":         ("", 22, 707, 600),
    "u4m":         ("", 22, 1414, 900),
    "u16m":        ("", 22, 2828, 1200),
    "u32m":        ("", 22, 4000, 1800),
}


def gpu_used_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return -1


def run_case(case, engine):
    levels, proto, unique, timeout = CASES[case]
    d = os.path.join(OUT, "%s_%s" % (case, engine))
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    env = dict(os.environ, MEGA_OUT=d, MEGA_CASE=case, MEGA_ENGINE=engine, MEGA_LEVELS=levels,
               MEGA_PROTO=str(proto), MEGA_UNIQUE=str(unique),
               MEGA_SERVER_LOG=os.path.join(d, "server.log"),
               MEGA_SERVER_STATS=os.path.join(d, "server_stats.json"),
               CLARISSE_LUX_SERVER_SCRIPT=os.path.join(HERE, "mega_server_wrap.py"))
    env.pop("CLARISSE_LUX_CNODE_INTERACTIVE", None)   # rendu final bloquant, comme en batch
    log_start = os.path.getsize(LAYER_LOG) if os.path.isfile(LAYER_LOG) else 0
    gpu0 = gpu_used_mb()
    gpu_peak = [gpu0]
    stop = threading.Event()

    def watch_gpu():
        while not stop.is_set():
            gpu_peak[0] = max(gpu_peak[0], gpu_used_mb())
            stop.wait(1.0)

    threading.Thread(target=watch_gpu, daemon=True).start()
    cmd = [os.path.join(CLARISSE, "cnode.exe"), os.path.join(HERE, "empty.project"),
           "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
           "-script", os.path.join(HERE, "mega_scene.py"), "-log_width", "0"]
    t0 = time.time()
    with open(os.path.join(d, "cnode.log"), "wb") as f:
        proc = subprocess.Popen(cmd, cwd=CLARISSE, env=env, stdout=f, stderr=subprocess.STDOUT)
        killed = False
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.call(["taskkill", "/F", "/T", "/PID", str(proc.pid)])
            rc, killed = "tue apres %d s" % timeout, True
    wall = time.time() - t0
    stop.set()

    r = {}
    p = os.path.join(d, "result.json")
    if os.path.isfile(p):
        r = json.load(open(p, encoding="utf-8"))
    r.update({"case": case, "engine": engine, "cnode_rc": rc, "killed": killed, "wall_s": round(wall, 1),
              "gpu_total_before_mb": gpu0, "gpu_total_peak_mb": gpu_peak[0]})
    sp = os.path.join(d, "server_stats.json")
    if os.path.isfile(sp):
        s = json.load(open(sp))
        r["server_ram_private_mb"] = round(s["ram_private_mb"])
        r["server_ram_peak_ws_mb"] = round(s["ram_peak_ws_mb"])
        r["server_vram_mb"] = round(s["vram_mb"])
    # lignes du layer pour ce cas
    if os.path.isfile(LAYER_LOG):
        with open(LAYER_LOG, "rb") as f:
            f.seek(log_start)
            text = f.read().decode("utf-8", "replace")
        mine = [l for l in text.splitlines() if "mega_%s" % case in l]
        open(os.path.join(d, "layer.log"), "w", encoding="utf-8").write("\n".join(mine))
        m = re.findall(r"export complet \(salissure [^)]*\) : (\d+) message\(s\) en ([0-9.]+) ms", "\n".join(mine))
        if m:
            r["layer_export_msgs"], r["layer_export_ms"] = int(m[0][0]), float(m[0][1])
        sent = re.findall(r"-> (\S+) [^(]*\((\d+) \+ (\d+) octets\)", "\n".join(mine))
        r["bytes_sent"] = sum(int(a) + int(b) for _, a, b in sent)
        inst = re.findall(r":   instances \S+ : (\d+) instances de", "\n".join(mine))
        r["lux_instances_sent"] = sum(int(x) for x in inst)
        r["lux_instance_sets"] = len(inst)
        tris = re.findall(r":   (?:shape|mesh) \S+ : (\d+) triangles", "\n".join(mine))
        r["lux_unique_tris_sent"] = sum(int(x) for x in tris)
        errs = [l for l in mine if "ERREUR" in l.upper() or "erreur" in l or "warn" in l.lower()]
        r["layer_warnings"] = errs[:5]
    slog = os.path.join(d, "server.log")
    if os.path.isfile(slog):
        txt = open(slog, encoding="utf-8", errors="replace").read()
        tail = [l for l in txt.splitlines() if re.search(r"rror|Traceback|memoire|MEMORY|VRAM", l)]
        r["server_errors"] = tail[:5]
        mm = re.findall(r"mesures (\[.*\])", txt)
        if mm:
            try:
                ev = json.loads(mm[-1])
                ops = {}
                for e in ev:
                    if e.get("event") == "op":
                        ops[e.get("op")] = round(ops.get(e.get("op"), 0) + e.get("s", 0), 3)
                r["server_ops_s"] = ops
                r["server_events"] = [e for e in ev if e.get("event") in ("start", "done", "vram")][:6]
            except ValueError:
                pass
    with open(os.path.join(OUT, "summary.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(r) + "\n")
    print(json.dumps({k: r.get(k) for k in ("case", "engine", "ok", "killed", "t_first_image_s", "wall_s",
                                            "mem_end_mb", "server_ram_private_mb", "server_vram_mb",
                                            "layer_export_ms", "bytes_sent", "lux_instances_sent",
                                            "gpu_total_peak_mb", "error")}), flush=True)
    return r


def main():
    os.makedirs(OUT, exist_ok=True)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    engines = ["native", "lux"]
    if "--lux" in sys.argv:
        engines = ["lux"]
    if "--native" in sys.argv:
        engines = ["native"]
    for case in args or list(CASES):
        for engine in engines:
            run_case(case, engine)


if __name__ == "__main__":
    main()
