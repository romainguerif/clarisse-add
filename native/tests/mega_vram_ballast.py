# -*- coding: utf-8 -*-
"""Banc mega-scenes : lest de VRAM, pour simuler une carte pleine sans scene de
24 Go. Reserve de la memoire GPU par l'API driver CUDA (nvcuda.dll, ctypes)
jusqu'a ne laisser que <libre_mb> Mo libres, tient <secondes>, puis rend tout.

    python tests/mega_vram_ballast.py <libre_mb> <secondes>

Ecrit « LEST <n> Mo » sur stdout une fois la reservation faite.
"""
import ctypes
import sys
import time

free_target = int(sys.argv[1]) * 1048576
hold = float(sys.argv[2])
cu = ctypes.WinDLL("nvcuda.dll")
assert cu.cuInit(0) == 0
dev = ctypes.c_int()
assert cu.cuDeviceGet(ctypes.byref(dev), 0) == 0
ctx = ctypes.c_void_p()
assert cu.cuCtxCreate_v2(ctypes.byref(ctx), 0, dev) == 0
free, total = ctypes.c_size_t(), ctypes.c_size_t()
cu.cuMemGetInfo_v2(ctypes.byref(free), ctypes.byref(total))
ptrs = []
chunk = 256 * 1048576
while free.value > free_target + chunk:
    p = ctypes.c_uint64()
    if cu.cuMemAlloc_v2(ctypes.byref(p), ctypes.c_size_t(chunk)) != 0:
        break
    ptrs.append(p)
    cu.cuMemGetInfo_v2(ctypes.byref(free), ctypes.byref(total))
print("LEST %d Mo, libres %d Mo" % (len(ptrs) * 256, free.value // 1048576), flush=True)
time.sleep(hold)
for p in ptrs:
    cu.cuMemFree_v2(p)
cu.cuCtxDestroy_v2(ctx)
