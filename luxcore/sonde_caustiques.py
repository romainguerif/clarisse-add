"""Sonde LuxCore : caustiques PhotonGI sur GPU, hors de Clarisse.

Usage (un mode par processus, pour mesurer les demarrages a froid / a chaud) :
    python sonde_caustiques.py pgi      # PATHOCL + PhotonGI caustiques + tests d'edition
    python sonde_caustiques.py nopgi    # meme scene, sans PhotonGI, + tests d'edition
    python sonde_caustiques.py passes   # sol shadowcatcher + anneau holdout, sorties ALPHA/RGBA/DIRECT_SHADOW_MASK
    python sonde_caustiques.py masque   # memes sorties, materiaux normaux
    python sonde_caustiques.py devices  # liste les devices et quitte

Tout est construit par proprietes LuxCore + Scene.DefineMesh (pas de .lxs/.scn).
Les images vont dans luxcore/out/, les journaux dans luxcore/out/<mode>.log,
les chiffres dans luxcore/out/<mode>.json.

Noms de proprietes verifies dans le source LuxCore (branche master) :
  src/slg/engines/oclrenderengine.cpp       opencl.*, cuda.optix.devices.select
  src/slg/engines/caches/photongi/pgicproperties.cpp   path.photongi.*
  src/slg/scene/parsematerials.cpp          glass / mirror, holdout.enable, shadowcatcher.enable
  src/slg/scene/parselights.cpp             point : position, color, gain, power
  src/slg/film/filmparse.cpp                film.outputs.*, film.imagepipelines.*, INTEL_OIDN, OPTIX_DENOISER
"""
import json
import math
import os
import sys
import time

import pyluxcore

ICI = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("SONDE_OUT") or os.path.join(ICI, "out")
os.makedirs(OUT, exist_ok=True)

LARGEUR, HAUTEUR = 640, 360
DUREE_RENDU = float(os.environ.get("SONDE_DUREE", "30"))   # secondes, <= 60
# reglages PhotonGI caustiques (surchargeables pour les essais)
PGI_MAXSIZE = os.environ.get("PGI_MAXSIZE", "100000")
PGI_RAYON = os.environ.get("PGI_RAYON", "0.04")
PGI_UPDATESPP = os.environ.get("PGI_UPDATESPP", "8")
SAMPLER = os.environ.get("SONDE_SAMPLER", "SOBOL")

T0 = time.perf_counter()
LOG = []


def horloge():
    return time.perf_counter() - T0


def log_handler(msg):
    LOG.append("%9.3f %s" % (horloge(), msg))


def say(*a):
    s = " ".join(str(x) for x in a)
    print("%8.3f  %s" % (horloge(), s), flush=True)
    LOG.append("%9.3f ### %s" % (horloge(), s))


# ---------------------------------------------------------------------------
# Geometrie generee
# ---------------------------------------------------------------------------

def sphere(rayon, nlat=64, nlon=128):
    pts, nrm, tris = [], [], []
    for i in range(nlat + 1):
        th = math.pi * i / nlat
        for j in range(nlon):
            ph = 2.0 * math.pi * j / nlon
            n = (math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph), math.cos(th))
            nrm.append(n)
            pts.append((rayon * n[0], rayon * n[1], rayon * n[2]))
    for i in range(nlat):
        for j in range(nlon):
            a = i * nlon + j
            b = i * nlon + (j + 1) % nlon
            c = (i + 1) * nlon + j
            d = (i + 1) * nlon + (j + 1) % nlon
            if i != 0:
                tris.append((a, c, b))
            if i != nlat - 1:
                tris.append((b, c, d))
    return pts, tris, nrm


def anneau(rayon, hauteur, nseg=192):
    """Cylindre ouvert (paroi seule) : miroir -> caustique en cardioide."""
    pts, nrm, tris = [], [], []
    for j in range(nseg):
        ph = 2.0 * math.pi * j / nseg
        c, s = math.cos(ph), math.sin(ph)
        pts += [(rayon * c, rayon * s, 0.0), (rayon * c, rayon * s, hauteur)]
        nrm += [(c, s, 0.0), (c, s, 0.0)]
    for j in range(nseg):
        a, b = 2 * j, 2 * j + 1
        c, d = 2 * ((j + 1) % nseg), 2 * ((j + 1) % nseg) + 1
        tris += [(a, c, b), (b, c, d)]
    return pts, tris, nrm


