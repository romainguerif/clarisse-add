"""Pre-remplit le cache des noyaux GPU de LuxCore pour le serveur du pont.

    python luxcore/server/prefill_cache.py [--cache-dir DOSSIER] [--no-seed] [--full]

A brancher dans install.py (session maitre). Sans ce passage, le premier rendu
d'une machine attend ~5 min par famille de noyaux (compilation NVRTC).

Ce que fait le script : il importe lux_server (meme redirection de TMP/TEMP vers
%LOCALAPPDATA%\\ClarisseAdd\\luxcore_kernel_cache, meme amorcage depuis l'ancien
cache), construit une petite scene (sol mat, sphere de verre, lumiere point) et
demarre, pour chacune des trois configurations reellement utilisees par le
serveur, une session 64x36 jusqu'a la 1re passe :
    1. RTPATHOCL            (interactif)
    2. PATHOCL              (final)
    3. PATHOCL + PhotonGI   (caustiques)
Les reglages viennent de LuxServer.config_props : ce sont exactement ceux du
serveur, donc les memes noyaux. --full appelle en plus pyluxcore.KernelCacheFill()
(toutes les combinaisons connues de LuxCore : beaucoup plus long, non mesure).

--cache-dir : autre dossier de cache (pour tester a froid) ; --no-seed : ne pas
recopier l'ancien cache de TEMP ; --log FICHIER : journal (en plus de stdout) ;
--timeout S : par configuration (defaut 900 s), au-dela le script s'arrete.

Pour l'installeur : aucune interaction (ni saisie, ni fenetre), sortie bornee
dans le temps, codes de sortie :
    0  les trois configurations ont leurs noyaux en cache
    1  au moins une configuration sans noyaux en cache a la fin
    2  pas de GPU utilisable ou LuxCore inutilisable (message sur stdout/journal)
    4  delai depasse (--timeout)
"""
import argparse
import os
import sys
import threading
import time

LOG = None


def say(*a):
    line = " ".join(str(x) for x in a)
    print(line, flush=True)
    if LOG:
        LOG.write(line + "\n")
        LOG.flush()


def watchdog(seconds, label):
    """Coupe le processus si une compilation de noyaux reste bloquee."""
    def fire():
        say("ECHEC : delai de %d s depasse pendant %s" % (seconds, label[0]))
        os._exit(4)
    t = threading.Timer(seconds, fire)
    t.daemon = True
    t.start()
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--no-seed", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--log", default=None)
    ap.add_argument("--timeout", type=float, default=900.0)
    a = ap.parse_args()
    global LOG
    if a.log:
        LOG = open(a.log, "w", encoding="utf-8")
    if a.cache_dir:
        os.environ["LUX_SERVER_KERNEL_CACHE"] = os.path.abspath(a.cache_dir)
    if a.no_seed:
        os.environ["LUX_SERVER_NO_SEED"] = "1"
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import lux_server as S   # redirige TMP/TEMP puis importe pyluxcore
    except Exception as e:  # noqa
        say("ECHEC : pyluxcore inutilisable (%s: %s)" % (type(e).__name__, e))
        os._exit(2)
    pyluxcore = S.pyluxcore
    say("cache :", S.KERNEL_CACHE, "| amorce :", S.KERNEL_SEEDED)

    srv = S.LuxServer(0, "prefill", 0)
    try:
        srv.init_luxcore()
    except Exception as e:  # noqa
        say("ECHEC : initialisation de LuxCore impossible (%s: %s)" % (type(e).__name__, e))
        os._exit(2)
    if not srv.gpu_ok:
        say("ECHEC : aucun GPU NVIDIA (CUDA) ni OpenCL utilisable : rien a pre-remplir "
            "(devices vus : %s)" % srv.devices)
        os._exit(2)
    srv.width, srv.height = 64, 36
    srv.new_scene()
    p = pyluxcore.Properties()
    p.SetFromString("""
        scene.materials.sol.type = matte
        scene.materials.sol.kd = 0.7 0.7 0.7
        scene.materials.verre.type = glass
        scene.materials.verre.kr = 1 1 1
        scene.materials.verre.kt = 1 1 1
        scene.materials.verre.interiorior = 1.5
        scene.lights.pl.type = point
        scene.lights.pl.position = -2 -1 3
        scene.lights.pl.gain = 50 50 50
        scene.camera.lookat.orig = 0 -5 2
        scene.camera.lookat.target = 0 0 0.3
    """)
    srv.scene.Parse(p)
    srv.scene.DefineMesh("m_sol", [(-5, -5, 0), (5, -5, 0), (5, 5, 0), (-5, 5, 0)],
                         [(0, 1, 2), (0, 2, 3)], None, None, None, None)
    # octaedre en guise de sphere : la geometrie ne change pas les noyaux
    pts = [(0.5, 0, 0.5), (-0.5, 0, 0.5), (0, 0.5, 0.5), (0, -0.5, 0.5), (0, 0, 1.0), (0, 0, 0.0)]
    tris = [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4), (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)]
    srv.scene.DefineMesh("m_verre", pts, tris, None, None, None, None)
    o = pyluxcore.Properties()
    o.SetFromString("""
        scene.objects.sol.shape = m_sol
        scene.objects.sol.material = sol
        scene.objects.verre.shape = m_verre
        scene.objects.verre.material = verre
    """)
    srv.scene.Parse(o)

    configs = [("RTPATHOCL interactif", "interactive", False),
               ("PATHOCL final", "final", False),
               ("PATHOCL + PhotonGI", "final", True)]
    ok_all = True
    current = ["demarrage"]
    for label, mode, pgi in configs:
        current[0] = label
        dog = watchdog(a.timeout, current)
        srv.mode = mode
        cfg = pyluxcore.RenderConfig(srv.config_props(pgi), srv.scene)
        before = bool(cfg.HasCachedKernels())
        t = time.perf_counter()
        sess = pyluxcore.RenderSession(cfg)
        sess.Start()
        t1 = time.perf_counter()
        while time.perf_counter() - t1 < 60:
            sess.UpdateStats()
            if sess.GetStats().Get("stats.renderengine.pass").GetInt() >= 1:
                break
            time.sleep(0.05)
        sess.Stop()
        after = bool(pyluxcore.RenderConfig(srv.config_props(pgi), srv.scene).HasCachedKernels())
        dog.cancel()
        ok_all &= after
        say("%-22s en cache avant : %-5s  apres : %-5s  (%.1f s)"
            % (label, before, after, time.perf_counter() - t))
    if a.full:
        t = time.perf_counter()
        pyluxcore.KernelCacheFill()
        say("KernelCacheFill() : %.1f s" % (time.perf_counter() - t))
    say("OK" if ok_all else "ECHEC : noyaux absents du cache")
    sys.stdout.flush()
    S.CLOSING[0] = True
    os._exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
