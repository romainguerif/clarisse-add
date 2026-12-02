"""Installe ClarisseAdd dans le shelf de Clarisse.

    python install.py                 # installe pour la version la plus recente
    python install.py --version 5.0   # cible une version precise
    python install.py --check         # diagnostic, n'ecrit rien
    python install.py --repair-kit    # retire du shelf les entrees mortes du kit
    python install.py --no-luxcore    # shelf seul, sans la partie LuxCore

S'execute avec n'importe quel Python 3, hors de Clarisse : il n'ecrit qu'un
fichier de configuration.  Clarisse doit etre ferme, sinon il reecrira son
``shelf.cfg`` en quittant et effacera l'installation.

Ce que fait l'installeur :

1. genere un stub d'entree par outil dans ``clarisse_add/entry/`` ;
2. remplace les categories ``ClarisseAdd*`` du ``shelf.cfg`` utilisateur, en
   laissant intact tout le reste du fichier ;
3. sauvegarde l'ancien ``shelf.cfg`` a cote, horodate ;
4. partie LuxCore (``luxcore/install_luxcore.py``) : Python du serveur (>= 3.10
   avec pip), ``pyluxcore``/``numpy``/``OpenEXR``, reglage
   ``%APPDATA%/Isotropix/Clarisse/clarisse_add_luxcore.json`` lu par LayerLux,
   pre-remplissage du cache des noyaux GPU en arriere-plan ;
5. construit les modules C++ manquants ou perimes (``native/build.py``).

Refuse de tourner si Clarisse est ouvert (code 5). Idempotent : relancer ne
refait que ce qui manque. Codes : 0 tout est en place, 1 Clarisse introuvable,
2 pas de Python pour LuxCore, 3 pyluxcore non installe (hors ligne ?),
4 module(s) C++ en echec, 5 Clarisse ouvert.
"""

from __future__ import print_function

import argparse
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from clarisse_add import __version__, manifest  # noqa: E402
from clarisse_add.core import paths, shelf, startup  # noqa: E402
from clarisse_add.presets import catalog  # noqa: E402
from luxcore import install_luxcore  # noqa: E402


def check():
    """Diagnostic : ce que l'installeur voit de la machine."""
    print("ClarisseAdd %s" % __version__)
    print("  addon      : %s" % paths.ADDON_ROOT)
    print("  presets    : %s" % paths.PRESETS_DIR)
    print("  icones     : %s" % paths.ICONS_DIR)

    applications = paths.installed_applications()
    if applications:
        for version in sorted(applications, reverse=True):
            print("  installe   : Clarisse %s -> %s" % (version, applications[version]))
    else:
        print("  ! aucune installation de Clarisse trouvee sur le disque")

    versions = paths.installed_config_versions()
    if not versions:
        print("  ! aucun dossier de configuration Clarisse trouve dans %s"
              % paths.user_config_root())
        return 1

    print("  configs    : %s" % ", ".join(versions))
    for version in versions:
        config = paths.shelf_config(version)
        state = "present" if os.path.isfile(config) else "absent (sera cree)"
        orphan = "" if version in applications else "  <- application absente"
        print("    %-5s %s  [%s]%s" % (version, config, state, orphan))
        dead = _dead_shelf_entries(config)
        if dead:
            print("           %d entree(s) de shelf pointant vers un script "
                  "inexistant" % len(dead))

    target = choose_version(applications, versions)
    if target:
        print("  cible      : %s (par defaut)" % target)

    tools = manifest.all_tools()
    presets = catalog.entries()
    print("  outils     : %d dans %d categories"
          % (len(tools), len(manifest.categories())))
    print("  presets    : %d (%d avec bouton dedie, %d parametrables)"
          % (len(presets),
             sum(1 for entry in presets if entry.shelf),
             sum(1 for entry in presets if entry.parameters)))

    absent = [entry for entry in presets if not entry.exists()]
    if absent:
        print("  ! %d preset(s) dont le .project est introuvable : %s"
              % (len(absent), ", ".join(entry.id for entry in absent)))

    missing_icons = [tool for tool in tools if not paths.icon(tool.icon)]
    if missing_icons:
        print("  i %d outil(s) sans icone (le titre sera affiche a la place)"
              % len(missing_icons))
    print("")
    install_luxcore.check()
    return 0