def plan(demi):
    pts = [(-demi, -demi, 0.0), (demi, -demi, 0.0), (demi, demi, 0.0), (-demi, demi, 0.0)]
    return pts, [(0, 1, 2), (0, 2, 3)], [(0.0, 0.0, 1.0)] * 4


def translation(x, y, z):
    # LuxCore : matrice 4x4 en colonnes (translation dans les 3 derniers termes utiles)
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]


def mat_str(m):
    return " ".join("%g" % v for v in m)


# ---------------------------------------------------------------------------
# Scene
# ---------------------------------------------------------------------------

POS_LUMIERE = (-2.5, -0.3, 2.5)
POS_VERRE = (0.0, 0.0, 0.5)
POS_ANNEAU = (1.7, 0.9, 0.0)


def lumiere_props(pos):
    p = pyluxcore.Properties()
    p.SetFromString("""
        scene.lights.pl.type = point
        scene.lights.pl.position = %g %g %g
        scene.lights.pl.color = 1 1 1
        scene.lights.pl.gain = 100 100 100
    """ % pos)
    return p


def construit_scene(variante="normal"):
    scene = pyluxcore.Scene()
    p = pyluxcore.Properties()
    p.SetFromString("""
        scene.camera.type = perspective
        scene.camera.lookat.orig = 0.6 -5.2 3.0
        scene.camera.lookat.target = 0.7 0.4 0.2
        scene.camera.up = 0 0 1
        scene.camera.fieldofview = 42

        scene.materials.sol.type = matte
        scene.materials.sol.kd = 0.7 0.7 0.7

        scene.materials.verre.type = glass
        scene.materials.verre.kr = 1 1 1
        scene.materials.verre.kt = 1 1 1
        scene.materials.verre.interiorior = 1.5
        scene.materials.verre.exteriorior = 1.0

        scene.materials.miroir.type = mirror
        scene.materials.miroir.kr = 0.9 0.9 0.9
    """)
    if variante == "passes":
        # sol = attrape-ombres, anneau = holdout (trou dans l'alpha)
        p.SetFromString("""
            scene.materials.sol.shadowcatcher.enable = 1
            scene.materials.miroir.holdout.enable = 1
        """)
    scene.Parse(p)

    for nom, (pts, tris, nrm) in (("m_sol", plan(6.0)), ("m_verre", sphere(0.5)),
                                  ("m_anneau", anneau(0.8, 0.3))):
        scene.DefineMesh(nom, pts, tris, nrm, None, None, None)

    o = pyluxcore.Properties()
    o.SetFromString("""
        scene.objects.sol.shape = m_sol
        scene.objects.sol.material = sol
        scene.objects.verre.shape = m_verre
        scene.objects.verre.material = verre
        scene.objects.verre.transformation = %s
        scene.objects.anneau.shape = m_anneau
        scene.objects.anneau.material = miroir
        scene.objects.anneau.transformation = %s
    """ % (mat_str(translation(*POS_VERRE)), mat_str(translation(*POS_ANNEAU))))
    scene.Parse(o)
    scene.Parse(lumiere_props(POS_LUMIERE))
    return scene


