# -*- coding: utf-8 -*-
"""Les valeurs par defaut des nodes Lux* sont-elles acceptees par LuxCore ?

    <python313> native/tests/luxcore_materials_luxparse.py <defaults.json> <image de test>

Lance par luxcore_materials_run.py apres le banc cnode, qui a ecrit
defaults.json (props de chaque node telles que le layer les enverra, et le
graphe de test). Avec pyluxcore 2.11.2 :

  1. chaque texture et chaque materiau par defaut est parse par une scene
     LuxCore (une erreur = une valeur par defaut que LuxCore refuse) ;
  2. le graphe de test (textures chainees, {"tex"}, {"mat"}) est parse ;
  3. chaque materiau par defaut est rendu en CPU (PATHCPU, 64x64, 16 passes)
     sur une sphere sous un ciel constant : image finie et non noire.

Ecrit "LUXPARSE| ok/ECHEC ..." et sort 1 au premier echec de categorie.
"""
from __future__ import print_function

import json
import os
import math
import sys
import time

import numpy as np
import pyluxcore

FAILS = []


def say(msg):
    print("LUXPARSE| " + msg)
    sys.stdout.flush()


def check(ok, msg):
    say(("ok     " if ok else "ECHEC  ") + msg)
    if not ok:
        FAILS.append(msg)


def props_from(prefix, props, refs):
    """Meme conversion que lux_server.lux_props_from_dict."""
    p = pyluxcore.Properties()
    for k, v in props.items():
        if isinstance(v, dict):
            v = refs.get(v.get("tex") or v.get("mat"))
            if v is None:
                continue
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, str):
            p.Set(pyluxcore.Property(prefix + k, v))
        elif isinstance(v, (list, tuple)):
            p.Set(pyluxcore.Property(prefix + k, [int(x) if isinstance(x, bool) else x for x in v]))
        else:
            p.Set(pyluxcore.Property(prefix + k, [v]))
    return p


BASE = """
scene.materials.M_base.type = matte
scene.materials.M_base.kd = 0.6 0.6 0.6
scene.materials.M_base2.type = matte
scene.materials.M_base2.kd = 0.2 0.4 0.8
"""



def fill_refs(props):
    """Un mix/twosided/glossycoating par defaut n'a pas de reference : LuxCore
    en exige. On branche deux matte de base, comme le ferait l'utilisateur."""
    out = dict(props)
    needed = {"mix": ("material1", "material2"), "twosided": ("frontmaterial", "backmaterial"),
              "glossycoating": ("base",)}.get(props["type"], ())
    for i, k in enumerate(needed):
        if k not in out:
            out[k] = ("M_base", "M_base2")[i]
    return out


def sphere(n=24):
    pts, uvs, nrm, tris = [], [], [], []
    for i in range(n + 1):
        th = math.pi * i / n
        for j in range(2 * n + 1):
            ph = 2 * math.pi * j / (2 * n)
            p = (math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph), math.cos(th))
            pts.append(p); nrm.append(p); uvs.append((j / (2.0 * n), 1 - i / float(n)))
    w = 2 * n + 1
    for i in range(n):
        for j in range(2 * n):
            a, b, c, d = i * w + j, i * w + j + 1, (i + 1) * w + j, (i + 1) * w + j + 1
            tris.append((a, c, b)); tris.append((b, c, d))
    return pts, tris, nrm, uvs


def render_material(mat_props, refs_text, w=64, h=64, spp=16):
    scene = pyluxcore.Scene()
    p = pyluxcore.Properties()
    p.SetFromString(BASE + """
        scene.camera.type = perspective
        scene.camera.lookat.orig = 0 -4 0
        scene.camera.lookat.target = 0 0 0
        scene.camera.up = 0 0 1
        scene.camera.fieldofview = 40
        scene.lights.sky.type = constantinfinite
        scene.lights.sky.color = 0.8 0.8 0.8
        scene.lights.sun.type = distant
        scene.lights.sun.direction = -1 1 -1
        scene.lights.sun.color = 3 3 3
    """ + refs_text)
    scene.Parse(p)
    scene.Parse(mat_props)
    pts, tris, nrm, uvs = sphere()
    scene.DefineMesh("sph", pts, tris, nrm, uvs, None, None)
    o = pyluxcore.Properties()
    o.Set(pyluxcore.Property("scene.objects.o.shape", "sph"))
    o.Set(pyluxcore.Property("scene.objects.o.material", "M"))
    scene.Parse(o)
    c = pyluxcore.Properties()
    c.SetFromString("""
        renderengine.type = PATHCPU
        sampler.type = SOBOL
        film.width = %d
        film.height = %d
        film.imagepipelines.0.0.type = TONEMAP_LINEAR
        film.imagepipelines.0.0.scale = 1.0
        batch.haltspp = %d
    """ % (w, h, spp))
    session = pyluxcore.RenderSession(pyluxcore.RenderConfig(c, scene))
    session.Start()
    end = time.time() + 60
    while time.time() < end:
        time.sleep(0.05)
        session.UpdateStats()
        if session.HasDone():
            break
    buf = np.zeros(w * h * 3, dtype=np.float32)
    session.GetFilm().GetOutputFloat(pyluxcore.FilmOutputType.RGB_IMAGEPIPELINE, buf)
    session.Stop()
    return buf


