"""Baker une hierarchie piece par piece, chacune isolee des autres.

Clarisse sait deja baker dans l'espace UV, et bien : projection d'une haute
vers une basse definition, tuiles UDIM, AOV, dilatation des bords -- tout est
la, et le script livre avec le logiciel en fait deja la plus grande partie.

**Ce qui lui manque est une seule chose, et c'est celle qui fait mal : il ne
touche jamais a ce que le layer VOIT.** Quand il cuit la piece A, la piece B est
toujours dans la scene ; le rayon parti de A traverse et frappe B, et on
recupere l'empreinte du voisin dans sa texture. Le texte d'aide du logiciel le
dit lui-meme sans detour : la distance de projection est la *distance maximale
pour chercher une autre geometrie*. La haute definition, c'est tout ce qui
traine.

C'est pour ca qu'on doit tout separer a la main. Ailleurs, ce probleme a un nom
et une solution : le **groupe de bake**. Substance et Marmoset apparient les
pieces par leur nom -- suffixes `_low` et `_high` -- et, quand ils cuisent une
piece, les autres **ne sont simplement pas dans la structure d'acceleration**.
Ce n'est ni une distance bien reglee ni une ruse : c'est une partition.

Clarisse a tout ce qu'il faut pour la faire, et personne ne s'en sert : l'entree
`geometries` d'un Layer 3D est filtree sur `Group`, donc elle restreint ce que
le layer voit. Cet outil ne reecrit donc pas le baker -- il lui ajoute la
partition qui lui manque, et rien d'autre.

Trois pieges trouves en chemin, tous verifies par la mesure :

  - **Clarisse refuse silencieusement d'ecrire dans un attribut desactive.**
    Tant que ``enable_uv_bake`` vaut zero, tous les reglages du bake rejettent
    ce qu'on leur donne, sans un mot et sans erreur. On active donc en premier.
  - **La liste des matieres n'est dimensionnee qu'une fois la geometrie
    evaluee** : ses emplacements suivent les groupes de shading, qui n'existent
    pas avant.
  - Les modes de projection sont, dans l'ordre : *aucune*, *vers l'interieur*,
    *vers l'exterieur*, *les deux*. « Vers l'exterieur » lance le rayon **le
    long** de la normale -- c'est celui qui va chercher une haute definition
    posee au-dessus de la surface.
"""

import os

from ..core import log, scene, ui
from ..core.compat import get_ix


PROJECTION_MODES = [
    "Aucune -- cuire la piece elle-meme",
    "Vers l'interieur",
    "Vers l'exterieur -- chercher la haute definition",
    "Les deux",
]

PROJECTION_NORMALS = ["Plate", "Lissee"]

ISOLATION_MODES = [
    "Chaque piece seule",
    "Piece + sa haute definition, appariee par le nom",
    "Piece + tout ce qui est selectionne",
]


