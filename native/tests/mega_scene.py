# -*- coding: utf-8 -*-
"""Banc mega-scenes (script cnode, Python 3.7 de Clarisse). Lance par mega_run.py.

Construit une scene d'instances avec les outils natifs de Clarisse, puis rend
UNE image 320x180 et mesure. Variables d'environnement :
  MEGA_OUT      dossier de sortie (result.json)
  MEGA_CASE     nom du cas (nom de l'image : mega_<cas>)
  MEGA_ENGINE   lux (LayerLux, rendu final bloquant) | native (Layer3d + raytracer)
  MEGA_LEVELS   points par niveau d'instanciation, ex. "10000" (un scatterer),
                "100,100,100" (scatterer de scatterer de scatterer). Vide = aucun.
  MEGA_PROTO    spans du prototype polygrid (2*s*s triangles)
  MEGA_UNIQUE   spans d'une grille unique en plus (0 = aucune)
  MEGA_HALT     LuxCore : halt_spp (defaut 8)
Le prototype est une polygrid : nombre de triangles exact (2 s^2), le layer
triangule les quads.
"""
import ctypes
import ctypes.wintypes
import io
import json
import math
import os
import time

OUT = os.environ["MEGA_OUT"]
CASE = os.environ.get("MEGA_CASE", "x")
ENGINE = os.environ.get("MEGA_ENGINE", "lux")
LEVELS = [int(x) for x in os.environ.get("MEGA_LEVELS", "").split(",") if x.strip()]
PROTO = int(os.environ.get("MEGA_PROTO", "22"))
UNIQUE = int(os.environ.get("MEGA_UNIQUE", "0"))
HALT = int(os.environ.get("MEGA_HALT", "8"))
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
CTX = "project:/"
res = {"case": CASE, "engine": ENGINE, "levels": LEVELS, "proto_tris": 2 * PROTO * PROTO if LEVELS else 0,
       "unique_tris": 2 * UNIQUE * UNIQUE}


class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def memory():
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return round(pmc.PrivateUsage / 1048576.0), round(pmc.PeakWorkingSetSize / 1048576.0)


def save():
    io.open(os.path.join(OUT, "result.json"), "w", encoding="utf-8").write(json.dumps(res, indent=1))


def setv(item, attr, *values):
    ix.cmds.SetValues(["%s.%s" % (item, attr)], [str(v) for v in values])


def grid(name, spans, scale):
    g = ix.cmds.CreateObject(name, "GeometryPolygrid", "Global", CTX)
    ix.cmds.SetValues([str(g) + ".spans[0]", str(g) + ".spans[1]", str(g) + ".scale[0]", str(g) + ".scale[2]"],
                      [str(spans), str(spans), str(scale), str(scale)])
    return g


def scatter(name, proto, count, extent):
    support = grid(name + "_support", 1, extent)
    pc = ix.cmds.CreateObject(name + "_pc", "GeometryPointCloud", "Global", CTX)
    pc.get_attribute("geometry").set_object(support)
    setv(pc, "point_count", count)
    sc = ix.cmds.CreateObject(name, "SceneObjectScatterer", "Global", CTX)
    sc.get_attribute("geometry_support").set_object(pc)
    ix.cmds.AddValues([str(sc) + ".geometry"], [str(proto)])
    ix.cmds.AddValues([str(sc) + ".probability"], ["1"])
    ix.cmds.AddValues([str(sc) + ".id"], ["0"])
    for o in (support, pc):            # supports : pas dans l'image
        setv(o, "unseen_by_renderer", 1)
    return sc


