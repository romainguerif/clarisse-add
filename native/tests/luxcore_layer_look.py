# -*- coding: utf-8 -*-
"""Banc cnode, VRAI serveur : une image a regarder (materiaux, matte, flou).

Scene 320x180 : sol MaterialPhysicalDiffuse + damier LuxTextureCheckerboard2d
(via un LuxMaterialMatte), sphere de verre LuxMaterialGlass, sphere disney
(MaterialPhysicalStandard rouge) animee en X avec motion blur, boite matte
(holdout : noire, alpha 0), un soleil. Rendu final 64 spp, AOV albedo.
Ecrit real_look.exr ; le lanceur en fait un PNG et mesure quelques regions.
"""
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
OFF = os.environ.get("LOOK_OFF", "").split(",")   # bissection : mb, matte, mats
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
ctx = "project:/"


def sv(o, attr, v):
    ix.cmds.SetValues([str(o) + "." + attr], [str(v)])


cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
sv(cam, "translate[1]", 2.0)
sv(cam, "translate[2]", 8.0)
sv(cam, "rotate[0]", -12.0)
floor = ix.cmds.CreateObject("sol", "GeometryPolygrid", "Global", ctx)
sv(floor, "scale[0]", 20)
sv(floor, "scale[2]", 20)
glass_ball = ix.cmds.CreateObject("boule_verre", "GeometryPolysphere", "Global", ctx)
sv(glass_ball, "translate[0]", -1.6)
sv(glass_ball, "translate[1]", 1.0)
red_ball = ix.cmds.CreateObject("boule_rouge", "GeometryPolysphere", "Global", ctx)
sv(red_ball, "translate[1]", 1.0)
sv(red_ball, "radius", 0.7)
box = ix.cmds.CreateObject("boite_matte", "GeometryPolybox", "Global", ctx)
sv(box, "translate[0]", 1.8)
sv(box, "translate[1]", 0.6)
if "matte" not in OFF:
    sv(box, "matte_object", 1)
    sv(box, "matte_alpha", 0)        # apres : grise tant que l'objet n'est pas matte
sun = ix.cmds.CreateObject("soleil", "LightPhysicalDistant", "Global", ctx)
sv(sun, "rotate[0]", -50)
sv(sun, "rotate[1]", 30)
sv(sun, "intensity", 3)
env = ix.cmds.CreateObject("ciel", "LightPhysicalEnvironment", "Global", ctx)
sv(env, "intensity", 0.3)

glass = ix.cmds.CreateObject("verre", "LuxMaterialGlass", "Global", ctx)
checker = ix.cmds.CreateObject("damier", "LuxTextureCheckerboard2d", "Global", ctx)
ix.cmds.SetValues([str(checker) + ".mapping__uvscale[0]", str(checker) + ".mapping__uvscale[1]"], ["10", "10"])
floor_mat = ix.cmds.CreateObject("sol_mat", "LuxMaterialMatte", "Global", ctx)
floor_mat.get_attribute("kd").set_texture(checker)
red = ix.cmds.CreateObject("rouge", "MaterialPhysicalStandard", "Global", ctx)
ix.cmds.SetValues([str(red) + ".diffuse_front_color[0]", str(red) + ".diffuse_front_color[1]", str(red) + ".diffuse_front_color[2]"],
                  ["0.8", "0.05", "0.05"])
for g in (floor, glass_ball, red_ball, box):
    g.get_module().get_geometry()
if "mats" not in OFF:
    sv(floor, "materials[0]", floor_mat)
    sv(glass_ball, "materials[0]", glass)
    sv(red_ball, "materials[0]", red)

fps = ix.application.get_factory().get_time().get_fps()
ix.cmds.SetKey([str(red_ball) + ".translate[0]"], -10.0 / fps, [-6.0], 0)
ix.cmds.SetKey([str(red_ball) + ".translate[0]"], 10.0 / fps, [6.0], 0)

image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
res = image.get_attribute("resolution")
res.set_long(320, 0)
res.set_long(180, 1)
layer = add_lux_layer(image)
layer.get_attribute("active_camera").set_object(cam)
rend = layer.get_attribute("renderer").get_object()
if rend is None:
    rend = ix.cmds.CreateObject("img_lux", "RendererLux", "Global", ctx)
    layer.get_attribute("renderer").set_object(rend)
for n, v in (("motion_blur_mode", 0 if "mb" in OFF else 2), ("motion_blur_settings", 1), ("motion_blur_sample_count", int(os.environ.get("LOOK_MB_N", "5"))),
             ("motion_blur_length", 1.0), ("motion_blur_direction", int(os.environ.get("LOOK_MB_DIR", "0")))):
    sv(rend, n, v)
lux_set(layer, "halt_spp", 64)
lux_set(layer, "halt_time", 60)
lux_set_aovs(layer, ["albedo"])
ix.cmds.SetValue(str(layer) + ".render_mode", ["1"])
mod = image.get_module()
t0 = time.time()
mod.compute_image(FULL, FULL)
while (mod.is_image_dirty(FULL) or ix.application.is_evaluating()) and time.time() < t0 + 300:
    ix.application.wait_for_events()
    if mod.is_image_dirty(FULL) and not ix.application.is_evaluating():
        mod.compute_image(FULL, FULL)
path = os.path.join(OUT, "real_look.exr")
ix.save_image(mod.get_image(FULL), path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
print("LUXCHECK| look : rendu en %.1f s -> %s" % (time.time() - t0, path))
ix.cmds.DeleteItems([str(image)])
time.sleep(1.0)
print("LUXCHECK| BILAN look")
