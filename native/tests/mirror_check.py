# -*- coding: utf-8 -*-
"""GeometryMirror : un cube miroir donne-t-il les bons chiffres ?

Lance par cnode via -script (voir mirror_run.py). Source : un cube de 1 m
decale de +0.5 m en z, donc pose sur le plan z=0 (plan par defaut : centre 0,
normale +z). Attendus :

  weld off, clamp off : 16 sommets, 12 faces, copie en z in [-1, 0]
  weld on             : 8 + 8 - 4 = 12 sommets (le quad z=0 se soude)
  clamp on (cube a cheval sur le plan, centre a 0) : moitie haute + son miroir
  offset 0.1          : ecart de 0.2 entre les deux moities
"""
import os

CLASS = "GeometryMirror"
print("")
print("=" * 64)

classes = ix.application.get_factory().get_classes()
print("classe declaree : %s" % ("OUI" if classes.exists(CLASS) else "NON"))

fails = []


def check(label, got, want):
    ok = got == want
    print("%-34s got=%s want=%s %s" % (label, got, want, "ok" if ok else "ECHEC"))
    if not ok:
        fails.append(label)


def box_class():
    for name in ("GeometryPolybox",):
        if classes.exists(name):
            return name
    return None


def zrange(mesh):
    cloud = mesh.get_point_cloud()
    zs = [float(cloud.get_position(i)[2]) for i in range(cloud.get_point_count())]
    return min(zs), max(zs)


def stats(mirror):
    mesh = mirror.get_module().get_geometry(False)
    z0, z1 = zrange(mesh)
    return (mesh.get_vertex_count(), mesh.get_polygon_count(),
            round(z0, 4), round(z1, 4))


def mk(name, cls):
    return ix.cmds.CreateObject(name, cls, "Global", "project:/")


bc = box_class()
print("classe de cube : %s" % bc)
if bc is None:
    fails.append("pas de classe cube")
else:
    cube = mk("cube", bc)
    ix.cmds.SetValues([str(cube) + ".translate"], ["0", "0", "0.5"])
    mirror = mk("miroir", CLASS)
    ix.cmds.SetValues([str(mirror) + ".geometry"], [str(cube)])

    ga = mirror.get_attribute("geometry")
    print("attribut geometry : %d valeur(s), objet=%s"
          % (ga.get_value_count(), ga.get_object()))
    if ga.get_object() is None:
        ga.set_object(cube)
        print("repli set_object : objet=%s" % ga.get_object())

    n_cube = cube.get_module().get_geometry(False).get_vertex_count()
    NV = n_cube; check("cube : polybox 3x3x3", n_cube, 56)

    v, f, z0, z1 = stats(mirror)
    check("brut : sommets", v, 2 * NV)
    check("brut : faces", f, 108)
    check("brut : z min (reflet)", z0, -1.0)
    check("brut : z max (source)", z1, 1.0)

    ix.cmds.SetValues([str(mirror) + ".weld"], ["1"])
    v, f, z0, z1 = stats(mirror)
    check("weld : sommets (-16 du plan z=0)", v, 2 * NV - 16)
    check("weld : faces", f, 108)

    # Cube centre sur le plan : le clamp garde la moitie haute, le miroir la
    # complete -> meme boite [-0.5, 0.5], 4 faces laterales + dessus par moitie.
    ix.cmds.SetValues([str(cube) + ".translate"], ["0", "0", "0"])
    ix.cmds.SetValues([str(mirror) + ".weld", str(mirror) + ".clamp"], ["0", "1"])
    v, f, z0, z1 = stats(mirror)
    check("clamp : z min", z0, -0.5)
    check("clamp : z max", z1, 0.5)
    check("clamp : faces (33 par moitie)", f, 66)
    ix.cmds.SetValues([str(mirror) + ".weld"], ["1"])
    v, f, z0, z1 = stats(mirror)
    check("clamp+weld : sommets", v, 68)

    # Offset : ecart de 2*offset entre les moities.
    ix.cmds.SetValues([str(mirror) + ".offset"], ["0.1"])
    ix.cmds.SetValues([str(mirror) + ".weld"], ["0"])
    v, f, z0, z1 = stats(mirror)
    check("offset 0.1 : z min", z0, -0.7)

print("=" * 64)
print("RESULTAT : %s" % ("OK" if not fails else "ECHEC " + ", ".join(fails)))
