# -*- coding: utf-8 -*-
"""Banc cnode des nodes LuxCore (native/luxcore_materials).

Lance par luxcore_materials_run.py (cnode -script). Python 3.7 de Clarisse :
pas de walrus. Chaque verdict commence par "LUXMAT|" pour que le lanceur le
retrouve dans la sortie de cnode.

  1. chaque classe de lux_nodes.json est declaree et s'instancie, avec son
     module C++ ;
  2. `lux_type` et chaque attribut annonce sont la ;
  3. une texture LuxCore branchee sur un materiau se relit comme
     {"tex": <id>} ; un materiau reference (mix) comme {"mat": <id>} ;
  4. la lecture generique (celle que le layer doit faire, docs/luxcore-materials.md
     §Lire un node) produit les props attendues ;
  5. un LuxMaterialGlass sur une sphere polymesh rend une image lisible avec
     le moteur natif (320x180), ainsi qu'un mur LuxMaterialMatte + damier et
     une sphere Disney + imagemap.
"""
from __future__ import print_function

import json
import os
import time

REPO = os.environ["LUXMAT_REPO"]
OUT = os.environ["LUXMAT_OUT"]
IMAGE = os.environ.get("LUXMAT_IMAGE", "")
NODES = json.load(open(os.path.join(REPO, "native", "luxcore_materials", "lux_nodes.json")))

FAILS = []


def say(msg):
    print("LUXMAT| " + msg)


def check(ok, msg):
    say(("ok     " if ok else "ECHEC  ") + msg)
    if not ok:
        FAILS.append(msg)
    return ok


# --------------------------------------------------------------------------
# Lecture generique d'un node Lux*, telle que le layer doit la faire
# (contrat v2.2 + regles lux_optional). Ne connait aucune classe en dur.
# --------------------------------------------------------------------------

T = ix.api.OfAttr


def node_id(obj):
    return str(obj.get_full_name())


def is_lux(obj, prefix):
    return obj is not None and str(obj.get_class_name()).startswith(prefix)


def read_node(obj):
    props = {"type": str(obj.get_attribute("lux_type").get_string())}
    rules = {}
    for tok in str(obj.get_attribute("lux_optional").get_string()).split():
        k, v = tok.split("=", 1)
        rules[k] = v
    deps = []
    for i in range(obj.get_attribute_count()):
        a = obj.get_attribute(i)
        if str(a.get_group_name()) not in ("lux", "lux_common"):
            continue
        name = str(a.get_name())
        if name in ("lux_type", "lux_optional"):
            continue
        prop = name.replace("__", ".")
        rule = rules.get(name)
        tex = a.get_texture() if a.is_texturable() else None
        if tex is not None and is_lux(tex, "LuxTexture"):
            props[prop] = {"tex": node_id(tex)}
            deps.append(tex)
            continue
        if rule == "@unlinked":
            continue            # entree texture seule, non branchee
        t = a.get_type()
        n = a.get_value_count()
        if t == T.TYPE_BOOL:
            value = bool(a.get_bool())
        elif t == T.TYPE_LONG:
            value = int(a.get_long())
        elif t == T.TYPE_DOUBLE:
            vals = [a.get_double(j) for j in range(n)]
            value = vals[0] if n == 1 else vals
        elif t in (T.TYPE_STRING, T.TYPE_FILE):
            value = str(a.get_string())
            if value == "":
                continue
        elif t == T.TYPE_REFERENCE:
            ref = a.get_object()
            if ref is None:
                continue
            value = {"mat": node_id(ref)}
            deps.append(ref)
        else:
            continue
        if rule is not None and str(value) == rule:
            continue
        props[prop] = value
    return props, deps


def export_graph(root):
    """Parcours en profondeur : textures d'abord, puis materiaux (contrat v2.2)."""
    textures, materials, seen = [], [], set()

    def visit(obj):
        key = node_id(obj)
        if key in seen:
            return
        seen.add(key)
        props, deps = read_node(obj)
        for d in deps:
            visit(d)
        (textures if is_lux(obj, "LuxTexture") else materials).append(
            {"op": "texture" if is_lux(obj, "LuxTexture") else "material", "id": key, "props": props})

    visit(root)
    return textures + materials


