# -*- coding: utf-8 -*-
"""Calibrage des lumieres : la meme scene rendue par le moteur de Clarisse
(Layer3d + RendererRaytracer) et par LuxCore (LayerLux, vrai serveur), une
lumiere a la fois, intensite 1 et exposition 0.

Lance par `luxcore_layer_run.py --real` (deuxieme passe cnode). Python 3.7.
Ecrit dans CLARISSE_ADD_OUT :
  calib_clarisse_<cas>.exr   calib_lux_<cas>.exr
Le lanceur mesure ensuite les luminances moyennes du sol eclaire et de la
sphere, et en deduit le rapport Clarisse / LuxCore par type de lumiere.

Scene : celle de luxcore_layer_make_scene.py (camera, polysphere, polygrid
10x10), plus un materiau diffus 0,5 explicite cote Clarisse -- le gris par
defaut du serveur LuxCore (kd 0,5, Lambert) -- pour ne comparer QUE les
lumieres.
"""
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
W, H = 320, 180
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
CASES = os.environ.get("LUX_CALIB_CASES", "lamp,lamp_r05,sun,plane,env,spot").split(",")
MIN_SPP = int(os.environ.get("LUX_CALIB_SPP", "128"))


def say(text):
    print("LUXCHECK| " + text)


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        ix.application.wait_for_events()


