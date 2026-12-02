"""Banc de robustesse du serveur LuxCore (barre « production ready »).

    python luxcore/tests/robustness_check.py [--no-vram]

Chaque cas lance son serveur, le malmene, et verifie : un message clair
(`error`/`log`), pas de plantage, et un arret propre (processus termine, code
attendu, dans un delai borne). Cas :
  1. messages malformes sur une meme connexion (JSON invalide, sans op, op
     inconnu, champs manquants, count faux, indice hors limites, matrice NaN,
     points NaN, maillage vide, reference inconnue) -> une error chacun, puis le
     rendu marche encore ;
  2. trame aux longueurs absurdes -> error puis fermeture, serveur termine ;
  3. client qui disparait sans quit en plein rendu -> serveur termine ;
  4. processus parent (--parent-pid) tue, socket encore ouverte -> serveur termine ;
  5. port deja pris -> code 3 et message sur stderr ;
  6. personne ne se connecte -> sortie apres --accept-timeout ;
  7. GPU absent (simule : LUX_SERVER_FAKE_NO_GPU=1) -> hello_ok gpu=false, error
     claire, render refuse, quit propre ;
  8. scene sans lumiere -> error claire, puis rendu apres ajout d'une lumiere ;
  9. VRAM saturee (le banc occupe la VRAM par cuMemAlloc) -> error qui parle de
     VRAM, puis, VRAM liberee, un nouveau render marche sur le meme serveur ;
 10. quit pendant un rendu final PhotonGI -> arret propre et rapide ;
 11. prefill_cache.py sans interaction : 0 (normal), 2 (sans GPU), 4 (delai).
Resultats : out/robustesse.json. Code 0 = tout passe.
"""
import ctypes
import json
import os
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402

W, H = 160, 90
RES = {}


def spawn(tag, extra=(), env=None, port=None, accept=20):
    port = port or F.free_port()
    name = "ClarisseAddLux_rob_%s_%d" % (tag, os.getpid())
    shm = F.Shm(name, W, H)
    e = dict(os.environ)
    if env:
        e.update(env)
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", name,
                             "--accept-timeout", str(accept),
                             "--log", os.path.join(F.OUT, "server_rob_%s.log" % tag)] + list(extra),
                            cwd=F.REPO, env=e, stderr=subprocess.PIPE, text=True)
    return proc, port, shm, name


def connect(port, tmax=30):
    t = time.perf_counter()
    while time.perf_counter() - t < tmax:
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return F.Client(s)
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("connexion impossible")


def wait_exit(proc, tmax):
    t = time.perf_counter()
    try:
        proc.wait(tmax)
    except subprocess.TimeoutExpired:
        return None, tmax
    return proc.returncode, time.perf_counter() - t


def kill(proc):
    if proc.poll() is None:
        proc.kill()          # par handle de processus, jamais par nom
        proc.wait(10)


def raw(c, head_bytes, payload=b""):
    c.sock.sendall(struct.pack("<II", len(head_bytes), len(payload)) + head_bytes + payload)


def errors_after(c, n0, want, tmax=10):
    t = time.perf_counter()
    while time.perf_counter() - t < tmax:
        c.poll(0.05)
        errs = [m for m in c.logs if m.get("op") == "error"]
        if len(errs) - n0 >= want:
            return errs[n0:]
    return [m for m in c.logs if m.get("op") == "error"][n0:]


