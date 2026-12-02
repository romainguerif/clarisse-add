# -*- coding: utf-8 -*-
"""Faux serveur LuxCore pour le banc du layer LayerLux.

    python luxcore_layer_fake_server.py --port <p> --shm <nom>

Lance par le layer lui-meme (CreateProcess) quand CLARISSE_LUX_SERVER_SCRIPT
designe ce fichier. Bibliotheque standard seulement (Python 3.13 ou autre).

Ce qu'il fait, selon docs/contrat-pont-luxcore.md v1 :
  - ecoute 127.0.0.1:<port>, accepte UNE connexion ;
  - lit les messages encadres, VERIFIE chacun contre le contrat et le journalise
    (une ligne JSON par message) dans CLARISSE_LUX_FAKE_LOG ;
  - repond `hello_ok` a `hello`, `error` a un message non conforme ;
  - apres `render` ou `end`, publie dans la memoire partagee 12 images unies
    (une toutes les 100 ms) avec le protocole double tampon du §3, et un
    `status` a chaque image.

L'image publiee : fond (0.25, 0.5, 0.75, 1), et le QUART HAUT de l'image en
(1, 0, 0, 1) -- pour verifier l'ordre des lignes cote Clarisse.
"""
import argparse
import array
import json
import mmap
import os
import socket
import struct
import sys
import threading
import time

LOG = os.environ.get("CLARISSE_LUX_FAKE_LOG", "")
# Pannes simulees pour le banc luxcore_layer_faults.py (lu au demarrage) :
#   exit_on_start  meurt aussitot (code 3) : python casse, port pris...
#   nan            publie une image pleine de NaN et d'infinis
#   garbage        apres hello_ok, envoie une trame de taille absurde
#   garbage_once:<fichier>  idem, mais seulement pour le premier serveur lance
#                  (le fichier marqueur est cree a ce moment-la)
FAULT = os.environ.get("CLARISSE_LUX_FAKE_FAULT", "")
GARBAGE = FAULT == "garbage"
if FAULT.startswith("garbage_once:"):
    _marker = FAULT.split(":", 1)[1]
    if not os.path.exists(_marker):
        open(_marker, "w").close()
        GARBAGE = True
# Canaux par sortie, comme AOV_CHANNELS de lux_server.py.
AOV_CHANNELS = {
    "RGBA": 4, "ALPHA": 1, "DEPTH": 1, "SHADING_NORMAL": 3, "GEOMETRY_NORMAL": 3,
    "POSITION": 3, "DIRECT_DIFFUSE": 3, "INDIRECT_DIFFUSE": 3, "DIRECT_GLOSSY": 3,
    "INDIRECT_GLOSSY": 3, "INDIRECT_SPECULAR": 3, "EMISSION": 3, "CAUSTIC": 3,
    "ALBEDO": 3, "AVG_SHADING_NORMAL": 3, "IRRADIANCE": 3, "UV": 2,
    "OBJECT_ID": 1, "MATERIAL_ID": 1, "OBJECT_ID_MASK": 1, "MATERIAL_ID_MASK": 1,
    "DIRECT_SHADOW_MASK": 1, "INDIRECT_SHADOW_MASK": 1, "RADIANCE_GROUP": 3,
}
AOV_ENTRY = 48
BACKGROUND = (0.25, 0.5, 0.75, 1.0)
TOP = (1.0, 0.0, 0.0, 1.0)
HEADER = 64

log_lock = threading.Lock()
send_lock = threading.Lock()


def journal(entry):
    entry["t"] = round(time.time(), 3)
    line = json.dumps(entry, sort_keys=True)
    if LOG:
        with log_lock:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_matrix(h, errs, key="matrix"):
    m = h.get(key)
    if not (isinstance(m, list) and len(m) == 16 and all(is_num(x) for x in m)):
        errs.append("%s : 16 nombres attendus" % key)
        return
    # Contrat : lignes de get_item, translation en (i,3) ; derniere ligne 0 0 0 1.
    if abs(m[12]) + abs(m[13]) + abs(m[14]) > 1e-9 or abs(m[15] - 1.0) > 1e-9:
        errs.append("%s : derniere ligne != 0 0 0 1 (translation mal placee ?)" % key)


