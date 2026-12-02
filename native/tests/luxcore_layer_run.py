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

import json
import math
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

# Classe testee : --class LayerLux | LayerLuxSimple. Sans --class, le lanceur
# se relance pour chacune des deux (sorties separees par classe).
CLASSES = ("LayerLux", "LayerLuxSimple")
LAYER_CLASS = "LayerLux"
for _i, _a in enumerate(sys.argv):
    if _a == "--class" and _i + 1 < len(sys.argv):
        LAYER_CLASS = sys.argv[_i + 1]


def out_root():
    return os.path.join(NATIVE, "build", "luxcore_layer_out", LAYER_CLASS)


def both_classes():
    """Relance ce lanceur pour chaque classe ; resume. Code 0 si tout est vert."""
    codes = {}
    for cls in CLASSES:
        print("")
        print("=" * 70)
        print("CLASSE %s : %s" % (cls, " ".join(sys.argv[1:]) or "(banc faux serveur)"))
        print("=" * 70)
        sys.stdout.flush()
        codes[cls] = subprocess.call([sys.executable, "-u", os.path.abspath(__file__)] + sys.argv[1:] + ["--class", cls])
    print("")
    for cls in CLASSES:
        print("%-16s %s" % (cls, "VERT" if codes[cls] == 0 else "ECHEC (code %d)" % codes[cls]))
    return 0 if all(c == 0 for c in codes.values()) else 1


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
    env["LUX_TESTS_DIR"] = HERE
    env["LUX_LAYER_CLASS"] = LAYER_CLASS
    # Revue L-4 : avec un clarisse_add_luxcore.json, l'attribut server_python
    # est ignore. Les bancs pilotent l'attribut : json absent par defaut.
    env.setdefault("CLARISSE_LUX_CONFIG", os.path.join(out_root(), "pas_de_json.json"))
    # ... et l'autorisation de banc pour un server_python de scene (python*.exe).
    env.setdefault("CLARISSE_LUX_ALLOW_SCENE_PYTHON", "1")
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
        os.makedirs(cdir, exist_ok=True)
    shutil.rmtree(cdir, ignore_errors=True)
    os.makedirs(cdir, exist_ok=True)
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
        os.makedirs(fdir, exist_ok=True)
    shutil.rmtree(fdir, ignore_errors=True)
    os.makedirs(fdir, exist_ok=True)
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
    os.makedirs(odir, exist_ok=True)
    oenv = dict(fenv)
    oenv["CLARISSE_ADD_OUT"] = odir
    oenv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(odir, "fake_server.jsonl")
    oenv["CLARISSE_LUX_CNODE_INTERACTIVE"] = "1"
    oenv["LUX_TESTS_DIR"] = HERE
    oenv["LUX_LAYER_CLASS"] = LAYER_CLASS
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
    os.makedirs(gdir, exist_ok=True)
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


def empty_or_absent(exr):
    """Revue L-5 : un rendu final en echec ne doit pas laisser une image qui
    a l'air reussie. Le layer rend « pas d'image » ; Clarisse ecrit alors un
    fichier entierement noir et transparent (mesure), cnode sort en 0."""
    if not exr:
        return True, "aucun fichier"
    ch = exr_channels(exr)
    import array
    import OpenEXR
    import Imath
    f = OpenEXR.InputFile(exr)
    mx = max(max(array.array("f", f.channel(c, Imath.PixelType(Imath.PixelType.FLOAT)))) for c in ch)
    return mx == 0.0, "%s : noir transparent (max %g)" % (os.path.basename(exr), mx)


