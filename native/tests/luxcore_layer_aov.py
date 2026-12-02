# -*- coding: utf-8 -*-
"""Banc cnode du layer LuxCore : AOV, materiaux, shading groups, override,
mattes, motion blur, interpreteur de l'installeur (faux serveur).

Lance par `luxcore_layer_run.py --aov [--class C]`, qui passe :
  CLARISSE_ADD_OUT, CLARISSE_LUX_FAKE_LOG, CLARISSE_LUX_SERVER_SCRIPT,
  CLARISSE_LUX_CONFIG (fichier clarisse_add_luxcore.json de test, ecrit ici),
  LUX_TEST_PYTHON (l'interpreteur reel), LUX_TEST_OBJ (OBJ a deux groupes),
  LUX_LAYER_CLASS, LUX_TESTS_DIR.
Python 3.7. Chaque point prouve sort en `LUXCHECK| VERDICT OK|ECHEC : ...` ;
l'EXR final est annonce par `LUXEXR| <chemin> <attendus JSON>`.
"""
import json
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
FAKE_LOG = os.environ.get("CLARISSE_LUX_FAKE_LOG", "")
CONFIG = os.environ.get("CLARISSE_LUX_CONFIG", "")
PYTHON = os.environ.get("LUX_TEST_PYTHON", "")
OBJ = os.environ.get("LUX_TEST_OBJ", "")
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


class Journal(object):
    def __init__(self, path):
        self.path = path
        self.cursor = 0

    def all(self):
        if not self.path or not os.path.isfile(self.path):
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]

    def wait(self, predicate, timeout):
        got = []
        end = time.time() + timeout
        while time.time() < end:
            ix.application.wait_for_events()
            # personne d'autre ne redemande l'image dans cnode : le banc joue
            # l'Image View (le minuteur du layer la resalit)
            if "image" in globals() and image.get_module().is_image_dirty(FULL):
                compute(image, 2.0)
            got = self.all()[self.cursor:]
            if predicate(got):
                pump(0.4)
                break
        got = self.all()[self.cursor:]
        self.cursor += len(got)
        return got

    def skip(self):
        self.cursor = len(self.all())


def msgs(entries):
    return [e for e in entries if e.get("event") == "msg"]


def ops(entries):
    return [e["op"] for e in msgs(entries)]


def bad(entries):
    b = [e for e in msgs(entries) if not e.get("ok")]
    for e in b:
        say("  NON CONFORME : %s %s %s" % (e.get("op"), e.get("id"), e.get("errors")))
    return b


def state():
    return layer.get_attribute("server_state").get_string()


def run_until(pred, timeout):
    end = time.time() + timeout
    mod = image.get_module()
    while time.time() < end:
        ix.application.wait_for_events()
        if mod.is_image_dirty(FULL):
            compute(image, 2.0)
        if pred():
            return True
    return False


def write_config(python):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump({"server_python": python, "pyluxcore": "2.11.2", "installed": "banc"}, f)


J = Journal(FAKE_LOG)
ctx = "project:/"

# --- 1. scene --------------------------------------------------------------
cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
ix.cmds.SetValues([str(cam) + ".translate[1]", str(cam) + ".translate[2]"], ["1", "8"])
ball = ix.cmds.CreateObject("ball", "GeometryPolysphere", "Global", ctx)
ix.cmds.SetValues([str(ball) + ".translate[1]"], ["1"])
floor = ix.cmds.CreateObject("floor", "GeometryPolygrid", "Global", ctx)
ix.cmds.SetValues([str(floor) + ".scale[0]", str(floor) + ".scale[2]"], ["10", "10"])
two = ix.cmds.CreateObject("deux", "GeometryPolyfile", "Global", ctx)
ix.cmds.SetValues([str(two) + ".filename"], [OBJ])
lamp = ix.cmds.CreateObject("lamp", "LightPhysicalSphere", "Global", ctx)
ix.cmds.SetValues([str(lamp) + ".translate[1]"], ["4"])