def check_arrays(h, payload, errs):
    arrays = h.get("arrays")
    if not isinstance(arrays, list):
        errs.append("arrays absent")
        return {}
    out = {}
    off = 0
    for a in arrays:
        name, dtype, count = a.get("name"), a.get("dtype"), a.get("count")
        if dtype not in ("f32", "u32") or not isinstance(count, int) or count < 0:
            errs.append("tableau mal decrit : %r" % a)
            return {}
        n = count * 4
        if off + n > len(payload):
            errs.append("charge trop courte pour %s" % name)
            return {}
        out[name] = array.array("f" if dtype == "f32" else "I", payload[off:off + n])
        off += n
    if off != len(payload):
        errs.append("charge de %d octets, tableaux %d" % (len(payload), off))
    return out


def check_geometry(arrs, errs):
    pts = arrs.get("points")
    tri = arrs.get("triangles")
    if pts is None or tri is None:
        errs.append("points ou triangles absents")
        return
    if len(pts) % 3 or len(tri) % 3:
        errs.append("points/triangles pas multiples de 3")
        return
    nv = len(pts) // 3
    if tri and max(tri) >= nv:
        errs.append("indice de triangle %d >= %d sommets" % (max(tri), nv))
    if "normals" in arrs and len(arrs["normals"]) != 3 * nv:
        errs.append("normals : %d valeurs pour %d sommets" % (len(arrs["normals"]), nv))
    if "uvs" in arrs and len(arrs["uvs"]) != 2 * nv:
        errs.append("uvs : %d valeurs pour %d sommets" % (len(arrs["uvs"]), nv))


