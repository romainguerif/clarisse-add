# -*- coding: utf-8 -*-
"""Banc mega-scenes : sonde pyluxcore directe (sans Clarisse). Python 3.13.

Questions : LuxCore garde-t-il en VRAM une seule copie d'un maillage instancie ?
Combien coute une instance ? Que fait `opencl.outofcore.enable` ?

    python tests/mega_lux_probe.py <mode> <triangles> <objets> [cle=valeur ...]

mode : shared  -- 1 maillage + N objets par Scene.DuplicateObject (comme lux_server.py)
       unique  -- N maillages distincts (copies)
Options : instances=0|1 (accelerator.instances.enable), outofcore=0|1
(opencl.outofcore.enable), spp=4. Une ligne JSON de resultat sur stdout.
Meme materiel que le serveur : PATHOCL, CUDA seul (select 01) + OptiX, 320x180.
La VRAM est lue par nvidia-smi (total du GPU) avant/pendant : lancer seul.
"""
import json
import os
import subprocess
import sys
import threading
import time

# Cache des noyaux du serveur (lux_server.py le fait de meme avant l'import).
CACHE = os.path.join(os.environ["LOCALAPPDATA"], "ClarisseAdd", "luxcore_kernel_cache")
os.makedirs(CACHE, exist_ok=True)
os.environ["TMP"] = os.environ["TEMP"] = CACHE

import numpy as np          # noqa: E402
import pyluxcore            # noqa: E402

mode, T, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
opts = dict(a.split("=") for a in sys.argv[4:])
res = {"mode": mode, "tris": T, "objects": N, "opts": opts}


def gpu_used():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
    return int(out.strip().splitlines()[0])


peak = [0]
stop = threading.Event()


def watch():
    while not stop.is_set():
        try:
            peak[0] = max(peak[0], gpu_used())
        except Exception:  # noqa
            pass
        stop.wait(0.3)


def grid(tris):
    s = max(1, int(round((tris / 2) ** 0.5)))
    xs = np.linspace(-0.5, 0.5, s + 1, dtype=np.float32)
    X, Z = np.meshgrid(xs, xs)
    pts = np.stack([X.ravel(), np.zeros(X.size, np.float32), Z.ravel()], axis=1)
    i = np.arange(s, dtype=np.uint32)
    I, J = np.meshgrid(i, i)
    a = (J * (s + 1) + I).ravel()
    b, c, d = a + 1, a + s + 1, a + s + 2
    tri = np.concatenate([np.stack([a, c, b], 1), np.stack([b, c, d], 1)]).astype(np.uint32)
    return np.ascontiguousarray(pts), np.ascontiguousarray(tri)


pyluxcore.Init(lambda msg: None)
base = gpu_used()
res["gpu_before_mb"] = base
threading.Thread(target=watch, daemon=True).start()

t0 = time.time()
pts, tri = grid(T)
res["tris_real"] = int(len(tri))
scene = pyluxcore.Scene()


def parse(**kv):
    p = pyluxcore.Properties()
    for k, v in kv.items():
        p.Set(pyluxcore.Property(k.replace("__", "."), v))
    scene.Parse(p)


def define(name, P, Tr):
    scene.DefineMeshExt(name, np.ascontiguousarray(P, np.float32), np.ascontiguousarray(Tr, np.uint32),
                        None, None, None, None)


def obj(name, mesh, m):
    p = pyluxcore.Properties()
    p.Set(pyluxcore.Property("scene.objects.%s.shape" % name, mesh))
    p.Set(pyluxcore.Property("scene.objects.%s.material" % name, "m"))
    p.Set(pyluxcore.Property("scene.objects.%s.transformation" % name, [float(v) for v in m]))
    scene.Parse(p)


parse(scene__camera__lookat__orig=[0.0, -60.0, 40.0], scene__camera__lookat__target=[0.0, 0.0, 0.0],
      scene__lights__sun__type="sun", scene__lights__sun__dir=[0.3, -0.5, 1.0],
      scene__materials__m__type="matte")
side = max(1, int(np.ceil(N ** 0.5)))
rng = np.random.default_rng(1)


def matrix(k):
    x, y = (k % side) - side / 2, (k // side) - side / 2
    m = np.eye(4, dtype=np.float32)
    m[3, 0], m[3, 1] = x * 1.2 * 80 / side, y * 1.2 * 80 / side
    m[:3, :3] *= 80 / side
    return m.reshape(-1)


if mode == "shared":
    define("mesh0", pts, tri)
    obj("o", "mesh0", matrix(0))
    if N > 1:
        mats = np.concatenate([matrix(k) for k in range(1, N)]) if N < 200000 else None
        if mats is None:     # vectorise pour les gros N
            k = np.arange(1, N)
            M = np.tile(np.eye(4, dtype=np.float32).reshape(1, 16), (N - 1, 1))
            s = 80.0 / side
            M[:, 0] = M[:, 5] = M[:, 10] = s
            M[:, 12] = ((k % side) - side / 2) * 1.2 * s
            M[:, 13] = ((k // side) - side / 2) * 1.2 * s
            mats = M.reshape(-1)
        scene.DuplicateObject("o", "o_", N - 1, np.ascontiguousarray(mats, dtype=np.float32),
                              np.zeros(N - 1, dtype=np.uint32))
else:
    for k in range(N):
        define("mesh%d" % k, pts, tri)
        obj("o%d" % k, "mesh%d" % k, matrix(k))
res["t_scene_s"] = round(time.time() - t0, 2)

cfg = pyluxcore.Properties()
for k, v in (("renderengine.type", "PATHOCL"), ("sampler.type", "SOBOL"),
             ("film.width", 320), ("film.height", 180),
             ("opencl.cpu.use", 0), ("opencl.gpu.use", 1), ("opencl.native.threads.count", 0),
             ("opencl.devices.select", "01"), ("cuda.optix.devices.select", "1"),
             ("batch.haltspp", int(opts.get("spp", 4))),
             ("accelerator.instances.enable", int(opts.get("instances", 1))),
             ("opencl.outofcore.enable", int(opts.get("outofcore", 0)))):
    cfg.Set(pyluxcore.Property(k, [v] if isinstance(v, int) else v))
t1 = time.time()
try:
    session = pyluxcore.RenderSession(pyluxcore.RenderConfig(cfg, scene))
    session.Start()
    res["t_start_s"] = round(time.time() - t1, 2)
    while True:
        time.sleep(0.05)
        session.UpdateStats()
        st = session.GetStats()
        if session.HasDone() or st.Get("stats.renderengine.pass").GetInt() >= int(opts.get("spp", 4)):
            break
        if time.time() - t1 > 600:
            res["timeout"] = True
            break
    res["t_first_image_s"] = round(time.time() - t1, 2)
    res["spp"] = st.Get("stats.renderengine.pass").GetInt()
    res["lux_dataset_mb"] = round(st.Get("stats.dataset.trianglecount").GetFloat() / 1e6, 3) \
        if st.IsDefined("stats.dataset.trianglecount") else None
    for name in st.GetAllNames():
        if "memory" in name.lower() or "trianglecount" in name.lower():
            try:
                res[name] = st.Get(name).GetFloat()
            except Exception:  # noqa
                pass
    time.sleep(0.6)
    session.Stop()
    res["ok"] = True
except Exception as e:  # noqa
    res["ok"] = False
    res["error"] = str(e)[:300]
stop.set()
res["gpu_peak_mb"] = peak[0]
res["gpu_delta_mb"] = peak[0] - base
print(json.dumps(res), flush=True)
