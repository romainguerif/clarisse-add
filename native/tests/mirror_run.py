# -*- coding: utf-8 -*-
"""Lance mirror_check.py dans cnode et affiche sa sortie utile.

    python native/tests/mirror_run.py
"""
from __future__ import print_function

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.dirname(HERE)
CLARISSE = r"C:\Program Files\Isotropix\Clarisse 5.0 SP14\Clarisse"
NOISE = re.compile(r"OpenColorIO|ColorSpace|color space|OCIO|BuiltinTransform"
                   r"|at your own risk|WARNING|MB\s*$")

command = [os.path.join(CLARISSE, "cnode.exe"),
           os.path.join(HERE, "empty.project"),
           "-module_path", os.path.join(CLARISSE, "module"),
           os.path.join(NATIVE, "build"),
           "-script", os.path.join(HERE, "mirror_check.py")]
proc = subprocess.Popen(command, cwd=CLARISSE, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT)
raw = proc.communicate()[0].decode("mbcs", "replace")
flat = re.sub(r"\d\d:\d\d:\d\d\s+\d+/\d+MB\s*", "", raw)
flat = re.sub(r"[ ]*\n {10,}", "", flat)
for line in flat.splitlines():
    if line.strip() and not NOISE.search(line):
        print(line.rstrip())
sys.exit(0 if "RESULTAT : OK" in raw else 1)
