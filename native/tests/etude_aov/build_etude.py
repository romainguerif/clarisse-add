# -*- coding: utf-8 -*-
"""Sonde jetable : construit etude_aov_a / etude_aov_b avec native/build.py,
sorties dans native/tests/etude_aov/build (pas dans native/build)."""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import build
build.HERE = HERE
for name in sys.argv[1:]:
    build.build(name)