def validate(h, payload, state):
    errs = []
    op = h.get("op")
    info = {}
    if op == "hello":
        if h.get("version") != 1:
            errs.append("version != 1")
        if not (isinstance(h.get("width"), int) and h["width"] > 0 and isinstance(h.get("height"), int) and h["height"] > 0):
            errs.append("width/height")
        if "shm" in h and not isinstance(h["shm"], str):
            errs.append("shm pas une chaine")
    elif op == "begin":
        if state["open"]:
            errs.append("begin dans un lot deja ouvert")
        state["open"] = True
    elif op == "end":
        if not state["open"]:
            errs.append("end sans begin")
        state["open"] = False
    elif op == "shape":
        if not state["open"]:
            errs.append("shape hors d'un lot begin/end")
        if not isinstance(h.get("id"), str) or not h["id"].startswith("shape:"):
            errs.append("id de forme attendu 'shape:<prototype>'")
        if "matrix" in h:
            errs.append("une forme n'a pas de matrice")
        arrs = check_arrays(h, payload, errs)
        check_geometry(arrs, errs)
        if "points" in arrs:
            info["vertices"] = len(arrs["points"]) // 3
            info["triangles"] = len(arrs.get("triangles", [])) // 3
        state.setdefault("shapes", set()).add(h.get("id"))
    elif op == "instances":
        if not state["open"]:
            errs.append("instances hors d'un lot begin/end")
        if h.get("shape") not in state.get("shapes", set()):
            errs.append("forme %r inconnue (shape doit venir avant)" % h.get("shape"))
        if "material" not in h:
            errs.append("material doit etre present")
        arrs = check_arrays(h, payload, errs)
        mats = arrs.get("matrices")
        if mats is None or len(mats) % 16:
            errs.append("matrices : multiple de 16 attendu")
        else:
            n = len(mats) // 16
            info["instances"] = n
            for k in range(n):
                row = mats[16 * k + 12:16 * k + 16]
                if abs(row[0]) + abs(row[1]) + abs(row[2]) > 1e-6 or abs(row[3] - 1) > 1e-6:
                    errs.append("matrice %d : derniere ligne != 0 0 0 1" % k)
                    break
            info["first_t"] = [round(mats[3], 4), round(mats[7], 4), round(mats[11], 4)] if n else []
    elif op in ("mesh", "xform", "delete", "camera", "light"):
        if not state["open"]:
            errs.append("%s hors d'un lot begin/end" % op)
        if op != "camera" and not isinstance(h.get("id"), str):
            errs.append("id absent")
        if op in ("mesh", "xform", "camera", "light"):
            check_matrix(h, errs)
        if op in ("mesh", "xform") and "motion" in h:
            mo = h["motion"]
            if not (isinstance(mo, list) and len(mo) >= 2):
                errs.append("motion : au moins 2 cles")
            else:
                times = [k.get("time") for k in mo]
                if not all(is_num(t) for t in times) or times != sorted(times) or len(set(times)) != len(times):
                    errs.append("motion : temps croissants attendus %r" % times)
                for k in mo:
                    check_matrix(k, errs)
                info["motion_t"] = [round(m["matrix"][3], 4) for m in mo if isinstance(m.get("matrix"), list) and len(m["matrix"]) == 16]
                info["motion_times"] = times
        if op == "delete":
            for key in ("materials", "textures"):
                state.setdefault(key, set()).discard(h.get("id"))
        if op == "mesh":
            if "subdiv" in h and not (isinstance(h["subdiv"], int) and 1 <= h["subdiv"] <= 6):
                errs.append("subdiv : entier 1..6 attendu")
            if "material" not in h or not (h["material"] is None or isinstance(h["material"], str)):
                errs.append("material doit etre present (null ou id)")
            elif isinstance(h["material"], str) and h["material"] not in state.setdefault("materials", set()):
                errs.append("material %r inconnu (le materiau doit partir avant le mesh)" % h["material"])
            if "object_id" in h and not (isinstance(h["object_id"], int) and h["object_id"] >= 1):
                errs.append("object_id : entier >= 1")
            arrs = check_arrays(h, payload, errs)
            check_geometry(arrs, errs)
            if "points" in arrs:
                info["vertices"] = len(arrs["points"]) // 3
                info["triangles"] = len(arrs.get("triangles", [])) // 3
                info["normals"] = "normals" in arrs
                info["uvs"] = "uvs" in arrs
                p = arrs["points"]
                info["bbox"] = [round(min(p[0::3]), 4), round(min(p[1::3]), 4), round(min(p[2::3]), 4),
                                round(max(p[0::3]), 4), round(max(p[1::3]), 4), round(max(p[2::3]), 4)]
        elif op == "camera":
            kind = h.get("kind", "perspective")
            if kind not in ("perspective", "orthographic", "spherical", "cylindrical"):
                errs.append("kind de camera %r" % kind)
            if kind == "perspective" and not (is_num(h.get("fov_deg")) and 0 < h["fov_deg"] < 180):
                errs.append("fov_deg")
            if kind == "orthographic" and not (is_num(h.get("ortho_width")) and h["ortho_width"] > 0):
                errs.append("ortho_width")
            if "lens_radius" in h and not (is_num(h["lens_radius"]) and h["lens_radius"] >= 0
                                           and is_num(h.get("focus_distance")) and h["focus_distance"] > 0):
                errs.append("profondeur de champ incoherente")
        elif op == "light":
            if h.get("kind") not in ("point", "spot", "distant", "area", "env"):
                errs.append("kind")
            c = h.get("color")
            if not (isinstance(c, list) and len(c) == 3 and all(is_num(x) for x in c)):
                errs.append("color")
            if not is_num(h.get("intensity")):
                errs.append("intensity")
            if h.get("kind") == "area":
                check_geometry(check_arrays(h, payload, errs), errs)
            elif payload:
                errs.append("charge inattendue pour une lumiere %s" % h.get("kind"))
        if op in ("xform", "delete", "camera") and payload:
            errs.append("charge inattendue")
    elif op == "render":
        if h.get("mode") not in ("interactive", "final"):
            errs.append("mode")
        if not isinstance(h.get("caustics"), bool):
            errs.append("caustics doit etre un booleen")
        if "halt_spp" in h and not isinstance(h["halt_spp"], int):
            errs.append("halt_spp")
        if h.get("mode") == "final" and not (h.get("halt_spp") or h.get("halt_time")):
            errs.append("render final : halt_spp et/ou halt_time obligatoire")
        outs = h.get("outputs", [])
        if not isinstance(outs, list):
            errs.append("outputs : liste attendue")
            outs = []
        for o in outs:
            if not (isinstance(o, dict) and o.get("type") in AOV_CHANNELS):
                errs.append("sortie inconnue %r" % (o,))
            elif o["type"] in ("RADIANCE_GROUP", "OBJECT_ID_MASK", "MATERIAL_ID_MASK") and not isinstance(o.get("id"), int):
                errs.append("sortie %s sans id" % o["type"])
        info["outputs"] = [o.get("type") + ("_%d" % o["id"] if isinstance(o, dict) and "id" in o else "") for o in outs if isinstance(o, dict) and o.get("type")]
    elif op in ("stop", "quit"):
        pass
    elif op in ("material", "texture"):
        if not state["open"]:
            errs.append("%s hors d'un lot begin/end" % op)
        if not isinstance(h.get("id"), str):
            errs.append("id absent")
        props = h.get("props")
        if not isinstance(props, dict) or not isinstance(props.get("type"), str) or not props["type"]:
            errs.append("props.type absent")
            props = {}
        for k, v in props.items():
            if isinstance(v, dict):
                if "tex" in v:
                    if v["tex"] not in state.setdefault("textures", set()):
                        errs.append("%s : texture %r inconnue (doit partir avant)" % (k, v["tex"]))
                elif "mat" in v:
                    if v["mat"] not in state.setdefault("materials", set()):
                        errs.append("%s : materiau %r inconnu (doit partir avant)" % (k, v["mat"]))
                else:
                    errs.append("%s : objet inattendu %r" % (k, v))
            elif isinstance(v, list):
                if not all(is_num(x) for x in v):
                    errs.append("%s : liste non numerique" % k)
            elif not (is_num(v) or isinstance(v, (bool, str))):
                errs.append("%s : valeur %r" % (k, v))
            if v != v:
                errs.append("%s : NaN" % k)
        state.setdefault("textures" if op == "texture" else "materials", set()).add(h.get("id"))
        info["props"] = props
    else:
        errs.append("op inconnu %r" % op)
    return errs, info


