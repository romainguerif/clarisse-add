"""Banc du contrat v2 (serveur) : materiaux/textures references, visibilite,
groupes de radiance, rendu final + AOV, changement de resolution.

    python luxcore/tests/v2_check.py

Scene (repere Clarisse, Y haut) : sol a damier (texture checkerboard2d referencee
par {"tex": id}, UV), sphere A a gauche en materiau mix (rouge/bleu references par
{"mat": id}, id materiau 11, object_id 3), sphere B a droite invisible a la camera
(object_id 7, camera_visible false), lumiere rouge a gauche (groupe 0), bleue a
droite (groupe 1).

Etapes : interactif 320x180 -> changement de resolution (hello 400x224, nouveau
shm) -> final halt_spp avec AOV -> final halt_time sans AOV. Images dans
out/v2_*.png, chiffres dans out/v2_mesures.json. Code 0 = tout passe.
"""
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_client as F  # noqa: E402

OUTPUTS = ["ALPHA", {"type": "DEPTH"}, "ALBEDO", "SHADING_NORMAL", "DIRECT_DIFFUSE", "OBJECT_ID",
           {"name": "OBJECT_ID_MASK", "id": 3}, {"name": "OBJECT_ID_MASK", "id": 7},
           {"name": "MATERIAL_ID_MASK", "id": 11},
           {"name": "RADIANCE_GROUP", "id": 0}, {"name": "RADIANCE_GROUP", "id": 1}, "POSITION"]
CHANNELS = [1, 1, 3, 3, 3, 1, 1, 1, 1, 3, 3, 3]
LABELS = ["ALPHA", "DEPTH", "ALBEDO", "SHADING_NORMAL", "DIRECT_DIFFUSE", "OBJECT_ID",
          "OBJECT_ID_MASK_3", "OBJECT_ID_MASK_7", "MATERIAL_ID_MASK_11",
          "RADIANCE_GROUP_0", "RADIANCE_GROUP_1", "POSITION"]
M = {}


def sol_uv(demi):
    p, tr, n = F.sol(demi)
    uv = [(0, 0), (0, 6), (6, 6), (6, 0)]
    return p, tr, n, uv


def png(img, name, norm=False):
    img = np.nan_to_num(img)
    if img.shape[2] == 1:
        img = np.repeat(img, 3, axis=2)
    elif img.shape[2] == 2:
        img = np.concatenate([img, np.zeros_like(img[:, :, :1])], axis=2)
    rgb = img[:, :, :3].astype(np.float64)
    if norm:
        rgb = np.abs(rgb)
        mx = float(rgb.max()) or 1.0
        rgb = rgb / mx
        rgb = np.clip(rgb, 0, 1)
    else:
        rgb = np.clip(rgb, 0, None) ** (1 / 2.2)
    F.Image.fromarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB").save(
        os.path.join(F.OUT, "v2_%s.png" % name))


def wait_state(c, state, tmax):
    t = time.perf_counter()
    while time.perf_counter() - t < tmax:
        c.poll(0.05)
        if c.last_status and c.last_status.get("state") == state:
            return time.perf_counter() - t
    return None