glass = ix.cmds.CreateObject("verre", "LuxMaterialGlass", "Global", ctx)
checker = ix.cmds.CreateObject("damier", "LuxTextureCheckerboard2d", "Global", ctx)
diffuse = ix.cmds.CreateObject("sol_mat", "MaterialPhysicalDiffuse", "Global", ctx)
const = ix.cmds.CreateObject("sol_couleur", "TextureConstantColor", "Global", ctx)
mata = ix.cmds.CreateObject("matA", "LuxMaterialMatte", "Global", ctx)
matb = ix.cmds.CreateObject("matB", "MaterialPhysicalStandard", "Global", ctx)
mata.get_attribute("kd").set_texture(checker)
diffuse.get_attribute("front_color").set_texture(const)
ix.cmds.SetValues([str(diffuse) + ".front_gain"], ["0.5"])
pump(0.2)
for g in (ball, floor, two):
    g.get_module().get_geometry()       # construit la geometrie : shading groups connus
ix.cmds.SetValues([str(ball) + ".materials[0]"], [str(glass)])
ix.cmds.SetValues([str(floor) + ".materials[0]"], [str(diffuse)])
say("materiaux : sphere %s, sol %s" % (ball.get_attribute("materials").get_object(0), floor.get_attribute("materials").get_object(0)))
sgs = [str(two.get_attribute("shading_groups").get_string(j)) for j in range(two.get_attribute("shading_groups").get_value_count())]
say("OBJ %s : shading groups %s" % (OBJ, sgs))
for j, m in enumerate((mata, matb)):
    ix.cmds.SetValues([str(two) + ".materials[%d]" % j], [str(m)])

image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
pump(0.1)
res = image.get_attribute("resolution")
res.set_long(160, 0)
res.set_long(90, 1)
layer = add_lux_layer(image)
verdict(layer is not None and layer.get_class_name() == LAYER_CLASS, "layer %s cree" % LAYER_CLASS)
layer.get_attribute("active_camera").set_object(cam)
if LAYER_CLASS != "LayerLux":
    # LayerLuxSimple : le flou de bouge vient du renderer du layer, s'il y en a un
    rend = ix.cmds.CreateObject("img_lux", "RendererLux", "Global", ctx)
    layer.get_attribute("renderer").set_object(rend)
else:
    rend = layer.get_attribute("renderer").get_object()
# Interpreteur de l'installeur : attribut vide (LayerLuxSimple) ou ancienne
# valeur par defaut (RendererLux) -> clarisse_add_luxcore.json.
lux_set(layer, "server_python", "")
pump(0.2)

LOG = os.path.join(os.environ.get("APPDATA", ""), "Isotropix", "Clarisse", "luxcore_layer.log")


def log_tail():
    with open(LOG, "r", encoding="utf-8", errors="replace") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 200000))
        return f.read()


# --- 2a. revue L-4 : la scene ne choisit pas l'executable -------------------
say("--- L-4 : server_python d'une scene")
if os.path.isfile(CONFIG):
    os.remove(CONFIG)
lux_set(layer, "server_python", "C:\\Windows\\System32\\cmd.exe")
compute(image)
ok = run_until(lambda: "spp" in state(), 30)
verdict(ok and "REFUSE : pas un python*.exe" in log_tail(),
        "sans json, server_python = cmd.exe refuse (pas un python*.exe), serveur lance avec la valeur par defaut : '%s'" % state())
lux_set(layer, "server_python", "")
pump(0.5)

# --- 2. interpreteur lu dans clarisse_add_luxcore.json ----------------------
say("--- interpreteur de l'installeur")
write_config("C:\\nexistepas\\python.exe")
compute(image)
ok = run_until(lambda: "nexistepas" in state(), 15)
verdict(ok, "server_python vide -> clarisse_add_luxcore.json lu : '%s'" % state())
write_config(PYTHON)
lux_set(layer, "halt_spp", 128)        # un reglage touche reautorise le lancement
J.skip()
EXPORT_MARK = J.cursor         # l'export complet arrive apres ce point
ok = run_until(lambda: "spp" in state(), 30)
verdict(ok, "json corrige (%s), serveur lance : '%s'" % (PYTHON, state()))
J.skip()
lux_set(layer, "server_python", "C:\\Autre\\python.exe")
pump(1.5)
compute(image)
pump(1.0)
got = J.wait(lambda es: False, 2)
verdict("absent de allowed_python" in log_tail() and not any(e.get("event") == "listen" for e in got) and "spp" in state(),
        "avec le json, un server_python de scene hors allowed_python est REFUSE, pas de relance : '%s'" % state())