# --------------------------------------------------------------------------
# 1-2. Toutes les classes
# --------------------------------------------------------------------------

classes = ix.application.get_factory().get_classes()
created = {}
bad = []
for group in ("materials", "textures"):
    for node in NODES[group]:
        cls = node["cls"]
        if not classes.exists(cls):
            bad.append("%s non declaree" % cls)
            continue
        dso = str(classes.get(cls).get_dso_filename())
        if "luxcore_materials" not in dso:
            bad.append("%s vient de %s" % (cls, dso))
        obj = ix.cmds.CreateObject("t_" + node["type"] + ("_m" if group == "materials" else "_t"),
                                   cls, "Global", "project:/")
        if obj is None or obj.get_module() is None:
            bad.append("%s : instanciation ou module absent" % cls)
            continue
        created[cls] = obj
        if str(obj.get_attribute("lux_type").get_string()) != node["type"]:
            bad.append("%s : lux_type = %s" % (cls, obj.get_attribute("lux_type").get_string()))
        for p in node["props"] + node.get("common", []):
            if obj.get_attribute(p["attr"]) is None:
                bad.append("%s : attribut %s absent" % (cls, p["attr"]))
n_total = len(NODES["materials"]) + len(NODES["textures"])
check(not bad, "%d classes declarees par luxcore_materials.dll, instanciees, lux_type et attributs presents (%d/%d)"
      % (n_total, len(created), n_total))
for b in bad[:20]:
    say("       " + b)

# --------------------------------------------------------------------------
# 3-4. Branchements et lecture
# --------------------------------------------------------------------------

checker = ix.cmds.CreateObject("damier", "LuxTextureCheckerboard2d", "Global", "project:/")
ix.cmds.SetValues([str(checker) + ".mapping__uvscale[0]", str(checker) + ".mapping__uvscale[1]"], ["8", "4"])
ix.cmds.SetValues([str(checker) + ".texture1"], ["0.9", "0.85", "0.7"])
ix.cmds.SetValues([str(checker) + ".texture2"], ["0.1", "0.15", "0.3"])
wall = ix.cmds.CreateObject("mur", "LuxMaterialMatte", "Global", "project:/")
wall.get_attribute("kd").set_texture(checker)

kd = wall.get_attribute("kd")
got = kd.get_texture()
check(got is not None and node_id(got) == node_id(checker),
      "texture branchee relue par OfAttr.get_texture() : %s" % (node_id(got) if got else None))

scale = ix.cmds.CreateObject("echelle", "LuxTextureScale", "Global", "project:/")
scale.get_attribute("texture1").set_texture(checker)
ix.cmds.SetValues([str(scale) + ".texture2"], ["0.5", "0.5", "0.5"])

glass = ix.cmds.CreateObject("verre", "LuxMaterialGlass", "Global", "project:/")
ix.cmds.SetValues([str(glass) + ".kt"], ["0.8", "0.95", "1.0"])
ix.cmds.SetValues([str(glass) + ".interiorior"], ["1.45"])

disney = ix.cmds.CreateObject("disney", "LuxMaterialDisney", "Global", "project:/")
ix.cmds.SetValues([str(disney) + ".metallic"], ["0.0"])
ix.cmds.SetValues([str(disney) + ".roughness"], ["0.3"])
disney.get_attribute("roughness").set_texture(scale)     # flt <- texture : doit sortir en {"tex"}
img = None
if IMAGE:
    img = ix.cmds.CreateObject("image", "LuxTextureImagemap", "Global", "project:/")
    ix.cmds.SetValues([str(img) + ".file"], [IMAGE])
    ix.cmds.SetValues([str(img) + ".gamma"], ["1.0"])
    disney.get_attribute("basecolor").set_texture(img)

metal = ix.cmds.CreateObject("metal_or", "LuxMaterialMetal2", "Global", "project:/")
ix.cmds.SetValues([str(metal) + ".preset"], ["gold"])

