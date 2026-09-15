# -*- coding: utf-8 -*-
"""Le groupe branche sur `geometries` restreint-il le layer, ou l'eteint-il ?

Ce script a ete ecrit pour accuser le groupe, et il l'a disculpe. Ce qu'il a
etabli, dans l'ordre ou il l'a etabli :

  - **le groupe restreint bien ce que le layer voit**, et c'est mesurable : avec
    une dalle parasite posee entre le plan et sa haute definition, le bake sans
    groupe sort NOIR et le bake avec groupe sort ROUGE -- la bonne valeur, au
    chiffre pres. C'est la preuve que le groupe de bake fonctionne ;
  - la camera posee a l'origine, donc dans la geometrie, n'y change rien ;
  - la normale de projection, plate ou lissee, n'y change rien non plus ;
  - **mais une image de bake rangee dans un SOUS-CONTEXTE rend du noir.** Meme
    groupe, meme geometrie, memes reglages : seul le contexte change, et le
    resultat passe de la bonne couleur a rien. On ne sait pas pourquoi. On sait
    que ca se contourne en montant le decor a la racine du projet, et c'est ce
    que fait l'outil.

Le premier bake noir de l'outil venait de la, et de rien d'autre. Sans ce
script on aurait accuse le groupe, qui etait innocent.
"""
from __future__ import print_function

import os

OUT = r"J:\_WINDOWSTEMP\claude\bake_group"

print("")
print("DEBUT" + "=" * 50)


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


low = ix.cmds.CreateObject("a_low", "GeometryPolygrid", "Global", "project:/")
ix.cmds.SetValues([str(low) + ".size[0]", str(low) + ".size[1]"], ["2", "2"])
ix.cmds.SetValues([str(low) + ".spans[0]", str(low) + ".spans[1]"], ["1", "1"])

high = ix.cmds.CreateObject("a_high", "GeometrySphere", "Global", "project:/")
ix.cmds.SetValues([str(high) + ".radius"], ["0.3"])
ix.cmds.SetValues([str(high) + ".translate"], ["0.0", "0.5", "0.0"])

