# -*- coding: utf-8 -*-
"""Cree un renderer LuxCore (RendererLux) et l'assigne aux layers selectionnes.

Script de shelf (Python 3.7 de Clarisse). Sans selection exploitable, il cree
quand meme le renderer et le dit dans le log. Un LayerLux sans RendererLux n'a
aucun AOV dans l'AOV Editor (docs/clarisse-render-aov.md §2.6).

Utilisable aussi depuis un autre script :
    LUX_NO_MAIN = True
    exec(open(".../luxcore_renderer_make.py").read())
    renderer = create_renderer("project:/")
    assign_renderer(layer, renderer)
"""


def create_renderer(context="project:/", name="luxcore_renderer"):
    """Cree un RendererLux dans `context` et le rend."""
    renderer = ix.cmds.CreateObject(name, "RendererLux", "Global", context)
    if renderer is None:
        ix.log_error("RendererLux introuvable : le module luxcore_renderer n'est pas charge.")
    return renderer


def assign_renderer(layer, renderer):
    """Pose `renderer` dans l'attribut `renderer` du layer. Rend True si fait."""
    if layer is None or renderer is None or layer.get_attribute("renderer") is None:
        return False
    ix.cmds.SetValues([str(layer) + ".renderer"], [str(renderer)])
    return True


def selected_layers():
    """Les objets selectionnes qui ont un attribut `renderer` (layers de scene) ;
    une image selectionnee donne ses layers."""
    layers = []
    try:
        count = ix.selection.get_count()
    except Exception:
        return layers
    for i in range(count):
        item = ix.selection[i]
        try:
            obj = item.to_object() if hasattr(item, "to_object") else item
        except Exception:
            obj = item
        if obj is None:
            continue
        if obj.get_attribute("renderer") is not None:
            layers.append(obj)
        elif obj.get_attribute("layers") is not None:
            attr = obj.get_attribute("layers")
            for k in range(attr.get_value_count()):
                sub = attr.get_object(k)
                if sub is not None and sub.get_attribute("renderer") is not None:
                    layers.append(sub)
    return layers


def main():
    renderer = create_renderer()
    if renderer is None:
        return
    done = [str(l) for l in selected_layers() if assign_renderer(l, renderer)]
    if done:
        ix.log_info("RendererLux %s assigne a : %s" % (renderer, ", ".join(done)))
    else:
        ix.log_info("RendererLux %s cree ; selectionner un layer (ou une image) pour l'assigner." % renderer)


if not globals().get("LUX_NO_MAIN"):
    main()