mix = ix.cmds.CreateObject("melange", "LuxMaterialMix", "Global", "project:/")
mix.get_attribute("material1").set_object(glass)
mix.get_attribute("material2").set_object(disney)
ix.cmds.SetValues([str(mix) + ".amount"], ["0.25"])

ops = export_graph(mix)
with open(os.path.join(OUT, "export_mix.json"), "w") as f:
    json.dump(ops, f, indent=1)
by_id = dict((o["id"], o) for o in ops)
order = [o["op"] for o in ops]
check(order == sorted(order, key=lambda x: 0 if x == "texture" else 1),
      "parcours : textures avant materiaux (%s)" % ", ".join(order))
m = by_id.get(node_id(mix), {}).get("props", {})
check(m.get("type") == "mix" and m.get("material1") == {"mat": node_id(glass)}
      and m.get("material2") == {"mat": node_id(disney)} and abs(m.get("amount", 0) - 0.25) < 1e-9,
      "mix : type, material1/2 en {\"mat\"}, amount = %s" % m.get("amount"))
d = by_id.get(node_id(disney), {}).get("props", {})
check(d.get("roughness") == {"tex": node_id(scale)}, "disney.roughness branche -> %s" % d.get("roughness"))
if img is not None:
    check(d.get("basecolor") == {"tex": node_id(img)}, "disney.basecolor branche -> %s" % d.get("basecolor"))
s = by_id.get(node_id(scale), {}).get("props", {})
check(s.get("type") == "scale" and s.get("texture1") == {"tex": node_id(checker)}
      and s.get("texture2") == [0.5, 0.5, 0.5],
      "texture chainee : scale.texture1 = {\"tex\": damier}, texture2 = %s" % s.get("texture2"))
c = by_id.get(node_id(checker), {}).get("props", {})
check(c.get("type") == "checkerboard2d" and c.get("mapping.uvscale") == [8.0, 4.0]
      and c.get("mapping.type") == "uvmapping2d",
      "damier : mapping.uvscale = %s, mapping.type = %s" % (c.get("mapping.uvscale"), c.get("mapping.type")))
g = by_id.get(node_id(glass), {}).get("props", {})
check(g.get("type") == "glass" and g.get("kt") == [0.8, 0.95, 1.0] and abs(g.get("interiorior", 0) - 1.45) < 1e-9
      and "bumptex" not in g and "normaltex" not in g and "id" not in g and "emission.mapfile" not in g
      and g.get("transparency.front") == [1.0, 1.0, 1.0] and g.get("photongi.enable") is True
      and g.get("emission.directlightsampling.type") == "AUTO",
      "verre : kt, interiorior, communs presents ; bumptex/normaltex/id/fichiers vides omis")
mt = read_node(metal)[0]
check(mt.get("preset") == "gold" and "fresnel" not in mt, "metal2 : preset = %s, fresnel non branche omis" % mt.get("preset"))
mt_def = read_node(created["LuxMaterialMetal2"])[0]
check(mt_def.get("preset") == "aluminium", "metal2 par defaut : preset aluminium (defaut ClarisseAdd)")
nk = ix.cmds.CreateObject("metal_nk", "LuxMaterialMetal2", "Global", "project:/")
ix.cmds.SetValues([str(nk) + ".preset"], [""])
mt0 = read_node(nk)[0]
check("preset" not in mt0 and "n" in mt0 and "k" in mt0, "metal2 preset vide : omis, LuxCore prend n/k")
say("export du mix : %s" % os.path.join(OUT, "export_mix.json"))

# --------------------------------------------------------------------------
# 5. Rendu natif
# --------------------------------------------------------------------------

FULL = ix.api.ModuleImageQuality.QUALITY_FULL