lux_set(layer, "server_python", "")
pump(0.5)

# --- 3. export : materiaux, shading groups -----------------------------------
say("--- export complet")
J.cursor = EXPORT_MARK         # le controle L-4 ci-dessus a avance le curseur
got = J.wait(lambda es: "render" in ops(es), 30)
verdict(not bad(got), "tous les messages conformes au contrat (%d)" % len(msgs(got)))
o = ops(got)
mats = [e for e in msgs(got) if e["op"] == "material"]
texs = [e for e in msgs(got) if e["op"] == "texture"]
meshes = dict((e["id"], e) for e in msgs(got) if e["op"] == "mesh")
say("textures %s" % [e["id"] for e in texs])
say("materiaux %s" % [e["id"] for e in mats])
say("meshes %s" % sorted((k, v.get("material")) for k, v in meshes.items()))
first_mesh = o.index("mesh") if "mesh" in o else -1
verdict(texs and mats and first_mesh > max(o.index("texture"), o.index("material")),
        "textures puis materiaux avant les maillages : %s" % o[:12])
g = dict((e["id"], e.get("props", {})) for e in mats)
verdict(g.get(str(glass), {}).get("type") == "glass" and abs(g[str(glass)].get("interiorior", 0) - 1.5) < 1e-9,
        "LuxMaterialGlass lu generiquement : %s" % g.get(str(glass)))
verdict(meshes.get(str(ball), {}).get("material") == str(glass), "sphere -> %s" % meshes.get(str(ball), {}).get("material"))
gd = g.get(str(diffuse), {})
verdict(gd.get("type") == "matte" and isinstance(gd.get("kd"), dict) and "tex" in gd["kd"],
        "MaterialPhysicalDiffuse -> matte, kd texture (constante x gain 0,5) : %s" % gd)
tex_ids = dict((e["id"], e.get("props", {})) for e in texs)
verdict(tex_ids.get(str(const), {}).get("type") == "constfloat3" and any(p.get("type") == "scale" for p in tex_ids.values()),
        "TextureConstantColor -> constfloat3, gain -> texture scale : %s" % sorted((k, p.get("type")) for k, p in tex_ids.items()))
ga = g.get(str(mata), {})
verdict(ga.get("type") == "matte" and ga.get("kd") == {"tex": str(checker)} and str(checker) in tex_ids,
        "LuxMaterialMatte kd branche sur LuxTextureCheckerboard2d : %s" % ga.get("kd"))
verdict(g.get(str(matb), {}).get("type") == "disney", "MaterialPhysicalStandard -> disney")
parts = sorted(k for k in meshes if k.startswith(str(two) + "|"))
verdict(len(sgs) == 2 and parts == sorted(str(two) + "|" + s for s in sgs)
        and meshes[str(two) + "|" + sgs[0]].get("material") == str(mata)
        and meshes[str(two) + "|" + sgs[1]].get("material") == str(matb)
        and all(meshes[p].get("triangles") == 2 for p in parts),
        "OBJ a 2 shading groups -> 2 meshes, 2 triangles chacun, materiaux matA / matB : %s"
        % [(p, meshes[p].get("material"), meshes[p].get("triangles")) for p in parts])
oids = set(meshes[p].get("object_id") for p in parts)
verdict(len(oids) == 1 and None not in oids and len(set(e.get("object_id") for e in meshes.values())) == 3,
        "object_id : un par objet Clarisse, partage par ses morceaux : %s" % sorted((k, v.get("object_id")) for k, v in meshes.items()))