def config_props(avec_pgi, variante="normal"):
    c = pyluxcore.Properties()
    c.SetFromString("""
        renderengine.type = PATHOCL
        sampler.type = %s

        # GPU seulement : devices = [OpenCL 3090, CUDA 3090] -> on ne prend que le CUDA,
        # OptiX force sur ce device CUDA, aucun thread CPU natif.
        opencl.cpu.use = 0
        opencl.gpu.use = 1
        opencl.devices.select = 01
        cuda.optix.devices.select = 1
        opencl.native.threads.count = 0

        path.pathdepth.total = 12
        path.pathdepth.diffuse = 4
        path.pathdepth.glossy = 4
        path.pathdepth.specular = 12

        film.width = %d
        film.height = %d
        film.filter.type = BLACKMANHARRIS
        film.filter.width = 1.5

        film.imagepipelines.0.0.type = TONEMAP_LINEAR
        film.imagepipelines.0.0.scale = 1.0
        film.imagepipelines.0.1.type = GAMMA_CORRECTION
        film.imagepipelines.0.1.value = 2.2

        film.imagepipelines.1.0.type = INTEL_OIDN
        film.imagepipelines.1.1.type = TONEMAP_LINEAR
        film.imagepipelines.1.1.scale = 1.0
        film.imagepipelines.1.2.type = GAMMA_CORRECTION
        film.imagepipelines.1.2.value = 2.2

        film.imagepipelines.2.0.type = OPTIX_DENOISER
        film.imagepipelines.2.1.type = TONEMAP_LINEAR
        film.imagepipelines.2.1.scale = 1.0
        film.imagepipelines.2.2.type = GAMMA_CORRECTION
        film.imagepipelines.2.2.value = 2.2

        film.outputs.0.type = RGB_IMAGEPIPELINE
        film.outputs.0.index = 0
        film.outputs.0.filename = ignore0.png
        film.outputs.1.type = RGB_IMAGEPIPELINE
        film.outputs.1.index = 1
        film.outputs.1.filename = ignore1.png
        film.outputs.2.type = RGB_IMAGEPIPELINE
        film.outputs.2.index = 2
        film.outputs.2.filename = ignore2.png
    """ % (SAMPLER, LARGEUR, HAUTEUR))
    if variante in ("passes", "masque"):
        c.SetFromString("""
            film.outputs.3.type = ALPHA
            film.outputs.3.filename = ignore3.png
            film.outputs.4.type = RGBA_IMAGEPIPELINE
            film.outputs.4.index = 0
            film.outputs.4.filename = ignore4.png
            film.outputs.5.type = DIRECT_SHADOW_MASK
            film.outputs.5.filename = ignore5.png
        """)
    if avec_pgi:
        c.SetFromString("""
            path.photongi.sampler.type = METROPOLIS
            path.photongi.photon.maxcount = 20000000
            path.photongi.photon.maxdepth = 8
            path.photongi.indirect.enabled = 0
            path.photongi.caustic.enabled = 1
            path.photongi.caustic.maxsize = %s
            path.photongi.caustic.lookup.radius = %s
            path.photongi.caustic.updatespp = %s
            path.photongi.caustic.updatespp.radiusreduction = 0.96
            path.photongi.caustic.updatespp.minradius = 0.003
        """ % (PGI_MAXSIZE, PGI_RAYON, PGI_UPDATESPP))
    return c


# ---------------------------------------------------------------------------
# Outils de session
# ---------------------------------------------------------------------------

def stats(session):
    session.UpdateStats()
    s = session.GetStats()
    return {
        "time": s.Get("stats.renderengine.time").GetFloat(),
        "pass": s.Get("stats.renderengine.pass").GetInt(),
        "samplesec": s.Get("stats.renderengine.total.samplesec").GetFloat(),
    }


def devices_stats(session, filtre="devices"):
    session.UpdateStats()
    s = session.GetStats()
    out = {}
    for k in s.GetAllNames():
        if filtre in k:
            out[k] = s.Get(k).GetValuesString()
    return out


def serie_brute(session, duree, pas=0.05):
    """(t, spp, samplesec) bruts, pour voir quand le film repart apres une edition."""
    t = time.perf_counter()
    out = []
    while time.perf_counter() - t < duree:
        st = stats(session)
        out.append((round(time.perf_counter() - t, 3), st["pass"], round(st["samplesec"])))
        time.sleep(pas)
    return out