def render(image, name):
    mod = image.get_module()
    end = time.time() + 240
    while time.time() < end:
        if mod.is_image_dirty(FULL):
            mod.compute_image(FULL, FULL)
        while ix.application.is_evaluating() and time.time() < end:
            ix.application.wait_for_events()
        ix.application.wait_for_events()
        if not mod.is_image_dirty(FULL):
            break
        time.sleep(0.02)
    handle = mod.get_image(FULL)
    if handle is None:
        return False
    ix.save_image(handle, os.path.join(OUT, name), 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
    return True


def assign(node, material):
    node.get_module().get_geometry()
    slots = node.get_attribute("materials")
    if slots.get_value_count() == 0:
        slots.set_value_count(1)
    for i in range(slots.get_value_count()):
        ix.cmds.SetValues([str(node) + ".materials[%d]" % i], [str(material)])


ball = ix.cmds.CreateObject("boule", "GeometryPolysphere", "Global", "project:/")
ix.cmds.SetValues([str(ball) + ".scale"], ["2.2", "2.2", "2.2"])
assign(ball, glass)
side = ix.cmds.CreateObject("boule_disney", "GeometrySphere", "Global", "project:/")
ix.cmds.SetValues([str(side) + ".translate"], ["-3.6", "1.3", "0.3"])
ix.cmds.SetValues([str(side) + ".scale"], ["1.1", "1.1", "1.1"])
assign(side, disney)
gold = ix.cmds.CreateObject("boule_metal", "GeometrySphere", "Global", "project:/")
ix.cmds.SetValues([str(gold) + ".translate"], ["-3.6", "-1.3", "0.3"])
ix.cmds.SetValues([str(gold) + ".radius"], ["0.55"])  # rayon distinct : voir docs (seule la 1re geometrie identique recoit son materiau sous cnode)
assign(gold, metal)
back = ix.cmds.CreateObject("fond", "GeometryPolygrid", "Global", "project:/")
ix.cmds.SetValues([str(back) + ".size[0]", str(back) + ".size[1]"], ["12", "6"])
ix.cmds.SetValues([str(back) + ".rotate"], ["90", "0", "0"])
ix.cmds.SetValues([str(back) + ".translate"], ["0", "0", "-2.5"])
assign(back, wall)
for _n in (ball, side, gold, back):
    _s = _n.get_attribute("materials")
    say("affectation %s -> %s" % (_n.get_name(), [str(_s.get_object(i).get_full_name()) if _s.get_object(i) else None for i in range(_s.get_value_count())]))

camera = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
ix.cmds.SetValues([str(camera) + ".translate"], ["0", "0", "7"])
ambient = ix.cmds.CreateObject("ambiante", "LightPhysicalAmbient", "Global", "project:/")
renderer = ix.cmds.CreateObject("renderer", "RendererRaytracer", "Global", "project:/")

image = ix.cmds.CreateObject("rendu", "Image", "Global", "project:/")
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], ["320", "180"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["1"])
ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
layer = image.get_attribute("layers").get_object(0)
layer.get_attribute("active_camera").set_object(camera)
layer.get_attribute("renderer").set_object(renderer)

t0 = time.time()
ok = render(image, "verre")
check(ok, "rendu natif 320x180 ecrit (%.1f s) : %s.exr" % (time.time() - t0, os.path.join(OUT, "verre")))

# --------------------------------------------------------------------------
# 6. Noms et categories dans le Shader Editor
# --------------------------------------------------------------------------

badnames = []
for group, cat in (("materials", "/Material/LuxCore"), ("textures", "/Texture/LuxCore")):
    for node in NODES[group]:
        c = classes.get(node["cls"])
        if str(c.get_category()) != cat or not str(c.get_ui_name()).startswith("LuxCore "):
            badnames.append("%s : categorie %s, ui_name %s" % (node["cls"], c.get_category(), c.get_ui_name()))
check(not badnames, "categories /Material/LuxCore et /Texture/LuxCore, ui_name \"LuxCore ...\" (%d classes)"
      % (len(NODES["materials"]) + len(NODES["textures"])))
for b in badnames[:10]:
    say("       " + b)

# --------------------------------------------------------------------------
# 7. Chaque node rendu avec ses valeurs par defaut, puis les cas limites.
#    Une sphere implicite seule (rayon distinct : cf. doc, une seule geometrie
#    identique recoit son materiau sous cnode), isolee par un groupe.
#    Le lanceur verifie ensuite chaque image (finie, non noire).
# --------------------------------------------------------------------------

