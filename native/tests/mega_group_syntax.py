# -*- coding: utf-8 -*-
"""Banc mega-scenes : quelle syntaxe accepte la forme LuxCore `group` (2.11.2) ?

    python tests/mega_group_syntax.py

Essaie plusieurs ecritures sur une scene minuscule et dit, pour chacune, si
Scene.Parse l'accepte et combien de triangles la scene compte ensuite (si le
groupe recopie ses membres, le compte est la somme ; s'il instancie, aussi --
le compte seul ne tranche pas, la VRAM si : voir mega_group_probe.py).
"""
import os

CACHE = os.path.join(os.environ["LOCALAPPDATA"], "ClarisseAdd", "luxcore_kernel_cache")
os.environ["TMP"] = os.environ["TEMP"] = CACHE
import numpy as np        # noqa: E402
import pyluxcore          # noqa: E402

pyluxcore.Init(lambda m: None)
PTS = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
TRI = np.array([[0, 1, 2]], np.uint32)
I4 = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
T4 = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 2.0, 0, 0, 1.0]

VARIANTS = {
    "shape.N.name + shape.N.transformation": {
        "scene.shapes.G.type": "group",
        "scene.shapes.G.shape.0.name": "tri", "scene.shapes.G.shape.0.transformation": I4,
        "scene.shapes.G.shape.1.name": "tri", "scene.shapes.G.shape.1.transformation": T4},
    "shape.N.shape + shape.N.transformation": {
        "scene.shapes.G.type": "group",
        "scene.shapes.G.shape.0.shape": "tri", "scene.shapes.G.shape.0.transformation": I4,
        "scene.shapes.G.shape.1.shape": "tri", "scene.shapes.G.shape.1.transformation": T4},
    "shape.N = nom + transformation.N": {
        "scene.shapes.G.type": "group",
        "scene.shapes.G.shape.0": "tri", "scene.shapes.G.transformation.0": I4,
        "scene.shapes.G.shape.1": "tri", "scene.shapes.G.transformation.1": T4},
    # Le message cite le 4e champ de la cle : ce champ serait l'identifiant du membre.
    "N.shape + N.transformation": {
        "scene.shapes.G.type": "group",
        "scene.shapes.G.0.shape": "tri", "scene.shapes.G.0.transformation": I4,
        "scene.shapes.G.1.shape": "tri", "scene.shapes.G.1.transformation": T4},
    "<forme>.transformation": {
        "scene.shapes.G.type": "group",
        "scene.shapes.G.tri.transformation": T4},
    "N.name + N.transformation": {
        "scene.shapes.G.type": "group",
        "scene.shapes.G.0.name": "tri", "scene.shapes.G.0.transformation": I4,
        "scene.shapes.G.1.name": "tri", "scene.shapes.G.1.transformation": T4},
}

for label, props in VARIANTS.items():
    scene = pyluxcore.Scene()
    scene.DefineMeshExt("tri", PTS, TRI, None, None, None, None)
    p = pyluxcore.Properties()
    for k, v in props.items():
        p.Set(pyluxcore.Property(k, v))
    p.Set(pyluxcore.Property("scene.materials.m.type", "matte"))
    p.Set(pyluxcore.Property("scene.objects.o.shape", "G"))
    p.Set(pyluxcore.Property("scene.objects.o.material", "m"))
    try:
        scene.Parse(p)
        out = scene.ToProperties()
        keys = [k for k in out.GetAllNames() if ".G" in k or "objects.o" in k]
        print("ACCEPTE  %-40s cles relues : %s" % (label, keys[:8]))
    except Exception as e:  # noqa
        print("REFUSE   %-40s %s" % (label, str(e)[:160]))
