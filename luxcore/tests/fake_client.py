"""Faux client du pont LuxCore : joue le role de Clarisse (LayerLux).

    python luxcore/tests/fake_client.py [--keep-going]

1. cree la memoire partagee Local\\<shm> (en-tete LUXSHM01 + 2 tampons),
2. lance luxcore/server/lux_server.py --port --shm (port libre choisi ici),
3. hello / begin / material x2 / mesh (sol + sphere) / light / camera / end /
   render interactive caustics=true,
4. lit des images dans la memoire partagee (protocole double tampon du contrat)
   et les ecrit en PNG dans luxcore/tests/out/,
5. deplace la sphere par xform, mesure le temps jusqu'a la 1re image apres
   l'edition et verifie que l'image change,
6. attend la bascule PhotonGI (flags bit1) et ecrit la caustique,
7. redeplace la sphere pendant les caustiques (retour sans PhotonGI) puis
   attend la nouvelle caustique,
8. quit, attend la fin du serveur, ecrit out/mesures.json.

Toutes les donnees sont envoyees dans le repere Clarisse (Y haut), matrices
« ligne par ligne » (get_item(i, j), translation en (i, 3)), comme le fera LayerLux.
Code de sortie 0 = tous les controles passent.
"""
import json
import math
import mmap
import os
import socket
import struct
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ICI = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(ICI))
SERVER = os.path.join(REPO, "luxcore", "server", "lux_server.py")
OUT = os.path.join(ICI, "out")
PYTHON = sys.executable

W, H = 640, 360
HEADER = 64
IDLE = 1.0   # caustics_idle_s du test = defaut du contrat

T0 = time.perf_counter()
CHECKS = []
MEASURES = {}


def now():
    return time.perf_counter()


def say(*a):
    print("%8.3f  %s" % (now() - T0, " ".join(str(x) for x in a)), flush=True)


def check(name, ok, detail=""):
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    say("[%s] %s %s" % ("OK" if ok else "ECHEC", name, detail))


# ---------------------------------------------------------------------------
# geometrie, repere Clarisse (Y haut)
# ---------------------------------------------------------------------------

def sphere(r, nlat=48, nlon=96):
    pts, nrm, tris = [], [], []
    for i in range(nlat + 1):
        th = math.pi * i / nlat
        for j in range(nlon):
            ph = 2 * math.pi * j / nlon
            n = (math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph))
            nrm.append(n)
            pts.append((r * n[0], r * n[1], r * n[2]))
    for i in range(nlat):
        for j in range(nlon):
            a = i * nlon + j
            b = i * nlon + (j + 1) % nlon
            c = (i + 1) * nlon + j
            d = (i + 1) * nlon + (j + 1) % nlon
            if i != 0:
                tris.append((a, b, c))
            if i != nlat - 1:
                tris.append((b, d, c))
    return pts, tris, nrm


def sol(demi):
    # plan XZ, normale +Y, triangles dans le sens direct vus d'en haut
    pts = [(-demi, 0, -demi), (-demi, 0, demi), (demi, 0, demi), (demi, 0, -demi)]
    return pts, [(0, 1, 2), (0, 2, 3)], [(0, 1, 0)] * 4


def translation(x, y, z):
    # ligne par ligne, translation en (i, 3)
    return [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]


