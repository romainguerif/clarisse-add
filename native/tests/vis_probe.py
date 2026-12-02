# -*- coding: utf-8 -*-
"""Visibilites par objet dans LuxCore 2.11.2 : sonde pyluxcore directe (Python 3.13).

    python tests/vis_probe.py [PATHOCL|PATHCPU|RTPATHOCL] [spp]

Scene (Z haut) : sol blanc mat, SPHERE rouge mate (l'objet teste), MIROIR
vertical derriere elle, MUR blanc mat a sa droite (rebond rouge = GI), soleil
qui fait tomber l'ombre de la sphere sur le sol. Pour chaque variante, on
compare a deux temoins : `ref` (sphere normale) et `absent` (sphere retiree),
region par region, regions tirees de l'AOV OBJECT_ID du temoin :
  direct   pixels ou la camera voit la sphere
  reflet   pixels du miroir ou ref et absent different (la sphere dans le miroir)
  ombre    pixels du sol plus sombres dans ref que dans absent
  gi       pixels du mur ; on compare le rapport rouge/vert (rebond rouge)
Mesure par region : effet = |V - absent| / |ref - absent| (moyenne sur la region)
  1 = comme ref (le drapeau ne fait rien), 0 = comme si la sphere n'existait pas.
Sorties : native/build/vis_out/<moteur>_<variante>.png et vis_<moteur>.json.
"""
import json
import os
import subprocess
import sys
import time

CACHE = os.path.join(os.environ["LOCALAPPDATA"], "ClarisseAdd", "luxcore_kernel_cache")
os.environ["TMP"] = os.environ["TEMP"] = CACHE
import numpy as np        # noqa: E402
import pyluxcore          # noqa: E402

ENGINE = sys.argv[1] if len(sys.argv) > 1 else "PATHOCL"
SPP = int(sys.argv[2]) if len(sys.argv) > 2 else 64
W, H = 320, 180
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "build", "vis_out")
os.makedirs(OUT, exist_ok=True)
MAGICK = r"C:\Program Files\ImageMagick-7.1.1-Q16-HDRI\magick.exe"

# Variantes : proprietes ajoutees au materiau / a l'objet de la sphere.
VARIANTS = {
    "ref": {},
    "absent": None,
    "indirect_specular_0": {"mat": {"visibility.indirect.specular.enable": [0]}},
    "indirect_glossy_0": {"mat": {"visibility.indirect.glossy.enable": [0]}},
    "indirect_diffuse_0": {"mat": {"visibility.indirect.diffuse.enable": [0]}},
    "indirect_tous_0": {"mat": {"visibility.indirect.specular.enable": [0],
                                "visibility.indirect.glossy.enable": [0],
                                "visibility.indirect.diffuse.enable": [0]}},
    "camerainvisible": {"obj": {"camerainvisible": [1]}},
    "shadow_transparent": {"mat": {"transparency.shadow": [1.0, 1.0, 1.0]}},
    "shadow_transparent_override": {"mat": {"transparency.shadow": [1.0, 1.0, 1.0],
                                            "transparency.shadowoverride": [1]}},
}


def quad(c, u, v):
    c, u, v = (np.array(x, np.float32) for x in (c, u, v))
    p = np.array([c - u - v, c + u - v, c + u + v, c - u + v], np.float32)
    return p, np.array([[0, 1, 2], [0, 2, 3]], np.uint32)


def sphere(c, r, nu=48, nv=24):
    th = np.linspace(0, np.pi, nv + 1)
    ph = np.linspace(0, 2 * np.pi, nu + 1)
    T, P = np.meshgrid(th, ph, indexing="ij")
    pts = np.stack([np.sin(T) * np.cos(P), np.sin(T) * np.sin(P), np.cos(T)], -1).reshape(-1, 3) * r + c
    tris = []
    for i in range(nv):
        for j in range(nu):
            a, b = i * (nu + 1) + j, i * (nu + 1) + j + 1
            c2, d = a + nu + 1, b + nu + 1
            tris += [[a, c2, b], [b, c2, d]]
    return pts.astype(np.float32), np.array(tris, np.uint32)


