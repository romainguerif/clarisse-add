"""Banc court des types de lumiere du pont (320x180, ~1 s de rendu par lumiere).

    python luxcore/tests/lights_check.py

Scene : sol 12x12 + sphere mate, repere Clarisse (Y haut). Pour chaque type
(point, spot, distant, area, env) on supprime la lumiere precedente (op delete),
on pose la nouvelle, on attend ~1 s, on ecrit out/lumiere_<type>.png et on
verifie que le sol devant la camera est eclaire (une direction inversee donne
un sol noir). Le spot vise le centre : centre plus clair que le bord.
Teste aussi un mesh sans materiau (gris par defaut) et un materiau inconnu.
"""
import math
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402

W, H = 320, 180


def rot_x(deg, t=(0, 0, 0)):
    """rotation autour de X (ligne par ligne), puis translation."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [1, 0, 0, t[0], 0, c, -s, t[1], 0, s, c, t[2], 0, 0, 0, 1]


def main():
    os.makedirs(F.OUT, exist_ok=True)
    name = "ClarisseAddLux_lights_%d" % os.getpid()
    shm = F.Shm(name, W, H)
    port = F.free_port()
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", name,
                             "--log", os.path.join(F.OUT, "server_lights.log")], cwd=F.REPO)
    ok_all = True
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
        c.send({"op": "begin"})
        p, tr, n = F.sol(6.0)
        # sans materiau -> gris par defaut ; la sphere demande un materiau inconnu -> gris + log
        c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": None},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        p, tr, n = F.sphere(0.5, 24, 48)
        c.send({"op": "mesh", "id": "boule", "matrix": F.translation(0, 0.5, 0), "material": "n_existe_pas"},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "camera", "matrix": F.look_at((0, 4, 7), (0, 0, 0)), "fov_deg": 60})
        c.send({"op": "light", "id": "L", "kind": "point", "matrix": F.translation(0, 4, 0),
                "color": [1, 1, 1], "intensity": 30})
        c.send({"op": "end"})
        c.send({"op": "render", "mode": "interactive", "caustics": False})
        shm.wait_frame_after(0, 60)      # 1re image (demarrage de session)

        quad = ([(-0.5, 0, -0.5), (0.5, 0, -0.5), (0.5, 0, 0.5), (-0.5, 0, 0.5)], [(0, 1, 2), (0, 2, 3)])
        cases = [
            ("point", {"kind": "point", "matrix": F.translation(0, 4, 0), "intensity": 30}, None),
            # spot a 4 m, oriente vers -Y (rotation -90 deg autour de X : -Z local -> -Y)
            ("spot", {"kind": "spot", "matrix": rot_x(-90, (0, 4, 0)), "intensity": 30, "cone_deg": 20}, None),
            # distant : voyage vers -Z local ; incline de -60 deg -> vers le bas et vers -Z
            ("distant", {"kind": "distant", "matrix": rot_x(-60), "intensity": 3}, None),
            # area : quad a 3 m ; triangles (0,1,2) vus de dessous -> normale -Y, emet vers le sol
            ("area", {"kind": "area", "matrix": F.translation(0, 3, 0), "intensity": 20}, quad),
            ("env", {"kind": "env", "intensity": 1}, None),
        ]
        for kind, light, mesh in cases:
            f0 = shm.frame()
            c.send({"op": "begin"})
            c.send({"op": "delete", "id": "L"})
            head = dict({"op": "light", "id": "L", "color": [1, 1, 1]}, **light)
            if mesh:
                c.send(head, [("points", "f32", mesh[0]), ("triangles", "u32", mesh[1])])
            else:
                c.send(head)
            c.send({"op": "end"})
            time.sleep(1.2)
            c.poll()
            f, spp, flags, img = shm.read()
            F.to_png(img, os.path.join(F.OUT, "lumiere_%s.png" % kind))
            lum = img[:, :, :3].mean(axis=2)
            floor = float(lum[int(H * 0.80):, :].mean())          # bas de l'image = sol devant
            centre = float(lum[int(H * 0.72):int(H * 0.9), int(W * 0.35):int(W * 0.65)].mean())
            bord = float(lum[int(H * 0.85):, :int(W * 0.1)].mean())
            if kind == "spot":       # disque eclaire sous la sphere, le reste dans le noir
                disque = float((lum > 10 * max(bord, 1e-5)).mean())
                ok = f > f0 and 0.005 < disque < 0.3
                centre = disque          # affiche : part de l'image dans le disque
            else:
                ok = f > f0 and floor > 0.01
            ok_all &= ok
            print("[%s] %-8s frame %d spp %d sol %.4f centre %.4f bord %.4f"
                  % ("OK" if ok else "ECHEC", kind, f, spp, floor, centre, bord), flush=True)
        # area en flux fixe (contrat v3 : gain = intensity x 4 / A) : meme intensite,
        # carre de 1 m2 puis de 4 m2 a 3 m -> meme eclairement du sol (a ~15 % pres :
        # le grand carre eclaire un peu plus large)
        sols = {}
        for half in (0.5, 1.0):
            q = ([(-half, 0, -half), (half, 0, -half), (half, 0, half), (-half, 0, half)],
                 [(0, 1, 2), (0, 2, 3)])
            f0 = shm.frame()
            c.send({"op": "begin"})
            c.send({"op": "delete", "id": "L"})
            c.send({"op": "light", "id": "L", "kind": "area", "matrix": F.translation(0, 3, 0),
                    "color": [1, 1, 1], "intensity": 5},
                   [("points", "f32", q[0]), ("triangles", "u32", q[1])])
            c.send({"op": "end"})
            time.sleep(1.2)
            f, spp, flags, img = shm.read()
            sols[half] = float(img[int(H * 0.8):, :, :3].mean())
        ratio = sols[1.0] / max(sols[0.5], 1e-9)
        ok = 0.85 < ratio < 1.25
        ok_all &= ok
        print("[%s] area en flux : sol %.4f (1 m2) / %.4f (4 m2), rapport %.2f"
              % ("OK" if ok else "ECHEC", sols[0.5], sols[1.0], ratio), flush=True)
        errs = [m for m in c.logs if m.get("op") == "error"]
        warn_mat = [m for m in c.logs if "n_existe_pas" in m.get("msg", "")]
        print("[%s] materiau inconnu signale par un log" % ("OK" if warn_mat else "ECHEC"))
        print("[%s] aucune erreur %s" % ("OK" if not errs else "ECHEC", errs))
        ok_all &= bool(warn_mat) and not errs
        c.send({"op": "quit"})
        proc.wait(20)
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
