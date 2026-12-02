# -*- coding: utf-8 -*-
"""Table des materiaux et textures LuxCore exposes comme nodes Clarisse.

C'est la seule source de verite : `generate.py` en tire les CID, le registre
C++ et la table de la doc. Pour ajouter un type LuxCore, on ajoute une entree
ici et on relance le generateur -- jamais de CID ecrit a la main.

Proprietes relevees dans le source LuxCore (master, 2026-12) :
src/slg/scene/parsematerials.cpp et parsetextures.cpp. Les valeurs par defaut
sont celles de LuxCore sauf mention `# defaut ClarisseAdd`.

Une propriete s'ecrit P(nom_luxcore, genre, defaut, **options). Genres :

  col      couleur texturable          -> 3 valeurs, ou {"tex": id} si branchee
  flt      scalaire texturable         -> 1 valeur,  ou {"tex": id}
  texonly  entree texture seule        -> {"tex": id} si branchee, sinon OMISE
  colc     couleur constante           -> 3 valeurs
  dbl      scalaire constant           -> 1 valeur
  int      entier                      -> 1 valeur
  bool     booleen                     -> true/false
  str      chaine libre                -> chaine (omise si vide)
  enum     chaine parmi `choices`      -> chaine (omise si vide)
  file     fichier                     -> chaine (omise si vide)
  mat      reference a un LuxMaterial* -> {"mat": id} (omise si vide)
  d2/d16   tableau de 2 / 16 doubles   -> liste
"""

# --------------------------------------------------------------------------
# Outils de description
# --------------------------------------------------------------------------


def P(name, kind, default=None, **opts):
    d = dict(name=name, kind=kind, default=default)
    d.update(opts)
    return d


def enum(name, choices, default=None, **opts):
    return P(name, "enum", choices[0] if default is None else default,
             choices=choices, **opts)


# --------------------------------------------------------------------------
# Attributs communs a tous les materiaux (groupe lux_common)
# --------------------------------------------------------------------------

MATERIAL_COMMON = [
    # Attention : malgre son nom, `transparency` est une OPACITE dans LuxCore
    # (1 = opaque, 0 = invisible). Mesure du banc pyluxcore : avec 0, toute
    # sphere opaque disparaissait. Defaut ClarisseAdd = 1 (opaque).
    P("transparency.front", "col", (1, 1, 1),
      doc="OPACITE vue de face, malgre le nom LuxCore : 1 = opaque, 0 = invisible. Brancher une texture pour decouper (feuillage)."),
    P("transparency.back", "col", (1, 1, 1),
      doc="OPACITE vue de dos : 1 = opaque, 0 = invisible."),
    P("transparency.shadow", "colc", (0, 0, 0),
      doc="Transparence des ombres, active seulement avec transparency.shadowoverride."),
    P("transparency.shadowoverride", "bool", False),
    P("emission", "col", (0, 0, 0),
      doc="Couleur emise. Noir = pas d'emission."),
    P("emission.gain", "colc", (1, 1, 1)),
    P("emission.power", "dbl", 0.0, rng=(0, 1e6), ui=(0, 1000),
      doc="Puissance en watts (0 = ignore)."),
    P("emission.efficiency", "dbl", 0.0, rng=(0, 1e6), ui=(0, 100),
      doc="Rendement lumineux en lm/W (0 = ignore)."),
    P("emission.normalizebycolor", "bool", True),
    P("emission.gain.normalizebycolor", "bool", False),
    P("emission.theta", "dbl", 90.0, rng=(0, 90), ui=(0, 90),
      doc="Demi-angle d'ouverture de l'emission, en degres."),
    P("emission.id", "int", 0, doc="Groupe de lumiere (radiance group)."),
    P("emission.importance", "dbl", 1.0, rng=(0, 1e6), ui=(0, 10)),
    P("emission.temperature", "dbl", -1.0, rng=(-1, 1e6), ui=(-1, 12000),
      doc="Temperature de corps noir en kelvins (-1 = ignore)."),
    P("emission.temperature.normalize", "bool", False),
    enum("emission.directlightsampling.type", ["AUTO", "ENABLED", "DISABLED"]),
    P("emission.mapfile", "file", "", doc="Image d'emission (optionnelle)."),
    P("emission.iesfile", "file", "", doc="Profil IES (optionnel)."),
    P("bumptex", "texonly", None,
      doc="Texture de relief (hauteur). Brancher un LuxTexture*."),
    P("normaltex", "texonly", None,
      doc="Carte de normales : brancher un LuxTextureNormalmap. Ignore si bumptex est branche."),
    P("normaltex.scale", "dbl", 1.0, rng=(0, 100), ui=(0, 2)),
    P("bumpsamplingdistance", "dbl", 0.001, rng=(0, 1), ui=(0, 0.01)),
    P("id", "int", -1, omit=-1,
      doc="Identifiant de materiau (AOV MATERIAL_ID). -1 = laisser LuxCore choisir."),
    P("visibility.indirect.diffuse.enable", "bool", True),
    P("visibility.indirect.glossy.enable", "bool", True),
    P("visibility.indirect.specular.enable", "bool", True),
    P("shadowcatcher.enable", "bool", False),
    P("shadowcatcher.onlyinfinitelights", "bool", False),
    P("photongi.enable", "bool", True),
    P("holdout.enable", "bool", False),
]

