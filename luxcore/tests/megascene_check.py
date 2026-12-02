"""Banc des mega-scenes cote serveur : edition d'un scatterer de 10^6 a 10^7 instances.

    python luxcore/tests/megascene_check.py [--n 1000000] [--server CHEMIN] [--tag nom]
                                            [--guard]

Scene : un prototype de ~1 000 triangles, N instances (grille aleatoire), sol,
soleil, camera ; rendu interactif 320x180. Mesures (out/mega_<tag>.json) :
  - op `instances` cote serveur (journal du serveur), 1re image ;
  - edition LOCALE : 1 % des matrices changent (un seul bloc) -> temps de l'op,
    temps jusqu'a la 1re image apres l'edition ;
  - edition GLOBALE : toutes les matrices bougent ;
  - RAM du serveur (pic de travail, privee), arret.
--server permet de mesurer une autre version (l'« avant ») ; --guard verifie
le garde-fou RAM : un ensemble dont l'estimation depasse la RAM libre doit etre
refuse par une `error` claire, sans construire ni faire paginer la machine.
"""
import argparse
import json
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402
from load_check import proc_mem_mb  # noqa: E402

W, H = 320, 180


def mats_for(n, seed, shift=0.0):
    rng = np.random.default_rng(seed)
    xz = rng.uniform(-50, 50, (n, 2)).astype(np.float32)
    m = np.zeros((n, 16), np.float32)
    s = 0.05
    m[:, 0] = m[:, 5] = m[:, 10] = s
    m[:, 15] = 1
    m[:, 3] = xz[:, 0] + shift
    m[:, 7] = s
    m[:, 11] = xz[:, 1]
    return m