def sauve(session, nom, index=0, typ=None):
    film = session.GetFilm()
    t = time.perf_counter()
    typ = typ or pyluxcore.FilmOutputType.RGB_IMAGEPIPELINE
    p = pyluxcore.Properties()
    if typ in (pyluxcore.FilmOutputType.RGB_IMAGEPIPELINE, pyluxcore.FilmOutputType.RGBA_IMAGEPIPELINE):
        p.Set(pyluxcore.Property("index", [index]))
    chemin = os.path.join(OUT, nom)
    film.SaveOutput(chemin, typ, p)
    dt = time.perf_counter() - t
    say("image ecrite", chemin, "(%.3f s)" % dt)
    return chemin, dt


def attend_passes(session, seuils, tmax):
    """Temps (depuis l'appel) pour atteindre chaque seuil de passes (spp)."""
    t = time.perf_counter()
    res = {}
    restants = sorted(seuils)
    while restants and time.perf_counter() - t < tmax:
        st = stats(session)
        while restants and st["pass"] >= restants[0]:
            res[restants.pop(0)] = time.perf_counter() - t
        time.sleep(0.005)
    return res


def rend_pendant(session, duree, etiquette):
    t = time.perf_counter()
    serie = []
    while time.perf_counter() - t < duree:
        time.sleep(1.0)
        st = stats(session)
        serie.append(st)
        say("[%s] t=%.1f spp=%d %.1f Msamples/s" % (etiquette, st["time"], st["pass"], st["samplesec"] / 1e6))
    return serie


def lignes_log(motif, depuis=0.0):
    return [l for l in LOG if motif in l and float(l.split()[0]) >= depuis]


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def mode_devices():
    d = pyluxcore.GetOpenCLDeviceDescs()
    for k in sorted(d.GetAllNames()):
        print(k, "=", d.Get(k).GetValuesString())


def demarre(avec_pgi, variante="normal"):
    res = {}
    t = time.perf_counter()
    scene = construit_scene(variante)
    res["scene_construction_s"] = time.perf_counter() - t

    cfg = pyluxcore.RenderConfig(config_props(avec_pgi, variante), scene)
    res["kernels_en_cache_avant_start"] = bool(cfg.HasCachedKernels())
    say("HasCachedKernels avant Start :", res["kernels_en_cache_avant_start"])

    t = time.perf_counter()
    session = pyluxcore.RenderSession(cfg)
    res["rendersession_ctor_s"] = time.perf_counter() - t
    t = time.perf_counter()
    session.Start()
    res["start_s"] = time.perf_counter() - t
    say("Start() a dure %.3f s" % res["start_s"])
    premiers = attend_passes(session, [1, 16], 120)
    res["apres_start_vers_1spp_s"] = premiers.get(1)
    res["apres_start_vers_16spp_s"] = premiers.get(16)
    say("apres Start : 1 spp en %s s, 16 spp en %s s" % (premiers.get(1), premiers.get(16)))
    res["devices"] = devices_stats(session)
    for k, v in sorted(res["devices"].items()):
        say("  ", k, "=", v)
    return scene, cfg, session, res


def edition(session, scene, nom, action, prefixe, res):
    """Une edition IPR : mesure EndSceneEdit, le temps jusqu'aux premieres passes,
    et les lignes de journal PhotonGI qui suivent."""
    say("--- edition :", nom)
    debut_log = horloge()
    t0 = time.perf_counter()
    session.BeginSceneEdit()
    t1 = time.perf_counter()
    action(scene)
    session.EndSceneEdit()
    t2 = time.perf_counter()
    r = {
        "begin_s": t1 - t0,
        "end_scene_edit_s": t2 - t1,
    }
    say("BeginSceneEdit %.3f s, EndSceneEdit %.3f s" % (r["begin_s"], r["end_scene_edit_s"]))
    # serie brute (t, spp, samples/s) puis images a ~1 s et ~5 s
    r["serie_0_1s"] = serie_brute(session, 1.0 - (time.perf_counter() - t2))
    r["spp_a_1s"] = stats(session)["pass"]
    r["img_1s"] = sauve(session, "%s_%s_1s.png" % (prefixe, nom))[0]
    r["serie_1_5s"] = serie_brute(session, 5.0 - (time.perf_counter() - t2), 0.25)
    say("serie 0-1 s :", r["serie_0_1s"][:6], "...", r["serie_0_1s"][-2:])
    say("serie 1-5 s :", r["serie_1_5s"][::4])
    st = stats(session)
    r["spp_a_5s"] = st["pass"]
    r["samplesec_a_5s"] = st["samplesec"]
    r["img_5s"] = sauve(session, "%s_%s_5s.png" % (prefixe, nom))[0]
    r["log_photongi"] = lignes_log("PhotonGI", debut_log)
    r["log_edit"] = lignes_log("Edit actions", debut_log) + lignes_log("ecompil", debut_log)
    res.setdefault("editions", {})[nom] = r