# --- 4. edition d'un materiau : seul `material` part -------------------------
say("--- materiau modifie")
ix.cmds.SetValues([str(glass) + ".interiorior"], ["1.33"])
got = J.wait(lambda es: "end" in ops(es), 10)
e = [x for x in msgs(got) if x["op"] == "material"]
verdict(not bad(got) and [x for x in ops(got) if x not in ("begin", "end", "render")] == ["material"]
        and e and abs(e[0]["props"].get("interiorior", 0) - 1.33) < 1e-9,
        "interiorior 1,33 -> %s" % ops(got))

say("--- texture modifiee")
ix.cmds.SetValues([str(checker) + ".texture1[0]"], ["0.2"])
got = J.wait(lambda es: "end" in ops(es), 10)
verdict(not bad(got) and [x for x in ops(got) if x not in ("begin", "end", "render")] == ["texture"],
        "couleur du damier -> %s" % ops(got))

# --- 5. override de layer ----------------------------------------------------
say("--- override_material du layer")
layer.get_attribute("override_material").set_object(mata)
got = J.wait(lambda es: "end" in ops(es), 10)
ms = [x for x in msgs(got) if x["op"] == "mesh"]
verdict(not bad(got) and ms and all(x.get("material") == str(mata) for x in ms) and len(ms) >= 3,
        "toutes les geometries prennent matA : %s" % [(x["id"], x.get("material")) for x in ms])
layer.get_attribute("override_material").set_object(None)
got = J.wait(lambda es: "end" in ops(es), 10)
ms = dict((x["id"], x.get("material")) for x in msgs(got) if x["op"] == "mesh")
verdict(ms.get(str(ball)) == str(glass), "override retire : sphere -> %s" % ms.get(str(ball)))

# --- 6. matte ----------------------------------------------------------------
say("--- matte")
ix.cmds.SetValues([str(floor) + ".matte_object"], ["1"])
got = J.wait(lambda es: "end" in ops(es), 10)
ms = dict((x["id"], x.get("material")) for x in msgs(got) if x["op"] == "mesh")
verdict(not bad(got) and ms.get(str(floor)) == "lux:matte_noir",
        "sol matte, matte_alpha par defaut (1) -> noir opaque : %s" % ms)
ix.cmds.SetValues([str(floor) + ".matte_alpha"], ["0"])   # apres : grise tant que l'objet n'est pas matte
got = J.wait(lambda es: "end" in ops(es), 10)
ms = dict((x["id"], x.get("material")) for x in msgs(got) if x["op"] == "mesh")
hold = [x for x in msgs(got) if x["op"] == "material" and x["id"] == "lux:holdout"]
verdict(not bad(got) and ms.get(str(floor)) == "lux:holdout" and hold and hold[0]["props"].get("holdout.enable") is True,
        "sol matte -> materiau holdout : %s, %s" % (ms, hold[0]["props"] if hold else None))
ix.cmds.SetValues([str(floor) + ".matte_object"], ["0"])
got = J.wait(lambda es: "end" in ops(es), 10)
ms = dict((x["id"], x.get("material")) for x in msgs(got) if x["op"] == "mesh")
verdict(ms.get(str(floor)) == str(diffuse) and "delete" in ops(got),
        "matte retire : sol -> %s, holdout retire (%s)" % (ms.get(str(floor)), ops(got)))

# --- 7. motion blur ----------------------------------------------------------
say("--- flou de bouge")
fps = ix.application.get_factory().get_time().get_fps()
ix.cmds.SetKey([str(ball) + ".translate[0]"], -10.0 / fps, [-10.0], 0)
ix.cmds.SetKey([str(ball) + ".translate[0]"], 10.0 / fps, [10.0], 0)
for n, v in (("motion_blur_mode", 2), ("motion_blur_settings", 1), ("motion_blur_sample_count", 3),
             ("motion_blur_length", 0.5), ("motion_blur_direction", 0)):
    ix.cmds.SetValues([str(rend) + "." + n], [str(v)])
got = J.wait(lambda es: any(x.get("op") in ("xform", "mesh") and x.get("id") == str(ball) and x.get("motion_t") for x in msgs(es)), 10)
mv = [x for x in msgs(got) if x.get("id") == str(ball) and x.get("motion_t")]
camv = [x for x in msgs(got) if x["op"] == "camera"]
if mv:
    t, ts = mv[-1]["motion_t"], mv[-1]["motion_times"]
    say("cles de la sphere : x=%s t=%s (fps %s)" % (t, ts, fps))
