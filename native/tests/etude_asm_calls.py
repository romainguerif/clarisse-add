# -*- coding: utf-8 -*-
"""Sonde jetable (etude Render/AOV) : resout les cibles des `call` d'un listing
dumpbin -disasm d'une DLL Clarisse (imports via l'IAT, appels directs via les
exports de la DLL elle-meme). Python 3.13 + pefile.

    python etude_asm_calls.py <dll> <listing.asm>
"""
import re
import sys

import pefile

dll, asm = sys.argv[1], sys.argv[2]
pe = pefile.PE(dll, fast_load=False)
base = pe.OPTIONAL_HEADER.ImageBase
iat = {}
for entry in pe.DIRECTORY_ENTRY_IMPORT:
    for imp in entry.imports:
        name = imp.name.decode() if imp.name else "ord%d" % imp.ordinal
        iat[imp.address] = "%s!%s" % (entry.dll.decode(), name)
exports = {}
if hasattr(pe, "DIRECTORY_ENTRY_EXPORT"):
    for e in pe.DIRECTORY_ENTRY_EXPORT.symbols:
        if e.name:
            exports[base + e.address] = e.name.decode()

for line in open(asm, encoding="mbcs", errors="replace"):
    m = re.search(r"^\s*([0-9A-F]+): call\s+(.*)$", line)
    if not m:
        continue
    target = m.group(2).strip()
    name = target
    mi = re.search(r"\[([0-9A-F]+)h\]", target)
    if mi and "ptr [0" in target:
        name = iat.get(int(mi.group(1), 16), target)
    else:
        md = re.match(r"^([0-9A-F]+)$", target)
        if md:
            name = exports.get(int(md.group(1), 16), "interne " + target)
    print(m.group(1), name)