def write_ppm(path, img):
    """Image a regarder (sRGB approche, gamma 2.2)."""
    data = (np.clip(img, 0, 1) ** (1 / 2.2) * 255 + 0.5).astype(np.uint8)
    with open(path, "wb") as f:
        f.write(b"P6 %d %d 255\n" % (img.shape[1], img.shape[0]))
        f.write(data.tobytes())


def main(path, image):
    pyluxcore.Init(lambda msg: None)
    data = json.load(open(path))
    defaults = data["defaults"]

    # 1. Parse de chaque node par defaut, isolement.
    bad = []
    for cls in sorted(defaults):
        props = dict(defaults[cls])
        if props["type"] == "imagemap" and "file" not in props:
            props["file"] = image
        scene = pyluxcore.Scene()
        try:
            base = pyluxcore.Properties()
            base.SetFromString(BASE)
            scene.Parse(base)
            if cls.startswith("LuxTexture"):
                scene.Parse(props_from("scene.textures.T.", props, {}))
            else:
                scene.Parse(props_from("scene.materials.M.", fill_refs(props), {}))
        except Exception as e:
            bad.append("%s (%s) : %s" % (cls, props["type"], str(e).strip()[:160]))
    check(not bad, "%d nodes par defaut acceptes par LuxCore %s (Scene.Parse)"
          % (len(defaults), pyluxcore.Version()))
    for b in bad:
        say("       " + b)

    # 2. Graphe de test : textures chainees, {"tex"}, {"mat"}.
    try:
        scene = pyluxcore.Scene()
        refs = {}
        for i, op in enumerate(data["graph"]):
            name = ("T%d" if op["op"] == "texture" else "M%d") % i
            refs[op["id"]] = name
            sect = "textures" if op["op"] == "texture" else "materials"
            scene.Parse(props_from("scene.%s.%s." % (sect, name), op["props"], refs))
        check(True, "graphe de test (%d nodes, textures chainees, mix -> verre + disney) parse par LuxCore"
              % len(data["graph"]))
    except Exception as e:
        check(False, "graphe de test refuse par LuxCore : %s" % str(e).strip()[:200])

    # 3. Rendu CPU de chaque materiau par defaut.
    t0 = time.time()
    rbad = []
    n = 0
    for cls in sorted(c for c in defaults if c.startswith("LuxMaterial")):
        props = fill_refs(defaults[cls])
        try:
            buf = render_material(props_from("scene.materials.M.", props, {}), "")
            img = buf.reshape(64, 64, 3)
            # La sphere occupe le centre ; les coins ne voient que le ciel.
            centre = float(img[24:40, 24:40].mean())
            coin = float(img[0:6, 0:6].mean())
            write_ppm(os.path.join(os.path.dirname(path), "lux_%s.ppm" % defaults[cls]["type"]), img)
            if not np.isfinite(buf).all():
                rbad.append("%s : NaN/inf dans l'image" % cls)
            elif centre < 0.01 and cls != "LuxMaterialNull":
                rbad.append("%s : sphere noire (centre %.4f)" % (cls, centre))
            n += 1
            say("       %-34s centre %.3f  ciel %.3f" % (cls, centre, coin))
        except Exception as e:
            rbad.append("%s : %s" % (cls, str(e).strip()[:160]))
    check(not rbad, "%d materiaux par defaut rendus par LuxCore (PATHCPU 64x64, 16 passes) : finis, non noirs (%.1f s)"
          % (n, time.time() - t0))
    for b in rbad:
        say("       " + b)

    say("VERDICT %s (%d echec(s))" % ("VERT" if not FAILS else "ROUGE", len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    code = main(sys.argv[1], sys.argv[2])
    sys.stdout.flush()
    # pyluxcore plante (segfault) quand l interpreteur detruit ses objets a la
    # sortie, APRES le verdict : on sort sans passer par cette destruction.
    os._exit(code)