# --------------------------------------------------------------------------
# Materiaux
# --------------------------------------------------------------------------
# preview : recette de l'approximation CPU (voir lux_runtime.cpp). Cles :
#   kind   DIFFUSE | GLOSSY | GLASS | MIRROR | METAL | DISNEY | NULL | MIX |
#          TWOSIDED | COATING | TRANSLUCENT
#   color  attribut de couleur de base     spec   couleur speculaire
#   rough  attribut de rugosite            metal  attribut metallic (disney)
#   amount attribut de melange (mix)       a, b   references de materiaux

METAL_PRESETS = ["", "aluminium", "amorphous carbon", "silver", "gold", "copper"]
CLOTH_PRESETS = ["denim", "silk_charmeuse", "silk_shantung", "cotton_twill",
                 "wool_gabardine", "polyester_lining_cloth"]
CARPAINT_PRESETS = ["", "ford f8", "polaris silber", "opel titan", "bmw339",
                    "2k acrylack", "white", "blue", "blue matte"]

FILM = [
    P("filmthickness", "flt", 0.0, rng=(0, 1e4), ui=(0, 1500),
      doc="Epaisseur du film mince en nanometres (0 = pas de film)."),
    P("filmior", "flt", 1.5, rng=(1, 10), ui=(1, 3)),
]

GLOSSY_TAIL = [
    P("ka", "col", (0, 0, 0), doc="Absorption de la couche."),
    P("d", "flt", 0.0, rng=(0, 100), ui=(0, 1), doc="Epaisseur de la couche absorbante."),
    P("index", "col", (0, 0, 0), doc="IOR de la couche (0 = utiliser ks)."),
    P("multibounce", "bool", False),
]