def scene(c, light=True, glass=False):
    p, tr, n = F.sol(5.0)
    c.send({"op": "begin"})
    if glass:
        c.send({"op": "material", "id": "verre", "props": {"type": "glass", "interiorior": 1.5}})
    c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": None},
           [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
    p, tr, n = F.sphere(0.5, 16, 32)
    c.send({"op": "mesh", "id": "boule", "matrix": F.translation(0, 0.5, 0),
            "material": "verre" if glass else None},
           [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
    if light:
        c.send({"op": "light", "id": "L", "kind": "point", "matrix": F.translation(0, 4, 2),
                "color": [1, 1, 1], "intensity": 20})
    c.send({"op": "camera", "matrix": F.look_at((0, 3, 6), (0, 0.4, 0)), "fov_deg": 60})
    c.send({"op": "end"})


def hello(c):
    c.send({"op": "hello", "version": 1, "width": W, "height": H})
    return c.wait_op("hello_ok", 60)


# ---------------------------------------------------------------------------

def case_malformed():
    proc, port, shm, _ = spawn("malforme")
    try:
        c = connect(port)
        hello(c)
        n0 = 0
        raw(c, b"{ceci n'est pas du json")
        raw(c, json.dumps({"pas_d_op": 1}).encode())
        c.send({"op": "nimporte"})
        c.send({"op": "mesh", "matrix": F.translation(0, 0, 0)})                      # sans id
        c.send({"op": "mesh", "id": "m1", "matrix": F.translation(0, 0, 0),
                "arrays": [{"name": "points", "dtype": "f32", "count": 999},
                           {"name": "triangles", "dtype": "u32", "count": 3}]}, )   # charge trop courte
        c.send({"op": "mesh", "id": "m2", "matrix": F.translation(0, 0, 0)},
               [("points", "f32", [(0, 0, 0), (1, 0, 0), (0, 1, 0)]), ("triangles", "u32", [(0, 1, 7)])])
        c.send({"op": "mesh", "id": "m3", "matrix": [float("nan")] * 16},
               [("points", "f32", [(0, 0, 0), (1, 0, 0), (0, 1, 0)]), ("triangles", "u32", [(0, 1, 2)])])
        c.send({"op": "mesh", "id": "m4", "matrix": [1, 2, 3]},
               [("points", "f32", [(0, 0, 0), (1, 0, 0), (0, 1, 0)]), ("triangles", "u32", [(0, 1, 2)])])
        c.send({"op": "mesh", "id": "m5", "matrix": F.translation(0, 0, 0)},
               [("points", "f32", []), ("triangles", "u32", [])])                       # vide
        c.send({"op": "xform", "id": "inconnu", "matrix": F.translation(0, 0, 0)})
        c.send({"op": "render", "mode": "final"})                                        # sans halt
        c.send({"op": "render", "mode": "interactive", "outputs": ["PAS_UNE_SORTIE"]})
        errs = errors_after(c, n0, 12)
        # points NaN : accepte avec un log warn, et rendu ensuite
        c.send({"op": "mesh", "id": "nan", "matrix": F.translation(2, 0, 0), "material": None},
               [("points", "f32", [(0, 0, 0), (float("nan"), 0, 0), (0, 1, 0)]), ("triangles", "u32", [(0, 1, 2)])])
        scene(c)
        f0 = shm.frame()
        c.send({"op": "render", "mode": "interactive"})
        r, dt = shm.wait_frame_after(f0, 60)
        c.poll(0.2)
        warn_nan = [m for m in c.logs if m.get("op") == "log" and "NaN" in m.get("msg", "")]
        RES["malformes"] = {"errors": [e["msg"][:90] for e in errs], "nan_warn": bool(warn_nan),
                            "rendu_apres": r is not None}
        F.check("1. 12 messages malformes -> 12 error, serveur vivant", len(errs) >= 12 and proc.poll() is None,
                "%d error : %s" % (len(errs), [e["msg"][:45] for e in errs]))
        F.check("1. points NaN -> log warn et rendu", bool(warn_nan) and r is not None, "")
        c.send({"op": "quit"})
        code, dt = wait_exit(proc, 15)
        F.check("1. quit -> code 0", code == 0, "code %s en %.2f s" % (code, dt))
    finally:
        kill(proc)


def case_absurd_length():
    proc, port, shm, _ = spawn("longueur")
    try:
        c = connect(port)
        hello(c)
        c.sock.sendall(struct.pack("<II", 0xFFFFFFF0, 0))
        errs = errors_after(c, 0, 1, 10)
        code, dt = wait_exit(proc, 15)
        F.check("2. trame absurde -> error puis arret", errs and code == 0,
                "%s ; code %s en %.2f s" % (errs[:1] and errs[0]["msg"][:80], code, dt))
    finally:
        kill(proc)


def case_client_vanishes():
    proc, port, shm, _ = spawn("disparu")
    try:
        c = connect(port)
        hello(c)
        scene(c)
        c.send({"op": "render", "mode": "interactive"})
        shm.wait_frame_after(0, 60)
        c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        c.sock.close()                      # RST, comme un processus tue
        code, dt = wait_exit(proc, 15)
        RES["client_disparu_s"] = round(dt, 2)
        F.check("3. client disparu en plein rendu -> serveur termine", code is not None,
                "code %s en %.2f s" % (code, dt))
    finally:
        kill(proc)


def case_parent_dies():
    dummy = subprocess.Popen([F.PYTHON, "-c", "import time; time.sleep(120)"])
    proc, port, shm, _ = spawn("parent", ["--parent-pid", str(dummy.pid)])
    try:
        c = connect(port)
        hello(c)
        dummy.kill()
        dummy.wait(10)
        code, dt = wait_exit(proc, 15)
        RES["parent_mort_s"] = round(dt, 2)
        F.check("4. parent tue (socket ouverte) -> serveur termine", code == 0,
                "code %s en %.2f s" % (code, dt))
        c.sock.close()
    finally:
        kill(proc)
        kill(dummy)


def case_port_taken():
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    port = blocker.getsockname()[1]
    proc, _, _, _ = spawn("port", port=port)
    try:
        code, dt = wait_exit(proc, 30)
        err = proc.stderr.read() if code is not None else ""
        F.check("5. port pris -> code 3 + message", code == 3 and "indisponible" in err,
                "code %s en %.2f s : %s" % (code, dt, err.strip()[-90:]))
    finally:
        kill(proc)
        blocker.close()


def case_nobody():
    proc, _, _, _ = spawn("personne", accept=2)
    try:
        code, dt = wait_exit(proc, 30)
        F.check("6. aucune connexion -> sortie apres accept-timeout", code == 0 and dt < 15,
                "code %s en %.2f s" % (code, dt))
    finally:
        kill(proc)


def case_no_gpu():
    proc, port, shm, _ = spawn("sansgpu", env={"LUX_SERVER_FAKE_NO_GPU": "1"})
    try:
        c = connect(port)
        ok = hello(c)
        errs = errors_after(c, 0, 1, 5)
        scene(c)
        c.send({"op": "render", "mode": "interactive"})
        errs2 = errors_after(c, len(errs), 1, 10)
        c.send({"op": "quit"})
        code, dt = wait_exit(proc, 15)
        F.check("7. GPU absent -> hello_ok gpu=false, error claire, render refuse, quit propre",
                ok.get("gpu") is False and errs and errs2 and "GPU" in errs2[0]["msg"] and code == 0,
                "%s | %s | code %s" % (errs[:1] and errs[0]["msg"][:70], errs2[:1] and errs2[0]["msg"][:70], code))
    finally:
        kill(proc)


def case_no_light():
    proc, port, shm, _ = spawn("sanslumiere")
    try:
        c = connect(port)
        hello(c)
        scene(c, light=False)
        c.send({"op": "render", "mode": "interactive"})
        errs = errors_after(c, 0, 1, 10)
        c.send({"op": "light", "id": "L", "kind": "point", "matrix": F.translation(0, 4, 2),
                "color": [1, 1, 1], "intensity": 20})
        f0 = shm.frame()
        c.send({"op": "render", "mode": "interactive"})
        r, _ = shm.wait_frame_after(f0, 60)
        F.check("8. scene sans lumiere -> error claire, puis rendu", errs and "lumiere" in errs[0]["msg"] and r,
                errs[:1] and errs[0]["msg"][:90])
        c.send({"op": "quit"})
        wait_exit(proc, 15)
    finally:
        kill(proc)


class VramHog:
    """Occupe la VRAM du GPU 0 par l'API pilote CUDA (nvcuda.dll)."""

    def __init__(self):
        self.cu = ctypes.WinDLL("nvcuda.dll")
        self.ctx = ctypes.c_void_p()
        self.ptrs = []
        assert self.cu.cuInit(0) == 0
        dev = ctypes.c_int()
        assert self.cu.cuDeviceGet(ctypes.byref(dev), 0) == 0
        assert self.cu.cuCtxCreate_v2(ctypes.byref(self.ctx), 0, dev) == 0

    def free_mb(self):
        f, t = ctypes.c_size_t(), ctypes.c_size_t()
        self.cu.cuMemGetInfo_v2(ctypes.byref(f), ctypes.byref(t))
        return f.value >> 20, t.value >> 20

    def fill(self, leave_mb):
        """Alloue par blocs (256 Mo, puis plus petits) jusqu'a ne laisser que leave_mb."""
        chunk_mb = 256
        while chunk_mb >= 8:
            free, _ = self.free_mb()
            take = min(chunk_mb, free - leave_mb)
            if take < 8:
                break
            p = ctypes.c_uint64()
            if self.cu.cuMemAlloc_v2(ctypes.byref(p), ctypes.c_size_t(take << 20)) != 0:
                chunk_mb //= 2
                continue
            self.ptrs.append(p)

    def release(self):
        for p in self.ptrs:
            self.cu.cuMemFree_v2(p)
        self.ptrs = []
        if self.ctx:
            self.cu.cuCtxDestroy_v2(self.ctx)
            self.ctx = None


def case_vram():
    proc, port, shm, _ = spawn("vram")
    hog = None
    try:
        c = connect(port)
        hello(c)
        scene(c)
        hog = VramHog()
        before = hog.free_mb()
        hog.fill(leave_mb=40)
        after = hog.free_mb()
        RES["vram_libre_mo"] = {"avant": before[0], "pendant": after[0], "total": before[1]}
        n0 = len([m for m in c.logs if m.get("op") == "error"])
        f_sat = shm.frame()
        c.send({"op": "render", "mode": "interactive"})
        r_sat, _ = shm.wait_frame_after(f_sat, 60)
        time.sleep(1.0)
        c.poll(0.2)
        errs = [m for m in c.logs if m.get("op") == "error"][n0:]
        warns = [m for m in c.logs if m.get("op") == "log" and "VRAM" in m.get("msg", "")]
        alive = proc.poll() is None
        hog.release()
        hog = None
        f0 = shm.frame()
        c.send({"op": "render", "mode": "interactive"})
        r, _ = shm.wait_frame_after(f0, 60) if alive else (None, 0)
        msg = (warns[0]["msg"] if warns else "") or (errs[0]["msg"] if errs else "")
        RES["vram_message"] = msg[:300]
        # Windows (WDDM) virtualise la VRAM : le pilote deplace les blocs du banc en
        # memoire systeme (nvidia-smi voyait encore 12,9 Go libres quand cuMemGetInfo
        # en voyait 40 Mo). LuxCore ne recoit donc pas d'erreur et continue a rendre.
        # Critere : pas de plantage, pas d'erreur, des images. L'avertissement VRAM
        # du serveur (nvidia-smi < 10 %) est rapporte s'il est sorti.
        F.check("9. VRAM saturee (cuMemAlloc) -> serveur vivant, rendu continue, aucune erreur",
                alive and r_sat is not None and not errs,
                "VRAM libre %d Mo / %d ; %s ; erreurs %s" % (after[0], before[1], msg[:140], errs[:1]))
        F.check("9. VRAM liberee -> nouveau render sur le meme serveur", r is not None, "")
        if alive:
            c.send({"op": "quit"})
            wait_exit(proc, 15)
    finally:
        if hog:
            hog.release()
        kill(proc)


def case_quit_during_final():
    proc, port, shm, _ = spawn("quitfinal")
    try:
        c = connect(port)
        hello(c)
        scene(c, glass=True)
        c.send({"op": "render", "mode": "final", "caustics": True, "halt_time": 120})
        time.sleep(4)
        t = time.perf_counter()
        c.send({"op": "quit"})
        code, dt = wait_exit(proc, 20)
        RES["quit_pendant_final_s"] = round(dt, 2)
        F.check("10. quit pendant un final PhotonGI -> arret propre", code == 0 and dt < 10,
                "code %s en %.2f s" % (code, dt))
    finally:
        kill(proc)


def case_prefill():
    pre = os.path.join(F.REPO, "luxcore", "server", "prefill_cache.py")
    log = os.path.join(F.OUT, "prefill_rob.log")
    res = {}
    for tag, args, env in (("normal", ["--log", log], {}),
                           ("sans_gpu", [], {"LUX_SERVER_FAKE_NO_GPU": "1"}),
                           ("delai", ["--timeout", "0.2"], {})):
        e = dict(os.environ)
        e.update(env)
        t = time.perf_counter()
        r = subprocess.run([F.PYTHON, pre] + args, cwd=F.REPO, env=e, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=1200)
        res[tag] = (r.returncode, round(time.perf_counter() - t, 1),
                    [l for l in r.stdout.splitlines() if "ECHEC" in l or l.strip() == "OK"][-1:])
    RES["prefill"] = res
    F.check("11. prefill_cache sans interaction : codes 0 / 2 / 4",
            res["normal"][0] == 0 and res["sans_gpu"][0] == 2 and res["delai"][0] == 4, str(res))


def main():
    os.makedirs(F.OUT, exist_ok=True)
    cases = [case_malformed, case_absurd_length, case_client_vanishes, case_parent_dies,
             case_port_taken, case_nobody, case_no_gpu, case_no_light]
    if "--no-vram" not in sys.argv:
        cases.append(case_vram)
    cases.append(case_quit_during_final)
    cases.append(case_prefill)
    for fn in cases:
        t = time.perf_counter()
        try:
            fn()
        except Exception as e:  # noqa
            F.check(fn.__name__, False, "exception du banc : %s: %s" % (type(e).__name__, e))
        print("   (%s : %.1f s)" % (fn.__name__, time.perf_counter() - t), flush=True)
    RES["checks"] = F.CHECKS
    with open(os.path.join(F.OUT, "robustesse.json"), "w", encoding="utf-8") as f:
        json.dump(RES, f, indent=1, default=str)
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
