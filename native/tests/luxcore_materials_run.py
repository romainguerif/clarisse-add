# -*- coding: utf-8 -*-
"""Lance le banc cnode des nodes LuxCore et resume ce qu'il prouve.

    <python> native/tests/luxcore_materials_run.py

Sorties dans native/build/luxcore_materials_out/ : journal cnode, export JSON
du graphe de test, rendu natif (exr, puis png pour le regarder).
cnode est tue par son PID s'il depasse le delai, jamais par son nom.
"""
from __future__ import print_function

import os
import re
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.dirname(HERE)
REPO = os.path.dirname(NATIVE)
CLARISSE = r"C:\Program Files\Isotropix\Clarisse 5.0 SP14\Clarisse"
MAGICK = r"C:\Program Files\ImageMagick-7.1.1-Q16-HDRI\magick.exe"
ICONVERT = os.path.join(CLARISSE, "iconvert.exe")
PY313 = r"C:\Users\Anon\AppData\Local\Programs\Python\Python313\python.exe"
OUT = os.path.join(NATIVE, "build", "luxcore_materials_out")


def magick(*args):
    return subprocess.run([MAGICK] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT).stdout.decode("mbcs", "replace").strip()


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    for stale in ("renders.json", "defaults.json"):     # jamais les sorties d'un passage precedent
        if os.path.exists(os.path.join(OUT, stale)):
            os.remove(os.path.join(OUT, stale))
    # Image de test de l'imagemap : degrade rouge -> bleu, horizontal.
    image = os.path.join(OUT, "degrade.png")
    if not os.path.isfile(image):
        magick("-size", "256x256", "gradient:red-blue", "-rotate", "90", image)
    green = os.path.join(OUT, "vert.png")           # second fichier (revue M-3)
    if not os.path.isfile(green):
        magick("-size", "64x64", "xc:#00C000", green)

    env = dict(os.environ)
    env.update(LUXMAT_REPO=REPO, LUXMAT_OUT=OUT, LUXMAT_IMAGE=image if os.path.isfile(image) else "",
               LUXMAT_IMAGE2=green if os.path.isfile(green) else "")
    command = [os.path.join(CLARISSE, "cnode.exe"), os.path.join(HERE, "empty.project"),
               "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
               "-script", os.path.join(HERE, "luxcore_materials_check.py")]
    log_path = os.path.join(OUT, "cnode.log")
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(command, cwd=CLARISSE, env=env, stdout=log, stderr=subprocess.STDOUT)
        timer = threading.Timer(700, lambda: subprocess.call(["taskkill", "/F", "/PID", str(proc.pid)]))
        timer.start()
        proc.wait()
        timer.cancel()
    raw = open(log_path, "rb").read().decode("mbcs", "replace")
    # cnode horodate chaque ligne et coupe les longues : on recolle tout, puis
    # on redecoupe sur le marqueur.
    flat = re.sub(r"\d\d:\d\d:\d\d\s+\d+/\d+MB\s*", "", raw)
    flat = re.sub(r"\s*\n\s*", " ", flat)
    lines = ["LUXMAT|" + chunk.split("Script Done")[0].rstrip()
             for chunk in flat.split("LUXMAT|")[1:]]
    for l in lines:
        print(l)
    crashed = "EXCEPTION_ACCESS_VIOLATION" in flat or not any("VERDICT" in l for l in lines)
    if crashed:
        print("LUXMAT| ECHEC  cnode n'est pas alle au bout (code %s) -- voir %s" % (proc.returncode, log_path))

    exr = os.path.join(OUT, "verre.exr")
    if os.path.isfile(exr):
        tif = os.path.join(OUT, "verre.tif")
        png = os.path.join(OUT, "verre.png")
        # iconvert n'ecrase pas un fichier existant : sans ce menage, on
        # mesurerait le rendu du passage precedent.
        for old in (tif, png):
            if os.path.exists(old):
                os.remove(old)
        subprocess.run([ICONVERT, exr, tif], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        magick(tif, "-alpha", "off", "-colorspace", "sRGB", png)
        # Lisible = du contraste dans la sphere de verre (le damier du fond s'y
        # voit au centre, le bord est plus clair), et pas une image vide.
        whole = magick(png, "-format", "%[fx:mean] %[fx:standard_deviation]", "info:")
        ball = magick(png, "-crop", "60x60+130+60", "-format", "%[fx:mean] %[fx:standard_deviation]", "info:")
        print("LUXMAT| image entiere moyenne/ecart-type : %s ; centre de la sphere de verre : %s" % (whole, ball))
        print("LUXMAT| png : %s" % png)
        try:
            m, s = [float(x) for x in ball.split()]
            print("LUXMAT| %s  la sphere de verre montre du contraste (ecart-type %.3f > 0.03, moyenne %.3f)"
                  % ("ok    " if s > 0.03 and 0.02 < m < 0.98 else "ECHEC ", s, m))
        except ValueError:
            print("LUXMAT| ECHEC  mesure de l'image impossible")
    fails = crashed or any("ECHEC" in l for l in lines)

    # Chaque vignette : finie (pas de NaN/inf), non noire sauf exceptions
    # attendues, et magenta pour le fichier introuvable.
    import json
    listing = os.path.join(OUT, "renders.json")
    names = json.load(open(listing)) if os.path.isfile(listing) else []
    black_ok = {"def_m_null"}
    bad = []
    measured = {}
    for name in names:
        exr = os.path.join(OUT, name + ".exr")
        tif = os.path.join(OUT, name + ".tif")
        if os.path.exists(tif):
            os.remove(tif)
        subprocess.run([ICONVERT, exr, tif], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        stats = magick(tif, "-alpha", "off", "-format",
                       "%[fx:mean] %[fx:mean.r] %[fx:mean.g] %[fx:mean.b] %[fx:maxima]", "info:")
        alpha = magick(tif, "-alpha", "extract", "-format", "%[fx:mean]", "info:")
        os.remove(tif) if os.path.exists(tif) else None
        try:
            mean, r, g, bl, mx = [float(x) for x in stats.split()]
            measured[name] = dict(r=r, g=g, b=bl, a=float(alpha))
        except ValueError:
            bad.append("%s : illisible (%s)" % (name, stats[:80]))
            continue
        if any(v != v or v in (float("inf"), float("-inf")) for v in (mean, mx)):
            bad.append("%s : NaN/inf" % name)
        elif mean < 0.002 and name not in black_ok and not name.startswith("def_t_"):
            bad.append("%s : noire (moyenne %.4f)" % (name, mean))
        elif name == "rob_fichier_absent" and not (r > 2 * g + 0.01):
            bad.append("%s : pas magenta (r %.3f, g %.3f)" % (name, r, g))
    ok = bool(names) and not bad
    print("LUXMAT| %s %d vignettes verifiees : finies ; materiaux non noirs (sauf null) ; fichier introuvable en magenta"
          % ("ok    " if ok else "ECHEC ", len(names)))
    for b in bad:
        print("LUXMAT|        " + b)
    fails = fails or not ok

    # Revue M-1..M-4 : la valeur editee doit apparaitre au rendu SUIVANT.
    def expect(name, test, what):
        mm = measured.get(name)
        good = mm is not None and test(mm)
        print("LUXMAT| %s %s : %s %s" % ("ok    " if good else "ECHEC ", what, name,
              "" if mm is None else "(r %.3f g %.3f b %.3f a %.3f)" % (mm["r"], mm["g"], mm["b"], mm["a"])))
        return good
    scen = [
        expect("m1_avant", lambda m: m["b"] > 2 * m["r"], "M-1 kd constant bleu"),
        expect("m1_branche", lambda m: m["r"] > 2 * m["b"], "M-1 texture branchee prise au rendu suivant"),
        expect("m1_supprime", lambda m: m["b"] > 2 * m["r"], "M-1 texture supprimee : retour a la constante, sans plantage"),
        expect("m2_or", lambda m: m["b"] < 0.6 * m["r"], "M-2 preset gold pris au rendu suivant"),
        expect("m2_argent", lambda m: m["b"] > 0.8 * m["r"], "M-2 preset silver pris au rendu suivant"),
        expect("m3_fichier", lambda m: m["g"] > 2 * max(m["r"], m["b"]), "M-3 nouveau fichier d'imagemap pris au rendu suivant"),
        expect("m4_opacite", lambda m: "m1_avant" in measured and m["a"] < 0.5 * measured["m1_avant"]["a"],
               "M-4 opacite 0,2 prise au rendu suivant"),
    ]
    fails = fails or not all(scen)

    # Valeurs par defaut validees par le vrai LuxCore (Python 3.13 + pyluxcore).
    defaults = os.path.join(OUT, "defaults.json")
    if os.path.isfile(defaults):
        out = subprocess.run([PY313, os.path.join(HERE, "luxcore_materials_luxparse.py"), defaults, image],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        text = out.stdout.decode("utf-8", "replace")
        for l in text.splitlines():
            if l.startswith("LUXPARSE|"):
                print(l)
        if out.returncode != 0:
            fails = True
            if "VERDICT" not in text:
                print("LUXPARSE| ECHEC  le validateur n'est pas alle au bout :")
                print(text[-1500:])
    else:
        print("LUXPARSE| ECHEC  defaults.json absent")
        fails = True
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
