"""Serveur LuxCore du pont Clarisse <-> LuxCore (contrat docs/contrat-pont-luxcore.md, v1).

Lance par le client (node Clarisse LayerLux) :
    python lux_server.py --port <p> --shm <nom> [--log <fichier>]

- Ecoute 127.0.0.1:<port>, accepte UNE connexion ; s'arrete quand elle se ferme
  (ou apres --accept-timeout secondes sans connexion).
- Messages encadres : uint32 LE len(entete), uint32 LE len(charge), entete JSON, charge.
- Image publiee dans la memoire partagee Local\\<shm> (creee par le client),
  double tampon, RGBA float32 lineaire, premiere ligne = haut.
- Politique de rendu (contrat par. 4) : PATHOCL CUDA/OptiX sans PhotonGI pendant
  les editions ; si caustics=true, session PhotonGI recreee apres caustics_idle_s
  sans edition ; debruitage OptiX sous 64 spp ; publication <= 1 / 100 ms ;
  cache des noyaux GPU dans %LOCALAPPDATA%\\ClarisseAdd\\luxcore_kernel_cache.

Tout tient dans un seul thread Python : LuxCore rend dans ses propres threads,
la boucle principale lit le socket (select, 20 ms) et fait le menage entre deux
messages (publication, status, bascule caustiques).
"""
import argparse
import hashlib
import json
import mmap
import os
import re
import select
import shutil
import socket
import struct
import sys
import time
import traceback
from collections import deque

import numpy as np

VERSION = 1
SHM_MAGIC = b"LUXSHM01"
SHM_HEADER = 64
PUBLISH_PERIOD = 0.100          # s, au plus une image toutes les 100 ms
STATUS_PERIOD = 0.250           # s, au plus 4 status par seconde
DENOISE_BELOW_SPP = 64
PREVIEW_REDUCTION = 4         # RTPATHOCL : apercu a resolution /4 ...
PREVIEW_STEPS = 8             # ... pendant les 8 premieres passes apres une edition
PATHOCL_MIN_SPP = 4           # PATHOCL : pas de publication avant (film incomplet)
DEFAULT_CAUSTICS_IDLE = 1.0
DEFAULT_MATERIAL = "__clarisseadd_default_gray"

T0 = time.perf_counter()
LOGFILE = None
CLOSING = [False]         # plus aucun appel du journal LuxCore pendant la sortie
LUXLOG_TO_TRACE = False   # --lux-log : recopie le journal LuxCore dans le journal du serveur


def now():
    return time.perf_counter()


