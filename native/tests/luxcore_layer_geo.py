# -*- coding: utf-8 -*-
"""Banc des geometries v2 du layer LayerLux : primitives tessellees,
subdivision (laissee au serveur), arbres d'instances (scatterer, combiner).

Lance par `luxcore_layer_run.py --geo` avec le faux serveur, qui valide
chaque message (ops `shape`, `instances`, champ `subdiv`). Python 3.7.
Voir docs/luxcore-layer.md §10.
"""
import json
import math
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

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
layer = add_lux_layer(image)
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

say("--- visibilite par objet : boite invisible a la camera, sans ombre")
setv(box, "unseen_by_camera", 1)
setv(box, "cast_shadows", 0)
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
bm = [m for m in got if m["op"] == "mesh" and m.get("id") == box.get_full_name()]
vis = bm[0].get("visibility") if bm else None
verdict(not bad(got) and vis and vis.get("camera") is False and vis.get("shadows") is False and vis.get("gi") is True,
        "mesh de la boite renvoye avec visibility %s" % vis)

say("--- lumieres : un groupe de radiance stable par lumiere")
l1 = make("l1", "LightPhysicalSphere", translate=[0, 5, 0])
l2 = make("l2", "LightPhysicalDistant")
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
groups = dict((m["id"], m.get("group")) for m in got if m["op"] == "light")
verdict(len(groups) == 2 and sorted(groups.values()) == [1, 2], "groupes : %s" % groups)
setv(l1, "intensity", 2)
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
again = dict((m["id"], m.get("group")) for m in got if m["op"] == "light")
verdict(again.get(l1.get_full_name()) == groups.get(l1.get_full_name()), "groupe inchange apres modification : %s" % again)

say("--- cameras v2.5")


def res_of(img):
    m = img.get_module()
    return float(m.get_width()), float(m.get_height())


def camera_msg(cam_obj):
    layer.get_attribute("active_camera").set_object(cam_obj)
    compute(image)
    got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
    cams = [m for m in got if m["op"] == "camera"]
    if bad(got):
        return {}       # un message non conforme fait echouer le verdict
    return cams[-1] if cams else {}


dofcam = make("dofcam", "CameraPerspective", translate=[0, 1, 10], enable_dof=1, f_stop=4)
dofcam.get_attribute("focus_object").set_object(sphere)
m = camera_msg(dofcam)
focal = 0.05   # CameraPerspective : focale de reference de Clarisse pour le DOF
verdict(m.get("kind") == "perspective" and abs(m.get("focus_distance", 0) - 10) < 1e-6
        and abs(m.get("lens_radius", 0) - focal / 8) < 1e-6,
        "perspective + DOF : focus %.4f (objet a 10), lens_radius %.6f (attendu %.6f)"
        % (m.get("focus_distance", -1), m.get("lens_radius", -1), focal / 8))
adv = make("adv", "CameraPerspectiveAdvanced", translate=[0, 1, 10], enable_dof=1, f_stop=2.8, focus_distance=7)
m = camera_msg(adv)
verdict(abs(m.get("lens_radius", 0) - 0.05 / 5.6) < 1e-9 and abs(m.get("fov_deg", 0) - 39.5978) < 1e-3,
        "perspective avancee : fov %s, lens_radius %s (0,05 / 5,6)" % (m.get("fov_deg"), m.get("lens_radius")))
if ix.application.get_factory().get_classes().exists("CameraBokeh"):
    bok = make("bok", "CameraBokeh", translate=[0, 1, 10], enable_dof=1, blades=6)
    m = camera_msg(bok)
    verdict(m.get("blades") == 6, "camera bokeh : blades %s" % m.get("blades"))
ortho = make("ortho", "CameraOrthographic", translate=[0, 1, 10], size=7)
m = camera_msg(ortho)
W_, H_ = res_of(image)
verdict(m.get("kind") == "orthographic" and abs(m.get("ortho_width", 0) - 7.0 * W_ / H_) < 1e-6,
        "orthographique size 7 (etendue verticale) : largeur %s (attendu %.4f)" % (m.get("ortho_width"), 7.0 * W_ / H_))
adv2 = make("adv2", "CameraPerspectiveAdvanced", translate=[0, 1, 10], fit_mode=1, film_offset=[0.0036, 0])
fo_ = adv2.get_attribute("film_offset")
say("adv2.film_offset = %s, %s (count %d, read_only %s)" % (fo_.get_double(0), fo_.get_double(1), fo_.get_value_count(),
    fo_.is_read_only() if hasattr(fo_, "is_read_only") else "?"))
if abs(fo_.get_double(0) - 0.0036) > 1e-9:
    fo_.set_double(0.0036, 0)
    say("  pose directe : %s" % fo_.get_double(0))
m = camera_msg(adv2)
sw = m.get("screen_window") or []
verdict(len(sw) == 4 and abs(sw[0] + sw[1] - 2 * 0.0036 / 0.05 / math.tan(math.radians(m.get("fov_deg", 1)) / 2)) < 1e-6,
        "avancee fit Vertical + film_offset x 3,6 mm : fov %s, screen_window %s" % (m.get("fov_deg"), sw))
pano = make("pano", "CameraPanoramic", translate=[0, 1, 0])
m = camera_msg(pano)
verdict(m.get("kind") == "spherical", "panoramique -> %s" % m.get("kind"))
fish = make("fish", "CameraFisheye", translate=[0, 1, 10])
m = camera_msg(fish)
verdict(m.get("kind") == "perspective" and m.get("fov_deg") == 170,
        "fisheye 180 -> %s, fov %s (plafonne, avertissement dans le Log)" % (m.get("kind"), m.get("fov_deg")))
layer.get_attribute("active_camera").set_object(cam)

say("--- scatterer supprime")
ix.cmds.DeleteItems([str(scat)])
compute(image)
got = J.wait(lambda es: any(e.get("op") == "end" for e in es))
deleted = [m.get("id") for m in got if m["op"] == "delete"]
verdict(scat_set in deleted, "ensemble d'instances retire : %s" % deleted)

ix.cmds.DeleteItems([str(image)])
pump(1.5)
say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
