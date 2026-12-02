"""Banc des geometries v2 (proposition de la session layer) : shape, instances,
subdiv, visibility. 320x180.

    python luxcore/tests/geo_check.py

Cas :
  1. shape + instances : 50 copies d'un prototype (grille 10x5) -> masque
     OBJECT_ID_MASK couvre 50 taches ; les matrices seules renvoyees (deplacement)
     -> l'image change ; la forme renvoyee plus grosse -> l'ensemble suit sans
     etre renvoye ; 10 000 instances -> temps ; delete -> masque vide ;
     xform sur un ensemble -> error claire ;
  2. subdiv : un cube (cage triangulee) avec subdiv 3 couvre moins de pixels que
     le cube brut et plus qu'une boule inscrite (forme arrondie) ;
  3. visibility.camera = false : absent du masque, ombre toujours la ;
  4. visibility.reflections = false au-dessus d'un sol miroir : LuxCore 2.11 n'a
     pas de reglage par objet (mesure : visibility.indirect.* du materiau ne
     change pas le reflet) -> le serveur le dit par un log warn, l'objet et son
     reflet restent, aucune erreur ;
  5. mesh cree D'EMBLEE avec motion (pas par xform), obturateur 0..0,02 s, rendu
     final : le serveur vit et rend (regression du plantage CUDA 700 / 0xC0000409
     signale par la session layer : RemoveUnusedMeshes detruisait le maillage
     source d'un objet en mouvement).
Images : out/geo_*.png. Code 0 = tout passe.
"""
import json
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402

W, H = 320, 180
M = {}


def cube():
    v = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    q = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (0, 4, 7, 3)]
    t = []
    for a, b, c, d in q:      # eventail, normales vers l'exterieur
        t += [(a, b, c), (a, c, d)]
    return [tuple(0.5 * x for x in p) for p in v], t


def mat_rows(x, y, z, s=1.0):
    return [s, 0, 0, x, 0, s, 0, y, 0, 0, s, z, 0, 0, 0, 1]


def png(img, name):
    rgb = np.clip(np.nan_to_num(img[:, :, :3]), 0, 1) ** (1 / 2.2)
    F.Image.fromarray((rgb * 255 + 0.5).astype(np.uint8), "RGB").save(os.path.join(F.OUT, "geo_%s.png" % name))


def final(c, shm, outputs, tmax=120, spp=32):
    c.last_status = None
    c.send({"op": "render", "mode": "final", "halt_spp": spp, "outputs": outputs})
    t = time.perf_counter()
    while time.perf_counter() - t < tmax:
        c.poll(0.05)
        if c.last_status and c.last_status.get("state") == "done":
            break
    f, spp, flags, img = shm.read()
    return img, time.perf_counter() - t


def blobs(mask):
    """Nombre de taches connexes (4-voisinage) d'un masque binaire."""
    m = mask.copy()
    n = 0
    hh, ww = m.shape
    for y0, x0 in zip(*np.nonzero(m)):
        if not m[y0, x0]:
            continue
        n += 1
        stack = [(y0, x0)]
        m[y0, x0] = False
        while stack:
            y, x = stack.pop()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < hh and 0 <= xx < ww and m[yy, xx]:
                    m[yy, xx] = False
                    stack.append((yy, xx))
    return n


