# -*- coding: utf-8 -*-
"""Genere les nodes Clarisse des materiaux et textures LuxCore.

    <python> native/luxcore_materials/generate.py

Relancable a volonte (Python 3.7+). Lit `lux_table.py` et ecrit, dans ce
dossier :

  lux_mat_<type>.cid / lux_tex_<type>.cid   une classe Clarisse par type LuxCore
  lux_registry.cpp                          enregistrement C++ de toutes les classes
  lux_nodes.json                            description lisible par machine (layer, bancs)

et remplace dans docs/luxcore-materials.md le bloc entre les marqueurs
<!-- GENERE:debut --> et <!-- GENERE:fin -->.

Ensuite : python native/build.py luxcore_materials
"""
from __future__ import print_function

import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import lux_table  # noqa: E402

IMAGE_EXT = ["exr", "tif", "tiff", "tx", "hdr", "png", "jpg", "jpeg", "tga", "bmp", "psd"]


def attr_name(prop):
    """Convention du contrat v2.2 : '.' -> '__'."""
    return prop.replace(".", "__")


def q(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def num(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        s = repr(v)
        return s
    return str(v)


def emit_prop(p, indent="        "):
    """Un attribut CID pour une propriete LuxCore."""
    name = attr_name(p["name"])
    kind = p["kind"]
    lines = []
    body = []

    def add(line):
        body.append(indent + "    " + line)

    if p.get("doc"):
        add("doc " + q(p["doc"]))
    if p.get("hidden"):
        add("hidden yes")

    rng = p.get("rng")
    ui = p.get("ui") or rng

    if kind in ("col", "texonly", "colc"):
        ctype = "color"
        if kind != "colc":
            add("texturable yes")
        add("animatable yes")
        val = p["default"] if p["default"] is not None else (1, 1, 1)
        add("value " + " ".join(num(float(x)) for x in val))
    elif kind in ("flt", "dbl"):
        ctype = "double"
        if kind == "flt":
            add("texturable yes")
        add("animatable yes")
        if rng:
            add("numeric_range yes %s %s" % (num(float(rng[0])), num(float(rng[1]))))
            add("ui_range yes %s %s" % (num(float(ui[0])), num(float(ui[1]))))
            if rng == (0, 1):
                add("slider yes")
        add("value " + num(float(p["default"])))
    elif kind == "int":
        ctype = "long"
        add("animatable yes")
        if rng:
            add("numeric_range yes %d %d" % (rng[0], rng[1]))
            add("ui_range yes %d %d" % (ui[0], ui[1]))
        add("value %d" % p["default"])
    elif kind == "bool":
        ctype = "bool"
        add("animatable yes")
        add("value " + num(bool(p["default"])))
    elif kind == "str":
        ctype = "string"
        add("value " + q(p["default"] or ""))
    elif kind == "enum":
        ctype = "string"
        for c in p["choices"]:
            add("preset %s %s" % (q(c if c else "(none)"), q(c)))
        add("value " + q(p["default"] or ""))
    elif kind == "file":
        ctype = "filename_open"
        add("extension " + " ".join(q(e) for e in IMAGE_EXT + ["ies"]))
        add('value ""')
    elif kind == "mat":
        ctype = "reference"
        add('filter "Material"')
        add('value ""')
    elif kind == "d2":
        ctype = "double[2]"
        add("animatable yes")
        add("value " + " ".join(num(float(x)) for x in p["default"]))
    elif kind == "d16":
        ctype = "double[16]"
        add("value " + " ".join(num(float(x)) for x in p["default"]))
    else:
        raise ValueError("genre inconnu %r (%s)" % (kind, p["name"]))

    lines.append(indent + "%s %s {" % (ctype, q(name)))
    lines += body
    lines.append(indent + "}")
    return lines


def optional_rules(props):
    """Regles d'omission propres a la classe (attribut cache lux_optional).

    `nom=@unlinked` : omis s'il n'est branche sur rien.
    `nom=valeur`    : omis s'il vaut exactement cette valeur.
    Les chaines, fichiers et references vides sont toujours omis (regle
    generale, pas listee ici).
    """
    rules = []
    for p in props:
        if p["kind"] == "texonly":
            rules.append("%s=@unlinked" % attr_name(p["name"]))
        elif "omit" in p:
            rules.append("%s=%s" % (attr_name(p["name"]), p["omit"]))
    return " ".join(rules)


def ui_label(cls):
    """Nom lisible dans le Shader Editor : BlenderDistortednoise -> Blender Distortednoise."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", cls)


def write_if_changed(path, text):
    old = None
    if os.path.exists(path):
        with io.open(path, "r", encoding="utf-8") as f:
            old = f.read()
    if old != text:
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return True
    return False


def material_cid(m):
    cls = "LuxMaterial" + m["cls"]
    props = m["props"]
    common = lux_table.MATERIAL_COMMON
    lines = ['class %s "Material" {' % q(cls),
             "    ui_name " + q("LuxCore " + ui_label(m["cls"])),
             "    #version 0.1",
             '    category "/Material/LuxCore"',
             "    doc " + q("LuxCore '%s' -- %s Rendu par LuxCore via LayerLux ; "
                           "le moteur natif n'en montre qu'une approximation."
                           % (m["type"], m.get("doc", ""))),
             '    attribute_group "lux" {',
             '        string "lux_type" {',
             "            hidden yes",
             "            value " + q(m["type"]),
             "        }",
             '        string "lux_optional" {',
             "            hidden yes",
             "            value " + q(optional_rules(props + common)),
             "        }"]
    for p in props:
        lines += emit_prop(p)
    lines.append("    }")
    lines.append('    attribute_group "lux_common" {')
    lines.append("        collapsed yes")
    for p in common:
        lines += emit_prop(p)
    lines.append("    }")
    lines.append("}")
    return cls, "\n".join(lines) + "\n"


def texture_cid(t):
    cls = "LuxTexture" + t["cls"]
    props = list(t["props"])
    if t["mapping"] == "2d":
        props += lux_table.MAPPING_2D
    elif t["mapping"] == "3d":
        props += lux_table.MAPPING_3D
    lines = ['class %s %s {' % (q(cls), q(t["base"])),
             "    ui_name " + q("LuxCore " + ui_label(t["cls"])),
             "    #version 0.1",
             '    category "/Texture/LuxCore"',
             "    doc " + q("LuxCore '%s' -- %s" % (t["type"], t.get("doc", ""))),
             '    attribute_group "lux" {',
             '        string "lux_type" {',
             "            hidden yes",
             "            value " + q(t["type"]),
             "        }",
             '        string "lux_optional" {',
             "            hidden yes",
             "            value " + q(optional_rules(props)),
             "        }"]
    for p in props:
        lines += emit_prop(p)
    lines.append("    }")
    master = next((attr_name(p["name"]) for p in t["props"]
                   if p["kind"] in ("col", "flt", "texonly")), None)
    if master:
        lines += ['    set "master_input" {', "        value " + q(master), "    }"]
    if t["base"] == "TextureSpatial":
        # Apercu CPU : 2D -> projection UV ; 3D -> planaire 3D (position objet).
        proj = 6 if t["mapping"] == "2d" else 0
        lines += ['    set "projection" {', "        value %d" % proj, "    }"]
        if t["mapping"] == "3d":
            lines += ['    set "space" {', "        value 0", "    }"]
    lines.append("}")
    return cls, props, "\n".join(lines) + "\n"


def cstr(s):
    return "nullptr" if not s else '"%s"' % attr_name(s)


NUMERIC_KINDS = ("col", "flt", "texonly", "colc", "dbl", "int")


def validate_slots():
    """Chaque slot d'apercu doit nommer une propriete NUMERIQUE de la classe :
    le runtime y lie un OfAttrDynEvaluator, dont l'evaluation sur une chaine ou
    une reference n'a pas de sens (revue M-8). Une table fausse arrete le
    generateur au lieu de produire un piege dans le C++."""
    errors = []
    for m in lux_table.MATERIALS:
        by = dict((p["name"], p) for p in m["props"] + lux_table.MATERIAL_COMMON)
        for slot in ("color", "spec", "rough", "metal", "amount"):
            name = m["preview"].get(slot)
            if name and (name not in by or by[name]["kind"] not in NUMERIC_KINDS):
                errors.append("LuxMaterial%s.preview.%s = %r" % (m["cls"], slot, name))
        for slot in ("a", "b"):
            name = m["preview"].get(slot)
            if name and (name not in by or by[name]["kind"] != "mat"):
                errors.append("LuxMaterial%s.preview.%s = %r (doit etre une reference de materiau)" % (m["cls"], slot, name))
    for t in lux_table.TEXTURES:
        by = dict((p["name"], p) for p in t["props"])
        for slot in ("a", "b", "c", "d", "e"):
            name = t["preview"].get(slot)
            if name and (name not in by or by[name]["kind"] not in NUMERIC_KINDS):
                errors.append("LuxTexture%s.preview.%s = %r" % (t["cls"], slot, name))
    if errors:
        sys.exit("slots d'apercu invalides :\n  " + "\n  ".join(errors))


def registry_cpp(mats, texs):
    out = ["// GENERE par generate.py a partir de lux_table.py -- ne pas editer.",
           "//",
           "// Chaque .cma definit deux fonctions statiques au meme nom (declare_class",
           "// et create_cma). On les renomme par macro a l'inclusion pour en loger",
           "// plusieurs dans une seule unite de compilation.",
           "",
           "#include \"lux_runtime.h\"",
           ""]
    for stem, cls in mats + texs:
        out += ["#define declare_class declare_class_%s" % cls,
                "#define create_cma create_cma_%s" % cls,
                "#include <%s.cma>" % stem,
                "#undef declare_class",
                "#undef create_cma"]
    out += ["", "static const LuxMatRecipe s_mat_recipes[] = {"]
    for m in lux_table.MATERIALS:
        pv = m["preview"]
        has_preset = any(p["name"] == "preset" for p in m["props"])
        out.append('    { "LuxMaterial%s", LUX_MAT_%s, %s, %s, %s, %s, %s, %s, %s, %s },' % (
            m["cls"], pv["kind"], cstr(pv.get("color")), cstr(pv.get("spec")),
            cstr(pv.get("rough")), cstr(pv.get("metal")), cstr(pv.get("amount")),
            cstr(pv.get("a")), cstr(pv.get("b")), '"preset"' if has_preset else "nullptr"))
    out += ["};", "", "static const LuxTexRecipe s_tex_recipes[] = {"]
    for t in lux_table.TEXTURES:
        pv = t["preview"]
        mp = {"2d": 2, "3d": 3}.get(t["mapping"], 0)
        out.append('    { "LuxTexture%s", LUX_TEX_%s, %d, %s, %s, %s, %s, %s },' % (
            t["cls"], pv["kind"], mp, cstr(pv.get("a")), cstr(pv.get("b")),
            cstr(pv.get("c")), cstr(pv.get("d")), cstr(pv.get("e"))))
    out += ["};", "", "void", "lux_register_all(OfApp& app, CoreVector<OfClass *>& new_classes)", "{",
            "    OfClassFactory& classes = app.get_factory().get_classes();"]
    for i, (stem, cls) in enumerate(mats):
        out.append("    lux_register_material(new_classes, declare_class_%s(classes, true), "
                   "(LuxCreateCma)create_cma_%s, &s_mat_recipes[%d]);" % (cls, cls, i))
    for i, (stem, cls) in enumerate(texs):
        spatial = "true" if lux_table.TEXTURES[i]["base"] == "TextureSpatial" else "false"
        out.append("    lux_register_texture(new_classes, declare_class_%s(classes, true), "
                   "(LuxCreateCma)create_cma_%s, &s_tex_recipes[%d], %s);" % (cls, cls, i, spatial))
    out += ["}", ""]
    return "\n".join(out)


def prop_json(p):
    return dict(lux=p["name"], attr=attr_name(p["name"]), kind=p["kind"],
                default=p["default"], choices=p.get("choices"))


def doc_block(mats, texs):
    L = ["<!-- GENERE:debut -- produit par native/luxcore_materials/generate.py, ne pas editer a la main -->",
         "",
         "### Materiaux (%d)" % len(lux_table.MATERIALS), "",
         "| Classe Clarisse | `type` LuxCore | Proprietes (`lux`) | Apercu CPU |",
         "|---|---|---|---|"]
    for m in lux_table.MATERIALS:
        props = ", ".join("`%s`%s" % (p["name"], "*" if p["kind"] in ("col", "flt", "texonly") else "")
                          for p in m["props"]) or "--"
        L.append("| `LuxMaterial%s` | `%s` | %s | %s |" % (m["cls"], m["type"], props, m["preview"]["kind"]))
    L += ["", "`*` = texturable (branchable dans le Shader Editor).", "",
          "Groupe `lux_common`, sur tous les materiaux : " +
          ", ".join("`%s`" % p["name"] for p in lux_table.MATERIAL_COMMON) + ".", "",
          "### Textures (%d)" % len(lux_table.TEXTURES), "",
          "| Classe Clarisse | `type` LuxCore | Base | Mapping | Proprietes (`lux`) | Apercu CPU |",
          "|---|---|---|---|---|---|"]
    for t in lux_table.TEXTURES:
        props = ", ".join("`%s`%s" % (p["name"], "*" if p["kind"] in ("col", "flt", "texonly") else "")
                          for p in t["props"]) or "--"
        L.append("| `LuxTexture%s` | `%s` | %s | %s | %s | %s |" % (
            t["cls"], t["type"], t["base"], t["mapping"] or "--", props, t["preview"]["kind"]))
    L += ["", "<!-- GENERE:fin -->"]
    return "\n".join(L)


def main():
    validate_slots()
    mats, texs, nodes = [], [], {"materials": [], "textures": []}
    written = 0
    keep = set()
    for m in lux_table.MATERIALS:
        cls, text = material_cid(m)
        stem = "lux_mat_" + m["type"]
        keep.add(stem + ".cid")
        written += write_if_changed(os.path.join(HERE, stem + ".cid"), text)
        mats.append((stem, cls))
        nodes["materials"].append(dict(cls=cls, type=m["type"],
                                       props=[prop_json(p) for p in m["props"]],
                                       common=[prop_json(p) for p in lux_table.MATERIAL_COMMON]))
    for t in lux_table.TEXTURES:
        cls, props, text = texture_cid(t)
        stem = "lux_tex_" + t["type"]
        keep.add(stem + ".cid")
        written += write_if_changed(os.path.join(HERE, stem + ".cid"), text)
        texs.append((stem, cls))
        nodes["textures"].append(dict(cls=cls, type=t["type"], base=t["base"], mapping=t["mapping"],
                                      props=[prop_json(p) for p in props]))
    # CID orphelins (type retire de la table) : on les supprime, et leur .cma.
    for f in os.listdir(HERE):
        if re.match(r"lux_(mat|tex)_.*\.cid$", f) and f not in keep:
            os.remove(os.path.join(HERE, f))
            cma = os.path.join(HERE, f[:-4] + ".cma")
            if os.path.exists(cma):
                os.remove(cma)
            print("  supprime", f)
    written += write_if_changed(os.path.join(HERE, "lux_registry.cpp"), registry_cpp(mats, texs))
    written += write_if_changed(os.path.join(HERE, "lux_nodes.json"),
                                json.dumps(nodes, indent=1, ensure_ascii=False) + "\n")

    doc = os.path.join(ROOT, "docs", "luxcore-materials.md")
    if os.path.exists(doc):
        with io.open(doc, "r", encoding="utf-8") as f:
            text = f.read()
        new = re.sub(r"(?s)<!-- GENERE:debut.*?<!-- GENERE:fin -->", lambda _: doc_block(mats, texs), text)
        written += write_if_changed(doc, new)
    print("%d materiaux, %d textures, %d fichiers reecrits" % (len(mats), len(texs), written))


if __name__ == "__main__":
    main()
