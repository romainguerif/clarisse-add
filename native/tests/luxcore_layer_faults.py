# -*- coding: utf-8 -*-
"""Banc de pannes du layer LayerLux (production ready, criteres 1, 2 et 7).

Lance par `luxcore_layer_run.py --faults`, avec le faux serveur. Python 3.7.
Chaque panne est provoquee pendant que le layer rend ; le banc verifie que
cnode survit, que le layer relance le serveur ou s'arrete proprement, et que
l'image dit ce qui se passe. Les images sont ecrites dans CLARISSE_ADD_OUT et
classees par le lanceur (ligne `LUXIMG| <nom> <attendu>`) :
  fake     l'image du faux serveur (quart haut rouge, fond bleute)
  message  fond sombre + texte clair : l'etat ecrit dans l'image
  finite   aucune valeur non finie

Le mode de panne du faux serveur passe par la variable
CLARISSE_LUX_FAKE_FAULT, lue au demarrage de CHAQUE serveur : la modifier ici
(os.environ -> putenv) vaut pour le prochain serveur que le layer lancera.
"""
import json
import os
import subprocess
import time

OUT = os.environ.get("CLARISSE_ADD_OUT", os.getcwd())
FAKE_LOG = os.environ.get("CLARISSE_LUX_FAKE_LOG", "")
W, H = 320, 180
FULL = ix.api.ModuleImageQuality.QUALITY_FULL
results = []


def say(text):
    print("LUXCHECK| " + text)


def verdict(ok, what):
    results.append(bool(ok))
    say("VERDICT %s : %s" % ("OK   " if ok else "ECHEC", what))


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        ix.application.wait_for_events()


def compute(image, timeout=5.0):
    mod = image.get_module()
    end = time.time() + timeout
    while mod.is_image_dirty(FULL) and time.time() < end:
        mod.compute_image(FULL, FULL)
        while ix.application.is_evaluating() and time.time() < end:
            ix.application.wait_for_events()
        ix.application.wait_for_events()
        if not mod.is_image_dirty(FULL):
            break
        time.sleep(0.02)
    return mod


def save(name, expect):
    mod = compute(image)
    handle = mod.get_image(FULL)
    ix.save_image(handle, os.path.join(OUT, name), 0, ix.api.ColorIO.get_ROLE_SCENE_LINEAR())
    print("LUXIMG| %s %s" % (name, expect))


def state():
    return layer.get_attribute("server_state").get_string()


def journal():
    if not os.path.isfile(FAKE_LOG):
        return []
    with open(FAKE_LOG, "r", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def pids():
    return [e["pid"] for e in journal() if e.get("event") == "listen"]


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], stdout=subprocess.PIPE).stdout
    return str(pid) in out.decode("mbcs", "replace")