def run(payload=None):
    ix = get_ix()

    pieces = _collect(ix)
    if not pieces:
        ui.message(
            "Selectionnez les pieces a baker -- une geometrie, un groupe ou un "
            "combiner -- puis relancez l'outil.",
            "Bake par piece",
        )
        return False

    formats = _formats(ix)
    default_format = _index_of(formats, "exr")

    settings = ui.Form(
        "Bake par piece",
        [
            ui.Section("Ce qui reste visible pendant le bake"),
            ui.Choice("isolation", "Isolation", ISOLATION_MODES, default=1,
                      tooltip="C'est le seul reglage que Clarisse n'a pas. "
                              "Sans isolation, une piece imprime ses voisines."),
            ui.Text("low_suffix", "Suffixe basse definition", default="_low"),
            ui.Text("high_suffix", "Suffixe haute definition", default="_high"),

            ui.Section("Projection"),
            ui.Choice("projection", "Mode", PROJECTION_MODES, default=2),
            ui.Choice("normal", "Normale de depart", PROJECTION_NORMALS,
                      default=1,
                      tooltip="Lissee ferme les trous de projection aux aretes "
                              "dures ; plate donne moins de deformation."),
            ui.Number("offset", "Distance de depart", default=0.0, minimum=0.0,
                      tooltip="De combien le rayon part au-dessus de la "
                              "surface. C'est l'equivalent d'une cage, en "
                              "uniforme -- Clarisse n'accepte pas de cage "
                              "maillee."),
            ui.Number("distance", "Distance maximale", default=0.0, minimum=0.0,
                      tooltip="Zero veut dire infinie."),

            ui.Section("Sortie"),
            ui.Number("width", "Largeur", default=2048, minimum=16,
                      maximum=16384, integer=True),
            ui.Number("height", "Hauteur", default=2048, minimum=16,
                      maximum=16384, integer=True),
            ui.Number("padding", "Dilatation des bords", default=8, minimum=0,
                      maximum=512, integer=True,
                      tooltip="En pixels. Il en faut assez pour survivre au "
                              "plus petit mip qu'on utilisera : environ deux "
                              "puissance le nombre de niveaux."),
            ui.Toggle("udim", "Une image par tuile UDIM", default=True),
            ui.Choice("format", "Format", formats, default=default_format),
            ui.FilePath("directory", "Dossier", directory=True),
            ui.Text("pattern", "Nom du fichier",
                    default="<piece>.<UDIM>",
                    tooltip="<piece> et <UDIM> sont remplaces. L'extension "
                            "vient du format."),
            ui.Toggle("keep", "Garder la scene de travail", default=False,
                      tooltip="Pour inspecter ce qui a ete monte quand un bake "
                              "ne rend pas ce qu'on attend."),
        ],
        note="%d piece(s) a cuire." % len(pieces),
        accept_label="Baker",
    ).run()
    if settings is None:
        return False

    directory = (settings["directory"] or "").strip()
    if not directory:
        ui.message("Choisissez un dossier de sortie.", "Bake par piece")
        return False
    if not os.path.isdir(directory):
        try:
            os.makedirs(directory)
        except OSError as error:
            ui.message("Dossier impossible a creer :\n%s" % error,
                       "Bake par piece")
            return False

    return _bake_all(ix, pieces, settings, directory)


# --- ce qu'on bake ----------------------------------------------------------

def _collect(ix):
    """Les pieces a cuire, une par une, en depliant les agregats.

    Un combiner ou un groupe selectionne compte pour son contenu et non pour
    lui-meme : c'est ce qui permet de designer une hierarchie d'un seul clic."""
    pieces = []
    seen = set()

    def add(item):
        if item is None:
            return
        key = item.get_full_name()
        if key in seen:
            return
        seen.add(key)
        if not item.is_kindof("SceneObject"):
            return
        for holder, attribute in (("SceneObjectCombiner", "objects"),
                                  ("Group", "inclusion_items")):
            if item.is_kindof(holder):
                attr = item.get_attribute(attribute)
                if attr is not None and attr.get_value_count() > 0:
                    for i in range(attr.get_value_count()):
                        add(attr.get_object(i))
                    return
        pieces.append(item)

    for item in scene.selection():
        add(item)
    return pieces


def _geometry_of(obj):
    """Le maillage evalue, ou None. L'evaluer sert aussi a dimensionner les
    attributs qui dependent des groupes de shading."""
    module = obj.get_module()
    if module is None or not hasattr(module, "get_geometry"):
        return None
    try:
        return module.get_geometry()
    except Exception:
        return None


def _uv_tiles(obj):
    """Les tuiles UDIM qu'une piece occupe, lues sur sa dépliure.

    Rend une liste de (u, v, numero). La formule est celle de tout le monde :
    mille un, plus u, plus dix fois v -- dix colonnes au maximum par rangee."""
    mesh = _geometry_of(obj)
    if mesh is None or not hasattr(mesh, "get_uv_range"):
        return [(0, 0, 1001)]
    try:
        bounds = mesh.get_uv_range(0)
    except Exception:
        return [(0, 0, 1001)]

    import math
    min_u = int(max(0.0, math.floor(bounds[0])))
    min_v = int(max(0.0, math.floor(bounds[1])))
    max_u = int(max(1.0, math.ceil(bounds[2])))
    max_v = int(max(1.0, math.ceil(bounds[3])))

    tiles = []
    for v in range(min_v, max_v):
        for u in range(min_u, max_u):
            tiles.append((u, v, 1001 + u + 10 * v))
    return tiles or [(0, 0, 1001)]


