# -*- coding: utf-8 -*-
"""Comment declenche-t-on un rendu depuis un script, et remplit-on un groupe ?

Les deux dernieres inconnues du pilote. Le reste est acquis : `geometries` du
Layer3d est filtre sur Group et sert de groupe de bake, `inclusion_items`
remplit ce groupe, et `get_uv_range` donne les tuiles occupees.
"""
from __future__ import print_function

print("")
print("DEBUT" + "=" * 50)

print("--- commandes de rendu dans ix.cmds")
print("  " + ", ".join(sorted(n for n in dir(ix.cmds)
                              if "render" in n.lower() or "export" in n.lower()
                              or "save" in n.lower())))

print("")
print("--- dans ix.application")
print("  " + ", ".join(sorted(n for n in dir(ix.application)
                              if "render" in n.lower() or "image" in n.lower())))

image = ix.cmds.CreateObject("image", "Image", "Global", "project:/")
ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
module = image.get_module()
print("")
print("--- sur le module de l'Image")
print("  " + ", ".join(sorted(n for n in dir(module)
                              if not n.startswith("_")
                              and ("render" in n.lower() or "save" in n.lower()
                                   or "canvas" in n.lower()))))

# --- remplir un groupe explicitement ----------------------------------------

print("")
print("--- remplir un Group par inclusion_items")
grid = ix.cmds.CreateObject("a", "GeometryPolygrid", "Global", "project:/")
sphere = ix.cmds.CreateObject("b", "GeometrySphere", "Global", "project:/")
group = ix.cmds.CreateObject("lot", "Group", "Global", "project:/")

items = group.get_attribute("inclusion_items")
items.set_value_count(2)
items.set_object(grid, 0)
items.set_object(sphere, 1)
print("  inclusion_items : %d valeur(s)" % items.get_value_count())
for i in range(items.get_value_count()):
    got = items.get_object(i)
    print("    [%d] %s" % (i, got.get_name() if got is not None else "RIEN"))

# Le groupe se resout-il ? On le branche sur le layer pour voir s'il tient.
layer = image.get_attribute("layers").get_object(0)
ix.cmds.SetValue(str(layer) + ".geometries", [str(group)])
got = layer.get_attribute("geometries").get_object()
print("  branche sur layer.geometries : %s"
      % (got.get_name() if got is not None else "REFUSE"))

print("FIN" + "=" * 52)
