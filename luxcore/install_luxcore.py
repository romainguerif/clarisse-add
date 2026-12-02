# -*- coding: utf-8 -*-
"""Installe la partie LuxCore de ClarisseAdd (appele par install.py, ou seul).

    python luxcore/install_luxcore.py [--python CHEMIN] [--build auto|plan|skip]
                                      [--no-prefill] [--prefill-wait] [--check]

Fonctionne avec n'importe quel Python 3.6+ (celui qui lance install.py), et
pilote un AUTRE Python, celui du serveur LuxCore :

1. Python du serveur : --python, sinon le premier qui convient parmi le Python
   courant, le lanceur `py`, %LOCALAPPDATA%\\Programs\\Python\\Python3*, C:\\Python3*
   et le registre. Il faut >= 3.10, <= 3.13 (roues pyluxcore 2.11.2) et pip ;
   un candidat sans pip est repare par `ensurepip` (hors ligne) s'il n'y en a
   pas d'autre. On prefere celui ou pyluxcore 2.11.2 est deja installe.
2. `pip install pyluxcore==2.11.2 numpy OpenEXR` si un de ces modules manque
   (rien n'est telecharge s'ils sont tous la). Hors ligne : message clair.
3. Reglage lu par LayerLux / RendererLux :
   %APPDATA%\\Isotropix\\Clarisse\\clarisse_add_luxcore.json
   {"server_python", "server_script", "pyluxcore", "kernel_cache", ...}.
4. Pre-remplissage du cache des noyaux GPU (luxcore/server/prefill_cache.py) en
   ARRIERE-PLAN, journal %LOCALAPPDATA%\\ClarisseAdd\\prefill.log (la premiere fois
   ~5 min par moteur ; Clarisse peut etre lance pendant, le 1er rendu attendra).
   Un pre-remplissage deja en cours n'est pas relance.
5. Modules C++ : chaque dossier de native/ qui a un .cid est construit par
   native/build.py s'il n'a pas de DLL ou si une source est plus recente que sa
   DLL (--build auto) ; --build plan liste sans construire ; skip n'y touche pas.
   Les dossiers *_sonde, *_test, *_probe ne sont pas des modules livres.

Ne touche jamais a Clarisse ; refuse de tourner s'il est ouvert (il reecrirait
sa configuration en quittant). Idempotent : relancer ne refait que ce qui manque.

Codes de sortie : 0 tout est en place ; 2 pas de Python utilisable ;
3 pyluxcore/numpy absents et pip en echec (hors ligne ?) ; 4 module(s) C++ en
echec (le reste est installe) ; 5 Clarisse est ouvert.
"""
from __future__ import print_function

import datetime
import glob
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SERVER = os.path.join(HERE, "server", "lux_server.py")
PREFILL = os.path.join(HERE, "server", "prefill_cache.py")
NATIVE = os.path.join(REPO, "native")

PYLUXCORE_VERSION = "2.11.2"
REQUIRED = ["pyluxcore==%s" % PYLUXCORE_VERSION, "numpy", "OpenEXR"]
MIN_PY, MAX_PY = (3, 10), (3, 13)
NO_WINDOW = 0x08000000                 # CREATE_NO_WINDOW
DETACHED = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
NOT_SHIPPED = re.compile(r"(_sonde|_test|_probe)$")


def appdata(*parts):
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), *parts)


def localappdata(*parts):
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), *parts)


CONFIG_FILE = appdata("Isotropix", "Clarisse", "clarisse_add_luxcore.json")
PREFILL_LOG = localappdata("ClarisseAdd", "prefill.log")
PREFILL_PID = localappdata("ClarisseAdd", "prefill.pid")
KERNEL_CACHE = localappdata("ClarisseAdd", "luxcore_kernel_cache")


def say(msg=""):
    print(msg)
    sys.stdout.flush()


def run(cmd, timeout=600):
    """(code, sortie) sans fenetre ; environnement nettoye des PYTHON* herites
    (le Python 3.7 de Clarisse les pose et casserait un autre Python)."""
    env = dict((k, v) for k, v in os.environ.items() if not k.upper().startswith("PYTHON"))
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