MATERIALS = [
    dict(type="matte", cls="Matte", doc="Diffus lambertien.",
         props=[P("kd", "col", (0.75, 0.75, 0.75), doc="Couleur diffuse.")],
         preview=dict(kind="DIFFUSE", color="kd")),
    dict(type="roughmatte", cls="Roughmatte", doc="Diffus Oren-Nayar.",
         props=[P("kd", "col", (0.75, 0.75, 0.75)),
                P("sigma", "flt", 0.0, rng=(0, 90), ui=(0, 45),
                  doc="Rugosite Oren-Nayar, en degres.")],  # defaut ClarisseAdd
         preview=dict(kind="DIFFUSE", color="kd")),
    dict(type="mattetranslucent", cls="Mattetranslucent", doc="Diffus translucide (feuilles, papier).",
         props=[P("kr", "col", (0.5, 0.5, 0.5), doc="Reflexion diffuse."),
                P("kt", "col", (0.5, 0.5, 0.5), doc="Transmission diffuse.")],
         preview=dict(kind="TRANSLUCENT", color="kr", spec="kt")),
    dict(type="roughmattetranslucent", cls="Roughmattetranslucent", doc="Diffus translucide Oren-Nayar.",
         props=[P("kr", "col", (0.5, 0.5, 0.5)), P("kt", "col", (0.5, 0.5, 0.5)),
                P("sigma", "flt", 0.0, rng=(0, 90), ui=(0, 45))],
         preview=dict(kind="TRANSLUCENT", color="kr", spec="kt")),
    dict(type="mirror", cls="Mirror", doc="Miroir parfait.",
         props=[P("kr", "col", (1, 1, 1))],
         preview=dict(kind="MIRROR", color="kr")),
    dict(type="glass", cls="Glass", doc="Verre lisse (refraction speculaire).",
         props=[P("kr", "col", (1, 1, 1), doc="Teinte de la reflexion."),
                P("kt", "col", (1, 1, 1), doc="Teinte de la transmission."),
                P("exteriorior", "flt", 1.0, rng=(0, 10), ui=(1, 3)),
                P("interiorior", "flt", 1.5, rng=(0, 10), ui=(1, 3)),
                P("cauchyb", "flt", 0.0, rng=(0, 1), ui=(0, 0.05),
                  doc="Dispersion (coefficient B de Cauchy, 0 = pas de dispersion).")] + FILM,
         preview=dict(kind="GLASS", color="kt", spec="kr")),
    dict(type="archglass", cls="Archglass", doc="Verre architectural (vitre mince, sans refraction).",
         props=[P("kr", "col", (1, 1, 1)), P("kt", "col", (1, 1, 1)),
                P("exteriorior", "flt", 1.0, rng=(0, 10), ui=(1, 3)),
                P("interiorior", "flt", 1.5, rng=(0, 10), ui=(1, 3))]  # defaut ClarisseAdd (LuxCore : 1.0)
         + FILM,
         preview=dict(kind="GLASS", color="kt", spec="kr")),
    dict(type="roughglass", cls="Roughglass", doc="Verre depoli.",
         props=[P("kr", "col", (1, 1, 1)), P("kt", "col", (1, 1, 1)),
                P("exteriorior", "flt", 1.0, rng=(0, 10), ui=(1, 3)),
                P("interiorior", "flt", 1.5, rng=(0, 10), ui=(1, 3)),
                P("uroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("vroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1))] + FILM,
         preview=dict(kind="GLASS", color="kt", spec="kr", rough="uroughness")),
    dict(type="glossy2", cls="Glossy2", doc="Plastique : diffus sous une couche brillante.",
         props=[P("kd", "col", (0.5, 0.5, 0.5)), P("ks", "col", (0.5, 0.5, 0.5)),
                P("uroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("vroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1))]
         + GLOSSY_TAIL + [P("doublesided", "bool", False)],
         preview=dict(kind="GLOSSY", color="kd", spec="ks", rough="uroughness")),
    dict(type="metal2", cls="Metal2", doc="Metal (preset, texture fresnel ou n/k).",
         props=[enum("preset", METAL_PRESETS, "aluminium",  # defaut ClarisseAdd (LuxCore : n/k)
                     doc="Metal predefini. Prioritaire sur fresnel et n/k quand il n'est pas vide."),
                P("fresnel", "texonly", None,
                  doc="Brancher un LuxTextureFresnelcolor / Fresnelconst / Fresnelpreset. Prioritaire sur n/k."),
                P("n", "col", (0.5, 0.5, 0.5), doc="Indice de refraction complexe, partie reelle."),
                P("k", "col", (0.5, 0.5, 0.5), doc="Indice de refraction complexe, extinction."),
                P("uroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("vroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1))],
         preview=dict(kind="METAL", rough="uroughness")),
    dict(type="velvet", cls="Velvet", doc="Velours.",
         props=[P("kd", "col", (0.5, 0.5, 0.5)),
                P("p1", "flt", -2.0, rng=(-100, 100), ui=(-10, 10)),
                P("p2", "flt", 20.0, rng=(-100, 100), ui=(-50, 50)),
                P("p3", "flt", 2.0, rng=(-100, 100), ui=(-10, 10)),
                P("thickness", "flt", 0.1, rng=(0, 1), ui=(0, 1))],
         preview=dict(kind="DIFFUSE", color="kd")),
    dict(type="cloth", cls="Cloth", doc="Tissu tisse (modele d'Irawan).",
         props=[enum("preset", CLOTH_PRESETS),
                P("weft_kd", "col", (0.5, 0.5, 0.5)), P("weft_ks", "col", (0.5, 0.5, 0.5)),
                P("warp_kd", "col", (0.5, 0.5, 0.5)), P("warp_ks", "col", (0.5, 0.5, 0.5)),
                P("repeat_u", "dbl", 100.0, rng=(0, 1e5), ui=(0, 1000)),
                P("repeat_v", "dbl", 100.0, rng=(0, 1e5), ui=(0, 1000))],
         preview=dict(kind="DIFFUSE", color="warp_kd")),
    dict(type="carpaint", cls="Carpaint", doc="Peinture automobile (3 lobes).",
         props=[enum("preset", CARPAINT_PRESETS, "polaris silber",  # defaut ClarisseAdd : visible d emblee
                     doc="Peinture predefinie (prioritaire). Vide = parametres kd, ks1..3, r1..3, m1..3 ci-dessous."),
                # valeurs de CarPaintMaterial::data[0] (ford f8)
                P("kd", "col", (0.0012, 0.0015, 0.0018)),
                P("ks1", "col", (0.0049, 0.0076, 0.0120)),
                P("ks2", "col", (0.0100, 0.0130, 0.0180)),
                P("ks3", "col", (0.0070, 0.0065, 0.0077)),
                P("r1", "flt", 0.15, rng=(0, 1), ui=(0, 1)),
                P("r2", "flt", 0.087, rng=(0, 1), ui=(0, 1)),
                P("r3", "flt", 0.90, rng=(0, 1), ui=(0, 1)),
                P("m1", "flt", 0.32, rng=(0, 1), ui=(0, 1)),
                P("m2", "flt", 0.11, rng=(0, 1), ui=(0, 1)),
                P("m3", "flt", 0.013, rng=(0, 1), ui=(0, 1)),
                P("ka", "col", (0, 0, 0)),
                P("d", "flt", 0.0, rng=(0, 100), ui=(0, 1))],
         preview=dict(kind="GLOSSY", color="kd", spec="ks1", rough="m1")),
    dict(type="glossytranslucent", cls="Glossytranslucent", doc="Glossy translucide, faces avant/arriere distinctes (_bf).",
         props=[P("kd", "col", (0.5, 0.5, 0.5)), P("kt", "col", (0.5, 0.5, 0.5)),
                P("ks", "col", (0.5, 0.5, 0.5)), P("ks_bf", "col", (0.5, 0.5, 0.5)),
                P("uroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("uroughness_bf", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("vroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("vroughness_bf", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("ka", "col", (0, 0, 0)), P("ka_bf", "col", (0, 0, 0)),
                P("d", "flt", 0.0, rng=(0, 100), ui=(0, 1)),
                P("d_bf", "flt", 0.0, rng=(0, 100), ui=(0, 1)),
                P("index", "col", (0, 0, 0)), P("index_bf", "col", (0, 0, 0)),
                P("multibounce", "bool", False), P("multibounce_bf", "bool", False)],
         preview=dict(kind="GLOSSY", color="kd", spec="ks", rough="uroughness")),
    dict(type="glossycoating", cls="Glossycoating", doc="Vernis brillant pose sur un autre materiau (base).",
         props=[P("base", "mat", None, doc="Materiau sous le vernis (un LuxMaterial*)."),
                P("ks", "col", (0.5, 0.5, 0.5)),
                P("uroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1)),
                P("vroughness", "flt", 0.1, rng=(0, 1), ui=(0, 1))] + GLOSSY_TAIL,
         preview=dict(kind="COATING", a="base", spec="ks", rough="uroughness")),
    dict(type="disney", cls="Disney", doc="Disney principled : le materiau a tout faire.",
         props=[P("basecolor", "col", (0.5, 0.5, 0.5)),
                P("subsurface", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("roughness", "flt", 0.2, rng=(0, 1), ui=(0, 1)),   # defaut ClarisseAdd (LuxCore : 0)
                P("metallic", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("specular", "flt", 0.5, rng=(0, 1), ui=(0, 1)),    # defaut ClarisseAdd (LuxCore : 0)
                P("speculartint", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("clearcoat", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("clearcoatgloss", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("anisotropic", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("sheen", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("sheentint", "flt", 0.0, rng=(0, 1), ui=(0, 1)),
                P("filmamount", "flt", 1.0, rng=(0, 1), ui=(0, 1))] + FILM,
         preview=dict(kind="DISNEY", color="basecolor", rough="roughness", metal="metallic")),
    dict(type="mix", cls="Mix", doc="Melange de deux materiaux LuxCore.",
         props=[P("material1", "mat", None), P("material2", "mat", None),
                P("amount", "flt", 0.5, rng=(0, 1), ui=(0, 1),
                  doc="0 = material1, 1 = material2.")],
         preview=dict(kind="MIX", a="material1", b="material2", amount="amount")),
    dict(type="twosided", cls="Twosided", doc="Un materiau par face.",
         props=[P("frontmaterial", "mat", None), P("backmaterial", "mat", None)],
         preview=dict(kind="TWOSIDED", a="frontmaterial", b="backmaterial")),
    dict(type="null", cls="Null", doc="Invisible (sert aux volumes et aux portails).",
         props=[],
         preview=dict(kind="NULL")),
]

# --------------------------------------------------------------------------
# Textures
# --------------------------------------------------------------------------
# base : "Texture" (pas de projection) ou "TextureSpatial" (projection Clarisse
# pour l'apercu CPU). mapping : "2d", "3d" ou None.
# preview : kind (voir lux_runtime.cpp) + attributs a, b, c, d, e.

MAPPING_2D = [
    P("mapping.type", "enum", "uvmapping2d", choices=["uvmapping2d"], hidden=True),
    P("mapping.uvindex", "int", 0),
    P("mapping.uvscale", "d2", (1, 1)),
    P("mapping.uvdelta", "d2", (0, 0)),
    P("mapping.rotation", "dbl", 0.0, rng=(-360, 360), ui=(-180, 180)),
    P("mapping.centerrotation", "bool", False),
]
MAPPING_3D = [
    enum("mapping.type", ["globalmapping3d", "localmapping3d", "uvmapping3d"]),
    P("mapping.uvindex", "int", 0, doc="Jeu d'UV (uvmapping3d seulement)."),
    P("mapping.transformation", "d16", (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1),
      doc="Matrice 4x4 ligne par ligne, appliquee au point avant evaluation."),
]

NOISE_BASIS = ["blender_original", "original_perlin", "improved_perlin",
               "voronoi_f1", "voronoi_f2", "voronoi_f3", "voronoi_f4",
               "voronoi_f2f1", "voronoi_crackle", "cell_noise"]
NOISE_TYPE = ["soft_noise", "hard_noise"]
BRIGHT_CONTRAST = [P("bright", "dbl", 1.0, rng=(0, 10), ui=(0, 2)),
                   P("contrast", "dbl", 1.0, rng=(0, 10), ui=(0, 2))]
NOISE_SIZE = P("noisesize", "dbl", 0.25, rng=(0, 100), ui=(0, 2))
NOISE_DEPTH = P("noisedepth", "int", 2, rng=(0, 25), ui=(0, 25))
TURB = P("turbulence", "dbl", 5.0, rng=(0, 200), ui=(0, 50))

T = "Texture"
TS = "TextureSpatial"


def tex(type_, cls, base, props, preview, mapping=None, doc="", out="color"):
    return dict(type=type_, cls=cls, base=base, props=props, preview=preview,
                mapping=mapping, doc=doc)


TEXTURES = [
    # --- constantes et image -------------------------------------------------
    tex("constfloat1", "Constfloat1", T, [P("value", "dbl", 1.0, rng=(-1e6, 1e6), ui=(0, 1))],
        dict(kind="CONST1", a="value"), doc="Scalaire constant."),
    tex("constfloat3", "Constfloat3", T, [P("value", "colc", (1, 1, 1))],
        dict(kind="CONST3", a="value"), doc="Couleur constante."),
    tex("imagemap", "Imagemap", TS,
        [P("file", "file", "", doc="Image (exr, png, jpg, tif, hdr...)."),
         P("gain", "dbl", 1.0, rng=(0, 1e4), ui=(0, 4)),
         P("gamma", "dbl", 2.2, rng=(0.01, 10), ui=(1, 2.2),
           doc="2.2 pour une image sRGB 8 bits, 1.0 pour une image lineaire (exr, hdr)."),
         enum("channel", ["default", "red", "green", "blue", "alpha", "mean",
                          "colored_mean", "rgb", "directx2opengl_normalmap"]),
         enum("wrap", ["repeat", "black", "white", "clamp"]),
         enum("storage", ["auto", "byte", "half", "float"]),
         P("randomizedtiling.enable", "bool", False)],
        dict(kind="IMAGEMAP", b="gain", c="gamma"), mapping="2d",  # file : lu par nom dans l instantane (M-8)
        doc="Image plaquee en UV."),
    # --- motifs 2D ------------------------------------------------------------
    tex("checkerboard2d", "Checkerboard2d", TS,
        [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (0, 0, 0))],
        dict(kind="CHECKER2D", a="texture1", b="texture2"), mapping="2d"),
    tex("dots", "Dots", TS,
        [P("inside", "col", (1, 1, 1)), P("outside", "col", (0, 0, 0))],
        dict(kind="DOTS", a="inside", b="outside"), mapping="2d"),
    tex("uv", "Uv", TS, [], dict(kind="UV"), mapping="2d",
        doc="Les coordonnees UV en couleur (R = u, G = v)."),
    tex("bombing", "Bombing", TS,
        [P("background", "col", (1, 1, 1)), P("bullet", "col", (1, 1, 1)),
         P("bullet.mask", "col", (0, 0, 0)),
         P("bullet.randomscale.range", "dbl", 0.25, rng=(0, 10), ui=(0, 1)),
         P("bullet.randomrotation.enable", "bool", True),
         P("bullet.count", "int", 1, rng=(1, 1000), ui=(1, 10))],
        dict(kind="PASS", a="background"), mapping="2d",
        doc="Semis aleatoire d'une image (bullet) sur un fond."),
    # --- motifs 3D ------------------------------------------------------------
    tex("checkerboard3d", "Checkerboard3d", TS,
        [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (0, 0, 0))],
        dict(kind="CHECKER3D", a="texture1", b="texture2"), mapping="3d"),
    tex("fbm", "Fbm", TS,
        [P("octaves", "int", 8, rng=(1, 29), ui=(1, 16)),
         P("roughness", "dbl", 0.5, rng=(0, 1), ui=(0, 1))],
        dict(kind="FBM", a="octaves", b="roughness"), mapping="3d"),
    tex("marble", "Marble", TS,
        [P("octaves", "int", 8, rng=(1, 29), ui=(1, 16)),
         P("roughness", "dbl", 0.5, rng=(0, 1), ui=(0, 1)),
         P("scale", "dbl", 1.0, rng=(0, 1e4), ui=(0, 10)),
         P("variation", "dbl", 0.2, rng=(0, 10), ui=(0, 1))],
        dict(kind="MARBLE", a="octaves", b="roughness", c="scale", d="variation"), mapping="3d"),
    tex("wrinkled", "Wrinkled", TS,
        [P("octaves", "int", 8, rng=(1, 29), ui=(1, 16)),
         P("roughness", "dbl", 0.5, rng=(0, 1), ui=(0, 1))],
        dict(kind="WRINKLED", a="octaves", b="roughness"), mapping="3d"),
    tex("windy", "Windy", TS, [], dict(kind="WINDY"), mapping="3d"),
    tex("brick", "Brick", TS,
        [P("bricktex", "col", (1, 1, 1)), P("mortartex", "col", (0.2, 0.2, 0.2)),
         P("brickmodtex", "col", (1, 1, 1)),
         P("brickmodbias", "dbl", 0.0, rng=(-1, 1), ui=(-1, 1)),
         enum("brickbond", ["running", "stacked", "flemish", "english",
                            "herringbone", "basket", "chain link"]),
         P("brickwidth", "dbl", 0.3, rng=(0, 1e3), ui=(0, 1)),
         P("brickheight", "dbl", 0.1, rng=(0, 1e3), ui=(0, 1)),
         P("brickdepth", "dbl", 0.15, rng=(0, 1e3), ui=(0, 1)),
         P("mortarsize", "dbl", 0.01, rng=(0, 1e3), ui=(0, 0.1)),
         P("brickrun", "dbl", 0.75, rng=(-10, 10), ui=(0, 1))],
        dict(kind="BRICK", a="bricktex", b="mortartex", c="brickwidth", d="brickheight", e="mortarsize"),
        mapping="3d"),
    tex("triplanar", "Triplanar", TS,
        [P("texture1", "col", (1, 1, 1), doc="Projection selon X."),
         P("texture2", "col", (1, 1, 1), doc="Projection selon Y."),
         P("texture3", "col", (1, 1, 1), doc="Projection selon Z."),
         P("uvlessbumpmap.enable", "bool", True)],
        dict(kind="AVG3", a="texture1", b="texture2", c="texture3"), mapping="3d"),
    # --- textures procedurales Blender ---------------------------------------
    tex("blender_blend", "BlenderBlend", TS,
        [enum("progressiontype", ["linear", "quadratic", "easing", "diagonal",
                                  "spherical", "halo", "radial"]),
         enum("direction", ["horizontal", "vertical"])] + BRIGHT_CONTRAST,
        dict(kind="BLEND"), mapping="3d"),
    tex("blender_clouds", "BlenderClouds", TS,
        [enum("noisetype", NOISE_TYPE), enum("noisebasis", NOISE_BASIS),
         NOISE_SIZE, NOISE_DEPTH] + BRIGHT_CONTRAST,
        dict(kind="BNOISE", a="noisesize", b="noisedepth"), mapping="3d"),
    tex("blender_distortednoise", "BlenderDistortednoise", TS,
        [enum("noise_distortion", NOISE_BASIS), enum("noisebasis", NOISE_BASIS),
         NOISE_SIZE, P("distortion", "dbl", 1.0, rng=(0, 100), ui=(0, 10))] + BRIGHT_CONTRAST,
        dict(kind="BNOISE", a="noisesize"), mapping="3d"),
    tex("blender_magic", "BlenderMagic", TS,
        [NOISE_DEPTH, TURB] + BRIGHT_CONTRAST,
        dict(kind="BNOISE"), mapping="3d"),
    tex("blender_marble", "BlenderMarble", TS,
        [enum("marbletype", ["soft", "sharp", "sharper"]), enum("noisebasis", NOISE_BASIS),
         enum("noisebasis2", ["sin", "saw", "tri"]), NOISE_DEPTH, NOISE_SIZE,
         enum("noisetype", NOISE_TYPE), TURB] + BRIGHT_CONTRAST,
        dict(kind="BMARBLE", c="noisesize"), mapping="3d"),
    tex("blender_musgrave", "BlenderMusgrave", TS,
        [enum("musgravetype", ["multifractal", "ridged_multifractal",
                               "hybrid_multifractal", "fBM", "hetero_terrain"]),
         enum("noisebasis", NOISE_BASIS),
         P("dimension", "dbl", 1.0, rng=(0, 10), ui=(0, 2)),
         P("intensity", "dbl", 1.0, rng=(0, 10), ui=(0, 2)),
         P("lacunarity", "dbl", 1.0, rng=(0, 10), ui=(0, 6)),
         P("offset", "dbl", 1.0, rng=(0, 10), ui=(0, 6)),
         P("gain", "dbl", 1.0, rng=(0, 10), ui=(0, 6)),
         P("octaves", "dbl", 2.0, rng=(0, 8), ui=(0, 8)), NOISE_SIZE] + BRIGHT_CONTRAST,
        dict(kind="BNOISE", a="noisesize"), mapping="3d"),
    tex("blender_noise", "BlenderNoise", T, [NOISE_DEPTH] + BRIGHT_CONTRAST,
        dict(kind="NEUTRAL"), doc="Bruit blanc (pas de projection)."),
    tex("blender_stucci", "BlenderStucci", TS,
        [enum("stuccitype", ["plastic", "wall_in", "wall_out"]), enum("noisebasis", NOISE_BASIS),
         enum("noisetype", NOISE_TYPE), NOISE_SIZE, TURB] + BRIGHT_CONTRAST,
        dict(kind="BNOISE", a="noisesize"), mapping="3d"),
    tex("blender_wood", "BlenderWood", TS,
        [enum("woodtype", ["bands", "rings", "bandnoise", "ringnoise"]),
         enum("noisebasis", NOISE_BASIS), enum("noisebasis2", ["sin", "saw", "tri"]),
         enum("noisetype", NOISE_TYPE), NOISE_SIZE, TURB] + BRIGHT_CONTRAST,
        dict(kind="WOOD", a="noisesize"), mapping="3d"),
    tex("blender_voronoi", "BlenderVoronoi", TS,
        [P("intensity", "dbl", 1.0, rng=(0, 10), ui=(0, 2)),
         P("exponent", "dbl", 2.0, rng=(0, 10), ui=(0, 4)),
         enum("distmetric", ["actual_distance", "distance_squared", "manhattan",
                             "chebychev", "minkovsky_half", "minkovsky_four", "minkovsky"]),
         P("w1", "dbl", 1.0, rng=(-2, 2), ui=(-2, 2)), P("w2", "dbl", 0.0, rng=(-2, 2), ui=(-2, 2)),
         P("w3", "dbl", 0.0, rng=(-2, 2), ui=(-2, 2)), P("w4", "dbl", 0.0, rng=(-2, 2), ui=(-2, 2)),
         NOISE_SIZE] + BRIGHT_CONTRAST,
        dict(kind="BNOISE", a="noisesize"), mapping="3d"),
    # --- math -----------------------------------------------------------------
    tex("scale", "Scale", T, [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (1, 1, 1))],
        dict(kind="MUL", a="texture1", b="texture2"), doc="texture1 x texture2."),
    tex("add", "Add", T, [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (1, 1, 1))],
        dict(kind="ADD", a="texture1", b="texture2")),
    tex("subtract", "Subtract", T, [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (1, 1, 1))],
        dict(kind="SUB", a="texture1", b="texture2")),
    tex("divide", "Divide", T, [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (1, 1, 1))],
        dict(kind="DIV", a="texture1", b="texture2")),
    tex("mix", "Mix", T,
        [P("amount", "flt", 0.5, rng=(0, 1), ui=(0, 1)),
         P("texture1", "col", (0, 0, 0)), P("texture2", "col", (1, 1, 1))],
        dict(kind="MIX", a="amount", b="texture1", c="texture2")),
    tex("power", "Power", T, [P("base", "col", (1, 1, 1)), P("exponent", "flt", 1.0, rng=(-100, 100), ui=(0, 4))],
        dict(kind="POW", a="base", b="exponent")),
    tex("abs", "Abs", T, [P("texture", "col", (1, 1, 1))], dict(kind="ABS", a="texture")),
    tex("clamp", "Clamp", T,
        [P("texture", "col", (1, 1, 1)), P("min", "dbl", 0.0), P("max", "dbl", 1.0)],  # defaut ClarisseAdd (max)
        dict(kind="CLAMP", a="texture", b="min", c="max")),
    tex("remap", "Remap", T,
        [P("value", "flt", 0.5), P("sourcemin", "flt", 0.0), P("sourcemax", "flt", 1.0),
         P("targetmin", "flt", 0.0), P("targetmax", "flt", 1.0)],
        dict(kind="REMAP", a="value", b="sourcemin", c="sourcemax", d="targetmin", e="targetmax")),
    tex("dotproduct", "Dotproduct", T, [P("texture1", "col", (1, 1, 1)), P("texture2", "col", (1, 1, 1))],
        dict(kind="DOT", a="texture1", b="texture2")),
    tex("lessthan", "Lessthan", T, [P("texture1", "flt", 1.0), P("texture2", "flt", 1.0)],
        dict(kind="LESS", a="texture1", b="texture2")),
    tex("greaterthan", "Greaterthan", T, [P("texture1", "flt", 1.0), P("texture2", "flt", 1.0)],
        dict(kind="GREATER", a="texture1", b="texture2")),
    tex("rounding", "Rounding", T, [P("texture", "col", (1, 1, 1)), P("increment", "flt", 0.5)],
        dict(kind="ROUND", a="texture", b="increment")),
    tex("modulo", "Modulo", T, [P("texture", "col", (1, 1, 1)), P("modulo", "flt", 0.5)],
        dict(kind="MOD", a="texture", b="modulo")),
    tex("makefloat3", "Makefloat3", T,
        [P("texture1", "flt", 1.0), P("texture2", "flt", 1.0), P("texture3", "flt", 1.0)],
        dict(kind="MAKE3", a="texture1", b="texture2", c="texture3")),
    tex("splitfloat3", "Splitfloat3", T,
        [P("texture", "col", (1, 1, 1)), P("channel", "int", 0, rng=(0, 2), ui=(0, 2))],
        dict(kind="SPLIT", a="texture", b="channel")),
    tex("bilerp", "Bilerp", T,
        [P("texture00", "col", (0, 0, 0)), P("texture01", "col", (1, 1, 1)),
         P("texture10", "col", (0, 0, 0)), P("texture11", "col", (1, 1, 1))],
        dict(kind="AVG4", a="texture00", b="texture01", c="texture10", d="texture11")),
    tex("random", "Random", T, [P("texture", "col", (1, 1, 1)), P("seed", "int", 0)],
        dict(kind="PASS", a="texture")),
    # --- couleur -------------------------------------------------------------
    tex("band", "Band", T,
        [enum("interpolation", ["linear", "cubic", "none"]),
         P("amount", "flt", 0.5, rng=(0, 1), ui=(0, 1)),
         P("offset0", "dbl", 0.0, rng=(0, 1), ui=(0, 1)), P("value0", "colc", (0, 0, 0)),
         P("offset1", "dbl", 1.0, rng=(0, 1), ui=(0, 1)), P("value1", "colc", (1, 1, 1))],
        dict(kind="BAND", a="amount", b="offset0", c="value0", d="offset1", e="value1"),
        doc="Degrade a deux cles (offset0/value0, offset1/value1)."),
    tex("hsv", "Hsv", T,
        [P("texture", "col", (1, 1, 1)), P("hue", "flt", 0.5, rng=(0, 1), ui=(0, 1)),
         P("saturation", "flt", 1.0, rng=(0, 10), ui=(0, 2)), P("value", "flt", 1.0, rng=(0, 10), ui=(0, 2))],
        dict(kind="HSV", a="texture", b="hue", c="saturation", d="value")),
    tex("brightcontrast", "Brightcontrast", T,
        [P("texture", "col", (1, 1, 1)), P("brightness", "flt", 0.0, rng=(-10, 10), ui=(-1, 1)),
         P("contrast", "flt", 0.0, rng=(-10, 10), ui=(-1, 1))],
        dict(kind="BRIGHTCONTRAST", a="texture", b="brightness", c="contrast")),
    tex("colordepth", "Colordepth", T,
        [P("kt", "col", (1, 1, 1)), P("depth", "dbl", 1.0, rng=(0, 1e4), ui=(0, 10))],
        dict(kind="PASS", a="kt"), doc="Couleur de transmission a une profondeur donnee (absorption)."),
    tex("blackbody", "Blackbody", T,
        [P("temperature", "dbl", 6500.0, rng=(0, 1e5), ui=(1000, 12000)),
         P("normalize", "bool", False)],
        dict(kind="BLACKBODY", a="temperature")),
    # --- fresnel (pour metal2.fresnel) ----------------------------------------
    tex("fresnelcolor", "Fresnelcolor", T, [P("kr", "col", (0.5, 0.5, 0.5))],
        dict(kind="PASS", a="kr"), doc="Fresnel d'un metal a partir de sa couleur."),
    tex("fresnelconst", "Fresnelconst", T, [P("n", "colc", (1, 1, 1)), P("k", "colc", (1, 1, 1))],
        dict(kind="FRESNELNK", a="n", b="k")),
    # fresnelpreset absent : sa propriete s'appelle `name`, mot reserve de
    # Clarisse (cmagen refuse l'attribut). `preset` de LuxMaterialMetal2 fait
    # la meme chose.
    # --- normales et relief ---------------------------------------------------
    tex("normalmap", "Normalmap", T,
        [P("texture", "col", (0.5, 0.5, 1.0), doc="Brancher un LuxTextureImagemap (gamma 1)."),
         P("scale", "dbl", 1.0, rng=(0, 100), ui=(0, 2))],
        dict(kind="PASS", a="texture"), doc="A brancher sur normaltex d'un materiau."),
    tex("distort", "Distort", T,
        [P("texture", "col", (0, 0, 0)), P("offset", "col", (0, 0, 0)),
         P("strength", "dbl", 1.0, rng=(0, 100), ui=(0, 2))],
        dict(kind="PASS", a="texture")),
    # --- donnees du point touche ---------------------------------------------
    tex("hitpointcolor", "Hitpointcolor", T, [P("dataindex", "int", 0)], dict(kind="NEUTRAL"),
        doc="Couleur de sommet du maillage."),
    tex("hitpointalpha", "Hitpointalpha", T, [P("dataindex", "int", 0)], dict(kind="NEUTRAL")),
    tex("hitpointgrey", "Hitpointgrey", T,
        [P("dataindex", "int", 0), P("channel", "int", -1, rng=(-1, 2), ui=(-1, 2))],
        dict(kind="NEUTRAL")),
    tex("wireframe", "Wireframe", T,
        [P("border", "col", (1, 1, 1)), P("inside", "col", (0, 0, 0)),
         P("width", "dbl", 0.0, rng=(0, 1e3), ui=(0, 0.1))],
        dict(kind="PASS", a="inside")),
    tex("objectid", "Objectid", T, [], dict(kind="NEUTRAL")),
    tex("objectidcolor", "Objectidcolor", T, [], dict(kind="NEUTRAL")),
    tex("objectidnormalized", "Objectidnormalized", T, [], dict(kind="NEUTRAL")),
    tex("position", "Position", T, [], dict(kind="NEUTRAL")),
    tex("shadingnormal", "Shadingnormal", T, [], dict(kind="NEUTRAL")),
]