def _match_high(ix, piece, low_suffix, high_suffix):
    """La haute definition d'une piece, cherchee par son nom.

    La convention est celle de Substance et de Marmoset : on remplace le
    suffixe de basse definition par celui de haute. Tout ce qui suit le suffixe
    compte comme une variante, si bien qu'une piece peut avoir plusieurs hautes
    definitions -- un corps et ses boulons."""
    name = piece.get_name()
    if low_suffix and name.endswith(low_suffix):
        base = name[:len(name) - len(low_suffix)]
    else:
        base = name
    wanted = base + high_suffix

    found = []
    root = ix.application.get_factory().get_root()
    for item in scene.iter_objects(root, kinds=("SceneObject",)):
        other = item.get_name()
        if other == wanted or other.startswith(wanted):
            found.append(item)
    return found


# --- le montage -------------------------------------------------------------

def _formats(ix):
    names = []
    try:
        for i in range(ix.api.ImageIOFileFormat.SAVE_COUNT):
            names.append(ix.api.ImageIOFileFormat.get_save_name(i))
    except Exception:
        names = ["exr"]
    return names or ["exr"]


def _index_of(names, wanted):
    for i, name in enumerate(names):
        if wanted in name.lower():
            return i
    return 0


def _reference_layer(ix):
    """Un Layer 3D deja monte dans la scene, pour reprendre son moteur, sa
    camera et ses lumieres au lieu d'en inventer."""
    root = ix.application.get_factory().get_root()
    for item in scene.iter_objects(root, kinds=("Image",)):
        layers = item.get_attribute("layers")
        if layers is None:
            continue
        for i in range(layers.get_value_count()):
            layer = layers.get_object(i)
            if layer is not None and layer.is_kindof("Layer3d"):
                return layer
    return None


def _build_stage(ix, context, settings):
    """L'image, le layer et le filtre de dilatation qui feront le bake.

    Rend aussi la liste de ce qui a ete cree, pour pouvoir le retirer apres."""
    made = []
    image = ix.cmds.CreateObject(scene.unique_name("bake_image", context),
                                 "Image", "Global", str(context))
    made.append(image)
    ix.cmds.SetValue(str(image) + ".resolution_mode", ["1"])
    ix.cmds.SetValues([str(image) + ".resolution[0]",
                       str(image) + ".resolution[1]"],
                      [str(int(settings["width"])), str(int(settings["height"]))])
    ix.cmds.SetValue(str(image) + ".resolution_multiplier", ["1"])

    ix.cmds.AddLayer(str(image) + ".layers", "Layer3d")
    layer = image.get_attribute("layers").get_object(0)

    source = _reference_layer(ix)
    if source is not None:
        for name in ("renderer", "active_camera", "lights", "shadows",
                     "raytracing", "global_illumination"):
            origin = source.get_attribute(name)
            target = layer.get_attribute(name)
            if origin is not None and target is not None:
                got = origin.get_object()
                if got is not None:
                    target.set_object(got)

    if layer.get_attribute("renderer").get_object() is None:
        renderer = ix.cmds.CreateObject(
            scene.unique_name("bake_renderer", context),
            "RendererRaytracer", "Global", str(context))
        layer.get_attribute("renderer").set_object(renderer)
        made.append(renderer)
    if layer.get_attribute("active_camera").get_object() is None:
        camera = ix.cmds.CreateObject(
            scene.unique_name("bake_camera", context),
            "CameraPerspective", "Global", str(context))
        layer.get_attribute("active_camera").set_object(camera)
        made.append(camera)

    padding = None
    if int(settings["padding"]) > 0:
        padding = ix.cmds.CreateObject(
            scene.unique_name("bake_padding", context),
            "ImageFilterUVEdgePadding", "Global", str(context))
        made.append(padding)
        ix.cmds.SetValue(str(padding) + ".pixel",
                         [str(int(settings["padding"]))])
        filters = layer.get_attribute("filters")
        filters.set_value_count(1)
        filters.set_object(padding, 0)

    # L'ordre compte : activer AVANT de regler. Un attribut desactive rejette
    # ce qu'on lui donne sans le moindre message.
    ix.cmds.SetValue(str(layer) + ".enable_uv_bake", ["1"])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_mode",
                     [str(int(settings["projection"]))])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_normal",
                     [str(int(settings["normal"]))])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_offset",
                     [str(float(settings["offset"]))])
    ix.cmds.SetValue(str(layer) + ".uv_bake_projection_distance",
                     [str(float(settings["distance"]))])

    return image, layer, made


