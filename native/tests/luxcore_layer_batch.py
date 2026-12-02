# -*- coding: utf-8 -*-
"""Banc du rendu final bloquant de LayerLux (critere 5 : batch, Render Manager).

Lance par `luxcore_layer_run.py --batch`, SANS CLARISSE_LUX_CNODE_INTERACTIVE :
hors interface, le layer rend en Final et get_image attend la fin du rendu
(docs/clarisse-render-aov.md §1.3). Python 3.7.

A. Dans ce script : compute_image bloque jusqu'a `done`, l'image rendue est
   celle du rendu fini (spp >= halt_spp).
B. Le script marque image et layer `render_to_disk`, sauve le projet
   batch.project, puis les demarque (sinon cnode les rendrait aussi apres le
   script). Le lanceur relance ensuite `cnode batch.project` sans script :
   c'est le chemin du Render Manager.
"""
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
HALT = 32
ctx = "project:/"
results = []


def say(t):
    print("LUXCHECK| " + t)


def verdict(ok, what):
    results.append(bool(ok))
    say("VERDICT %s : %s" % ("OK   " if ok else "ECHEC", what))


def setv(obj, attr, values):
    if not isinstance(values, (list, tuple)):
        ix.cmds.SetValues([str(obj) + "." + attr], [str(values)])
    else:
        ix.cmds.SetValues([str(obj) + "." + attr + "[%d]" % i for i in range(len(values))], [str(v) for v in values])


cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
setv(cam, "translate", [0, 1, 6])
ball = ix.cmds.CreateObject("ball", "GeometryPolysphere", "Global", ctx)
lamp = ix.cmds.CreateObject("lamp", "LightPhysicalSphere", "Global", ctx)
image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
setv(image, "resolution_mode", 1)
setv(image, "resolution_multiplier", 2)
res = image.get_attribute("resolution")
res.set_long(320, 0)
res.set_long(180, 1)
layer = add_lux_layer(image)
layer.get_attribute("active_camera").set_object(cam)
lux_set(layer, "halt_spp", HALT)

say("--- A. evaluation bloquante dans cnode (render_mode laisse sur Interactif)")
mod = image.get_module()
t0 = time.time()
mod.compute_image(FULL, FULL)
# compute_image ne fait que lancer l'evaluation : attendre l'image propre.
while (mod.is_image_dirty(FULL) or ix.application.is_evaluating()) and time.time() - t0 < 120:
    ix.application.wait_for_events()
dt = time.time() - t0
end = time.time() + 1.0          # le minuteur publie server_state (4 fois/s au plus)
while time.time() < end:
    ix.application.wait_for_events()
# En final, server_state n'est pas mis a jour (l'ecrire resalirait l'image) :
# on lit le journal du layer.
LOG = os.path.join(os.environ.get("APPDATA", ""), "Isotropix", "Clarisse", "luxcore_layer.log")
with open(LOG, "r", encoding="utf-8", errors="replace") as f:
    tail = f.read()[-20000:]
finals = [l for l in tail.splitlines() if "rendu final termine" in l]
last = finals[-1] if finals else ""
say("compute_image rendu en %.2f s ; journal : %s" % (dt, last[-120:]))
try:
    spp = int(last.split(" spp")[0].split(",")[-1])
except ValueError:
    spp = -1
starts = tail.count("rendu final bloquant")
verdict(spp >= HALT and dt < 60, "hors interface, get_image a attendu la fin du rendu : %d spp >= %d en %.1f s" % (spp, HALT, dt))
handle = mod.get_image(FULL)
ix.save_image(handle, os.path.join(OUT, "batch_inscript"), 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
print("LUXIMG| batch_inscript fake")

say("--- B. projet pour le rendu sur disque")
# AOV choisis (AOV Editor / cases) : ils doivent sortir dans l'EXR du Render Manager
lux_set_aovs(layer, ["depth", "lux_light_group_0"])
for item, name in ((image, "image"), (layer, "layer")):
    setv(item, "render_to_disk", 1)
    setv(item, "save_as", os.path.join(OUT, "batch_%s" % name).replace("\\", "/"))
    setv(item, "first_frame", 1)
    setv(item, "last_frame", 1)
ix.application.save_project(os.path.join(OUT, "batch.project"))
# Revue L-5 : meme projet, interpreteur introuvable (sans json) -> le rendu
# sur disque ne doit pas ecrire un fichier « reussi ».
for item, name in ((image, "image"), (layer, "layer")):
    setv(item, "save_as", os.path.join(OUT, "batch_fail_%s" % name).replace("\\", "/"))
python_before = lux_get(layer, "server_python").get_string()
lux_set(layer, "server_python", "C:\\introuvable\\python.exe")
ix.application.save_project(os.path.join(OUT, "batch_fail.project"))
lux_set(layer, "server_python", python_before)
for item in (image, layer):
    setv(item, "render_to_disk", 0)
say("projet sauve : %s" % os.path.join(OUT, "batch.project"))
ix.cmds.DeleteItems([str(image)])
say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