probe = ix.cmds.CreateObject("sonde", "GeometrySphere", "Global", "project:/")
ix.cmds.SetValues([str(probe) + ".radius"], ["0.77"])
ix.cmds.SetValues([str(probe) + ".translate"], ["0", "0", "-20"])
only = ix.cmds.CreateObject("seule_sonde", "Group", "Global", "project:/")
items = only.get_attribute("inclusion_items")
items.set_value_count(1)
items.set_object(probe, 0)
cam2 = ix.cmds.CreateObject("cam_sonde", "CameraPerspective", "Global", "project:/")
ix.cmds.SetValues([str(cam2) + ".translate"], ["0", "0", "-17.6"])
small = ix.cmds.CreateObject("vignette", "Image", "Global", "project:/")
ix.cmds.SetValue(str(small) + ".resolution_mode", ["1"])
ix.cmds.SetValues([str(small) + ".resolution[0]", str(small) + ".resolution[1]"], ["48", "48"])
ix.cmds.SetValue(str(small) + ".resolution_multiplier", ["1"])
ix.cmds.AddLayer(str(small) + ".layers", "Layer3d")
slayer = small.get_attribute("layers").get_object(0)
slayer.get_attribute("active_camera").set_object(cam2)
slayer.get_attribute("renderer").set_object(renderer)
slayer.get_attribute("geometries").set_object(only)

probe_mat = ix.cmds.CreateObject("sonde_mat", "LuxMaterialMatte", "Global", "project:/")
renders = []


def shot(material, name):
    assign(probe, material)
    ok = render(small, name)
    renders.append(name)
    if not ok:
        check(False, "rendu %s" % name)
    return ok


t0 = time.time()
n_def = 0
for node in NODES["materials"]:
    if shot(created[node["cls"]], "def_m_" + node["type"]):
        n_def += 1
for node in NODES["textures"]:
    probe_mat.get_attribute("kd").set_texture(created[node["cls"]])
    if shot(probe_mat, "def_t_" + node["type"]):
        n_def += 1
check(n_def == n_total, "%d nodes rendus avec leurs valeurs par defaut, sans plantage (%.1f s)" % (n_def, time.time() - t0))


def case(name, material, what):
    t = time.time()
    ok = shot(material, "rob_" + name)
    check(ok, "cas limite %s : rendu sans plantage (%.2f s)" % (what, time.time() - t))


# Fichier introuvable / illisible : magenta, jamais de plantage.
lost = ix.cmds.CreateObject("image_perdue", "LuxTextureImagemap", "Global", "project:/")
ix.cmds.SetValues([str(lost) + ".file"], [r"C:\nulle\part\absente.exr"])
m_lost = ix.cmds.CreateObject("m_perdue", "LuxMaterialMatte", "Global", "project:/")
m_lost.get_attribute("kd").set_texture(lost)
case("fichier_absent", m_lost, "imagemap sur un fichier introuvable")
junk = ix.cmds.CreateObject("image_illisible", "LuxTextureImagemap", "Global", "project:/")
ix.cmds.SetValues([str(junk) + ".file"], [os.path.join(REPO, "native", "luxcore_materials", "lux_mat_glass.cid")])
m_junk = ix.cmds.CreateObject("m_illisible", "LuxMaterialMatte", "Global", "project:/")
m_junk.get_attribute("kd").set_texture(junk)
case("fichier_illisible", m_junk, "imagemap sur un fichier qui n'est pas une image")
check(read_node(lost)[0].get("file") == r"C:\nulle\part\absente.exr",
      "le chemin introuvable est transmis tel quel au layer (LuxCore le signalera)")

# Boucles de materiaux : mix -> lui-meme, mix A <-> mix B.
selfmix = ix.cmds.CreateObject("mix_soi", "LuxMaterialMix", "Global", "project:/")
selfmix.get_attribute("material1").set_object(selfmix)
say("       mix.material1 = lui-meme accepte par Clarisse : %s"
    % (selfmix.get_attribute("material1").get_object() is not None))
