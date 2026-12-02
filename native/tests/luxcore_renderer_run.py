# -*- coding: utf-8 -*-
"""Banc de RendererLux : lance cnode et resume les verdicts.

    python tests/luxcore_renderer_run.py      (Python 3.13, module OpenEXR)

Prerequis : python build.py luxcore_renderer, et la sonde de layer
EtudeAovB (python tests/etude_aov/build_etude.py etude_aov_b), qui tient lieu
de LayerLux en ModuleLayer3d tant que la session layer n'a pas fait la refonte.
Sorties dans native/build/luxcore_renderer_out/. cnode est arrete par son
handle (subprocess) s'il depasse le delai -- jamais par nom.

Sort 0 si tous les VERDICT sont OK.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.dirname(HERE)
CLARISSE = r"C:\Program Files\Isotropix\Clarisse 5.0 SP14\Clarisse"
CNODE = os.path.join(CLARISSE, "cnode.exe")
OUT = os.path.join(NATIVE, "build", "luxcore_renderer_out")
MODULES = [os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
           os.path.join(HERE, "etude_aov", "build")]


def cnode(args, log):
    env = dict(os.environ, LUX_OUT=OUT, LUX_MAKE=os.path.join(HERE, "luxcore_renderer_make.py"))
    with open(os.path.join(OUT, log), "wb") as f:
        try:
            return subprocess.run([CNODE] + args + ["-module_path"] + MODULES + ["-log_width", "0"],
                                  stdout=f, stderr=subprocess.STDOUT, env=env, timeout=180).returncode
        except subprocess.TimeoutExpired:
            return "delai depasse"


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    for name in os.listdir(OUT):
        if name.endswith(".exr") or name in ("check.log", "renderer.project"):
            os.remove(os.path.join(OUT, name))

    verdicts = []
    rc = cnode([os.path.join(HERE, "empty.project"), "-script", os.path.join(HERE, "luxcore_renderer_check.py")],
               "check.out")
    log = os.path.join(OUT, "check.log")
    if os.path.isfile(log):
        for line in open(log, encoding="utf-8"):
            print(line.rstrip())
            if line.startswith("VERDICT"):
                verdicts.append(" OK " in line)
    else:
        print("VERDICT script ECHEC pas de check.log (cnode : %s)" % rc)
        verdicts.append(False)

    rc = cnode([os.path.join(OUT, "renderer.project")], "render.out")
    exr = os.path.join(OUT, "lux_layer00001.exr")
    ok = os.path.isfile(exr)
    detail = "cnode %s" % rc
    if ok:
        import OpenEXR
        channels = sorted(OpenEXR.InputFile(exr).header()["channels"])
        ok = all(c in channels for c in ("R", "G", "B", "A"))
        detail = "canaux %s" % channels
    print("VERDICT rendu_batch_exr %s %s" % ("OK" if ok else "ECHEC", detail))
    verdicts.append(ok)

    print("\n%d verdicts, %d echec(s)" % (len(verdicts), verdicts.count(False)))
    return 0 if all(verdicts) else 1


if __name__ == "__main__":
    sys.exit(main())