class Fake(object):
    def __init__(self, port, shm):
        self.port = port
        self.shm_name = shm
        self.mm = None
        self.w = self.h = 0
        self.frame = 0
        self.conn = None
        self.publish_until = 0
        self.final_halt = None      # rendu final en cours : spp a atteindre
        self.final_restart = False
        self.quit = False
        self.aovs = []              # [(label, canaux)] : sorties du dernier render
        self.data0 = HEADER

    def layout(self, aovs, w, h):
        n = len(aovs)
        data0 = HEADER if n == 0 else (HEADER + AOV_ENTRY * n + 63) // 64 * 64
        return data0, data0 + 2 * w * h * 16 + sum(w * h * c * 4 for _, c in aovs)

    def open_shm(self, name, w, h):
        """Comme lux_server.py : ouvre le mapping a la taille qu'exigent les AOV
        courants. Un mapping trop petit leve une erreur (le client dimensionne)."""
        data0, size = self.layout(self.aovs, w, h)
        if self.mm is not None:
            self.mm.close()
            self.mm = None
        try:
            self.mm = mmap.mmap(-1, size, tagname=name)
        except OSError as e:
            journal({"event": "shm", "name": name, "ok": False, "error": "mapping trop petit : %d octets exiges (%s)" % (size, e)})
            self.send({"op": "error", "msg": "mapping trop petit, required_bytes=%d" % size, "failed_op": "hello"})
            return
        magic = bytes(self.mm[0:8])
        sw, sh, ch = struct.unpack_from("<III", self.mm, 8)
        self.w, self.h = w, h
        self.shm_name = name
        self.frame = struct.unpack_from("<Q", self.mm, 24)[0]
        self.write_table()
        journal({"event": "shm", "name": name, "magic": magic.decode("latin-1"), "header_size": [sw, sh, ch],
                 "hello_size": [w, h], "bytes": size, "aovs": [a for a, _ in self.aovs],
                 "ok": magic == b"LUXSHM01" and (sw, sh, ch) == (w, h, 4)})

    def write_table(self):
        self.data0, off = self.layout([], self.w, self.h)[0], 0
        self.data0 = self.layout(self.aovs, self.w, self.h)[0]
        off = self.data0 + 2 * self.w * self.h * 16
        self.aov_offsets = []
        for i, (label, c) in enumerate(self.aovs):
            struct.pack_into("<32sIIQ", self.mm, HEADER + i * AOV_ENTRY, label.encode("ascii"), c, 0, off)
            self.aov_offsets.append(off)
            off += self.w * self.h * c * 4
        struct.pack_into("<I", self.mm, 40, len(self.aovs))

    def aov_bytes(self, k, c):
        """AOV k a c canaux : valeur 10(k+1)+i au canal i, +0.5 dans le quart
        haut (pour verifier l'ordre des lignes cote Clarisse)."""
        top_rows = max(1, self.h // 4)
        base = [10.0 * (k + 1) + i for i in range(c)]
        top = array.array("f", [v + 0.5 for v in base] * self.w).tobytes()
        rest = array.array("f", base * self.w).tobytes()
        return top * top_rows + rest * (self.h - top_rows)

    def image_bytes(self):
        if FAULT == "nan":
            row = array.array("f", [float("nan"), float("inf"), -float("inf"), 1.0] * self.w).tobytes()
            return row * self.h
        top_rows = max(1, self.h // 4)
        top = array.array("f", TOP * self.w).tobytes()
        bg = array.array("f", BACKGROUND * self.w).tobytes()
        return top * top_rows + bg * (self.h - top_rows)

    def publish(self, spp):
        if self.mm is None:
            return
        front = struct.unpack_from("<I", self.mm, 20)[0] & 1
        back = 1 - front
        plane = self.w * self.h * 16
        off = self.data0 + back * plane
        self.mm[off:off + plane] = self.image_bytes()
        for k, (label, c) in enumerate(self.aovs):
            data = self.aov_bytes(k, c)
            o = self.aov_offsets[k]
            self.mm[o:o + len(data)] = data
        struct.pack_into("<II", self.mm, 32, spp, 0)       # spp, flags
        struct.pack_into("<I", self.mm, 20, back)          # front
        self.frame += 1
        struct.pack_into("<Q", self.mm, 24, self.frame)    # frame en dernier
        self.send({"op": "status", "state": "rendering", "spp": spp, "samples_per_sec": 1.0e6,
                   "elapsed": 0.1 * spp, "frame": self.frame})

    def send(self, head, payload=b""):
        data = json.dumps(head).encode("utf-8")
        with send_lock:
            if self.conn is not None:
                try:
                    self.conn.sendall(struct.pack("<II", len(data), len(payload)) + data + payload)
                except OSError:
                    pass

    def publisher(self):
        spp = 0
        while not self.quit:
            if self.final_halt:
                # Rendu final : 8 spp par image jusqu'a halt_spp, puis `done`.
                if self.final_restart:
                    spp, self.final_restart = 0, False
                spp += 8
                self.publish(spp)
                if spp >= self.final_halt:
                    self.final_halt = None
                    self.send({"op": "status", "state": "done", "spp": spp, "samples_per_sec": 1.0e6,
                               "elapsed": 0.1 * spp, "frame": self.frame})
                    journal({"event": "done", "spp": spp, "frame": self.frame})
            elif time.time() < self.publish_until:
                spp += 1
                self.publish(spp)
            else:
                spp = 0
            time.sleep(0.1)

    def serve(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", self.port))
        srv.listen(1)
        journal({"event": "listen", "port": self.port, "shm": self.shm_name, "pid": os.getpid()})
        srv.settimeout(60)
        self.conn, _ = srv.accept()
        journal({"event": "accepted"})
        threading.Thread(target=self.publisher, daemon=True).start()
        state = {"open": False}
        buf = b""
        while True:
            try:
                chunk = self.conn.recv(1 << 16)
            except OSError:
                chunk = b""
            if not chunk:
                journal({"event": "closed"})
                break
            buf += chunk
            while len(buf) >= 8:
                hl, pl = struct.unpack_from("<II", buf, 0)
                if len(buf) < 8 + hl + pl:
                    break
                raw, payload = buf[8:8 + hl], buf[8 + hl:8 + hl + pl]
                buf = buf[8 + hl + pl:]
                try:
                    head = json.loads(raw.decode("utf-8"))
                except ValueError as e:
                    journal({"event": "msg", "op": "?", "ok": False, "errors": ["JSON illisible : %s" % e]})
                    continue
                errs, info = validate(head, payload, state)
                entry = {"event": "msg", "op": head.get("op"), "ok": not errs, "errors": errs,
                         "payload": len(payload)}
                for k in ("id", "kind", "mode", "caustics", "halt_spp", "width", "height", "shm", "fov_deg",
                          "intensity", "color", "cone_deg", "size", "file", "material", "camera_visible", "subdiv", "shape",
                          "kind", "ortho_width", "fstop", "focus_distance", "lens_radius", "blades", "visibility", "group",
                          "screen_window", "object_id", "shutter_open", "shutter_close", "denoise", "caustics_idle_s",
                          "outputs", "halt_time"):
                    if k in head:
                        entry[k] = head[k]
                if head.get("op") in ("mesh", "xform", "camera", "light"):
                    entry["matrix"] = head.get("matrix")
                entry.update(info)
                journal(entry)
                if errs:
                    self.send({"op": "error", "msg": "; ".join(errs), "failed_op": head.get("op")})
                op = head.get("op")
                if op == "hello":
                    self.open_shm(head.get("shm") or self.shm_name, head["width"], head["height"])
                    self.send({"op": "hello_ok", "version": 1, "devices": [{"name": "faux", "type": "cpu"}],
                               "luxcore": "faux-serveur"})
                    self.send({"op": "log", "level": "info", "msg": "faux serveur pret"})
                    if GARBAGE:
                        journal({"event": "fault", "fault": "garbage"})
                        with send_lock:
                            self.conn.sendall(struct.pack("<II", 0x7FFFFFFF, 0x7FFFFFFF) + b"x" * 64)
                if op == "render" and not errs:
                    wanted = []
                    for o in head.get("outputs", []):
                        label = o["type"] if "id" not in o else "%s_%d" % (o["type"], o["id"])
                        wanted.append((label[:31], AOV_CHANNELS[o["type"]]))
                    if wanted != self.aovs:
                        self.aovs = wanted
                        self.open_shm(self.shm_name, self.w, self.h)
                if op == "render" and FAULT == "render_error":
                    # banc L-6 : le serveur vivant refuse le rendu
                    journal({"event": "fault", "fault": "render_error"})
                    self.send({"op": "error", "msg": "rendu refuse (panne simulee)", "failed_op": "render"})
                    continue
                if op == "render" and head.get("mode") == "final":
                    self.final_halt = int(head.get("halt_spp") or 256)
                    self.final_restart = True
                    self.publish_until = 0
                elif op in ("render", "end"):
                    if op == "render":
                        self.final_halt = None
                    self.publish_until = time.time() + 1.2
                elif op == "quit":
                    journal({"event": "quit"})
                    self.quit = True
                    self.conn.close()
                    return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--shm", required=True)
    ap.add_argument("--parent-pid", type=int, default=0)
    a = ap.parse_args()
    if FAULT == "exit_on_start":
        journal({"event": "fault", "fault": "exit_on_start", "pid": os.getpid()})
        sys.exit(3)
    try:
        Fake(a.port, a.shm).serve()
    except Exception as e:  # le banc doit voir l'erreur
        journal({"event": "crash", "error": repr(e)})
        raise


if __name__ == "__main__":
    main()