def deplace_lumiere(scene):
    scene.Parse(lumiere_props((-1.8, -1.9, 2.5)))


def deplace_verre(scene):
    scene.UpdateObjectTransformation("verre", translation(-0.7, 0.4, 0.5))


def mode_rendu(avec_pgi):
    prefixe = "pgi" if avec_pgi else "nopgi"
    scene, cfg, session, res = demarre(avec_pgi)
    res["mode"] = prefixe
    res["duree_rendu_s"] = DUREE_RENDU
    res["spp_img_debut"] = stats(session)["pass"]
    res["img_debut"] = sauve(session, "%s_debut_16spp.png" % prefixe)[0]
    serie = rend_pendant(session, DUREE_RENDU, prefixe)
    res["serie"] = serie
    res["stats_completes"] = devices_stats(session, "stats.")
    res["spp_final"] = serie[-1]["pass"]
    res["samplesec_final"] = serie[-1]["samplesec"]
    res["img_brute"], _ = sauve(session, "%s_brut.png" % prefixe, 0)
    res["img_oidn"], res["oidn_s"] = sauve(session, "%s_oidn.png" % prefixe, 1)
    try:
        res["img_optix"], res["optix_denoiser_s"] = sauve(session, "%s_optixdenoise.png" % prefixe, 2)
    except Exception as e:  # noqa
        res["optix_denoiser_erreur"] = str(e)
        say("OPTIX_DENOISER a echoue :", e)

    edition(session, scene, "lumiere", deplace_lumiere, prefixe, res)
    edition(session, scene, "verre", deplace_verre, prefixe, res)

    t = time.perf_counter()
    session.Stop()
    res["stop_s"] = time.perf_counter() - t

    # Contournement : la scene editee (lumiere + verre deplaces) est rendue par
    # une NOUVELLE session sur la meme config -> le cache PhotonGI est retrace.
    say("--- redemarrage de session (scene editee)")
    r = {}
    debut_log = horloge()
    t = time.perf_counter()
    if os.environ.get("SONDE_MEME_CONFIG") == "1":
        cfg2 = cfg            # reutilise la RenderConfig (marche aussi)
    else:
        cfg2 = pyluxcore.RenderConfig(config_props(avec_pgi), scene)
    session = pyluxcore.RenderSession(cfg2)
    session.Start()
    r["ctor_plus_start_s"] = time.perf_counter() - t
    premiers = attend_passes(session, [1, 16], 60)
    r["vers_1spp_apres_start_s"] = premiers.get(1)
    r["vers_16spp_apres_start_s"] = premiers.get(16)
    say("redemarrage : ctor+Start %.3f s, puis 1 spp en %s s, 16 spp en %s s"
        % (r["ctor_plus_start_s"], premiers.get(1), premiers.get(16)))
    time.sleep(max(0.0, 1.0 - (time.perf_counter() - t)))
    r["img_1s"] = sauve(session, "%s_redemarrage_1s.png" % prefixe)[0]
    time.sleep(max(0.0, 5.0 - (time.perf_counter() - t)))
    st = stats(session)
    r["spp_a_5s"], r["samplesec_a_5s"] = st["pass"], st["samplesec"]
    r["img_5s"] = sauve(session, "%s_redemarrage_5s.png" % prefixe)[0]
    r["img_5s_oidn"] = sauve(session, "%s_redemarrage_5s_oidn.png" % prefixe, 1)[0]
    for sec in (10, 20):
        time.sleep(max(0.0, sec - (time.perf_counter() - t)))
        r["spp_a_%ds" % sec] = stats(session)["pass"]
        r["img_%ds" % sec] = sauve(session, "%s_redemarrage_%ds.png" % (prefixe, sec))[0]
    r["log_photongi"] = lignes_log("PhotonGI", debut_log)
    res["redemarrage"] = r
    session.Stop()

    res["log_photongi_tout"] = lignes_log("PhotonGI")
    return res


