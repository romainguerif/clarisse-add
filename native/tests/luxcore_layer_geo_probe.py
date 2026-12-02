# -*- coding: utf-8 -*-
"""Sonde des geometries pour LayerLux : primitives, subdivision, instances.

A lancer dans cnode avec LUX_LAYER_DIAG=1 et le faux serveur
(`luxcore_layer_run.py --geo`). Le layer journalise, pour chaque objet, ce
que rendent get_geometry, get_tessellation et get_geometries
(docs/luxcore-layer.md §10). Python 3.7.
"""
import os
import time

FULL = ix.api.ModuleImageQuality.QUALITY_FULL
ctx = "project:/"


def say(t):
    print("LUXCHECK| " + t)


def setv(obj, attr, values):
    if not isinstance(values, (list, tuple)):
        ix.cmds.SetValues([str(obj) + "." + attr], [str(values)])
    else:
        ix.cmds.SetValues([str(obj) + "." + attr + "[%d]" % i for i in range(len(values))], [str(v) for v in values])


def pump(s):
    e = time.time() + s
    while time.time() < e:
        ix.application.wait_for_events()


def make(name, cls, **attrs):
    o = ix.cmds.CreateObject(name, cls, "Global", ctx)
    for k, v in attrs.items():
        try:
            setv(o, k, v)
        except Exception as e:
            say("%s.%s : %s" % (name, k, e))
    return o


cam = make("cam", "CameraPerspective", translate=[0, 3, 14])
poly = make("poly", "GeometryPolysphere", translate=[-4, 1, 0])
subd = make("subd", "GeometryPolysphere", translate=[-2, 1, 0], spans=6)
for k, v in (("enable_subdivision_surface", 1), ("subdivision_level_mode", 0)):
    try:
        setv(subd, k, v)
    except Exception as e:
        say("subd.%s : %s" % (k, e))
sphere = make("sphere", "GeometrySphere", translate=[0, 1, 0])
box = make("box", "GeometryBox", translate=[2, 1, 0])
cyl = make("cyl", "GeometryCylinder", translate=[4, 1, 0])

grid = make("grid", "GeometryPolygrid", scale=[4, 1, 4], translate=[0, 0, -6])
pc = make("pc", "GeometryPointCloud")
pc.get_attribute("geometry").set_object(grid)
for k, v in (("point_count", 50),):
    try:
        setv(pc, k, v)
    except Exception as e:
        say("pc.%s : %s" % (k, e))
proto = make("proto", "GeometryPolysphere", scale=[0.2, 0.2, 0.2])
scat = make("scat", "SceneObjectScatterer")
scat.get_attribute("geometry_support").set_object(pc)
# `geometries` est une TABLE (colonnes geometry, id, probability) : une ligne
# doit etre remplie dans toutes ses colonnes, sinon le scatterer reste vide
# (mesure : probability absente -> 0 instance, meme pour le moteur de Clarisse).
ix.cmds.AddValues([str(scat) + ".geometry"], [str(proto)])
ix.cmds.AddValues([str(scat) + ".probability"], ["1"])
ix.cmds.AddValues([str(scat) + ".id"], ["0"])
comb = make("comb", "SceneObjectCombiner")
o = comb.get_attribute("objects")
o.set_value_count(2)
o.set_object(box, 0)
o.set_object(poly, 1)

image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.AddLayer(str(image) + ".layers", "LayerLux")
layer = image.get_attribute("layers").get_object(0)
layer.get_attribute("active_camera").set_object(cam)
mod = image.get_module()
mod.compute_image(FULL, FULL)
pump(3.0)
SKIP = ("display", "motion", "pivot", "offset", "unseen", "matte", "emission", "displacement", "crease",
        "property", "raytrace", "shading", "material", "clip_maps", "uv_maps", "lights", "deformers",
        "constraints", "visib", "highlight", "custom_id", "reference_frame", "inherit", "parent", "aim")
for o in (sphere, box, cyl, pc, subd):
    names = []
    for i in range(o.get_attribute_count()):
        a = o.get_attribute(i)
        n = a.get_name()
        if any(k in n for k in SKIP) or n in ("translate", "rotate", "scale", "shear", "rotation_order"):
            continue
        try:
            v = ",".join(str(a.get_double(j)) for j in range(a.get_value_count())) if a.get_type() == 2 else \
                ",".join(str(a.get_long(j)) for j in range(a.get_value_count())) if a.get_type() in (0, 1) else "?"
        except Exception:
            v = "?"
        names.append("%s=%s" % (n, v))
    say("ATTRS %s : %s" % (o.get_class_name(), " ".join(names)))
say("sonde des geometries terminee")
