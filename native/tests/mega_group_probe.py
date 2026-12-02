# -*- coding: utf-8 -*-
"""Banc mega-scenes : la forme LuxCore `group` peut-elle garder un niveau
d'imbrication Clarisse ? Prototype cote serveur (pyluxcore 2.11.2, Python 3.13),
sans toucher a luxcore/server/.

    python tests/mega_group_probe.py <variante> [A B C] [spp=4]

Cas imbrique Clarisse A x B x C (defaut 100 x 100 x 1000) d'un prototype de
968 triangles :
  flat  -- A*B*C objets par Scene.DuplicateObject (ce que fait lux_server.py)
  g1    -- groupe G1 = A membres du prototype ; B*C objets de G1
  g2    -- groupe G2 = B membres de G1 (groupe de groupe) ; C objets de G2
Syntaxe trouvee par mega_group_syntax.py : scene.shapes.G.<i>.shape /
scene.shapes.G.<i>.transformation.
Une ligne JSON : temps, RAM du processus (privee et pic), VRAM declaree par
LuxCore (stats ...memory.used), nombre de triangles vu par LuxCore.
"""
import ctypes
import ctypes.wintypes
import json
import os
import sys
import time

CACHE = os.path.join(os.environ["LOCALAPPDATA"], "ClarisseAdd", "luxcore_kernel_cache")
os.environ["TMP"] = os.environ["TEMP"] = CACHE
import numpy as np        # noqa: E402
import pyluxcore          # noqa: E402

variant = sys.argv[1]
nums = [int(a) for a in sys.argv[2:5] if a.isdigit()]
A, B, C = nums if len(nums) == 3 else (100, 100, 1000)
opts = dict(a.split("=") for a in sys.argv[2:] if "=" in a)
SPP = int(opts.get("spp", 4))
res = {"variant": variant, "A": A, "B": B, "C": C, "instances": A * B * C}


class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def memory():
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    ctypes.windll.psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return round(pmc.PrivateUsage / 1048576.0), round(pmc.PeakWorkingSetSize / 1048576.0)


def grid(s=22):
    xs = np.linspace(-0.5, 0.5, s + 1, dtype=np.float32)
    X, Z = np.meshgrid(xs, xs)
    pts = np.stack([X.ravel(), np.zeros(X.size, np.float32), Z.ravel()], axis=1)
    i = np.arange(s, dtype=np.uint32)
    I, J = np.meshgrid(i, i)
    a = (J * (s + 1) + I).ravel()
    b, c, d = a + 1, a + s + 1, a + s + 2
    tri = np.concatenate([np.stack([a, c, b], 1), np.stack([b, c, d], 1)]).astype(np.uint32)
    return np.ascontiguousarray(pts), np.ascontiguousarray(tri)


def placements(n, spacing):
    """n matrices LuxCore (16 f32, colonne par colonne, translation en 12-14)
    sur une grille carree de pas `spacing`."""
    side = int(np.ceil(n ** 0.5))
    k = np.arange(n)
    M = np.tile(np.eye(4, dtype=np.float32).reshape(1, 16), (n, 1))
    M[:, 12] = ((k % side) - side / 2) * spacing
    M[:, 13] = ((k // side) - side / 2) * spacing
    return M


pyluxcore.Init(lambda msg: None)
scene = pyluxcore.Scene()
t0 = time.time()
pts, tri = grid()
scene.DefineMeshExt("proto", pts, tri, None, None, None, None)
p = pyluxcore.Properties()
for k, v in (("scene.camera.lookat.orig", [0.0, -3000.0, 3000.0]), ("scene.camera.lookat.target", [0.0, 0.0, 0.0]),
             ("scene.lights.sun.type", "sun"), ("scene.lights.sun.dir", [0.3, -0.5, 1.0]),
             ("scene.materials.m.type", "matte")):
    p.Set(pyluxcore.Property(k, v))
scene.Parse(p)


def define_group(name, member, mats):
    g = pyluxcore.Properties()
    g.Set(pyluxcore.Property("scene.shapes.%s.type" % name, "group"))
    for i, m in enumerate(mats):
        g.Set(pyluxcore.Property("scene.shapes.%s.%d.shape" % (name, i), member))
        g.Set(pyluxcore.Property("scene.shapes.%s.%d.transformation" % (name, i), [float(x) for x in m]))
    scene.Parse(g)


def instance(shape, n, spacing):
    mats = placements(n, spacing)
    o = pyluxcore.Properties()
    o.Set(pyluxcore.Property("scene.objects.o.shape", shape))
    o.Set(pyluxcore.Property("scene.objects.o.material", "m"))
    o.Set(pyluxcore.Property("scene.objects.o.transformation", [float(x) for x in mats[0]]))
    scene.Parse(o)
    if n > 1:
        scene.DuplicateObject("o", "o_", n - 1, np.ascontiguousarray(mats[1:].reshape(-1)),
                              np.zeros(n - 1, dtype=np.uint32))


try:
    if variant == "flat":
        instance("proto", A * B * C, 1.2)
    elif variant == "g1":
        t = time.time()
        define_group("G1", "proto", placements(A, 1.2))
        res["t_group_s"] = round(time.time() - t, 3)
        instance("G1", B * C, 1.2 * (A ** 0.5 + 1))
    elif variant == "g2":
        t = time.time()
        define_group("G1", "proto", placements(A, 1.2))
        define_group("G2", "G1", placements(B, 1.2 * (A ** 0.5 + 1)))
        res["t_group_s"] = round(time.time() - t, 3)
        instance("G2", C, 1.2 * (A ** 0.5 + 1) * (B ** 0.5 + 1))
    res["t_scene_s"] = round(time.time() - t0, 2)
    res["mem_after_scene_mb"] = memory()

    cfg = pyluxcore.Properties()
    for k, v in (("renderengine.type", "PATHOCL"), ("sampler.type", "SOBOL"),
                 ("film.width", [320]), ("film.height", [180]),
                 ("opencl.cpu.use", [0]), ("opencl.gpu.use", [1]), ("opencl.native.threads.count", [0]),
                 ("opencl.devices.select", "01"), ("cuda.optix.devices.select", "1"),
                 ("batch.haltspp", [SPP])):
        cfg.Set(pyluxcore.Property(k, v))
    t1 = time.time()
    session = pyluxcore.RenderSession(pyluxcore.RenderConfig(cfg, scene))
    session.Start()
    res["t_start_s"] = round(time.time() - t1, 2)
    while True:
        time.sleep(0.05)
        session.UpdateStats()
        st = session.GetStats()
        if session.HasDone() or st.Get("stats.renderengine.pass").GetInt() >= SPP or time.time() - t1 > 900:
            break
    res["t_first_image_s"] = round(time.time() - t1, 2)
    res["t_total_s"] = round(time.time() - t0, 2)
    for name in st.GetAllNames():
        if name.endswith("memory.used"):
            res["vram_luxcore_mb"] = round(st.Get(name).GetFloat() / 1048576.0)
        if name == "stats.dataset.trianglecount":
            res["luxcore_triangles"] = st.Get(name).GetFloat()
    res["mem_end_mb"] = memory()
    session.Stop()
    res["ok"] = True
except Exception as e:  # noqa
    res["ok"] = False
    res["error"] = str(e)[:300]
    res["mem_end_mb"] = memory()
print(json.dumps(res), flush=True)
