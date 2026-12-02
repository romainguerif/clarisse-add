"""Banc de l'installation sans commande (barre « production ready », critere 3).

    python luxcore/tests/install_check.py

Clarisse doit etre ferme (le banc le verifie en lecture seule et s'arrete sinon).
Cas :
  1. install.py --check : diagnostic sans ecriture, code 0 ;
  2. Clarisse « ouvert » (simule : CLARISSE_ADD_FAKE_RUNNING=1) -> code 5, rien
     n'est ecrit (shelf.cfg, clarisse.env et reglage LuxCore inchanges) ;
  3. installation complete DEUX fois de suite (--build plan : les modules C++ en
     cours d'ecriture par d'autres sessions ne sont pas reconstruits ici) ->
     codes 0 et 0, meme shelf.cfg, meme reglage, paquets non retelecharges,
     pre-remplissage lance puis termine (journal « OK ») ;
  4. pyluxcore absent : un venv neuf (sans pyluxcore) et pip force hors ligne
     (PIP_NO_INDEX=1) -> code 3, message « pas d'acces a Internet », le reglage
     n'est PAS remplace par ce Python ;
  5. vraie construction d'un module (hello, sources « touchees ») par la boucle
     de install_luxcore -> DLL reconstruite, puis « a jour » au passage suivant ;
  6. module sans source .cpp (fiber_pull : chantier en pause, un .cid seul) ->
     « pas de source, ignore », code 0 en mode auto (pas de code 4).
Rien n'est telecharge : les paquets sont deja la (cas 3) ou pip est hors ligne (4).
"""
import glob
import io
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "luxcore"))
import install_luxcore as IL  # noqa: E402

PY = sys.executable
OUT = os.path.join(HERE, "out")
SCRATCH = os.path.join(OUT, "install_scratch")
CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print("[%s] %s %s" % ("OK" if ok else "ECHEC", name, detail), flush=True)


