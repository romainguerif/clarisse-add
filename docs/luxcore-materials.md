# Matériaux et textures LuxCore dans Clarisse (`Lux*`)

Les matériaux et textures de LuxCore existent comme **nodes Clarisse** : on les
crée, on les branche et on les règle dans le Shader Editor comme les nodes
natifs, et `LayerLux` les **transcrit** vers LuxCore sans rien interpréter
(principe « mirror, pas traduction », `docs/moteur-gpu.md` §4). Contrat :
`docs/contrat-pont-luxcore.md` §v2.2, complété par la demande du 2026-12-02 dans
`docs/contract-changes.md` (références `{"mat"}`, règles d'omission).

## Fichiers

| | |
|---|---|
| `native/luxcore_materials/lux_table.py` | **la seule source** : chaque type LuxCore, ses propriétés, défauts, plages, et la recette d'aperçu CPU |
| `native/luxcore_materials/generate.py` | produit les CID, `lux_registry.cpp`, `lux_nodes.json` et la table plus bas |
| `lux_mat_<type>.cid`, `lux_tex_<type>.cid` | générés, une classe Clarisse par type |
| `lux_registry.cpp` | généré : enregistrement de toutes les classes et recettes |
| `lux_runtime.h/.cpp` | écrit à la main : un module matériau et un module texture génériques, l'aperçu CPU |
| `lux_nodes.json` | généré : liste machine des classes, types et propriétés |
| `native/tests/luxcore_materials_check.py` / `_run.py` | banc cnode |

Ajouter un type : une entrée dans `lux_table.py`, puis

```
<python> native/luxcore_materials/generate.py
<python> native/build.py luxcore_materials
<python> native/tests/luxcore_materials_run.py
```

(`<python>` = `C:\Users\Anon\AppData\Local\Programs\Python\Python313\python.exe` ;
le générateur tourne aussi en 3.7.) Un CID n'est jamais écrit à la main.

## Conventions (ce que le layer peut supposer)

- Classe `LuxMaterial<Type>` (base `Material`) ou `LuxTexture<Type>` (base
  `Texture`, ou `TextureSpatial` pour les textures à mapping). Catégories
  `/Material/LuxCore` et `/Texture/LuxCore`.
- Attribut chaîne caché **`lux_type`** = la valeur LuxCore de `type`.
- Attribut chaîne caché **`lux_optional`** = règles d'omission propres à la
  classe (voir plus bas).
- Groupe **`lux`** : les propriétés du type. Groupe **`lux_common`** (matériaux
  seulement, replié) : transparence, émission, relief, `id`, visibilité
  indirecte, shadow catcher, PhotonGI, holdout.
- Nom d'attribut = nom de propriété LuxCore avec `.` → `__`
  (`transparency.front` → `transparency__front`). Inverse : `__` → `.`
  (aucune propriété LuxCore ne contient `__`).
- Les entrées que LuxCore lit comme **textures** sont texturables
  (`color` ou `double` avec `texturable yes`) : on y branche un `LuxTexture*`
  dans le Shader Editor.

## Lire un node (pour la session layer)

Algorithme générique, qui ne connaît aucune classe en dur. Il est écrit et
vérifié en Python dans `native/tests/luxcore_materials_check.py`
(`read_node`, `export_graph`) ; le layer C++ fait la même chose avec
`OfObject::get_attribute(i)`, `OfAttr::get_group_name()`, `get_type()`,
`get_value_count()`, `is_texturable()`, `get_texture()`, `get_object()`.

```
props = {"type": lux_type}
regles = lux_optional.split() -> {nom: valeur}
pour chaque attribut a de l'objet :
    si a.groupe pas dans ("lux", "lux_common") : ignorer
    si a.nom dans ("lux_type", "lux_optional") : ignorer
    prop = a.nom.replace("__", ".")
    si a.is_texturable() et a.get_texture() est un LuxTexture* :
        props[prop] = {"tex": id(texture)} ; dépendance ; continuer
    si regles[a.nom] == "@unlinked" : omettre ; continuer
    selon a.type :
        BOOL           -> true/false
        LONG           -> entier
        DOUBLE         -> 1 valeur si value_count == 1, sinon liste
                          (couleur : 3 ; double[2] : 2 ; double[16] : 16, ligne par ligne)
        STRING, FILE   -> chaîne ; omise si vide
        REFERENCE      -> {"mat": id(objet)} ; omise si vide ; dépendance
    si regles[a.nom] existe et str(valeur) == regles[a.nom] : omettre
    props[prop] = valeur
```

- `id(objet)` = nom complet Clarisse (`get_full_name()`), assaini par le
  serveur.
- **Parcours** : en profondeur depuis le matériau affecté ; un node n'est émis
  qu'une fois ; on émet d'abord toutes les `texture`, puis les `material`
  (dans l'ordre post-fixe, donc un matériau référencé par un `mix` part avant
  le `mix`).
- Une texture **native** Clarisse branchée sur une entrée `Lux*` : le layer
  tente la traduction v2.4, sinon il envoie la constante de l'attribut (cas
  « non branché » ci-dessus, `get_texture()` étant ignoré).