def stats_canal(session, typ, ncomp):
    """min / max / moyenne / part de pixels < 0.5 d'un canal float du film."""
    from array import array
    buf = array("f", [0.0] * (LARGEUR * HAUTEUR * ncomp))
    session.GetFilm().GetOutputFloat(typ, buf)
    vals = buf[ncomp - 1::ncomp]          # dernier canal (alpha pour RGBA)
    n = len(vals)
    return {"min": min(vals), "max": max(vals), "moyenne": sum(vals) / n,
            "part_sous_0.5": sum(1 for v in vals if v < 0.5) / n}


def mode_passes(variante):
    """variante 'passes' : sol shadowcatcher + anneau holdout.
    variante 'masque' : materiaux normaux (pour voir DIRECT_SHADOW_MASK sans attrape-ombres)."""
    p = variante
    scene, cfg, session, res = demarre(True, variante)
    res["mode"] = variante
    serie = rend_pendant(session, 15, variante)
    res["spp_final"] = serie[-1]["pass"]
    F = pyluxcore.FilmOutputType
    imgs = {}
    sorties = [(p + "_rgb.png", F.RGB_IMAGEPIPELINE, 0),
               (p + "_rgba.png", F.RGBA_IMAGEPIPELINE, 0),
               (p + "_alpha.png", F.ALPHA, 0),
               (p + "_direct_shadow_mask.png", F.DIRECT_SHADOW_MASK, 0),
               (p + "_rgba.exr", F.RGBA, 0),
               (p + "_alpha.exr", F.ALPHA, 0),
               (p + "_direct_shadow_mask.exr", F.DIRECT_SHADOW_MASK, 0)]
    for nom, typ, idx in sorties:
        try:
            imgs[nom] = sauve(session, nom, idx, typ)[0]
        except Exception as e:  # noqa
            imgs[nom] = "ERREUR: %s" % e
            say(nom, "ERREUR", e)
    res["images"] = imgs
    res["valeurs"] = {}
    for nom, typ, nc in (("ALPHA", F.ALPHA, 1), ("DIRECT_SHADOW_MASK", F.DIRECT_SHADOW_MASK, 1),
                         ("RGBA (canal A)", F.RGBA, 4)):
        try:
            res["valeurs"][nom] = stats_canal(session, typ, nc)
        except Exception as e:  # noqa
            res["valeurs"][nom] = "ERREUR: %s" % e
        say("valeurs", nom, res["valeurs"][nom])
    session.Stop()
    return res


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "pgi"
    pyluxcore.Init(log_handler)
    say("pyluxcore", pyluxcore.Version(), "mode", mode)
    res = {}
    try:
        if mode == "devices":
            mode_devices()
            return
        if mode == "pgi":
            res = mode_rendu(True)
        elif mode == "nopgi":
            res = mode_rendu(False)
        elif mode in ("passes", "masque"):
            res = mode_passes(mode)
        else:
            raise SystemExit("mode inconnu : " + mode)
    except Exception as e:
        res["exception"] = repr(e)
        say("EXCEPTION", repr(e))
        raise
    finally:
        with open(os.path.join(OUT, mode + ".log"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))
        if res:
            with open(os.path.join(OUT, mode + ".json"), "w", encoding="utf-8") as f:
                json.dump(res, f, indent=1, default=str)
        say("fin")


if __name__ == "__main__":
    main()
