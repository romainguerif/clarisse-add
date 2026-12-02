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
import shutil
import subprocess
import sys
import threading
import time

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


def run_cnode(script, env, log_path, timeout, interactive=True, args=None):
    """Lance cnode sur un script du banc ; tue cnode par son PID au-dela du
    delai. Rend (sortie brute, lignes recollees) et affiche les lignes utiles."""
    env = dict(env)
    if interactive:
        # Hors interface, le layer rend en Final bloquant (comme en batch) :
        # les bancs qui jouent l'Image View demandent l'interactif.
        env["CLARISSE_LUX_CNODE_INTERACTIVE"] = "1"
    else:
        env.pop("CLARISSE_LUX_CNODE_INTERACTIVE", None)
    command = args or [os.path.join(CLARISSE, "cnode.exe"),
                       os.path.join(HERE, "empty.project"),
                       "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
                       "-script", os.path.join(HERE, script)]
    proc = subprocess.Popen(command, cwd=CLARISSE, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    timer = threading.Timer(timeout, lambda: subprocess.call(["taskkill", "/F", "/PID", str(proc.pid)]))
    timer.start()
    raw = proc.communicate()[0].decode("mbcs", "replace")
    timer.cancel()
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(raw)
    # cnode prefixe chaque ligne d'un horodatage et coupe les lignes longues.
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
    return raw, lines


# Regions de mesure du calibrage, en pixels de l'image 320x180, calculees pour
# la camera de luxcore_layer_calib.py (0, 2, 7), tangage -12, fov vertical
# 45,24 : la sphere (centre (0,1,0), rayon 0,5) se projette en (160, 75),
# rayon ~15 px. SOL : bande du bas, loin des ombres portees de tous les cas.
# SPHERE : un carre dans la moitie haute du disque.
REGIONS = {"sol": (0, 164, 320, 14), "sphere": (153, 64, 14, 8)}
CALIB_CASES = ["env", "sun", "lamp", "lamp_r05", "plane", "plane_r2", "spot"]


def region_mean(tif, region):
    x, y, w, h = region
    return _magick_number([tif, "-alpha", "off", "-crop", "%dx%d+%d+%d" % (w, h, x, y),
                           "-format", "%[fx:(mean.r+mean.g+mean.b)/3]", "info:"])


def calibration(out, env):
    """Deuxieme passe : meme scene, moteur de Clarisse et LuxCore, une lumiere
    a la fois. Rend la liste des (verdict ok, texte)."""
    cdir = os.path.join(out, "calib")
    if not os.path.isdir(cdir):
        os.makedirs(cdir)
    shutil.rmtree(cdir, ignore_errors=True)
    os.makedirs(cdir)
    cenv = dict(env)
    cenv["CLARISSE_ADD_OUT"] = cdir
    cenv["LUX_CALIB_CASES"] = ",".join(CALIB_CASES)
    run_cnode("luxcore_layer_calib.py", cenv, os.path.join(cdir, "cnode.log"), 400)
    results = []
    rows = []
    for case in CALIB_CASES:
        c_exr = find_exr(cdir, "calib_clarisse_%s." % case)
        l_exr = find_exr(cdir, "calib_lux_%s." % case)
        if not (c_exr and l_exr):
            results.append((False, "calibrage %s : image manquante" % case))
            continue
        c_tif, l_tif = to_tif(c_exr), to_tif(l_exr)
        c_png, l_png = os.path.join(cdir, "c_%s.png" % case), os.path.join(cdir, "l_%s.png" % case)
        for tif, png in ((c_tif, c_png), (l_tif, l_png)):
            subprocess.run([MAGICK, tif, "-alpha", "off", "-colorspace", "sRGB", png])
        row = os.path.join(cdir, "row_%s.png" % case)
        subprocess.run([MAGICK, c_png, l_png, "+append", row])
        rows.append(row)
        for rname, region in sorted(REGIONS.items()):
            c, l = region_mean(c_tif, region), region_mean(l_tif, region)
            ratio = l / c if c > 0 else float("inf")
            ok = abs(ratio - 1.0) < 0.2
            results.append((ok, "calibrage %-8s %-6s : Clarisse %.5f, LuxCore %.5f, LuxCore/Clarisse %.3f"
                            % (case, rname, c, l, ratio)))
    if rows:
        subprocess.run([MAGICK] + rows + ["-append", os.path.join(cdir, "planche_clarisse_luxcore.png")])
        print("planche (gauche Clarisse, droite LuxCore) : %s" % os.path.join(cdir, "planche_clarisse_luxcore.png"))
    return results


def classify(tif, expect):
    """Verifie qu'une image du banc de pannes est ce qu'elle doit etre."""
    size = subprocess.run([MAGICK, "identify", "-format", "%w %h", tif], stdout=subprocess.PIPE).stdout.decode().split()
    w, h = int(size[0]), int(size[1])
    if expect == "fake":
        top, mid = pixel(tif, w // 2, 2), pixel(tif, w // 2, (h * 3) // 4)
        ok = (isinstance(top, list) and isinstance(mid, list)
              and all(abs(a - b) < 1e-3 for a, b in zip(top, (1.0, 0.0, 0.0)))
              and all(abs(a - b) < 1e-3 for a, b in zip(mid, (0.25, 0.5, 0.75))))
        return ok, "image du faux serveur : haut %s, milieu %s" % (top, mid)
    stats = _magick_text([tif, "-alpha", "off", "-format",
                          "%[fx:(mean.r+mean.g+mean.b)/3] %[fx:maxima.r] %[fx:maxima.g] %[fx:maxima.b] %[fx:minima.r]",
                          "info:"]).split()
    mean_, mr, mg, mb, mn = [float(v) for v in stats]
    if expect == "message":
        ok = mean_ < 0.2 and min(mr, mg, mb) > 0.8
        return ok, "message dans l'image : moyenne %.3f, texte a %.2f" % (mean_, mr)
    if expect == "finite":
        ok = max(mr, mg, mb) == 0.0 and mn == 0.0
        return ok, "NaN/infinis remplaces par 0 : max RVB %s %s %s" % (mr, mg, mb)
    return False, "attendu inconnu %s" % expect


def _magick_text(args):
    return subprocess.run([MAGICK] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode("mbcs", "replace")


def faults(out, env):
    """Banc de pannes + banc d'orphelin. Rend (verdicts, echecs)."""
    fdir = os.path.join(out, "faults")
    if not os.path.isdir(fdir):
        os.makedirs(fdir)
    shutil.rmtree(fdir, ignore_errors=True)
    os.makedirs(fdir)
    fenv = dict(env)
    fenv["CLARISSE_ADD_OUT"] = fdir
    fenv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(fdir, "fake_server.jsonl")
    fenv["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")
    raw, lines = run_cnode("luxcore_layer_faults.py", fenv, os.path.join(fdir, "cnode.log"), 400)
    verdicts = [l for l in lines if "VERDICT" in l]
    failed = [l for l in verdicts if "ECHEC" in l]
    if "EXCEPTION_ACCESS_VIOLATION" in raw or "BILAN" not in raw:
        line = "LUXCHECK| VERDICT ECHEC : cnode a plante ou n'est pas alle au bout (voir %s)" % os.path.join(fdir, "cnode.log")
        print(line)
        verdicts.append(line)
        failed.append(line)
    for l in lines:
        m = re.match(r"LUXIMG\| (\S+) (\S+)", l)
        if not m:
            continue
        exr = find_exr(fdir, m.group(1) + ".")
        ok, text = classify(to_tif(exr), m.group(2)) if exr else (False, "image absente")
        line = "LUXCHECK| VERDICT %s : %s -- %s" % ("OK   " if ok else "ECHEC", m.group(1), text)
        print(line)
        verdicts.append(line)
        if not ok:
            failed.append(line)
        if exr:
            subprocess.run([MAGICK, os.path.splitext(exr)[0] + ".tif", "-alpha", "off", "-colorspace", "sRGB",
                            os.path.join(fdir, m.group(1) + ".png")])

    # Orphelin : cnode tue brutalement pendant que le serveur rend.
    odir = os.path.join(fdir, "orphan")
    os.makedirs(odir)
    oenv = dict(fenv)
    oenv["CLARISSE_ADD_OUT"] = odir
    oenv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(odir, "fake_server.jsonl")
    oenv["CLARISSE_LUX_CNODE_INTERACTIVE"] = "1"
    command = [os.path.join(CLARISSE, "cnode.exe"), os.path.join(HERE, "empty.project"),
               "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
               "-script", os.path.join(HERE, "luxcore_layer_orphan.py")]
    log = open(os.path.join(odir, "cnode.log"), "w")
    proc = subprocess.Popen(command, cwd=CLARISSE, env=oenv, stdout=log, stderr=subprocess.STDOUT)
    pidfile = os.path.join(odir, "orphan_pid.txt")
    t0 = time.time()
    while not os.path.isfile(pidfile) and time.time() - t0 < 90 and proc.poll() is None:
        time.sleep(0.2)
    time.sleep(0.3)
    server = int(open(pidfile).read().strip() or 0) if os.path.isfile(pidfile) else 0
    before = server > 0 and pid_alive(server)
    subprocess.call(["taskkill", "/F", "/PID", str(proc.pid)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.wait()
    log.close()
    time.sleep(2.0)
    after = server > 0 and pid_alive(server)
    ok = server > 0 and before and not after
    line = "LUXCHECK| VERDICT %s : cnode tue par taskkill /F -> serveur %d %s" % (
        "OK   " if ok else "ECHEC", server, "termine avec lui (Job Object)" if ok else
        ("TOUJOURS VIVANT (orphelin)" if after else "introuvable avant le kill"))
    print(line)
    verdicts.append(line)
    if not ok:
        failed.append(line)
        if after:
            subprocess.call(["taskkill", "/F", "/PID", str(server)])   # ne pas laisser l'orphelin
    return verdicts, failed


def pid_alive(pid):
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], stdout=subprocess.PIPE).stdout
    return str(pid) in out.decode("mbcs", "replace")


def perf(out, env, real):
    pdir = os.path.join(out, "perf")
    if not os.path.isdir(pdir):
        os.makedirs(pdir)
    penv = dict(env)
    penv["CLARISSE_ADD_OUT"] = pdir
    if not real:
        penv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(pdir, "fake_server.jsonl")
        penv["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")
    raw, lines = run_cnode("luxcore_layer_perf.py", penv, os.path.join(pdir, "cnode.log"), 600)
    return "perf terminee" in raw and "EXCEPTION_ACCESS_VIOLATION" not in raw


def geo(out, env):
    """Banc des geometries v2 (primitives, subdivision, instances)."""
    gdir = os.path.join(out, "geo")
    shutil.rmtree(gdir, ignore_errors=True)
    os.makedirs(gdir)
    genv = dict(env)
    genv["CLARISSE_ADD_OUT"] = gdir
    genv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(gdir, "fake_server.jsonl")
    genv["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")
    raw, lines = run_cnode("luxcore_layer_geo.py", genv, os.path.join(gdir, "cnode.log"), 300)
    verdicts = [l for l in lines if "VERDICT" in l]
    failed = [l for l in verdicts if "ECHEC" in l]
    if "BILAN" not in raw or "EXCEPTION_ACCESS_VIOLATION" in raw:
        failed.append("cnode n'est pas alle au bout")
    return verdicts, failed


def batch(out, env):
    """Rendu final bloquant : dans un script cnode, puis par cnode <projet>
    sans script (le chemin du Render Manager). Rend (verdicts, echecs)."""
    bdir = os.path.join(out, "batch")
    shutil.rmtree(bdir, ignore_errors=True)
    os.makedirs(bdir)
    benv = dict(env)
    benv["CLARISSE_ADD_OUT"] = bdir
    benv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(bdir, "fake_server.jsonl")
    benv["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")
    raw, lines = run_cnode("luxcore_layer_batch.py", benv, os.path.join(bdir, "cnode_script.log"), 300,
                           interactive=False)
    verdicts = [l for l in lines if "VERDICT" in l]
    failed = [l for l in verdicts if "ECHEC" in l]

    def check(ok, text):
        line = "LUXCHECK| VERDICT %s : %s" % ("OK   " if ok else "ECHEC", text)
        print(line)
        verdicts.append(line)
        if not ok:
            failed.append(line)

    for l in lines:
        m = re.match(r"LUXIMG\| (\S+) (\S+)", l)
        if m:
            exr = find_exr(bdir, m.group(1) + ".")
            ok, text = classify(to_tif(exr), m.group(2)) if exr else (False, "image absente")
            check(ok, "%s -- %s" % (m.group(1), text))
    project = os.path.join(bdir, "batch.project")
    check(os.path.isfile(project), "projet sauve pour le rendu sur disque")
    # Le chemin du Render Manager : cnode <projet>, sans script ni -image.
    t0 = time.time()
    raw2, lines2 = run_cnode(None, benv, os.path.join(bdir, "cnode_disk.log"), 300, interactive=False,
                             args=[os.path.join(CLARISSE, "cnode.exe"), project,
                                   "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build")])
    dt = time.time() - t0
    for name in ("batch_layer", "batch_image"):
        exr = find_exr(bdir, name)
        ok, text = classify(to_tif(exr), "fake") if exr else (False, "fichier absent")
        check(ok, "cnode <projet> a ecrit %s : %s" % (os.path.basename(exr) if exr else name, text))
    done = 0
    if os.path.isfile(benv["CLARISSE_LUX_FAKE_LOG"]):
        with open(benv["CLARISSE_LUX_FAKE_LOG"], encoding="utf-8") as f:
            done = sum(1 for l in f if '"event": "done"' in l)
    check(done >= 2, "rendus finals menes jusqu'a done : %d (script + disque), disque en %.1f s" % (done, dt))
    return verdicts, failed


def main():
    if "--batch" in sys.argv:
        out = os.path.join(NATIVE, "build", "luxcore_layer_out")
        verdicts, failed = batch(out, dict(os.environ))
        print("")
        print("banc batch : %d verdicts, %d echecs" % (len(verdicts), len(failed)))
        return 0 if verdicts and not failed else 1
    if "--geo" in sys.argv:
        out = os.path.join(NATIVE, "build", "luxcore_layer_out")
        verdicts, failed = geo(out, dict(os.environ))
        print("")
        print("banc geometries : %d verdicts, %d echecs" % (len(verdicts), len(failed)))
        return 0 if verdicts and not failed else 1
    if "--perf" in sys.argv:
        out = os.path.join(NATIVE, "build", "luxcore_layer_out")
        ok = perf(out, dict(os.environ), "--real" in sys.argv)
        print("perf : %s" % ("termine" if ok else "ECHEC (voir le log)"))
        return 0 if ok else 1
    if "--faults" in sys.argv:
        out = os.path.join(NATIVE, "build", "luxcore_layer_out")
        if not os.path.isdir(out):
            os.makedirs(out)
        verdicts, failed = faults(out, dict(os.environ))
        print("")
        print("banc de pannes : %d verdicts, %d echecs" % (len(verdicts), len(failed)))
        return 0 if verdicts and not failed else 1
    real = "--real" in sys.argv
    dll = os.path.join(NATIVE, "build", "luxcore_layer.dll")
    if not os.path.isfile(dll):
        sys.exit("%s absent -- lancer d'abord : python build.py luxcore_layer" % dll)
    out = os.path.join(NATIVE, "build", "luxcore_layer_out")
    if not os.path.isdir(out):
        os.makedirs(out)
    for name in os.listdir(out):
        path = os.path.join(out, name)
        if not os.path.isfile(path):
            continue        # calib/, faults/, perf/ : nettoyes par leur propre banc
        if name.startswith("real_") if real else not name.startswith("real_"):
            os.remove(path)

    env = dict(os.environ)
    env["CLARISSE_ADD_OUT"] = out
    env["LUX_CHECK_MODE"] = "real" if real else "fake"
    env.pop("CLARISSE_LUX_SERVER_SCRIPT", None)
    if not real:
        fake_log = os.path.join(out, "fake_server.jsonl")
        env["CLARISSE_LUX_FAKE_LOG"] = fake_log
        env["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")

    raw, lines = run_cnode("luxcore_layer_check.py", env, os.path.join(out, ("real_" if real else "") + "cnode.log"),
                           300 if real else 120)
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
        # Calibrage contre le moteur de Clarisse : ecart < 20 % par lumiere.
        for ok, text in calibration(out, env):
            check(ok, text)

    crashed = "EXCEPTION_ACCESS_VIOLATION" in raw
    print("")
    print("%d verdicts, %d echecs%s ; log complet : %s"
          % (len(verdicts), len(failed), ", PLANTAGE" if crashed else "",
             os.path.join(out, ("real_" if real else "") + "cnode.log")))
    return 0 if verdicts and not failed and not crashed else 1


if __name__ == "__main__":
    sys.exit(main())