def kill(pid):
    # Par PID, jamais par nom.
    subprocess.run(["taskkill", "/F", "/PID", str(pid)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def run_until(predicate, timeout):
    """Fait vivre l'application (minuteur, recalculs) jusqu'a predicate()."""
    mod = image.get_module()
    end = time.time() + timeout
    while time.time() < end:
        ix.application.wait_for_events()
        if mod.is_image_dirty(FULL):
            compute(image, 1.0)
        if predicate():
            return True
    return False


def rendering():
    return " spp" in state() and "image 0" not in state()


# --- scene -------------------------------------------------------------------
ctx = "project:/"
cam = ix.cmds.CreateObject("cam", "CameraPerspective", "Global", ctx)
ix.cmds.SetValues([str(cam) + ".translate[1]", str(cam) + ".translate[2]"], ["1", "6"])
ball = ix.cmds.CreateObject("ball", "GeometryPolysphere", "Global", ctx)
lamp = ix.cmds.CreateObject("lamp", "LightPhysicalSphere", "Global", ctx)
image = ix.cmds.CreateObject("img", "Image", "Global", ctx)
ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["2"])
pump(0.1)
res = image.get_attribute("resolution")
res.set_long(W, 0)
res.set_long(H, 1)
ix.cmds.AddLayer(str(image) + ".layers", "LayerLux")
layer = image.get_attribute("layers").get_object(0)
layer.get_attribute("active_camera").set_object(cam)
python = layer.get_attribute("server_python").get_string()
os.environ["CLARISSE_LUX_FAKE_FAULT"] = ""

# --- 1. depart normal ------------------------------------------------------------
say("--- 1. depart normal")
compute(image)
ok = run_until(rendering, 30)
verdict(ok, "le faux serveur rend : '%s'" % state())
save("f1_normal", "fake")

# --- 2. serveur tue en plein rendu ---------------------------------------------
say("--- 2. serveur tue en plein rendu (taskkill /F par PID)")
old = pids()[-1]
kill(old)
ok = run_until(lambda: len(pids()) >= 2 and rendering() and "relances : 1" in state(), 30)
new = pids()[-1]
verdict(ok and new != old and not alive(old),
        "relance automatique : pid %d -> %d, etat '%s'" % (old, new, state()))
save("f2_apres_kill", "fake")

# --- 3. serveur qui meurt a chaque demarrage -> abandon propre ------------------
say("--- 3. serveur qui meurt a chaque demarrage (python casse, port pris...)")
# Un reglage touche remet a zero le compteur de morts (sinon la mort de
# l'etape 2 compterait dans la fenetre de 60 s).
ix.cmds.SetValue(str(layer) + ".halt_spp", ["300"])
run_until(rendering, 10)
os.environ["CLARISSE_LUX_FAKE_FAULT"] = "exit_on_start"
n_before = len([e for e in journal() if e.get("fault") == "exit_on_start"])
kill(pids()[-1])
ok = run_until(lambda: "abandon" in state(), 40)
exits = len([e for e in journal() if e.get("fault") == "exit_on_start"]) - n_before
pump(3.0)   # plus aucune relance ne doit partir
exits_after = len([e for e in journal() if e.get("fault") == "exit_on_start"]) - n_before
verdict(ok and exits == 3 and exits_after == 3,
        "abandon apres 3 relances (%d demarrages rates, %d apres 3 s), etat '%s'" % (exits, exits_after, state()))
save("f3_abandon", "message")

# --- 4. un reglage touche relance ----------------------------------------------
say("--- 4. reprise : l'utilisateur touche un reglage")
os.environ["CLARISSE_LUX_FAKE_FAULT"] = ""
ix.cmds.SetValue(str(layer) + ".caustics", ["1"])
ok = run_until(rendering, 30)
verdict(ok, "relance apres changement de reglage : '%s'" % state())
save("f4_reprise", "fake")

# --- 5. interpreteur introuvable ------------------------------------------------
say("--- 5. interpreteur introuvable")
ix.cmds.SetValue(str(layer) + ".server_python", ["C:\\introuvable\\python.exe"])
ok = run_until(lambda: "introuvable" in state(), 15)
verdict(ok, "message clair : '%s'" % state())
save("f5_python_absent", "message")
ix.cmds.SetValue(str(layer) + ".server_python", [python])
ok = run_until(rendering, 30)
verdict(ok, "interpreteur remis, rendu repris : '%s'" % state())

# --- 6. image pleine de NaN et d'infinis -----------------------------------------
say("--- 6. le serveur publie des NaN et des infinis")
os.environ["CLARISSE_LUX_FAKE_FAULT"] = "nan"
n = len(pids())
kill(pids()[-1])
ok = run_until(lambda: len(pids()) > n and rendering(), 30)
pump(0.5)
verdict(ok, "rendu avec un serveur qui publie des NaN : '%s'" % state())
save("f6_nan", "finite")
os.environ["CLARISSE_LUX_FAKE_FAULT"] = ""
ix.cmds.SetValue(str(layer) + ".caustics", ["0"])     # remet le compteur de morts a zero

# --- 7. flux corrompu ---------------------------------------------------------------
say("--- 7. le serveur envoie une trame de taille absurde")
marker = os.path.join(OUT, "garbage_marker")
if os.path.exists(marker):
    os.remove(marker)
os.environ["CLARISSE_LUX_FAKE_FAULT"] = "garbage_once:" + marker
n = len(pids())
kill(pids()[-1])
ok = run_until(lambda: len(pids()) >= n + 2 and rendering(), 40)
garbage = [e for e in journal() if e.get("fault") == "garbage"]
verdict(ok and garbage, "trame corrompue -> lien coupe -> relance : %d serveurs de plus, '%s'"
        % (len(pids()) - n, state()))
os.environ["CLARISSE_LUX_FAKE_FAULT"] = ""

# --- 8. pas de camera ---------------------------------------------------------------
say("--- 8. aucune camera active")
layer.get_attribute("active_camera").set_object(None)
say("active_camera = %s" % layer.get_attribute("active_camera").get_object())
compute(image)
pump(0.5)
save("f8_sans_camera", "message")
verdict(True, "pas de plantage sans camera")
layer.get_attribute("active_camera").set_object(cam)

# --- 9. scene videe ---------------------------------------------------------------------
say("--- 9. scene videe (geometrie et lumiere supprimees)")
ix.cmds.DeleteItems([str(ball), str(lamp)])
ok = run_until(lambda: rendering(), 15)
pump(1.0)
deletes = [e for e in journal() if e.get("event") == "msg" and e.get("op") == "delete"]
verdict(ok and len(deletes) >= 2, "scene vide : %d delete recus, etat '%s'" % (len(deletes), state()))
save("f9_scene_vide", "fake")

# --- 10. destruction ----------------------------------------------------------------------
say("--- 10. destruction du layer")
last = pids()[-1]
ix.cmds.DeleteItems([str(image)])
pump(2.5)
verdict(not alive(last), "serveur %d termine a la destruction du layer" % last)
say("BILAN %d verdicts, %d echecs" % (len(results), results.count(False)))
