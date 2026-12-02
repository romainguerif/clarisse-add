# -*- coding: utf-8 -*-
"""Sonde jetable (etude Render/AOV). Script cnode (Python 3.7 de Clarisse).

Monte deux images, chacune avec un layer de la sonde C++ native/tests/etude_aov :
  imgA <- EtudeAovA (module ModuleLayerScene, comme LayerLux)
  imgB <- EtudeAovB (module ModuleLayer3d, attributs de Layer3d recopies),
          avec selected_aov_list = depth, albedo
image et layer marques render_to_disk, frame 1 seulement. Sauve le projet ;
le rendu batch se fait ensuite sans -image.
"""
import io
import os

OUT = os.environ.get("ETUDE_OUT", ".")
lines = []


def mark(t):
    io.open(os.path.join(OUT, "etude_aov_cpp.log"), "a", encoding="utf-8").write(u"PY %s\n" % t)


def say(t):
    lines.append(u"%s" % t)


def setv(item, attribute, *values):
    ix.cmds.SetValues([str(item) + "." + attribute], [str(v) for v in values])


try:
    cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
    if os.environ.get("ETUDE_ANIM"):
        # cle a t=0 et t=1 (unite inconnue : frames ou secondes, les deux donnent
        # une valeur differente aux frames 1 et 2)
        try:
            ix.cmds.SetKey([str(cam) + ".translate[0]"], 1.0 / 24.0, [0.0], 0)
            ix.cmds.SetKey([str(cam) + ".translate[0]"], 2.0 / 24.0, [3.0], 0)
            say("cles posees")
        except Exception as e:
            say("SetKey : %s" % e)
    for tag in ("A", "B"):
        image = ix.cmds.CreateObject("img" + tag, "Image", "Global", "project:/")
        setv(image, "resolution_mode", 1)
        setv(image, "resolution_multiplier", 2)
        ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], ["320", "180"])
        mark("avant AddLayer " + tag)
        ix.cmds.AddLayer(str(image) + ".layers", "EtudeAov" + tag)
        layer = image.get_attribute("layers").get_object(0)
        if layer is None:
            say("layer %s : ECHEC de creation" % tag)
            continue
        setv(layer, "active_camera", str(cam))
        mod = layer.get_module()
        say("layer %s = %s ; module python %s ; ModuleLayer3d? %s" % (
            tag, layer, type(mod).__name__, isinstance(mod, ix.api.ModuleLayer3d)))
        if tag == "B":
            sel = layer.get_attribute("selected_aov_list")
            ena = layer.get_attribute("enabled_aov_list")
            aovs = ["depth", "albedo", "lux_caustic"]
            sel.set_value_count(len(aovs))
            ena.set_value_count(len(aovs))
            for k, a in enumerate(aovs):
                sel.set_string(a, k)
                ena.set_bool(True, k)
            try:
                m3 = ix.api.ModuleLayer3d_cast(mod) if hasattr(ix.api, "ModuleLayer3d_cast") else mod
                av = m3.get_available_aovs()
                say("B get_available_aovs (%d) : %s" % (av.get_count(), [av[i] for i in range(av.get_count())]))
            except Exception as e:
                say("B get_available_aovs : %s" % e)
        for item, name in ((image, "image"), (layer, "layer")):
            setv(item, "render_to_disk", 1)
            setv(item, "save_as", os.path.join(OUT, "custom%s_%s" % (tag, name)).replace("\\", "/"))
            setv(item, "format", int(os.environ.get("ETUDE_FORMAT", "1")))
            if os.environ.get("ETUDE_COMP"):
                setv(item, "open_exr_output_compression_mode", int(os.environ["ETUDE_COMP"]))
            setv(item, "first_frame", 1)
            setv(item, "last_frame", 2 if tag == "A" else 1)
    mark("avant save_project")
    ix.application.save_project(os.path.join(OUT, "custom.project"))
    mark("apres save_project")
    say("SAVED")
except Exception as e:
    import traceback
    say("ERREUR %s\n%s" % (e, traceback.format_exc()))

io.open(os.path.join(OUT, "custom_build.log"), "w", encoding="utf-8").write(u"\n".join(lines))
