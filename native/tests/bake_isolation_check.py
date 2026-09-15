# -*- coding: utf-8 -*-
"""L'isolation empeche-t-elle vraiment une piece d'imprimer sa voisine ?

C'est la seule chose que cet outil ajoute a Clarisse, donc la seule qui merite
un test. Le montage est concu pour que la reponse soit une couleur :

  - `a_low`, un plan qu'on bake ;
  - `a_high`, une sphere ROUGE juste au-dessus : sa haute definition legitime ;
  - `parasite_high`, une dalle VERTE posee ENCORE PLUS BAS, qui couvre tout le
    plan et qui n'a rien a voir avec lui.

Le rayon part du plan vers le haut et s'arrete a la premiere surface. Sans
isolation il rencontre la dalle et la texture sort VERTE. Avec isolation la
dalle n'est pas dans le groupe de bake, le rayon la traverse comme si elle
n'existait pas, et la texture sort ROUGE au centre, noire ailleurs.

Vert veut donc dire « l'isolation ne marche pas ». Il n'y a pas d'ambiguite
possible, et c'est pour ca que le test est monte comme ca.

Lancer :
    cnode empty.project -module_path <module> <build> -script bake_isolation_check.py
"""
from __future__ import print_function

import os
import sys

ROOT = r"C:\Users\Anon\Desktop\ClarisseAdd"
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

OUT = r"J:\_WINDOWSTEMP\claude\bake_isolation"

print("")
print("DEBUT" + "=" * 50)

from clarisse_add.core import compat, ui as addon_ui
from clarisse_add.tools import bake_texture_set as tool

# L'addon recupere normalement `ix` par son bootstrap ; lance a la main, il faut
# le lui donner.
compat.set_ix(ix)

# Pas d'interface en ligne de commande : la boite de dialogue de fin devient
# une trace.
addon_ui.message = lambda text, title="": print("  [dialogue] %s"
                                                % text.replace("\n", " | "))


def plane(name, x):
    node = ix.cmds.CreateObject(name, "GeometryPolygrid", "Global", "project:/")
    ix.cmds.SetValues([str(node) + ".size[0]", str(node) + ".size[1]"],
                      ["2", "2"])
    ix.cmds.SetValues([str(node) + ".spans[0]", str(node) + ".spans[1]"],
                      ["1", "1"])
    ix.cmds.SetValues([str(node) + ".translate"], [str(x), "0.0", "0.0"])
    return node


def colour(name, r, g, b):
    mat = ix.cmds.CreateObject(name, "MaterialPhysicalDiffuse", "Global",
                               "project:/")
    ix.cmds.SetValues([str(mat) + ".front_color"], [str(r), str(g), str(b)])
    return mat


def assign(node, material):
    node.get_module().get_geometry()
    slots = node.get_attribute("materials")
    if slots.get_value_count() == 0:
        slots.set_value_count(1)
    for i in range(slots.get_value_count()):
        ix.cmds.SetValues([str(node) + ".materials[%d]" % i], [str(material)])


# --- le montage -------------------------------------------------------------

low = plane("a_low", 0.0)

high = ix.cmds.CreateObject("a_high", "GeometrySphere", "Global", "project:/")
ix.cmds.SetValues([str(high) + ".radius"], ["0.3"])
ix.cmds.SetValues([str(high) + ".translate"], ["0.0", "0.5", "0.0"])

# La dalle parasite : plus basse que la sphere, donc rencontree en premier.
parasite = ix.cmds.CreateObject("parasite_high", "GeometryPolygrid", "Global",
                                "project:/")
ix.cmds.SetValues([str(parasite) + ".size[0]", str(parasite) + ".size[1]"],
                  ["4", "4"])
ix.cmds.SetValues([str(parasite) + ".translate"], ["0.0", "0.2", "0.0"])

assign(low, colour("bleu", 0.0, 0.0, 1.0))
assign(high, colour("rouge", 1.0, 0.0, 0.0))
assign(parasite, colour("vert", 0.0, 1.0, 0.0))