def trace(*a):
    s = "%9.3f %s" % (now() - T0, " ".join(str(x) for x in a))
    if LOGFILE:
        LOGFILE.write(s + "\n")
        LOGFILE.flush()
    else:
        print(s, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Cache des noyaux GPU hors de TEMP : AVANT l'import de pyluxcore.
# LuxCore ne l'expose pas en propriete : il prend <dossier temp>\luxcorerender.org\
# (boost temp_directory_path -> GetTempPathW -> TMP puis TEMP). On redirige donc
# TMP/TEMP de CE processus, et on amorce le nouveau dossier avec l'ancien cache
# s'il existe (sinon 5 min de compilation NVRTC au premier lancement).
# ---------------------------------------------------------------------------

def setup_kernel_cache():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    cache = os.path.join(base, "ClarisseAdd", "luxcore_kernel_cache")
    os.makedirs(cache, exist_ok=True)
    old_tmp = os.environ.get("TMP") or os.environ.get("TEMP")
    seeded = None
    if old_tmp and os.path.normcase(os.path.abspath(old_tmp)) != os.path.normcase(cache):
        # fusion fichier par fichier : on ne recopie que ce qui manque (quelques Mo)
        src = os.path.join(old_tmp, "luxcorerender.org")
        dst = os.path.join(cache, "luxcorerender.org")
        n = 0
        try:
            for root, _dirs, files in os.walk(src):
                rel = os.path.relpath(root, src)
                for f in files:
                    d = os.path.join(dst, rel, f)
                    if not os.path.exists(d):
                        os.makedirs(os.path.dirname(d), exist_ok=True)
                        shutil.copy2(os.path.join(root, f), d)
                        n += 1
            if n:
                seeded = "%d fichier(s) de %s" % (n, src)
        except Exception as e:  # noqa
            seeded = "ECHEC %s : %s" % (src, e)
    os.environ["TMP"] = cache
    os.environ["TEMP"] = cache
    return cache, seeded


KERNEL_CACHE, KERNEL_SEEDED = setup_kernel_cache()

import pyluxcore  # noqa: E402  (apres la redirection du dossier temp)

# Clarisse Y-haut -> LuxCore Z-haut : (x, y, z) -> (x, -z, y)
C4 = np.array([[1, 0, 0, 0],
               [0, 0, -1, 0],
               [0, 1, 0, 0],
               [0, 0, 0, 1]], dtype=np.float64)


def sanitize(cid):
    base = re.sub(r"[^A-Za-z0-9]", "_", cid)[:48]
    h = hashlib.sha1(cid.encode("utf-8")).hexdigest()[:8]
    return "c_%s_%s" % (base, h)


class ProtocolError(Exception):
    pass


# ---------------------------------------------------------------------------
# Serveur
# ---------------------------------------------------------------------------

class LuxServer:
    def __init__(self, port, shm_name, accept_timeout):
        self.port = port
        self.shm_name = shm_name
        self.accept_timeout = accept_timeout
        self.sock = None
        self.rxbuf = bytearray()
        self.lux_log = deque(maxlen=2000)
        self.lux_errors = deque()
        self.warned_transpose = False

        # image / shm
        self.width = self.height = 0
        self.mm = None
        self.front = 0
        self.frame = 0
        self.pixbuf = None

        # scene
        self.scene = None
        self.ids = {}            # id client -> nom LuxCore
        self.kind = {}           # id client -> object / light / area / material / texture
        self.obj_material = {}   # id objet -> id materiau demande (client) ou None
        self.obj_matrix = {}     # id objet -> matrice LuxCore (liste 16, colonnes)
        self.mesh_version = {}
        self.materials = set()   # ids client de materiaux definis
        self.textures = set()
        self.have_camera = False

        # rendu
        self.session = None
        self.session_pgi = False
        self.session_engine = None
        self.session_started_at = 0.0
        self.mode = None          # None / interactive / final
        self.first_frame_at = None
        self.want_caustics = False
        self.halt_spp = 0
        self.caustics_idle = DEFAULT_CAUSTICS_IDLE
        self.in_edit = False
        self.edit_depth_session = False   # BeginSceneEdit fait sur la session
        self.restart_after_edit = False
        self.edit_end_at = 0.0
        self.render_requested_at = 0.0
        self.last_edit = now()
        self.dirty_since_session = False  # edition reçue depuis le demarrage de la session
        self.last_publish = 0.0
        self.last_published_spp = -1
        self.last_status = 0.0
        self.last_status_sent = None
        self.state = "idle"
        self.devices = []
        self.select_str = None
        self.optix_str = None
        self.measures = []

    # ---------------------------------------------------------------- LuxCore
    def lux_log_handler(self, msg):
        if CLOSING[0]:
            return
        self.lux_log.append(msg)
        if LUXLOG_TO_TRACE:
            trace("lux|", msg)
        if "ERROR" in msg or "Exception" in msg:
            self.lux_errors.append(msg)

    def init_luxcore(self):
        pyluxcore.Init(self.lux_log_handler)
        d = pyluxcore.GetOpenCLDeviceDescs()
        names = set(k.split(".")[2] for k in d.GetAllNames() if k.startswith("opencl.device."))
        devs = []
        for idx in sorted(names, key=int):
            pre = "opencl.device.%s." % idx
            devs.append({"name": d.Get(pre + "name").GetString(),
                         "type": d.Get(pre + "type").GetString()})
        self.devices = devs
        cuda = [i for i, x in enumerate(devs) if x["type"] == "CUDA_GPU"]
        gpu = cuda or [i for i, x in enumerate(devs) if x["type"] == "OPENCL_GPU"]
        if gpu:
            self.select_str = "".join("1" if i in gpu else "0" for i in range(len(devs)))
        if cuda:
            # cuda.optix.devices.select s'indexe sur les SEULS devices CUDA (verifie :
            # "01" donne "Optix enabled: 0", et sans OptiX l'edition de transformation
            # plante dans le noyau MBVH : CUDA_ERROR_NOT_FOUND a EndSceneEdit).
            self.optix_str = "1" * len(cuda)
        trace("pyluxcore", pyluxcore.Version(), "devices", devs, "select", self.select_str,
              "optix", self.optix_str, "kernel cache", KERNEL_CACHE, "amorce", KERNEL_SEEDED)

    def new_scene(self):
        self.scene = pyluxcore.Scene()
        p = pyluxcore.Properties()
        p.SetFromString("""
            scene.materials.%s.type = matte
            scene.materials.%s.kd = 0.5 0.5 0.5
            scene.camera.type = perspective
            scene.camera.lookat.orig = 0 -10 2
            scene.camera.lookat.target = 0 0 0
            scene.camera.up = 0 0 1
            scene.camera.fieldofview = 40
        """ % (DEFAULT_MATERIAL, DEFAULT_MATERIAL))
        self.scene.Parse(p)

    def engine_for(self, pgi):
        """Interactif sans PhotonGI : RTPATHOCL (image propre des la 1re passe, repart
        ~40 ms apres une edition). PhotonGI ou final : PATHOCL (RTPATHOCL desactive
        PhotonGI). PATHOCL sous ~30 spp sort un motif de lignes que le debruiteur
        ne corrige pas : voir docs/luxcore-serveur.md."""
        if not pgi and self.mode == "interactive":
            return os.environ.get("LUX_SERVER_INTERACTIVE_ENGINE", "RTPATHOCL")
        return "PATHOCL"

    def config_props(self, pgi):
        engine = self.engine_for(pgi)
        c = pyluxcore.Properties()
        c.Set(pyluxcore.Property("renderengine.type", engine))
        if engine == "RTPATHOCL":
            # apercu a resolution /4 pendant 8 images apres chaque edition, puis pleine
            c.SetFromString("""
                sampler.type = TILEPATHSAMPLER
                rtpath.resolutionreduction.preview = %d
                rtpath.resolutionreduction.preview.step = %d
                rtpath.resolutionreduction = 1
            """ % (PREVIEW_REDUCTION, PREVIEW_STEPS))
        else:
            c.Set(pyluxcore.Property("sampler.type", "SOBOL"))
        c.SetFromString("""
            opencl.cpu.use = 0
            opencl.gpu.use = 1
            opencl.native.threads.count = 0
            path.pathdepth.total = 12
            path.pathdepth.diffuse = 4
            path.pathdepth.glossy = 4
            path.pathdepth.specular = 12
            film.width = %d
            film.height = %d
            film.filter.type = BLACKMANHARRIS
            film.filter.width = 1.5
            film.imagepipelines.0.0.type = TONEMAP_LINEAR
            film.imagepipelines.0.0.scale = 1.0
            film.imagepipelines.1.0.type = OPTIX_DENOISER
            film.imagepipelines.1.1.type = TONEMAP_LINEAR
            film.imagepipelines.1.1.scale = 1.0
            film.outputs.0.type = RGBA_IMAGEPIPELINE
            film.outputs.0.index = 0
            film.outputs.0.filename = ignore0.exr
            film.outputs.1.type = RGBA_IMAGEPIPELINE
            film.outputs.1.index = 1
            film.outputs.1.filename = ignore1.exr
        """ % (self.width, self.height))
        # PATHOCL : chemins par lancement de noyau ~ nombre de pixels (defaut 524288,
        # 2,27 passes a 640x360). Garde parce que l'image PhotonGI a 25 spp etait
        # propre avec ce reglage ; n'efface PAS a lui seul le motif de lignes a bas spp.
        tc = os.environ.get("LUX_SERVER_TASK_COUNT")
        tc = int(tc) if tc else self.width * self.height
        if tc > 0 and engine == "PATHOCL":
            c.Set(pyluxcore.Property("opencl.task.count", [tc]))
        fo = os.environ.get("LUX_SERVER_FILM_OPENCL")
        if fo is not None:
            c.Set(pyluxcore.Property("film.opencl.enable", [int(fo)]))
        if self.select_str:
            c.Set(pyluxcore.Property("opencl.devices.select", self.select_str))
        if self.optix_str:
            c.Set(pyluxcore.Property("cuda.optix.devices.select", self.optix_str))
        if self.halt_spp:
            c.Set(pyluxcore.Property("batch.haltspp", [int(self.halt_spp)]))
        if pgi:
            c.SetFromString("""
                path.photongi.sampler.type = METROPOLIS
                path.photongi.photon.maxcount = 20000000
                path.photongi.photon.maxdepth = 8
                path.photongi.indirect.enabled = 0
                path.photongi.caustic.enabled = 1
                path.photongi.caustic.maxsize = 100000
                path.photongi.caustic.lookup.radius = 0.04
                path.photongi.caustic.updatespp = 8
                path.photongi.caustic.updatespp.radiusreduction = 0.96
                path.photongi.caustic.updatespp.minradius = 0.003
            """)
        return c

    def stop_session(self):
        if self.session is not None:
            t = now()
            if self.edit_depth_session:
                try:
                    self.session.EndSceneEdit()
                except Exception:  # noqa
                    pass
                self.edit_depth_session = False
            self.session.Stop()
            self.session = None
            trace("session arretee (%.3f s)" % (now() - t))

    def start_session(self, pgi):
        self.stop_session()
        t = now()
        cfg = pyluxcore.RenderConfig(self.config_props(pgi), self.scene)
        if not cfg.HasCachedKernels():
            self.send_log("warn", "noyaux GPU non compiles : le premier demarrage prend ~5 min "
                                  "(cache %s)" % KERNEL_CACHE)
        self.session = pyluxcore.RenderSession(cfg)
        self.session.Start()
        dt = now() - t
        self.session_pgi = pgi
        self.session_engine = self.engine_for(pgi)
        self.session_started_at = now()
        self.dirty_since_session = False
        self.last_published_spp = -1
        self.first_frame_at = None
        self.state = "caustics" if pgi else "rendering"
        trace("session demarree, PhotonGI=%s, %.3f s" % (pgi, dt))
        self.measures.append({"event": "start", "pgi": pgi, "s": round(dt, 3)})
        self.send_status(force=True)

    # ---------------------------------------------------------------- reseau
    def send(self, header, payload=b""):
        h = json.dumps(header).encode("utf-8")
        try:
            self.sock.sendall(struct.pack("<II", len(h), len(payload)) + h + payload)
        except OSError:
            pass

    def send_log(self, level, msg):
        trace("log", level, msg)
        self.send({"op": "log", "level": level, "msg": msg})

    def send_error(self, op, msg):
        trace("error", op, msg)
        self.send({"op": "error", "msg": msg, "failed_op": op})

    def stats(self):
        self.session.UpdateStats()
        s = self.session.GetStats()
        return (s.Get("stats.renderengine.pass").GetInt(),
                s.Get("stats.renderengine.total.samplesec").GetFloat(),
                s.Get("stats.renderengine.time").GetFloat())

    def send_status(self, force=False):
        t = now()
        if not force and t - self.last_status < STATUS_PERIOD:
            return
        spp, sps, el = (0, 0.0, 0.0)
        if self.session is not None:
            spp, sps, el = self.stats()
        st = {"op": "status", "state": self.state, "spp": spp, "samples_per_sec": sps,
              "elapsed": el, "frame": self.frame}
        key = (self.state, spp, self.frame)
        if not force and key == self.last_status_sent:
            return
        self.last_status = t
        self.last_status_sent = key
        self.send(st)

    def read_messages(self, timeout):
        r, _, _ = select.select([self.sock], [], [], timeout)
        if r:
            data = self.sock.recv(1 << 20)
            if not data:
                raise ConnectionError("connexion fermee par le client")
            self.rxbuf += data
        msgs = []
        while len(self.rxbuf) >= 8:
            lh, lp = struct.unpack_from("<II", self.rxbuf, 0)
            if len(self.rxbuf) < 8 + lh + lp:
                break
            head = json.loads(bytes(self.rxbuf[8:8 + lh]).decode("utf-8"))
            payload = bytes(self.rxbuf[8 + lh:8 + lh + lp])
            del self.rxbuf[:8 + lh + lp]
            msgs.append((head, payload))
        return msgs

    @staticmethod
    def arrays(head, payload):
        out = {}
        off = 0
        for a in head.get("arrays", []):
            dt = {"f32": np.float32, "u32": np.uint32}.get(a["dtype"])
            if dt is None:
                raise ProtocolError("dtype inconnu : %s" % a["dtype"])
            n = int(a["count"])
            nb = n * 4
            if off + nb > len(payload):
                raise ProtocolError("charge trop courte pour %s" % a["name"])
            out[a["name"]] = np.frombuffer(payload, dtype=np.dtype(dt).newbyteorder("<"),
                                           count=n, offset=off)
            off += nb
        return out

    # ---------------------------------------------------------------- shm
    def open_shm(self, name, width, height):
        size = SHM_HEADER + 2 * width * height * 16
        if self.mm is not None:
            self.mm.close()
        self.mm = mmap.mmap(-1, size, tagname=name)
        if self.mm[0:8] != SHM_MAGIC:
            # mapping absent (on vient de le creer) ou en-tete non pose : on l'ecrit
            self.send_log("warn", "en-tete LUXSHM01 absent dans Local\\%s : ecrit par le serveur" % name)
            self.mm[0:8] = SHM_MAGIC
            struct.pack_into("<IIIIQII", self.mm, 8, width, height, 4, 0, 0, 0, 0)
        w, h, ch = struct.unpack_from("<III", self.mm, 8)
        if (w, h, ch) != (width, height, 4):
            self.send_log("warn", "en-tete shm %dx%dx%d different de hello %dx%d : hello fait foi"
                          % (w, h, ch, width, height))
            struct.pack_into("<III", self.mm, 8, width, height, 4)
        self.shm_name = name
        self.width, self.height = width, height
        self.front = struct.unpack_from("<I", self.mm, 20)[0] & 1
        self.frame = struct.unpack_from("<Q", self.mm, 24)[0]
        self.pixbuf = np.empty(width * height * 4, dtype=np.float32)

    def publish(self, force=False):
        if self.session is None or self.mm is None:
            return
        t = now()
        if not force and t - self.last_publish < PUBLISH_PERIOD:
            return
        spp, _, _ = self.stats()
        # PATHOCL : le 1er film rapatrie (1-2 spp) n'a qu'une partie des pixels
        # echantillonnes (82 % d'alpha nul mesure, image en pointilles). On attend
        # PATHOCL_MIN_SPP ; l'image precedente reste affichee cote client.
        min_spp = PATHOCL_MIN_SPP if self.session_engine == "PATHOCL" else 1
        if spp < min_spp or (spp == self.last_published_spp and not force):
            return
        # 1re image d'une session : brute. L'initialisation du debruiteur OptiX
        # (par film, donc par session) coute 0,5 a 1,3 s ; on montre d'abord l'image
        # brute, le debruitage arrive a la publication suivante.
        first = self.last_published_spp < 0
        denoise = spp < DENOISE_BELOW_SPP and not first
        # RTPATHOCL : pendant l'apercu a resolution reduite (les PREVIEW_STEPS 1res
        # passes apres chaque edition), un seul pixel par bloc est echantillonne ;
        # le debruiteur OptiX en tire des valeurs ~1e9 et un alpha nul par blocs
        # (vu par la session layer a 160x90). On publie l'apercu brut.
        if self.session_engine == "RTPATHOCL" and spp <= PREVIEW_STEPS:
            denoise = False
        film = self.session.GetFilm()
        try:
            film.GetOutputFloat(pyluxcore.FilmOutputType.RGBA_IMAGEPIPELINE, self.pixbuf,
                                1 if denoise else 0)
        except Exception as e:  # noqa
            if denoise:
                self.send_log("warn", "debruiteur OptiX en echec, image brute : %s" % e)
                denoise = False
                film.GetOutputFloat(pyluxcore.FilmOutputType.RGBA_IMAGEPIPELINE, self.pixbuf, 0)
            else:
                raise
        # LuxCore : premiere ligne = bas. Contrat : premiere ligne = haut.
        img = self.pixbuf.reshape(self.height, self.width * 4)[::-1]
        back = 1 - self.front
        off = SHM_HEADER + back * self.width * self.height * 16
        self.mm[off:off + img.nbytes] = img.tobytes()
        flags = (1 if denoise else 0) | (2 if self.session_pgi else 0)
        struct.pack_into("<II", self.mm, 32, spp, flags)       # spp, flags
        struct.pack_into("<I", self.mm, 20, back)              # front
        self.front = back
        self.frame += 1
        struct.pack_into("<Q", self.mm, 24, self.frame)        # frame en dernier
        self.last_publish = now()
        self.last_published_spp = spp
        if first:
            self.first_frame_at = self.last_publish
        if len(self.measures) < 400:
            self.measures.append({"event": "publish", "frame": self.frame, "spp": spp,
                                  "denoised": denoise, "pgi": self.session_pgi,
                                  "t": round(t - T0, 3), "cost_s": round(now() - t, 3)})

    # ---------------------------------------------------------------- conversion
    def lux_matrix(self, m):
        """16 f64 Clarisse (lignes de get_item, translation en (i,3)) -> liste 16
        LuxCore (colonnes), apres passage en Z-haut."""
        M = np.array(m, dtype=np.float64).reshape(4, 4)
        if (abs(M[3, 0]) + abs(M[3, 1]) + abs(M[3, 2]) > 1e-9 and
                abs(M[0, 3]) + abs(M[1, 3]) + abs(M[2, 3]) < 1e-12):
            # translation dans la derniere ligne : le client a envoye get_data() brut
            # (memoire colonne). On transpose et on le dit une fois.
            if not self.warned_transpose:
                self.warned_transpose = True
                self.send_log("warn", "matrice recue avec la translation en ligne 4 : "
                                      "transposee (le contrat veut les lignes de get_item)")
            M = M.T
        L = C4 @ M
        return [float(x) for x in L.T.reshape(16)]

    def world_point(self, m, p):
        L = np.array(self.lux_matrix(m)).reshape(4, 4).T
        return L @ np.array([p[0], p[1], p[2], 1.0])

    def world_dir(self, m, d):
        L = np.array(self.lux_matrix(m)).reshape(4, 4).T
        v = L[:3, :3] @ np.array(d, dtype=np.float64)
        n = np.linalg.norm(v)
        return v / n if n > 0 else v

    # ---------------------------------------------------------------- edition
    def edit_begin(self):
        """Ouvre une edition sur la session en cours si besoin. Une session PhotonGI
        est abandonnee : toute edition repasse en mode sans PhotonGI."""
        self.last_edit = now()
        self.dirty_since_session = True
        if self.session is not None and self.session_pgi and self.mode == "interactive":
            self.stop_session()
            self.state = "rendering"
            self.restart_after_edit = True
        if self.session is not None and not self.edit_depth_session:
            self.session.BeginSceneEdit()
            self.edit_depth_session = True

    def edit_end(self):
        self.last_edit = now()
        if self.session is not None and self.edit_depth_session:
            t = now()
            self.edit_depth_session = False
            try:
                self.session.EndSceneEdit()
            except Exception as e:  # noqa
                # session inutilisable : on la jette et on repart de la scene
                self.send_log("error", "EndSceneEdit a echoue (%s) : nouvelle session" % e)
                self.session = None
                self.start_session(False)
                return
            self.edit_end_at = now()
            self.measures.append({"event": "end_scene_edit", "s": round(now() - t, 4)})
        elif self.session is None and self.mode is not None and getattr(self, "restart_after_edit", False):
            self.restart_after_edit = False
            self.edit_end_at = now()
            self.start_session(False)

    def implicit(self):
        """Edition hors begin/end : on l'encadre nous-memes."""
        return not self.in_edit

    def lux_props_from_dict(self, prefix, props):
        p = pyluxcore.Properties()
        for k, v in props.items():
            name = prefix + k
            if isinstance(v, bool):
                v = int(v)
            if isinstance(v, str):
                if v in self.ids and self.kind.get(v) in ("texture", "material"):
                    v = self.ids[v]
                p.Set(pyluxcore.Property(name, v))
            elif isinstance(v, (list, tuple)):
                vals = []
                for x in v:
                    if isinstance(x, bool):
                        x = int(x)
                    if isinstance(x, str) and x in self.ids:
                        x = self.ids[x]
                    vals.append(x)
                p.Set(pyluxcore.Property(name, vals))
            else:
                p.Set(pyluxcore.Property(name, [v]))
        return p

    def sid(self, cid, kind):
        old = self.kind.get(cid)
        if old is not None and old != kind and not ({old, kind} <= {"light", "area"}):
            raise ProtocolError("id %r deja utilise par un(e) %s" % (cid, old))
        if cid not in self.ids:
            self.ids[cid] = sanitize(cid)
        return self.ids[cid]

    def material_name(self, cid, obj_cid):
        if cid is None:
            return DEFAULT_MATERIAL
        if cid not in self.materials:
            self.send_log("info" if cid is None else "warn",
                          "materiau %r inconnu pour %r : gris par defaut" % (cid, obj_cid))
            return DEFAULT_MATERIAL
        return self.ids[cid]

    def define_mesh(self, cid, sname, head, payload):
        A = self.arrays(head, payload)
        if "points" not in A or "triangles" not in A:
            raise ProtocolError("mesh sans points/triangles")
        pts = A["points"].reshape(-1, 3).astype(np.float32)
        tris = A["triangles"].reshape(-1, 3).astype(np.uint32)
        if tris.size and int(tris.max()) >= len(pts):
            raise ProtocolError("indice de triangle hors limites")
        nrm = A["normals"].reshape(-1, 3).astype(np.float32) if "normals" in A else None
        uvs = A["uvs"].reshape(-1, 2).astype(np.float32) if "uvs" in A else None
        if nrm is not None and len(nrm) != len(pts):
            self.send_log("warn", "normales ignorees pour %r : %d != %d sommets" % (cid, len(nrm), len(pts)))
            nrm = None
        if uvs is not None and len(uvs) != len(pts):
            self.send_log("warn", "uvs ignores pour %r : %d != %d sommets" % (cid, len(uvs), len(pts)))
            uvs = None
        v = self.mesh_version.get(cid, 0) + 1
        self.mesh_version[cid] = v
        mname = "%s_m%d" % (sname, v)
        self.scene.DefineMesh(mname,
                              [tuple(x) for x in pts.tolist()],
                              [tuple(x) for x in tris.tolist()],
                              None if nrm is None else [tuple(x) for x in nrm.tolist()],
                              None if uvs is None else [tuple(x) for x in uvs.tolist()],
                              None, None)
        return mname

    def object_props(self, sname, mname, matname, lux_m):
        p = pyluxcore.Properties()
        p.Set(pyluxcore.Property("scene.objects.%s.shape" % sname, mname))
        p.Set(pyluxcore.Property("scene.objects.%s.material" % sname, matname))
        p.Set(pyluxcore.Property("scene.objects.%s.transformation" % sname, lux_m))
        return p

    def delete_any(self, cid):
        k = self.kind.get(cid)
        if k is None:
            return False
        s = self.ids[cid]
        if k == "object":
            self.scene.DeleteObject(s)
            self.obj_material.pop(cid, None)
            self.obj_matrix.pop(cid, None)
        elif k == "light":
            self.scene.DeleteLight(s)
        elif k == "area":
            self.scene.DeleteObject(s)
            self.obj_matrix.pop(cid, None)
        elif k == "material":
            self.materials.discard(cid)
            for o, m in self.obj_material.items():
                if m == cid:
                    self.scene.UpdateObjectMaterial(self.ids[o], DEFAULT_MATERIAL)
        elif k == "texture":
            self.textures.discard(cid)
        self.scene.RemoveUnusedMeshes()
        self.scene.RemoveUnusedMaterials()
        self.scene.RemoveUnusedTextures()
        del self.kind[cid]
        return True

    def op_mesh(self, head, payload):
        cid = head["id"]
        s = self.sid(cid, "object")
        mname = self.define_mesh(cid, s, head, payload)
        lm = self.lux_matrix(head["matrix"])
        self.obj_material[cid] = head.get("material")
        self.obj_matrix[cid] = lm
        self.scene.Parse(self.object_props(s, mname, self.material_name(head.get("material"), cid), lm))
        self.kind[cid] = "object"
        self.scene.RemoveUnusedMeshes()

    def op_xform(self, head):
        cid = head["id"]
        if self.kind.get(cid) not in ("object", "area"):
            if self.kind.get(cid) == "light":
                raise ProtocolError("xform sur une lumiere %r : renvoyer 'light'" % cid)
            raise ProtocolError("xform sur un id inconnu %r" % cid)
        lm = self.lux_matrix(head["matrix"])
        self.obj_matrix[cid] = lm
        self.scene.UpdateObjectTransformation(self.ids[cid], lm)

    def op_camera(self, head):
        m = head["matrix"]
        orig = self.world_point(m, (0, 0, 0))[:3]
        fwd = self.world_dir(m, (0, 0, -1))
        up = self.world_dir(m, (0, 1, 0))
        hfov = float(head.get("fov_deg", 50.0))
        # LuxCore : fieldofview porte sur le plus PETIT cote de l'image
        if self.width >= self.height and self.width > 0:
            t = np.tan(np.radians(hfov) / 2) * self.height / self.width
            fov = float(np.degrees(2 * np.arctan(t)))
        else:
            fov = hfov
        p = pyluxcore.Properties()
        p.Set(pyluxcore.Property("scene.camera.type", "perspective"))
        p.Set(pyluxcore.Property("scene.camera.lookat.orig", [float(x) for x in orig]))
        p.Set(pyluxcore.Property("scene.camera.lookat.target", [float(x) for x in orig + fwd]))
        p.Set(pyluxcore.Property("scene.camera.up", [float(x) for x in up]))
        p.Set(pyluxcore.Property("scene.camera.fieldofview", [fov]))
        if head.get("near") is not None:
            p.Set(pyluxcore.Property("scene.camera.cliphither", [float(head["near"])]))
        if head.get("far") is not None:
            p.Set(pyluxcore.Property("scene.camera.clipyon", [float(head["far"])]))
        self.scene.Parse(p)
        self.have_camera = True

    def op_light(self, head, payload):
        cid = head["id"]
        kind = head["kind"]
        if cid in self.kind:
            self.delete_any(cid)
        m = head.get("matrix") or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        col = [float(x) for x in head.get("color", [1, 1, 1])]
        inten = float(head.get("intensity", 1.0))
        gain = [inten] * 3
        s = self.sid(cid, "area" if kind == "area" else "light")
        pre = "scene.lights.%s." % s
        p = pyluxcore.Properties()
        if kind == "point":
            p.Set(pyluxcore.Property(pre + "type", "point"))
            p.Set(pyluxcore.Property(pre + "position", [float(x) for x in self.world_point(m, (0, 0, 0))[:3]]))
        elif kind == "spot":
            pos = self.world_point(m, (0, 0, 0))[:3]
            d = self.world_dir(m, (0, 0, -1))
            p.Set(pyluxcore.Property(pre + "type", "spot"))
            p.Set(pyluxcore.Property(pre + "position", [float(x) for x in pos]))
            p.Set(pyluxcore.Property(pre + "target", [float(x) for x in pos + d]))
            cone = float(head.get("cone_deg", 30.0))
            p.Set(pyluxcore.Property(pre + "coneangle", [cone]))
            p.Set(pyluxcore.Property(pre + "conedeltaangle", [min(5.0, cone)]))
        elif kind == "distant":
            # la lumiere voyage vers -Z local (comme la camera) ; LuxCore 'direction'
            # = sens de propagation
            d = self.world_dir(m, (0, 0, -1))
            p.Set(pyluxcore.Property(pre + "type", "distant"))
            p.Set(pyluxcore.Property(pre + "direction", [float(x) for x in d]))
        elif kind == "env":
            if head.get("file"):
                p.Set(pyluxcore.Property(pre + "type", "infinite"))
                p.Set(pyluxcore.Property(pre + "file", head["file"]))
                p.Set(pyluxcore.Property(pre + "transformation", self.lux_matrix(m)))
            else:
                p.Set(pyluxcore.Property(pre + "type", "constantinfinite"))
        elif kind == "area":
            mat = s + "_emit"
            mp = pyluxcore.Properties()
            mp.Set(pyluxcore.Property("scene.materials.%s.type" % mat, "matte"))
            mp.Set(pyluxcore.Property("scene.materials.%s.kd" % mat, [0.0, 0.0, 0.0]))
            mp.Set(pyluxcore.Property("scene.materials.%s.emission" % mat, col))
            mp.Set(pyluxcore.Property("scene.materials.%s.emission.gain" % mat, gain))
            self.scene.Parse(mp)
            mname = self.define_mesh(cid, s, head, payload)
            lm = self.lux_matrix(m)
            self.obj_matrix[cid] = lm
            self.scene.Parse(self.object_props(s, mname, mat, lm))
            self.kind[cid] = "area"
            return
        else:
            raise ProtocolError("type de lumiere inconnu : %r" % kind)
        p.Set(pyluxcore.Property(pre + "color", col))
        p.Set(pyluxcore.Property(pre + "gain", gain))
        self.scene.Parse(p)
        self.kind[cid] = "light"

    def op_material(self, head):
        cid = head["id"]
        s = self.sid(cid, "material")
        props = dict(head.get("props") or {})
        if "type" not in props:
            props["type"] = "matte"
        self.scene.Parse(self.lux_props_from_dict("scene.materials.%s." % s, props))
        self.kind[cid] = "material"
        first = cid not in self.materials
        self.materials.add(cid)
        if first:
            # objets qui l'attendaient : on le leur donne
            for o, m in self.obj_material.items():
                if m == cid and self.kind.get(o) == "object":
                    self.scene.UpdateObjectMaterial(self.ids[o], s)

    def op_texture(self, head):
        cid = head["id"]
        s = self.sid(cid, "texture")
        self.scene.Parse(self.lux_props_from_dict("scene.textures.%s." % s, head.get("props") or {}))
        self.kind[cid] = "texture"
        self.textures.add(cid)

    def op_render(self, head):
        mode = head.get("mode", "interactive")
        if mode not in ("interactive", "final"):
            raise ProtocolError("mode inconnu %r" % mode)
        self.mode = mode
        self.want_caustics = bool(head.get("caustics", False))
        self.halt_spp = int(head.get("halt_spp") or 0)
        self.caustics_idle = float(head.get("caustics_idle_s", DEFAULT_CAUSTICS_IDLE))
        self.last_edit = now()      # le repos se compte depuis le dernier render ou la derniere edition
        if not self.have_camera:
            self.send_log("warn", "render sans camera : camera par defaut")
        pgi = self.want_caustics and mode == "final"
        self.start_session(pgi)
        self.render_requested_at = now()

    # ---------------------------------------------------------------- dispatch
    EDIT_OPS = ("mesh", "xform", "delete", "camera", "light", "material", "texture")

    def handle(self, head, payload):
        op = head.get("op")
        if op == "hello":
            if int(head.get("version", 0)) != VERSION:
                self.send_error(op, "version %r non geree (serveur : %d)" % (head.get("version"), VERSION))
                return True
            w, h = int(head["width"]), int(head["height"])
            name = head.get("shm") or self.shm_name
            resized = (w, h) != (self.width, self.height) or name != self.shm_name
            if self.mm is None or resized:
                was = self.session is not None
                pgi = self.session_pgi
                self.stop_session()
                self.open_shm(name, w, h)
                if was:
                    self.start_session(pgi)
            if self.scene is None:
                self.new_scene()
            self.send({"op": "hello_ok", "version": VERSION,
                       "devices": [[d["name"], d["type"]] for d in self.devices],
                       "luxcore": pyluxcore.Version()})
            return True
        if self.scene is None:
            raise ProtocolError("'%s' avant 'hello'" % op)
        if op == "begin":
            self.in_edit = True
            self.edit_begin()
        elif op == "end":
            self.in_edit = False
            self.edit_end()
        elif op in self.EDIT_OPS:
            implicit = self.implicit()
            self.edit_begin()
            try:
                if op == "mesh":
                    self.op_mesh(head, payload)
                elif op == "xform":
                    self.op_xform(head)
                elif op == "delete":
                    if not self.delete_any(head["id"]):
                        self.send_log("warn", "delete : id inconnu %r" % head["id"])
                elif op == "camera":
                    self.op_camera(head)
                elif op == "light":
                    self.op_light(head, payload)
                elif op == "material":
                    self.op_material(head)
                elif op == "texture":
                    self.op_texture(head)
            finally:
                if implicit:
                    self.edit_end()
        elif op == "render":
            self.op_render(head)
        elif op == "stop":
            self.stop_session()
            self.mode = None
            self.state = "idle"
            self.send_status(force=True)
        elif op == "quit":
            return False
        else:
            raise ProtocolError("op inconnu %r" % op)
        return True

    # ---------------------------------------------------------------- boucle
    def housekeeping(self):
        # erreurs LuxCore -> client
        while self.lux_errors:
            self.send_log("error", "LuxCore : " + self.lux_errors.popleft())
        if self.session is None:
            return
        # bascule caustiques
        # repos = ni edition ni demarrage depuis caustics_idle_s, compte a partir de
        # la plus tardive de : derniere edition, 1re image publiee de la session.
        if (self.mode == "interactive" and self.want_caustics and not self.session_pgi
                and not self.in_edit and self.first_frame_at is not None
                and now() - max(self.last_edit, self.first_frame_at) >= self.caustics_idle):
            t = now()
            self.start_session(True)
            self.measures.append({"event": "switch_caustics", "idle_s": self.caustics_idle,
                                  "s": round(now() - t, 3)})
        if self.session is None:
            return
        if self.halt_spp and self.state != "done":
            spp, _, _ = self.stats()
            if self.session.HasDone() or spp >= self.halt_spp:
                self.publish(force=True)
                self.state = "done"
                self.send_status(force=True)
                return
        if self.state != "done":
            self.publish()
        self.send_status()

    def serve(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", self.port))
        srv.listen(1)
        srv.settimeout(self.accept_timeout)
        trace("ecoute 127.0.0.1:%d, shm %s, pid %d" % (self.port, self.shm_name, os.getpid()))
        try:
            self.sock, addr = srv.accept()
        except socket.timeout:
            trace("aucune connexion en %.0f s : sortie" % self.accept_timeout)
            return
        finally:
            srv.close()
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        trace("client connecte", addr)
        self.init_luxcore()
        running = True
        loop_errors = 0
        try:
            while running:
                try:
                    msgs = self.read_messages(0.02)
                except (ConnectionError, OSError) as e:
                    trace("fin de connexion :", e)
                    break
                for head, payload in msgs:
                    op = head.get("op", "?")
                    try:
                        if not self.handle(head, payload):
                            running = False
                            break
                    except ProtocolError as e:
                        self.send_error(op, str(e))
                    except Exception as e:  # noqa
                        trace(traceback.format_exc())
                        self.send_error(op, "%s: %s" % (type(e).__name__, e))
                try:
                    self.housekeeping()
                except Exception as e:  # noqa
                    loop_errors += 1
                    trace(traceback.format_exc())
                    if loop_errors <= 3:
                        self.send_log("error", "boucle de rendu : %s: %s" % (type(e).__name__, e))
                    if loop_errors == 10 and self.mode is not None:
                        self.send_log("error", "boucle de rendu en echec repete : nouvelle session")
                        self.session = None
                        try:
                            self.start_session(False)
                        except Exception as e2:  # noqa
                            self.send_log("error", "redemarrage impossible : %s" % e2)
                    time.sleep(0.2)
                else:
                    loop_errors = 0
        finally:
            try:
                self.stop_session()
            except Exception:  # noqa
                trace(traceback.format_exc())
            if self.mm is not None:
                self.mm.close()
            try:
                self.sock.close()
            except OSError:
                pass
            trace("mesures", json.dumps(self.measures[-80:]))
            trace("arret")
            CLOSING[0] = True


def main():
    global LOGFILE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--shm", required=True)
    ap.add_argument("--log", default=None, help="journal du serveur (defaut : stderr)")
    ap.add_argument("--accept-timeout", type=float, default=60.0)
    ap.add_argument("--lux-log", action="store_true", help="recopie le journal LuxCore")
    a = ap.parse_args()
    global LUXLOG_TO_TRACE
    LUXLOG_TO_TRACE = a.lux_log
    if a.port <= 0:
        raise SystemExit("--port doit etre > 0")
    if a.log:
        LOGFILE = open(a.log, "w", encoding="utf-8")
    trace("cache noyaux :", KERNEL_CACHE, "amorce depuis :", KERNEL_SEEDED)
    LuxServer(a.port, a.shm, a.accept_timeout).serve()
    # Sortie immediate : laisser l'interpreteur se finaliser pendant que des threads
    # LuxCore appellent encore le gestionnaire de journal provoque
    # "Fatal Python error: PyThreadState_Get" (vu au premier essai).
    if LOGFILE:
        LOGFILE.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