def _isolate(layer, group, visible):
    """Le groupe de bake : la partition qui manque a Clarisse.

    On ne bricole pas la visibilite objet par objet -- on dit au layer ce
    qu'il a le droit de voir, et il ne voit que ca."""
    items = group.get_attribute("inclusion_items")
    items.set_value_count(len(visible))
    for i, item in enumerate(visible):
        items.set_object(item, i)
    layer.get_attribute("geometries").set_object(group)


# --- le rendu ---------------------------------------------------------------

def _render_and_save(ix, image, filename, fmt, lut):
    """Calculer l'image et l'ecrire. C'est la mecanique du script livre avec
    Clarisse, reprise telle quelle -- il n'existe aucune commande de rendu
    dans l'API, il faut demander le calcul puis attendre la fin."""
    quality = ix.api.ModuleImageQuality.QUALITY_FULL
    module = image.get_module()

    if module.is_image_dirty(quality):
        module.compute_image(quality, quality)
    while module.is_image_dirty(quality):
        ix.application.wait_for_events()
    while ix.application.is_evaluating():
        ix.application.wait_for_events()

    rendered = module.get_image(quality)
    if rendered is None:
        return False
    ix.save_image(rendered, filename, fmt, lut)
    return True


def _bake_all(ix, pieces, settings, directory):
    # Le decor se monte a la RACINE du projet, et c'est mesure, pas esthetique :
    # une image de bake rangee dans un sous-contexte rend du noir. Meme groupe,
    # meme geometrie, memes reglages -- seul le contexte change, et le resultat
    # passe de la bonne couleur a rien du tout. On ne sait pas pourquoi ; on
    # sait que ca se contourne en une ligne.
    context = "project:/"
    image, layer, made = _build_stage(ix, context, settings)
    group = ix.cmds.CreateObject(scene.unique_name("bake_group", context),
                                 "Group", "Global", context)
    temporary = made + [group]

    fmt = int(settings["format"])
    try:
        lut = ix.api.ColorIO.get_ROLE_SCENE_LINEAR()
    except Exception:
        lut = "linear"

    isolation = int(settings["isolation"])
    low_suffix = settings["low_suffix"].strip()
    high_suffix = settings["high_suffix"].strip()
    pattern = settings["pattern"].strip() or "<piece>.<UDIM>"
    # `ix.save_image` ajoute l'extension d'apres le format : l'ajouter ici
    # aussi donnait des noms comme « piece.1001.open.exr ».

    written = 0
    missing = []

    for piece in pieces:
        visible = [piece]
        if isolation == 1:
            high = _match_high(ix, piece, low_suffix, high_suffix)
            if high:
                visible.extend(high)
            else:
                missing.append(piece.get_name())
        elif isolation == 2:
            visible = list(pieces)

        _isolate(layer, group, visible)
        layer.get_attribute("uv_bake_geometry").set_object(piece)

        tiles = _uv_tiles(piece) if settings["udim"] else [(0, 0, 1001)]
        for u, v, udim in tiles:
            uv_range = layer.get_attribute("uv_bake_range")
            uv_range.set_double(float(u), 0)
            uv_range.set_double(float(v), 1)
            uv_range.set_double(float(u + 1), 2)
            uv_range.set_double(float(v + 1), 3)

            name = pattern.replace("<piece>", piece.get_name())
            name = name.replace("<UDIM>", str(udim))
            filename = os.path.join(directory, name)

            log.info("bake : %s -> %s" % (piece.get_name(), filename))
            if _render_and_save(ix, image, filename, fmt, lut):
                written += 1

    if not settings["keep"]:
        try:
            ix.cmds.DeleteItems([str(item) for item in temporary])
        except Exception:
            log.warning("le decor de bake n'a pas pu etre supprime")

    report = "%d image(s) ecrite(s) dans\n%s" % (written, directory)
    if missing:
        report += ("\n\nSans haute definition appariee : %s.\nCes pieces ont "
                   "ete cuites seules." % ", ".join(sorted(set(missing))))
    ui.message(report, "Bake par piece")
    log.info("bake termine : %d image(s)" % written)
    return written > 0
