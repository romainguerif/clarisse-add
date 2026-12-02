# -*- coding: utf-8 -*-
"""Banc cnode du layer LayerLux (native/luxcore_layer).

Lance par `luxcore_layer_run.py`, qui passe :
  CLARISSE_ADD_OUT            dossier de sortie (EXR, journaux)
  CLARISSE_LUX_FAKE_LOG       journal JSON du faux serveur (vide en mode reel)
  CLARISSE_LUX_SERVER_SCRIPT  le faux serveur (absent en mode reel)
  LUX_CHECK_MODE              "fake" ou "real"

Python 3.7 (celui de Clarisse) : pas de f-string a accolades imbriquees, pas
de walrus. Chaque point prouve sort en `LUXCHECK| VERDICT OK|ECHEC : ...`.
"""
import json
import math
import os
import subprocess
import time

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
FAKE_LOG = os.environ.get("CLARISSE_LUX_FAKE_LOG", "")
MODE = os.environ.get("LUX_CHECK_MODE", "fake")
W, H = (320, 180) if MODE == "real" else (160, 90)
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
results = []


def say(text):
    print("LUXCHECK| " + text)


def verdict(ok, what):
    results.append(bool(ok))
    say("VERDICT %s : %s" % ("OK   " if ok else "ECHEC", what))


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        ix.application.wait_for_events()


def compute(image, timeout=10.0):
    """Calcule l'image une fois. Le minuteur du layer peut la resalir a tout
    moment (nouvelle image du serveur) : attendre qu'elle soit « propre »
    tournerait sans fin. On recalcule tant qu'elle est sale, borne par
    `timeout`."""
    mod = image.get_module()
    end = time.time() + timeout
    while mod.is_image_dirty(FULL) and time.time() < end:
        mod.compute_image(FULL, FULL)
        while ix.application.is_evaluating() and time.time() < end:
            ix.application.wait_for_events()
        ix.application.wait_for_events()
        if not mod.is_image_dirty(FULL):
            break
        time.sleep(0.02)
    return mod


def save(image, name):
    mod = compute(image)
    handle = mod.get_image(FULL)
    if handle is None:
        say("%s : aucune image" % name)
        return False
    path = os.path.join(OUT, name)
    ix.save_image(handle, path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
    say("%s ecrit dans %s" % (name, OUT))
    return True


class Journal(object):
    """Le journal du faux serveur, lu par morceaux."""
    def __init__(self, path):
        self.path = path
        self.cursor = 0

    def all(self):
        if not self.path or not os.path.isfile(self.path):
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]

    def new(self):
        entries = self.all()
        fresh = entries[self.cursor:]
        self.cursor = len(entries)
        return fresh

    def wait(self, predicate, timeout):
        """Pompe la boucle d'evenements jusqu'a ce que les nouvelles entrees
        satisfassent `predicate`, puis encore 0,3 s pour ramasser la suite."""
        got = []
        end = time.time() + timeout
        while time.time() < end:
            ix.application.wait_for_events()
            entries = self.all()
            got = entries[self.cursor:]
            if predicate(got):
                pump(0.3)
                break
        got = self.all()[self.cursor:]
        self.cursor += len(got)
        return got


def msgs(entries):
    return [e for e in entries if e.get("event") == "msg"]


def ops(entries):
    return [e["op"] for e in msgs(entries)]


def has_op(op):
    return lambda es: op in ops(es)


def all_ok(entries):
    bad = [e for e in msgs(entries) if not e.get("ok")]
    for e in bad:
        say("  NON CONFORME : %s %s" % (e.get("op"), e.get("errors")))
    return not bad


def show(entries):
    for e in msgs(entries):
        extra = ""
        for k in ("id", "vertices", "triangles", "normals", "uvs", "kind", "fov_deg", "mode", "caustics", "width", "height", "intensity"):
            if k in e:
                extra += " %s=%s" % (k, e[k])
        say("  recu %-7s%s" % (e["op"], extra))