case("mix_soi", selfmix, "mix qui se reference lui-meme")
mix_a = ix.cmds.CreateObject("mix_a", "LuxMaterialMix", "Global", "project:/")
mix_b = ix.cmds.CreateObject("mix_b", "LuxMaterialMix", "Global", "project:/")
mix_a.get_attribute("material1").set_object(mix_b)
mix_b.get_attribute("material1").set_object(mix_a)
case("mix_cycle", mix_a, "boucle mix A -> mix B -> mix A")
ops = export_graph(mix_a)
check(len(ops) == 2, "export d'une boucle de materiaux : termine, %d node(s) emis une fois chacun" % len(ops))

# Boucle de textures.
loop1 = ix.cmds.CreateObject("boucle1", "LuxTextureScale", "Global", "project:/")
loop2 = ix.cmds.CreateObject("boucle2", "LuxTextureScale", "Global", "project:/")
loop1.get_attribute("texture1").set_texture(loop2)
loop2.get_attribute("texture1").set_texture(loop1)
closed = loop2.get_attribute("texture1").get_texture() is not None and loop1.get_attribute("texture1").get_texture() is not None
say("       boucle de textures acceptee par Clarisse : %s" % closed)
m_loop = ix.cmds.CreateObject("m_boucle", "LuxMaterialMatte", "Global", "project:/")
m_loop.get_attribute("kd").set_texture(loop1)
case("texture_cycle", m_loop, "boucle de textures scale1 <-> scale2")
check(len(export_graph(m_loop)) <= 3, "export d'une boucle de textures : termine")

# Node branche puis supprime.
gone_tex = ix.cmds.CreateObject("tex_supprimee", "LuxTextureFbm", "Global", "project:/")
m_gone = ix.cmds.CreateObject("m_orpheline", "LuxMaterialDisney", "Global", "project:/")
m_gone.get_attribute("basecolor").set_texture(gone_tex)
gone_mat = ix.cmds.CreateObject("mat_supprime", "LuxMaterialGlass", "Global", "project:/")
mix_gone = ix.cmds.CreateObject("mix_orphelin", "LuxMaterialMix", "Global", "project:/")
mix_gone.get_attribute("material1").set_object(gone_mat)
ix.delete_item(gone_tex)
ix.delete_item(gone_mat)
case("texture_supprimee", m_gone, "texture branchee puis supprimee")
case("materiau_supprime", mix_gone, "materiau reference par un mix puis supprime")
p = read_node(mix_gone)[0]
check("material1" not in p and "basecolor" not in read_node(m_gone)[0] or
      not isinstance(read_node(m_gone)[0].get("basecolor"), dict),
      "apres suppression : references videes, plus de {\"tex\"}/{\"mat\"} vers un node disparu")

# Melanges avec le natif.
native_tex = ix.cmds.CreateObject("damier_natif", "TextureChecker", "Global", "project:/")
m_nat = ix.cmds.CreateObject("m_tex_native", "LuxMaterialMatte", "Global", "project:/")
m_nat.get_attribute("kd").set_texture(native_tex)
case("texture_native", m_nat, "texture native Clarisse sur une entree Lux")
check(isinstance(read_node(m_nat)[0].get("kd"), list),
      "texture native branchee : le layer lit la constante (traduction v2.4 a sa charge)")
nat_mat = ix.cmds.CreateObject("diffus_natif", "MaterialPhysicalDiffuse", "Global", "project:/")
nat_mat.get_attribute("front_color").set_texture(checker)
case("materiau_natif", nat_mat, "LuxTexture sur un materiau natif MaterialPhysicalDiffuse")
mix_nat = ix.cmds.CreateObject("mix_natif", "LuxMaterialMix", "Global", "project:/")
mix_nat.get_attribute("material1").set_object(nat_mat)
case("mix_natif", mix_nat, "mix LuxCore referencant un materiau natif")

