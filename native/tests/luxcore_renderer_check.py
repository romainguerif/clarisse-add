# -*- coding: utf-8 -*-
"""Banc cnode de RendererLux (script Python 3.7 de Clarisse).

Lance par luxcore_renderer_run.py. Verifie :
  - RendererLux se cree, son module est un ModuleRendererRaytracer ;
  - les attributs LuxCore existent, les reglages du raytracer sont masques
    (sauf le motion blur) ;
  - luxcore_renderer_make.py le cree et l'assigne a un layer de sonde EtudeAovB
    (module ModuleLayer3d) ;
  - get_available_aovs du layer liste exactement les groupes de la table ;
  - image + layer render_to_disk, projet sauve (le rendu batch suit).
Ecrit des lignes `VERDICT nom OK|ECHEC detail` dans <OUT>/check.log.
"""
import io
import os

OUT = os.environ["LUX_OUT"]
MAKE = os.environ["LUX_MAKE"]
lines = []


def verdict(name, ok, detail=""):
    lines.append(u"VERDICT %s %s %s" % (name, "OK" if ok else "ECHEC", detail))


def info(text):
    lines.append(u"INFO %s" % text)


EXPECTED = ["depth", "albedo", "world_normal", "pbr_emission", "lux_position", "lux_geometry_normal",
            "lux_direct_diffuse", "lux_indirect_diffuse", "lux_direct_glossy", "lux_indirect_glossy",
            "lux_indirect_specular", "lux_caustic", "lux_irradiance", "lux_direct_shadow",
            "lux_indirect_shadow", "lux_object_id", "lux_material_id", "lux_object_mask",
            "lux_material_mask", "lux_samplecount"] + ["lux_light_group_%d" % i for i in range(8)]

try:
    LUX_NO_MAIN = True
    exec(open(MAKE).read())

    renderer = create_renderer("project:/")
    verdict("creation", renderer is not None, str(renderer))
    mod = renderer.get_module()
    verdict("module_raytracer", isinstance(mod, ix.api.ModuleRendererRaytracer), type(mod).__name__)

    want = ["halt_spp", "halt_time", "caustics", "caustics_idle_s", "denoise", "server_python",
            "object_mask_id", "material_mask_id"]
    missing = [a for a in want if renderer.get_attribute(a) is None]
    verdict("attributs_luxcore", not missing, "manquants=%s" % missing)

    hidden = ["integrator", "anti_aliasing_sample_count", "enable_tone_mapping", "export_aovs", "verbose",
              "motion_blur_shutter_curve"]
    shown = ["motion_blur_mode", "motion_blur_settings", "motion_blur_sample_count",
             "motion_blur_direction", "motion_blur_length", "motion_blur_shutter_begin",
             "motion_blur_shutter_end"]
    bad = [a for a in hidden if not renderer.get_attribute(a).is_hidden()]
    bad += [a for a in shown if renderer.get_attribute(a).is_hidden()]
    verdict("masquage", not bad, "mal regles=%s" % bad)

    cls = renderer.get_class()
    verdict("categorie", cls.get_category() == "/LuxCore", cls.get_category())

    cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
    image = ix.cmds.CreateObject("img", "Image", "Global", "project:/")
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
    ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], ["320", "180"])
    ix.cmds.AddLayer(str(image) + ".layers", "EtudeAovB")
    layer = image.get_attribute("layers").get_object(0)
    ix.cmds.SetValues([str(layer) + ".active_camera"], [str(cam)])

    before = layer.get_module().get_available_aovs().get_count()
    verdict("assignation", assign_renderer(layer, renderer), str(layer.get_attribute("renderer").get_object()))

    cm = ix.application.get_channel_manager()
    av = layer.get_module().get_available_aovs()
    got = [cm.get_layer_name(av[i]) for i in range(av.get_count())]
    info("disponibles avant renderer : %d ; apres : %s" % (before, got))
    verdict("aov_disponibles", got == EXPECTED, "%d/%d" % (len(got), len(EXPECTED)))

    names = ix.api.CoreStringVector()
    cm.get_channel_names(cm.get_layer_index("lux_light_group_3"), names)
    comps = [names[k] for k in range(names.get_count())]
    verdict("canaux_groupe", comps == ["lux_light_group_3.red", "lux_light_group_3.green",
                                       "lux_light_group_3.blue"], str(comps))
    verdict("profondeurs", cm.get_bit_depth(cm.get_layer_index("lux_direct_diffuse")) == 2
            and cm.get_bit_depth(cm.get_layer_index("lux_position")) == 4,
            "direct_diffuse=%d position=%d (lux_caustic est deja declare en 32 bits par la sonde EtudeAovB)" % (cm.get_bit_depth(cm.get_layer_index("lux_direct_diffuse")),
                                        cm.get_bit_depth(cm.get_layer_index("lux_position"))))

    for item, nm in ((image, "image"), (layer, "layer")):
        ix.cmds.SetValues([str(item) + ".render_to_disk"], ["1"])
        ix.cmds.SetValues([str(item) + ".save_as"], [os.path.join(OUT, "lux_%s" % nm).replace("\\", "/")])
        ix.cmds.SetValues([str(item) + ".format"], ["1"])
        ix.cmds.SetValues([str(item) + ".first_frame"], ["1"])
        ix.cmds.SetValues([str(item) + ".last_frame"], ["1"])
    ix.application.save_project(os.path.join(OUT, "renderer.project"))
    verdict("sauvegarde", True)
except Exception as e:
    import traceback
    verdict("script", False, "%s %s" % (e, traceback.format_exc().replace("\n", " | ")))

io.open(os.path.join(OUT, "check.log"), "w", encoding="utf-8").write(u"\n".join(lines))
