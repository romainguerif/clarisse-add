# -*- coding: utf-8 -*-
"""Mesure du layer LayerLux sur une scene lourde (production ready, critere 4).

Lance par `luxcore_layer_run.py --perf` (faux serveur par defaut, vrai
serveur avec --real). Python 3.7. Mesure, cote Clarisse :
  - le temps de l'export complet (lecture des polymeshes + construction des
    messages, dans le fil d'evaluation : c'est ce qui peut geler l'interface),
  - le temps d'une mise a jour de deplacement (xform seul),
  - le temps d'une reexportation apres changement de geometrie,
  - la memoire du processus (octets prives) avant et apres.
Les temps du layer sont lus dans son journal (`export complet ... en X ms`).
"""
import ctypes
import ctypes.wintypes
import os
import re
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
SPANS = int(os.environ.get("LUX_PERF_SPANS", "708"))      # 708 x 708 x 2 ~ 1,0 M triangles
COPIES = int(os.environ.get("LUX_PERF_COPIES", "1"))
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
LAYER_LOG = os.path.join(os.environ.get("APPDATA", ""), "Isotropix", "Clarisse", "luxcore_layer.log")


def say(text):
    print("LUXCHECK| " + text)


class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def memory_mb():
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    proc = ctypes.windll.kernel32.GetCurrentProcess()
    ctypes.windll.psapi.GetProcessMemoryInfo(proc, ctypes.byref(pmc), pmc.cb)
    return pmc.PrivateUsage / 1048576.0, pmc.PeakWorkingSetSize / 1048576.0


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        ix.application.wait_for_events()


def compute(image, timeout=120.0):
    mod = image.get_module()
    end = time.time() + timeout
    while mod.is_image_dirty(FULL) and time.time() < end:
        mod.compute_image(FULL, FULL)
        while ix.application.is_evaluating() and time.time() < end:
            ix.application.wait_for_events()
        ix.application.wait_for_events()
        if not mod.is_image_dirty(FULL):
            break
        time.sleep(0.02)


def log_size():
    return os.path.getsize(LAYER_LOG) if os.path.isfile(LAYER_LOG) else 0


def layer_timings(since):
    """Lignes 'export complet|mise a jour (...) : N message(s) en X ms' depuis `since`."""
    if not os.path.isfile(LAYER_LOG):
        return []
    with open(LAYER_LOG, "rb") as f:
        f.seek(since)
        text = f.read().decode("utf-8", "replace")
    return re.findall(r"(export complet|mise a jour) \(salissure ([0-9a-fx/]+)\) : (\d+) message\(s\) en ([0-9.]+) ms", text)


def step(label, action, wait=2.0):
    mark = log_size()
    t0 = time.time()
    action()
    compute(image)
    wall = time.time() - t0
    pump(wait)
    timings = layer_timings(mark)
    mem, peak = memory_mb()
    say("%s : %s ; get_image rendu en %.2f s ; memoire privee %.0f Mo (pic de travail %.0f Mo)"
        % (label, ", ".join("%s %s : %s msg en %s ms" % t for t in timings) or "aucune mise a jour", wall, mem, peak))
    return timings, wall


mem0, _ = memory_mb()
say("memoire de depart : %.0f Mo" % mem0)

ctx = "project:/"
cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
ix.cmds.SetValues([str(cam) + ".translate[1]", str(cam) + ".translate[2]"], ["3", "12"])
grids = []
for i in range(COPIES):
    g = ix.cmds.CreateObject("grid%d" % i, "GeometryPolygrid", "Global", ctx)
    ix.cmds.SetValues([str(g) + ".spans[0]", str(g) + ".spans[1]", str(g) + ".scale[0]", str(g) + ".scale[2]",
                       str(g) + ".translate[0]"], [str(SPANS), str(SPANS), "10", "10", str(i * 11)])
    grids.append(g)
INSTANCES = int(os.environ.get("LUX_PERF_INSTANCES", "10000"))
scat = None
if INSTANCES:
    sgrid = ix.cmds.CreateObject("sgrid", "GeometryPolygrid", "Global", ctx)
    ix.cmds.SetValues([str(sgrid) + ".scale[0]", str(sgrid) + ".scale[2]", str(sgrid) + ".translate[2]"], ["20", "20", "-15"])
    pc = ix.cmds.CreateObject("pc", "GeometryPointCloud", "Global", ctx)
    pc.get_attribute("geometry").set_object(sgrid)
    ix.cmds.SetValues([str(pc) + ".point_count"], [str(INSTANCES)])
    proto = ix.cmds.CreateObject("proto", "GeometryPolysphere", "Global", ctx)
    ix.cmds.SetValues([str(proto) + ".scale[0]", str(proto) + ".scale[1]", str(proto) + ".scale[2]"], ["0.1", "0.1", "0.1"])
    scat = ix.cmds.CreateObject("scat", "SceneObjectScatterer", "Global", ctx)
    scat.get_attribute("geometry_support").set_object(pc)
    ix.cmds.AddValues([str(scat) + ".geometry"], [str(proto)])
    ix.cmds.AddValues([str(scat) + ".probability"], ["1"])
    ix.cmds.AddValues([str(scat) + ".id"], ["0"])
    say("scatterer de %d instances (polysphere de 224 triangles) : %.1f M triangles instancies"
        % (INSTANCES, INSTANCES * 224 / 1e6))
lamp = ix.cmds.CreateObject("lamp", "LightPhysicalDistant", "Global", ctx)
say("%d grille(s) de %d x %d spans creees" % (COPIES, SPANS, SPANS))
mem1, _ = memory_mb()
say("memoire apres creation de la scene : %.0f Mo" % mem1)

image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
pump(0.1)
res = image.get_attribute("resolution")
res.set_long(640, 0)
res.set_long(360, 1)
layer = add_lux_layer(image)
layer.get_attribute("active_camera").set_object(cam)

step("export complet", lambda: None, wait=4.0)
step("deplacement d'une grille (xform)", lambda: ix.cmds.SetValues([str(grids[0]) + ".translate[1]"], ["0.5"]))
step("changement de geometrie (spans + 1)",
     lambda: ix.cmds.SetValues([str(grids[0]) + ".spans[0]"], [str(SPANS + 1)]), wait=4.0)
if scat is not None:
    step("scatterer deplace (matrices des instances seules)", lambda: ix.cmds.SetValues([str(scat) + ".translate[1]"], ["0.2"]))
step("lumiere modifiee (rien a relire)", lambda: ix.cmds.SetValues([str(lamp) + ".intensity"], ["2"]))
say("etat du serveur : %s" % layer.get_attribute("server_state").get_string())
ix.cmds.DeleteItems([str(image)])
pump(2.0)
mem2, peak = memory_mb()
say("memoire apres destruction du layer : %.0f Mo (pic %.0f Mo)" % (mem2, peak))
say("perf terminee")