# ---------------------------------------------------------------- Clarisse ouvert ?
def clarisse_running():
    """Lecture seule (tasklist) : on ne touche jamais au processus."""
    if os.environ.get("CLARISSE_ADD_FAKE_RUNNING") == "1":      # banc
        return True
    code, out = run(["tasklist", "/FI", "IMAGENAME eq clarisse.exe", "/NH"], timeout=30)
    return code == 0 and "clarisse.exe" in out.lower()


# ---------------------------------------------------------------- Python du serveur
def candidates():
    seen, out = set(), []

    def add(path):
        if not path:
            return
        path = os.path.normpath(path)
        key = path.lower()
        if key not in seen and os.path.isfile(path):
            seen.add(key)
            out.append(path)

    add(sys.executable)
    code, text = run(["py", "-0p"], timeout=30)
    if code == 0:
        for line in text.splitlines():
            m = re.search(r"([A-Za-z]:\\.*python(w)?\.exe)", line, re.I)
            if m:
                add(m.group(1).replace("pythonw.exe", "python.exe"))
    for pattern in (localappdata("Programs", "Python", "Python3*", "python.exe"),
                    r"C:\Python3*\python.exe", r"C:\Program Files\Python3*\python.exe"):
        for path in sorted(glob.glob(pattern), reverse=True):
            add(path)
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                base = winreg.OpenKey(root, r"Software\Python\PythonCore")
            except OSError:
                continue
            i = 0
            while True:
                try:
                    ver = winreg.EnumKey(base, i)
                except OSError:
                    break
                i += 1
                try:
                    k = winreg.OpenKey(base, ver + r"\InstallPath")
                    add(os.path.join(winreg.QueryValue(k, ""), "python.exe"))
                except OSError:
                    pass
    except ImportError:
        pass
    return out


PROBE = ("import sys, importlib.util as u, json\n"
         "m = {}\n"
         "for n in ('pip', 'pyluxcore', 'numpy', 'OpenEXR'):\n"
         "    m[n] = u.find_spec(n) is not None\n"
         "v = None\n"
         "try:\n"
         "    from importlib.metadata import version\n"
         "    v = version('pyluxcore')\n"
         "except Exception:\n"
         "    pass\n"
         "print(json.dumps({'ver': list(sys.version_info[:3]), 'mods': m, 'pyluxcore': v}))\n")


def probe(python):
    code, out = run([python, "-c", PROBE], timeout=60)
    if code != 0:
        return None
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def choose_python(forced=None):
    """(chemin, infos) du meilleur Python, ou (None, raison)."""
    paths = [forced] if forced else candidates()
    good = []
    for path in paths:
        info = probe(path)
        if not info:
            continue
        ver = tuple(info["ver"][:2])
        say("  Python %s : %s  pip=%s pyluxcore=%s" % (".".join(map(str, info["ver"])), path,
                                                       info["mods"]["pip"], info["pyluxcore"]))
        if MIN_PY <= ver <= MAX_PY:
            good.append((path, info))
    if not good:
        return None, ("aucun Python %d.%d a %d.%d trouve (pyluxcore %s n'existe que pour ces "
                      "versions). Installer Python 3.13 depuis python.org (case « Add to PATH »), "
                      "puis relancer l'installation." % (MIN_PY + MAX_PY + (PYLUXCORE_VERSION,)))
    # pyluxcore deja la (bonne version) > pip present > le plus recent
    good.sort(key=lambda g: (g[1]["pyluxcore"] == PYLUXCORE_VERSION, g[1]["mods"]["pip"],
                             tuple(g[1]["ver"])), reverse=True)
    path, info = good[0]
    if not info["mods"]["pip"]:
        say("  pip absent de %s : ensurepip (hors ligne)" % path)
        code, out = run([path, "-m", "ensurepip", "--upgrade"], timeout=300)
        info = probe(path) or info
        if not info["mods"]["pip"]:
            return None, "pip absent de %s et ensurepip en echec : %s" % (path, out.strip()[-300:])
    return path, info


