# -*- coding: utf-8 -*-
"""Banc des geometries v2 du layer LayerLux : primitives tessellees,
subdivision (laissee au serveur), arbres d'instances (scatterer, combiner).

Lance par `luxcore_layer_run.py --geo` avec le faux serveur, qui valide
chaque message (ops `shape`, `instances`, champ `subdiv`). Python 3.7.
Voir docs/luxcore-layer.md §10.
"""
import json
import os
import time

FAKE_LOG = os.environ.get("CLARISSE_LUX_FAKE_LOG", "")
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
ctx = "project:/"
results = []


def say(t):
    print("LUXCHECK| " + t)


def verdict(ok, what):
    results.append(bool(ok))
    say("VERDICT %s : %s" % ("OK   " if ok else "ECHEC", what))


def setv(obj, attr, values):
    if not isinstance(values, (list, tuple)):
        ix.cmds.SetValues([str(obj) + "." + attr], [str(values)])
    else:
        ix.cmds.SetValues([str(obj) + "." + attr + "[%d]" % i for i in range(len(values))], [str(v) for v in values])


def pump(s):
    e = time.time() + s
    while time.time() < e:
        ix.application.wait_for_events()


def compute(image, timeout=5.0):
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


class Journal(object):
    def __init__(self):
        self.cursor = 0

    def all(self):
        if not os.path.isfile(FAKE_LOG):
            return []
        with open(FAKE_LOG, "r", encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]

    def wait(self, pred, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            ix.application.wait_for_events()
            if pred(self.all()[self.cursor:]):
                pump(0.4)
                break
        got = self.all()[self.cursor:]
        self.cursor += len(got)
        return [e for e in got if e.get("event") == "msg"]


def ops(msgs):
    return [m["op"] for m in msgs]


def bad(msgs):
    b = [m for m in msgs if not m.get("ok")]
    for m in b:
        say("  NON CONFORME %s %s : %s" % (m.get("op"), m.get("id"), m.get("errors")))
    return b


def make(name, cls, **attrs):
    o = ix.cmds.CreateObject(name, cls, "Global", ctx)
    for k, v in attrs.items():
        setv(o, k, v)
    return o


cam = make("cam", "CameraPerspective", translate=[0, 3, 14])
poly = make("poly", "GeometryPolysphere", translate=[-4, 1, 0])
subd = make("subd", "GeometryPolysphere", translate=[-2, 1, 0], spans=6)
setv(subd, "enable_subdivision_surface", 1)
setv(subd, "raytrace_tessellation_level", 3)
sphere = make("sphere", "GeometrySphere", translate=[0, 1, 0], radius=0.75)
box = make("box", "GeometryBox", translate=[2, 1, 0], size=[1, 2, 3])
cyl = make("cyl", "GeometryCylinder", translate=[4, 1, 0], radius=0.25, height=2, show_caps=1)
grid = make("grid", "GeometryPolygrid", scale=[4, 1, 4], translate=[0, 0, -6])
pc = make("pc", "GeometryPointCloud", point_count=50)
pc.get_attribute("geometry").set_object(grid)
proto = make("proto", "GeometryPolysphere", scale=[0.2, 0.2, 0.2])
scat = make("scat", "SceneObjectScatterer")
scat.get_attribute("geometry_support").set_object(pc)
# `geometries` est une TABLE : toutes ses colonnes, sinon 0 instance.
ix.cmds.AddValues([str(scat) + ".geometry"], [str(proto)])
ix.cmds.AddValues([str(scat) + ".probability"], ["1"])
ix.cmds.AddValues([str(scat) + ".id"], ["0"])
comb = make("comb", "SceneObjectCombiner")
ix.cmds.AddValues([str(comb) + ".objects"], [str(box)])
ix.cmds.AddValues([str(comb) + ".objects"], [str(poly)])

image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.AddLayer(str(image) + ".layers", "LayerLux")
layer = image.get_attribute("layers").get_object(0)
layer.get_attribute("active_camera").set_object(cam)
J = Journal()

say("--- export complet")
compute(image)
got = J.wait(lambda es: any(e.get("op") == "render" for e in es), 30)
verdict(not bad(got), "%d messages, tous conformes au contrat (shape/instances/subdiv compris)" % len(got))
meshes = dict((m["id"], m) for m in got if m["op"] == "mesh")
shapes = dict((m["id"], m) for m in got if m["op"] == "shape")
sets = dict((m["id"], m) for m in got if m["op"] == "instances")
for m in got:
    if m["op"] in ("mesh", "shape", "instances"):
        say("  %-9s %-45s %s" % (m["op"], m["id"], dict((k, m[k]) for k in ("vertices", "triangles", "subdiv", "instances", "bbox", "shape") if k in m)))


def bbox_ok(m, lo, hi, tol=0.02):
    b = m.get("bbox") or []
    return len(b) == 6 and all(abs(b[i] - lo[i]) < tol for i in range(3)) and all(abs(b[3 + i] - hi[i]) < tol for i in range(3))


s = meshes.get(sphere.get_full_name(), {})
verdict(s and bbox_ok(s, (-0.75, -0.75, -0.75), (0.75, 0.75, 0.75)) and s.get("normals") and s.get("uvs"),
        "GeometrySphere rayon 0,75 tessellee : %s triangles, bbox %s" % (s.get("triangles"), s.get("bbox")))
b = meshes.get(box.get_full_name(), {})
verdict(b and b.get("triangles") == 12 and bbox_ok(b, (-0.5, -1, -1.5), (0.5, 1, 1.5)),
        "GeometryBox 1x2x3 : %s triangles, bbox %s" % (b.get("triangles"), b.get("bbox")))
c = meshes.get(cyl.get_full_name(), {})
verdict(c and bbox_ok(c, (-0.25, -1, -0.25), (0.25, 1, 0.25)) and c.get("triangles", 0) > 128,
        "GeometryCylinder r 0,25 h 2 avec couvercles : %s triangles, bbox %s" % (c.get("triangles"), c.get("bbox")))
d = meshes.get(subd.get_full_name(), {})
verdict(d.get("subdiv") == 3, "polysphere subdivisee : cage %s triangles + subdiv=%s (raytrace_tessellation_level 3)"
        % (d.get("triangles"), d.get("subdiv")))
verdict(pc.get_full_name() not in meshes, "le nuage de points support n'est pas envoye comme surface")
proto_shape = "shape:" + proto.get_full_name()
scat_set = scat.get_full_name() + "|" + proto.get_full_name()
verdict(proto_shape in shapes and sets.get(scat_set, {}).get("instances") == 50,
        "scatterer : 1 forme %s + 1 ensemble de %s instances" % (proto_shape in shapes, sets.get(scat_set, {}).get("instances")))
comb_sets = [k for k in sets if k.startswith(comb.get_full_name() + "|")]
verdict(len(comb_sets) == 2 and all(sets[k].get("instances") == 1 for k in comb_sets),
        "combiner : %d ensembles d'1 instance (%s)" % (len(comb_sets), sorted(comb_sets)))
first = sets.get(comb.get_full_name() + "|" + box.get_full_name(), {}).get("first_t")
verdict(first == [2.0, 1.0, 0.0], "matrice de l'instance du combiner = place de la boite (2, 1, 0) : %s" % first)

say("--- scatterer deplace (X + 3) : les matrices seules")
setv(scat, "translate", [3, 0, 0])
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
verdict(not bad(got) and [m["op"] for m in got if m["op"] not in ("begin", "end")] == ["instances"],
        "deplacement -> %s, aucune forme renvoyee" % ops(got))
moved = [m for m in got if m["op"] == "instances"]
verdict(moved and abs(moved[0]["first_t"][0] - (sets[scat_set]["first_t"][0] + 3)) < 1e-3,
        "les instances ont suivi : x %s -> %s" % (sets[scat_set]["first_t"][0], moved[0]["first_t"][0] if moved else None))

say("--- prototype redecoupe (spans 12) : la forme et ses ensembles")
setv(proto, "spans", [12, 12])
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
edits = [m["op"] for m in got if m["op"] not in ("begin", "end")]
verdict(not bad(got) and "shape" in edits and "instances" in edits,
        "prototype modifie -> %s" % edits)

say("--- scatterer supprime")
ix.cmds.DeleteItems([str(scat)])
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
deleted = [m.get("id") for m in got if m["op"] == "delete"]
verdict(scat_set in deleted, "ensemble d'instances retire : %s" % deleted)

ix.cmds.DeleteItems([str(image)])
pump(1.5)
say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
