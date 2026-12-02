"""Banc de l'op `group` (etude mega-scenes par. 7) : scatterer imbrique,
aplati (avant) contre groupes (apres).

    python luxcore/tests/group_check.py [--total 1000000] [--variants plat,g1,g2]

Cas imbrique prototype (~960 triangles) x 100 (niveau A) x 100 (niveau B) x N
(niveau exterieur), N = total / 10^4. Variantes, chacune dans son serveur :
  plat : un ensemble `instances` de `total` matrices composees (le serveur
         d'avant `group` ne savait faire que ca) ;
  g1   : group G1 = 100 prototypes ; instances de G1 = 100 x N matrices ;
  g2   : group G2 = 100 x G1 (groupe de groupe) ; instances de G2 = N matrices.
Mesures : envoi -> 1re image, op serveur, RAM du serveur. Controle : les trois
variantes rendent la meme image (comparaison a basse resolution, apres un rendu
final de 32 spp). Plus : cycle refuse, delete d'un groupe utilise refuse,
groupe redefini -> instances et groupes dependants suivent.
Resultats : out/group_<total>.json, images out/group_<variante>_<total>.png.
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


def tr_rows(x, y, z, s):
    m = np.zeros((len(x), 16), np.float32)
    m[:, 0] = m[:, 5] = m[:, 10] = s
    m[:, 15] = 1
    m[:, 3], m[:, 7], m[:, 11] = x, y, z
    return m


def disk(n, r, seed):
    rng = np.random.default_rng(seed)
    a = rng.uniform(0, 2 * np.pi, n)
    d = r * np.sqrt(rng.uniform(0, 1, n))
    return d * np.cos(a), d * np.sin(a)


def compose(parent, child):
    """(P x 16) o (C x 16) -> (P*C x 16) : M_parent @ M_child, lignes de get_item."""
    P = parent.reshape(-1, 1, 4, 4).astype(np.float64)
    C = child.reshape(1, -1, 4, 4).astype(np.float64)
    return (P @ C).reshape(-1, 16).astype(np.float32)


def levels(total):
    n_out = max(1, total // 10000)
    ax, az = disk(100, 1.0, 1)
    A = tr_rows(ax, np.full(100, 0.3), az, 0.3)        # 100 prototypes dans G1
    bx, bz = disk(100, 9.0, 2)
    B = tr_rows(bx, np.zeros(100), bz, 1.0)             # 100 G1 dans G2
    ox, oz = disk(n_out, 60.0, 3)
    O = tr_rows(ox, np.zeros(n_out), oz, 1.0)           # N G2 dans la scene
    return A, B, O


def run(variant, total, extra_checks):
    A, B, O = levels(total)
    name = "ClarisseAddLux_grp_%s_%d" % (variant, os.getpid())
    shm = F.Shm(name, W, H)
    port = F.free_port()
    logp = os.path.join(F.OUT, "server_group_%s.log" % variant)
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", name, "--log", logp], cwd=F.REPO)
    res = {}
    sock = None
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
        p, tr, n = F.sol(80.0)
        t0 = time.perf_counter()
        c.send({"op": "begin"})
        c.send({"op": "material", "id": "mat/rouge", "props": {"type": "matte", "kd": [0.8, 0.05, 0.05]}})
        c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": None},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "shape", "id": "shape:proto"},
               [("points", "f32", sp), ("triangles", "u32", st), ("normals", "f32", sn)])
        if variant == "plat":
            mats = compose(compose(O, B), A)
            c.send({"op": "instances", "id": "foret", "shape": "shape:proto", "material": "mat/rouge", "object_id": 5},
                   [("matrices", "f32", mats)])
        elif variant == "g1":
            c.send({"op": "group", "id": "group:G1", "members": [{"shape": "shape:proto", "count": 100}]},
                   [("matrices", "f32", A)])
            c.send({"op": "instances", "id": "foret", "shape": "group:G1", "material": "mat/rouge", "object_id": 5},
                   [("matrices", "f32", compose(O, B))])
        else:
            c.send({"op": "group", "id": "group:G1", "members": [{"shape": "shape:proto", "count": 100}]},
                   [("matrices", "f32", A)])
            c.send({"op": "group", "id": "group:G2", "members": [{"shape": "group:G1", "count": 100}]},
                   [("matrices", "f32", B)])
            c.send({"op": "instances", "id": "foret", "shape": "group:G2", "material": "mat/rouge", "object_id": 5},
                   [("matrices", "f32", O)])
        c.send({"op": "light", "id": "soleil", "kind": "distant",
                "matrix": [1, 0, 0, 0, 0, 0.7, 0.7, 0, 0, -0.7, 0.7, 0, 0, 0, 0, 1], "intensity": 0.3})
        c.send({"op": "camera", "matrix": F.look_at((0, 35, 70), (0, 0, 0)), "fov_deg": 60})
        c.send({"op": "end"})
        c.last_status = None
        c.send({"op": "render", "mode": "final", "halt_spp": 32})
        while time.perf_counter() - t0 < 1800:
            c.poll(0.1)
            if c.last_status and c.last_status.get("state") == "done":
                break
        res["envoi_vers_image_s"] = round(time.perf_counter() - t0, 2)
        res["mem"] = proc_mem_mb(proc.pid)
        f, spp, flags, img = shm.read()
        res["spp"] = spp
        F.to_png(img, os.path.join(F.OUT, "group_%s_%d.png" % (variant, total)))
        # canal « rouge moins bleu » : les instances rouges sur le sol gris
        rb = img[:, :, 0] - img[:, :, 2]
        res["img"] = rb.reshape(H // 10, 10, W // 10, 10).mean(axis=(1, 3))
        res["couverture"] = float((img[:, :, 3] > 0.5).mean())

        if extra_checks and variant == "g2":
            n0 = len([m for m in c.logs if m.get("op") == "error"])
            # cycle : G1 qui contiendrait G2 (qui contient G1)
            c.send({"op": "group", "id": "group:G1", "members": [{"shape": "group:G2", "count": 1}]},
                   [("matrices", "f32", tr_rows([0], [0], [0], 1.0))])
            # delete d'un groupe utilise
            c.send({"op": "delete", "id": "group:G1"})
            t = time.perf_counter()
            while time.perf_counter() - t < 10 and len([m for m in c.logs if m.get("op") == "error"]) < n0 + 2:
                c.poll(0.1)
            errs = [m["msg"] for m in c.logs if m.get("op") == "error"][n0:]
            F.check("group : cycle et delete d'un groupe utilise refuses",
                    len(errs) == 2 and "cycle" in errs[0] and "encore utilise" in errs[1], str(errs))
            # G1 redefini (prototypes plus gros) : G2 refusionne et les instances suivent
            A2 = A.copy()
            A2[:, 0] = A2[:, 5] = A2[:, 10] = 0.12
            cov0 = res["couverture"]
            c.send({"op": "group", "id": "group:G1", "members": [{"shape": "shape:proto", "count": 100}]},
                   [("matrices", "f32", A2)])
            c.last_status = None
            c.send({"op": "render", "mode": "final", "halt_spp": 32})
            t = time.perf_counter()
            while time.perf_counter() - t < 600:
                c.poll(0.1)
                if c.last_status and c.last_status.get("state") == "done":
                    break
            f, spp, flags, img2 = shm.read()
            F.to_png(img2, os.path.join(F.OUT, "group_g2_redefini_%d.png" % total))
            # l'alpha compte aussi le sol (qui remplit l'image) : on compare les images
            rb2 = img2[:, :, 0] - img2[:, :, 2]
            small2 = rb2.reshape(H // 10, 10, W // 10, 10).mean(axis=(1, 3))
            d = float(np.abs(small2 - res["img"]).mean()) / (float(res["img"].mean()) or 1.0)
            F.check("group interieur redefini -> groupe exterieur et instances suivent",
                    d > 0.05, "rouge change de %.1f %% (prototypes 0,3 -> 0,12 ; foret dense, recouvrement)" % (100 * d))
        c.send({"op": "quit"})
        proc.wait(300)
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
    ops = []
    try:
        with open(logp, encoding="utf-8") as fh:
            for line in fh:
                if " mesures " in line:
                    ops = [x for x in json.loads(line.split(" mesures ", 1)[1])
                           if x.get("event") in ("op", "start", "group", "instances")]
    except Exception:  # noqa
        pass
    res["serveur"] = ops
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--total", type=int, default=1000000)
    ap.add_argument("--variants", default="plat,g1,g2")
    a = ap.parse_args()
    os.makedirs(F.OUT, exist_ok=True)
    R = {}
    for v in a.variants.split(","):
        # le controle de redefinition compare des images : a 10^7 la foret couvre tout le
        # champ et rien ne change a l'oeil ; il ne tourne qu'a 10^6 et moins
        R[v] = run(v, a.total, extra_checks=a.total <= 1000000)
        F.check("%s : %d instances -> image" % (v, a.total), R[v]["spp"] > 0,
                "%.1f s, RAM serveur %s" % (R[v]["envoi_vers_image_s"], R[v]["mem"]))
    names = list(R)
    for v in names[1:]:
        d = float(np.abs(R[v]["img"] - R[names[0]]["img"]).mean())
        ref = float(R[names[0]]["img"].mean()) or 1.0
        F.check("%s rend la meme scene que %s" % (v, names[0]), d / ref < 0.05,
                "ecart moyen %.4f (%.1f %% du niveau)" % (d, 100 * d / ref))
    out = {v: {k: x for k, x in r.items() if k != "img"} for v, r in R.items()}
    out["checks"] = F.CHECKS
    with open(os.path.join(F.OUT, "group_%d.json" % a.total), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, default=str)
    for v, r in out.items():
        if v == "checks":
            continue
        print("%-5s image %6.2f s  RAM %s" % (v, r["envoi_vers_image_s"], r["mem"]))
        for x in r["serveur"]:
            if x.get("event") in ("group", "instances", "start") or x.get("op") in ("group", "instances"):
                print("        ", {k: x[k] for k in x if k in ("event", "op", "id", "s", "membres", "n",
                                                            "triangles_fusionnes", "parse_s", "construction_s")})
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