def batch(out, env):
    """Rendu final bloquant : dans un script cnode, puis par cnode <projet>
    sans script (le chemin du Render Manager). Rend (verdicts, echecs)."""
    bdir = os.path.join(out, "batch")
    shutil.rmtree(bdir, ignore_errors=True)
    os.makedirs(bdir, exist_ok=True)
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
        if exr:
            ch = exr_channels(exr)
            want = {"depth.Z": 10.0, "lux_light_group_0.red": 20.0}
            got = dict((k, ch[k][2]) for k in want if k in ch)
            check(all(k in got and abs(got[k] - v) < 0.01 for k, v in want.items()),
                  "%s : AOV du layer dans l'EXR du rendu sur disque %s (attendus %s)" % (os.path.basename(exr), got, want))
    done = 0
    if os.path.isfile(benv["CLARISSE_LUX_FAKE_LOG"]):
        with open(benv["CLARISSE_LUX_FAKE_LOG"], encoding="utf-8") as f:
            done = sum(1 for l in f if '"event": "done"' in l)
    check(done >= 2, "rendus finals menes jusqu'a done : %d (script + disque), disque en %.1f s" % (done, dt))
    # Etude mega-scenes n. 1 : une seule demande de rendu final par frame.
    joined = re.sub(r"\r?\n {8,}(?!\d\d:\d\d:\d\d)", "", raw2)
    n_final = len(re.findall(r"rendu final\s*bloquant", joined))
    check(n_final == 1, "cnode <projet> : %d rendu(s) final(s) pour 1 frame (pas de double rendu)" % n_final)

    # Revue L-6 : le serveur repond `error` au render -> sortie immediate.
    eenv = dict(benv)
    eenv["CLARISSE_LUX_FAKE_FAULT"] = "render_error"
    for n in os.listdir(bdir):
        if n.startswith(("batch_layer", "batch_image")):
            os.remove(os.path.join(bdir, n))
    t0 = time.time()
    raw3, _ = run_cnode(None, eenv, os.path.join(bdir, "cnode_render_error.log"), 300, interactive=False,
                        args=[os.path.join(CLARISSE, "cnode.exe"), project,
                              "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build")])
    dt3 = time.time() - t0
    j3 = re.sub(r"\r?\n {8,}(?!\d\d:\d\d:\d\d)", "", raw3)
    check(dt3 < 90 and "erreur du serveur" in j3,
          "error du serveur au render : cnode rend la main en %.1f s (pas 6 h), le Log dit « erreur du serveur »" % dt3)
    ok, what = empty_or_absent(find_exr(bdir, "batch_layer"))
    check(ok, "error du serveur : pas d'image ecrite comme un succes (%s)" % what)

    # Revue L-5 : interpreteur introuvable -> aucun fichier « reussi ».
    fproj = os.path.join(bdir, "batch_fail.project")
    raw4, _ = run_cnode(None, benv, os.path.join(bdir, "cnode_fail.log"), 300, interactive=False,
                        args=[os.path.join(CLARISSE, "cnode.exe"), fproj,
                              "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build")])
    fexr = find_exr(bdir, "batch_fail_layer")
    j4 = re.sub(r"\r?\n {8,}(?!\d\d:\d\d:\d\d)", "", raw4)
    ok, what = empty_or_absent(fexr)
    check(ok and "aucune image rendue" in j4,
          "serveur impossible a lancer : pas d'image « reussie » (%s), ERREUR au Log" % what)
    return verdicts, failed


OBJ_TWO_GROUPS = """v -1 0 -1
v 1 0 -1
v 1 0 1
v -1 0 1
v 3 0 -1
v 3 0 1
vt 0 0
vt 1 0
vt 1 1
vt 0 1
g quadA
usemtl rouge
f 1/1 2/2 3/3 4/4
g quadB
usemtl bleu
f 2/1 5/2 6/3 3/4
"""