# Valeurs degenerees : division par zero, puissance negative, plages vides.
deg = ix.cmds.CreateObject("div0", "LuxTextureDivide", "Global", "project:/")
ix.cmds.SetValues([str(deg) + ".texture2"], ["0", "0", "0"])
powt = ix.cmds.CreateObject("pow_neg", "LuxTexturePower", "Global", "project:/")
ix.cmds.SetValues([str(powt) + ".base"], ["-2", "0", "-1"])
ix.cmds.SetValues([str(powt) + ".exponent"], ["-3.5"])
powt.get_attribute("base").set_texture(deg)
rem = ix.cmds.CreateObject("remap_vide", "LuxTextureRemap", "Global", "project:/")
ix.cmds.SetValues([str(rem) + ".sourcemin"], ["1"])
fb = ix.cmds.CreateObject("fbm_max", "LuxTextureFbm", "Global", "project:/")
ix.cmds.SetValues([str(fb) + ".octaves"], ["29"])
br = ix.cmds.CreateObject("brique_nulle", "LuxTextureBrick", "Global", "project:/")
ix.cmds.SetValues([str(br) + ".brickwidth"], ["0"])
ix.cmds.SetValues([str(br) + ".brickheight"], ["0"])
mixt = ix.cmds.CreateObject("melange_degenere", "LuxTextureMix", "Global", "project:/")
mixt.get_attribute("texture1").set_texture(powt)
mixt.get_attribute("texture2").set_texture(br)
mixt.get_attribute("amount").set_texture(rem)
m_deg = ix.cmds.CreateObject("m_degenere", "LuxMaterialDisney", "Global", "project:/")
m_deg.get_attribute("basecolor").set_texture(mixt)
m_deg.get_attribute("roughness").set_texture(fb)
ix.cmds.SetValues([str(m_deg) + ".emission"], ["1e30", "0", "0"])
case("valeurs_degenerees", m_deg, "division par zero, puissance negative, plage vide, octaves 29, brique 0, emission 1e30")


# --------------------------------------------------------------------------
# 8. Revue M-1..M-4 : la valeur juste est prise au rendu qui suit une
#    edition, sans edition supplementaire ; et stress multi-fils.
# --------------------------------------------------------------------------

green_png = os.environ.get("LUXMAT_IMAGE2", "")

# M-1 : brancher une texture sur kd -> le rendu suivant la montre.
m1 = ix.cmds.CreateObject("m1_mat", "LuxMaterialMatte", "Global", "project:/")
ix.cmds.SetValues([str(m1) + ".kd"], ["0", "0", "1"])
shot(m1, "m1_avant")                                  # bleu
red = ix.cmds.CreateObject("m1_rouge", "LuxTextureConstfloat3", "Global", "project:/")
ix.cmds.SetValues([str(red) + ".value"], ["1", "0", "0"])
m1.get_attribute("kd").set_texture(red)
shot(m1, "m1_branche")                                # rouge attendu
ix.delete_item(red)
shot(m1, "m1_supprime")                               # bleu attendu, sans plantage

# M-2 / M-3 : preset et fichier changes, rendu immediatement apres.
m2 = ix.cmds.CreateObject("m2_metal", "LuxMaterialMetal2", "Global", "project:/")
ix.cmds.SetValues([str(m2) + ".preset"], ["gold"])
shot(m2, "m2_or")
ix.cmds.SetValues([str(m2) + ".preset"], ["silver"])
shot(m2, "m2_argent")
if green_png:
    m3img = ix.cmds.CreateObject("m3_image", "LuxTextureImagemap", "Global", "project:/")
    ix.cmds.SetValues([str(m3img) + ".file"], [IMAGE])
    ix.cmds.SetValues([str(m3img) + ".gamma"], ["1.0"])
    m3 = ix.cmds.CreateObject("m3_mat", "LuxMaterialMatte", "Global", "project:/")
    m3.get_attribute("kd").set_texture(m3img)
    shot(m3, "m3_avant")                              # degrade rouge -> bleu
    ix.cmds.SetValues([str(m3img) + ".file"], [green_png])
    shot(m3, "m3_fichier")                            # vert attendu

# M-4 : opacite passee sous 1 -> transparent des le rendu suivant.
m4 = ix.cmds.CreateObject("m4_mat", "LuxMaterialMatte", "Global", "project:/")
ix.cmds.SetValues([str(m4) + ".transparency__front"], ["0.2", "0.2", "0.2"])
shot(m4, "m4_opacite")                                # alpha ~0.2 attendu

