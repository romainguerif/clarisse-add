# -*- coding: utf-8 -*-
"""Monte, dans le Clarisse ouvert, la scene d'essai du layer LuxCore.

A ouvrir dans le Script Editor de Clarisse, puis Run : rien a taper.
Cree dans le contexte courant :
  lux_camera     camera qui regarde la sphere
  lux_ball       sphere de verre (LuxMaterialGlass)
  lux_floor      sol en damier (LuxMaterialMatte + LuxTextureCheckerboard2d)
  lux_red        sphere rouge (MaterialPhysicalStandard natif, traduit en disney)
  lux_lamp       lumiere spherique au-dessus
  lux_renderer   RendererLux (reglages LuxCore, AOV de l'AOV Editor)
  lux_image      image 960x540 portant un layer LayerLux

LUX_CLASS ci-dessous = "LayerLuxSimple" pour essayer la variante de secours
(sans AOV Editor) si l'Image View n'accepte pas LayerLux.
Procedure complete : docs/luxcore-layer.md §5.
"""

W, H = 960, 540
LUX_CLASS = "LayerLux"     # ou "LayerLuxSimple"


def sv(obj, attr, value):
    ix.cmds.SetValues([str(obj) + "." + attr], [str(value)])


def run():
    classes = ix.application.get_factory().get_classes()
    for cls in (LUX_CLASS, "RendererLux", "LuxMaterialGlass"):
        if not classes.exists(cls):
            ix.log_error("%s n'est pas charge : modules de native/build absents, ou Clarisse lancee avant "
                         "leur compilation. Relancer Clarisse." % cls)
            return
    ctx = str(ix.get_current_context())

    cam = ix.cmds.CreateObject("lux_camera", "CameraPerspective", "Global", ctx)
    ix.cmds.SetValues([str(cam) + ".translate[0]", str(cam) + ".translate[1]", str(cam) + ".translate[2]",
                       str(cam) + ".rotate[0]"], ["0", "2", "7", "-12"])

    ball = ix.cmds.CreateObject("lux_ball", "GeometryPolysphere", "Global", ctx)
    ix.cmds.SetValues([str(ball) + ".translate[1]", str(ball) + ".spans"], ["1", "48"])
    red = ix.cmds.CreateObject("lux_red", "GeometryPolysphere", "Global", ctx)
    ix.cmds.SetValues([str(red) + ".translate[0]", str(red) + ".translate[1]", str(red) + ".radius"], ["1.6", "0.6", "0.6"])
    floor = ix.cmds.CreateObject("lux_floor", "GeometryPolygrid", "Global", ctx)
    ix.cmds.SetValues([str(floor) + ".scale[0]", str(floor) + ".scale[2]"], ["10", "10"])

    glass = ix.cmds.CreateObject("lux_verre", "LuxMaterialGlass", "Global", ctx)
    checker = ix.cmds.CreateObject("lux_damier", "LuxTextureCheckerboard2d", "Global", ctx)
    ix.cmds.SetValues([str(checker) + ".mapping__uvscale[0]", str(checker) + ".mapping__uvscale[1]"], ["10", "10"])
    floor_mat = ix.cmds.CreateObject("lux_sol", "LuxMaterialMatte", "Global", ctx)
    floor_mat.get_attribute("kd").set_texture(checker)
    red_mat = ix.cmds.CreateObject("lux_rouge", "MaterialPhysicalStandard", "Global", ctx)
    ix.cmds.SetValues([str(red_mat) + ".diffuse_front_color[0]", str(red_mat) + ".diffuse_front_color[1]",
                       str(red_mat) + ".diffuse_front_color[2]"], ["0.8", "0.05", "0.05"])
    for g, m in ((ball, glass), (floor, floor_mat), (red, red_mat)):
        g.get_module().get_geometry()          # shading groups connus avant d'affecter
        sv(g, "materials[0]", m)

    lamp = ix.cmds.CreateObject("lux_lamp", "LightPhysicalSphere", "Global", ctx)
    ix.cmds.SetValues([str(lamp) + ".translate[0]", str(lamp) + ".translate[1]", str(lamp) + ".translate[2]",
                       str(lamp) + ".intensity"], ["2", "5", "3", "30"])

    image = ix.cmds.CreateObject("lux_image", "Image", "Global", ctx)
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])        # User-defined
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])  # preset 100 %
    ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], [str(W), str(H)])
    ix.cmds.AddLayer(str(image) + ".layers", LUX_CLASS)             # renvoie None meme si ok
    layers = image.get_attribute("layers")
    if not layers.get_value_count():
        ix.log_error("AddLayer n'a pas cree de layer %s." % LUX_CLASS)
        return
    layer = layers.get_object(0)
    ix.cmds.SetValues([str(layer) + ".active_camera"], [str(cam)])
    # Le renderer : reglages LuxCore (LayerLux) et liste des AOV de l'AOV Editor.
    # Sur LayerLuxSimple il ne sert qu'au motion blur ; on le cree quand meme.
    rend = ix.cmds.CreateObject("lux_renderer", "RendererLux", "Global", ctx)
    ix.cmds.SetValues([str(layer) + ".renderer"], [str(rend)])
    ix.log_info("%s : scene d'essai prete -- afficher %s dans l'Image View. "
                "Etat du serveur : attribut 'server_state' du layer %s ; reglages LuxCore sur %s."
                % (LUX_CLASS, image.get_full_name(), layer.get_full_name(),
                   rend.get_full_name() if LUX_CLASS == "LayerLux" else layer.get_full_name()))


run()
