# -*- coding: utf-8 -*-
"""Banc « aucun orphelin » du layer LayerLux (production ready, critere 2).

Lance par `luxcore_layer_run.py --faults`. Monte un layer avec le faux
serveur, attend qu'il rende, ecrit le PID du serveur dans
<CLARISSE_ADD_OUT>/orphan_pid.txt, puis fait tourner l'application. Le
lanceur tue alors cnode BRUTALEMENT (taskkill /F, comme un plantage) et
verifie que le serveur meurt avec lui : c'est le Job Object
(KILL_ON_JOB_CLOSE) qui doit le faire, aucun destructeur n'a la main.
Python 3.7.
"""
import json
import os
import time
exec(open(os.path.join(os.environ["LUX_TESTS_DIR"], "luxcore_layer_common.py")).read())

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
FAKE_LOG = os.environ.get("CLARISSE_LUX_FAKE_LOG", "")
FULL = ix.api.ModuleImageQuality.QUALITY_FULL

cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", "project:/")
ball = ix.cmds.CreateObject("ball", "GeometryPolysphere", "Global", "project:/")
image = ix.cmds.CreateObject("img", "Image", "Global", "project:/")
layer = add_lux_layer(image)
layer.get_attribute("active_camera").set_object(cam)
mod = image.get_module()
mod.compute_image(FULL, FULL)

pid = None
end = time.time() + 60
while time.time() < end and pid is None:
    ix.application.wait_for_events()
    if mod.is_image_dirty(FULL):
        mod.compute_image(FULL, FULL)
    if os.path.isfile(FAKE_LOG) and " spp" in layer.get_attribute("server_state").get_string():
        with open(FAKE_LOG, "r", encoding="utf-8") as f:
            for line in f:
                e = json.loads(line)
                if e.get("event") == "listen":
                    pid = e["pid"]
with open(os.path.join(OUT, "orphan_pid.txt"), "w") as f:
    f.write(str(pid or 0))
print("LUXCHECK| serveur %s en route, en attente d'etre tue" % pid)
end = time.time() + 120
while time.time() < end:
    ix.application.wait_for_events()