# Stress : rendu natif multi-fils pendant qu'on edite, debranche, supprime et
# rebranche. Toutes les editions partent du fil principal pendant que les
# fils de rendu tournent.
ix.cmds.SetValues([str(renderer) + ".anti_aliasing_sample_count"], ["64"])
ix.cmds.SetValues([str(image) + ".resolution[0]", str(image) + ".resolution[1]"], ["640", "360"])
edits = {"n": 0, "pendant_rendu": 0, "suppressions": 0, "rebranchements": 0}
state = {"tex": checker, "k": 0}
presets = ["gold", "silver", "copper", "aluminium", ""]


def one_edit():
    k = state["k"]
    state["k"] = k + 1
    step = k % 8
    if step == 0:
        ix.cmds.SetValues([str(metal) + ".preset"], [presets[k % len(presets)]])
    elif step == 1 and img is not None:
        ix.cmds.SetValues([str(img) + ".file"], [green_png if (k // 8) % 2 else IMAGE])
    elif step == 2:
        wall.get_attribute("kd").set_texture(None)      # debrancher
        ix.cmds.SetValues([str(wall) + ".kd"], ["0.3", "0.6", "0.3"])
    elif step == 3:
        # supprimer la texture branchee, en creer une neuve et la rebrancher
        old = state["tex"]
        new = ix.cmds.CreateObject("stress_damier_%d" % k, "LuxTextureCheckerboard2d", "Global", "project:/")
        ix.cmds.SetValues([str(new) + ".mapping__uvscale[0]", str(new) + ".mapping__uvscale[1]"], [str(2 + k % 7), "3"])
        wall.get_attribute("kd").set_texture(new)
        edits["rebranchements"] += 1
        if old is not None and old is not checker:
            ix.delete_item(old)
            edits["suppressions"] += 1
        state["tex"] = new
    elif step == 4:
        ix.cmds.SetValues([str(glass) + ".transparency__front"], ["%.2f" % (0.3 + 0.1 * (k % 7))] * 3)
    elif step == 5:
        ix.cmds.SetValues([str(checker) + ".mapping__uvscale[0]"], [str(1 + k % 9)])
    elif step == 6:
        disney.get_attribute("roughness").set_texture(scale if (k // 8) % 2 else fb)
    else:
        ix.cmds.SetValues([str(mix) + ".amount"], ["%.2f" % ((k % 10) / 10.0)])
    edits["n"] += 1


t0 = time.time()
mod = image.get_module()
renders_done = 0
while time.time() - t0 < 25:
    if mod.is_image_dirty(FULL):
        mod.compute_image(FULL, FULL)
        renders_done += 1
    burst = 0
    while ix.application.is_evaluating() and burst < 40:
        one_edit()
        edits["pendant_rendu"] += 1
        burst += 1
        ix.application.wait_for_events()
    if not ix.application.is_evaluating():
        one_edit()
        ix.application.wait_for_events()
ok = render(image, "stress_final")
say("       stress : %d editions dont %d pendant un rendu, %d suppressions, %d rebranchements, %d rendus lances en %.0f s"
    % (edits["n"], edits["pendant_rendu"], edits["suppressions"], edits["rebranchements"], renders_done, time.time() - t0))
check(ok and edits["pendant_rendu"] > 20,
      "stress multi-fils : rendus natifs pendant editions, suppressions et rebranchements, sans plantage")
renders.append("stress_final")
# Props par defaut de chaque node, telles que le layer les enverra : validees
# ensuite par pyluxcore (luxcore_materials_luxparse.py).
defaults = {}
for cls, obj in created.items():
    defaults[cls] = read_node(obj)[0]
with open(os.path.join(OUT, "defaults.json"), "w") as f:
    json.dump({"defaults": defaults, "graph": export_graph(mix)}, f, indent=1)

with open(os.path.join(OUT, "renders.json"), "w") as f:
    json.dump(renders, f)
say("%d vignettes listees dans renders.json" % len(renders))

say("VERDICT %s (%d echec(s))" % ("VERT" if not FAILS else "ROUGE", len(FAILS)))