def edits(entries):
    """Les ops entre begin et end, dans l'ordre."""
    return [o for o in ops(entries) if o not in ("begin", "end", "render", "hello")]


# --- 1. chargement ---------------------------------------------------------
classes = ix.application.get_factory().get_classes()
found = classes.exists("LayerLux")
dso = classes.get("LayerLux").get_dso_filename() if found else ""
verdict(found and dso.lower().endswith("luxcore_layer.dll"), "classe LayerLux declaree par %s" % dso)
if not found:
    raise SystemExit

# --- 2. scene --------------------------------------------------------------
ctx = "project:/"
cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
ix.cmds.SetValues([str(cam) + ".translate[1]", str(cam) + ".translate[2]"], ["1", "6"])
ball = ix.cmds.CreateObject("ball", "GeometryPolysphere", "Global", ctx)
ix.cmds.SetValues([str(ball) + ".translate[1]"], ["1"])
floor = ix.cmds.CreateObject("floor", "GeometryPolygrid", "Global", ctx)
ix.cmds.SetValues([str(floor) + ".scale[0]", str(floor) + ".scale[2]"], ["10", "10"])
prim = ix.cmds.CreateObject("prim", "GeometrySphere", "Global", ctx)          # pas une polymesh
lamp = ix.cmds.CreateObject("lamp", "LightPhysicalSphere", "Global", ctx)
ix.cmds.SetValues([str(lamp) + ".translate[0]", str(lamp) + ".translate[1]", str(lamp) + ".translate[2]"], ["2", "4", "3"])
sun = ix.cmds.CreateObject("sun", "LightPhysicalDistant", "Global", ctx)
ix.cmds.SetValues([str(sun) + ".rotate[0]"], ["-45"])
if MODE == "real":
    # 1 nit sur une sphere de 5 mm (valeurs par defaut) eclaire ~40 fois moins
    # que le soleil : trop peu pour mesurer que le message de la lampe agit.
    ix.cmds.SetValues([str(lamp) + ".intensity"], ["30"])
else:
    # Le spot n'est que dans le banc a faux serveur : il sert a tenir la
    # conversion de cone_angle (angle total Clarisse -> demi-angle LuxCore).
    spot = ix.cmds.CreateObject("spot", "LightPhysicalSpot", "Global", ctx)
    ix.cmds.SetValues([str(spot) + ".translate[1]", str(spot) + ".cone_angle"], ["5", "40"])

image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
pump(0.1)
ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], [str(W), str(H)])
res = image.get_attribute("resolution")
if (res.get_long(0), res.get_long(1)) != (W, H):
    res.set_long(W, 0)
    res.set_long(H, 1)
say("image : resolution=%d x %d" % (res.get_long(0), res.get_long(1)))
ix.cmds.AddLayer(str(image) + ".layers", "LayerLux")
layers = image.get_attribute("layers")
layer = layers.get_object(0) if layers.get_value_count() else None
verdict(layer is not None and layer.get_class_name() == "LayerLux",
        "layer cree : %s" % (layer.get_full_name() if layer else "aucun"))
if layer is None:
    raise SystemExit
layer.get_attribute("active_camera").set_object(cam)
pump(0.2)

ball_id = ball.get_full_name()
floor_id = floor.get_full_name()
lamp_id = lamp.get_full_name()
say("ids : %s %s %s" % (ball_id, floor_id, lamp_id))
J = Journal(FAKE_LOG)

def spp_of(state):
    """'rendering, 476 spp, ...' -> 476 ; -1 si illisible."""
    if " spp" not in state:
        return -1
    try:
        return int(state.split(" spp")[0].split(",")[-1])
    except ValueError:
        return -1


def frame_of(state):
    """'..., image 12' -> 12 ; -1 si illisible."""
    if "image " not in state:
        return -1
    try:
        return int(state.split("image ")[-1].split()[0])
    except ValueError:
        return -1