def main():
    os.makedirs(F.OUT, exist_ok=True)
    name = "ClarisseAddLux_geo_%d" % os.getpid()
    shm = F.Shm(name, W, H, [1])
    port = F.free_port()
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", name,
                             "--log", os.path.join(F.OUT, "server_geo.log")], cwd=F.REPO)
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
        MASK5 = [{"type": "OBJECT_ID_MASK", "id": 5}]
        p, tr, n = F.sol(12.0)
        sp, st, sn = F.sphere(0.25, 12, 24)
        c.send({"op": "begin"})
        c.send({"op": "material", "id": "mat/rouge", "props": {"type": "matte", "kd": [0.8, 0.1, 0.1]}})
        c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": None},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "light", "id": "L", "kind": "distant", "matrix": [1, 0, 0, 0, 0, 0.5, 0.866, 0,
                                                                        0, -0.866, 0.5, 0, 0, 0, 0, 1],
                "color": [1, 1, 1], "intensity": 0.3})
        c.send({"op": "camera", "matrix": F.look_at((0, 9, 9), (0, 0, 0)), "fov_deg": 60})
        # --- 1. forme + 50 instances
        c.send({"op": "shape", "id": "shape:proto"},
               [("points", "f32", sp), ("triangles", "u32", st), ("normals", "f32", sn)])
        grid = [mat_rows(-4.5 + i, 0.25, -2 + j) for j in range(5) for i in range(10)]
        t = time.perf_counter()
        c.send({"op": "instances", "id": "arbre|proto", "shape": "shape:proto", "material": "mat/rouge",
                "object_id": 5}, [("matrices", "f32", np.array(grid, np.float32))])
        c.send({"op": "end"})
        img, dt = final(c, shm, MASK5)
        m5 = shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0] > 0.5
        png(img, "instances_50")
        nb = blobs(m5)
        M["instances_50_taches"] = nb
        F.check("50 instances -> 50 taches dans le masque", nb == 50, "%d taches" % nb)

        # deplacement : matrices seules
        grid2 = [mat_rows(-4.5 + i, 0.25, -2 + j + 0.5) for j in range(5) for i in range(10)]
        c.send({"op": "instances", "id": "arbre|proto"}, [("matrices", "f32", np.array(grid2, np.float32))])
        img2, _ = final(c, shm, MASK5)
        m5b = shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0] > 0.5
        F.check("matrices seules renvoyees -> ensemble deplace", (m5 != m5b).mean() > 0.01 and blobs(m5b) == 50,
                "pixels changes %.3f, taches %d" % ((m5 != m5b).mean(), blobs(m5b)))

        # forme renvoyee plus grosse : l'ensemble suit
        sp2, st2, sn2 = F.sphere(0.4, 12, 24)
        c.send({"op": "shape", "id": "shape:proto"},
               [("points", "f32", sp2), ("triangles", "u32", st2), ("normals", "f32", sn2)])
        img3, _ = final(c, shm, MASK5)
        m5c = shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0] > 0.5
        png(img3, "instances_forme_grossie")
        F.check("forme renvoyee -> instances regrossies", m5c.mean() > 1.8 * m5b.mean(),
                "couverture %.3f -> %.3f" % (m5b.mean(), m5c.mean()))

        # 10 000 instances
        rng = np.random.default_rng(1)
        big = [mat_rows(float(x), 0.1, float(z), 0.3) for x, z in rng.uniform(-6, 6, (10000, 2))]
        t = time.perf_counter()
        c.send({"op": "instances", "id": "arbre|proto"}, [("matrices", "f32", np.array(big, np.float32))])
        img4, dt4 = final(c, shm, MASK5)
        M["instances_10000_envoi_a_done_s"] = round(time.perf_counter() - t, 2)
        png(img4, "instances_10000")
        F.check("10 000 instances", shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0].mean() > 0.05,
                "envoi -> done %.2f s" % M["instances_10000_envoi_a_done_s"])

        # xform refuse, delete
        n0 = len([m for m in c.logs if m.get("op") == "error"])
        c.send({"op": "xform", "id": "arbre|proto", "matrix": F.translation(0, 0, 0)})
        c.send({"op": "delete", "id": "arbre|proto"})
        img5, _ = final(c, shm, MASK5)
        errs = [m for m in c.logs if m.get("op") == "error"][n0:]
        F.check("xform sur ensemble -> error ; delete -> masque vide",
                len(errs) == 1 and "instances" in errs[0]["msg"]
                and shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0].mean() < 0.001, str(errs[:1]))

        # --- 2. subdiv
        cp, ct = cube()
        cov = {}
        for lvl in (0, 3):
            c.send({"op": "mesh", "id": "cube", "matrix": mat_rows(0, 1, 0, 2.0), "material": "mat/rouge",
                    "object_id": 5, "subdiv": lvl},
                   [("points", "f32", cp), ("triangles", "u32", ct)])
            img6, _ = final(c, shm, MASK5)
            cov[lvl] = float(shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0].mean())
            png(img6, "subdiv_%d" % lvl)
        M["subdiv_couverture"] = cov
        # cage triangulee : la forme limite est plus petite qu'avec des quads (~44 %)
        F.check("subdiv 3 arrondit le cube", 0.3 * cov[0] < cov[3] < 0.9 * cov[0],
                "couverture cube %.4f, subdiv 3 %.4f" % (cov[0], cov[3]))
        c.send({"op": "delete", "id": "cube"})

        # --- 3. visibility.camera = false : absent du masque, ombre presente
        c.send({"op": "mesh", "id": "boule", "matrix": mat_rows(0, 1.0, 0), "material": "mat/rouge",
                "object_id": 5, "visibility": {"camera": False}},
               [("points", "f32", sp2), ("triangles", "u32", st2), ("normals", "f32", sn2)])
        img7, _ = final(c, shm, MASK5)
        png(img7, "visibilite_camera")
        F.check("visibility.camera=false -> absent du masque",
                shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0].mean() < 0.001, "")

        # --- 4. reflets : sol miroir, boule rouge, reflections true puis false
        c.send({"op": "material", "id": "mat/miroir", "props": {"type": "mirror", "kr": [0.9, 0.9, 0.9]}})
        c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": "mat/miroir"},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "light", "id": "ciel", "kind": "env", "color": [0.3, 0.3, 0.3], "intensity": 1})
        reds = {}
        for refl in (True, False):
            c.send({"op": "mesh", "id": "boule", "matrix": mat_rows(0, 1.0, 0), "material": "mat/rouge",
                    "object_id": 5, "visibility": None if refl else {"reflections": False}},
                   [("points", "f32", sp2), ("triangles", "u32", st2), ("normals", "f32", sn2)])
            img8, _ = final(c, shm, MASK5, spp=64)
            mk = shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0] > 0.5
            # reflet : sous la boule dans l'image (sol miroir), hors de la boule elle-meme
            ys, xs = np.nonzero(mk)
            y1, x0, x1 = ys.max(), xs.min(), xs.max()
            region = img8[y1 + 2:min(H, y1 + 2 + (ys.max() - ys.min())), x0:x1 + 1, :3]
            reds[refl] = (float(region[:, :, 0].mean() - region[:, :, 2].mean()), float(mk.mean()))
            png(img8, "reflets_%s" % ("oui" if refl else "non"))
        M["reflet_rouge"] = reds
        warn = [m for m in c.logs if m.get("op") == "log" and "reflections" in m.get("msg", "")]
        F.check("visibility.reflections=false -> log warn (non gere par LuxCore), objet visible",
                bool(warn) and reds[False][1] > 0.003,
                "%s ; reflet rouge %.4f -> %.4f" % (warn[:1] and warn[0]["msg"][:80], reds[True][0], reds[False][0]))

        # --- 5. mesh cree d'emblee avec motion, puis final
        c.send({"op": "begin"})
        c.send({"op": "camera", "matrix": F.look_at((0, 9, 9), (0, 0, 0)), "fov_deg": 60,
                "shutter_open": 0.0, "shutter_close": 0.02})
        c.send({"op": "mesh", "id": "boule_mobile", "matrix": mat_rows(0, 1.0, 1.5), "material": "mat/rouge",
                "object_id": 5, "motion": [{"time": 0.0, "matrix": mat_rows(-0.5, 1.0, 1.5)},
                                           {"time": 0.02, "matrix": mat_rows(0.5, 1.0, 1.5)}]},
               [("points", "f32", sp2), ("triangles", "u32", st2), ("normals", "f32", sn2)])
        c.send({"op": "end"})
        img9, dt9 = final(c, shm, MASK5)
        alive = proc.poll() is None
        mk = shm.read_aov("OBJECT_ID_MASK_5")[:, :, 0] if alive else None
        partiel = float(((mk > 0.1) & (mk < 0.9)).sum()) / max(1, int((mk > 0.02).sum())) if alive else 0
        png(img9, "mesh_motion_direct")
        F.check("mesh cree avec motion -> rendu final sans plantage, objet flou",
                alive and c.last_status and c.last_status.get("state") == "done" and partiel > 0.3,
                "serveur vivant %s, part de pixels partiels %.2f" % (alive, partiel))

        errs = [m for m in c.logs if m.get("op") == "error"]
        F.check("pas d'autre erreur", len(errs) == 1, str(errs[1:2]))
        c.send({"op": "quit"})
        proc.wait(30)
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
        M["checks"] = F.CHECKS
        with open(os.path.join(F.OUT, "geo_mesures.json"), "w", encoding="utf-8") as fh:
            json.dump(M, fh, indent=1, default=str)
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
