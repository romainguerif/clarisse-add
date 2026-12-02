"""Banc de charge du serveur LuxCore (barre « production ready », critere 4).

    python luxcore/tests/load_check.py

Scene de production synthetique, repere Clarisse (Y haut), 640x360 :
  - un « rocher » de ~1 M de triangles (sphere deformee, normales, UV) ;
  - 3 objets de ~120 k triangles, un sol de 20 m, une sphere de verre ;
  - 3 textures 4096x4096 (imagemap, fichiers PNG generes dans out/load_tex/) ;
  - 5 materiaux (matte, disney, glossy2 texturés, glass, matte du sol) ;
  - soleil (distant) + environnement constant faible.
Mesures (out/load_mesures.json) : generation, envoi, temps serveur par op,
scene -> 1re image, xform (petit objet et objet de 1 M) -> 1re image, rendu
final 15 s avec AOV et EXR, RAM du serveur (working set de pointe, memoire
privee), VRAM (nvidia-smi, delta), arret. Images : out/load_*.png.
Code 0 = la scene se charge, rend, s'edite, sort en final et s'arrete proprement.
"""
import ctypes
import json
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402

W, H = 640, 360
TEX = 4096
M = {}


# ---------------------------------------------------------------- mesure memoire
class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def proc_mem_mb(pid):
    k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not h:
        return None
    try:
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        if not psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return None
        mb = 1 << 20
        return {"working_set": c.WorkingSetSize // mb, "peak_working_set": c.PeakWorkingSetSize // mb,
                "private": c.PagefileUsage // mb, "peak_private": c.PeakPagefileUsage // mb}
    finally:
        k32.CloseHandle(h)


def vram_used_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.strip()
    return int(out.splitlines()[0])


# ---------------------------------------------------------------- generation numpy
def blob(n_lat, n_lon, r, seed):
    """Sphere deformee : (points, triangles, normales, uvs), Y haut."""
    rng = np.random.default_rng(seed)
    th = np.linspace(0, np.pi, n_lat + 1)
    ph = np.linspace(0, 2 * np.pi, n_lon + 1)
    T, P = np.meshgrid(th, ph, indexing="ij")
    d = np.stack([np.sin(T) * np.cos(P), np.cos(T), np.sin(T) * np.sin(P)], -1)
    k = rng.normal(size=(6, 3))
    bump = sum(0.08 / (i + 1) * np.sin((i + 2) * (d @ k[i])) for i in range(6))
    pts = (d * (r * (1 + bump))[..., None]).reshape(-1, 3).astype(np.float32)
    nrm = d.reshape(-1, 3).astype(np.float32)          # normales lisses approchees
    uv = np.stack([P / (2 * np.pi) * 4, T / np.pi * 2], -1).reshape(-1, 2).astype(np.float32)
    i, j = np.meshgrid(np.arange(n_lat), np.arange(n_lon), indexing="ij")
    a = (i * (n_lon + 1) + j).ravel()
    b, c, e = a + 1, a + n_lon + 1, a + n_lon + 2
    tris = np.concatenate([np.stack([a, b, c], 1), np.stack([b, e, c], 1)]).astype(np.uint32)
    # sens direct vu de l'exterieur (comme F.sphere)
    tris = tris[:, [0, 2, 1]]
    return pts, tris, nrm, uv


def texture(path, seed):
    if os.path.exists(path):
        return
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:TEX, 0:TEX].astype(np.float32) / TEX
    img = np.zeros((TEX, TEX, 3), np.float32)
    for ch in range(3):
        f = rng.uniform(4, 40, 4)
        img[..., ch] = 0.5 + 0.25 * np.sin(f[0] * 6.283 * x + f[1]) * np.cos(f[2] * 6.283 * y + f[3])
    img += 0.15 * (((x * 32).astype(int) + (y * 32).astype(int)) % 2)[..., None]
    F.Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), "RGB").save(path, compress_level=1)


def send_mesh(c, mid, mat, matrix, geo, **extra):
    pts, tris, nrm, uv = geo
    head = dict({"op": "mesh", "id": mid, "matrix": matrix, "material": mat}, **extra)
    c.send(head, [("points", "f32", pts), ("triangles", "u32", tris), ("normals", "f32", nrm), ("uvs", "f32", uv)])