def choose_version(applications, config_versions):
    """La version a cibler par defaut.

    On privilegie une version dont **l'application** est installee : un dossier
    de configuration seul ne prouve rien.  Sur cette machine, la config 5.5
    existe alors que seul Clarisse 5.0 SP14 est installe -- s'aligner sur le
    numero le plus eleve reviendrait a ecrire un shelf que rien ne lira.
    """
    usable = [version for version in config_versions if version in applications]
    if usable:
        return usable[0]
    if applications:
        # L'application est la, mais elle n'a pas encore de configuration :
        # elle sera creee au premier lancement, et le shelf l'attend deja.
        return sorted(applications, reverse=True)[0]
    return config_versions[0] if config_versions else None


def _dead_shelf_entries(config_path):
    """Entrees de shelf dont le ``script_filename`` n'existe pas.

    C'est le symptome typique d'une installation du Survival Kit faite avec un
    Python puis desinstallee : le shelf garde des boutons qui ne font rien.
    """
    if not os.path.isfile(config_path):
        return []
    from clarisse_add.core import project_file

    with io.open(config_path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    try:
        parsed = project_file.parse_string(text)
    except project_file.ParseError:
        return []

    dead = []
    for node in parsed.iter_objects(skip_embedded=False):
        if node.class_name != "shelf_item":
            continue
        script = node.get("script_filename", "")
        if script and not os.path.isfile(script):
            dead.append((node.get("title", "?"), script))
    return dead


def repair_kit(version):
    """Retire du shelf les boutons dont le script n'existe plus.

    Sur cette machine, treize des dix-neuf boutons du Survival Kit pointaient
    vers un ``site-packages`` de Python 3.10 qui n'a jamais contenu le kit.
    L'addon embarque desormais sa propre copie ; ces entrees mortes n'ont plus
    de raison d'etre.
    """
    config = paths.shelf_config(version)
    dead = _dead_shelf_entries(config)
    if not dead:
        print("Aucune entree morte dans %s" % config)
        return 0

    print("%d entree(s) morte(s) dans %s :" % (len(dead), config))
    for title, script in dead:
        print("  %-34s -> %s" % (title, script))

    answer = raw_input_compat(
        "Les supprimer ? Une sauvegarde est faite. [o/N] "
    ).strip().lower()
    if answer not in ("o", "oui", "y", "yes"):
        print("Annule.")
        return 0

    from clarisse_add.core import project_file

    with io.open(config, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    parsed = project_file.parse_string(text)

    dropped = set()
    for node in parsed.iter_objects(skip_embedded=False):
        if node.class_name != "shelf_item":
            continue
        script = node.get("script_filename", "")
        if script and not os.path.isfile(script):
            dropped.update(range(node.line, node.end_line + 1))

    shelf.backup(config)
    lines = [line for number, line in enumerate(text.splitlines(), start=1)
             if number not in dropped]
    with io.open(config, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("%d entree(s) supprimee(s)." % len(dead))
    return 0


def raw_input_compat(prompt):
    try:
        return input(prompt)
    except EOFError:
        return ""


def install(version, slot, luxcore=True, build="auto", prefill=True):
    tools = manifest.all_tools()

    written = shelf.write_entry_scripts(tools)
    pruned = shelf.prune_entry_scripts(tools)
    print("Stubs : %d ecrits, %d obsoletes supprimes (%s)"
          % (written, pruned, paths.ENTRY_DIR))

    config = paths.shelf_config(version)
    report = shelf.install(
        tools, config, manifest.PREFIX, slot=slot,
        select_category=manifest.CATEGORY_MAIN,
    )

    print("Shelf : %s" % config)
    if report["created"]:
        print("  fichier cree")
    if report["backup"]:
        print("  sauvegarde : %s" % os.path.basename(report["backup"]))
    if report["replaced"]:
        print("  %d categorie(s) ClarisseAdd remplacee(s)" % report["replaced"])
    print("  %d bouton(s) dans %d categorie(s), slot %d"
          % (report["items"], report["categories"], slot))
    # Chargement automatique des modules C++.
    #
    # Clarisse ne balaye ses modules qu'au demarrage, et aucune variable
    # d'environnement ne permet de lui en indiquer d'autres. On passe donc par
    # CLARISSE_STARTUP_SCRIPT, qui est reconnue, et dont le script appelle
    # scan_modules. Sans ca, il faudrait cliquer un bouton a chaque session.
    env_file = paths.clarisse_env_file(version)
    hook = startup.write_hook(os.path.dirname(env_file))
    changed, saved = startup.enable(env_file, hook)
    print("")
    print("Demarrage : %s" % env_file)
    print("  lanceur : %s" % os.path.basename(hook))
    if changed:
        print("  script de demarrage ajoute")
        if saved:
            print("  sauvegarde : %s" % os.path.basename(saved))
    else:
        print("  deja en place")
    libraries = _native_libraries()
    if libraries:
        print("  %d module(s) C++ seront charges : %s"
              % (len(libraries), ", ".join(libraries)))
    else:
        print("  aucun module C++ compile pour l'instant "
              "(voir native/README.md)")

    code = 0
    print("")
    if luxcore:
        code = install_luxcore.install(build=build, prefill=prefill)
    else:
        print("LuxCore : saute (--no-luxcore) ; modules C++ :")
        failed = install_luxcore.build_native(build)
        code = 4 if failed else 0
    libraries = _native_libraries()
    print("")
    print("%d module(s) C++ seront charges au demarrage de Clarisse." % len(libraries))
    print("")
    if code == 0:
        print("Termine. Lancez Clarisse : les onglets '%s...' sont dans le shelf."
              % manifest.PREFIX)
    else:
        print("Termine avec des reserves (code %d, voir ci-dessus). Le shelf et ce qui "
              "a reussi sont en place ; relancer l'installation apres correction." % code)
    return code


def _native_libraries():
    """Les bibliotheques presentes dans native/build, sans importer Clarisse."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "native", "build")
    if not os.path.isdir(folder):
        return []
    return sorted(name for name in os.listdir(folder) if name.endswith(".dll"))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Installe ClarisseAdd dans le shelf de Clarisse.",
    )
    parser.add_argument("--version", dest="version",
                        help="version de Clarisse a cibler (ex. 5.0). "
                             "Par defaut, la plus recente trouvee.")
    parser.add_argument("--slot", type=int, default=shelf.DEFAULT_SLOT,
                        help="slot du shelf (0-7, defaut %d)" % shelf.DEFAULT_SLOT)
    parser.add_argument("--check", action="store_true",
                        help="diagnostic seul, n'ecrit rien")
    parser.add_argument("--repair-kit", action="store_true",
                        help="retire du shelf les boutons dont le script "
                             "n'existe plus")
    parser.add_argument("--no-luxcore", action="store_true",
                        help="n'installe pas la partie LuxCore")
    parser.add_argument("--build", choices=("auto", "plan", "skip"), default="auto",
                        help="modules C++ : construire ce qui manque (auto), "
                             "lister (plan) ou ne rien faire (skip)")
    parser.add_argument("--no-prefill", action="store_true",
                        help="ne pas pre-remplir le cache des noyaux GPU")
    args = parser.parse_args(argv)

    if args.check:
        return check()

    # Clarisse reecrit shelf.cfg et clarisse.env en quittant : installer pendant
    # qu'il tourne serait efface. Lecture seule de la liste des processus.
    if install_luxcore.clarisse_running():
        print("Clarisse est ouvert : fermez-le puis relancez l'installation.")
        return 5

    applications = paths.installed_applications()
    versions = paths.installed_config_versions()

    if args.version:
        version = args.version
        if version not in versions:
            print("Attention : aucun dossier de configuration pour Clarisse %s. "
                  "Il sera cree." % version)
        if applications and version not in applications:
            print("Attention : Clarisse %s n'est pas installe sur cette machine "
                  "(trouve : %s)." % (version, ", ".join(sorted(applications))))
    else:
        version = choose_version(applications, versions)
        if version is None:
            print("Aucune installation de Clarisse detectee. Precisez --version.")
            return 1
        ignored = [item for item in versions if item != version]
        if ignored:
            print("Cible : Clarisse %s. Ignore : %s (configuration presente, "
                  "application absente)." % (version, ", ".join(ignored)))

    if args.repair_kit:
        return repair_kit(version)

    if not 0 <= args.slot <= 7:
        print("Le slot doit etre compris entre 0 et 7.")
        return 1

    return install(version, args.slot, luxcore=not args.no_luxcore, build=args.build,
                   prefill=not args.no_prefill)


if __name__ == "__main__":
    sys.exit(main())
