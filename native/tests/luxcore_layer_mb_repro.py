# -*- coding: utf-8 -*-
"""Reproduction, sans Clarisse, du plantage du vrai serveur sur le flou de bouge.

    python native/tests/luxcore_layer_mb_repro.py [cas ...]

Joue le role du layer : cree la memoire partagee, lance
luxcore/server/lux_server.py, envoie une scene minimale (sol, sphere, soleil,
camera) puis `render final` 16 spp, et dit si le serveur va jusqu'a `done`.
Cas : base (sans flou), objet (sphere avec motion), camera (shutter seul),
les_deux, interactif (les_deux en interactive). Python 3.13 + bibliotheque standard.
"""
import json
import mmap
import os
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(REPO, "luxcore", "server", "lux_server.py")
W, H = 160, 90


def ident():
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def tr(x, y, z):
    m = ident()
    m[3], m[7], m[11] = x, y, z
    return m


def sphere():
    import math
    pts, tri = [], []
    n, m = 16, 8
    for j in range(m + 1):
        t = math.pi * j / m
        for i in range(n):
            p = 2 * math.pi * i / n
            pts += [0.5 * math.sin(t) * math.cos(p), 0.5 * math.cos(t), 0.5 * math.sin(t) * math.sin(p)]
    for j in range(m):
        for i in range(n):
            a, b = j * n + i, j * n + (i + 1) % n
            c, d = a + n, b + n
            tri += [a, c, b, b, c, d]
    return pts, tri


def frame(sock, head, payload=b""):
    h = json.dumps(head).encode()
    sock.sendall(struct.pack("<II", len(h), len(payload)) + h + payload)


def mesh_msg(mid, matrix, pts, tri, extra=None):
    payload = struct.pack("<%df" % len(pts), *pts) + struct.pack("<%dI" % len(tri), *tri)
    head = {"op": "mesh", "id": mid, "matrix": matrix, "material": None,
            "arrays": [{"name": "points", "dtype": "f32", "count": len(pts)},
                       {"name": "triangles", "dtype": "u32", "count": len(tri)}]}
    head.update(extra or {})
    return head, payload


def run(case, python):
    name = "ClarisseLuxRepro_%d_%s" % (os.getpid(), case)
    mm = mmap.mmap(-1, 64 + 2 * W * H * 16, tagname=name)
    mm[0:8] = b"LUXSHM01"
    struct.pack_into("<III", mm, 8, W, H, 4)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    log = open(os.path.join(HERE, "..", "build", "luxcore_layer_out", "mb_repro_%s.log" % case), "w")
    env = dict((k, v) for k, v in os.environ.items() if not k.upper().startswith("PYTHON"))
    proc = subprocess.Popen([python, SERVER, "--port", str(port), "--shm", name], stdout=log, stderr=subprocess.STDOUT, env=env)
    sock = None
    for _ in range(300):
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    if sock is None:
        return "pas de connexion"
    sock.settimeout(0.2)
    frame(sock, {"op": "hello", "version": 1, "width": W, "height": H, "shm": name})
    frame(sock, {"op": "begin"})
    grid = [-5, 0, -5, 5, 0, -5, 5, 0, 5, -5, 0, 5]
    h, p = mesh_msg("sol", ident(), grid, [0, 2, 1, 0, 3, 2])
    frame(sock, h, p)
    pts, tri = sphere()
    extra = {}
    if case in ("objet", "les_deux", "interactif"):
        extra["motion"] = [{"time": 0.0, "matrix": tr(-0.5, 1, 0)}, {"time": 0.02, "matrix": tr(0.5, 1, 0)}]
    h, p = mesh_msg("boule", tr(0, 1, 0), pts, tri, extra)
    frame(sock, h, p)
    cam = {"op": "camera", "kind": "perspective", "matrix": tr(0, 1, 6), "fov_deg": 50.0}
    if case in ("camera", "les_deux", "interactif"):
        cam.update({"shutter_open": 0.0, "shutter_close": 0.02})
    frame(sock, cam)
    frame(sock, {"op": "light", "id": "soleil", "kind": "distant", "matrix": [1, 0, 0, 0, 0, 0.7, 0.7, 0, 0, -0.7, 0.7, 0, 0, 0, 0, 1],
                 "color": [1, 1, 1], "intensity": 1.0, "group": 1})
    frame(sock, {"op": "end"})
    if case == "interactif":
        frame(sock, {"op": "render", "mode": "interactive", "caustics": False})
    else:
        frame(sock, {"op": "render", "mode": "final", "caustics": False, "halt_spp": 16})
    t0 = time.time()
    buf = b""
    result = "aucun done en 60 s"
    while time.time() - t0 < 60:
        if proc.poll() is not None:
            result = "SERVEUR MORT (code %s) apres %.1f s" % (proc.returncode, time.time() - t0)
            break
        try:
            chunk = sock.recv(65536)
            if not chunk:
                result = "connexion fermee apres %.1f s (code %s)" % (time.time() - t0, proc.poll())
                break
            buf += chunk
        except socket.timeout:
            pass
        except OSError as e:
            time.sleep(0.5)
            result = "SERVEUR MORT (connexion coupee : %s ; code %s) apres %.1f s" % (e.__class__.__name__, proc.poll(), time.time() - t0)
            break
        while len(buf) >= 8:
            hl, pl = struct.unpack_from("<II", buf)
            if len(buf) < 8 + hl + pl:
                break
            head = json.loads(buf[8:8 + hl])
            buf = buf[8 + hl + pl:]
            if head.get("op") in ("error", "log") and head.get("level") != "info":
                print("   serveur : %s" % head)
            if head.get("op") == "status" and (head.get("state") == "done" or (case == "interactif" and head.get("spp", 0) >= 16)):
                result = "OK : %s a %s spp en %.1f s" % (head.get("state"), head.get("spp"), time.time() - t0)
                t0 = -1e9
                break
        if t0 < 0:
            break
    try:
        frame(sock, {"op": "quit"})
        sock.close()
    except OSError:
        pass
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    log.close()
    mm.close()
    return result


if __name__ == "__main__":
    python = sys.executable
    for case in sys.argv[1:] or ["base", "objet", "camera", "les_deux", "interactif"]:
        print("%-10s %s" % (case, run(case, python)))
        sys.stdout.flush()