def ensure_packages(python, info):
    missing = []
    if info["pyluxcore"] != PYLUXCORE_VERSION:
        missing.append("pyluxcore==%s" % PYLUXCORE_VERSION)
    for mod, req in (("numpy", "numpy"), ("OpenEXR", "OpenEXR")):
        if not info["mods"][mod]:
            missing.append(req)
    if not missing:
        say("  paquets deja installes : pyluxcore %s, numpy, OpenEXR" % info["pyluxcore"])
        return True, ""
    say("  pip install %s  (telechargement, ~1 min)" % " ".join(missing))
    code, out = run([python, "-m", "pip", "install", "--disable-pip-version-check",
                     "--no-input"] + missing, timeout=1800)
    after = probe(python) or {}
    ok = after.get("pyluxcore") == PYLUXCORE_VERSION and (after.get("mods") or {}).get("numpy")
    if ok:
        if not (after.get("mods") or {}).get("OpenEXR"):
            say("  ! OpenEXR absent : le rendu final sans Clarisse (write_exr) ne marchera pas")
        return True, ""
    low = out.lower()
    offline = any(k in low for k in ("no matching distribution", "could not find a version",
                                     "failed to establish", "getaddrinfo", "connection",
                                     "no-index", "temporary failure", "proxy"))
    why = ("pas d'acces a Internet (ou a pypi.org) : impossible de telecharger %s. Brancher le "
           "reseau puis relancer l'installation ; tout le reste est deja en place."
           % " ".join(missing)) if offline else ("pip a echoue : %s" % out.strip()[-500:])
    return False, why


# ---------------------------------------------------------------- reglage pour LayerLux
def write_config(python):
    data = {
        "server_python": python,
        "server_script": SERVER,
        "pyluxcore": PYLUXCORE_VERSION,
        "kernel_cache": KERNEL_CACHE,
        "prefill_log": PREFILL_LOG,
        "comment": "Ecrit par ClarisseAdd install.py. LayerLux/RendererLux lisent server_python "
                   "quand leur attribut server_python est vide ou a sa valeur par defaut.",
    }
    old = None
    if os.path.isfile(CONFIG_FILE):
        try:
            with io.open(CONFIG_FILE, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = None
    if old and all(old.get(k) == v for k, v in data.items()):
        say("  reglage deja a jour : %s" % CONFIG_FILE)
        return False
    data["installed"] = datetime.datetime.now().isoformat(timespec="seconds")
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    tmp = CONFIG_FILE + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_FILE)
    say("  reglage ecrit : %s" % CONFIG_FILE)
    return True


# ---------------------------------------------------------------- pre-remplissage
def pid_alive(pid):
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, int(pid))
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102
        finally:
            k32.CloseHandle(h)
    except Exception:  # noqa
        return False


def start_prefill(python, wait=False):
    os.makedirs(os.path.dirname(PREFILL_LOG), exist_ok=True)
    if os.path.isfile(PREFILL_PID):
        try:
            with open(PREFILL_PID) as f:
                pid = int(f.read().strip() or 0)
        except (OSError, ValueError):
            pid = 0
        if pid and pid_alive(pid):
            say("  pre-remplissage deja en cours (pid %d), journal : %s" % (pid, PREFILL_LOG))
            return pid
    env = dict((k, v) for k, v in os.environ.items() if not k.upper().startswith("PYTHON"))
    cmd = [python, PREFILL, "--log", PREFILL_LOG]
    if wait:
        code, out = run(cmd, timeout=3600)
        say("  pre-remplissage termine (code %d) : %s" % (code, out.strip().splitlines()[-1:]))
        return None
    proc = subprocess.Popen(cmd, cwd=REPO, env=env, creationflags=DETACHED | NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True)
    with open(PREFILL_PID, "w") as f:
        f.write(str(proc.pid))
    say("  pre-remplissage du cache GPU lance en arriere-plan (pid %d)" % proc.pid)
    say("    journal : %s  (premiere fois : ~5 min par moteur)" % PREFILL_LOG)
    return proc.pid


# ---------------------------------------------------------------- modules C++
def native_modules():
    mods = []
    for d in sorted(os.listdir(NATIVE)):
        full = os.path.join(NATIVE, d)
        if os.path.isdir(full) and glob.glob(os.path.join(full, "*.cid")):
            mods.append(d)
    return mods


