# -*- coding: utf-8 -*-
"""Monte, dans le Clarisse ouvert, la scene d'essai du layer LayerLux.

A ouvrir dans le Script Editor de Clarisse, puis Run : rien a taper.
Cree dans le contexte courant :
  lux_camera   camera qui regarde la sphere
  lux_ball     sphere (Polysphere : une polymesh, seul type lu en v1)
  lux_floor    sol (Polygrid 10 x 10)
  lux_lamp     lumiere spherique au-dessus
  lux_image    image 960x540 portant un layer LayerLux

Il reste a afficher `lux_image` dans l'Image View. Les materiaux Clarisse ne
sont pas traduits en v1 : la sphere sera grise mate (pas encore de verre).
Procedure complete : docs/luxcore-layer.md §5.
"""

W, H = 960, 540


def run():
    classes = ix.application.get_factory().get_classes()
    if not classes.exists("LayerLux"):
        ix.log_error("LayerLux n'est pas charge : native/build/luxcore_layer.dll absent, "
                     "ou Clarisse lancee avant sa compilation. Relancer Clarisse.")
        return
    ctx = str(ix.get_current_context())

    cam = ix.cmds.CreateObject("lux_camera", "CameraPerspective", "Global", ctx)
    ix.cmds.SetValues([str(cam) + ".translate[0]", str(cam) + ".translate[1]", str(cam) + ".translate[2]",
                       str(cam) + ".rotate[0]"], ["0", "2", "7", "-12"])

    ball = ix.cmds.CreateObject("lux_ball", "GeometryPolysphere", "Global", ctx)
    ix.cmds.SetValues([str(ball) + ".translate[1]", str(ball) + ".spans"], ["1", "48"])

    floor = ix.cmds.CreateObject("lux_floor", "GeometryPolygrid", "Global", ctx)
    ix.cmds.SetValues([str(floor) + ".scale[0]", str(floor) + ".scale[2]"], ["10", "10"])

    lamp = ix.cmds.CreateObject("lux_lamp", "LightPhysicalSphere", "Global", ctx)
    ix.cmds.SetValues([str(lamp) + ".translate[0]", str(lamp) + ".translate[1]", str(lamp) + ".translate[2]",
                       str(lamp) + ".intensity"], ["2", "5", "3", "30"])

    image = ix.cmds.CreateObject("lux_image", "Image", "Global", ctx)
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])        # User-defined
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])  # preset 100 %
    ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], [str(W), str(H)])
    ix.cmds.AddLayer(str(image) + ".layers", "LayerLux")            # renvoie None meme si ok
    layers = image.get_attribute("layers")
    if not layers.get_value_count():
        ix.log_error("AddLayer n'a pas cree de layer LayerLux.")
        return
    layer = layers.get_object(0)
    ix.cmds.SetValues([str(layer) + ".active_camera"], [str(cam)])
    ix.log_info("LayerLux : scene d'essai prete -- afficher %s dans l'Image View. "
                "Etat du serveur : attribut 'server_state' du layer %s."
                % (image.get_full_name(), layer.get_full_name()))


run()
