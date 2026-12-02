# -*- coding: utf-8 -*-
"""Banc cnode du layer LayerProbe (native/layer_probe).

Lance par `run_layer_probe.py`, qui passe le dossier de sortie dans
CLARISSE_ADD_OUT et lit la sortie. Python 3.7 : pas de f-string.

Ce que ce script prouve, chaque point par une ligne `VERDICT` :
  1. la classe LayerProbe est chargee depuis layer_probe.dll ;
  2. un layer LayerProbe se cree dans une image ;
  3. l'image se calcule a la bonne taille et s'ecrit sur disque ;
  4. un deplacement d'objet, de camera, un attribut de geometrie arrivent
     dans on_attribute_change (les lignes [LayerProbe] du log le montrent) ;
  5. en mode 1, le minuteur resalit l'image tout seul, sans que le script
     touche a rien.
"""
import os
import time

OUT = os.environ.get("CLARISSE_ADD_OUT", os.path.join(os.getcwd(), "layer_probe_out"))
if not os.path.isdir(OUT):
    os.makedirs(OUT)

W, H = 320, 180
FULL = ix.api.ModuleImageQuality.QUALITY_FULL


def say(text):
    print("PROBE| " + text)


def verdict(ok, what):
    say("VERDICT %s : %s" % ("OK   " if ok else "ECHEC", what))


def pump(seconds):
    """Laisse tourner la boucle d'evenements -- c'est la que vivent les
    minuteurs de l'application."""
    end = time.time() + seconds
    while time.time() < end:
        ix.application.wait_for_events()


def size_of(handle):
    for path in (("get_canvas", "get_width", "get_height"), (None, "get_width", "get_height")):
        try:
            target = getattr(handle, path[0])() if path[0] else handle
            return getattr(target, path[1])(), getattr(target, path[2])()
        except Exception:
            continue
    return None


def render(image, name):
    mod = image.get_module()
    if mod.is_image_dirty(FULL):
        mod.compute_image(FULL, FULL)
    while mod.is_image_dirty(FULL):
        ix.application.wait_for_events()
    while ix.application.is_evaluating():
        ix.application.wait_for_events()
    handle = mod.get_image(FULL)
    if handle is None:
        say("%s : aucune image" % name)
        return None
    path = os.path.join(OUT, name)
    ix.save_image(handle, path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
    size = size_of(handle)
    written = [f for f in os.listdir(OUT) if f.startswith(name + ".")]
    say("%s : taille %s, fichiers %s" % (name, size, written))
    return size, written


# --- 1. chargement ---------------------------------------------------------
classes = ix.application.get_factory().get_classes()
found = classes.exists("LayerProbe")
dso = classes.get("LayerProbe").get_dso_filename() if found else ""
verdict(found and dso.lower().endswith("layer_probe.dll"), "classe LayerProbe declaree par %s" % dso)
if not found:
    raise SystemExit

# --- 2. scene et layer -----------------------------------------------------
cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
ix.cmds.SetValues([str(cam) + ".translate[2]"], ["6"])
ball = ix.cmds.CreateObject("ball", "GeometrySphere", "Global", "project:/")

image = ix.cmds.CreateObject("img", "Image", "Global", "project:/")
# resolution_multiplier est un PRESET, pas un facteur : "2" = 100 %, "1" = 50 %.
# resolution est read_only tant que resolution_mode ne vaut pas 1 (User-defined).
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
pump(0.1)
ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], [str(W), str(H)])
res = image.get_attribute("resolution")
if (res.get_long(0), res.get_long(1)) != (W, H):
    res.set_long(W, 0)
    res.set_long(H, 1)
say("image : resolution=%d x %d, multiplicateur (preset)=%d"
    % (res.get_long(0), res.get_long(1), image.get_attribute("resolution_multiplier").get_long()))
ix.cmds.AddLayer(str(image) + ".layers", "LayerProbe")   # renvoie None meme quand ca marche
layers = image.get_attribute("layers")
layer = layers.get_object(0) if layers.get_value_count() else None
verdict(layer is not None and layer.get_class_name() == "LayerProbe",
        "layer cree : %s" % (layer.get_full_name() if layer else "aucun"))
if layer is None:
    raise SystemExit

layer.get_attribute("active_camera").set_object(cam)
layer.get_attribute("watched_object").set_object(ball)
ix.cmds.SetValue(str(layer) + ".max_passes", ["8"])
ix.cmds.SetValue(str(layer) + ".pass_delay_ms", ["20"])
ix.cmds.SetValue(str(layer) + ".refresh_mode", ["0"])
pump(0.2)

# --- 3. mode 0 : evaluation progressive ------------------------------------
say("--- mode 0 : progressif dans l'evaluation")
t0 = time.time()
result = render(image, "mode0_initial")
say("mode0_initial calcule en %.2f s" % (time.time() - t0))
verdict(result is not None and result[0] == (W, H) and result[1],
        "image %dx%d calculee et ecrite (mode 0)" % (W, H))

# --- 4. changements de scene -----------------------------------------------
say("--- changement : objet observe deplace (ball.translate[0] = 1)")
ix.cmds.SetValues([str(ball) + ".translate[0]"], ["1"])
pump(0.2)
say("--- changement : camera deplacee (cam.translate[1] = 0.5)")
ix.cmds.SetValues([str(cam) + ".translate[1]"], ["0.5"])
pump(0.2)
say("--- changement : attribut de geometrie (ball.radius = 0.5)")
ix.cmds.SetValues([str(ball) + ".radius"], ["0.5"])
pump(0.2)
say("--- changement : attribut du layer (max_passes = 6)")
ix.cmds.SetValue(str(layer) + ".max_passes", ["6"])
pump(0.2)
result = render(image, "mode0_apres_changements")
verdict(result is not None and result[0] == (W, H), "image recalculee apres changements")

# --- 5. mode 1 : reevaluation pilotee par le minuteur ----------------------
say("--- mode 1 : reevaluation a chaque passe")
ix.cmds.SetValue(str(layer) + ".pass_delay_ms", ["150"])
ix.cmds.SetValue(str(layer) + ".refresh_mode", ["1"])
mod = image.get_module()
render(image, "mode1_premiere")
redirtied = 0
end = time.time() + 2.5
while time.time() < end:
    ix.application.wait_for_events()
    if mod.is_image_dirty(FULL):
        redirtied += 1
        render(image, "mode1_derniere")
say("mode 1 : l'image s'est resalie seule %d fois en 2,5 s" % redirtied)
verdict(redirtied >= 2, "le minuteur resalit l'image sans intervention (%d fois)" % redirtied)
say("FIN")
