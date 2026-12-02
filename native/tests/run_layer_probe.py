# -*- coding: utf-8 -*-
"""Lance le banc cnode de LayerProbe et resume ce qu'il prouve.

    python tests/run_layer_probe.py

Prerequis : python build.py layer_probe. Les images vont dans
native/build/layer_probe_out (ignore par git). cnode est arrete par son PID
s'il depasse le delai -- jamais par nom : clarisse.exe peut tourner a cote.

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
TIMEOUT = 90


def main():
    dll = os.path.join(NATIVE, "build", "layer_probe.dll")
    if not os.path.isfile(dll):
        sys.exit("%s absent -- lancer d'abord : python build.py layer_probe" % dll)
    out = os.path.join(NATIVE, "build", "layer_probe_out")
    if not os.path.isdir(out):
        os.makedirs(out)
    for name in os.listdir(out):
        os.remove(os.path.join(out, name))

    command = [os.path.join(CLARISSE, "cnode.exe"),
               os.path.join(HERE, "empty.project"),
               # -module_path REMPLACE le chemin par defaut : on remet module/.
               "-module_path", os.path.join(CLARISSE, "module"), os.path.join(NATIVE, "build"),
               "-script", os.path.join(HERE, "layer_probe_check.py")]
    env = dict(os.environ)
    env["CLARISSE_ADD_OUT"] = out
    proc = subprocess.Popen(command, cwd=CLARISSE, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    timer = threading.Timer(TIMEOUT, lambda: subprocess.call(
        ["taskkill", "/F", "/PID", str(proc.pid)]))
    timer.start()
    raw = proc.communicate()[0].decode("mbcs", "replace")
    timer.cancel()

    with open(os.path.join(out, "cnode.log"), "w") as log:
        log.write(raw)

    # cnode prefixe chaque ligne d'un horodatage et d'un compteur memoire, et
    # coupe les lignes longues : on recolle avant de filtrer.
    # Une ligne de suite commence par des blancs et n'a pas d'horodatage : on
    # la recolle sans espace (cnode coupe au milieu des mots), puis on
    # redecoupe sur les horodatages, qui marquent chaque message.
    joined = re.sub(r"\r?\n {8,}(?!\d\d:\d\d:\d\d)", "", raw)
    stamp = re.compile(r"\d\d:\d\d:\d\d\s+\d+/\d+MB\s*")
    lines = []
    for line in joined.splitlines():
        for piece in stamp.split(line):
            piece = piece.rstrip()
            if piece:
                lines.append(piece)

    keep = re.compile(r"PROBE\||\[LayerProbe\]|Traceback|Error|error|EXCEPTION")
    for line in lines:
        if keep.search(line):
            print(line)

    verdicts = [l for l in lines if "VERDICT" in l]
    failed = [l for l in verdicts if "ECHEC" in l]
    crashed = "EXCEPTION_ACCESS_VIOLATION" in raw
    print("")
    print("%d verdicts, %d echecs%s, code de sortie %s ; log complet : %s"
          % (len(verdicts), len(failed), ", PLANTAGE" if crashed else "",
             proc.returncode, os.path.join(out, "cnode.log")))
    return 0 if verdicts and not failed and not crashed else 1


if __name__ == "__main__":
    sys.exit(main())