def compute(image, timeout=120.0):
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
    path = os.path.join(OUT, name)
    ix.save_image(handle, path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
    say("%s ecrit" % name)


def setv(obj, attr, values):
    if not isinstance(values, (list, tuple)):
        values = [values]
    if len(values) == 1:
        ix.cmds.SetValues([str(obj) + "." + attr], [str(values[0])])
    else:
        ix.cmds.SetValues([str(obj) + "." + attr + "[%d]" % i for i in range(len(values))],
                          [str(v) for v in values])


def make_image(name, layer_class):
    image = ix.cmds.CreateObject(name, "Image", "Global", ctx)
    setv(image, "resolution_mode", 1)
    setv(image, "resolution_multiplier", 2)
    pump(0.1)
    setv(image, "resolution", [W, H])
    res = image.get_attribute("resolution")
    if (res.get_long(0), res.get_long(1)) != (W, H):
        res.set_long(W, 0)
        res.set_long(H, 1)
    if layer_class.startswith("LayerLux"):
        layer = add_lux_layer(image)
    else:
        ix.cmds.AddLayer(str(image) + ".layers", layer_class)
        layers = image.get_attribute("layers")
        layer = layers.get_object(layers.get_value_count() - 1)
    layer.get_attribute("active_camera").set_object(cam)
    return image, layer


# --- scene -----------------------------------------------------------------
ctx = "project:/"
cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
setv(cam, "translate", [0, 2, 7])
setv(cam, "rotate", [-12, 0, 0])
ball = ix.cmds.CreateObject("ball", "GeometryPolysphere", "Global", ctx)
setv(ball, "translate", [0, 1, 0])
setv(ball, "spans", 48)
floor = ix.cmds.CreateObject("floor", "GeometryPolygrid", "Global", ctx)
setv(floor, "scale", [10, 1, 10])

gray = ix.cmds.CreateObject("gray", "MaterialPhysicalDiffuse", "Global", ctx)
setv(gray, "front_color", [0.5, 0.5, 0.5])
setv(gray, "front_gain", 1)
setv(gray, "roughness", 0)
# Pose par `override_material` du Layer3d (plus bas) : l'attribut `materials`
# des geometries n'a encore aucun emplacement a ce stade (mesure : 0 slot).

lights = {}
lamp = ix.cmds.CreateObject("lamp", "LightPhysicalSphere", "Global", ctx)
setv(lamp, "translate", [2, 5, 3])
lights["lamp"] = lamp
lights["lamp_r05"] = lamp            # meme lumiere, rayon 0.5
sun = ix.cmds.CreateObject("sun", "LightPhysicalDistant", "Global", ctx)
setv(sun, "rotate", [-60, 30, 0])    # vers le bas, de la gauche-avant
lights["sun"] = sun
plane = ix.cmds.CreateObject("plane", "LightPhysicalPlane", "Global", ctx)
setv(plane, "translate", [0, 4, 1])
setv(plane, "rotate", [-90, 0, 0])   # -Z local -> vers le bas
lights["plane"] = plane
lights["plane_r2"] = plane         # meme plan, rayon 2 (surface x4)
env = ix.cmds.CreateObject("env", "LightPhysicalEnvironment", "Global", ctx)
lights["env"] = env
spot = ix.cmds.CreateObject("spot", "LightPhysicalSpot", "Global", ctx)
setv(spot, "translate", [0, 5, 2])
setv(spot, "rotate", [-90, 0, 0])    # -Z local -> vers le bas
setv(spot, "cone_angle", 120)        # large : sol et sphere dans le cone
setv(spot, "falloff_angle", 1)
lights["spot"] = spot
lights["spot_r05"] = spot          # meme spot, rayon 0.5
lights["spot_c60"] = spot          # meme spot, cone total 60
spot_radius = spot.get_attribute("radius").get_double()
say("rayon du spot par defaut : %s" % spot_radius)

for name, obj in lights.items():
    setv(obj, "intensity", 1)
    setv(obj, "exposure", 0)
for obj in set(lights.values()):
    say("%s : %s intensity_unit=%d radius=%s" % (obj.get_name(), obj.get_class_name(),
        obj.get_attribute("intensity_unit").get_long(),
        obj.get_attribute("radius").get_double() if obj.get_attribute("radius") else "-"))


def only(case):
    for obj in set(lights.values()):
        setv(obj, "enable", 1 if obj is lights[case] else 0)
    setv(lamp, "radius", 0.5 if case == "lamp_r05" else 0.005)
    setv(spot, "radius", 0.5 if case == "spot_r05" else spot_radius)
    setv(spot, "cone_angle", 60 if case == "spot_c60" else 120)
    setv(plane, "radius", 2 if case == "plane_r2" else 1)


# --- 1. Clarisse ---------------------------------------------------------------
renderer = ix.cmds.CreateObject("rt", "RendererRaytracer", "Global", ctx)
setv(renderer, "anti_aliasing_sample_count", 64)
cimg, clayer = make_image("img_clarisse", "Layer3d")
clayer.get_attribute("renderer").set_object(renderer)
clayer.get_attribute("override_material").set_object(gray)
om = clayer.get_attribute("override_material").get_object()
say("materiau de remplacement du Layer3d : %s" % (om.get_full_name() if om else "AUCUN"))
for case in CASES:
    only(case)
    t0 = time.time()
    save(cimg, "calib_clarisse_%s.exr" % case)
    say("clarisse %s : %.1f s" % (case, time.time() - t0))
ix.cmds.DeleteItems([str(cimg)])
pump(0.5)

# --- 2. LuxCore ---------------------------------------------------------------
limg, llayer = make_image("img_lux", LAYER_CLASS)


def spp():
    state = llayer.get_attribute("server_state").get_string()
    try:
        return int(state.split(" spp")[0].split(",")[-1]), state
    except ValueError:
        return -1, state


def settle(case, timeout=60):
    mod = limg.get_module()
    t0 = time.time()
    dropped = False
    before, _ = spp()
    while time.time() - t0 < timeout:
        ix.application.wait_for_events()
        if mod.is_image_dirty(FULL):
            compute(limg, 2.0)
        n, state = spp()
        if n >= 0 and (before < 0 or n < before):
            dropped = True
        if dropped and n >= MIN_SPP:
            break
    pump(0.3)
    compute(limg, 2.0)
    say("lux %s : '%s' apres %.1f s" % (case, spp()[1], time.time() - t0))


compute(limg)
for case in CASES:
    only(case)
    pump(0.2)
    compute(limg)
    settle(case)
    save(limg, "calib_lux_%s.exr" % case)
ix.cmds.DeleteItems([str(limg)])
pump(1.5)
say("calibrage termine")