def stale(module):
    dll = os.path.join(NATIVE, "build", module + ".dll")
    if not os.path.isfile(dll):
        return "pas de DLL"
    t = os.path.getmtime(dll)
    srcs = [p for ext in ("*.cpp", "*.h", "*.cid") for p in glob.glob(os.path.join(NATIVE, module, ext))]
    srcs += glob.glob(os.path.join(NATIVE, "common", "*.h"))
    newer = [p for p in srcs if os.path.getmtime(p) > t + 1]
    return ("%d source(s) plus recente(s)" % len(newer)) if newer else None


def build_native(mode, only=None):
    if mode == "skip":
        say("  construction des modules C++ : sautee (--build skip)")
        return []
    failed = []
    for m in native_modules():
        if only and m not in only:
            continue
        if NOT_SHIPPED.search(m):
            continue
        if not glob.glob(os.path.join(NATIVE, m, "*.cpp")):
            # chantier en pause (ex. fiber_pull : un .cid seul) : build.py echouerait
            say("  %-18s pas de source, ignore" % m)
            continue
        why = stale(m)
        if not why:
            say("  %-18s a jour" % m)
            continue
        if mode == "plan":
            say("  %-18s a construire (%s)" % (m, why))
            continue
        say("  %-18s construction (%s)..." % (m, why))
        code, out = run([sys.executable, os.path.join(NATIVE, "build.py"), m], timeout=900)
        if code == 0 and not stale(m):
            say("  %-18s OK" % m)
        else:
            failed.append(m)
            say("  %-18s ECHEC (code %d) : %s" % (m, code, out.strip()[-300:].replace("\n", " | ")))
    return failed


# ---------------------------------------------------------------- diagnostic
def check():
    say("LuxCore pour ClarisseAdd : diagnostic")
    path, info = choose_python()
    say("  Python du serveur : %s" % (path or info))
    if os.path.isfile(CONFIG_FILE):
        with io.open(CONFIG_FILE, encoding="utf-8") as f:
            say("  reglage : %s -> %s" % (CONFIG_FILE, json.load(f).get("server_python")))
    else:
        say("  reglage absent : %s" % CONFIG_FILE)
    n = len(glob.glob(os.path.join(KERNEL_CACHE, "luxcorerender.org", "**", "*"), recursive=True))
    say("  cache des noyaux : %s (%d fichiers)" % (KERNEL_CACHE, n))
    if os.path.isfile(PREFILL_LOG):
        with io.open(PREFILL_LOG, encoding="utf-8", errors="replace") as f:
            last = [l.strip() for l in f if l.strip()][-1:]
        say("  dernier pre-remplissage : %s" % (last[0] if last else "?"))
    build_native("plan")
    return 0


def install(python=None, build="auto", prefill=True, prefill_wait=False, only_modules=None):
    say("LuxCore (moteur GPU)")
    if clarisse_running():
        say("  ! Clarisse est ouvert : fermez-le puis relancez l'installation "
            "(il reecrirait sa configuration en quittant).")
        return 5
    path, info = choose_python(python)
    if not path:
        say("  ! " + info)
        return 2
    say("  Python du serveur retenu : %s" % path)
    ok, why = ensure_packages(path, info)
    if not ok:
        say("  ! " + why)
        # les modules C++ et le shelf restent utiles : on continue sans LuxCore
        failed = build_native(build, only_modules)
        return 3
    write_config(path)
    if prefill:
        start_prefill(path, wait=prefill_wait)
    failed = build_native(build, only_modules)
    if failed:
        say("  ! module(s) C++ en echec : %s (le reste est installe)" % ", ".join(failed))
        return 4
    say("  LuxCore pret.")
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Installe la partie LuxCore de ClarisseAdd.")
    ap.add_argument("--python", help="Python du serveur (sinon recherche automatique)")
    ap.add_argument("--build", choices=("auto", "plan", "skip"), default="auto")
    ap.add_argument("--modules", nargs="*", help="limiter la construction a ces modules")
    ap.add_argument("--no-prefill", action="store_true")
    ap.add_argument("--prefill-wait", action="store_true",
                    help="attendre la fin du pre-remplissage (sinon arriere-plan)")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        return check()
    return install(a.python, a.build, not a.no_prefill, a.prefill_wait, a.modules)


if __name__ == "__main__":
    sys.exit(main())