def main():
    os.makedirs(F.OUT, exist_ok=True)
    texdir = os.path.join(F.OUT, "load_tex")
    os.makedirs(texdir, exist_ok=True)
    t = time.perf_counter()
    texs = [os.path.join(texdir, "tex%d_4k.png" % i) for i in range(3)]
    for i, pth in enumerate(texs):
        texture(pth, i)
    big = blob(500, 1000, 1.5, 1)              # 1 000 000 triangles
    small = [blob(150, 400, 0.6, s) for s in (2, 3, 4)]   # 3 x 120 000
    sol = F.sol(10.0)
    sol_geo = (np.array(sol[0], np.float32), np.array(sol[1], np.uint32), np.array(sol[2], np.float32),
               np.array([(0, 0), (0, 8), (8, 8), (8, 0)], np.float32))
    glass = blob(64, 128, 0.5, 9)
    ntri = len(big[1]) + sum(len(s[1]) for s in small) + 2 + len(glass[1])
    M["triangles"] = int(ntri)
    M["generation_s"] = round(time.perf_counter() - t, 2)
    payload_mb = sum(sum(a.nbytes for a in g) for g in [big] + small + [glass]) / 1e6
    M["payload_mb"] = round(payload_mb, 1)
    print("scene : %d triangles, %.0f Mo de geometrie, 3 textures %dx%d (%.1f s)"
          % (ntri, payload_mb, TEX, TEX, M["generation_s"]), flush=True)

    name = "ClarisseAddLux_load_%d" % os.getpid()
    shm = F.Shm(name, W, H, [1, 3, 1])
    port = F.free_port()
    vram0 = vram_used_mb()
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", name,
                             "--log", os.path.join(F.OUT, "server_load.log")], cwd=F.REPO)
    sock = None
    ok = True
    try:
        t = time.perf_counter()
        while sock is None and time.perf_counter() - t < 30:
            try:
                sock = F.socket.create_connection(("127.0.0.1", port), timeout=1)
            except OSError:
                time.sleep(0.1)
        c = F.Client(sock)
        c.send({"op": "hello", "version": 1, "width": W, "height": H})
        c.wait_op("hello_ok", 60)
        M["mem_apres_hello"] = proc_mem_mb(proc.pid)

        t0 = time.perf_counter()
        c.send({"op": "begin"})
        for i, pth in enumerate(texs):
            c.send({"op": "texture", "id": "tex%d" % i, "props": {"type": "imagemap", "file": pth, "gamma": 2.2}})
        c.send({"op": "material", "id": "mat/sol", "props": {"type": "matte", "kd": {"tex": "tex0"}}})
        c.send({"op": "material", "id": "roche", "props": {"type": "disney", "basecolor": {"tex": "tex1"},
                                                            "roughness": 0.4}})
        c.send({"op": "material", "id": "brillant", "props": {"type": "glossy2", "kd": {"tex": "tex2"},
                                                               "ks": [0.05, 0.05, 0.05], "uroughness": 0.1,
                                                               "vroughness": 0.1}})
        c.send({"op": "material", "id": "mat", "props": {"type": "matte", "kd": {"tex": "tex2"}}})
        c.send({"op": "material", "id": "mat/verre", "props": {"type": "glass", "interiorior": 1.5}})
        send_mesh(c, "sol", "mat/sol", F.translation(0, 0, 0), sol_geo)
        t_big = time.perf_counter()
        send_mesh(c, "rocher", "roche", F.translation(0, 1.5, 0), big, object_id=1)
        M["envoi_1M_client_s"] = round(time.perf_counter() - t_big, 2)
        for k, (g, mat, x) in enumerate(zip(small, ("brillant", "mat", "brillant"), (-3.2, 3.2, 0.0))):
            send_mesh(c, "caillou%d" % k, mat, F.translation(x, 0.6, 2.5 if x == 0 else 0.5), g, object_id=10 + k)
        send_mesh(c, "verre", "mat/verre", F.translation(2.0, 0.5, 2.8), glass, object_id=20)
        c.send({"op": "light", "id": "soleil", "kind": "distant", "matrix": [
            1, 0, 0, 0, 0, 0.5, 0.866, 0, 0, -0.866, 0.5, 0, 0, 0, 0, 1], "color": [1, 0.95, 0.9], "intensity": 1.0})
        c.send({"op": "light", "id": "ciel", "kind": "env", "color": [0.5, 0.6, 0.8], "intensity": 0.3})
        c.send({"op": "camera", "matrix": F.look_at((0, 3.5, 9), (0, 1.0, 0)), "fov_deg": 55})
        c.send({"op": "end"})
        M["envoi_scene_client_s"] = round(time.perf_counter() - t0, 2)
        f0 = shm.frame()
        t1 = time.perf_counter()
        c.send({"op": "render", "mode": "interactive"})
        r, _ = shm.wait_frame_after(f0, 600)
        M["render_vers_1re_image_s"] = round(time.perf_counter() - t1, 2)
        M["scene_vers_1re_image_s"] = round(time.perf_counter() - t0, 2)
        F.check("scene de %d triangles + 3 textures 4K -> 1re image" % ntri, r is not None,
                "%.1f s depuis le debut de l'envoi" % M["scene_vers_1re_image_s"])
        time.sleep(3.0)
        c.poll()
        f, spp, flags, img = shm.read()
        F.to_png(img, os.path.join(F.OUT, "load_interactif.png"))
        M["interactif_spp_3s"] = spp
        M["mem_apres_rendu"] = proc_mem_mb(proc.pid)
        M["vram_delta_mb"] = vram_used_mb() - vram0

        lat = {}
        for nm, oid, x0, x1 in (("caillou0", "caillou0", -3.2, -2.6), ("rocher_1M", "rocher", 0.0, 0.6)):
            vals = []
            for k in range(3):
                f0 = shm.frame()
                t2 = time.perf_counter()
                c.send({"op": "begin"})
                pos = (x1 if k % 2 == 0 else x0)
                c.send({"op": "xform", "id": oid, "matrix": F.translation(pos, 1.5 if oid == "rocher" else 0.6,
                                                                       0 if oid == "rocher" else 0.5)})
                c.send({"op": "end"})
                r, dt = shm.wait_frame_after(f0, 30)
                vals.append(round(dt * 1000))
                time.sleep(0.5)
            lat[nm] = vals
        M["xform_vers_1re_image_ms"] = lat
        F.check("xform sur la grosse scene", all(v < 5000 for vs in lat.values() for v in vs), str(lat))

        exr = os.path.join(F.OUT, "load_final.exr")
        if os.path.exists(exr):
            os.remove(exr)
        c.last_status = None
        t3 = time.perf_counter()
        c.send({"op": "render", "mode": "final", "halt_time": 15.0,
                "outputs": [{"type": "DEPTH"}, {"type": "ALBEDO"}, {"type": "OBJECT_ID"}], "write_exr": exr})
        done = None
        while time.perf_counter() - t3 < 300:
            c.poll(0.1)
            if c.last_status and c.last_status.get("state") == "done":
                done = time.perf_counter() - t3
                break
        f, spp, flags, img = shm.read()
        F.to_png(img, os.path.join(F.OUT, "load_final.png"))
        M["final_15s_total_s"] = None if done is None else round(done, 2)
        M["final_spp"] = spp
        M["exr_mo"] = round(os.path.getsize(exr) / 1e6, 1) if os.path.exists(exr) else None
        M["mem_apres_final"] = proc_mem_mb(proc.pid)
        F.check("final 15 s + 3 AOV + EXR", done is not None and M["exr_mo"], "%s s, %d spp, EXR %s Mo"
                % (M["final_15s_total_s"], spp, M["exr_mo"]))
        errs = [m for m in c.logs if m.get("op") == "error"]
        F.check("aucune erreur", not errs, str(errs[:2]))
        t4 = time.perf_counter()
        c.send({"op": "quit"})
        proc.wait(60)
        M["quit_s"] = round(time.perf_counter() - t4, 2)
        F.check("arret propre", proc.returncode == 0, "code %s en %.2f s" % (proc.returncode, M["quit_s"]))
    except Exception as e:  # noqa
        F.check("deroulement", False, "%s: %s" % (type(e).__name__, e))
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
    # temps serveur par op (journal)
    try:
        with open(os.path.join(F.OUT, "server_load.log"), encoding="utf-8") as fh:
            for line in fh:
                if " mesures " in line:
                    ms = json.loads(line.split(" mesures ", 1)[1])
                    M["serveur_ops_lentes"] = [x for x in ms if x.get("event") in ("op", "start", "done", "vram")][:40]
    except Exception:  # noqa
        pass
    M["checks"] = F.CHECKS
    with open(os.path.join(F.OUT, "load_mesures.json"), "w", encoding="utf-8") as fh:
        json.dump(M, fh, indent=1, default=str)
    print(json.dumps({k: v for k, v in M.items() if k not in ("checks", "serveur_ops_lentes")}, indent=1))
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