try:
    m0 = memory()
    t0 = time.time()
    top = []
    extent = 1.0
    if LEVELS:
        obj = grid("proto", PROTO, 0.5)
        setv(obj, "unseen_by_renderer", 1)
        for k, count in enumerate(LEVELS):
            extent = extent * 1.5 * math.sqrt(count)
            obj = scatter("lvl%d" % (k + 1), obj, count, extent)
        top.append(obj)
        n = 1
        for c in LEVELS:
            n *= c
        res["instances_expected"] = n
    if UNIQUE:
        u = grid("unique", UNIQUE, max(extent, 10.0))
        top.append(u)
        extent = max(extent, 10.0)
    grp = ix.cmds.CreateObject("mega_geo", "Group", "Global", CTX)
    inc = grp.get_attribute("inclusion_items")
    inc.set_value_count(len(top))
    for i, o in enumerate(top):
        inc.set_object(o, i)
    cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", CTX)
    setv(cam, "translate", 0, 0.8 * extent, 0.8 * extent)
    ix.cmds.SetValues([str(cam) + ".rotate[0]"], ["-45"])
    sun = ix.cmds.CreateObject("sun", "LightPhysicalDistant", "Global", CTX)
    ix.cmds.SetValues([str(sun) + ".rotate[0]"], ["-50"])

    image = ix.cmds.CreateObject("mega_" + CASE, "Image", "Global", CTX)
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
    # Comme luxcore_layer_perf.py : SetValues sur resolution[i] est ecrase par le
    # preset du projet (1920x1080 mesure) ; set_long apres un tour d'evenements tient.
    ix.application.wait_for_events()
    r_attr = image.get_attribute("resolution")
    r_attr.set_long(320, 0)
    r_attr.set_long(180, 1)
    if ENGINE == "lux":
        ix.cmds.AddLayer(str(image) + ".layers", "LayerLux")
        layer = image.get_attribute("layers").get_object(0)
        if layer.get_attribute("halt_spp") is not None:
            setv(layer, "halt_spp", HALT)
        if layer.get_attribute("log_messages") is not None:
            setv(layer, "log_messages", 1)
    else:
        rend = ix.cmds.CreateObject("raytracer", "RendererRaytracer", "Global", CTX)
        setv(rend, "anti_aliasing_sample_count", 2)
        ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
        layer = image.get_attribute("layers").get_object(0)
        setv(layer, "renderer", str(rend))
    setv(layer, "active_camera", str(cam))
    setv(layer, "geometries", str(grp))
    res["t_build_s"] = round(time.time() - t0, 3)
    res["mem_after_build_mb"] = memory()

    # Nombre d'instances vu par Clarisse (arbre du haut), si l'API Python l'expose.
    try:
        if LEVELS:
            res["clarisse_instance_count_top"] = top[0].get_module().get_instance_count()
    except Exception as e:
        res["clarisse_instance_count_top"] = "indisponible : %s" % e
    save()

    t1 = time.time()
    mod = image.get_module()
    mod.compute_image(FULL, FULL)
    # wait_for_events bloque s'il n'y a plus d'evenement (rendu natif de 15 ms
    # fini avant la boucle) : on ne fait que sonder.
    poll = getattr(ix.application, "check_for_events", None)
    while mod.is_image_dirty(FULL) or ix.application.is_evaluating():
        if poll:
            poll()
        time.sleep(0.005)
    res["t_first_image_s"] = round(time.time() - t1, 3)
    res["mem_end_mb"] = memory()          # (prive, pic de travail) de cnode
    img = mod.get_image(FULL)
    canvas = img.get_canvas() if hasattr(img, "get_canvas") else None
    res["image"] = "%dx%d" % (canvas.get_width(), canvas.get_height()) if canvas else "?"
    if ENGINE == "lux" and layer.get_attribute("server_state") is not None:
        res["server_state"] = layer.get_attribute("server_state").get_string()
    ix.application.check_for_events() if hasattr(ix.application, "check_for_events") else None
    path = os.path.join(OUT, "image")
    ix.api.IOHelpers.save_image(ix.application, canvas, path, ix.api.ImageIOFileFormat.SAVE_OPEN_EXR_32, "", 1) \
        if canvas else None
    res["ok"] = True
    save()
    # Detruire l'image : le layer arrete son serveur proprement (`quit`), qui
    # ecrit alors ses mesures dans son journal.
    ix.cmds.DeleteItems([str(image)])
    end = time.time() + 4.0
    while time.time() < end:
        if poll:
            poll()
        time.sleep(0.05)
except Exception as e:
    import traceback
    res["ok"] = False
    res["error"] = "%s | %s" % (e, traceback.format_exc().replace("\n", " | "))
save()