def build(variant):
    scene = pyluxcore.Scene()
    props = {
        "scene.camera.lookat.orig": [5.0, -7.0, 3.0], "scene.camera.lookat.target": [-0.8, 1.5, 1.0],
        "scene.camera.fieldofview": [45.0],
        "scene.lights.sun.type": "sun", "scene.lights.sun.dir": [-0.45, -0.25, 0.85],
        "scene.lights.sun.gain": [0.0002, 0.0002, 0.0002],
        "scene.lights.sky.type": "constantinfinite", "scene.lights.sky.gain": [0.02, 0.02, 0.02],
        "scene.materials.white.type": "matte", "scene.materials.white.kd": [0.75, 0.75, 0.75],
        "scene.materials.mirror.type": "mirror", "scene.materials.mirror.kr": [0.95, 0.95, 0.95],
        "scene.materials.red.type": "matte", "scene.materials.red.kd": [0.8, 0.08, 0.08],
    }
    if variant:
        for k, v in variant.get("mat", {}).items():
            props["scene.materials.red." + k] = v
    geo = {"floor": quad([0, 0, 0], [10, 0, 0], [0, 10, 0]),
           "mirror": quad([-1.0, 3.2, 2], [4.5, 0, 0], [0, 0, 2]),
           "wall": quad([-2.4, 0, 1.5], [0, 2.5, 0], [0, 0, 1.5])}
    mats = {"floor": "white", "mirror": "mirror", "wall": "white", "sphere": "red"}
    ids = {"floor": 1, "mirror": 3, "wall": 4, "sphere": 2}
    if variant is not None:
        geo["sphere"] = sphere([0.0, 0.0, 1.0], 1.0)
    p = pyluxcore.Properties()
    for k, v in props.items():
        p.Set(pyluxcore.Property(k, v))
    scene.Parse(p)
    for name, (pts, tri) in geo.items():
        scene.DefineMeshExt("m_" + name, pts, tri, None, None, None, None)
        q = pyluxcore.Properties()
        q.Set(pyluxcore.Property("scene.objects.%s.shape" % name, "m_" + name))
        q.Set(pyluxcore.Property("scene.objects.%s.material" % name, mats[name]))
        q.Set(pyluxcore.Property("scene.objects.%s.id" % name, [ids[name]]))
        if name == "sphere" and variant:
            for k, v in variant.get("obj", {}).items():
                q.Set(pyluxcore.Property("scene.objects.sphere." + k, v))
        scene.Parse(q)
    return scene


