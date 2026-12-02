"""Banc de cadrage : le fov_deg HORIZONTAL du contrat est-il bien respecte ?

    python luxcore/tests/camera_check.py

Camera a 5 m au-dessus d'un carre emissif (lumiere area, face vers le haut),
regardant vers -Y. Le demi-cote du carre vaut 0,8 x 5 x tan(fov_h / 2) : il doit
couvrir 80 % de la LARGEUR de l'image, en paysage (320x180) comme en portrait
(180x320). Le portrait passe par un 2e hello avec un nouveau shm (changement de
resolution, contrat par. 3). Images : out/cadrage_<l>x<h>.png.
"""
import math
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402

HFOV = 60.0
D = 5.0
COVER = 0.8


def measure(shm, c, f0):
    r, _ = shm.wait_frame_after(f0, 30)
    time.sleep(0.8)
    c.poll()
    f, spp, flags, img = shm.read()
    lum = img[:, :, :3].mean(axis=2)
    row = lum[shm.h // 2]
    col = lum[:, shm.w // 2]
    thr = 0.5 * float(row.max())
    wfrac = float((row > thr).mean())
    hpix = int((col > thr).sum())
    return img, wfrac, hpix, spp


def main():
    os.makedirs(F.OUT, exist_ok=True)
    port = F.free_port()
    sizes = [(320, 180), (180, 320)]
    shms = [F.Shm("ClarisseAddLux_cam%d_%d" % (i, os.getpid()), w, h) for i, (w, h) in enumerate(sizes)]
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm",
                             "ClarisseAddLux_cam0_%d" % os.getpid(),
                             "--log", os.path.join(F.OUT, "server_camera.log")], cwd=F.REPO)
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
        a = COVER * D * math.tan(math.radians(HFOV) / 2)
        quad = [(-a, 0, -a), (-a, 0, a), (a, 0, a), (a, 0, -a)]   # normale +Y (vers la camera)
        for i, (w, h) in enumerate(sizes):
            shm = shms[i]
            f0 = shm.frame()
            c.send({"op": "hello", "version": 1, "width": w, "height": h,
                    "shm": "ClarisseAddLux_cam%d_%d" % (i, os.getpid())})
            c.wait_op("hello_ok", 60)
            if i == 0:
                c.send({"op": "begin"})
                c.send({"op": "light", "id": "carre", "kind": "area", "matrix": F.translation(0, 0, 0),
                        "color": [1, 1, 1], "intensity": 1},
                       [("points", "f32", quad), ("triangles", "u32", [(0, 1, 2), (0, 2, 3)])])
                c.send({"op": "end"})
            # la camera depend de W/H : on la renvoie apres chaque hello (comme LayerLux)
            c.send({"op": "camera", "matrix": F.look_at((0, D, 0), (0, 0, 0), up=(0, 0, -1)), "fov_deg": HFOV})
            if i == 0:
                c.send({"op": "render", "mode": "interactive", "caustics": False})
            img, wfrac, hpix, spp = measure(shm, c, f0)
            # PNG direct (le controle d alpha de fake_client ne vaut pas ici : fond noir voulu)
            rgb = np.clip(np.nan_to_num(img[:, :, :3]), 0, 1) ** (1 / 2.2)
            F.Image.fromarray((rgb * 255 + 0.5).astype(np.uint8), "RGB").save(
                os.path.join(F.OUT, "cadrage_%dx%d.png" % (w, h)))
            # hauteur attendue du carre en pixels : meme echelle que la largeur
            hexp = COVER * w            # carre : autant de pixels en haut qu'en large
            ok = abs(wfrac - COVER) < 0.03 and abs(hpix - min(hexp, h)) < 0.04 * w + 2
            ok_all &= ok
            print("[%s] %dx%d : carre = %.1f %% de la largeur (attendu %.0f %%), %d px de haut "
                  "(attendu %d), spp %d" % ("OK" if ok else "ECHEC", w, h, wfrac * 100, COVER * 100,
                                            hpix, min(hexp, h), spp), flush=True)
        errs = [m for m in c.logs if m.get("op") == "error"]
        ok_all &= not errs
        print("[%s] aucune erreur %s" % ("OK" if not errs else "ECHEC", errs))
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
