# -*- coding: utf-8 -*-
"""Le bake de Clarisse transfere-t-il vraiment d'un high-poly vers un low-poly ?

La doc dit que oui. On ne la croit pas sur parole : on monte le cas le plus
simple ou la reponse est visible d'un coup d'oeil.

Un plan bleu -- la basse definition, celui qu'on bake. Juste au-dessus, une
sphere ROUGE qu'on ne bake pas. Si le rayon part du plan le long de sa normale
et va chercher la premiere surface rencontree, alors la texture du plan doit
contenir du ROUGE au milieu. Sinon elle reste bleue.

Deux images dans le meme projet : l'une avec la projection eteinte -- le temoin
--, l'autre avec la projection allumee. La difference entre les deux EST la
reponse.

Piege trouve en route, qui a coute un essai : tant que `enable_uv_bake` vaut
zero, les autres attributs du groupe REFUSENT silencieusement toute ecriture.
On l'active donc en premier.
"""
from __future__ import print_function

import os

OUT = r"J:\_WINDOWSTEMP\claude\bake_scene.project"

print("")
print("DEBUT" + "=" * 50)

# --- la basse definition : un plan a plat, deplie sur toute la tuile ---------

low = ix.cmds.CreateObject("plan_bas", "GeometryPolygrid", "Global", "project:/")
ix.cmds.SetValues([str(low) + ".size[0]", str(low) + ".size[1]"], ["2", "2"])
ix.cmds.SetValues([str(low) + ".spans[0]", str(low) + ".spans[1]"], ["1", "1"])

# --- la haute definition : une sphere posee juste au-dessus -----------------

high = ix.cmds.CreateObject("sphere_haute", "GeometrySphere", "Global",
                            "project:/")
ix.cmds.SetValues([str(high) + ".radius"], ["0.35"])
ix.cmds.SetValues([str(high) + ".translate"], ["0.0", "0.4", "0.0"])

# --- deux matieres que rien ne peut confondre -------------------------------

blue = ix.cmds.CreateObject("bleu", "MaterialPhysicalDiffuse", "Global",
                            "project:/")
ix.cmds.SetValues([str(blue) + ".front_color"], ["0.0", "0.05", "1.0"])
red = ix.cmds.CreateObject("rouge", "MaterialPhysicalDiffuse", "Global",
                           "project:/")
ix.cmds.SetValues([str(red) + ".front_color"], ["1.0", "0.05", "0.0"])

def assign(node, material):
    """La liste des matieres n'est dimensionnee qu'une fois la geometrie
    evaluee : ses emplacements suivent les groupes de shading, qui n'existent
    pas avant. L'evaluer d'abord evite un « index hors plage » silencieux."""
    node.get_module().get_geometry()
    slots = node.get_attribute("materials")
    if slots.get_value_count() == 0:
        slots.set_value_count(1)
    for i in range(slots.get_value_count()):
        ix.cmds.SetValues([str(node) + ".materials[%d]" % i], [str(material)])
    print("  %-14s : %d emplacement(s) de matiere"
          % (node.get_name(), slots.get_value_count()))


print("")
print("--- les matieres")
assign(low, blue)
assign(high, red)

# Lumiere ambiante seule : on veut lire une couleur de matiere, pas un modele
# d'eclairage.
ambient = ix.cmds.CreateObject("ambiante", "LightPhysicalAmbient", "Global",
                               "project:/")
ix.cmds.SetValues([str(ambient) + ".intensity"], ["1.0"])

camera = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
ix.cmds.SetValues([str(camera) + ".translate"], ["0.0", "3.0", "0.0"])
ix.cmds.SetValues([str(camera) + ".rotate"], ["-90.0", "0.0", "0.0"])

renderer = ix.cmds.CreateObject("renderer", "RendererRaytracer", "Global",
                                "project:/")


def bake_image(name, projection):
    image = ix.cmds.CreateObject(name, "Image", "Global", "project:/")
    ix.cmds.SetValues([str(image) + ".resolution_mode"], ["1"])
    ix.cmds.SetValues([str(image) + ".resolution[0]",
                       str(image) + ".resolution[1]"], ["256", "256"])
    ix.cmds.SetValues([str(image) + ".resolution_multiplier"], ["1"])

    ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
    layer = image.get_attribute("layers").get_object(0)
    ix.cmds.SetValues([str(layer) + ".active_camera"], [str(camera)])
    ix.cmds.SetValues([str(layer) + ".renderer"], [str(renderer)])

    # L'ordre compte : activer AVANT de regler, sinon rien n'est ecrit.
    ix.cmds.SetValue(str(layer) + ".enable_uv_bake", ["1"])
    ix.cmds.SetValue(str(layer) + ".uv_bake_geometry", [str(low)])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_mode", [str(projection)])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_offset", ["0.0"])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_distance", ["1.0"])

    got = layer.get_attribute("uv_bake_geometry").get_object()
    mode = layer.get_attribute("uv_bake_projection_mode").get_long()
    print("  %-14s : geometrie %s, mode de projection %d"
          % (name, got.get_name() if got is not None else "RIEN", mode))
    return image


print("")
print("--- les deux bakes")
for mode in (0, 1, 2, 3):
    bake_image("bake_mode%d" % mode, mode)

if not os.path.isdir(os.path.dirname(OUT)):
    os.makedirs(os.path.dirname(OUT))
ix.application.save_project(OUT)
print("")
print("scene ecrite : %s" % OUT)
print("FIN" + "=" * 52)
