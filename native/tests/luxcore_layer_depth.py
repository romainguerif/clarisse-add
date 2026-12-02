# -*- coding: utf-8 -*-
"""Banc cnode, VRAI serveur : l'AOV depth est-il une profondeur Z camera ?

Camera a l'origine regardant -Z, mur (polygrid tourne de 90 degres) a 5 m :
en Z, depth.Z vaut 5 partout ; une distance le long du rayon vaudrait 5/cos(t)
au bord (~5,6 au coin pour un champ horizontal de 60 degres). Rendu final
16 spp, 320x180 ; l'EXR est relu par luxcore_layer_run.py (--real).
"""
import json
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
ctx = "project:/"
cam = ix.cmds.CreateObject("cam", "CameraPerspectiveAdvanced", "Global", ctx)
ix.cmds.SetValues([str(cam) + ".horizontal_field_of_view"], ["60"])
wall = ix.cmds.CreateObject("mur", "GeometryPolygrid", "Global", ctx)
ix.cmds.SetValues([str(wall) + ".rotate[0]", str(wall) + ".translate[2]", str(wall) + ".scale[0]", str(wall) + ".scale[2]"],
                  ["90", "-5", "40", "40"])
env = ix.cmds.CreateObject("ciel", "LightPhysicalEnvironment", "Global", ctx)
image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
res = image.get_attribute("resolution")
res.set_long(320, 0)
res.set_long(180, 1)
layer = add_lux_layer(image)
layer.get_attribute("active_camera").set_object(cam)
lux_set(layer, "halt_spp", 16)
lux_set_aovs(layer, ["depth"])
ix.cmds.SetValue(str(layer) + ".render_mode", ["1"])
mod = image.get_module()
t0 = time.time()
end = t0 + 240
mod.compute_image(FULL, FULL)
while (mod.is_image_dirty(FULL) or ix.application.is_evaluating()) and time.time() < end:
    ix.application.wait_for_events()
    if mod.is_image_dirty(FULL) and not ix.application.is_evaluating():
        mod.compute_image(FULL, FULL)
path = os.path.join(OUT, "real_depth.exr")
ix.save_image(mod.get_image(FULL), path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
json.dump({"hfov": 60, "wall": 5.0}, open(path + ".depth.json", "w"))
print("LUXCHECK| depth : rendu en %.1f s, %s" % (time.time() - t0, path))
ix.cmds.DeleteItems([str(image)])
time.sleep(1.0)
print("LUXCHECK| BILAN depth")