def settle(label, min_spp, before_spp=None, timeout=90):
    """Fait tourner l'application (minuteur, recalcul de l'image quand elle est
    sale) jusqu'a ce que le serveur depasse `min_spp`. Avec `before_spp`, exige
    d'abord une chute du spp sous cette valeur (le rendu a bien repris de zero
    apres l'edition), puis une image publiee APRES cette chute.
    Rend (spp le plus bas vu, etat final, nombre de recalculs)."""
    mod = image.get_module()
    t0 = time.time()
    lowest = 10 ** 9
    dropped = before_spp is None
    drop_frame = -1
    computes = 0
    last = ""
    while time.time() - t0 < timeout:
        ix.application.wait_for_events()
        if mod.is_image_dirty(FULL):
            computes += 1
            compute(image, 2.0)
        state = layer.get_attribute("server_state").get_string()
        if state != last:
            last = state
        spp = spp_of(state)
        if spp >= 0:
            lowest = min(lowest, spp)
            if not dropped and spp < before_spp:
                dropped = True
                drop_frame = frame_of(state)
                say("  %s : spp retombe a %d (etait %d), image %d" % (label, spp, before_spp, drop_frame))
            if dropped and spp >= min_spp and frame_of(state) > drop_frame:
                break
        if "termine" in state or "coupe" in state or "echec" in state:
            break
    # une derniere demande d'image pour lire la plus recente publication
    pump(0.3)
    compute(image, 2.0)
    say("  %s : etat '%s' apres %.1f s, %d recalculs" % (label, last, time.time() - t0, computes))
    return lowest, last, computes


if MODE == "real":
    # --- vrai serveur ---------------------------------------------------
    # Chaque etape : une edition, puis attendre que le rendu soit reparti de
    # zero (chute du spp) et ait reconverge, puis ecrire l'image. Le lanceur
    # compare ensuite les images (difference au-dessus du bruit).
    MIN_SPP = 64
    ix.cmds.SetValue(str(layer) + ".log_messages", ["1"])
    compute(image)
    low, st, n = settle("premiere image", MIN_SPP)
    verdict(spp_of(st) >= MIN_SPP and n > 0,
            "vrai serveur : %d recalculs pilotes par le minuteur, etat '%s'" % (n, st))
    save(image, "real_base_a.exr")
    # Reference de bruit : meme scene, plus d'echantillons.
    low, st, n = settle("reference", 2 * spp_of(st) + 1)
    save(image, "real_base_b.exr")
    base_spp = spp_of(st)

    steps = [
        ("deplacement de la sphere (X = 1.5)", "real_moved",
         lambda: ix.cmds.SetValues([str(ball) + ".translate[0]"], ["1.5"])),
        ("soleil eteint", "real_nosun",
         lambda: ix.cmds.SetValues([str(sun) + ".enable"], ["0"])),
        ("soleil rallume, lampe eteinte", "real_nolamp",
         lambda: (ix.cmds.SetValues([str(sun) + ".enable"], ["1"]),
                  ix.cmds.SetValues([str(lamp) + ".enable"], ["0"]))),
    ]
    for label, name, action in steps:
        say("--- %s" % label)
        before = spp_of(layer.get_attribute("server_state").get_string())
        t_edit = time.time()
        action()
        low, st, n = settle(label, MIN_SPP, before_spp=before)
        verdict(low < before and spp_of(st) >= MIN_SPP,
                "%s : spp %d -> %d (rendu reparti de zero) -> %d, en %.1f s"
                % (label, before, low, spp_of(st), time.time() - t_edit))
        save(image, name + ".exr")
    say("server_state : %s" % layer.get_attribute("server_state").get_string())
    ix.cmds.DeleteItems([str(image)])
    pump(2.0)
    say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
    raise SystemExit

