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
import zlib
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
# AOV (contrat v2.7) : canaux par sortie LuxCore ; *_ID en entiers (convertis en f32)
AOV_CHANNELS = {
    "RGBA": 4, "ALPHA": 1, "DEPTH": 1, "SHADING_NORMAL": 3, "GEOMETRY_NORMAL": 3,
    "POSITION": 3, "DIRECT_DIFFUSE": 3, "INDIRECT_DIFFUSE": 3, "DIRECT_GLOSSY": 3,
    "INDIRECT_GLOSSY": 3, "INDIRECT_SPECULAR": 3, "EMISSION": 3, "CAUSTIC": 3,
    "ALBEDO": 3, "AVG_SHADING_NORMAL": 3, "IRRADIANCE": 3, "UV": 2,
    "OBJECT_ID": 1, "MATERIAL_ID": 1, "OBJECT_ID_MASK": 1, "MATERIAL_ID_MASK": 1,
    "DIRECT_SHADOW_MASK": 1, "INDIRECT_SHADOW_MASK": 1, "RADIANCE_GROUP": 3,
}
AOV_UINT = {"OBJECT_ID", "MATERIAL_ID"}
AOV_VECTORS = {"POSITION", "SHADING_NORMAL", "GEOMETRY_NORMAL", "AVG_SHADING_NORMAL"}  # rendus en Y haut
AOV_NEED_ID = {"OBJECT_ID_MASK", "MATERIAL_ID_MASK", "RADIANCE_GROUP"}
AOV_ENTRY = 48            # char nom[32], uint32 canaux, uint32 reserve, uint64 offset
# scene.camera.motion.N.transformation = camera -> monde (verifie par camera_v2_check.py :
# l inverse donne une image noire). Variable laissee pour les essais.
CAMERA_MOTION_INVERT = os.environ.get("LUX_SERVER_CAMMOTION_INVERT", "0") == "1"
CAUSTIC_MATERIALS = {"glass", "archglass", "roughglass", "mirror", "metal2", "glossy2",
                     "glossycoating", "disney"}
# ensembles d'instances par blocs (etude mega-scenes n. 2)
INSTANCE_BLOCK = int(os.environ.get("LUX_SERVER_INSTANCE_BLOCK", "100000"))
# au-dela de cette part d'instances changees dans un bloc, on le reconstruit au
# lieu de deplacer ses objets un a un (seuil a regler par megascene_check.py)
UPDATE_IN_PLACE_MAX = float(os.environ.get("LUX_SERVER_UPDATE_IN_PLACE_MAX", "1.0"))
AREA_REF_M2 = 4.0            # aire du LightPhysicalPlane par defaut (carre 2 x 2)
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
    # LUX_SERVER_KERNEL_CACHE : autre dossier (bancs, prefill_cache.py --cache-dir)
    cache = os.environ.get("LUX_SERVER_KERNEL_CACHE") or os.path.join(base, "ClarisseAdd", "luxcore_kernel_cache")
    os.makedirs(cache, exist_ok=True)
    old_tmp = os.environ.get("TMP") or os.environ.get("TEMP")
    seeded = None
    if (old_tmp and os.environ.get("LUX_SERVER_NO_SEED") != "1"
            and os.path.normcase(os.path.abspath(old_tmp)) != os.path.normcase(cache)):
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


# ---------------------------------------------------------------------------
# Calibrage des lumieres (contrat v2.1 : la conversion d'unites Clarisse -> LuxCore
# est faite ICI). gain LuxCore = intensity recue x facteur du type. Facteurs par
# defaut ci-dessous, surcharges par luxcore/server/light_calibration.json s'il
# existe ({"point": k, ...}). Origine des valeurs : docs/luxcore-serveur.md.
# ---------------------------------------------------------------------------
LIGHT_CALIBRATION = {"point": 1.0, "spot": 1.0, "distant": 1.0, "area": 1.0, "env": 1.0}
_CALIB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "light_calibration.json")
CALIB_SOURCE = "defauts du code"
if os.path.isfile(_CALIB_FILE):
    try:
        with open(_CALIB_FILE, encoding="utf-8") as _f:
            _c = json.load(_f)
        LIGHT_CALIBRATION.update({k: float(v) for k, v in _c.get("factors", _c).items()
                                  if k in LIGHT_CALIBRATION})
        CALIB_SOURCE = _CALIB_FILE
    except Exception as _e:  # noqa
        CALIB_SOURCE = "ECHEC lecture %s : %s" % (_CALIB_FILE, _e)


def light_calibration(kind):
    return LIGHT_CALIBRATION.get(kind, 1.0)


class ProtocolError(Exception):
    pass


class FatalProtocolError(Exception):
    """Flux illisible (longueurs absurdes) : on ne peut plus se resynchroniser."""


MAX_HEADER = 16 << 20          # 16 Mo d'en-tete JSON au plus
MAX_PAYLOAD = 3 << 30          # 3 Go de charge au plus (1 M triangles ~ 45 Mo)

_OOM_MARKS = ("OUT_OF_MEMORY", "out of memory", "MemoryAllocation", "bad_alloc",
              "CUDA_ERROR_OUT_OF_MEMORY", "Not enough memory")


def vram_text():
    """Memoire du GPU NVIDIA, lue par nvidia-smi (chemin d'erreur seulement)."""
    try:
        import subprocess
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=5, creationflags=0x08000000).stdout.strip()
        name, used, total = [x.strip() for x in out.splitlines()[0].split(",")]
        return "%s : %s / %s Mo utilises" % (name, used, total)
    except Exception:  # noqa
        return "memoire GPU inconnue (nvidia-smi absent)"


def ram_state():
    """(RAM physique libre, memoire privee de ce processus) en octets, ou (None, 0).
    LUX_SERVER_FAKE_FREE_RAM_GB simule une machine plus petite (bancs)."""
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        class PMC(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("c", ctypes.c_size_t),
                        ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        ms = MS()
        ms.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        # le pseudo-handle -1 doit passer en 64 bits : sans types declares, ctypes
        # le passe en int 32 et l'appel echoue (memoire privee lue a 0)
        k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        free = float(ms.ullAvailPhys)
        fake = os.environ.get("LUX_SERVER_FAKE_FREE_RAM_GB")
        if fake:
            free = float(fake) * 1e9
        return free, float(pmc.PagefileUsage)
    except Exception:  # noqa
        return None, 0.0


def vram_free_mb():
    """(libre, total) en Mo du 1er GPU NVIDIA, ou None (nvidia-smi absent)."""
    try:
        import subprocess
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=5, creationflags=0x08000000).stdout.strip()
        f, t = [int(x) for x in out.splitlines()[0].split(",")]
        return f, t
    except Exception:  # noqa
        return None


def friendly_error(e, what):
    """Message clair pour le client (affiche dans l'image et le Log de Clarisse)."""
    msg = "%s: %s" % (type(e).__name__, e)
    if any(m in msg for m in _OOM_MARKS):
        return ("%s : memoire GPU (VRAM) saturee -- %s. Reduire la scene (textures, "
                "subdivisions) ou fermer les autres applications GPU. Detail : %s"
                % (what, vram_text(), msg.strip()[:300]))
    if "CUDA" in msg or "OpenCL" in msg or "OPTIX" in msg.upper():
        return "%s : erreur du GPU (%s). Detail : %s" % (what, vram_text(), msg.strip()[:300])
    return "%s : %s" % (what, msg.strip()[:400])