ambient = ix.cmds.CreateObject("ambiante", "LightPhysicalAmbient", "Global",
                               "project:/")
ix.cmds.SetValues([str(ambient) + ".intensity"], ["1.0"])

# --- les briques de l'outil, une par une ------------------------------------

print("")
print("--- ce que l'outil trouve tout seul")

pieces = [low]
tiles = tool._uv_tiles(low)
print("  tuiles de a_low               : %s" % [t[2] for t in tiles])

matched = tool._match_high(ix, low, "_low", "_high")
print("  haute definition appariee     : %s"
      % ([m.get_name() for m in matched] or "AUCUNE"))

formats = tool._formats(ix)
fmt = tool._index_of(formats, "exr")
print("  format retenu                 : %s (indice %d sur %d)"
      % (formats[fmt], fmt, len(formats)))

# --- le bake ----------------------------------------------------------------

if not os.path.isdir(OUT):
    os.makedirs(OUT)

settings = dict(isolation=1, low_suffix="_low", high_suffix="_high",
                projection=2, normal=1, offset=0.0, distance=1.0,
                width=128, height=128, padding=0, udim=True,
                format=fmt, directory=OUT, pattern="<piece>.<UDIM>",
                keep=False)

# On regarde l'etat du layer juste avant le calcul : c'est la seule facon de
# savoir si l'outil a bien pose ce qu'il croit avoir pose.
_original = tool._render_and_save


def _watched(ix_, image, filename, fmt, lut):
    layer = image.get_attribute("layers").get_object(0)
    group = layer.get_attribute("geometries").get_object()
    print("  etat avant calcul :")
    print("    geometries        : %s"
          % (group.get_name() if group is not None else "rien"))
    if group is not None:
        inc = group.get_attribute("inclusion_items")
        print("    contenu du groupe : %s"
              % [inc.get_object(i).get_name()
                 for i in range(inc.get_value_count())
                 if inc.get_object(i) is not None])
    target = layer.get_attribute("uv_bake_geometry").get_object()
    print("    uv_bake_geometry  : %s"
          % (target.get_name() if target is not None else "RIEN"))
    for name in ("enable_uv_bake", "uv_bake_projection_mode"):
        print("    %-18s: %s" % (name, layer.get_attribute(name).get_long()))
    print("    distance          : %s"
          % layer.get_attribute("uv_bake_projection_distance").get_double())
    rng = layer.get_attribute("uv_bake_range")
    print("    uv_bake_range     : %s"
          % [rng.get_double(i) for i in range(4)])
    cam = layer.get_attribute("active_camera").get_object()
    ren = layer.get_attribute("renderer").get_object()
    print("    camera / renderer : %s / %s"
          % (cam.get_name() if cam else "RIEN", ren.get_name() if ren else "RIEN"))
    return _original(ix_, image, filename, fmt, lut)


tool._render_and_save = _watched

print("")
print("--- bake AVEC isolation : doit sortir du rouge")
ok = tool._bake_all(ix, pieces, settings, OUT)
print("  rendu : %s" % ("oui" if ok else "NON"))

# Le temoin. En mode « piece + tout ce qui est selectionne », on selectionne
# aussi la dalle parasite : elle redevient visible, le rayon la rencontre avant
# la sphere, et le bake est ruine. C'est exactement ce que Clarisse fait sans
# groupe de bake -- et c'est la comparaison qui donne son sens a la mesure.
print("")
print("--- bake SANS isolation : le parasite doit ruiner le resultat")
temoin = dict(settings)
temoin["isolation"] = 2
temoin["pattern"] = "temoin.<UDIM>"
tool._bake_all(ix, [low, parasite], temoin, OUT)

print("")
print("--- fichiers ecrits")
for name in sorted(os.listdir(OUT)):
    print("  %s  (%d octets)" % (name, os.path.getsize(os.path.join(OUT, name))))

print("FIN" + "=" * 52)