def run(args, env=None, timeout=1800):
    e = dict((k, v) for k, v in os.environ.items() if not k.upper().startswith("PYTHON"))
    if env:
        e.update(env)
    t = time.perf_counter()
    p = subprocess.run(args, cwd=REPO, env=e, capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout + p.stderr, time.perf_counter() - t


def read(path):
    if not os.path.isfile(path):
        return None
    with io.open(path, "rb") as f:
        return f.read()


def user_files():
    sys.path.insert(0, REPO)
    from clarisse_add.core import paths
    import install as INST
    v = INST.choose_version(paths.installed_applications(), paths.installed_config_versions())
    return [paths.shelf_config(v), paths.clarisse_env_file(v), IL.CONFIG_FILE]


def wait_prefill(tmax=900):
    t = time.perf_counter()
    while time.perf_counter() - t < tmax:
        pid = 0
        try:
            with open(IL.PREFILL_PID) as f:
                pid = int(f.read().strip() or 0)
        except (OSError, ValueError):
            pass
        if not pid or not IL.pid_alive(pid):
            break
        time.sleep(1)
    with io.open(IL.PREFILL_LOG, encoding="utf-8", errors="replace") as f:
        lines = [l.strip() for l in f if l.strip()]
    return lines[-1] if lines else "", time.perf_counter() - t


def main():
    os.makedirs(SCRATCH, exist_ok=True)
    if IL.clarisse_running():
        print("Clarisse est ouvert : banc annule (l'installation refuserait de toute facon).")
        return 1
    files = user_files()

    # 1. --check
    code, out, dt = run([PY, "install.py", "--check"])
    check("1. install.py --check", code == 0 and "Python du serveur" in out, "code %d en %.1f s" % (code, dt))

    # 2. Clarisse ouvert (simule)
    before = [read(f) for f in files]
    code, out, dt = run([PY, "install.py", "--build", "plan"], env={"CLARISSE_ADD_FAKE_RUNNING": "1"})
    after = [read(f) for f in files]
    check("2. Clarisse ouvert -> code 5, rien d'ecrit", code == 5 and before == after,
          "code %d ; %s" % (code, out.strip().splitlines()[-1:]))

    # 3. deux installations de suite
    codes, shelves, configs, outs, dts = [], [], [], [], []
    for i in range(2):
        code, out, dt = run([PY, "install.py", "--build", "plan"])
        codes.append(code)
        outs.append(out)
        dts.append(round(dt, 1))
        shelves.append(read(files[0]))
        configs.append(read(files[2]))
        if i == 0:
            last, waited = wait_prefill()
            check("3a. pre-remplissage en arriere-plan termine", last == "OK",
                  "derniere ligne du journal : %r (attente %.0f s)" % (last, waited))
    cfg = json.loads(configs[1].decode("utf-8")) if configs[1] else {}
    check("3b. deux installations -> codes 0 / 0", codes == [0, 0], "codes %s, durees %s s" % (codes, dts))
    check("3c. idempotente : meme shelf, meme reglage", shelves[0] == shelves[1] and configs[0] == configs[1],
          "shelf identique %s, reglage identique %s" % (shelves[0] == shelves[1], configs[0] == configs[1]))
    check("3d. 2e passage : rien de retelecharge, reglage deja a jour",
          "paquets deja installes" in outs[1] and "reglage deja a jour" in outs[1] and "pip install" not in outs[1], "")
    check("3e. reglage pour LayerLux", os.path.isfile(cfg.get("server_python", "")) and
          cfg.get("pyluxcore") == IL.PYLUXCORE_VERSION and os.path.isfile(cfg.get("server_script", "")),
          json.dumps({k: cfg.get(k) for k in ("server_python", "pyluxcore")}))

    # 4. pyluxcore absent, hors ligne
    venv = os.path.join(SCRATCH, "venv_sans_pyluxcore")
    if not os.path.isfile(os.path.join(venv, "Scripts", "python.exe")):
        code, out, dt = run([PY, "-m", "venv", venv], timeout=600)
    vpy = os.path.join(venv, "Scripts", "python.exe")
    cfg_before = read(IL.CONFIG_FILE)
    code, out, dt = run([PY, os.path.join("luxcore", "install_luxcore.py"), "--python", vpy,
                         "--build", "skip", "--no-prefill"], env={"PIP_NO_INDEX": "1"})
    check("4. pyluxcore absent + hors ligne -> code 3, message clair, reglage intact",
          code == 3 and "pas d'acces a Internet" in out and read(IL.CONFIG_FILE) == cfg_before,
          "code %d ; %s" % (code, [l for l in out.splitlines() if "!" in l][-1:]))

    # 5. vraie construction d'un module stable (hello)
    srcs = glob.glob(os.path.join(REPO, "native", "hello", "*.cpp"))
    now = time.time()
    for s in srcs:
        os.utime(s, (now, now))
    dll = os.path.join(REPO, "native", "build", "hello.dll")
    t0 = os.path.getmtime(dll) if os.path.isfile(dll) else 0
    code, out, dt = run([PY, os.path.join("luxcore", "install_luxcore.py"), "--build", "auto",
                         "--modules", "hello", "--no-prefill"], timeout=1200)
    rebuilt = os.path.isfile(dll) and os.path.getmtime(dll) > t0
    code2, out2, _ = run([PY, os.path.join("luxcore", "install_luxcore.py"), "--build", "auto",
                          "--modules", "hello", "--no-prefill"], timeout=1200)
    check("5. construction reelle (hello) puis « a jour »",
          code == 0 and rebuilt and "hello" in out and "a jour" in out2 and code2 == 0,
          "code %d en %.0f s, DLL refaite %s ; 2e passage code %d" % (code, dt, rebuilt, code2))

    # 6. module sans .cpp ignore (au lieu d'un echec de build a chaque installation)
    nocpp = [m for m in IL.native_modules()
             if not glob.glob(os.path.join(REPO, "native", m, "*.cpp")) and not IL.NOT_SHIPPED.search(m)]
    if nocpp:
        code, out, dt = run([PY, os.path.join("luxcore", "install_luxcore.py"), "--build", "auto",
                             "--modules"] + nocpp + ["--no-prefill"], timeout=600)
        check("6. module sans source (%s) -> ignore, code 0" % ", ".join(nocpp),
              code == 0 and all(("%-18s pas de source, ignore" % m) in out for m in nocpp),
              "code %d" % code)
    else:
        check("6. module sans source", True, "aucun dans native/ aujourd'hui (rien a verifier)")

    bad = [c for c in CHECKS if not c[1]]
    with open(os.path.join(OUT, "install_check.json"), "w", encoding="utf-8") as f:
        json.dump([{"check": n, "ok": o, "detail": d} for n, o, d in CHECKS], f, indent=1)
    print("%d controles, %d echecs" % (len(CHECKS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
