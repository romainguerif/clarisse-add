# -*- coding: utf-8 -*-
"""Monte, dans le Clarisse ouvert, la scene d'essai du layer LayerProbe.

A charger dans le Script Editor de Clarisse (ouvrir le fichier, puis Run) :
rien a taper. Cree dans le contexte courant une camera, une sphere, et une
image `probe_image` de 640x360 portant un layer LayerProbe branche sur les
deux. Il reste a afficher `probe_image` dans l'Image View.

Procedure complete : docs/rendu-interactif.md.
"""

W, H = 640, 360


def run():
    classes = ix.application.get_factory().get_classes()
    if not classes.exists("LayerProbe"):
        ix.log_error("LayerProbe n'est pas charge : native/build/layer_probe.dll "
                     "absent, ou Clarisse lance avant sa compilation.")
        return
    ctx = ix.get_current_context()
    cam = ix.cmds.CreateObject("probe_camera", "CameraPerspective", "Global", str(ctx))
    ix.cmds.SetValues([str(cam) + ".translate[2]"], ["6"])
    ball = ix.cmds.CreateObject("probe_ball", "GeometrySphere", "Global", str(ctx))

    image = ix.cmds.CreateObject("probe_image", "Image", "Global", str(ctx))
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])        # User-defined
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])  # preset 100 %
    ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"],
                      [str(W), str(H)])
    ix.cmds.AddLayer(str(image) + ".layers", "LayerProbe")          # renvoie None meme si ok
    layers = image.get_attribute("layers")
    if not layers.get_value_count():
        ix.log_error("AddLayer n'a pas cree de layer LayerProbe.")
        return
    layer = layers.get_object(0)
    ix.cmds.SetValues([str(layer) + ".active_camera"], [str(cam)])
    ix.cmds.SetValues([str(layer) + ".watched_object"], [str(ball)])
    ix.log_info("LayerProbe : scene d'essai prete -- afficher %s dans l'Image View."
                % image.get_full_name())


run()