# --- 3. export complet -----------------------------------------------------
say("--- export complet")
t0 = time.time()
compute(image)
got = J.wait(has_op("render"), 30)
show(got)
say("export recu en %.2f s apres la premiere demande d'image" % (time.time() - t0))
hellos = [e for e in msgs(got) if e["op"] == "hello"]
if hellos:
    # cnode peut imposer sa propre resolution (docs/sdk-clarisse.md §12) :
    # on prend celle que le layer a vraiment annoncee.
    W, H = hellos[0]["width"], hellos[0]["height"]
    say("resolution vue par le layer : %d x %d" % (W, H))
pid = None
for e in got:
    if e.get("event") == "listen":
        pid = e.get("pid")
verdict(pid is not None, "le layer a lance le faux serveur (pid %s)" % pid)
verdict(any(e.get("event") == "shm" and e.get("ok") for e in got),
        "memoire partagee ouverte par le serveur, en-tete LUXSHM01 %dx%dx4" % (W, H))
verdict(all_ok(got), "tous les messages de l'export sont conformes au contrat (%d)" % len(msgs(got)))
o = ops(got)
verdict(o[:2] == ["hello", "begin"] and "end" in o and o.index("end") < o.index("render"),
        "ordre hello, begin, ..., end, render : %s" % o)
meshes = dict((e["id"], e) for e in msgs(got) if e["op"] == "mesh")
prim_id = prim.get_full_name()
verdict(set(meshes) == set([ball_id, floor_id, prim_id]),
        "geometries exportees : %s (la GeometrySphere primitive est tessellee par le layer)" % sorted(meshes))
b = meshes.get(ball_id, {})
verdict(b.get("triangles", 0) > 0 and b.get("normals") is not None,
        "sphere : %s sommets, %s triangles, normales=%s, uvs=%s"
        % (b.get("vertices"), b.get("triangles"), b.get("normals"), b.get("uvs")))
bm = b.get("matrix") or [0] * 16
verdict(abs(bm[7] - 1.0) < 1e-9 and abs(bm[3]) < 1e-9 and bm[12:] == [0, 0, 0, 1],
        "matrice de la sphere ligne par ligne, translation Y=1 en (1,3) : %s" % bm[3:16:4])
cams = [e for e in msgs(got) if e["op"] == "camera"]
expected_fov = 2 * math.degrees(math.atan(math.tan(math.radians(cam.get_attribute("field_of_view").get_double()) / 2) * W / H))
verdict(len(cams) == 1 and abs(cams[0]["fov_deg"] - expected_fov) < 1e-6,
        "camera : fov horizontal %.4f (attendu %.4f, depuis le fov vertical et %dx%d)"
        % (cams[0]["fov_deg"] if cams else -1, expected_fov, W, H))
lights = dict((e["id"], e) for e in msgs(got) if e["op"] == "light")
verdict(sorted(e["kind"] for e in lights.values()) == ["distant", "point", "spot"],
        "lumieres : %s" % sorted((k, e["kind"]) for k, e in lights.items()))
verdict(all(e.get("camera_visible") is False for e in lights.values()),
        "lumieres invisibles a la camera (unseen_by_camera = yes par defaut) : %s"
        % sorted(e.get("camera_visible") for e in lights.values()))
spots = [e for e in lights.values() if e["kind"] == "spot"]
verdict(spots and abs(spots[0].get("cone_deg", -1) - 20.0) < 1e-9,
        "spot : cone_angle Clarisse 40 (angle total) -> cone_deg %s (demi-angle LuxCore)"
        % (spots[0].get("cone_deg") if spots else None))
render_msgs = [e for e in msgs(got) if e["op"] == "render"]
verdict(render_msgs and render_msgs[-1].get("mode") == "interactive" and render_msgs[-1].get("caustics") is False,
        "render interactive, caustics=false")