# La dalle parasite : plus basse que la sphere, donc rencontree la premiere.
# Sans isolation c'est elle qu'on doit lire ; avec isolation, la sphere.
parasite = ix.cmds.CreateObject("parasite", "GeometryPolygrid", "Global",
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

camera = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
ix.cmds.SetValues([str(camera) + ".translate"], ["0.0", "3.0", "0.0"])
renderer = ix.cmds.CreateObject("renderer", "RendererRaytracer", "Global",
                                "project:/")

group = ix.cmds.CreateObject("lot", "Group", "Global", "project:/")
items = group.get_attribute("inclusion_items")
items.set_value_count(2)
items.set_object(low, 0)
items.set_object(high, 1)
print("groupe : %d objet(s) inclus" % items.get_value_count())
module = group.get_module()
for getter in ("get_object_count", "get_item_count", "get_count"):
    if hasattr(module, getter):
        try:
            print("  module.%s -> %s" % (getter, getattr(module, getter)()))
        except Exception as error:
            print("  module.%s -> <%s>" % (getter, error))


def bake(name, use_group):
    image = ix.cmds.CreateObject(name, "Image", "Global", "project:/")
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
    ix.cmds.SetValues([str(image) + ".resolution[0]",
                       str(image) + ".resolution[1]"], ["128", "128"])
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["1"])
    ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
    layer = image.get_attribute("layers").get_object(0)
    layer.get_attribute("active_camera").set_object(camera)
    layer.get_attribute("renderer").set_object(renderer)

    if use_group:
        layer.get_attribute("geometries").set_object(group)

    ix.cmds.SetValue(str(layer) + ".enable_uv_bake", ["1"])
    layer.get_attribute("uv_bake_geometry").set_object(low)
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_mode", ["2"])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_distance", ["1.0"])

    got = layer.get_attribute("geometries").get_object()
    print("")
    print("--- %s : geometries = %s"
          % (name, got.get_name() if got is not None else "rien (toute la scene)"))

    quality = ix.api.ModuleImageQuality.QUALITY_FULL
    mod = image.get_module()
    if mod.is_image_dirty(quality):
        mod.compute_image(quality, quality)
    while mod.is_image_dirty(quality):
        ix.application.wait_for_events()
    while ix.application.is_evaluating():
        ix.application.wait_for_events()
    rendered = mod.get_image(quality)
    if rendered is None:
        print("  aucune image")
        return
    path = os.path.join(OUT, name)
    ix.save_image(rendered, path, 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
    print("  ecrit : %s.exr" % path)


if not os.path.isdir(OUT):
    os.makedirs(OUT)
bake("sans_groupe", False)
bake("avec_groupe", True)

# Les deux differences qui restent entre ce montage-ci, qui marche, et l'outil,
# qui rend du noir : la camera posee a l'origine -- donc dans la geometrie --
# et l'image rangee dans un sous-contexte.
ix.cmds.SetValues([str(camera) + ".translate"], ["0.0", "0.0", "0.0"])
bake("camera_a_l_origine", True)
ix.cmds.SetValues([str(camera) + ".translate"], ["0.0", "3.0", "0.0"])

# L'outil pose explicitement la normale lissee ; ce test la laissait a son
# defaut. Sur un quad unique les deux devraient se valoir -- verifions.
def bake_normale(name, normal):
    image = ix.cmds.CreateObject(name, "Image", "Global", "project:/")
    ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
    layer = image.get_attribute("layers").get_object(0)
    layer.get_attribute("active_camera").set_object(camera)
    layer.get_attribute("renderer").set_object(renderer)
    layer.get_attribute("geometries").set_object(group)
    ix.cmds.SetValue(str(layer) + ".enable_uv_bake", ["1"])
    layer.get_attribute("uv_bake_geometry").set_object(low)
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_mode", ["2"])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_distance", ["1.0"])
    default = layer.get_attribute("uv_bake_projection_normal").get_long()
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_normal", [str(normal)])
    print("")
    print("--- %s : normale %d (le defaut etait %d)" % (name, normal, default))

    quality = ix.api.ModuleImageQuality.QUALITY_FULL
    mod = image.get_module()
    if mod.is_image_dirty(quality):
        mod.compute_image(quality, quality)
    while mod.is_image_dirty(quality):
        ix.application.wait_for_events()
    while ix.application.is_evaluating():
        ix.application.wait_for_events()
    rendered = mod.get_image(quality)
    if rendered is not None:
        ix.save_image(rendered, os.path.join(OUT, name), 0,
                      ix.api.ColorIO.get_ROLE_SCENE_LINEAR())


bake_normale("normale_plate", 0)
bake_normale("normale_lissee", 1)

context = ix.cmds.CreateContext("travail", "Global", "project:/")


def bake_ailleurs(name):
    image = ix.cmds.CreateObject(name, "Image", "Global", str(context))
    ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
    layer = image.get_attribute("layers").get_object(0)
    layer.get_attribute("active_camera").set_object(camera)
    layer.get_attribute("renderer").set_object(renderer)
    layer.get_attribute("geometries").set_object(group)
    ix.cmds.SetValue(str(layer) + ".enable_uv_bake", ["1"])
    layer.get_attribute("uv_bake_geometry").set_object(low)
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_mode", ["2"])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_distance", ["1.0"])

    print("")
    print("--- %s : image rangee dans un sous-contexte" % name)
    quality = ix.api.ModuleImageQuality.QUALITY_FULL
    mod = image.get_module()
    if mod.is_image_dirty(quality):
        mod.compute_image(quality, quality)
    while mod.is_image_dirty(quality):
        ix.application.wait_for_events()
    while ix.application.is_evaluating():
        ix.application.wait_for_events()
    rendered = mod.get_image(quality)
    if rendered is not None:
        ix.save_image(rendered, os.path.join(OUT, name), 0,
                      ix.api.ColorIO.get_ROLE_SCENE_LINEAR())


bake_ailleurs("dans_un_contexte")

print("FIN" + "=" * 52)