def look_at(eye, target, up=(0, 1, 0)):
    """camera -> monde, Clarisse : regarde vers -Z local, Y haut."""
    e, t, u = (np.array(v, dtype=float) for v in (eye, target, up))
    z = e - t
    z /= np.linalg.norm(z)
    x = np.cross(u, z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    M = np.identity(4)
    M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = x, y, z, e
    return [float(v) for v in M.reshape(16)]


# ---------------------------------------------------------------------------
# protocole
# ---------------------------------------------------------------------------

class Client:
    def __init__(self, sock):
        self.sock = sock
        self.rx = bytearray()
        self.inbox = []
        self.last_status = None
        self.logs = []

    def send(self, head, arrays=()):
        payload = b""
        if arrays:
            head = dict(head)
            head["arrays"] = []
            parts = []
            for name, dtype, data in arrays:
                a = np.ascontiguousarray(np.asarray(data, dtype={"f32": "<f4", "u32": "<u4"}[dtype]).reshape(-1))
                head["arrays"].append({"name": name, "dtype": dtype, "count": int(a.size)})
                parts.append(a.tobytes())
            payload = b"".join(parts)
        h = json.dumps(head).encode("utf-8")
        self.sock.settimeout(120)       # poll() laisse un delai minuscule : pas pour un gros envoi
        self.sock.sendall(struct.pack("<II", len(h), len(payload)) + h + payload)

    def poll(self, timeout=0.0):
        self.sock.settimeout(timeout if timeout > 0 else 0.0001)
        try:
            data = self.sock.recv(1 << 16)
            if not data:
                raise ConnectionError("serveur parti")
            self.rx += data
        except (socket.timeout, BlockingIOError):
            pass
        while len(self.rx) >= 8:
            lh, lp = struct.unpack_from("<II", self.rx, 0)
            if len(self.rx) < 8 + lh + lp:
                break
            head = json.loads(bytes(self.rx[8:8 + lh]))
            del self.rx[:8 + lh + lp]
            op = head.get("op")
            if op == "status":
                self.last_status = head
            elif op in ("log", "error"):
                self.logs.append(head)
                say("serveur %s :" % op, head)
            self.inbox.append(head)

    def wait_op(self, op, tmax):
        t = now()
        while now() - t < tmax:
            self.poll(0.05)
            for i, m in enumerate(self.inbox):
                if m.get("op") == op:
                    return self.inbox.pop(i)
        raise TimeoutError("pas de %s en %.0f s" % (op, tmax))


AOV_ENTRY = 48          # contrat v2.7 : char nom[32], uint32 canaux, uint32 reserve, uint64 offset


def shm_layout(w, h, aov_channels=()):
    """(debut des tampons beauty, taille totale) pour une liste de canaux d'AOV."""
    n = len(aov_channels)
    data0 = HEADER if n == 0 else (HEADER + AOV_ENTRY * n + 63) // 64 * 64
    return data0, data0 + 2 * w * h * 16 + sum(w * h * c * 4 for c in aov_channels)


class Shm:
    def __init__(self, name, w, h, aov_channels=()):
        """Cree le mapping comme le fera LayerLux, dimensionne pour les AOV prevus."""
        self.w, self.h = w, h
        self.size = shm_layout(w, h, aov_channels)[1]
        self.mm = mmap.mmap(-1, self.size, tagname=name)   # CreateFileMapping
        self.mm[0:8] = b"LUXSHM01"
        struct.pack_into("<IIIIQII", self.mm, 8, w, h, 4, 0, 0, 0, 0)

    def frame(self):
        return struct.unpack_from("<Q", self.mm, 24)[0]

    def aov_table(self):
        n, = struct.unpack_from("<I", self.mm, 40)
        out = []
        for i in range(n):
            name, ch, _r, off = struct.unpack_from("<32sIIQ", self.mm, HEADER + i * AOV_ENTRY)
            out.append((name.rstrip(b"\0").decode("ascii"), ch, off))
        return out

    def read_aov(self, name):
        for nm, ch, off in self.aov_table():
            if nm == name:
                n = self.w * self.h * ch
                return np.frombuffer(self.mm[off:off + n * 4], dtype="<f4").reshape(self.h, self.w, ch).copy()
        raise KeyError(name)

    def data0(self):
        n, = struct.unpack_from("<I", self.mm, 40)
        return shm_layout(self.w, self.h, [1] * n)[0]

    def read(self):
        """Protocole du contrat : frame, front, copie, relit frame."""
        for _ in range(10):
            f1 = self.frame()
            front, = struct.unpack_from("<I", self.mm, 20)
            spp, flags = struct.unpack_from("<II", self.mm, 32)
            off = self.data0() + front * self.w * self.h * 16
            img = np.frombuffer(self.mm[off:off + self.w * self.h * 16], dtype="<f4").reshape(self.h, self.w, 4).copy()
            if self.frame() == f1:
                return f1, spp, flags, img
        raise RuntimeError("image jamais stable")

    def wait_frame_after(self, frame, tmax, pred=None):
        t = now()
        while now() - t < tmax:
            if self.frame() > frame:
                r = self.read()
                if pred is None or pred(r):
                    return r, now() - t
            time.sleep(0.002)
        return None, now() - t


def sanity(img):
    """(toutes finies, max RVB, part d'alpha nul). Ici le fond (au-dela du sol)
    fait ~25 % d'alpha nul depuis le correctif de cadrage ; un apercu RTPATHOCL
    debruite par erreur donnait ~93 % et des valeurs ~1e9, un film PATHOCL
    incomplet (une ligne sur deux vide) ~67 %."""
    fin = bool(np.isfinite(img).all())
    mx = float(np.nanmax(img[:, :, :3])) if img.size else 0.0
    a0 = float((img[:, :, 3] <= 0).mean())
    return fin, round(mx, 3), round(a0, 4)


def sanity_ok(img):
    fin, mx, a0 = sanity(img)
    return fin and mx < 1e4 and a0 < 0.35


def to_png(img, path):
    fin, mx, a0 = sanity(img)
    check("valeurs saines " + os.path.basename(path), sanity_ok(img),
          "finies=%s max=%.3g alpha0=%.1f%%" % (fin, mx, a0 * 100))
    rgb = np.clip(np.nan_to_num(img[:, :, :3]), 0, None)
    rgb = np.clip(rgb ** (1 / 2.2), 0, 1)
    Image.fromarray((rgb * 255 + 0.5).astype(np.uint8), "RGB").save(path)
    say("png", os.path.relpath(path, REPO))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------------------------------------------------------------------

POS_A = (0.0, 0.5, 0.0)
POS_B = (-0.7, 0.5, -0.4)
POS_C = (0.6, 0.5, 0.3)


def main():
    os.makedirs(OUT, exist_ok=True)
    shm_name = "ClarisseAddLux_fake_%d" % os.getpid()
    shm = Shm(shm_name, W, H)
    port = free_port()
    logf = os.path.join(OUT, "server.log")
    proc = subprocess.Popen([PYTHON, SERVER, "--port", str(port), "--shm", shm_name, "--log", logf, "--lux-log"],
                            cwd=REPO)
    say("serveur lance, pid", proc.pid, "port", port, "shm", shm_name)
    MEASURES["server_pid"] = proc.pid
    sock = None
    try:
        t = now()
        while now() - t < 30:
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        if sock is None:
            raise RuntimeError("connexion impossible")
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        MEASURES["connect_s"] = round(now() - t, 3)
        c = Client(sock)

        t = now()
        c.send({"op": "hello", "version": 1, "width": W, "height": H})
        ok = c.wait_op("hello_ok", 60)
        MEASURES["hello_s"] = round(now() - t, 3)
        check("hello_ok", ok.get("version") == 1, json.dumps(ok))

        # --- scene complete
        t = now()
        c.send({"op": "begin"})
        c.send({"op": "material", "id": "project://scene/mat_sol", "props": {"type": "matte", "kd": [0.7, 0.7, 0.7]}})
        c.send({"op": "material", "id": "project://scene/verre",
                "props": {"type": "glass", "kr": [1, 1, 1], "kt": [1, 1, 1], "interiorior": 1.5, "exteriorior": 1.0}})
        p, tr, n = sol(6.0)
        c.send({"op": "mesh", "id": "project://scene/sol", "matrix": translation(0, 0, 0),
                "material": "project://scene/mat_sol"},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        p, tr, n = sphere(0.5)
        c.send({"op": "mesh", "id": "project://scene/ball", "matrix": translation(*POS_A),
                "material": "project://scene/verre"},
               [("points", "f32", p), ("triangles", "u32", tr), ("normals", "f32", n)])
        c.send({"op": "light", "id": "project://scene/point", "kind": "point",
                "matrix": translation(-2.5, 2.5, 0.3), "color": [1, 1, 1], "intensity": 100})
        # camera de la sonde, ramenee en Y haut ; fov horizontal pour 640x360
        hfov = math.degrees(2 * math.atan(math.tan(math.radians(21)) * W / H))
        c.send({"op": "camera", "matrix": look_at((0.6, 3.0, 5.2), (0.7, 0.2, -0.4)), "fov_deg": hfov})
        c.send({"op": "end"})
        c.send({"op": "render", "mode": "interactive", "caustics": True, "caustics_idle_s": IDLE})
        f0 = shm.frame()
        r, dt = shm.wait_frame_after(f0, 400)
        MEASURES["scene_to_first_frame_s"] = round(now() - t, 3)
        check("premiere image", r is not None, "%.3f s" % (now() - t))
        time.sleep(0.6)
        f, spp, flags, img_a = shm.read()
        to_png(img_a, os.path.join(OUT, "01_depart.png"))
        MEASURES["depart"] = {"frame": f, "spp": spp, "flags": flags}
        check("depart sans PhotonGI", not (flags & 2), "spp=%d flags=%d" % (spp, flags))

        # --- xform : la sphere bouge (3 fois, sans laisser le temps aux caustiques)
        lat = []
        img_prev = img_a
        for k, pos in enumerate((POS_B, POS_C, POS_B)):
            f_before = shm.frame()
            t = now()
            c.send({"op": "begin"})
            c.send({"op": "xform", "id": "project://scene/ball", "matrix": translation(*pos)})
            c.send({"op": "end"})
            # 1re image publiee apres l'edition ; on saute celle qui aurait pu partir
            # avant que le serveur lise le message (frame + 1 -> on attend frame + 2 si spp ne retombe pas)
            r, dt1 = shm.wait_frame_after(f_before, 5)
            first = r
            if r is not None and r[1] > 40:
                r, dt1 = shm.wait_frame_after(r[0], 5)
            lat.append(round(dt1, 4))
            # toutes les images des 0,4 s suivantes passent le controle de valeurs
            # (apercu RTPATHOCL + debruiteur : valeurs ~1e9 et alpha nul vus par la session layer)
            seen = [first] if first is not None else []
            t_end = now() + 0.4
            while now() < t_end:
                r2, _ = shm.wait_frame_after(seen[-1][0] if seen else f_before, max(0.0, t_end - now()))
                if r2 is not None:
                    seen.append(r2)
            bad = [(x[0], x[1], x[2]) + sanity(x[3]) for x in seen if not sanity_ok(x[3])]
            check("xform %d : %d images saines" % (k + 1, len(seen)), not bad and seen,
                  "spp vus %s ; fautives (frame, spp, flags, finies, max, alpha0) : %s"
                  % ([(x[1], x[2]) for x in seen], bad[:4]))
            c.poll()
            f, spp, flags, img = shm.read()
            to_png(img, os.path.join(OUT, "02_xform_%d.png" % (k + 1)))
            diff = float(np.abs(img[:, :, :3] - img_prev[:, :, :3]).mean())
            check("xform %d change l'image" % (k + 1), diff > 0.01,
                  "diff moyenne %.4f, 1re image %.1f ms (spp %s), a 0.4 s : spp=%d flags=%d"
                  % (diff, dt1 * 1000, first and first[1], spp, flags))
            check("xform %d sans PhotonGI" % (k + 1), not (flags & 2), "flags=%d" % flags)
            img_prev = img
        MEASURES["xform_to_first_frame_s"] = lat

        # --- bascule caustiques
        t_edit = now()
        r, dt = shm.wait_frame_after(shm.frame(), 30, pred=lambda x: x[2] & 2)
        MEASURES["idle_to_first_caustics_frame_s"] = round(now() - t_edit, 3)
        check("bascule PhotonGI", r is not None, "%.3f s apres la derniere edition" % (now() - t_edit))
        t_caus = now()
        for sec in (1, 5, 10):
            time.sleep(max(0, t_caus + sec - now()))
            c.poll()
            f, spp, flags, img = shm.read()
            to_png(img, os.path.join(OUT, "03_caustiques_%02ds.png" % sec))
            MEASURES["caustiques_%ds" % sec] = {"spp": spp, "flags": flags, "status": c.last_status}
        check("status caustics", c.last_status and c.last_status.get("state") == "caustics",
              json.dumps(c.last_status))
        img_caus_b = img

        # --- edition pendant les caustiques : retour sans PhotonGI
        f_before = shm.frame()
        t = now()
        c.send({"op": "begin"})
        c.send({"op": "xform", "id": "project://scene/ball", "matrix": translation(*POS_C)})
        c.send({"op": "end"})
        r, dt = shm.wait_frame_after(f_before, 10, pred=lambda x: not (x[2] & 2))
        MEASURES["xform_during_caustics_to_first_frame_s"] = round(dt, 3)
        check("edition pendant caustiques -> sans PhotonGI", r is not None, "%.3f s" % dt)
        time.sleep(0.4)
        f, spp, flags, img = shm.read()
        to_png(img, os.path.join(OUT, "04_xform_pendant_caustiques.png"))
        t_edit = now()
        r, dt = shm.wait_frame_after(shm.frame(), 30, pred=lambda x: x[2] & 2)
        MEASURES["idle_to_first_caustics_frame_2_s"] = round(now() - t_edit, 3)
        check("nouvelle bascule PhotonGI", r is not None, "%.3f s" % (now() - t_edit))
        time.sleep(8)
        f, spp, flags, img = shm.read()
        to_png(img, os.path.join(OUT, "05_caustiques_nouvelle_place.png"))
        diff = float(np.abs(img[:, :, :3] - img_caus_b[:, :, :3]).mean())
        check("caustique deplacee", diff > 0.01, "diff %.4f, spp %d" % (diff, spp))

        # --- quelques erreurs attendues (robustesse)
        c.send({"op": "xform", "id": "inconnu", "matrix": translation(0, 0, 0)})
        c.send({"op": "nimporte"})
        t = now()
        while now() - t < 10 and len([m for m in c.logs if m.get("op") == "error"]) < 2:
            c.poll(0.05)
        errs = [m for m in c.logs if m.get("op") == "error"]
        check("erreurs renvoyees", len(errs) >= 2, json.dumps(errs[-2:]))

        c.send({"op": "quit"})
        t = now()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            pass
        check("serveur termine sur quit", proc.poll() is not None, "%.2f s" % (now() - t))
    finally:
        if proc.poll() is None:
            say("serveur encore vivant : kill pid", proc.pid)
            proc.kill()
        if sock:
            sock.close()
        MEASURES["checks"] = CHECKS
        with open(os.path.join(OUT, "mesures.json"), "w", encoding="utf-8") as f:
            json.dump(MEASURES, f, indent=1, default=str)
    bad = [x for x in CHECKS if not x["ok"]]
    say("%d controles, %d echecs" % (len(CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