- `{"mat": id}` demande au serveur la même substitution que `{"tex": id}`
  (demande dans `contract-changes.md`).
- Exemple réel produit par le banc (mix verre/Disney, Disney texturé par une
  image et par un `scale` d'un damier) :
  `native/build/luxcore_materials_out/export_mix.json`.

Règles `lux_optional` actuellement générées : `bumptex=@unlinked`,
`normaltex=@unlinked`, `id=-1` (tous les matériaux), `fresnel=@unlinked`
(`metal2`). Pourquoi : `bumptex`/`normaltex` constants n'ont pas de sens,
`metal2.fresnel` doit être une texture Fresnel (LuxCore lève une erreur sur une
constante), `id=-1` laisse LuxCore numéroter, et un `metal2.preset` vide ferait
chercher un preset `""`.

## Aperçu dans le moteur natif de Clarisse

Les nodes ne rendent pas LuxCore dans Clarisse : ils calculent une
**approximation lisible** pour que la scène reste compréhensible hors
`LayerLux` (Image View native, matériaux dans le Shader Editor).

Matériaux (`shade_basic` de `Material`) : éclairage frontal unique
(« facing ratio » = |normale · direction du rayon| ; normale lue par
`CtxFragment::get_shading_sample`, direction par `CtxFragment::get_ray`),
textures branchées évaluées par `OfAttrDynEvaluator`.

| Recette | Ce qu'on voit |
|---|---|
| DIFFUSE | couleur de base × (0,2 + 0,8 facing) |
| TRANSLUCENT | idem, kr + 0,35 kt |
| GLOSSY | diffus + reflet frontal dont la taille suit la rugosité, plus un liseré de Fresnel ; `carpaint` avec preset : teinte approchée du preset |
| GLASS | presque transparent au centre, opaque et clair sur les bords (Fresnel) ; plus opaque si rugueux ; teinte kt/kr |
| MIRROR | gris clair teinté par kr, reflet |
| METAL | couleur du preset (table de F0 approchés), sinon de la texture fresnel branchée, sinon F0 calculé depuis n/k |
| DISNEY | diffus × (1 − metallic) + métal × metallic + reflet selon roughness/specular |
| MIX / TWOSIDED / COATING | ombrent les matériaux référencés (mix : interpolés par amount ; twosided : face avant ; coating : base + reflet) |
| NULL | invisible |

Communs : `transparency.front` **est une opacité** (convention LuxCore, voir
plus bas) et multiplie l'opacité de l'aperçu ; `emission × emission.gain`
s'ajoute. Le moteur natif n'interroge l'opacité que d'un matériau qui se
déclare transparent : verre, null et composés le font toujours, les autres dès
que `transparency.front` est < 1 ou texturée.

## Robustesse (barre « production ready »)

- **Aucune valeur ne peut planter l'aperçu ni y injecter de NaN** : chaque
  sortie de matériau et de texture est ramenée à une valeur finie et bornée
  (NaN/inf → 0) ; divisions, puissances, plages vides, octaves, tailles nulles
  sont gardées.
- **Fichier introuvable ou illisible** (imagemap) : magenta franc dans
  l'aperçu, le flux n'est plus réinterrogé jusqu'au prochain changement de
  l'attribut (pas de spam du Log) ; le chemin est transmis tel quel au layer,
  LuxCore le signalera.
- **Boucles** : Clarisse refuse elle-même une référence ou une texture qui
  créerait un cycle (« will create a cyclic dependency », mesuré pour mix →
  lui-même, mix A ↔ mix B, scale ↔ scale). En défense supplémentaire, le
  runtime coupe à 8 matériaux imbriqués, 32 textures chaînées, et 4096
  évaluations de textures par évaluation de premier niveau (un graphe en
  losange — 25 `add` dont les deux entrées sont la précédente — rendrait
  sinon 2^25 évaluations par échantillon) : au-delà, gris neutre.
- **Node supprimé** alors qu'il est branché : la référence se vide, l'aperçu
  retombe sur la valeur constante ou un gris, la lecture n'émet plus de
  `{"tex"}`/`{"mat"}` vers lui.
- **Mélange avec le natif** : texture native sur une entrée `Lux*`, texture
  `Lux*` sur un `MaterialPhysicalDiffuse`, `mix` référençant un matériau natif :
  rendus sans erreur.
- **Classe inconnue** (recette introuvable) : recette de repli, jamais de
  pointeur nul.
- **Références vides** (`mix`, `twosided`, `glossycoating` sans matériau) :
  aperçu gris ; LuxCore, lui, exige ces matériaux — le layer doit le signaler
  (`log warn`) et envoyer un gris, comme pour un matériau inconnu.

**Défauts sensés, vérifiés dans les deux moteurs** : les 79 nodes par défaut
sont acceptés par `Scene.Parse` de pyluxcore 2.11.2, et chacun des 19
matériaux par défaut a été rendu par LuxCore (PATHCPU) sur une sphère : images
finies, sphères visibles. Planches :
`native/build/luxcore_materials_out/planche_luxcore.png` et `planche_natif.png`.

**Piège LuxCore majeur** : `transparency`, `transparency.front`,
`transparency.back` sont des **opacités** (1 = opaque, 0 = invisible) malgré
leur nom. Avec des défauts à 0, toutes les sphères disparaissaient dans
LuxCore — c'est le banc pyluxcore qui l'a montré. Défaut ClarisseAdd : 1.
La traduction v2.4 des matériaux natifs (`opacity` de Clarisse) se fait donc
**sans inversion**.

Textures (`evaluate` de `Texture`) : constantes, opérations (`scale`, `add`,
`subtract`, `divide`, `mix`, `power`, `abs`, `clamp`, `remap`, `dotproduct`,
`lessthan`, `greaterthan`, `rounding`, `modulo`, `makefloat3`, `splitfloat3`,
`band`, `hsv`, `brightcontrast`, `bilerp`), `imagemap` (lue par le flux de
textures OIIO de Clarisse, `ImageIOTextureStream`, avec `gain`, `gamma` et le
mapping 2D `uvscale`/`uvdelta`/`rotation`), `checkerboard2d/3d`, `dots`, `uv`,
`brick`, `fresnelconst`, `blackbody` sont calculées. Les bruits (`fbm`,
`marble`, `wrinkled`, `windy`, `blender_*`) sont **remplacés** par un bruit de
valeur maison de même allure, pas par l'algorithme LuxCore. Les textures qui
dépendent du point touché côté LuxCore (`hitpoint*`, `objectid*`, `position`,
`shadingnormal`, `blender_noise`) rendent un gris neutre ; `normalmap`,
`distort`, `colordepth`, `random`, `wireframe`, `bombing`, `fresnelcolor`
laissent passer leur entrée principale.

Projection de l'aperçu : les textures à mapping 2D sont des `TextureSpatial`
en projection **UV** ; les textures 3D en projection planaire 3D (position
objet). C'est la projection **Clarisse**, réglable dans le groupe Projection,
qui ne sert qu'à l'aperçu : LuxCore suit les attributs `mapping__*`.

**3D View** : rien de spécifique. Clarisse affiche dans le viewport ce que son
OpenGL sait tirer d'un `Material` générique ; l'aperçu détaillé est celui de
l'Image View native.

## Ce qui manque

- `fresnelpreset` (propriété `name` refusée par Clarisse), `fresnelabbe`,
  `fresnelcauchy`, `fresnelluxpop`, `fresnelsopra`, `fresnelapproxn/k`,
  `lampspectrum`, `irregulardata`, `densitygrid`, `cloud`, `hitpointvertexaov`,
  `hitpointtriangleaov` : non exposées (rares ou volumiques).
- Volumes (`volume.interior/exterior`, matériaux de volume) : hors périmètre.
- Mappings aléatoires (`uvrandommapping2d`, `localrandommapping3d`) : leurs
  propriétés sont des intervalles (vec4) ; seul `uvmapping2d` est proposé en 2D,
  et `globalmapping3d` / `localmapping3d` / `uvmapping3d` en 3D.
- `band` n'a que deux clés (`offset0/value0`, `offset1/value1`).
- Propriétés dépréciées non exposées : `ioroutside`, `iorinside`, `cauchyc`,
  `transparency` (remplacée par `.front`/`.back`), `emission.efficency`.
- Défauts choisis par ClarisseAdd, différents de LuxCore (le layer envoyant
  tout, ce sont eux qui comptent) : `disney.roughness` 0,2 (LuxCore 0),
  `disney.specular` 0,5 (LuxCore 0), `archglass.interiorior` 1,5 (LuxCore 1),
  `roughmatte.sigma` 0, `clamp.max` 1, `transparency.front/back` 1 (opaque),
  `metal2.preset` « aluminium » (LuxCore : n/k), `carpaint.preset`
  « polaris silber » (LuxCore : aucun). Les valeurs `kd`, `ks1..3`… de
  `carpaint` (utilisées seulement avec un preset vide) sont celles du preset
  `ford f8` relevées de mémoire du source : à recouper.
- Les couleurs d'aperçu des presets (`metal2`, `carpaint`) sont des
  approximations, pas les données spectrales de LuxCore.

## Pièges rencontrés

- **`name` est un mot réservé** pour un attribut Clarisse (cmagen : « is a
  keyword »).
- Chaque `.cma` définit deux fonctions `static` au même nom (`declare_class`,
  `create_cma`) : pour loger 79 classes dans une seule unité de compilation,
  `lux_registry.cpp` les renomme par `#define` autour de chaque `#include`.
- L'override virtuel `on_attribute_change` d'un module **n'est pas appelé**
  (SDK reconstruit : rien ne garantit sa place dans la vtable). Le callback de
  classe `cb_on_attribute_change` l'est (même voie que `bokeh_camera`) ; on y
  chaîne le callback hérité pour ne rien retirer au traitement de la base.
- Ce callback est appelé **avant** que Clarisse n'enregistre la nouvelle
  valeur (mesuré : `preset` relu à son ancienne valeur ; l'imagemap ne
  semblait marcher que parce que `gamma` était réglé après `file`). On n'y lit
  donc **rien**. Depuis la revue (M-1…M-4), tout ce que les fils de rendu
  lisent vient d'un **instantané par contexte d'évaluation**
  (`cb_create_eval_data`), construit quand les valeurs sont enregistrées ;
  voir « Modèle de fils » plus bas. Le drapeau `stale` et le `const_cast` ont
  disparu.
- `CtxSample::get_eye_direction()` ne donne un éclairage correct que pour un
  objet centré : on prend la direction du rayon (`CtxFragment::get_ray()`).
- Sans `ModuleMaterial::set_is_transparent`, l'opacité rendue par
  `shade_basic` est **ignorée** : le verre sortait opaque.
- `UniqueString` vit dans `ix_shading_variable`, `ImageIOTextureStream` dans
  `ix_image_io`, deux bibliothèques que `build.py` ne lie pas : le module les
  ajoute par `#pragma comment(lib, ...)`.
- `native/build` est chargé en entier par **tous** les bancs cnode
  (`-module_path`) : pendant qu'une autre session teste, `luxcore_materials.dll`
  est verrouillée et l'édition de liens échoue (LNK1104). Attendre la fin de
  son cnode.
- **Banc, pas les nodes** : sous cnode, quand une scène contient plusieurs
  géométries **identiques** de la même classe (deux `GeometrySphere` de même
  rayon, deux `GeometryPolysphere` par défaut), seule la première reçoit son
  matériau ; les autres sortent avec le matériau par défaut de Clarisse
  (grain d'occlusion), **natif compris** (`MaterialMatte` témoin : même
  effet). Un rayon différent suffit. Probablement un partage de ressource de
  géométrie ; non creusé, à vérifier dans Clarisse ouvert.
- `iconvert` n'écrase pas un fichier existant : le lanceur du banc supprime
  le `.tif`/`.png` précédent, sinon il mesure l'image du passage d'avant.
- pyluxcore 2.11.2 fait un **segfault à la sortie de l'interpréteur**
  (destruction tardive de ses objets), après un travail correct : le validateur
  sort par `os._exit`. Toute session qui scripte pyluxcore hors serveur doit le
  savoir.

## Modèle de fils (revue `docs/revue-luxcore.md`, section B)

- Les fils de rendu ne lisent **que des instantanés immuables**. Pour chaque
  contexte d'évaluation, `cb_create_eval_data` construit un `MatSnap` /
  `TexSnap` : évaluateurs `OfAttrDynEvaluator` **fraîchement liés** (donc
  aux textures branchées à ce moment-là), constantes lues (preset, fichier,
  mapping 2D, gain d'émission), matériaux référencés résolus. `shade_basic` et
  `evaluate` le relisent par `CtxEval::get_eval_data()` ; `cb_destroy_eval_data`
  le libère.
- **Mesuré** : `cb_create_eval_data` hérité de `Material`, `Texture` et
  `TextureSpatial` est le même talon générique que `cb_create_class_eval_data`
  (callback libre) ; pendant le banc, 100 % des ombrages et évaluations passent
  par l'instantané (instrumentation temporaire, aucun repli constaté). Le repli
  (contexte sans eval data) construit un instantané local, privé au fil.
- Les modules ne gardent que leur recette, figée. Seul état encore écrit : le
  drapeau de transparence d'un matériau, et **uniquement depuis le fil
  principal** (construction, callback de changement).
- Un marqueur (`magic`) vérifie que l'eval data est bien un instantané Lux
  avant de s'en servir.

### Statut des constats M-*

| Réf. | Statut | Ce qui a changé / la preuve |
|---|---|---|
| M-1 | **corrigé** | évaluateurs liés à chaque instantané, plus jamais resynchronisés depuis le callback. Banc : texture branchée → rouge au rendu suivant (`m1_branche`), texture supprimée → retour à la constante bleue sans plantage (`m1_supprime`). Hypothèse restante : qu'une texture ne soit pas supprimée *pendant* la vie d'un contexte d'évaluation en cours (le stress en supprime 42 pendant des rendus sans plantage, à reconfirmer dans Clarisse ouvert) |
| M-2 | **corrigé** | plus aucune écriture depuis les fils de rendu ; instantané privé par contexte. Banc : `gold` puis `silver` pris au rendu suivant (`m2_or`, `m2_argent`) |
| M-3 | **corrigé** | plus de drapeau consommé ; l'instantané est construit après l'enregistrement. Banc : changement de fichier pris au rendu suivant (`m3_fichier`) |
| M-4 | **corrigé** | dès que `transparency__front` change, le matériau se déclare transparent (fil principal) ; banc : opacité 0,2 prise au rendu suivant (`m4_opacite`) |
| M-5 | **corrigé** | budget de 4096 évaluations par évaluation de premier niveau |
| M-6 | **corrigé** | recettes et callbacks hérités lus par `find()` ; tables figées à l'enregistrement |
| M-7 | **corrigé** | l'échec de lecture vit dans l'instantané : le rendu suivant réessaie |
| M-8 | **corrigé** | slot `file` retiré de la recette imagemap (lu par nom) ; `generate.py` refuse un slot non numérique ou une référence de matériau mal typée |
| M-9 | **corrigé** | `ifloor`/`wrapc`/`iclampf` : NaN → 0, coordonnées repliées à ±1e6, entiers bornés ; tailles de bruit nulles bornées |
| M-10 | **corrigé** | un `eval` en échec rend la valeur par défaut |
| M-11 | **corrigé** | `LUX_TEX_BMARBLE` : `noisesize` lu comme une taille |
| M-12 | **corrigé, hypothèse à tester dans Clarisse** | les valeurs sont lues à la création de chaque contexte d'évaluation, donc à chaque image d'une séquence ; non vérifié pour les sous-images du flou de bougé |
| M-13 | **corrigé** | référence ignorée si sa classe n'est pas un `Material` ou n'a pas de `cb_shade_basic` |
| M-14 | **corrigé (doc)** | règle : une entrée `@unlinked` branchée sur une texture **native non traduite** est **omise** (comme non branchée) — c'est ce que fait déjà `read_node` du banc ; `double[2]`/`double[16]` sont demandés au contrat (`contract-changes.md`) |

**Stress** (banc, section 8) : 30 s de rendus natifs 640×360 à 64 échantillons
pendant lesquels le fil principal enchaîne 346 éditions, dont ~230 pendant un
rendu en cours : presets, fichier d'imagemap, débranchement, **42 suppressions
de texture branchée et 43 rebranchements**, opacité, mapping, branchement de
rugosité, `amount` d'un mix. Aucun plantage ; image finale finie.

## Banc (`native/tests/luxcore_materials_run.py`)

Vert le 2026-12-02 : les 79 classes sont déclarées par
`luxcore_materials.dll`, s'instancient avec leur module, portent `lux_type` et
tous leurs attributs ; une texture branchée se relit par `get_texture()` ; la
lecture générique produit `{"tex"}`, `{"mat"}`, les tableaux de mapping, et
omet `bumptex`/`normaltex`/`fresnel` non branchés, `id = -1` et les chaînes
vides ; rendu natif 320×180 en 1,4 s
(`native/build/luxcore_materials_out/verre.png`) : sphère polymesh
`LuxMaterialGlass` transparente au centre devant un mur `LuxMaterialMatte` +
`LuxTextureCheckerboard2d` (uvscale 8×4), sphère `LuxMaterialDisney` dont la
couleur vient d'un `LuxTextureImagemap` (le dégradé rouge→bleu y est visible),
sphère `LuxMaterialMetal2` preset `gold`.

Ensuite, dans le même passage : catégories `/Material/LuxCore` et
`/Texture/LuxCore` et `ui_name` « LuxCore … » des 79 classes ; **chacun des 79
nodes rendu avec ses valeurs par défaut** (vignette 48×48, ~33 s) ; **11 cas
limites** rendus sans plantage (fichier introuvable → magenta vérifié, fichier
non-image, mix → lui-même, mix A ↔ B, boucle de textures, texture et matériau
supprimés après branchement, texture native sur entrée Lux, texture Lux sur
matériau natif, mix vers matériau natif, valeurs dégénérées : division par
zéro, puissance négative, plage vide, 29 octaves, brique de taille 0,
émission 1e30) ; les 90 vignettes sont contrôlées (finies, matériaux non
noirs sauf `null`). Puis `luxcore_materials_luxparse.py` (Python 3.13 +
pyluxcore) : les 79 nodes par défaut et le graphe de test sont parsés par
LuxCore, les 19 matériaux par défaut rendus en PATHCPU. Le tout tient en
environ 1 min 30 ; code de sortie 0 = vert.

Non vérifié : sur la sphère Disney, un quartier sort noir — origine non
élucidée (UV de la sphère implicite ou paramètres de répétition passés à
`ImageIOTextureStream::evaluate`, dont la sémantique exacte n'est pas
documentée : on passe `repeat_u = repeat_v = 1`, `filtering = 1`,
`mipmaps = 0`). Les textures 3D et les bruits n'ont pas de test visuel.

## Nodes

<!-- GENERE:debut -- produit par native/luxcore_materials/generate.py, ne pas editer a la main -->

### Materiaux (19)

| Classe Clarisse | `type` LuxCore | Proprietes (`lux`) | Apercu CPU |
|---|---|---|---|
| `LuxMaterialMatte` | `matte` | `kd`* | DIFFUSE |
| `LuxMaterialRoughmatte` | `roughmatte` | `kd`*, `sigma`* | DIFFUSE |
| `LuxMaterialMattetranslucent` | `mattetranslucent` | `kr`*, `kt`* | TRANSLUCENT |
| `LuxMaterialRoughmattetranslucent` | `roughmattetranslucent` | `kr`*, `kt`*, `sigma`* | TRANSLUCENT |
| `LuxMaterialMirror` | `mirror` | `kr`* | MIRROR |
| `LuxMaterialGlass` | `glass` | `kr`*, `kt`*, `exteriorior`*, `interiorior`*, `cauchyb`*, `filmthickness`*, `filmior`* | GLASS |
| `LuxMaterialArchglass` | `archglass` | `kr`*, `kt`*, `exteriorior`*, `interiorior`*, `filmthickness`*, `filmior`* | GLASS |
| `LuxMaterialRoughglass` | `roughglass` | `kr`*, `kt`*, `exteriorior`*, `interiorior`*, `uroughness`*, `vroughness`*, `filmthickness`*, `filmior`* | GLASS |
| `LuxMaterialGlossy2` | `glossy2` | `kd`*, `ks`*, `uroughness`*, `vroughness`*, `ka`*, `d`*, `index`*, `multibounce`, `doublesided` | GLOSSY |
| `LuxMaterialMetal2` | `metal2` | `preset`, `fresnel`*, `n`*, `k`*, `uroughness`*, `vroughness`* | METAL |
| `LuxMaterialVelvet` | `velvet` | `kd`*, `p1`*, `p2`*, `p3`*, `thickness`* | DIFFUSE |
| `LuxMaterialCloth` | `cloth` | `preset`, `weft_kd`*, `weft_ks`*, `warp_kd`*, `warp_ks`*, `repeat_u`, `repeat_v` | DIFFUSE |
| `LuxMaterialCarpaint` | `carpaint` | `preset`, `kd`*, `ks1`*, `ks2`*, `ks3`*, `r1`*, `r2`*, `r3`*, `m1`*, `m2`*, `m3`*, `ka`*, `d`* | GLOSSY |
| `LuxMaterialGlossytranslucent` | `glossytranslucent` | `kd`*, `kt`*, `ks`*, `ks_bf`*, `uroughness`*, `uroughness_bf`*, `vroughness`*, `vroughness_bf`*, `ka`*, `ka_bf`*, `d`*, `d_bf`*, `index`*, `index_bf`*, `multibounce`, `multibounce_bf` | GLOSSY |
| `LuxMaterialGlossycoating` | `glossycoating` | `base`, `ks`*, `uroughness`*, `vroughness`*, `ka`*, `d`*, `index`*, `multibounce` | COATING |
| `LuxMaterialDisney` | `disney` | `basecolor`*, `subsurface`*, `roughness`*, `metallic`*, `specular`*, `speculartint`*, `clearcoat`*, `clearcoatgloss`*, `anisotropic`*, `sheen`*, `sheentint`*, `filmamount`*, `filmthickness`*, `filmior`* | DISNEY |
| `LuxMaterialMix` | `mix` | `material1`, `material2`, `amount`* | MIX |
| `LuxMaterialTwosided` | `twosided` | `frontmaterial`, `backmaterial` | TWOSIDED |
| `LuxMaterialNull` | `null` | -- | NULL |

`*` = texturable (branchable dans le Shader Editor).

Groupe `lux_common`, sur tous les materiaux : `transparency.front`, `transparency.back`, `transparency.shadow`, `transparency.shadowoverride`, `emission`, `emission.gain`, `emission.power`, `emission.efficiency`, `emission.normalizebycolor`, `emission.gain.normalizebycolor`, `emission.theta`, `emission.id`, `emission.importance`, `emission.temperature`, `emission.temperature.normalize`, `emission.directlightsampling.type`, `emission.mapfile`, `emission.iesfile`, `bumptex`, `normaltex`, `normaltex.scale`, `bumpsamplingdistance`, `id`, `visibility.indirect.diffuse.enable`, `visibility.indirect.glossy.enable`, `visibility.indirect.specular.enable`, `shadowcatcher.enable`, `shadowcatcher.onlyinfinitelights`, `photongi.enable`, `holdout.enable`.

### Textures (60)

| Classe Clarisse | `type` LuxCore | Base | Mapping | Proprietes (`lux`) | Apercu CPU |
|---|---|---|---|---|---|
| `LuxTextureConstfloat1` | `constfloat1` | Texture | -- | `value` | CONST1 |
| `LuxTextureConstfloat3` | `constfloat3` | Texture | -- | `value` | CONST3 |
| `LuxTextureImagemap` | `imagemap` | TextureSpatial | 2d | `file`, `gain`, `gamma`, `channel`, `wrap`, `storage`, `randomizedtiling.enable` | IMAGEMAP |
| `LuxTextureCheckerboard2d` | `checkerboard2d` | TextureSpatial | 2d | `texture1`*, `texture2`* | CHECKER2D |
| `LuxTextureDots` | `dots` | TextureSpatial | 2d | `inside`*, `outside`* | DOTS |
| `LuxTextureUv` | `uv` | TextureSpatial | 2d | -- | UV |
| `LuxTextureBombing` | `bombing` | TextureSpatial | 2d | `background`*, `bullet`*, `bullet.mask`*, `bullet.randomscale.range`, `bullet.randomrotation.enable`, `bullet.count` | PASS |
| `LuxTextureCheckerboard3d` | `checkerboard3d` | TextureSpatial | 3d | `texture1`*, `texture2`* | CHECKER3D |
| `LuxTextureFbm` | `fbm` | TextureSpatial | 3d | `octaves`, `roughness` | FBM |
| `LuxTextureMarble` | `marble` | TextureSpatial | 3d | `octaves`, `roughness`, `scale`, `variation` | MARBLE |
| `LuxTextureWrinkled` | `wrinkled` | TextureSpatial | 3d | `octaves`, `roughness` | WRINKLED |
| `LuxTextureWindy` | `windy` | TextureSpatial | 3d | -- | WINDY |
| `LuxTextureBrick` | `brick` | TextureSpatial | 3d | `bricktex`*, `mortartex`*, `brickmodtex`*, `brickmodbias`, `brickbond`, `brickwidth`, `brickheight`, `brickdepth`, `mortarsize`, `brickrun` | BRICK |
| `LuxTextureTriplanar` | `triplanar` | TextureSpatial | 3d | `texture1`*, `texture2`*, `texture3`*, `uvlessbumpmap.enable` | AVG3 |
| `LuxTextureBlenderBlend` | `blender_blend` | TextureSpatial | 3d | `progressiontype`, `direction`, `bright`, `contrast` | BLEND |
| `LuxTextureBlenderClouds` | `blender_clouds` | TextureSpatial | 3d | `noisetype`, `noisebasis`, `noisesize`, `noisedepth`, `bright`, `contrast` | BNOISE |
| `LuxTextureBlenderDistortednoise` | `blender_distortednoise` | TextureSpatial | 3d | `noise_distortion`, `noisebasis`, `noisesize`, `distortion`, `bright`, `contrast` | BNOISE |
| `LuxTextureBlenderMagic` | `blender_magic` | TextureSpatial | 3d | `noisedepth`, `turbulence`, `bright`, `contrast` | BNOISE |
| `LuxTextureBlenderMarble` | `blender_marble` | TextureSpatial | 3d | `marbletype`, `noisebasis`, `noisebasis2`, `noisedepth`, `noisesize`, `noisetype`, `turbulence`, `bright`, `contrast` | BMARBLE |
| `LuxTextureBlenderMusgrave` | `blender_musgrave` | TextureSpatial | 3d | `musgravetype`, `noisebasis`, `dimension`, `intensity`, `lacunarity`, `offset`, `gain`, `octaves`, `noisesize`, `bright`, `contrast` | BNOISE |
| `LuxTextureBlenderNoise` | `blender_noise` | Texture | -- | `noisedepth`, `bright`, `contrast` | NEUTRAL |
| `LuxTextureBlenderStucci` | `blender_stucci` | TextureSpatial | 3d | `stuccitype`, `noisebasis`, `noisetype`, `noisesize`, `turbulence`, `bright`, `contrast` | BNOISE |
| `LuxTextureBlenderWood` | `blender_wood` | TextureSpatial | 3d | `woodtype`, `noisebasis`, `noisebasis2`, `noisetype`, `noisesize`, `turbulence`, `bright`, `contrast` | WOOD |
| `LuxTextureBlenderVoronoi` | `blender_voronoi` | TextureSpatial | 3d | `intensity`, `exponent`, `distmetric`, `w1`, `w2`, `w3`, `w4`, `noisesize`, `bright`, `contrast` | BNOISE |
| `LuxTextureScale` | `scale` | Texture | -- | `texture1`*, `texture2`* | MUL |
| `LuxTextureAdd` | `add` | Texture | -- | `texture1`*, `texture2`* | ADD |
| `LuxTextureSubtract` | `subtract` | Texture | -- | `texture1`*, `texture2`* | SUB |
| `LuxTextureDivide` | `divide` | Texture | -- | `texture1`*, `texture2`* | DIV |
| `LuxTextureMix` | `mix` | Texture | -- | `amount`*, `texture1`*, `texture2`* | MIX |
| `LuxTexturePower` | `power` | Texture | -- | `base`*, `exponent`* | POW |
| `LuxTextureAbs` | `abs` | Texture | -- | `texture`* | ABS |
| `LuxTextureClamp` | `clamp` | Texture | -- | `texture`*, `min`, `max` | CLAMP |
| `LuxTextureRemap` | `remap` | Texture | -- | `value`*, `sourcemin`*, `sourcemax`*, `targetmin`*, `targetmax`* | REMAP |
| `LuxTextureDotproduct` | `dotproduct` | Texture | -- | `texture1`*, `texture2`* | DOT |
| `LuxTextureLessthan` | `lessthan` | Texture | -- | `texture1`*, `texture2`* | LESS |
| `LuxTextureGreaterthan` | `greaterthan` | Texture | -- | `texture1`*, `texture2`* | GREATER |
| `LuxTextureRounding` | `rounding` | Texture | -- | `texture`*, `increment`* | ROUND |
| `LuxTextureModulo` | `modulo` | Texture | -- | `texture`*, `modulo`* | MOD |
| `LuxTextureMakefloat3` | `makefloat3` | Texture | -- | `texture1`*, `texture2`*, `texture3`* | MAKE3 |
| `LuxTextureSplitfloat3` | `splitfloat3` | Texture | -- | `texture`*, `channel` | SPLIT |
| `LuxTextureBilerp` | `bilerp` | Texture | -- | `texture00`*, `texture01`*, `texture10`*, `texture11`* | AVG4 |
| `LuxTextureRandom` | `random` | Texture | -- | `texture`*, `seed` | PASS |
| `LuxTextureBand` | `band` | Texture | -- | `interpolation`, `amount`*, `offset0`, `value0`, `offset1`, `value1` | BAND |
| `LuxTextureHsv` | `hsv` | Texture | -- | `texture`*, `hue`*, `saturation`*, `value`* | HSV |
| `LuxTextureBrightcontrast` | `brightcontrast` | Texture | -- | `texture`*, `brightness`*, `contrast`* | BRIGHTCONTRAST |
| `LuxTextureColordepth` | `colordepth` | Texture | -- | `kt`*, `depth` | PASS |
| `LuxTextureBlackbody` | `blackbody` | Texture | -- | `temperature`, `normalize` | BLACKBODY |
| `LuxTextureFresnelcolor` | `fresnelcolor` | Texture | -- | `kr`* | PASS |
| `LuxTextureFresnelconst` | `fresnelconst` | Texture | -- | `n`, `k` | FRESNELNK |
| `LuxTextureNormalmap` | `normalmap` | Texture | -- | `texture`*, `scale` | PASS |
| `LuxTextureDistort` | `distort` | Texture | -- | `texture`*, `offset`*, `strength` | PASS |
| `LuxTextureHitpointcolor` | `hitpointcolor` | Texture | -- | `dataindex` | NEUTRAL |
| `LuxTextureHitpointalpha` | `hitpointalpha` | Texture | -- | `dataindex` | NEUTRAL |
| `LuxTextureHitpointgrey` | `hitpointgrey` | Texture | -- | `dataindex`, `channel` | NEUTRAL |
| `LuxTextureWireframe` | `wireframe` | Texture | -- | `border`*, `inside`*, `width` | PASS |
| `LuxTextureObjectid` | `objectid` | Texture | -- | -- | NEUTRAL |
| `LuxTextureObjectidcolor` | `objectidcolor` | Texture | -- | -- | NEUTRAL |
| `LuxTextureObjectidnormalized` | `objectidnormalized` | Texture | -- | -- | NEUTRAL |
| `LuxTexturePosition` | `position` | Texture | -- | -- | NEUTRAL |
| `LuxTextureShadingnormal` | `shadingnormal` | Texture | -- | -- | NEUTRAL |

<!-- GENERE:fin -->