def parent_alive(pid):
    """Vrai tant que le processus pid existe (Windows : OpenProcess + WaitForSingleObject)."""
    if not pid:
        return True
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, int(pid))      # SYNCHRONIZE
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102     # WAIT_TIMEOUT = vivant
        finally:
            k32.CloseHandle(h)
    except Exception:  # noqa
        return True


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
        self.aovs = []           # sorties demandees (parse_outputs)
        self.data0 = SHM_HEADER  # debut des tampons beauty

        # scene
        self.scene = None
        self.ids = {}            # id client -> nom LuxCore
        self.kind = {}           # id client -> object / light / area / material / texture
        self.obj_material = {}   # id objet -> id materiau demande (client) ou None
        self.obj_matrix = {}     # id objet -> matrice LuxCore (liste 16, colonnes)
        self.obj_shape = {}      # id objet -> (nom du maillage, nom du materiau)
        self.obj_extra = {}      # id objet -> {id, camerainvisible} a reposer
        self.obj_vis = {}        # id objet -> drapeaux de visibilite (v2.6)
        self.mat_props = {}      # id materiau -> props recues (pour les variantes)
        self.warned_vis = set()  # drapeaux de visibilite deja signales comme non geres
        self.shapes = {}         # id forme -> nom de forme LuxCore (shape / instances)
        self.inst_sets = {}      # id ensemble -> {shape, material, visibility, oid, matrices, objs}
        self.inst_version = {}
        self.motion_objects = set()  # objets a cles de mouvement (voir cleanup_meshes)
        self.groups = {}             # id groupe -> {plan: [(id forme, n)], cols: matrices LuxCore}
        self.total_instances = 0     # somme des ensembles (garde-fou RAM)
        self.tri_count = {}          # id maillage/forme -> triangles uniques (garde-fou RAM)
        self.orphan_tris = 0         # triangles de maillages remplaces/supprimes, pas encore liberes
        self.mesh_version = {}
        self.materials = set()   # ids client de materiaux definis
        self.textures = set()
        self.tex_users = {}      # id texture -> ids qui la referencent (pour le journal)
        self.light_groups = set()
        self.mat_types = {}      # id materiau -> type LuxCore (pour savoir si PhotonGI sert)
        self.warned_no_caustic = False
        self.env_hidden = set()  # lumieres env invisibles a la camera (camera_visible=false)
        self.warned_shadow_visible = False
        self.have_camera = False
        self.camera_head = None  # dernier message camera (recalcule si la resolution change)
        self.cam_proj = None     # projection effective (pour DEPTH -> Z)

        # rendu
        self.session = None
        self.session_pgi = False
        self.session_engine = None
        self.session_started_at = 0.0
        self.mode = None          # None / interactive / final
        self.first_frame_at = None
        self.coverage_ok = False
        self.want_caustics = False
        self.halt_spp = 0
        self.halt_time = 0.0
        self.write_exr_path = None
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
        self.gpu_ok = True
        self.parent_pid = 0
        self.last_parent_check = 0.0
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
        if os.environ.get("LUX_SERVER_FAKE_NO_GPU") == "1":      # banc : simule une machine sans GPU
            devs = [d for d in devs if "GPU" not in d["type"]]
            self.devices = devs
        cuda = [i for i, x in enumerate(devs) if x["type"] == "CUDA_GPU"]
        gpu = cuda or [i for i, x in enumerate(devs) if x["type"] == "OPENCL_GPU"]
        self.gpu_ok = bool(gpu)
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

    def check_vram(self):
        """VRAM presque pleine : LuxCore (CUDA) ne plante pas, il passe en memoire
        systeme (« out of core ») et rend plus lentement. Mesure : 40 Mo libres sur
        24 Go -> rendu continu, aucune erreur. On le dit au client."""
        v = vram_free_mb()
        if v is None:
            return
        free, total = v
        self.measures.append({"event": "vram", "free_mb": free, "total_mb": total})
        if total and free < 0.10 * total:
            self.send_log("warn", "VRAM presque pleine (%d Mo libres sur %d) : LuxCore passe en "
                                  "memoire systeme, rendu plus lent. Fermer les autres applications "
                                  "GPU ou alleger la scene." % (free, total))

    def caustics_useful(self):
        """PhotonGI caustiques ne sert que s'il existe un materiau speculaire. Sans,
        il trace des photons jusqu'au plafond sans en garder un seul : 14,6 s de
        demarrage mesures sur une scene de 2 objets mats."""
        used = {m for m in self.obj_material.values() if m is not None}
        ok = any(self.mat_types.get(m) in CAUSTIC_MATERIALS for m in used)
        if not ok and not self.warned_no_caustic:
            self.warned_no_caustic = True
            self.send_log("info", "caustiques demandees mais aucun materiau speculaire (%s) "
                                  "dans la scene : PhotonGI non lance" % ", ".join(sorted(CAUSTIC_MATERIALS)))
        if ok:
            self.warned_no_caustic = False
        return ok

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
            opencl.outofcore.enable = 0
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
        if self.halt_time:
            c.Set(pyluxcore.Property("batch.halttime", [float(self.halt_time)]))
        outs = self.film_outputs()
        if engine == "PATHOCL":
            # couverture : on ne publie pas tant qu'un pixel n'a aucun echantillon
            outs = outs + [("SAMPLECOUNT", None, True)]
        for i, (name, oid, is_uint) in enumerate(outs):
            k = "film.outputs.%d." % (i + 2)
            c.Set(pyluxcore.Property(k + "type", name))
            # sorties entieres : LuxCore exige un nom de fichier non HDR
            c.Set(pyluxcore.Property(k + "filename", "aov%d.%s" % (i, "png" if is_uint else "exr")))
            if oid is not None:
                c.Set(pyluxcore.Property(k + "id", [oid]))
        if pgi:
            c.SetFromString("""
                path.photongi.sampler.type = METROPOLIS
                path.photongi.photon.maxcount = 4000000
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
        if not self.gpu_ok:
            raise ProtocolError("aucun GPU NVIDIA (CUDA) ni OpenCL utilisable sur cette machine : "
                                "le rendu LuxCore GPU est impossible (pilote absent ou carte occupee)")
        if self.scene.GetLightCount() == 0:
            raise ProtocolError("scene sans lumiere : ajouter au moins une lumiere au layer "
                                "(LuxCore refuse de rendre une scene sans source)")
        t = now()
        try:
            self._start_session(pgi)
        except ProtocolError:
            raise
        except Exception as e:  # noqa
            self.session = None
            self.state = "idle"
            raise ProtocolError(friendly_error(e, "demarrage du rendu LuxCore impossible"))

    def _start_session(self, pgi):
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
        self.coverage_ok = False
        self.state = "caustics" if pgi else "rendering"
        trace("session demarree, PhotonGI=%s, %.3f s" % (pgi, dt))
        self.measures.append({"event": "start", "pgi": pgi, "s": round(dt, 3)})
        self.send_status(force=True)

    # ---------------------------------------------------------------- reseau
    def send(self, header, payload=b""):
        if self.sock is None:
            if header.get("op") in ("log", "error"):
                trace(header)
            return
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
        """Rend [(entete, charge)]. Une trame au JSON invalide donne une entete
        {"op": "__bad__", "msg": ...} (erreur renvoyee, flux conserve) ; des
        longueurs absurdes levent FatalProtocolError (flux perdu)."""
        r, _, _ = select.select([self.sock], [], [], timeout)
        if r:
            for _ in range(256):           # vide ce qui est arrive (gros maillages)
                data = self.sock.recv(1 << 22)
                if not data:
                    raise ConnectionError("connexion fermee par le client")
                self.rxbuf += data
                if not select.select([self.sock], [], [], 0)[0]:
                    break
        msgs = []
        while len(self.rxbuf) >= 8:
            lh, lp = struct.unpack_from("<II", self.rxbuf, 0)
            if lh == 0 or lh > MAX_HEADER or lp > MAX_PAYLOAD:
                raise FatalProtocolError("trame illisible : entete %d octets, charge %d octets "
                                         "(max %d / %d)" % (lh, lp, MAX_HEADER, MAX_PAYLOAD))
            if len(self.rxbuf) < 8 + lh + lp:
                break
            raw = bytes(self.rxbuf[8:8 + lh])
            payload = bytes(self.rxbuf[8 + lh:8 + lh + lp])
            del self.rxbuf[:8 + lh + lp]
            try:
                head = json.loads(raw.decode("utf-8"))
                if not isinstance(head, dict) or not isinstance(head.get("op"), str):
                    raise ValueError("entete JSON sans champ 'op' chaine")
            except (ValueError, UnicodeDecodeError) as e:
                head = {"op": "__bad__", "msg": "entete illisible : %s" % e}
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
            if n < 0:
                raise ProtocolError("count negatif pour %s" % a["name"])
            nb = n * 4
            if off + nb > len(payload):
                raise ProtocolError("charge trop courte pour %s" % a["name"])
            out[a["name"]] = np.frombuffer(payload, dtype=np.dtype(dt).newbyteorder("<"),
                                           count=n, offset=off)
            off += nb
        return out

    # ---------------------------------------------------------------- shm
    # ---------------------------------------------------------------- AOV
    def parse_outputs(self, outputs):
        """outputs du render (v2.7) : "NOM" ou {"name": NOM, "id": n}. Rend la liste
        [{name, id, ch, uint, index, label}] dans l'ordre demande."""
        res = []
        ordinal = {}
        for o in outputs or []:
            if isinstance(o, str):
                o = {"name": o}
            name = str(o.get("name") or o.get("type") or "").upper()
            if name not in AOV_CHANNELS:
                raise ProtocolError("sortie %r inconnue (connues : %s)"
                                    % (name, ", ".join(sorted(AOV_CHANNELS))))
            oid = o.get("id")
            if name in AOV_NEED_ID and oid is None:
                raise ProtocolError("sortie %s : champ id obligatoire" % name)
            k = ordinal.get(name, 0)
            ordinal[name] = k + 1
            # index de GetOutput* : ordinal parmi les sorties du meme type, sauf
            # RADIANCE_GROUP ou c'est le numero de groupe
            index = int(oid) if name == "RADIANCE_GROUP" else k
            label = name if oid is None else "%s_%d" % (name, int(oid))
            res.append({"name": name, "id": None if oid is None else int(oid),
                        "ch": AOV_CHANNELS[name], "uint": name in AOV_UINT,
                        "index": index, "label": label[:31], "offset": 0, "derived": False})
        # PATHOCL n'accepte qu'UN OBJECT_ID_MASK et qu'un MATERIAL_ID_MASK par film
        # ("PathOCL supports only 1 OBJECT_ID_MASK"). Au-dela d'un, tous les masques
        # de ce type sont calcules ici depuis OBJECT_ID / MATERIAL_ID (masque net,
        # sans anticrenelage).
        for mask, src in (("OBJECT_ID_MASK", "OBJECT_ID"), ("MATERIAL_ID_MASK", "MATERIAL_ID")):
            if ordinal.get(mask, 0) > 1:
                for a in res:
                    if a["name"] == mask:
                        a["derived"] = src
                self.send_log("info", "%d %s demandes : calcules depuis %s (sans anticrenelage)"
                              % (ordinal[mask], mask, src))
        return res

    def film_outputs(self):
        """Sorties a declarer dans la config : les AOV natifs + les ID caches
        necessaires aux masques derives. Rend [(nom, id, est_entier)]."""
        outs = []
        for a in self.aovs:
            if not a["derived"]:
                outs.append((a["name"], a["id"], a["uint"]))
        native = {o[0] for o in outs}
        for src in {a["derived"] for a in self.aovs if a["derived"]}:
            if src not in native:
                outs.append((src, None, True))
        return outs

    def layout(self, n_aov, width, height):
        """(debut des tampons beauty, debut des AOV)."""
        data0 = SHM_HEADER if n_aov == 0 else (SHM_HEADER + AOV_ENTRY * n_aov + 63) // 64 * 64
        return data0, data0 + 2 * width * height * 16

    def shm_size(self, width, height, aovs):
        _data0, off = self.layout(len(aovs), width, height)
        return off + sum(width * height * a["ch"] * 4 for a in aovs)

    def open_shm(self, name, width, height):
        size = self.shm_size(width, height, self.aovs)
        if self.mm is not None:
            self.mm.close()
            self.mm = None
        try:
            self.mm = mmap.mmap(-1, size, tagname=name)
        except OSError as e:
            raise ProtocolError("mapping Local\\%s trop petit pour %dx%d + %d AOV : "
                                "required_bytes=%d (%s)" % (name, width, height, len(self.aovs), size, e))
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
        self.write_aov_table()

    def write_aov_table(self):
        """En-tete v2.7 : n_aov a l'offset 40, table a 64 (entrees de AOV_ENTRY = 48
        octets : char nom[32], uint32 canaux, uint32 reserve, uint64 offset)."""
        n = len(self.aovs)
        self.data0, off = self.layout(n, self.width, self.height)
        for i, a in enumerate(self.aovs):
            a["offset"] = off
            struct.pack_into("<32sIIQ", self.mm, SHM_HEADER + i * AOV_ENTRY,
                             a["label"].encode("ascii"), a["ch"], 0, off)
            off += self.width * self.height * a["ch"] * 4
        struct.pack_into("<I", self.mm, 40, n)

    def depth_to_z(self, d):
        """Contrat v3 : DEPTH = profondeur Z camera. LuxCore rend la distance le long
        du rayon (mesure : ecart median 0,02 %) ; en perspective z = d * cos(theta),
        theta = angle du rayon du pixel avec l'axe de visee (fenetre ecran +-1 sur
        tan(fov/2)). Orthographique : deja Z. Spherique : distance laissee telle
        quelle (pas de Z defini). Buffer dans l'ordre LuxCore (ligne du bas d'abord)."""
        cp = self.cam_proj
        if not cp or cp["kind"] != "perspective":
            return d
        W_, H_ = self.width, self.height
        w0, w1, h0, h1 = cp["win"]
        t = np.tan(np.radians(cp["fov"]) / 2)
        sx = w0 + (np.arange(W_) + 0.5) / W_ * (w1 - w0)
        sy = h0 + (np.arange(H_) + 0.5) / H_ * (h1 - h0)
        X, Y = np.meshgrid(sx * t, sy * t)
        cos = 1.0 / np.sqrt(1.0 + X * X + Y * Y)
        z = d.reshape(H_, W_) * cos
        return np.ascontiguousarray(z, dtype=np.float32).reshape(-1)

    def write_aovs(self):
        film = self.session.GetFilm()
        npx = self.width * self.height
        ids = {}
        for a in self.aovs:
            if a["derived"]:
                src = a["derived"]
                if src not in ids:
                    b = np.empty(npx, dtype=np.uint32)
                    film.GetOutputUInt(getattr(pyluxcore.FilmOutputType, src), b, 0)
                    ids[src] = b
                buf = (ids[src] == a["id"]).astype(np.float32)
                img = buf.reshape(self.height, self.width)[::-1]
                self.mm[a["offset"]:a["offset"] + img.nbytes] = img.tobytes()
                continue
            typ = getattr(pyluxcore.FilmOutputType, a["name"])
            if a["uint"]:
                buf = np.empty(npx * a["ch"], dtype=np.uint32)
                film.GetOutputUInt(typ, buf, a["index"])
                buf = buf.astype(np.float32)
            else:
                buf = np.empty(npx * a["ch"], dtype=np.float32)
                film.GetOutputFloat(typ, buf, a["index"])
                if a["name"] == "DEPTH":
                    buf = self.depth_to_z(buf)
                if a["name"] in AOV_VECTORS:
                    # repere LuxCore (Z haut) -> Clarisse (Y haut) : (x, y, z) -> (x, z, -y)
                    v = buf.reshape(-1, 3)
                    buf = np.stack([v[:, 0], v[:, 2], -v[:, 1]], axis=1).reshape(-1)
            img = buf.reshape(self.height, self.width * a["ch"])[::-1]
            self.mm[a["offset"]:a["offset"] + img.nbytes] = img.tobytes()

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
        # PATHOCL a passes lentes (PhotonGI) : vers 10 spp, une ligne sur deux pouvait
        # n'avoir encore AUCUN echantillon (67 % d'alpha nul mesure). On attend que
        # tous les pixels en aient un (sortie SAMPLECOUNT) ; ensuite c'est acquis
        # pour la session.
        if self.session_engine == "PATHOCL" and not self.coverage_ok:
            sc = np.empty(self.width * self.height, dtype=np.uint32)
            self.session.GetFilm().GetOutputUInt(pyluxcore.FilmOutputType.SAMPLECOUNT, sc, 0)
            if int(sc.min()) == 0:
                if not force:
                    return
            else:
                self.coverage_ok = True
        # 1re image d'une session : brute. L'initialisation du debruiteur OptiX
        # (par film, donc par session) coute 0,5 a 1,3 s ; on montre d'abord l'image
        # brute, le debruitage arrive a la publication suivante. En final on paie
        # l'init : l'image finale doit etre la bonne.
        first = self.last_published_spp < 0
        denoise = spp < DENOISE_BELOW_SPP and (not first or self.mode == "final")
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
        # AOV d'abord (seulement s'ils sont demandes) : le frame incremente a la fin
        # couvre beauty et AOV
        if self.aovs:
            self.write_aovs()
        if self.env_hidden:
            px = self.pixbuf.reshape(-1, 4)
            px[:, :3] *= px[:, 3:4]
        # LuxCore : premiere ligne = bas. Contrat : premiere ligne = haut.
        img = self.pixbuf.reshape(self.height, self.width * 4)[::-1]
        back = 1 - self.front
        off = self.data0 + back * self.width * self.height * 16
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

    def finish_final(self, spp, el):
        """Fin d'un rendu final : publication forcee (beauty + AOV, frame en dernier),
        EXR si demande, puis status done."""
        t = now()
        self.publish(force=True)
        t_exr = None
        if self.write_exr_path:
            t1 = now()
            try:
                self.write_exr(self.write_exr_path)
                t_exr = round(now() - t1, 3)
                self.send_log("info", "EXR ecrit : %s" % self.write_exr_path)
            except Exception as e:  # noqa
                trace(traceback.format_exc())
                self.send_error("render", friendly_error(e, "ecriture EXR %s impossible" % self.write_exr_path))
        self.state = "done"
        self.measures.append({"event": "done", "spp": spp, "elapsed": round(el, 3),
                              "publish_s": round(now() - t, 3), "exr_s": t_exr})
        self.send_status(force=True)

    def write_exr(self, path):
        """EXR lineaire multicanal (decision de Romain : tout en EXR). Beauty en
        R, G, B, A (half) ; chaque AOV en couche nommee <label>.<canal>, half pour
        la couleur, float pour profondeur, position, normales, ID et UV. Lignes du
        haut en premier, valeurs telles que publiees dans la memoire partagee."""
        import OpenEXR
        H, W = self.height, self.width
        front = struct.unpack_from("<I", self.mm, 20)[0] & 1
        off = self.data0 + front * W * H * 16
        beauty = np.frombuffer(self.mm, dtype=np.float32, count=W * H * 4, offset=off).reshape(H, W, 4)
        ch = {}
        for i, c in enumerate("RGBA"):
            ch[c] = np.ascontiguousarray(beauty[:, :, i]).astype(np.float16)
        for a in self.aovs:
            n = a["ch"]
            buf = np.frombuffer(self.mm, dtype=np.float32, count=W * H * n, offset=a["offset"]).reshape(H, W, n)
            name = a["name"]
            exact = (name in ("DEPTH", "POSITION", "OBJECT_ID", "MATERIAL_ID", "UV")
                     or "NORMAL" in name)
            if name in AOV_VECTORS:
                comps = "XYZ"
            elif name == "DEPTH":
                comps = "Z"
            elif name == "UV":
                comps = "UV"
            elif n == 1:
                comps = "Y"
            else:
                comps = "RGBA"[:n]
            for i in range(n):
                arr = np.ascontiguousarray(buf[:, :, i])
                ch["%s.%s" % (a["label"], comps[i])] = arr.astype(np.float32 if exact else np.float16)
        header = {"compression": OpenEXR.ZIP_COMPRESSION, "type": OpenEXR.scanlineimage}
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        tmp = path + ".part"
        with OpenEXR.File(header, ch) as f:
            f.write(tmp)
        os.replace(tmp, path)          # jamais d'EXR a moitie ecrit a l'emplacement final

    # ---------------------------------------------------------------- conversion
    def lux_matrix(self, m):
        """16 f64 Clarisse (lignes de get_item, translation en (i,3)) -> liste 16
        LuxCore (colonnes), apres passage en Z-haut."""
        if not isinstance(m, (list, tuple)) or len(m) != 16:
            raise ProtocolError("matrice : 16 nombres attendus")
        M = np.array(m, dtype=np.float64).reshape(4, 4)
        if not np.isfinite(M).all():
            raise ProtocolError("matrice avec NaN ou infini")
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
                self.send_log("error", friendly_error(e, "edition refusee par LuxCore") +
                              " -- nouvelle session")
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

    def resolve_ref(self, v, owner):
        """{"tex": id} -> nom LuxCore de la texture, {"mat": id} -> du materiau
        (contrat v2.2 ; "mat" pour mix/twosided). Reference inconnue -> None."""
        if "tex" in v:
            cid, want = v["tex"], ("texture",)
        elif "mat" in v:
            cid, want = v["mat"], ("material",)
        else:
            raise ProtocolError("valeur objet inconnue %r dans %s" % (v, owner))
        if self.kind.get(cid) not in want:
            self.send_log("warn", "%s : %s %r inconnu(e) (envoyer %s avant) : propriete ignoree"
                          % (owner, want[0], cid, want[0]))
            return None
        if want[0] == "texture":
            self.tex_users.setdefault(cid, set()).add(owner)
        return self.ids[cid]

    def lux_props_from_dict(self, prefix, props, owner="?"):
        p = pyluxcore.Properties()
        for k, v in props.items():
            name = prefix + k
            if isinstance(v, bool):
                v = int(v)
            if isinstance(v, dict):
                v = self.resolve_ref(v, owner)
                if v is None:
                    continue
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
        if not isinstance(cid, str):
            raise ProtocolError("%r : material doit etre un id (chaine) ou null" % obj_cid)
        if cid not in self.materials:
            self.send_log("info" if cid is None else "warn",
                          "materiau %r inconnu pour %r : gris par defaut" % (cid, obj_cid))
            return DEFAULT_MATERIAL
        return self.ids[cid]

    def define_mesh(self, cid, sname, head, payload, face_minus_z=False):
        A = self.arrays(head, payload)
        if "points" not in A or "triangles" not in A:
            raise ProtocolError("mesh sans points/triangles")
        pts = A["points"].reshape(-1, 3).astype(np.float32)
        tris = A["triangles"].reshape(-1, 3).astype(np.uint32)
        if tris.size and int(tris.max()) >= len(pts):
            raise ProtocolError("indice de triangle hors limites")
        if A["points"].size % 3 or A["triangles"].size % 3:
            raise ProtocolError("points/triangles : nombre de valeurs non multiple de 3")
        if len(tris) == 0:
            raise ProtocolError("maillage %r sans triangle" % cid)
        bad = ~np.isfinite(pts)
        if bad.any():
            pts = np.where(bad, 0.0, pts).astype(np.float32)
            self.send_log("warn", "%r : %d coordonnees NaN/infinies remplacees par 0" % (cid, int(bad.sum())))
        nrm = A["normals"].reshape(-1, 3).astype(np.float32) if "normals" in A else None
        uvs = A["uvs"].reshape(-1, 2).astype(np.float32) if "uvs" in A else None
        if nrm is not None and not np.isfinite(nrm).all():
            self.send_log("warn", "normales ignorees pour %r : NaN/infinies" % cid)
            nrm = None
        if uvs is not None and not np.isfinite(uvs).all():
            uvs = np.nan_to_num(uvs, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
        if nrm is not None and len(nrm) != len(pts):
            self.send_log("warn", "normales ignorees pour %r : %d != %d sommets" % (cid, len(nrm), len(pts)))
            nrm = None
        if uvs is not None and len(uvs) != len(pts):
            self.send_log("warn", "uvs ignores pour %r : %d != %d sommets" % (cid, len(uvs), len(pts)))
            uvs = None
        if face_minus_z and len(pts) and float(np.abs(pts[:, 2]).max()) < 1e-6 and len(tris):
            a, b, c = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
            nz = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
            flip = nz > 0
            if flip.any():
                tris = tris.copy()
                tris[flip] = tris[flip][:, [0, 2, 1]]
        self.ram_guard(0, len(tris) - self.tri_count.get(cid, 0), "maillage %r" % cid)
        self.orphan_tris += self.tri_count.get(cid, 0)       # l'ancienne version devient orpheline
        self.tri_count[cid] = len(tris)
        v = self.mesh_version.get(cid, 0) + 1
        self.mesh_version[cid] = v
        mname = "%s_m%d" % (sname, v)
        try:
            # numpy direct (DefineMesh n'accepte que des listes : 1,7 s de conversion
            # pour 2 M de triangles)
            self.scene.DefineMeshExt(mname, np.ascontiguousarray(pts, np.float32),
                                     np.ascontiguousarray(tris, np.uint32),
                                     None if nrm is None else np.ascontiguousarray(nrm, np.float32),
                                     None if uvs is None else [np.ascontiguousarray(uvs, np.float32)],
                                     None, None)
        except TypeError:
            self.scene.DefineMesh(mname,
                                  [tuple(x) for x in pts.tolist()],
                                  [tuple(x) for x in tris.tolist()],
                                  None if nrm is None else [tuple(x) for x in nrm.tolist()],
                                  None if uvs is None else [tuple(x) for x in uvs.tolist()],
                                  None, None)
        return mname

    def material_for(self, mat_cid, vis, obj_cid):
        """Nom LuxCore du materiau d'un objet. visibility (v2.6) : seul `camera` a un
        equivalent LuxCore (camerainvisible, pose par l'appelant). reflections,
        refractions, gi, shadows : AUCUN effet dans LuxCore 2.11 -- mesure sur GPU,
        visibility.indirect.{specular,glossy,diffuse}.enable = 0 sur le materiau
        laisse le reflet d'un objet dans un miroir identique. Avertissement, une fois."""
        if vis:
            off = sorted(k for k in ("reflections", "refractions", "gi", "shadows") if vis.get(k) is False)
            new = [k for k in off if k not in self.warned_vis]
            if new:
                self.warned_vis.update(new)
                self.send_log("warn", "visibility %s=false ignore : LuxCore 2.11 n'a pas de reglage "
                                      "par objet (seul camera est traduit)" % "/".join(new))
        return self.material_name(mat_cid, obj_cid)

    def wrap_subdiv(self, mname, head):
        """mesh/shape.subdiv (entier) : forme LuxCore 'subdiv' sur la cage recue."""
        lvl = head.get("subdiv")
        if not lvl:
            return mname
        lvl = int(lvl)
        if lvl < 0 or lvl > 6:
            raise ProtocolError("subdiv %r hors de [0, 6]" % head.get("subdiv"))
        sd = mname + "_sd%d" % lvl
        p = pyluxcore.Properties()
        p.Set(pyluxcore.Property("scene.shapes.%s.type" % sd, "subdiv"))
        p.Set(pyluxcore.Property("scene.shapes.%s.source" % sd, mname))
        p.Set(pyluxcore.Property("scene.shapes.%s.maxlevel" % sd, [lvl]))
        self.scene.Parse(p)
        return sd

    def cleanup_meshes(self):
        """RemoveUnusedMeshes effacerait une forme pas encore utilisee par un
        ensemble d'instances : on ne l'appelle que si toutes le sont.
        Ni tant qu'un objet a des cles de mouvement : LuxCore enveloppe alors son
        maillage dans un maillage « en mouvement », et RemoveUnusedMeshes detruit
        le maillage d'origine encore reference -> OptiX lit de la memoire liberee
        (CUDA 700, processus tue en 0xC0000409 ; trouve par la session layer,
        native/tests/luxcore_layer_mb_repro.py). Les anciennes versions de
        maillage restent alors en memoire jusqu'a ce qu'il n'y ait plus de flou."""
        if self.motion_objects or self.orphan_tris <= 0:
            return
        # RemoveUnusedMeshes parcourt TOUS les objets : 1,2 a 15 s avec 10^6
        # instances (mesure). Sur une grosse scene, on attend d'avoir assez a
        # liberer (~512 Mo) pour que ca vaille le cout.
        if self.total_instances > 100000 and self.orphan_tris * 260 < 512e6:
            return
        used = {st["shape"] for st in self.inst_sets.values()}
        if all(sc in used for sc in self.shapes):
            self.scene.RemoveUnusedMeshes()
            self.orphan_tris = 0

    # ---------------------------------------------------------------- formes et instances
    def op_shape(self, head, payload):
        cid = head["id"]
        s = self.sid(cid, "shape")
        mname = self.define_mesh(cid, s, head, payload)
        self.shapes[cid] = self.wrap_subdiv(mname, head)
        self.kind[cid] = "shape"
        self.after_shape_change(cid)

    # ---------------------------------------------------------------- groupes
    def op_group(self, head, payload):
        """op `group` (docs/contract-changes.md, etude mega-scenes par. 7) :
        {id, members: [{shape, count}], arrays: [matrices f32 16 x somme(count)]}.
        Forme LuxCore `group` : ses membres (formes ou groupes) sont FUSIONNES en un
        maillage au Parse ; les objets qui y pointent (op `instances`) en sont de
        vraies instances. Matrices des membres RELATIVES au groupe, en repere
        Clarisse : le groupe vit dans l'espace local de l'objet qui le porte, et
        seule la matrice de cet objet passe en Z haut (sinon double conversion)."""
        cid = head["id"]
        members = head.get("members")
        if not isinstance(members, list) or not members:
            raise ProtocolError("group %r : 'members' doit etre une liste non vide" % cid)
        A = self.arrays(head, payload)
        if "matrices" not in A:
            raise ProtocolError("group %r sans tableau 'matrices'" % cid)
        flat = A["matrices"]
        total = 0
        fused = 0
        plan = []
        for m in members:
            sc, cnt = m.get("shape"), int(m.get("count", 0))
            if cnt <= 0:
                raise ProtocolError("group %r : count %r invalide pour %r" % (cid, m.get("count"), sc))
            if sc == cid or self.group_depends_on(sc, cid):
                raise ProtocolError("group %r : cycle (%r contient deja %r)" % (cid, sc, cid))
            if sc not in self.shapes:
                raise ProtocolError("group %r : forme ou groupe %r inconnu (envoyer avant)" % (cid, sc))
            plan.append((sc, cnt))
            total += cnt
            fused += cnt * self.tri_count.get(sc, 0)
        if flat.size != 16 * total:
            raise ProtocolError("group %r : %d valeurs de matrices pour %d membres (16 chacun)"
                                % (cid, flat.size, total))
        Mx = flat.reshape(-1, 4, 4)
        if not np.isfinite(Mx).all():
            raise ProtocolError("group %r : matrices avec NaN ou infini" % cid)
        # LuxCore attend des colonnes : transposee seule, PAS de passage en Z haut
        cols = np.ascontiguousarray(np.transpose(Mx, (0, 2, 1)).reshape(-1, 16), dtype=np.float32)
        self.ram_guard(0, fused - self.tri_count.get(cid, 0), "group %r (%d triangles fusionnes)" % (cid, fused))
        self.sid(cid, "group")
        self.groups[cid] = {"plan": plan, "cols": cols}
        self.tri_count[cid] = fused
        self.define_group(cid)
        self.kind[cid] = "group"
        self.after_shape_change(cid)

    def define_group(self, cid):
        g = self.groups[cid]
        s = self.ids[cid]
        v = self.mesh_version.get(cid, 0) + 1
        self.mesh_version[cid] = v
        name = "%s_grp%d" % (s, v)
        pre = "scene.shapes.%s." % name
        p = pyluxcore.Properties()
        p.Set(pyluxcore.Property(pre + "type", "group"))
        i = 0
        for sc, cnt in g["plan"]:
            member = self.shapes[sc]
            for _ in range(cnt):
                p.Set(pyluxcore.Property("%s%d.shape" % (pre, i), member))
                p.Set(pyluxcore.Property("%s%d.transformation" % (pre, i), g["cols"][i].tolist()))
                i += 1
        t = now()
        self.scene.Parse(p)
        self.measures.append({"event": "group", "id": cid, "membres": i,
                              "triangles_fusionnes": self.tri_count.get(cid, 0), "parse_s": round(now() - t, 3)})
        self.shapes[cid] = name

    def group_depends_on(self, sc, target, seen=None):
        """Vrai si le groupe sc contient (directement ou non) target."""
        g = self.groups.get(sc)
        if not g:
            return False
        seen = seen or set()
        if sc in seen:
            return False
        seen.add(sc)
        for m, _ in g["plan"]:
            if m == target or self.group_depends_on(m, target, seen):
                return True
        return False

    def after_shape_change(self, cid):
        """Une forme ou un groupe a change : les groupes qui le contiennent sont
        refusionnes (LuxCore a fige la fusion au Parse), puis les ensembles
        d'instances concernes sont reconstruits."""
        for gid in [g for g in self.groups if g != cid and any(m == cid for m, _ in self.groups[g]["plan"])]:
            self.tri_count[gid] = sum(n * self.tri_count.get(m, 0) for m, n in self.groups[gid]["plan"])
            self.define_group(gid)
            self.after_shape_change(gid)
        for scid, st in list(self.inst_sets.items()):
            if st["shape"] == cid:
                self.build_set(scid, st)
        self.cleanup_meshes()

    def lux_matrices(self, flat):
        """N matrices Clarisse (lignes, 16 f32 chacune) -> tableau (N, 16) LuxCore."""
        if flat.size % 16 or flat.size == 0:
            raise ProtocolError("matrices : 16·N valeurs attendues (N >= 1), recu %d" % flat.size)
        Mx = flat.reshape(-1, 4, 4)
        if not np.isfinite(Mx).all():
            raise ProtocolError("matrices avec NaN ou infini")
        # C4 (Y haut -> Z haut) n'est qu'une permutation de lignes avec un signe :
        # L = C4 @ M  ->  ligne0 = M0, ligne1 = -M2, ligne2 = M1, ligne3 = M3.
        # En float32 et sans einsum : 10^7 matrices en ~1 s au lieu de 6,7 s (mesure).
        # Puis transposee (format colonne de LuxCore) : out[n, 4*j + i] = L[n, i, j].
        out = np.empty((Mx.shape[0], 4, 4), dtype=np.float32)
        out[:, :, 0] = Mx[:, 0, :]
        out[:, :, 1] = -Mx[:, 2, :]
        out[:, :, 2] = Mx[:, 1, :]
        out[:, :, 3] = Mx[:, 3, :]
        return out.reshape(-1, 16)

    def op_instances(self, head, payload):
        cid = head["id"]
        prev = self.inst_sets.get(cid, {})
        shape = head.get("shape", prev.get("shape"))
        if shape not in self.shapes:
            raise ProtocolError("instances %r : forme %r inconnue (envoyer 'shape' avant)" % (cid, shape))
        t_in = now()
        A = self.arrays(head, payload)
        if "matrices" not in A:
            raise ProtocolError("instances %r sans tableau 'matrices'" % cid)
        n = A["matrices"].size // 16
        # garde-fou RAM AVANT toute conversion ou construction (etude mega-scenes n. 4)
        self.ram_guard(n - len(prev.get("matrices", ())), 0, "instances %r" % cid)
        st = {"shape": shape,
              "material": head["material"] if "material" in head else prev.get("material"),
              "visibility": head["visibility"] if "visibility" in head else prev.get("visibility"),
              "oid": head["object_id"] if "object_id" in head else prev.get("oid"),
              "matrices": self.lux_matrices(A["matrices"])}
        self.sid(cid, "instances")
        t = now()
        t_conv = t - t_in
        rebuilt = self.build_set(cid, st)
        t_build = now() - t
        t1 = now()
        self.measures.append({"event": "instances", "id": cid, "n": int(n), "blocs_refaits": rebuilt[0],
                              "blocs": rebuilt[1], "deplacees": self.last_updated,
                              "conversion_s": round(t_conv, 3),
                              "construction_s": round(t_build, 3), "nettoyage_s": round(now() - t1, 3)})

    def block_names(self, b):
        """Noms LuxCore d'un bloc, generes a la demande (plus de liste de 10^7 noms)."""
        return [b["tpl"]] + ["%s%d" % (b["prefix"], i) for i in range(b["count"] - 1)]

    def build_set(self, cid, st, force=False):
        """Ensemble d'instances PAR BLOCS de INSTANCE_BLOCK matrices : chaque bloc
        = un objet modele + (taille - 1) copies par DuplicateObject. Une edition ne
        refait que les blocs dont les matrices ont change ; forme, materiau,
        visibilite ou id changes (ou force) -> tous. Rend (blocs refaits, blocs)."""
        old = self.inst_sets.get(cid) or {}
        mats = st["matrices"]
        n = len(mats)
        B = INSTANCE_BLOCK
        nb = (n + B - 1) // B
        same_look = (not force and old and old.get("shape") == st["shape"]
                     and old.get("material") == st["material"] and old.get("visibility") == st["visibility"]
                     and old.get("oid") == st["oid"] and old.get("shape_name") == self.shapes[st["shape"]])
        old_blocks = old.get("blocks", []) if old else []
        old_mats = old.get("matrices") if old else None
        s = self.ids[cid]
        matname = self.material_for(st["material"], st["visibility"], cid)
        oid = st["oid"]
        if oid is None:
            oid = zlib.crc32(cid.encode("utf-8")) & 0x7FFFFFFF
        vis = st["visibility"] or {}
        blocks, todo_delete, rebuilt, updated = [], [], 0, 0
        for k in range(nb):
            a0, a1 = k * B, min(n, (k + 1) * B)
            ob = old_blocks[k] if k < len(old_blocks) else None
            if same_look and ob is not None and ob["a0"] == a0 and ob["a1"] == a1:
                diff = np.nonzero(np.any(old_mats[a0:a1] != mats[a0:a1], axis=1))[0]
                if len(diff) == 0:
                    blocks.append(ob)             # bloc inchange : rien a faire
                    continue
                if len(diff) <= UPDATE_IN_PLACE_MAX * (a1 - a0):
                    # peu d'instances bougent : on deplace les objets existants
                    for i in diff:
                        name = ob["tpl"] if i == 0 else "%s%d" % (ob["prefix"], i - 1)
                        self.scene.UpdateObjectTransformation(name, mats[a0 + i].tolist())
                    blocks.append(ob)
                    updated += len(diff)
                    continue
            if ob is not None:
                todo_delete.append(ob)
            v = self.inst_version.get(cid, 0) + 1
            self.inst_version[cid] = v
            prefix = "%s_g%d_" % (s, v)
            tpl = prefix + "t"
            p = self.object_props(tpl, self.shapes[st["shape"]], matname, [float(x) for x in mats[a0]])
            p.Set(pyluxcore.Property("scene.objects.%s.id" % tpl, [int(oid)]))
            if vis.get("camera") is False:
                p.Set(pyluxcore.Property("scene.objects.%s.camerainvisible" % tpl, [1]))
            self.scene.Parse(p)
            cnt = a1 - a0
            if cnt > 1:
                self.scene.DuplicateObject(tpl, prefix, cnt - 1, np.ascontiguousarray(mats[a0 + 1:a1].reshape(-1)),
                                           np.full(cnt - 1, int(oid), dtype=np.uint32))
            blocks.append({"tpl": tpl, "prefix": prefix, "count": cnt, "a0": a0, "a1": a1})
            rebuilt += 1
        todo_delete += old_blocks[nb:]            # l'ensemble a raccourci
        for ob in todo_delete:
            self.scene.DeleteObjects(self.block_names(ob))
        st["blocks"] = blocks
        st["shape_name"] = self.shapes[st["shape"]]
        self.inst_sets[cid] = st
        self.kind[cid] = "instances"
        self.total_instances = sum(len(x["matrices"]) for x in self.inst_sets.values())
        self.last_updated = updated
        return rebuilt, nb

    # ---------------------------------------------------------------- garde-fou RAM
    def ram_guard(self, add_instances, add_tris, what):
        """Etude mega-scenes (docs/megascenes-luxcore.md par. 2 et 5 n. 4) : RAM du
        serveur ~ 3,3 Ko x instances + 260 o x triangles uniques + 2,3 Go. Si ce
        qu'il faudrait EN PLUS de ce que le serveur tient deja depasse la RAM
        physique libre (moins 1 Go de marge), refus clair au lieu de faire paginer
        la machine (a 10^7 instances : 33 Go)."""
        inst = self.total_instances + add_instances
        tris = sum(self.tri_count.values()) + add_tris
        est = 3.3e3 * inst + 260.0 * tris + 2.3e9
        free, private = ram_state()
        if free is None:
            return
        need = est - private
        if need > free - 1.0e9:
            raise ProtocolError(
                "scene trop grande pour LuxCore : %s refuse -- %d instances et %d triangles uniques "
                "demanderaient ~%.1f Go de RAM au serveur, %.1f Go libres (le serveur en tient %.1f). "
                "Reduire la densite du scatterer, decouper la scene en layers, ou rendre avec le "
                "moteur natif de Clarisse." % (what, inst, tris, est / 1e9, free / 1e9, private / 1e9))

    def mesh_world_area(self, head, payload, matrix):
        """Aire en unites monde du maillage d'un message (points, triangles, matrice)."""
        A_ = self.arrays(head, payload)
        if "points" not in A_ or "triangles" not in A_:
            raise ProtocolError("maillage sans points/triangles")
        pts = A_["points"].reshape(-1, 3).astype(np.float64)
        tri = A_["triangles"].reshape(-1, 3).astype(np.int64)
        if tri.size and (int(tri.max()) >= len(pts)):
            raise ProtocolError("indice de triangle hors limites")
        M = np.array(matrix, dtype=np.float64).reshape(4, 4)[:3, :3]
        w = pts @ M.T
        a, b, c = w[tri[:, 0]], w[tri[:, 1]], w[tri[:, 2]]
        return float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())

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
            self.motion_objects.discard(cid)
            self.orphan_tris += self.tri_count.pop(cid, 0)
        elif k == "light":
            self.scene.DeleteLight(s)
            self.env_hidden.discard(cid)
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
        elif k == "instances":
            st = self.inst_sets.pop(cid, None)
            for b in (st or {}).get("blocks", []):
                self.scene.DeleteObjects(self.block_names(b))
            self.total_instances = sum(len(x["matrices"]) for x in self.inst_sets.values())
        elif k in ("shape", "group"):
            users = [sc for sc, st in self.inst_sets.items() if st["shape"] == cid]
            users += [g for g in self.groups if any(m == cid for m, _ in self.groups[g]["plan"])]
            if users:
                raise ProtocolError("forme ou groupe %r encore utilise par %s : les supprimer avant"
                                    % (cid, users[:3]))
            self.shapes.pop(cid, None)
            self.groups.pop(cid, None)
            self.orphan_tris += self.tri_count.pop(cid, 0)
        self.cleanup_meshes()
        # PAS de RemoveUnusedMaterials/Textures : ils retiraient de LuxCore un materiau
        # encore defini cote serveur des qu'aucun objet ne l'utilisait a cet instant
        # (« Unknown material » au mesh suivant : trouve par geo_check.py).
        del self.kind[cid]
        if k in ("object", "material"):
            self.obj_vis.pop(cid, None)
        return True

    def op_mesh(self, head, payload):
        cid = head["id"]
        s = self.sid(cid, "object")
        mname = self.wrap_subdiv(self.define_mesh(cid, s, head, payload), head)
        lm = self.lux_matrix(head["matrix"])
        self.obj_material[cid] = head.get("material")
        self.obj_matrix[cid] = lm
        vis = head.get("visibility")
        self.obj_vis[cid] = vis
        matname = self.material_for(head.get("material"), vis, cid)
        self.obj_shape[cid] = (mname, matname)
        p = self.object_props(s, mname, matname, lm)
        self.object_motion(p, s, head.get("motion"))
        if head.get("motion"):
            self.motion_objects.add(cid)
        else:
            self.motion_objects.discard(cid)
        # visibilites (v2.7) : LuxCore 2.11 sait cacher un objet a la camera
        # (scene.objects.<n>.camerainvisible) ; pas d'equivalent par objet pour les ombres.
        # camera_invisible : alias propose par docs/clarisse-render-aov.md.
        cv = head.get("camera_visible")
        if cv is None and "camera_invisible" in head:
            cv = not head["camera_invisible"]
        if cv is None and vis and "camera" in vis:
            cv = bool(vis["camera"])
        extra = {}
        if cv is not None:
            extra["camerainvisible"] = 0 if cv else 1
        if head.get("shadow_visible") is False and not self.warned_shadow_visible:
            self.warned_shadow_visible = True
            self.send_log("warn", "shadow_visible=false ignore : LuxCore n'a pas de reglage par "
                                  "objet (voir contract-changes)")
        if head.get("object_id") is not None:
            extra["id"] = int(head["object_id"])
        # garde pour les redefinitions (xform avec motion) : sinon id et visibilite
        # seraient perdus (vu : masque OBJECT_ID vide apres un xform avec motion)
        self.obj_extra[cid] = extra
        for k, v in extra.items():
            p.Set(pyluxcore.Property("scene.objects.%s.%s" % (s, k), [v]))
        self.scene.Parse(p)
        self.kind[cid] = "object"
        self.cleanup_meshes()

    def op_xform(self, head):
        cid = head["id"]
        if self.kind.get(cid) not in ("object", "area"):
            if self.kind.get(cid) == "light":
                raise ProtocolError("xform sur une lumiere %r : renvoyer 'light'" % cid)
            if self.kind.get(cid) == "instances":
                raise ProtocolError("xform sur l'ensemble d'instances %r : renvoyer 'instances' avec les matrices" % cid)
            raise ProtocolError("xform sur un id inconnu %r" % cid)
        lm = self.lux_matrix(head["matrix"])
        self.obj_matrix[cid] = lm
        if head.get("motion") and self.kind.get(cid) == "object":
            # flou de bouge : UpdateObjectTransformation ne porte pas de cles, on
            # redefinit l'objet (meme forme, meme materiau)
            s = self.ids[cid]
            mname, matname = self.obj_shape[cid]
            p = self.object_props(s, mname, matname, lm)
            self.object_motion(p, s, head["motion"])
            self.motion_objects.add(cid)
            for k, v in self.obj_extra.get(cid, {}).items():
                p.Set(pyluxcore.Property("scene.objects.%s.%s" % (s, k), [v]))
            self.scene.Parse(p)
            return
        self.scene.UpdateObjectTransformation(self.ids[cid], lm)

    def object_motion(self, p, s, motion):
        """motion : [{time, matrix}, ...] (docs/clarisse-render-aov.md par. 8.4) ->
        scene.objects.<s>.motion.N.{time,transformation}. Les temps sont ceux de
        l'obturateur de la camera (shutter_open/close)."""
        if not motion:
            return
        for i, k in enumerate(sorted(motion, key=lambda k: float(k["time"]))):
            p.Set(pyluxcore.Property("scene.objects.%s.motion.%d.time" % (s, i), [float(k["time"])]))
            p.Set(pyluxcore.Property("scene.objects.%s.motion.%d.transformation" % (s, i),
                                     self.lux_matrix(k["matrix"])))

    def screen_window_base(self):
        """Fenetre ecran par defaut de LuxCore : +-1 sur le plus grand cote."""
        w, h = max(self.width, 1), max(self.height, 1)
        if w >= h:
            return [-1.0, 1.0, -h / w, h / w]
        return [-w / h, w / h, -1.0, 1.0]

    def op_camera(self, head):
        """Contrat v1 + v2.5 : kind, ortho_width, fstop/focus_distance/lens_radius,
        blades, screen_window, shutter_open/close + matrix_close, clip_near/far."""
        self.camera_head = dict(head)
        m = head["matrix"]
        orig = self.world_point(m, (0, 0, 0))[:3]
        fwd = self.world_dir(m, (0, 0, -1))
        up = self.world_dir(m, (0, 1, 0))
        hfov = float(head.get("fov_deg", 50.0))
        kind = head.get("kind", "perspective")
        # LuxCore : fieldofview porte sur le plus GRAND cote de l'image (mesure par
        # la session layer contre Clarisse, et par luxcore/tests/camera_check.py).
        # Paysage : l'horizontal tel quel ; portrait : converti vers la hauteur.
        if self.height > self.width > 0:
            t = np.tan(np.radians(hfov) / 2) * self.height / self.width
            fov = float(np.degrees(2 * np.arctan(t)))
        else:
            fov = hfov
        P = "scene.camera."
        p = pyluxcore.Properties()
        if kind == "environment":            # nom de docs/clarisse-render-aov.md
            kind = "spherical"
        lux_type = {"perspective": "perspective", "orthographic": "orthographic",
                    "spherical": "environment"}.get(kind)
        if lux_type is None:
            self.send_log("warn", "camera %r non geree par LuxCore : perspective" % kind)
            lux_type, kind = "perspective", "perspective"
        p.Set(pyluxcore.Property(P + "type", lux_type))
        p.Set(pyluxcore.Property(P + "lookat.orig", [float(x) for x in orig]))
        p.Set(pyluxcore.Property(P + "lookat.target", [float(x) for x in orig + fwd]))
        p.Set(pyluxcore.Property(P + "up", [float(x) for x in up]))
        if kind == "perspective":
            p.Set(pyluxcore.Property(P + "fieldofview", [fov]))
        # fenetre ecran : base +-1 sur le grand cote ; ortho -> en unites monde
        win = self.screen_window_base()
        if kind == "orthographic":
            ow = float(head.get("ortho_width", 10.0))
            win = [x * ow / 2 for x in win]
        sw = head.get("screen_window")
        if sw is not None:
            sw = [float(x) for x in sw]
            if len(sw) == 2:
                # decalage de film en fraction de la largeur / hauteur de l'image
                dx = sw[0] * (win[1] - win[0])
                dy = sw[1] * (win[3] - win[2])
                win = [win[0] + dx, win[1] + dx, win[2] + dy, win[3] + dy]
            elif len(sw) == 4:
                win = sw          # fenetre LuxCore explicite
            else:
                raise ProtocolError("screen_window : 2 (decalage) ou 4 valeurs")
        if kind != "spherical":
            p.Set(pyluxcore.Property(P + "screenwindow", win))
        elif head.get("environment_deg") is not None:
            p.Set(pyluxcore.Property(P + "environment.degrees", [float(head["environment_deg"])]))
        self.cam_proj = {"kind": kind, "fov": fov, "win": list(win)}
        near = head.get("clip_near", head.get("near"))
        far = head.get("clip_far", head.get("far"))
        if near is not None:
            p.Set(pyluxcore.Property(P + "cliphither", [float(near)]))
        if far is not None:
            p.Set(pyluxcore.Property(P + "clipyon", [float(far)]))
        # profondeur de champ (perspective) : lens_radius explicite, sinon tire de
        # fstop avec une focale equivalente 36 mm de large (unites = metres).
        if kind == "perspective":
            lr = head.get("lens_radius")
            if lr is None and head.get("fstop"):
                focal_m = 0.018 / np.tan(np.radians(hfov) / 2)
                lr = focal_m / (2.0 * float(head["fstop"]))
            if lr:
                p.Set(pyluxcore.Property(P + "lensradius", [float(lr)]))
                fd = head.get("focus_distance")
                if fd is not None:
                    p.Set(pyluxcore.Property(P + "focaldistance", [float(fd)]))
                    p.Set(pyluxcore.Property(P + "autofocus.enable", [0]))
                if head.get("blades"):
                    p.Set(pyluxcore.Property(P + "bokeh.blades", [int(head["blades"])]))
        # obturateur et flou de bouge camera
        so, sc = head.get("shutter_open"), head.get("shutter_close")
        if so is not None and sc is not None:
            p.Set(pyluxcore.Property(P + "shutteropen", [float(so)]))
            p.Set(pyluxcore.Property(P + "shutterclose", [float(sc)]))
            keys = head.get("motion")
            if not keys and head.get("matrix_close") is not None:
                keys = [{"time": so, "matrix": m}, {"time": sc, "matrix": head["matrix_close"]}]
            if keys:
                # LuxCore : scene.camera.motion.N.{time,transformation} = camera -> monde
                # (matrice LuxCore de la camera, non inversee), par-dessus le lookat
                # neutre (orig 0, cible -Z, haut +Y).
                p.Set(pyluxcore.Property(P + "lookat.orig", [0.0, 0.0, 0.0]))
                p.Set(pyluxcore.Property(P + "lookat.target", [0.0, 0.0, -1.0]))
                p.Set(pyluxcore.Property(P + "up", [0.0, 1.0, 0.0]))
                keys = sorted(keys, key=lambda k: float(k["time"]))
                for i, (t, mm) in enumerate((k["time"], k["matrix"]) for k in keys):
                    L = np.array(self.lux_matrix(mm)).reshape(4, 4).T
                    Wc = np.linalg.inv(L) if CAMERA_MOTION_INVERT else L
                    p.Set(pyluxcore.Property(P + "motion.%d.time" % i, [float(t)]))
                    p.Set(pyluxcore.Property(P + "motion.%d.transformation" % i,
                                             [float(x) for x in Wc.T.reshape(16)]))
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
        gain = [inten * light_calibration(kind)] * 3
        group = head.get("group")
        if group is not None:
            group = int(group)
            self.light_groups.add(group)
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
            # LuxCore n'a pas de visibilite camera pour une lumiere d'environnement :
            # comme le « film transparent » de BlendLuxCore (PREMULTIPLY_ALPHA), le
            # beauty publie est multiplie par l'alpha (fond noir, alpha 0)
            if head.get("camera_visible") is False:
                self.env_hidden.add(cid)
            else:
                self.env_hidden.discard(cid)
        elif kind == "area":
            # Clarisse (LightPhysicalPlane) emet un FLUX fixe : meme eclairage pour
            # 4 m2 et 16 m2 (mesure de la session layer). L'emission LuxCore est une
            # radiance : on la divise par l'aire monde du maillage recu (echelle de
            # la matrice comprise). light_calibration["area"] = facteur par m2.
            A = self.mesh_world_area(head, payload, m)
            if A <= 0:
                raise ProtocolError("lumiere area %r : maillage d'aire nulle" % cid)
            # contrat v3 : gain = intensity x k x 4 / A ; 4 m2 = plan Clarisse par defaut
            # (radius 1), ou la 1re mesure de la session layer donnait 0,99 avec gain = intensity
            gain = [g * AREA_REF_M2 / A for g in gain]
            mat = s + "_emit"
            mp = pyluxcore.Properties()
            mp.Set(pyluxcore.Property("scene.materials.%s.type" % mat, "matte"))
            mp.Set(pyluxcore.Property("scene.materials.%s.kd" % mat, [0.0, 0.0, 0.0]))
            mp.Set(pyluxcore.Property("scene.materials.%s.emission" % mat, col))
            mp.Set(pyluxcore.Property("scene.materials.%s.emission.gain" % mat, gain))
            if group is not None:
                mp.Set(pyluxcore.Property("scene.materials.%s.emission.id" % mat, [group]))
            self.scene.Parse(mp)
            # contrat v2.1 : area emet vers -Z local. LuxCore emet du cote de la normale
            # geometrique : pour un maillage plan dans XY local, on oriente les triangles.
            mname = self.define_mesh(cid, s, head, payload, face_minus_z=True)
            lm = self.lux_matrix(m)
            self.obj_matrix[cid] = lm
            op = self.object_props(s, mname, mat, lm)
            if head.get("camera_visible") is False:
                op.Set(pyluxcore.Property("scene.objects.%s.camerainvisible" % s, [1]))
            self.scene.Parse(op)
            self.kind[cid] = "area"
            return
        else:
            raise ProtocolError("type de lumiere inconnu : %r" % kind)
        p.Set(pyluxcore.Property(pre + "color", col))
        p.Set(pyluxcore.Property(pre + "gain", gain))
        if group is not None:
            p.Set(pyluxcore.Property(pre + "id", [group]))
        self.scene.Parse(p)
        self.kind[cid] = "light"

    def op_material(self, head):
        cid = head["id"]
        s = self.sid(cid, "material")
        props = dict(head.get("props") or {})
        self.mat_types[cid] = str(props.get("type", "matte"))
        if "type" not in props:
            props["type"] = "matte"
        self.scene.Parse(self.lux_props_from_dict("scene.materials.%s." % s, props, cid))
        self.kind[cid] = "material"
        self.mat_props[cid] = props
        first = cid not in self.materials
        self.materials.add(cid)
        if first:
            # objets et ensembles qui l'attendaient : on le leur donne
            for o, m in self.obj_material.items():
                if m == cid and self.kind.get(o) == "object":
                    name = self.material_for(cid, self.obj_vis.get(o), o)
                    self.scene.UpdateObjectMaterial(self.ids[o], name)
                    mn, _old = self.obj_shape.get(o, (None, None))
                    if mn:
                        self.obj_shape[o] = (mn, name)
            for scid, st in list(self.inst_sets.items()):
                if st["material"] == cid:
                    self.build_set(scid, st, force=True)   # gris par defaut -> vrai materiau

    def op_texture(self, head):
        cid = head["id"]
        s = self.sid(cid, "texture")
        self.scene.Parse(self.lux_props_from_dict("scene.textures.%s." % s, head.get("props") or {}, cid))
        self.kind[cid] = "texture"
        self.textures.add(cid)

    def op_render(self, head):
        mode = head.get("mode", "interactive")
        if mode not in ("interactive", "final"):
            raise ProtocolError("mode inconnu %r" % mode)
        self.mode = mode
        self.want_caustics = bool(head.get("caustics", False))
        self.halt_spp = int(head.get("halt_spp") or 0)
        self.halt_time = float(head.get("halt_time") or 0)
        self.write_exr_path = head.get("write_exr") if mode == "final" else None
        if mode == "final" and not (self.halt_spp or self.halt_time):
            raise ProtocolError("render final : halt_spp et/ou halt_time obligatoire")
        aovs = self.parse_outputs(head.get("outputs"))
        if [a["label"] for a in aovs] != [a["label"] for a in self.aovs]:
            self.stop_session()
            self.aovs = aovs
            self.open_shm(self.shm_name, self.width, self.height)   # verifie la taille, ecrit la table
        self.state = "rendering"
        self.caustics_idle = float(head.get("caustics_idle_s", DEFAULT_CAUSTICS_IDLE))
        self.last_edit = now()      # le repos se compte depuis le dernier render ou la derniere edition
        if not self.have_camera:
            self.send_log("warn", "render sans camera : camera par defaut")
        self.check_vram()
        pgi = self.want_caustics and mode == "final" and self.caustics_useful()
        try:
            self.start_session(pgi)
        except Exception:
            self.session = None
            self.state = "idle"
            self.mode = None
            raise
        self.render_requested_at = now()

    # ---------------------------------------------------------------- dispatch
    EDIT_OPS = ("mesh", "xform", "delete", "camera", "light", "material", "texture",
                "shape", "instances", "group")

    def handle(self, head, payload):
        op = head.get("op")
        if op == "__bad__":
            raise ProtocolError(head["msg"])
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
                if self.camera_head is not None and self.scene is not None:
                    self.op_camera(self.camera_head)    # fov / fenetre dependent de W/H
                if was:
                    self.start_session(pgi)
            if self.scene is None:
                self.new_scene()
            self.send({"op": "hello_ok", "version": VERSION,
                       "devices": [[d["name"], d["type"]] for d in self.devices],
                       "luxcore": pyluxcore.Version(), "gpu": self.gpu_ok})
            if not self.gpu_ok:
                self.send_error("hello", "aucun GPU NVIDIA (CUDA) ni OpenCL utilisable sur cette "
                                         "machine : le rendu LuxCore GPU est impossible")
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
                elif op == "shape":
                    self.op_shape(head, payload)
                elif op == "instances":
                    self.op_instances(head, payload)
                elif op == "group":
                    self.op_group(head, payload)
            finally:
                if implicit:
                    self.edit_end()
        elif op == "render":
            self.op_render(head)
        elif op == "stop":
            if self.mode == "final" and self.session is not None and self.state != "done":
                spp, _, el = self.stats()
                self.finish_final(spp, el)     # ce qui est rendu, puis done
                return True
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
                and self.caustics_useful()
                and not self.in_edit and self.first_frame_at is not None
                and now() - max(self.last_edit, self.first_frame_at) >= self.caustics_idle):
            t = now()
            self.start_session(True)
            self.measures.append({"event": "switch_caustics", "idle_s": self.caustics_idle,
                                  "s": round(now() - t, 3)})
        if self.session is None:
            return
        if (self.halt_spp or self.halt_time) and self.state != "done":
            spp, _, el = self.stats()
            if (self.session.HasDone() or (self.halt_spp and spp >= self.halt_spp)
                    or (self.halt_time and el >= self.halt_time)):
                self.finish_final(spp, el)
                return
        if self.state != "done":
            self.publish()
        self.send_status()

    def serve(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            srv.bind(("127.0.0.1", self.port))
        except OSError as e:
            trace("ERREUR : port 127.0.0.1:%d indisponible (%s)" % (self.port, e))
            print("ERREUR : port 127.0.0.1:%d indisponible (%s)" % (self.port, e), file=sys.stderr, flush=True)
            srv.close()
            raise SystemExit(3)
        srv.listen(4)
        trace("ecoute 127.0.0.1:%d, shm %s, pid %d" % (self.port, self.shm_name, os.getpid()))
        # Une connexion ne compte qu'a son 1er message complet. Sous Windows, une
        # tentative refusee (serveur pas encore a l'ecoute) est reessayee par la pile
        # TCP : le serveur peut accepter une connexion que le client a deja
        # abandonnee (vu dans les bancs : RST juste apres l'accept). On retourne
        # alors ecouter au lieu de rester sourd.
        deadline = now() + self.accept_timeout
        pending = None
        try:
            while pending is None:
                remaining = deadline - now()
                if remaining <= 0:
                    trace("aucune connexion utilisable en %.0f s : sortie" % self.accept_timeout)
                    return
                srv.settimeout(remaining)
                try:
                    sock, addr = srv.accept()
                except socket.timeout:
                    trace("aucune connexion en %.0f s : sortie" % self.accept_timeout)
                    return
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.sock, self.rxbuf = sock, bytearray()
                t0 = now()
                try:
                    while now() - t0 < 15.0:
                        got = self.read_messages(0.1)
                        if got:
                            pending = got
                            break
                except (ConnectionError, OSError, FatalProtocolError) as e:
                    trace("connexion %s perdue avant le 1er message (%s) : nouvelle attente" % (addr, e))
                if pending is None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                    self.sock = None
        finally:
            srv.close()
        trace("client connecte", addr)
        try:
            self.init_luxcore()
        except Exception as e:  # noqa
            trace(traceback.format_exc())
            self.send_error("hello", friendly_error(e, "initialisation de LuxCore impossible"))
            self.sock.close()
            return
        running = True
        loop_errors = 0
        try:
            while running:
                try:
                    if pending:
                        msgs, pending = pending, None
                    else:
                        msgs = self.read_messages(0.02)
                except (ConnectionError, OSError) as e:
                    trace("fin de connexion :", e)
                    break
                except FatalProtocolError as e:
                    self.send_error("?", str(e) + " -- connexion fermee")
                    trace("flux illisible :", e)
                    break
                if self.parent_pid and now() - self.last_parent_check > 1.0:
                    self.last_parent_check = now()
                    if not parent_alive(self.parent_pid):
                        trace("processus parent %d disparu : arret" % self.parent_pid)
                        break
                for head, payload in msgs:
                    op = head.get("op", "?")
                    t_op = now()
                    try:
                        if not self.handle(head, payload):
                            running = False
                            break
                        dt_op = now() - t_op
                        if dt_op > 0.05 and len(self.measures) < 2000:
                            self.measures.append({"event": "op", "op": op, "id": head.get("id"),
                                                  "s": round(dt_op, 3), "payload_mb": round(len(payload) / 1e6, 1)})
                    except ProtocolError as e:
                        self.send_error(op, str(e))
                    except Exception as e:  # noqa
                        trace(traceback.format_exc())
                        self.send_error(op, friendly_error(e, "op %s" % op))
                try:
                    self.housekeeping()
                except Exception as e:  # noqa
                    loop_errors += 1
                    trace(traceback.format_exc())
                    if loop_errors <= 3:
                        self.send_log("error", friendly_error(e, "boucle de rendu"))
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
            trace("mesures", json.dumps(self.measures[-2000:]))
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
    ap.add_argument("--parent-pid", type=int, default=0,
                    help="s'arreter si ce processus (le client) disparait")
    a = ap.parse_args()
    global LUXLOG_TO_TRACE
    LUXLOG_TO_TRACE = a.lux_log or os.environ.get("LUX_SERVER_LUX_LOG") == "1"
    if a.port <= 0:
        raise SystemExit("--port doit etre > 0")
    if a.log:
        LOGFILE = open(a.log, "w", encoding="utf-8")
    trace("cache noyaux :", KERNEL_CACHE, "amorce depuis :", KERNEL_SEEDED)
    trace("calibrage lumieres :", LIGHT_CALIBRATION, "source :", CALIB_SOURCE)
    # Ctrl+C / Ctrl+Break : sortie par le chemin normal (finally de serve)
    import signal

    def _stop(_sig, _frm):
        raise KeyboardInterrupt
    for sig in (getattr(signal, "SIGBREAK", None), signal.SIGINT):
        if sig is not None:
            signal.signal(sig, _stop)
    srv = LuxServer(a.port, a.shm, a.accept_timeout)
    srv.parent_pid = a.parent_pid
    code = 0
    try:
        srv.serve()
    except KeyboardInterrupt:
        trace("interruption : arret")
    except SystemExit as e:
        code = int(e.code or 0)
    except Exception:  # noqa
        trace(traceback.format_exc())
        code = 2
    # Sortie immediate : laisser l'interpreteur se finaliser pendant que des threads
    # LuxCore appellent encore le gestionnaire de journal provoque
    # "Fatal Python error: PyThreadState_Get" (vu au premier essai).
    if LOGFILE:
        LOGFILE.flush()
    sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
