# -*- coding: utf-8 -*-
"""Lance le banc cnode du layer LayerLux et resume ce qu'il prouve.

    python tests/luxcore_layer_run.py          # faux serveur (le banc)
    python tests/luxcore_layer_run.py --real   # vrai serveur luxcore/server/lux_server.py

Prerequis : python build.py luxcore_layer. Sorties dans
native/build/luxcore_layer_out/ (ignore par git). cnode est arrete par son PID
s'il depasse le delai -- jamais par nom : clarisse.exe peut tourner a cote.
Le serveur, lui, est arrete par le layer (par handle) ; s'il survivait, il
s'arrete seul quand la connexion se ferme.

Sort 0 si tous les VERDICT sont OK.
"""
from __future__ import print_function

import os
import re
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.dirname(HERE)
CLARISSE = r"C:\Program Files\Isotropix\Clarisse 5.0 SP14\Clarisse"
MAGICK = r"C:\Program Files\ImageMagick-7.1.1-Q16-HDRI\magick.exe"


ICONVERT = os.path.join(CLARISSE, "iconvert.exe")


def to_tif(exr):
    """magick refuse les EXR de plus de 4 canaux (Clarisse y met ses AOV) :
    passer par iconvert (docs/sdk-clarisse.md §14)."""
    tif = os.path.splitext(exr)[0] + ".tif"
    subprocess.run([ICONVERT, exr, tif], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return tif


def pixel(path, x, y):
    fmt = "%[fx:p{X,Y}.r] %[fx:p{X,Y}.g] %[fx:p{X,Y}.b] %[fx:p{X,Y}.a]".replace("X", str(x)).replace("Y", str(y))
    out = subprocess.run([MAGICK, path, "-format", fmt, "info:"], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT).stdout.decode("mbcs", "replace").strip()
    try:
        return [float(v) for v in out.split()]
    except ValueError:
        return out


def _magick_number(args):
    proc = subprocess.run([MAGICK] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    text = (proc.stdout + proc.stderr).decode("mbcs", "replace").strip()
    m = re.search(r"\(([-0-9.eE+]+)\)", text)          # compare : "abs (normalise)"
    if m:
        return float(m.group(1))
    return float(text.split()[0])


def mean(tif):
    """Moyenne des trois canaux couleur, en valeurs de la scene."""
    return _magick_number([tif, "-alpha", "off", "-format", "%[fx:(mean.r+mean.g+mean.b)/3]", "info:"])


def rmse(a, b):
    """Ecart RMS normalise entre deux images (couleur seule)."""
    return _magick_number(["compare", "-metric", "RMSE",
                           "(", a, "-alpha", "off", ")", "(", b, "-alpha", "off", ")", "null:"])


def diff_centroid_x(base, moved):
    """Barycentre des colonnes de |base - moved|. La sphere quitte le centre
    de l'image (X = 0) pour la droite : la difference a deux lobes, a
    l'ancienne et a la nouvelle place, donc son barycentre passe a droite du
    centre. Rend (barycentre, largeur)."""
    txt = subprocess.run([MAGICK, base, moved, "-alpha", "off", "-compose", "difference", "-composite",
                          "-colorspace", "gray", "-scale", "x1!", "txt:-"], stdout=subprocess.PIPE
                         ).stdout.decode("mbcs", "replace")
    total = weighted = 0.0
    width = 0
    for line in txt.splitlines()[1:]:
        m = re.match(r"\s*(\d+),0:\s*\(([-0-9.eE+]+)", line)
        if m:
            x, v = int(m.group(1)), abs(float(m.group(2)))
            width = max(width, x + 1)
            total += v
            weighted += v * x
    return (weighted / total if total > 0 else -1.0), width


def find_exr(out, stem):
    for name in sorted(os.listdir(out)):
        if name.startswith(stem) and name.lower().endswith(".exr"):
            return os.path.join(out, name)
    return None


def main():
    real = "--real" in sys.argv
    dll = os.path.join(NATIVE, "build", "luxcore_layer.dll")
    if not os.path.isfile(dll):
        sys.exit("%s absent -- lancer d'abord : python build.py luxcore_layer" % dll)
    out = os.path.join(NATIVE, "build", "luxcore_layer_out")
    if not os.path.isdir(out):
        os.makedirs(out)
    for name in os.listdir(out):
        if name.startswith("real_") if real else not name.startswith("real_"):
            os.remove(os.path.join(out, name))

    env = dict(os.environ)
    env["CLARISSE_ADD_OUT"] = out
    env["LUX_CHECK_MODE"] = "real" if real else "fake"
    env.pop("CLARISSE_LUX_SERVER_SCRIPT", None)
    if not real:
        fake_log = os.path.join(out, "fake_server.jsonl")
        env["CLARISSE_LUX_FAKE_LOG"] = fake_log
        env["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")

    command = [os.path.join(CLARISSE, "cnode.exe"),
               os.path.join(HERE, "empty.project"),
               "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
               "-script", os.path.join(HERE, "luxcore_layer_check.py")]
    proc = subprocess.Popen(command, cwd=CLARISSE, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    timeout = 300 if real else 120
    timer = threading.Timer(timeout, lambda: subprocess.call(["taskkill", "/F", "/PID", str(proc.pid)]))
    timer.start()
    raw = proc.communicate()[0].decode("mbcs", "replace")
    timer.cancel()
    with open(os.path.join(out, ("real_" if real else "") + "cnode.log"), "w", encoding="utf-8") as log:
        log.write(raw)

    joined = re.sub(r"\r?\n {8,}(?!\d\d:\d\d:\d\d)", "", raw)
    stamp = re.compile(r"\d\d:\d\d:\d\d\s+\d+/\d+MB\s*")
    lines = []
    for line in joined.splitlines():
        for piece in stamp.split(line):
            piece = piece.rstrip()
            if piece:
                lines.append(piece)
    keep = re.compile(r"LUXCHECK\||\[LayerLux\]|Traceback|Error|EXCEPTION")
    for line in lines:
        if keep.search(line):
            print(line)

    verdicts = [l for l in lines if "VERDICT" in l]
    failed = [l for l in verdicts if "ECHEC" in l]

    # L'image : en mode faux serveur, on sait ce qu'elle doit contenir.
    if not real:
        exr = find_exr(out, "lux_fake")
        if exr:
            exr = to_tif(exr)
            size = subprocess.run([MAGICK, "identify", "-format", "%w %h", exr], stdout=subprocess.PIPE).stdout.decode().split()
            w, h = int(size[0]), int(size[1])
            top = pixel(exr, w // 2, 2)            # quart haut : rouge
            mid = pixel(exr, w // 2, (h * 3) // 4)  # le reste : fond bleute
            ok = (isinstance(top, list) and isinstance(mid, list)
                  and all(abs(a - b) < 1e-3 for a, b in zip(top, (1.0, 0.0, 0.0, 1.0)))
                  and all(abs(a - b) < 1e-3 for a, b in zip(mid, (0.25, 0.5, 0.75, 1.0))))
            line = "LUXCHECK| VERDICT %s : get_image rend l'image du faux serveur : haut %s, milieu %s (%s)" % (
                "OK   " if ok else "ECHEC", top, mid, os.path.basename(exr))
        else:
            ok, line = False, "LUXCHECK| VERDICT ECHEC : aucun EXR lux_fake dans %s" % out
        print(line)
        verdicts.append(line)
        if not ok:
            failed.append(line)
    else:
        # Les images du vrai serveur : chaque edition doit se VOIR, c'est-a-dire
        # changer l'image nettement plus que le bruit de Monte-Carlo (mesure
        # entre deux images de la meme scene a des spp differents).
        tifs = {}
        for stem in ("real_base_a", "real_base_b", "real_moved", "real_nosun", "real_nolamp"):
            exr = find_exr(out, stem + ".")
            if exr:
                tifs[stem] = to_tif(exr)
                png = os.path.join(out, stem + ".png")
                subprocess.run([MAGICK, tifs[stem], "-alpha", "off", "-colorspace", "sRGB", png])
                print("image %-12s moyenne RVB %.5f  (%s)" % (stem, mean(tifs[stem]), png))

        def check(ok, what):
            line = "LUXCHECK| VERDICT %s : %s" % ("OK   " if ok else "ECHEC", what)
            print(line)
            verdicts.append(line)
            if not ok:
                failed.append(line)

        if len(tifs) == 5:
            noise = rmse(tifs["real_base_a"], tifs["real_base_b"])
            moved = rmse(tifs["real_base_b"], tifs["real_moved"])
            nosun = rmse(tifs["real_moved"], tifs["real_nosun"])
            nolamp = rmse(tifs["real_moved"], tifs["real_nolamp"])
            print("RMSE : bruit (meme scene) %.5f, deplacement %.5f, sans soleil %.5f, sans lampe %.5f"
                  % (noise, moved, nosun, nolamp))
            floor_ = max(noise, 1e-4)
            check(moved > 5 * floor_, "deplacement visible : RMSE %.5f > 5 x bruit %.5f" % (moved, noise))
            cx, width = diff_centroid_x(tifs["real_base_b"], tifs["real_moved"])
            check(cx > width / 2.0 + 10,
                  "la difference est a droite du centre : barycentre colonne %.1f sur %d (sphere X 0 -> 1.5)"
                  % (cx, width))
            check(nosun > 5 * floor_, "le soleil contribue : RMSE sans soleil %.5f > 5 x bruit" % nosun)
            check(nolamp > 5 * floor_, "la lampe contribue : RMSE sans lampe %.5f > 5 x bruit" % nolamp)
        else:
            check(False, "images du vrai serveur manquantes : %s" % sorted(tifs))

    crashed = "EXCEPTION_ACCESS_VIOLATION" in raw
    print("")
    print("%d verdicts, %d echecs%s, code de sortie %s ; log complet : %s"
          % (len(verdicts), len(failed), ", PLANTAGE" if crashed else "", proc.returncode,
             os.path.join(out, ("real_" if real else "") + "cnode.log")))
    return 0 if verdicts and not failed and not crashed else 1


if __name__ == "__main__":
    sys.exit(main())
