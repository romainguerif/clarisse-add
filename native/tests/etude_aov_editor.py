# -*- coding: utf-8 -*-
"""Sonde jetable (etude Render/AOV) : l'AOV Editor peut-il gerer les AOV LuxCore ?

Script cnode (Python 3.7 de Clarisse). Reproduit ce que fait widget_aov_editor.dll :
  1. le module du layer est-il un ModuleLayer3d (is_kindof C++) ;
  2. liste « disponibles » = ModuleLayer3d::get_available_aovs() -> indices de
     groupes du OfChannelManager, affiches par get_layer_name ;
  3. l'utilisateur glisse des AOV a droite -> le widget ecrit
     selected_aov_list / enabled_aov_list / aov_blend_override_list.
Layer : EtudeAovB (module derive de ModuleLayer3d), renderer : EtudeRendererLux
(cb_get_aovs annonce lux_caustic, lux_half, depth, albedo).
Puis image + layer render_to_disk, sauvegarde ; le rendu batch se fait apres.
"""
import io
import os

OUT = os.environ.get("ETUDE_OUT", ".")
lines = []


def say(t):
    lines.append(u"%s" % t)


def setv(item, attribute, *values):
    ix.cmds.SetValues([str(item) + "." + attribute], [str(v) for v in values])


def names(mod):
    cm = ix.application.get_channel_manager()
    av = mod.get_available_aovs()
    return [(av[i], cm.get_layer_name(av[i])) for i in range(av.get_count())]


try:
    cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
    rend = ix.cmds.CreateObject("lux_renderer", "EtudeRendererLux", "Global", "project:/")
    say("renderer : %s, module %s, ModuleRendererRaytracer? %s" % (
        rend, type(rend.get_module()).__name__, isinstance(rend.get_module(), ix.api.ModuleRendererRaytracer)))
    image = ix.cmds.CreateObject("img", "Image", "Global", "project:/")
    ix.cmds.AddLayer(str(image) + ".layers", "EtudeAovB")
    layer = image.get_attribute("layers").get_object(0)
    setv(layer, "active_camera", str(cam))
    mod = layer.get_module()
    say("layer : %s, module %s, ModuleLayer3d? %s" % (layer, type(mod).__name__, isinstance(mod, ix.api.ModuleLayer3d)))

    say("disponibles SANS renderer : %s" % names(mod))
    setv(layer, "renderer", str(rend))
    say("disponibles AVEC renderer Lux : %s" % names(mod))

    # ce que fait le widget quand on glisse des AOV a droite
    sel = layer.get_attribute("selected_aov_list")
    ena = layer.get_attribute("enabled_aov_list")
    aovs = ["lux_caustic", "lux_half", "depth"]
    sel.set_value_count(len(aovs))
    ena.set_value_count(len(aovs))
    for k, a in enumerate(aovs):
        sel.set_string(a, k)
        ena.set_bool(True, k)
    try:
        ch = mod.get_selected_aovs_channels()
        say("canaux AOV choisis (get_selected_aovs_channels) : %d" % ch.get_count())
    except Exception as e:
        say("get_selected_aovs_channels : %s" % e)

    for item, nm in ((image, "image"), (layer, "layer")):
        setv(item, "render_to_disk", 1)
        setv(item, "save_as", os.path.join(OUT, "editor_%s" % nm).replace("\\", "/"))
        setv(item, "format", 0)
        setv(item, "first_frame", 1)
        setv(item, "last_frame", 1)
    ix.application.save_project(os.path.join(OUT, "editor.project"))
    say("SAVED")
except Exception as e:
    import traceback
    say("ERREUR %s\n%s" % (e, traceback.format_exc()))

io.open(os.path.join(OUT, "editor_build.log"), "w", encoding="utf-8").write(u"\n".join(lines))
