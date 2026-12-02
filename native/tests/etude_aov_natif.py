# -*- coding: utf-8 -*-
"""Sonde jetable (etude Render/AOV, docs/clarisse-render-aov.md).

Script cnode (Python 3.7 de Clarisse) : monte un Layer 3D natif avec deux AOV
choisis (depth, albedo), marque l'image ET le layer `render_to_disk`, sauve le
projet, et journalise : le gestionnaire de canaux (groupes d'AOV et noms de
canaux), les preferences de sortie des AOV, ce que le module Layer3d expose.

    cnode empty.project -script etude_aov_natif.py   (OUT via ETUDE_OUT)

Le rendu batch se fait ensuite par `cnode <OUT>/natif.project` sans -image.
"""
import io
import os

OUT = os.environ.get("ETUDE_OUT", r"J:\_WINDOWSTEMP\etude_aov")
if not os.path.isdir(OUT):
    os.makedirs(OUT)
lines = []


def say(text):
    lines.append(u"%s" % text)


def create(name, cls):
    return ix.cmds.CreateObject(name, cls, "Global", "project:/")


def setv(item, attribute, *values):
    ix.cmds.SetValues([str(item) + "." + attribute], [str(v) for v in values])


def setvec(item, attribute, *values):
    ix.cmds.SetValues(["%s.%s[%d]" % (str(item), attribute, i) for i in range(len(values))],
                      [str(v) for v in values])


try:
    app = ix.application
    # -- preferences de sortie des AOV (AppBase, framework.py:25692-25702)
    for name in ("output_aovs_in_all_format", "split_aovs_in_separate_files", "get_use_aov_config_file"):
        try:
            say("PREF %s = %s" % (name, getattr(app, name)()))
        except Exception as e:
            say("PREF %s : %s" % (name, e))

    # -- gestionnaire de canaux (of_channel_manager.h)
    cm = app.get_channel_manager()
    say("CM layers=%d channels=%d" % (cm.get_layer_count(), cm.get_channel_count()))
    for i in range(cm.get_layer_count()):
        names = ix.api.CoreStringVector()
        cm.get_channel_names(i, names)
        say("CM %3d %-45s flags=%d blend=%s filt=%s hint=%s chans=%s" % (
            i, cm.get_layer_name(i), cm.get_layer_flags(i), cm.get_blending_mode(i),
            cm.get_filtering_mode(i), cm.get_visual_hint_mode(i),
            [names[k] for k in range(names.get_count())]))

    renderer = create("raytracer", "RendererRaytracer")
    setv(renderer, "anti_aliasing_sample_count", 2)
    cam = create("cam", "CameraPerspective")
    setvec(cam, "translate", 0, 1, 8)
    if os.environ.get("ETUDE_ANIM"):
        ix.cmds.SetKey([str(cam) + ".translate[0]"], 1.0 / 24.0, [0.0], 0)
        ix.cmds.SetKey([str(cam) + ".translate[0]"], 2.0 / 24.0, [3.0], 0)
    sun = create("sun", "LightPhysicalDistant")
    setvec(sun, "rotate", -40, 25, 0)
    ball = create("ball", "GeometrySphere")

    image = create("img", "Image")
    setv(image, "resolution_mode", 1)
    setvec(image, "resolution", 320, 180)
    setv(image, "resolution_multiplier", 2)
    ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
    layer = image.get_attribute("layers").get_object(0)
    setv(layer, "active_camera", str(cam))
    setv(layer, "renderer", str(renderer))

    sel = layer.get_attribute("selected_aov_list")
    ena = layer.get_attribute("enabled_aov_list")
    aovs = ["depth", "albedo"]
    sel.set_value_count(len(aovs))
    ena.set_value_count(len(aovs))
    for k, a in enumerate(aovs):
        sel.set_string(a, k)
        ena.set_bool(True, k)

    # sorties : image et layer
    setv(image, "render_to_disk", 1)
    setv(image, "save_as", os.path.join(OUT, "natif_image").replace("\\", "/"))
    setv(image, "format", 1)
    setv(layer, "render_to_disk", 1)
    setv(layer, "save_as", os.path.join(OUT, "natif_layer").replace("\\", "/"))
    setv(layer, "format", 1)
    for it in (image, layer):
        setv(it, "first_frame", 1)
        setv(it, "last_frame", 2)

    mod = layer.get_module()
    say("MODULE layer: %s ; is ModuleLayer3d: %s ; is ModuleLayerScene: %s" % (
        type(mod).__name__, isinstance(mod, ix.api.ModuleLayer3d), isinstance(mod, ix.api.ModuleLayerScene)))
    for meth in ("get_available_aovs", "get_selected_aovs_channels", "get_defined_aov_groups", "get_export_aovs"):
        try:
            v = getattr(mod, meth)()
            try:
                v = [v[k] for k in range(v.get_count())]
            except Exception:
                pass
            say("MODULE %s -> %s" % (meth, v))
        except Exception as e:
            say("MODULE %s : %s" % (meth, e))

    say("layer path=%s image path=%s" % (layer, image))
    app.save_project(os.path.join(OUT, "natif.project"))
    say("SAVED")
except Exception as e:
    import traceback
    say("ERREUR %s\n%s" % (e, traceback.format_exc()))

io.open(os.path.join(OUT, "natif_build.log"), "w", encoding="utf-8").write(u"\n".join(lines))
