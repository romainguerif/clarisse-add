# -*- coding: utf-8 -*-
"""Commun aux bancs cnode du layer LuxCore (Python 3.7 de Clarisse).

Charge par exec() en tete de chaque script de banc :

    exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

LUX_LAYER_CLASS (pose par luxcore_layer_run.py) choisit la classe testee :
  LayerLux        module ModuleLayer3d ; les reglages LuxCore (halt_spp,
                  halt_time, caustics, server_python...) sont sur son renderer
                  RendererLux, cree et assigne ici ;
  LayerLuxSimple  module ModuleLayerScene ; reglages sur le layer.
"""
import os

LAYER_CLASS = os.environ.get("LUX_LAYER_CLASS", "LayerLux")
RENDERER_ATTRS = ("halt_spp", "halt_time", "caustics", "caustics_idle_s", "denoise", "server_python",
                  "object_mask_id", "material_mask_id")
_LUX_RENDERERS = {}


def add_lux_layer(image, cls=None, renderer_name=None):
    """Ajoute un layer LuxCore a `image` et le rend. Pour LayerLux, cree un
    RendererLux et l'assigne (sans renderer, aucun AOV LuxCore)."""
    cls = cls or LAYER_CLASS
    ix.cmds.AddLayer(str(image) + ".layers", cls)
    layers = image.get_attribute("layers")
    layer = layers.get_object(layers.get_value_count() - 1) if layers.get_value_count() else None
    if layer is not None and cls == "LayerLux":
        ctx = str(image.get_context())
        rname = renderer_name or (image.get_name() + "_lux")
        rend = ix.cmds.CreateObject(rname, "RendererLux", "Global", ctx)
        layer.get_attribute("renderer").set_object(rend)
        _LUX_RENDERERS[str(layer)] = rend
    return layer


def lux_target(layer, name):
    """L'objet qui porte le reglage `name` pour cette classe de layer."""
    if layer.get_class_name() == "LayerLux" and name in RENDERER_ATTRS:
        rend = layer.get_attribute("renderer").get_object()
        if rend is not None:
            return rend
    return layer


def lux_set(layer, name, value):
    ix.cmds.SetValue(str(lux_target(layer, name)) + "." + name, [str(value)])


def lux_get(layer, name):
    return lux_target(layer, name).get_attribute(name)


def lux_set_aovs(layer, groups):
    """Choisit les AOV : selected_aov_list (comme l'AOV Editor) pour LayerLux,
    cases aov_<groupe> pour LayerLuxSimple."""
    if layer.get_class_name() == "LayerLux":
        sel = layer.get_attribute("selected_aov_list")
        en = layer.get_attribute("enabled_aov_list")
        sel.set_value_count(len(groups))
        en.set_value_count(len(groups))
        for i, g in enumerate(groups):
            sel.set_string(g, i)
            en.set_bool(True, i)
        # (le minuteur du layer releve la liste 4 fois par seconde)
    else:
        for a in range(layer.get_attribute_count()):
            n = str(layer.get_attribute(a).get_name())
            if n.startswith("aov_") and n != "aov_interactive":
                want = n[4:] in groups
                if layer.get_attribute(a).get_bool() != want:
                    ix.cmds.SetValue(str(layer) + "." + n, ["1" if want else "0"])