def main():
    os.makedirs(F.OUT, exist_ok=True)
    pid = os.getpid()
    shm1 = F.Shm("ClarisseAddLux_v2a_%d" % pid, 320, 180)
    # le 2e mapping (apres changement de resolution) est dimensionne pour les AOV
    shm2 = F.Shm("ClarisseAddLux_v2b_%d" % pid, 400, 224, CHANNELS)
    port = F.free_port()
    proc = subprocess.Popen([F.PYTHON, F.SERVER, "--port", str(port), "--shm", "ClarisseAddLux_v2a_%d" % pid,
                             "--log", os.path.join(F.OUT, "server_v2.log")], cwd=F.REPO)
    sock = None
    try:
        t = time.perf_counter()
        while sock is None and time.perf_counter() - t < 30:
            try:
                sock = F.socket.create_connection(("127.0.0.1", port), timeout=1)
            except OSError:
                time.sleep(0.1)
        c = F.Client(sock)
        c.send({"op": "hello", "version": 1, "width": 320, "height": 180})
        c.wait_op("hello_ok", 60)

        c.send({"op": "begin"})
        # textures d'abord, puis materiaux (contrat v2.2)
        c.send({"op": "texture", "id": "tex/damier", "props": {
            "type": "checkerboard2d", "texture1": [0.8, 0.8, 0.8], "texture2": [0.05, 0.05, 0.05]}})
        c.send({"op": "material", "id": "mat/sol", "props": {"type": "matte", "kd": {"tex": "tex/damier"}}})
        c.send({"op": "material", "id": "mat/rouge", "props": {"type": "matte", "kd": [0.8, 0.0, 0.0]}})
        c.send({"op": "material", "id": "mat/bleu", "props": {"type": "matte", "kd": [0.0, 0.0, 0.8]}})
        c.send({"op": "material", "id": "mat/mix", "props": {
            "type": "mix", "material1": {"mat": "mat/rouge"}, "material2": {"mat": "mat/bleu"},
            "amount": 0.5, "id": 11}})
        # reference inconnue : doit donner un log warn, pas une erreur
        c.send({"op": "material", "id": "mat/orpheline", "props": {"type": "matte", "kd": {"tex": "tex/absente"}}})
        p, tr, n, uv = sol_uv(6.0)
        c.send({"op": "mesh", "id": "sol", "matrix": F.translation(0, 0, 0), "material": "mat/sol"},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n), ("uvs", "f32", uv)])
        p, tr, n = F.sphere(0.5, 32, 64)
        c.send({"op": "mesh", "id": "sphereA", "matrix": F.translation(-1.0, 0.5, 0), "material": "mat/mix",
                "object_id": 3},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "mesh", "id": "sphereB", "matrix": F.translation(1.0, 0.5, 0), "material": "mat/rouge",
                "object_id": 7, "camera_visible": False, "shadow_visible": True},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "light", "id": "L0", "kind": "point", "matrix": F.translation(-3, 3, 2),
                "color": [1, 0.1, 0.1], "intensity": 40, "group": 0})
        c.send({"op": "light", "id": "L1", "kind": "point", "matrix": F.translation(3, 3, 2),
                "color": [0.1, 0.1, 1], "intensity": 40, "group": 1})
        c.send({"op": "camera", "matrix": F.look_at((0, 2.5, 5), (0, 0.4, 0)), "fov_deg": 60})
        c.send({"op": "end"})
        c.send({"op": "render", "mode": "interactive", "caustics": False})
        r, _ = shm1.wait_frame_after(0, 60)
        time.sleep(1.0)
        f, spp, flags, img = shm1.read()
        png(img, "interactif_320x180")
        F.check("interactif 320x180", r is not None and img.shape == (180, 320, 4), "spp %d" % spp)

        # --- changement de resolution : nouveau shm, la camera est recalculee par le serveur
        f0 = shm2.frame()
        t = time.perf_counter()
        c.send({"op": "hello", "version": 1, "width": 400, "height": 224,
                "shm": "ClarisseAddLux_v2b_%d" % pid})
        c.wait_op("hello_ok", 60)
        r, _ = shm2.wait_frame_after(f0, 30)
        M["resize_to_first_frame_s"] = round(time.perf_counter() - t, 3)
        time.sleep(0.8)
        f, spp, flags, img2 = shm2.read()
        png(img2, "interactif_400x224")
        w, h = F.struct.unpack_from("<II", shm2.mm, 8)
        # meme cadrage (fov horizontal) : la sphere A garde la meme position relative
        def centre_x(im):
            lum = im[:, :, :3].sum(axis=2)
            band = lum[int(im.shape[0] * 0.45):int(im.shape[0] * 0.75)]
            cols = band.mean(axis=0)
            return float(np.argmax(cols)) / im.shape[1]
        F.check("changement de resolution", r is not None and (w, h) == (400, 224),
                "1re image %.2f s, en-tete %dx%d" % (M["resize_to_first_frame_s"], w, h))

        # --- rendu final + AOV
        t = time.perf_counter()
        c.last_status = None
        exr_path = os.path.join(F.OUT, "v2_final.exr")
        if os.path.exists(exr_path):
            os.remove(exr_path)
        c.send({"op": "render", "mode": "final", "halt_spp": 64, "outputs": OUTPUTS, "write_exr": exr_path})
        dt = wait_state(c, "done", 120)
        M["final_halt_spp_64_s"] = None if dt is None else round(dt, 2)
        F.check("final halt_spp -> done", dt is not None, "%s s, status %s" % (dt, c.last_status))
        table = shm2.aov_table()
        M["aov_table"] = table
        F.check("table AOV", [x[0] for x in table] == LABELS and [x[1] for x in table] == CHANNELS,
                str([(a, b) for a, b, _ in table]))
        f, spp, flags, beauty = shm2.read()
        png(beauty, "final_beauty")
        # EXR multicanal ecrit par le serveur
        try:
            import OpenEXR
            with OpenEXR.File(exr_path, separate_channels=True) as ef:
                chans = ef.channels()
                names = sorted(chans.keys())
                R = np.asarray(chans["R"].pixels, dtype=np.float32)
                dt = {k: str(chans[k].pixels.dtype) for k in ("R", "DEPTH.Z", "ALBEDO.R", "POSITION.X", "OBJECT_ID.Y")}
            ok = (R.shape == (224, 400) and np.allclose(R, beauty[:, :, 0], rtol=2e-3, atol=1e-4)
                  and dt["R"] == "float16" and dt["DEPTH.Z"] == "float32" and dt["ALBEDO.R"] == "float16"
                  and dt["POSITION.X"] == "float32" and dt["OBJECT_ID.Y"] == "float32")
            M["exr_channels"] = names
            F.check("EXR multicanal (write_exr)", ok, "%d couches, types %s, taille %d Ko"
                    % (len(names), dt, os.path.getsize(exr_path) // 1024))
        except Exception as e:  # noqa
            F.check("EXR multicanal (write_exr)", False, "%s: %s" % (type(e).__name__, e))
        F.check("beauty final >= 64 spp", spp >= 64, "spp %d flags %d" % (spp, flags))
        A = {lab: shm2.read_aov(lab) for lab in LABELS}
        for lab, im in A.items():
            png(im, "aov_" + lab, norm=lab not in ("ALBEDO", "DIRECT_DIFFUSE", "RADIANCE_GROUP_0", "RADIANCE_GROUP_1"))
        H, W = 224, 400
        alpha = A["ALPHA"][:, :, 0]
        F.check("ALPHA : ciel 0, sol 1", alpha[:3].mean() < 0.05 and alpha[-10:].mean() > 0.95,
                "haut %.2f bas %.2f" % (alpha[:3].mean(), alpha[-10:].mean()))
        depth = A["DEPTH"][:, :, 0]
        F.check("DEPTH : sol entre 2 et 15 m", 2 < float(np.median(depth[-20:])) < 15,
                "mediane bas %.2f" % float(np.median(depth[-20:])))
        m3 = A["OBJECT_ID_MASK_3"][:, :, 0]
        m7 = A["OBJECT_ID_MASK_7"][:, :, 0]
        m11 = A["MATERIAL_ID_MASK_11"][:, :, 0]
        F.check("OBJECT_ID_MASK 3 (sphere A visible)", m3.mean() > 0.01, "%.3f" % m3.mean())
        F.check("OBJECT_ID_MASK 7 (sphere B camera_visible=false) vide", m7.mean() < 0.001, "%.4f" % m7.mean())
        F.check("MATERIAL_ID_MASK 11 = sphere A", m11.mean() > 0.01 and abs(m11.mean() - m3.mean()) < 0.01,
                "%.3f vs %.3f" % (m11.mean(), m3.mean()))
        oid = A["OBJECT_ID"][:, :, 0]
        F.check("OBJECT_ID contient 3", bool((oid == 3).any()), "valeurs %s" % sorted(set(np.unique(oid).astype(int).tolist()))[:6])
        g0, g1 = A["RADIANCE_GROUP_0"], A["RADIANCE_GROUP_1"]
        r0, b0 = float(g0[:, :, 0].mean()), float(g0[:, :, 2].mean())
        r1, b1 = float(g1[:, :, 0].mean()), float(g1[:, :, 2].mean())
        F.check("RADIANCE_GROUP 0 = lumiere rouge", r0 > 3 * b0 and r0 > 1e-4, "R %.4f B %.4f" % (r0, b0))
        F.check("RADIANCE_GROUP 1 = lumiere bleue", b1 > 3 * r1 and b1 > 1e-4, "R %.4f B %.4f" % (r1, b1))
        alb = A["ALBEDO"]
        ys, xs = np.nonzero(m3 > 0.5)
        if len(ys):
            a_mix = alb[ys, xs].mean(axis=0)
            F.check("mix rouge/bleu (albedo sphere A)", a_mix[0] > 0.2 and a_mix[2] > 0.2 and a_mix[1] < 0.05,
                    "albedo %s" % np.round(a_mix, 3).tolist())
        floor = alb[int(H * 0.85):, :, 0].ravel()
        clair, sombre = float((floor > 0.5).mean()), float((floor < 0.15).mean())
        F.check("damier (texture referencee) sur le sol", clair > 0.15 and sombre > 0.15,
                "clair %.2f sombre %.2f" % (clair, sombre))
        # sphere B invisible a la camera mais elle porte toujours ombre (shadow_visible)
        # vecteurs rendus dans le repere Clarisse (Y haut) : sol = normale +Y, y = 0
        nfl = A["SHADING_NORMAL"][int(H * 0.9):, int(W * 0.3):int(W * 0.7)].reshape(-1, 3).mean(axis=0)
        pfl = A["POSITION"][int(H * 0.9):, int(W * 0.3):int(W * 0.7)].reshape(-1, 3)
        F.check("SHADING_NORMAL du sol = +Y (repere Clarisse)", nfl[1] > 0.95,
                "moyenne %s" % np.round(nfl, 3).tolist())
        F.check("POSITION du sol : y = 0, z > 0 (devant la sphere)",
                abs(float(pfl[:, 1].mean())) < 0.01 and float(pfl[:, 2].mean()) > 0.5,
                "moyenne %s" % np.round(pfl.mean(axis=0), 3).tolist())
        # DEPTH : distance le long du rayon ou profondeur Z ? (question de
        # docs/clarisse-render-aov.md) -- comparee a POSITION et a la camera
        cam_o = np.array([0.0, 2.5, 5.0])
        fwd = np.array([0.0, 0.4, 0.0]) - cam_o
        fwd /= np.linalg.norm(fwd)
        sel = (A["ALPHA"][:, :, 0] > 0.99)
        P_ = A["POSITION"][sel]
        dist = np.linalg.norm(P_ - cam_o, axis=1)
        zdep = (P_ - cam_o) @ fwd
        dd = A["DEPTH"][:, :, 0][sel]
        e_dist = float(np.median(np.abs(dd - dist) / dist))
        e_z = float(np.median(np.abs(dd - zdep) / zdep))
        M["depth_vs_distance_err"], M["depth_vs_z_err"] = e_dist, e_z
        F.check("DEPTH = profondeur Z camera (contrat v3)", e_z < 0.005,
                "ecart median : distance %.4f, profondeur Z %.4f -> %s"
                % (e_dist, e_z, "DISTANCE le long du rayon" if e_dist < e_z else "profondeur Z"))
        warn_tex = [m for m in c.logs if "tex/absente" in m.get("msg", "")]
        F.check("reference de texture inconnue -> log warn", bool(warn_tex), str(warn_tex[:1]))

        # --- final halt_time, sans AOV (la table repasse a 0)
        t = time.perf_counter()
        c.last_status = None
        c.send({"op": "render", "mode": "final", "halt_time": 2.0})
        dt = wait_state(c, "done", 60)
        M["final_halt_time_2s_total_s"] = None if dt is None else round(dt, 2)
        n_aov, = F.struct.unpack_from("<I", shm2.mm, 40)
        f, spp, flags, img = shm2.read()
        png(img, "final_halt_time")
        F.check("final halt_time 2 s -> done", dt is not None and n_aov == 0 and spp > 0,
                "%s s (session comprise), n_aov %d, spp %d" % (dt, n_aov, spp))
        # --- stop pendant un final -> done avec ce qui est rendu
        c.last_status = None
        c.send({"op": "render", "mode": "final", "halt_time": 60.0})
        time.sleep(2.0)
        t = time.perf_counter()
        c.send({"op": "stop"})
        dt = wait_state(c, "done", 20)
        f, spp, flags, img = shm2.read()
        F.check("stop pendant un final -> done", dt is not None and spp > 0,
                "%s s apres stop, spp %d" % (None if dt is None else round(dt, 2), spp))

        # --- flou de bouge d'objet : obturateur 0..1, sphere A de x=-1 a x=-0.3
        cam = F.look_at((0, 2.5, 5), (0, 0.4, 0))
        c.send({"op": "begin"})
        c.send({"op": "camera", "matrix": cam, "fov_deg": 60, "shutter_open": 0.0, "shutter_close": 1.0})
        c.send({"op": "xform", "id": "sphereA", "matrix": F.translation(-1.0, 0.5, 0),
                "motion": [{"time": 0.0, "matrix": F.translation(-1.0, 0.5, 0)},
                           {"time": 1.0, "matrix": F.translation(-0.3, 0.5, 0)}]})
        c.send({"op": "end"})
        c.last_status = None
        c.send({"op": "render", "mode": "final", "halt_spp": 64,
                "outputs": [{"type": "OBJECT_ID_MASK", "id": 3}]})
        dt = wait_state(c, "done", 120)
        mk = shm2.read_aov("OBJECT_ID_MASK_3")[:, :, 0]
        f, spp, flags, img = shm2.read()
        png(img, "flou_objet_beauty")
        png(mk[:, :, None], "flou_objet_masque")
        ys, xs = np.nonzero(mk > 0.02)
        partiel = float(((mk > 0.1) & (mk < 0.9)).sum()) / max(1, int((mk > 0.02).sum()))
        larg = (xs.max() - xs.min() + 1) if len(xs) else 0
        haut = (ys.max() - ys.min() + 1) if len(ys) else 1
        F.check("flou de bouge objet (masque etire en X, bords partiels)",
                dt is not None and larg >= 1.4 * haut and partiel > 0.3,
                "largeur %d px, hauteur %d px, part partielle %.2f" % (larg, haut, partiel))

        errs = [m for m in c.logs if m.get("op") == "error"]
        F.check("aucune erreur", not errs, str(errs[:2]))
        c.send({"op": "quit"})
        proc.wait(20)
    finally:
        if proc.poll() is None:
            proc.kill()
        if sock:
            sock.close()
        M["checks"] = F.CHECKS
        with open(os.path.join(F.OUT, "v2_mesures.json"), "w", encoding="utf-8") as f:
            json.dump(M, f, indent=1, default=str)
    bad = [x for x in F.CHECKS if not x["ok"]]
    print("%d controles, %d echecs" % (len(F.CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