def server_ops(logpath):
    try:
        with open(logpath, encoding="utf-8") as fh:
            for line in fh:
                if " mesures " in line:
                    ms = json.loads(line.split(" mesures ", 1)[1])
                    return [x for x in ms if x.get("event") in ("op", "start", "instances")]
    except Exception:  # noqa
        pass
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1000000)
    ap.add_argument("--server", default=F.SERVER)
    ap.add_argument("--tag", default="apres")
    ap.add_argument("--guard", action="store_true")
    a = ap.parse_args()
    os.makedirs(F.OUT, exist_ok=True)
    M = {"n": a.n, "server": a.server, "tag": a.tag}
    name = "ClarisseAddLux_mega_%d" % os.getpid()
    shm = F.Shm(name, W, H)
    port = F.free_port()
    logp = os.path.join(F.OUT, "server_mega_%s.log" % a.tag)
    proc = subprocess.Popen([F.PYTHON, a.server, "--port", str(port), "--shm", name, "--log", logp],
                            cwd=F.REPO)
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
        sp, st, sn = F.sphere(1.0, 16, 32)
        p, tr, n = F.sol(60.0)
        c.send({"op": "begin"})
        c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": None},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "shape", "id": "shape:proto"},
               [("points", "f32", sp), ("triangles", "u32", st), ("normals", "f32", sn)])
        c.send({"op": "light", "id": "soleil", "kind": "distant",
                "matrix": [1, 0, 0, 0, 0, 0.7, 0.7, 0, 0, -0.7, 0.7, 0, 0, 0, 0, 1], "intensity": 0.3})
        c.send({"op": "camera", "matrix": F.look_at((0, 40, 60), (0, 0, 0)), "fov_deg": 60})
        c.send({"op": "end"})

        if a.guard:
            # garde-fou : on annonce un ensemble demesure ; le serveur doit refuser
            # AVANT de construire (et sans que la RAM du serveur explose)
            big = mats_for(a.n, 1)
            t = time.perf_counter()
            c.send({"op": "instances", "id": "arbre|proto", "shape": "shape:proto", "material": None},
                   [("matrices", "f32", big)])
            errs = []
            while time.perf_counter() - t < 120 and not errs:
                c.poll(0.1)
                errs = [m for m in c.logs if m.get("op") == "error"]
            mem = proc_mem_mb(proc.pid)
            M["guard_error"] = errs[0]["msg"] if errs else None
            M["guard_s"] = round(time.perf_counter() - t, 2)
            M["guard_mem"] = mem
            F.check("garde-fou RAM : %d instances refusees" % a.n,
                    bool(errs) and "trop grande" in errs[0]["msg"] and proc.poll() is None,
                    "%s s ; %s ; RAM serveur %s" % (M["guard_s"], (errs[0]["msg"][:200] if errs else None), mem))
            c.send({"op": "quit"})
            proc.wait(60)
            return 0 if all(x["ok"] for x in F.CHECKS) else 1

        mats = mats_for(a.n, 1)
        f0 = shm.frame()
        t = time.perf_counter()
        c.send({"op": "instances", "id": "arbre|proto", "shape": "shape:proto", "material": None,
                "object_id": 5}, [("matrices", "f32", mats)])
        c.send({"op": "render", "mode": "interactive"})
        r, _ = shm.wait_frame_after(f0, 1800)
        M["envoi_vers_1re_image_s"] = round(time.perf_counter() - t, 2)
        F.check("%d instances -> 1re image" % a.n, r is not None, "%.1f s" % M["envoi_vers_1re_image_s"])
        time.sleep(1.0)
        f, spp, flags, img = shm.read()
        F.to_png(img, os.path.join(F.OUT, "mega_%s_debut.png" % a.tag))
        M["mem_apres_construction"] = proc_mem_mb(proc.pid)

        def edit(label, newm):
            time.sleep(1.5)                     # le rendu accumule : spp bien au-dessus de 8
            f_pre, spp_pre, _, _ = shm.read()
            t = time.perf_counter()
            c.send({"op": "begin"})
            c.send({"op": "instances", "id": "arbre|proto"}, [("matrices", "f32", newm)])
            c.send({"op": "end"})
            # Le serveur publie encore PENDANT qu'il recoit les 64-640 Mo du message :
            # n'est « apres l'edition » qu'une image dont le spp est retombe sous la
            # moitie de sa valeur d'avant (le rendu repart de zero apres EndSceneEdit).
            r, _ = shm.wait_frame_after(f_pre, 900, pred=lambda x: x[1] < spp_pre // 2)
            dt = round(time.perf_counter() - t, 2)
            M["spp_avant_edition_%s" % label] = spp_pre
            M["edition_%s_vers_image_s" % label] = dt
            F.check("edition %s" % label, r is not None, "%.2f s jusqu'a l'image" % dt)

        loc = mats.copy()
        k = max(1, a.n // 100)
        loc[:k, 3] += 2.0                       # 1 % des instances (debut du tableau)
        edit("locale_1pct", loc)
        time.sleep(1.0)
        f, spp, flags, img = shm.read()
        F.to_png(img, os.path.join(F.OUT, "mega_%s_locale.png" % a.tag))
        glo = loc.copy()
        glo[:, 3] += 1.0
        edit("globale", glo)
        M["mem_apres_editions"] = proc_mem_mb(proc.pid)
        errs = [m for m in c.logs if m.get("op") == "error"]
        F.check("aucune erreur", not errs, str(errs[:1]))
        t = time.perf_counter()
        c.send({"op": "quit"})
        proc.wait(300)
        M["quit_s"] = round(time.perf_counter() - t, 2)
    except Exception as e:  # noqa
        F.check("deroulement", False, "%s: %s" % (type(e).__name__, e))
        ok = False
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
        M["serveur"] = server_ops(logp)
        M["checks"] = F.CHECKS
        with open(os.path.join(F.OUT, "mega_%s.json" % a.tag), "w", encoding="utf-8") as fh:
            json.dump(M, fh, indent=1, default=str)
    print(json.dumps({k: v for k, v in M.items() if k not in ("checks", "serveur")}, indent=1, default=str))
    for x in M["serveur"]:
        if x.get("event") in ("op", "start", "instances"):
            print("  serveur", x)
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
