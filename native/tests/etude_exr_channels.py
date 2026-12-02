# -*- coding: utf-8 -*-
"""Sonde jetable (etude Render/AOV) : liste les canaux des EXR donnes, avec la
valeur du pixel central de chaque canal. Python 3.13 + module OpenEXR.

    python313 etude_exr_channels.py fichier.exr [...]
"""
import sys
import array

import OpenEXR
import Imath

for path in sys.argv[1:]:
    f = OpenEXR.InputFile(path)
    h = f.header()
    dw = h["dataWindow"]
    w, hh = dw.max.x - dw.min.x + 1, dw.max.y - dw.min.y + 1
    print("== %s  %dx%d  compression=%s" % (path, w, hh, h.get("compression")))
    for name in sorted(h["channels"]):
        ch = h["channels"][name]
        raw = f.channel(name, Imath.PixelType(Imath.PixelType.FLOAT))
        a = array.array("f", raw)
        print("   %-32s %-6s centre=%g  max=%g" % (name, str(ch.type), a[(hh // 2) * w + w // 2], max(a)))
    extra = [k for k in h if k not in ("channels", "dataWindow", "displayWindow", "compression",
                                       "lineOrder", "pixelAspectRatio", "screenWindowCenter",
                                       "screenWindowWidth")]
    for k in extra:
        print("   meta %s = %s" % (k, str(h[k])[:100]))
