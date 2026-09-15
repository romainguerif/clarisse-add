# -*- coding: utf-8 -*-
"""Que veut exactement l'entree de geometrie du bake ?

Un premier essai la croyait refusee pour toutes les geometries, y compris la
plus simple -- ce qui ne voulait pas dire « elle refuse », mais « je la branche
mal ». On regarde donc ce que l'attribut declare avant de conclure.
"""
from __future__ import print_function

print("")
print("DEBUT" + "=" * 50)

image = ix.cmds.CreateObject("image", "Image", "Global", "project:/")
ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
layer = image.get_attribute("layers").get_object(0)

attr = layer.get_attribute("uv_bake_geometry")
print("uv_bake_geometry : %s" % type(attr))
print("  type      : %s" % attr.get_type())
print("  container : %s" % (attr.get_container()
                            if hasattr(attr, "get_container") else "?"))
print("")
print("  accesseurs disponibles :")
print("   " + ", ".join(sorted(n for n in dir(attr)
                               if not n.startswith("_")
                               and ("set" in n or "filter" in n
                                    or "hint" in n or "spec" in n))))

for getter in ("get_filter", "get_object_filter", "get_texture_filter",
               "get_hint", "get_visual_hint", "get_specification"):
    if hasattr(attr, getter):
        try:
            print("  %-20s -> %r" % (getter, getattr(attr, getter)()))
        except Exception as error:
            print("  %-20s -> <%s>" % (getter, error))

# --- on essaie de brancher, de trois facons ---------------------------------

grid = ix.cmds.CreateObject("grille", "GeometryPolygrid", "Global", "project:/")
ix.cmds.SetValue(str(layer) + ".enable_uv_bake", ["1"])

print("")
print("--- trois facons de brancher une grille")

try:
    attr.set_object(grid)
    got = attr.get_object()
    print("  set_object            : %s"
          % (got.get_name() if got is not None else "RIEN"))
except Exception as error:
    print("  set_object            : <%s>" % error)

try:
    ix.cmds.SetValue(str(layer) + ".uv_bake_geometry", [str(grid)])
    got = attr.get_object()
    print("  SetValue              : %s"
          % (got.get_name() if got is not None else "RIEN"))
except Exception as error:
    print("  SetValue              : <%s>" % error)

try:
    ix.cmds.SetValues([str(layer) + ".uv_bake_geometry"], [str(grid)])
    got = attr.get_object()
    print("  SetValues             : %s"
          % (got.get_name() if got is not None else "RIEN"))
except Exception as error:
    print("  SetValues             : <%s>" % error)

# --- et maintenant, ce qui compte : un agregat passe-t-il ? -----------------

print("")
print("--- et un agregat ?")
for klass in ("SceneObjectCombiner", "GeometryBundle", "Group"):
    try:
        node = ix.cmds.CreateObject(klass.lower(), klass, "Global", "project:/")
    except Exception as error:
        print("  %-22s : creation impossible (%s)" % (klass, error))
        continue
    if node is None:
        print("  %-22s : la classe n'existe pas" % klass)
        continue
    try:
        attr.set_object(node)
        got = attr.get_object()
        print("  %-22s : %s" % (klass,
                                "ACCEPTE" if got is not None else "refuse"))
    except Exception as error:
        print("  %-22s : refuse (%s)" % (klass, error))

print("FIN" + "=" * 52)