# --- 4. l'image du faux serveur remonte seule ------------------------------
say("--- l'image du faux serveur")
mod = image.get_module()
redirtied = 0
end = time.time() + 3.0
while time.time() < end:
    ix.application.wait_for_events()
    if mod.is_image_dirty(FULL):
        redirtied += 1
        compute(image)
verdict(redirtied >= 3, "le minuteur a resali l'image %d fois en 3 s (publications du faux serveur)" % redirtied)
save(image, "lux_fake.exr")
state = layer.get_attribute("server_state").get_string()
verdict("spp" in state, "server_state lisible : '%s'" % state)
J.new()   # les status ne passent pas par le journal ; on repart propre

# --- 5. changements : le minimum ------------------------------------------
def change(label, action, expect, timeout=10):
    say("--- %s" % label)
    action()
    compute(image)
    got = J.wait(lambda es: "end" in ops(es) or "render" in ops(es) or "hello" in ops(es), timeout)
    show(got)
    ok = all_ok(got) and expect(got)
    verdict(ok, "%s -> %s" % (label, ops(got)))
    return got

change("sphere deplacee (translate X = 1)",
       lambda: ix.cmds.SetValues([str(ball) + ".translate[0]"], ["1"]),
       lambda g: edits(g) == ["xform"] and msgs(g)[1].get("id") == ball_id)
change("sphere redecoupee (spans = 12)",
       lambda: ix.cmds.SetValues([str(ball) + ".spans"], ["12"]),
       lambda g: edits(g) == ["mesh"] and [e for e in msgs(g) if e["op"] == "mesh"][0].get("id") == ball_id)
change("camera deplacee",
       lambda: ix.cmds.SetValues([str(cam) + ".translate[0]"], ["0.5"]),
       lambda g: edits(g) == ["camera"])
change("intensite de la lumiere",
       lambda: ix.cmds.SetValues([str(lamp) + ".intensity"], ["3"]),
       lambda g: edits(g) == ["light"] and [e for e in msgs(g) if e["op"] == "light"][0].get("id") == lamp_id)
change("sol supprime",
       lambda: ix.cmds.DeleteItems([str(floor)]),
       lambda g: edits(g) == ["delete"] and [e for e in msgs(g) if e["op"] == "delete"][0].get("id") == floor_id)
change("caustiques activees",
       lambda: ix.cmds.SetValue(str(layer) + ".caustics", ["1"]),
       lambda g: ops(g) == ["render"] and msgs(g)[0].get("caustics") is True)
change("mode final, 64 spp",
       lambda: (ix.cmds.SetValue(str(layer) + ".halt_spp", ["64"]), ix.cmds.SetValue(str(layer) + ".render_mode", ["1"])),
       lambda g: ops(g)[-1:] == ["render"] and msgs(g)[-1].get("mode") == "final" and msgs(g)[-1].get("halt_spp") == 64)


def set_res(w, h):
    ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], [str(w), str(h)])
    r = image.get_attribute("resolution")
    if (r.get_long(0), r.get_long(1)) != (w, h):
        r.set_long(w, 0)
        r.set_long(h, 1)


got = change("resolution 200x100",
             lambda: set_res(200, 100),
             lambda g: "hello" in ops(g) and [e for e in msgs(g) if e["op"] == "hello"][0].get("width") == 200)
pump(1.5)
compute(image)
save(image, "lux_fake_200.exr")

# --- 6. destruction : le serveur est arrete -------------------------------
say("--- destruction de l'image (et du layer)")
ix.cmds.DeleteItems([str(image)])
got = J.wait(lambda es: any(e.get("event") in ("quit", "closed") for e in es), 10)
for e in got:
    if e.get("event") in ("quit", "closed"):
        say("  serveur : %s" % e["event"])
pump(1.5)
alive = None
if pid:
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], stdout=subprocess.PIPE).stdout.decode("mbcs", "replace")
    alive = str(pid) in out
verdict(any(e.get("event") == "quit" for e in got) and alive is False,
        "quit recu et processus %s termine" % pid)

say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