verdict(not bad(got) and mv and len(mv[-1]["motion_t"]) == 3 and abs((ts[2] - ts[0]) - 0.5 / fps) < 1e-6
        and 0.3 < t[2] - t[0] < 0.7 and t[0] < t[1] < t[2],
        "sphere animee : 3 cles sur une demi-frame centree, deplacement en secondes")
verdict(camv and abs(camv[-1].get("shutter_close", 0) - camv[-1].get("shutter_open", 0) - 0.5 / fps) < 1e-6,
        "camera : shutter_open/close %s" % ([camv[-1].get("shutter_open"), camv[-1].get("shutter_close")] if camv else None))
ix.cmds.SetValues([str(rend) + ".motion_blur_mode"], ["0"])
got = J.wait(lambda es: "end" in ops(es), 10)
mv = [x for x in msgs(got) if x.get("id") == str(ball)]
verdict(mv and mv[-1]["op"] == "mesh" and "motion_t" not in mv[-1],
        "flou coupe : la sphere est renvoyee sans cles (%s)" % [x["op"] for x in mv])

# --- 8. AOV : demande, table, canaux de l'EXR --------------------------------
say("--- AOV")
AOVS = ["depth", "albedo", "lux_light_group_0", "lux_object_mask"]   # L-19 : groupe 0 = 1re lumiere
lux_set(layer, "object_mask_id", 1)
lux_set_aovs(layer, AOVS)
ix.cmds.SetValue(str(layer) + ".render_mode", ["1"])
lux_set(layer, "halt_spp", 16)
pump(0.5)
compute(image, 30)
got = J.wait(lambda es: any(x.get("event") == "done" for x in es), 30)
rends = [x for x in msgs(got) if x["op"] == "render"]
outs = rends[-1].get("outputs") if rends else None
WANT = ["DEPTH", "ALBEDO", "RADIANCE_GROUP_1", "OBJECT_ID_MASK_1"]
verdict(rends and rends[-1].get("mode") == "final" and sorted(outs or []) == sorted(WANT),
        "render final avec outputs %s" % outs)
shm = [x for x in got if x.get("event") == "shm"]
verdict(shm and shm[-1].get("ok") is not False and shm[-1].get("aovs") == outs,
        "memoire partagee assez grande pour la table d'AOV : %s" % (shm[-1] if shm else None))
pump(0.5)
compute(image, 30)
handle = image.get_module().get_image(FULL)
path = os.path.join(OUT, "aov_final.exr")
ix.save_image(handle, path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
# Valeurs du faux serveur : sortie k, canal i -> 10(k+1)+i (+0,5 dans le quart haut)
CHANNELS = {"DEPTH": ["depth.Z"], "ALBEDO": ["albedo.red", "albedo.green", "albedo.blue"],
            "RADIANCE_GROUP_1": ["lux_light_group_0.red", "lux_light_group_0.green", "lux_light_group_0.blue"],
            "OBJECT_ID_MASK_1": ["lux_object_mask.value"]}
expect = {"albedo.alpha": 1}
for k, label in enumerate(outs or []):
    for i, c in enumerate(CHANNELS.get(label, [])):
        expect[c] = 10 * (k + 1) + i
json.dump(expect, open(path + ".expect.json", "w"))     # cnode coupe les longues lignes

# AOV retires -> canaux retires
lux_set_aovs(layer, ["depth"])
pump(0.5)
compute(image, 30)
J.wait(lambda es: any(x.get("event") == "done" for x in es), 30)
pump(0.3)
compute(image, 30)
path2 = os.path.join(OUT, "aov_depth_seul.exr")
ix.save_image(image.get_module().get_image(FULL), path2, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
json.dump({"depth.Z": 10, "!albedo.red": 0}, open(path2 + ".expect.json", "w"))

ix.cmds.DeleteItems([str(image)])
pump(1.0)
say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