def render(scene):
    cfg = pyluxcore.Properties()
    settings = [("renderengine.type", ENGINE), ("film.width", [W]), ("film.height", [H]),
                ("batch.haltspp", [SPP]), ("path.pathdepth.total", [8]), ("path.pathdepth.diffuse", [4]),
                ("path.pathdepth.glossy", [4]), ("path.pathdepth.specular", [8]),
                ("film.imagepipelines.0.0.type", "TONEMAP_LINEAR"), ("film.imagepipelines.0.0.scale", [1.0]),
                ("film.outputs.0.type", "RGB_IMAGEPIPELINE"), ("film.outputs.0.index", [0]),
                ("film.outputs.0.filename", "x.exr"),
                ("film.outputs.1.type", "OBJECT_ID"), ("film.outputs.1.filename", "id.png")]
    if ENGINE == "PATHCPU":
        settings += [("sampler.type", "SOBOL")]
    elif ENGINE == "RTPATHOCL":
        settings += [("sampler.type", "TILEPATHSAMPLER"), ("opencl.cpu.use", [0]), ("opencl.gpu.use", [1]),
                     ("opencl.native.threads.count", [0]), ("opencl.devices.select", "01"),
                     ("cuda.optix.devices.select", "1")]
    else:
        settings += [("sampler.type", "SOBOL"), ("opencl.cpu.use", [0]), ("opencl.gpu.use", [1]),
                     ("opencl.native.threads.count", [0]), ("opencl.devices.select", "01"),
                     ("cuda.optix.devices.select", "1")]
    for k, v in settings:
        cfg.Set(pyluxcore.Property(k, v))
    session = pyluxcore.RenderSession(pyluxcore.RenderConfig(cfg, scene))
    session.Start()
    t = time.time()
    while True:
        time.sleep(0.1)
        session.UpdateStats()
        st = session.GetStats()
        if session.HasDone() or st.Get("stats.renderengine.pass").GetInt() >= SPP or time.time() - t > 240:
            break
    film = session.GetFilm()
    rgb = np.zeros(W * H * 3, np.float32)
    film.GetOutputFloat(pyluxcore.FilmOutputType.RGB_IMAGEPIPELINE, rgb, 0)
    oid = np.zeros(W * H, np.uint32)
    film.GetOutputUInt(pyluxcore.FilmOutputType.OBJECT_ID, oid)
    spp = st.Get("stats.renderengine.pass").GetInt()
    session.Stop()
    # LuxCore : premiere ligne = bas de l'image
    return rgb.reshape(H, W, 3)[::-1].copy(), oid.reshape(H, W)[::-1].copy(), spp


def save_png(img, name):
    v = np.clip(img / (1.0 + img), 0, 1) ** (1 / 2.2)   # Reinhard + gamma, pour regarder
    ppm = os.path.join(OUT, name + ".ppm")
    with open(ppm, "wb") as f:
        f.write(b"P6 %d %d 255\n" % (W, H))
        f.write((v * 255 + 0.5).astype(np.uint8).tobytes())
    subprocess.run([MAGICK, ppm, os.path.join(OUT, name + ".png")], capture_output=True)
    os.remove(ppm)


pyluxcore.Init(lambda m: None)
images = {}
for name, var in VARIANTS.items():
    try:
        images[name] = render(build(var))
        save_png(images[name][0], "%s_%s" % (ENGINE, name))
        print("rendu %s %s (%d spp)" % (ENGINE, name, images[name][2]), flush=True)
    except Exception as e:  # noqa
        print("ECHEC %s %s : %s" % (ENGINE, name, e), flush=True)

ref, ref_id, _ = images["ref"]
absent = images["absent"][0]
lum = lambda a: a.mean(axis=2)  # noqa: E731
d_ref = np.abs(lum(ref) - lum(absent))
regions = {
    "direct": ref_id == 2,
    "reflet": (ref_id == 3) & (d_ref > 0.05 * lum(ref).max()),
    "ombre": (ref_id == 1) & (lum(ref) < 0.7 * lum(absent)),
    "gi": ref_id == 4,
}
res = {"engine": ENGINE, "spp": SPP, "pixels": {k: int(v.sum()) for k, v in regions.items()}, "effet": {}}
for name, (img, _, spp) in images.items():
    if name in ("absent",):
        continue
    e = {}
    for r, m in regions.items():
        if not m.any():
            e[r] = None
            continue
        if r == "gi":
            ratio = lambda a: (a[..., 0][m].mean() / max(a[..., 1][m].mean(), 1e-6))  # noqa: E731
            den = ratio(ref) - ratio(absent)
            e[r] = round(float((ratio(img) - ratio(absent)) / den), 2) if abs(den) > 1e-4 else None
        else:
            den = np.abs(lum(ref) - lum(absent))[m].mean()
            e[r] = round(float(np.abs(lum(img) - lum(absent))[m].mean() / den), 2) if den > 1e-6 else None
    res["effet"][name] = e
print(json.dumps(res, indent=1))
json.dump(res, open(os.path.join(OUT, "vis_%s.json" % ENGINE), "w"), indent=1)