def exr_channels(path):
    """{canal: (type, valeur au quart haut, valeur au centre)} -- OpenEXR."""
    import array
    import OpenEXR
    import Imath
    f = OpenEXR.InputFile(path)
    h = f.header()
    dw = h["dataWindow"]
    w, hh = dw.max.x - dw.min.x + 1, dw.max.y - dw.min.y + 1
    out = {}
    for name in sorted(h["channels"]):
        a = array.array("f", f.channel(name, Imath.PixelType(Imath.PixelType.FLOAT)))
        out[name] = (str(h["channels"][name].type), a[2 * w + w // 2], a[(hh * 3 // 4) * w + w // 2])
    return out


def aov(out, env):
    """Banc AOV / materiaux / mattes / motion blur / interpreteur de l'installeur."""
    adir = os.path.join(out, "aov")
    shutil.rmtree(adir, ignore_errors=True)
    os.makedirs(adir, exist_ok=True)
    obj = os.path.join(adir, "deux_groupes.obj")
    with open(obj, "w") as f:
        f.write(OBJ_TWO_GROUPS)
    aenv = dict(env)
    aenv["CLARISSE_ADD_OUT"] = adir
    aenv["CLARISSE_LUX_FAKE_LOG"] = os.path.join(adir, "fake_server.jsonl")
    aenv["CLARISSE_LUX_SERVER_SCRIPT"] = os.path.join(HERE, "luxcore_layer_fake_server.py")
    aenv["CLARISSE_LUX_CONFIG"] = os.path.join(adir, "clarisse_add_luxcore.json")
    aenv["LUX_TEST_PYTHON"] = sys.executable
    aenv["LUX_TEST_OBJ"] = obj
    aenv["CLARISSE_LUX_ALLOW_SCENE_PYTHON"] = "0"     # L-4 : comme chez Romain
    raw, lines = run_cnode("luxcore_layer_aov.py", aenv, os.path.join(adir, "cnode.log"), 300)
    verdicts = [l for l in lines if "VERDICT" in l]
    failed = [l for l in verdicts if "ECHEC" in l]

    def check(ok, text):
        line = "LUXCHECK| VERDICT %s : %s" % ("OK   " if ok else "ECHEC", text)
        print(line)
        verdicts.append(line)
        if not ok:
            failed.append(line)

    for name in sorted(os.listdir(adir)):
        if not name.endswith(".expect.json"):
            continue
        path = os.path.join(adir, name[:-len(".expect.json")])
        with open(os.path.join(adir, name)) as f:
            expect = json.load(f)
        exr = path if os.path.isfile(path) else path + ".exr"
        if not os.path.isfile(exr):
            check(False, "EXR absent : %s" % path)
            continue
        ch = exr_channels(exr)
        print("  %s : %s" % (os.path.basename(exr), ", ".join("%s %s %.2f/%.2f" % (k, v[0], v[1], v[2]) for k, v in sorted(ch.items()))))
        for name, base in sorted(expect.items()):
            if name.startswith("!"):
                check(name[1:] not in ch, "%s : canal %s retire" % (os.path.basename(exr), name[1:]))
                continue
            if name not in ch:
                check(False, "%s : canal %s absent" % (os.path.basename(exr), name))
                continue
            top, mid = ch[name][1], ch[name][2]
            want_top = base + (0.5 if base >= 10 else 0.0)
            check(abs(top - want_top) < 0.02 and abs(mid - base) < 0.02,
                  "%s : %s haut %.3f (attendu %.1f), milieu %.3f (attendu %.1f) -- lignes dans le bon sens"
                  % (os.path.basename(exr), name, top, want_top, mid, base))
    if "BILAN" not in raw or "EXCEPTION_ACCESS_VIOLATION" in raw:
        failed.append("cnode n'est pas alle au bout")
    return verdicts, failed


def main():
    if "--class" not in sys.argv:
        return both_classes()
    if not os.path.isdir(out_root()):
        os.makedirs(out_root())
    if "--look" in sys.argv:
        # Vrai serveur : une image a REGARDER (materiaux, matte, flou de bouge).
        out = out_root()
        env = dict(os.environ)
        env["CLARISSE_ADD_OUT"] = out
        env.pop("CLARISSE_LUX_SERVER_SCRIPT", None)
        env["CLARISSE_LUX_SERVER_LOG"] = os.path.join(out, "real_look_server.log")
        for n in os.listdir(out):
            if n.startswith("real_look"):
                os.remove(os.path.join(out, n))
        run_cnode("luxcore_layer_look.py", env, os.path.join(out, "real_look_cnode.log"), 400, interactive=False)
        exr = find_exr(out, "real_look")
        if not exr:
            print("look : EXR absent")
            return 1
        ch = exr_channels(exr)
        tif = to_tif(exr)
        png = os.path.join(out, "real_look.png")
        subprocess.run([MAGICK, tif, "-alpha", "off", "-colorspace", "sRGB", png])
        subprocess.run([MAGICK, tif, "-alpha", "extract", os.path.join(out, "real_look_alpha.png")])
        print("look : %s ; canaux %s" % (png, ", ".join(sorted(ch))))
        return 0
    if "--aov" in sys.argv:
        verdicts, failed = aov(out_root(), dict(os.environ))
        print("")
        print("banc AOV / materiaux / motion blur : %d verdicts, %d echecs" % (len(verdicts), len(failed)))
        return 0 if verdicts and not failed else 1
    if "--batch" in sys.argv:
        out = out_root()
        verdicts, failed = batch(out, dict(os.environ))
        print("")
        print("banc batch : %d verdicts, %d echecs" % (len(verdicts), len(failed)))
        return 0 if verdicts and not failed else 1
    if "--geo" in sys.argv:
        out = out_root()
        verdicts, failed = geo(out, dict(os.environ))
        print("")
        print("banc geometries : %d verdicts, %d echecs" % (len(verdicts), len(failed)))
        return 0 if verdicts and not failed else 1
    if "--perf" in sys.argv:
        out = out_root()
        ok = perf(out, dict(os.environ), "--real" in sys.argv)
        print("perf : %s" % ("termine" if ok else "ECHEC (voir le log)"))
        return 0 if ok else 1
    if "--faults" in sys.argv:
        out = out_root()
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
    out = out_root()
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
        # DEPTH : profondeur Z camera (contrat v3), pas distance le long du rayon.
        denv = dict(env)
        run_cnode("luxcore_layer_depth.py", denv, os.path.join(out, "real_depth_cnode.log"), 300, interactive=False)
        dexr = os.path.join(out, "real_depth.exr")
        dexr = dexr if os.path.isfile(dexr) else dexr + ".exr"
        if os.path.isfile(dexr):
            import array
            import OpenEXR
            import Imath
            f = OpenEXR.InputFile(dexr)
            dw = f.header()["dataWindow"]
            w, hh = dw.max.x - dw.min.x + 1, dw.max.y - dw.min.y + 1
            chans = sorted(f.header()["channels"])
            name = [c for c in chans if c.lower().startswith("depth")]
            if name:
                a = array.array("f", f.channel(name[0], Imath.PixelType(Imath.PixelType.FLOAT)))
                centre, coin = a[(hh // 2) * w + w // 2], a[2 * w + 2]
                th = math.atan(math.hypot(math.tan(math.radians(30)) * (1 - 5.0 / w),
                                          math.tan(math.radians(30)) * hh / w * (1 - 5.0 / hh)))
                print("DEPTH : %s centre %.4f, coin %.4f (une distance donnerait %.4f au coin)"
                      % (name[0], centre, coin, 5.0 / math.cos(th)))
                check(abs(centre - 5.0) < 0.05 and abs(coin - 5.0) < 0.05,
                      "DEPTH en Z camera : mur a 5 m -> centre %.4f, coin %.4f (distance au coin : %.4f)"
                      % (centre, coin, 5.0 / math.cos(th)))
            else:
                check(False, "DEPTH : aucun canal depth dans %s (%s)" % (dexr, chans))
        else:
            check(False, "DEPTH : EXR absent (%s)" % dexr)

    crashed = "EXCEPTION_ACCESS_VIOLATION" in raw
    print("")
    print("%d verdicts, %d echecs%s ; log complet : %s"
          % (len(verdicts), len(failed), ", PLANTAGE" if crashed else "",
             os.path.join(out, ("real_" if real else "") + "cnode.log")))
    return 0 if verdicts and not failed and not crashed else 1


if __name__ == "__main__":
    sys.exit(main())
