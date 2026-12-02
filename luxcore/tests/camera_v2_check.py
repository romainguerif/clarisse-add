"""Banc des cameras du contrat v2.5 (320x180, ~1 s de rendu par cas).

    python luxcore/tests/camera_v2_check.py

Mire : carre emissif (lumiere area face vers le haut) de demi-cote a, vu d'en haut
a D = 5 m (meme montage que camera_check.py). Cas :
- reference perspective (fov 60) : le carre couvre 80 % de la largeur ;
- orthographic, ortho_width = 2a / 0,8 : 80 % aussi ;
- screen_window [0.25, 0] (decalage de film = fraction de la largeur) : le carre
  glisse de 25 % vers la gauche (son bord droit passe de 0,90 a 0,65) ;
- spherical : rend sans erreur, carre visible ;
- profondeur de champ : lens_radius 0,25, mise au point a 5 m (net) puis a 1,5 m (flou) ;
- obturateur + matrix_close = matrix : cadrage identique a la reference
  (valide le sens de scene.camera.motion) ; puis matrix_close decalee de 1 m en X :
  bord flou en X, net en Y ;
- clip_near 6 m : le carre (a 5 m) disparait.
Images : out/cam2_<cas>.png. Code 0 = tout passe.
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
HFOV = 60.0
D = 5.0
A = 0.8 * D * math.tan(math.radians(HFOV) / 2)


def edge_width(profile):
    """Nombre de pixels de transition (entre 10 % et 90 % du max) sur un profil."""
    mx = float(profile.max()) or 1.0
    return int(((profile > 0.1 * mx) & (profile < 0.9 * mx)).sum())


def main():
    os.makedirs(F.OUT, exist_ok=True)
    name = "ClarisseAddLux_cam2_%d" % os.getpid()
    shm = F.Shm(name, W, H)
    port = F.free_port()
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", name,
                             "--log", os.path.join(F.OUT, "server_camera_v2.log")], cwd=F.REPO)
    sock = None
    res = {}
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
        quad = [(-A, 0, -A), (-A, 0, A), (A, 0, A), (A, 0, -A)]     # normale +Y
        cam = F.look_at((0, D, 0), (0, 0, 0), up=(0, 0, -1))
        c.send({"op": "begin"})
        c.send({"op": "light", "id": "carre", "kind": "area", "matrix": F.translation(0, 0, 0),
                "color": [1, 1, 1], "intensity": 1},
               [("points", "f32", quad), ("triangles", "u32", [(0, 1, 2), (0, 2, 3)])])
        c.send({"op": "camera", "matrix": cam, "fov_deg": HFOV})
        c.send({"op": "end"})
        c.send({"op": "render", "mode": "interactive", "caustics": False})
        shm.wait_frame_after(0, 60)

        cam_close = list(cam)
        cam_close[3] += 1.0          # +1 m en X (translation en (0, 3))
        cases = [
            ("reference", {}),
            ("ortho", {"kind": "orthographic", "ortho_width": 2 * A / 0.8}),
            ("decalage", {"screen_window": [0.25, 0.0]}),
            ("spherique", {"kind": "spherical"}),
            ("environnement_180", {"kind": "environment", "environment_deg": 180.0}),
            ("dof_net", {"lens_radius": 0.25, "focus_distance": D}),
            ("dof_flou", {"lens_radius": 0.25, "focus_distance": 1.5}),
            ("bouge_nul", {"shutter_open": 0.0, "shutter_close": 1.0, "matrix_close": cam}),
            ("bouge_x", {"shutter_open": 0.0, "shutter_close": 1.0, "matrix_close": cam_close}),
            ("clip", {"clip_near": 6.0}),
        ]
        for nm, extra in cases:
            f0 = shm.frame()
            head = dict({"op": "camera", "matrix": cam, "fov_deg": HFOV}, **extra)
            c.send({"op": "begin"})
            c.send(head)
            c.send({"op": "end"})
            shm.wait_frame_after(f0, 10)
            time.sleep(1.0)
            c.poll()
            f, spp, flags, img = shm.read()
            rgb = np.clip(np.nan_to_num(img[:, :, :3]), 0, 1) ** (1 / 2.2)
            F.Image.fromarray((rgb * 255 + 0.5).astype(np.uint8), "RGB").save(
                os.path.join(F.OUT, "cam2_%s.png" % nm))
            lum = img[:, :, :3].mean(axis=2)
            row, col = lum[H // 2], lum[:, W // 2]
            thr = 0.5 * max(float(lum.max()), 1e-6)
            cols = np.nonzero(row > thr)[0]
            res[nm] = {
                "spp": spp,
                "wfrac": float((row > thr).mean()),
                "centre": float(cols.mean() / W) if len(cols) else None,
                "droite": float((cols.max() + 1) / W) if len(cols) else None,
                "lit": float((lum > thr).mean()),
                # transitions mesurees sur le bord gauche (x) et le bord haut (y)
                "edge_x": edge_width(row[: W // 2]),
                "edge_y": edge_width(col[: H // 2]),
            }
            print("  %-10s %s" % (nm, {k: (round(v, 3) if isinstance(v, float) else v)
                                       for k, v in res[nm].items()}), flush=True)

        r = res
        F.check("reference : 80 % de la largeur", abs(r["reference"]["wfrac"] - 0.8) < 0.03, str(r["reference"]))
        F.check("ortho : 80 % de la largeur", abs(r["ortho"]["wfrac"] - 0.8) < 0.03, str(r["ortho"]))
        # le carre (0,10..0,90 de la largeur) glisse de 25 % vers la gauche : bord droit a 0,65
        F.check("screen_window [0.25, 0] : bord droit 0,90 -> 0,65",
                r["decalage"]["droite"] is not None and abs(r["decalage"]["droite"] - 0.65) < 0.02,
                str(r["decalage"]))
        F.check("spherique : carre visible", 0.001 < r["spherique"]["lit"] < 0.5, str(r["spherique"]))
        F.check("environment 180 deg : carre plus grand qu en 360", r["environnement_180"]["lit"] > 1.5 * r["spherique"]["lit"],
                "%.4f vs %.4f" % (r["environnement_180"]["lit"], r["spherique"]["lit"]))
        F.check("dof : net a 5 m, flou a 1,5 m",
                r["dof_flou"]["edge_x"] >= 3 * max(r["dof_net"]["edge_x"], 1), "%s / %s"
                % (r["dof_net"]["edge_x"], r["dof_flou"]["edge_x"]))
        F.check("obturateur, matrix_close = matrix : cadrage de reference",
                abs(r["bouge_nul"]["wfrac"] - 0.8) < 0.03 and r["bouge_nul"]["edge_x"] <= r["reference"]["edge_x"] + 2,
                str(r["bouge_nul"]))
        F.check("flou de bouge en X : bord X flou, bord Y net",
                r["bouge_x"]["edge_x"] >= 3 * max(r["bouge_x"]["edge_y"], 1), str(r["bouge_x"]))
        F.check("clip_near 6 m : carre coupe", r["clip"]["lit"] < 0.001, str(r["clip"]))
        errs = [m for m in c.logs if m.get("op") == "error"]
        F.check("aucune erreur", not errs, str(errs[:2]))
        c.send({"op": "quit"})
        proc.wait(20)
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
