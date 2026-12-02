# `LayerLux` — le client Clarisse du pont LuxCore

2026-12-02. Node Clarisse qui rend la scène par LuxCoreRender (GPU) et
l'affiche, en interactif, dans l'Image View, et rend en final (Render Manager,
cnode). Conforme au contrat `docs/contrat-pont-luxcore.md` v3 ; précisions
demandées dans `docs/contract-changes.md`.

**Deux classes, un seul code** (depuis le 2026-12-02 soir, §14) :

| Classe | Base C++ | AOV | Réglages LuxCore |
|---|---|---|---|
| **`LayerLux`** | `ModuleLayer3d` (Clarisse le traite comme un Layer 3D) | **AOV Editor natif** (renderer `RendererLux`) | sur le `RendererLux` assigné à l'attribut *Renderer* |
| `LayerLuxSimple` (secours) | `ModuleLayerScene` | cases `aov_*` du layer | sur le layer |

Si l'Image View ou la 3D View de Romain refusent `LayerLux`, on bascule sur
`LayerLuxSimple` (même rendu, mêmes matériaux, mêmes AOV dans l'EXR).

Code : `native/luxcore_layer/` · bancs : `native/tests/luxcore_layer_run.py`
(§1) · scène pour Clarisse ouvert : `native/tests/luxcore_layer_make_scene.py`
· procédure d'essai : §5.

---

## 0. Verdict

| | Statut |
|---|---|
| Compile, se charge, se crée dans une image | **prouvé** (cnode) |
| Lance le serveur, mémoire partagée, connexion TCP, `hello`/`hello_ok` | **prouvé** (faux et vrai serveur) |
| Export complet conforme au contrat (polymeshes, normales, UV, caméra, lumières) | **prouvé** (faux serveur : chaque message validé) |
| Le **minimum** à chaque changement : `xform` seul, `mesh` seul, `camera`, `light`, `delete`, `render` | **prouvé** (faux serveur, 7 changements) |
| `get_image` rend l'image publiée, au pixel près, **sans retournement** | **prouvé** (faux serveur : haut rouge, fond (0.25, 0.5, 0.75)) |
| L'image se rafraîchit seule (minuteur, voie 1) | **prouvé** (cnode : 5 à 9 resalissures en 3 s) |
| Changement de résolution (nouveau mapping + `hello`) | **prouvé** |
| Destruction du layer → `quit`, serveur terminé par handle | **prouvé** (PID absent ensuite) |
| **Vraie image LuxCore** (RTX 3090) obtenue par `get_image` | **prouvé** dans cnode, §3 |
| Avec le vrai serveur, un **déplacement se voit** : spp qui retombe, image qui change 20× plus que le bruit, au bon endroit | **prouvé** (`--real`, 10 verdicts, §3) |
| Soleil et lampe **contribuent** chacun (éteindre l'un change l'image) | **prouvé** (`--real`) |
| `cone_angle` du spot : angle total Clarisse → demi-angle envoyé | **prouvé** (faux serveur : 40 → 20) |
| Images débruitées du vrai serveur sous 8 spp | corrigé côté serveur depuis (plus vu au 2e passage) |
| **`LayerLux` en `ModuleLayer3d`** : se crée, rend, batch, pannes, géométries — mêmes bancs verts que `LayerLuxSimple` | **prouvé** (cnode, §14) |
| AOV choisis (`selected_aov_list`) → `outputs` → canaux du canvas → **EXR multicanal** (half/float du registre, lignes dans le bon sens, canaux retirés quand on décoche) | **prouvé** (faux serveur, OpenEXR) ; vrai serveur : `depth`, `albedo` |
| `DEPTH` = profondeur **Z** caméra (pas une distance) | **prouvé** (vrai serveur : mur à 5 m, centre 4,999, coin 4,996 ; une distance donnerait 5,96) |
| Matériaux `Lux*` (lecture générique) + natifs traduits, un `mesh` par shading group, overrides | **prouvé** (faux serveur) ; image du vrai serveur regardée (§16) |
| Mattes (holdout / noir opaque) | **prouvé** (faux serveur) ; trou dans l'alpha et ombre conservée au vrai serveur |
| Motion blur : clés en secondes, obturateur caméra | **prouvé** (faux serveur) ; image floue du vrai serveur regardée (§17, après correctif serveur) |
| Interpréteur lu dans `clarisse_add_luxcore.json` (installeur) | **prouvé** (§15) |
| Affichage dans l'Image View, AOV Editor, 3D View de Clarisse ouvert | **à essayer** par Romain, §5 |

---

## 1. Construction

```
python native/tests/luxcore_layer_gen_cid.py     # regenere les deux CID (si la table d'AOV change)
python native/build.py luxcore_layer             # -> native/build/luxcore_layer.dll (les deux classes)
python native/tests/luxcore_layer_run.py          # faux serveur : 26 verdicts par classe
python native/tests/luxcore_layer_run.py --faults # pannes et orphelins : 20 (§8)
python native/tests/luxcore_layer_run.py --geo    # primitives, instances, cameras : 23 (§10-11)
python native/tests/luxcore_layer_run.py --batch  # rendu final bloquant, cnode <projet>, AOV, echecs : 12 (§12, §19)
python native/tests/luxcore_layer_run.py --aov    # AOV, materiaux, mattes, motion blur, json, L-4 : 38 (§14-17, §19)
python native/tests/luxcore_layer_run.py --real   # vrai serveur : 25 (edits, calibrage, DEPTH)
python native/tests/luxcore_layer_run.py --look   # vrai serveur : une image a regarder (§16)
python native/tests/luxcore_layer_run.py --perf   # scene d'1 M de triangles (§9)
python native/tests/luxcore_layer_mb_repro.py     # sans Clarisse : plantage du serveur sur mesh.motion (§17)
```

Sans `--class`, le lanceur passe **les deux classes** l'une après l'autre
(sorties dans `native/build/luxcore_layer_out/<classe>/`) et finit par
`LayerLux VERT / LayerLuxSimple VERT`. `--class LayerLux` ou
`--class LayerLuxSimple` n'en passe qu'une. Les scripts cnode chargent
`luxcore_layer_common.py` (création du layer, de son `RendererLux`, réglages
sur la bonne cible).

`build.py` n'est pas modifié : `ws2_32.lib` est demandé par
`#pragma comment(lib, ...)` dans `lux_link.cpp`.

| Fichier | |
|---|---|
| `luxcore_layer.cid` | **généré** : classe `LayerLux` (CID de base `LayerScene`) + groupes d'attributs de Layer3d recopiés (ceux que LuxCore ignore sont cachés ; restent `matte_objects`, `matte_color`, `matte_alpha`) + groupe `luxcore` : `render_mode`, `aov_interactive`, `server_state`, `log_messages` |
| `luxcore_layer_simple.cid` | **généré** : `LayerLuxSimple` : `render_mode`, `caustics`, `halt_spp`, `halt_time`, `server_python` (vide = installeur), `server_state`, `log_messages` ; groupe `aov` : `aov_interactive`, une case `aov_<groupe>` par AOV de la table, `object_mask_id`, `material_mask_id` ; `matte_objects` |
| `luxcore_layer.cpp` / `luxcore_layer_simple.cpp` | les deux classes (quelques lignes chacune) ; `on_register_module` déclare les deux |
| `lux_layer_impl.h` | **le module**, template `LayerLuxT<Base>` : réglages, scène, différences, messages, minuteur, `cb_get_image`, AOV |
| `lux_scene.h` | lecture de la scène : maillages (et shading groups), visibilités, **matériaux** (`MatExport`) |
| `lux_link.h/.cpp` | le côté système, **seul à inclure `<windows.h>`** : processus, socket, mémoire partagée (et sa table d'AOV), JSON minimal |
| `lux_font.h`, `lux_prims.h` | message dans l'image ; tessellation des primitives |

### Fonctionnement

- **Premier `get_image`** (fil d'évaluation) : crée le mapping
  `Local\ClarisseLux_<pid>_<n>_<tick>` (en-tête `LUXSHM01`), choisit un port
  libre, lance `"<server_python>" "<dépôt>\luxcore\server\lux_server.py" --port
  <p> --shm <nom>`. Le dépôt est déduit de la DLL (`native\build\..\..`). Le
  processus hérite de l'environnement de Clarisse **moins toutes les
  variables `PYTHON*`** (le Python 3.7 de Clarisse casserait le 3.13), et
  seulement du handle de son journal (`%APPDATA%\Isotropix\Clarisse\luxcore_server.log`).
- Un **fil d'entrées-sorties** se connecte dès que le serveur écoute (90 s
  max), vide la file des messages, lit `hello_ok`/`status`/`log`/`error`.
  `get_image` ne bloque donc jamais sur le réseau : il empile et rend
  l'image courante.
- Envoi : `hello`, `begin`, `mesh`…, `camera`, `light`…, `end`, `render`.
- **Changements** : `on_attribute_change` accumule la salissure reçue sur
  `__geometries__`, `__lights__`, `active_camera` (et marque les réglages
  du layer) puis appelle `dirty_layer(true)`. Au `get_image` suivant, la scène
  est relue et **comparée** à l'état précédent :
  - salissure de **mouvement seule** (`DIRTINESS_MOTION`) → seules les
    matrices sont comparées, un `xform` par objet déplacé, aucune géométrie
    relue ;
  - autre salissure → chaque polymesh est relue et empreintée (FNV-1a de la
    charge) ; `mesh` si l'empreinte change, `xform` si seule la matrice
    change, rien sinon ;
  - objet disparu (ou `unseen_by_renderer`) → `delete` ; lumière : `light`
    complet si son message change ; caméra : `camera` si son message change ;
  - réglages → `render` si le message change ; `server_python` → relance.
- **Affichage (voie 1)** : le minuteur (50 ms, fil principal) lit le n° de
  `frame` de la mémoire partagée ; s'il a changé, `dirty_layer(true)` +
  `propagate_dirtiness(DIRTINESS_IMAGE)` ; l'Image View redemande l'image et
  `get_image` copie le tampon `front` (double tampon du §3, relecture de
  `frame`) en plans R, G, B, A. **Aucun `update_region`.**
- **Éditions en attente** : les messages ne partent que depuis `get_image`
  (fil d'évaluation, là où la géométrie se lit). Tant qu'une salissure de
  scène ou de réglage attend, le minuteur resalit l'image (au plus toutes les
  200 ms) pour forcer ce `get_image`. Sans cela, mesuré au banc `--real` du
  2026-12-02 : le `xform` d'un déplacement n'est parti que 4 s plus tard,
  quand le script a redemandé l'image, et le serveur a été arrêté avant de
  l'appliquer.
- **Destruction** : `quit`, une seconde de grâce, puis `TerminateProcess` sur
  le handle du processus lancé.
- `server_state` : mis à jour par le minuteur au plus 4 fois/s, par exemple
  « rendering, 476 spp, 19.1 Ms/s, 0.4 s, image 1 ».
- Journal : fenêtre Log + `%APPDATA%\Isotropix\Clarisse\luxcore_layer.log`
  (vidé ligne à ligne).

### Lecture de la scène (v1)

- **Polymeshes** seulement (`GeometryPolysphere`, `Polygrid`, `Polybox`,
  `Polyfile`, Alembic/USD mesh…) ; une `GeometrySphere` primitive est ignorée
  avec un avertissement. Points en espace objet + matrice objet→monde.
  Polygones triangulés en éventail (un n-gone concave serait mal découpé).
- **UV et normales** : première carte de chaque. Clarisse les donne par coin
  de polygone (mesuré : « par coin, indexées ») ; le contrat les veut par
  sommet, donc les sommets sont dédoublés aux coutures, et seulement là
  (polysphère 151 points → 151 sommets avec UV et normales).
- **Caméra** : `field_of_view` de `CameraPerspective` est **vertical** (doc
  de référence) ; envoyé : `2·atan(tan(v/2)·largeur/hauteur)`.
  `CameraPerspectiveAdvanced` : `horizontal_field_of_view` direct.
- **Lumières physiques** (classes et attributs relevés dans cnode) :
  `LightPhysicalSphere`/`Point` → `point`, `Spot` → `spot`, `Distant` →
  `distant`, `Plane` → `area`, `Environment` → `env`. Les autres
  (`Cylinder`, `Ambient`, `Geometry`) sont ignorées avec un avertissement.
  `enable` faux → supprimée. Détail des champs : `contract-changes.md` §4.
- **Matériaux** : `null` partout (gris mat côté serveur). Rien dans le client
  ne suppose la forme des futurs `material`/`texture`.

---

## 2. API du SDK utilisées (fichier:ligne, `J:\Clarisse-SDK\include\`)

| Appel | Où |
|---|---|
| `cb_get_image` | `module/module_layer.h:44-45` |
| `ModuleLayer::get_width/get_height` | `module/module_layer.h:65-67` |
| `ModuleLayer::dirty_layer` | `module/module_layer.h:115` |
| `ModuleLayerScene`, `on_attribute_change` | `module/module_layer_scene.h:12, 93` |
| `OfObject::propagate_dirtiness` | `of/of_object.h:224` |
| `OfObject::get_module<T>` | `of/of_object.h:209` |
| `OfObject::is_kindof(CoreString)`, `get_class_name` | `of/of_object.h:65, 68` |
| `OfModule::get_application` | `of/of_module.h:57` |
| `AppBase::add_timer / repeat_timer / remove_timer` | `app_base/app_base.h:329-331` |
| `ModuleGroup::get_objects(CoreArray<OfObject*>&)` | `module/module_group.h:84` |
| `ModuleSceneItem::get_global_matrix` | `module/module_scene_item.h:194` |
| `ModuleGeometry::get_geometry` | `module/module_geometry.h:189` |
| `PolyMesh::get_point_cloud`, `get_uv_map_count`, `get_polygon_uv_map_data`, `get_normal_map_count`, `get_polygon_normal_map_data` | `poly/poly_mesh.h:97, 44, 53, 75, 84` (appels **qualifiés** `mesh.PolyMesh::f()`, sans vtable) |
| `PolyMesh::get_polygon_vertex_indices / _count` | `poly/poly_mesh.h:200, 205` |
| `GeometryPointCloud::get_point_count / get_position` | `geometry/geometry_point_cloud.h:68, 288` |
| `GMathMatrix4x4::get_item`, `multiply(vec)` | `gmath/gmath_matrix4x4.h:930, 614-620` |
| `OfAttr::get_texture` (env), `set_string` (`server_state`) | `of/of_attr.h:1924, 1014` |
| `ImageCanvas(w, h, 4)`, `get_image` | `image/image_canvas.h:37, 169` |
| `ImageMap::fill_from_buffer_rgba` | `image/image_map.h:256` |
| Dirtiness (`MOTION = 0x7`, `GEOMETRY = 0x600`, `IMAGE = 0x800`) | `of/of_attr.h:259-292` |

**Mesuré au passage** : le groupe par défaut `__lights__` contient tous les
objets du contexte (caméra et géométries aussi) : le client filtre sur
`is_kindof("Light")`.

---

## 3. Ce qui est prouvé dans cnode

### Avec le faux serveur — `luxcore_layer_run.py` : **24 verdicts, 0 échec**

Le faux serveur (Python, bibliothèque standard) est lancé **par le layer
lui-même** (`CLARISSE_LUX_SERVER_SCRIPT`), valide chaque message contre le
contrat (champs, matrice, tableaux, cohérence des indices, lots begin/end),
le journalise, et publie une image unie dont le quart haut est rouge.

```
export : hello, begin, mesh ball (151 sommets, 224 tri, normales, uvs), mesh floor,
         camera (fov h 73.0581 = attendu), light lamp (point), light sun (distant), end, render
sphere deplacee        -> begin, xform ball, end         (salissure 0x1, 0.24 ms)
sphere spans = 12      -> begin, mesh ball, end          (167 sommets, 264 tri)
camera deplacee        -> begin, camera, end
intensite lumiere      -> begin, light lamp, end
sol supprime           -> begin, delete floor, end
caustiques             -> render (caustics true)
mode final 64 spp      -> render (final, halt_spp 64)
resolution 200x100     -> hello (nouveau shm), render
destruction            -> quit, processus termine
image : haut [1, 0, 0, 1], milieu [0.25, 0.5, 0.75, 1]   (lux_fake.exr)
```

La GeometrySphere primitive est ignorée ; aucun message non conforme.

### Avec le vrai serveur — `luxcore_layer_run.py --real`

**10 verdicts, 0 échec** (2e version du banc, 2026-12-02). Scène : polysphère,
polygrid 10×10, lampe sphère (intensité 30), soleil, 320×180. Chaque étape est
une édition, puis le banc attend que le spp **retombe** (le rendu repart de
zéro) puis reconverge au-delà de 64 spp, et écrit l'image. Le lanceur compare
les images (RMSE normalisé, couleur seule) à une **référence de bruit** : deux
images de la même scène à des spp différents.

```
serveur pret : luxcore 2.11.2, devices [RTX 3090 OPENCL_GPU, RTX 3090 CUDA_GPU]
deplacement sphere X = 1.5    : spp 276 -> 39 -> 84, en 1,0 s
soleil eteint                 : spp 128 ->  0 -> 81, en 1,1 s
soleil rallume, lampe eteinte : spp 128 -> 18 -> 64, en 0,8 s
RMSE : bruit 0.00038, deplacement 0.00863, sans soleil 0.00646, sans lampe 0.00659
difference du deplacement : barycentre colonne 211 sur 320 (a droite du centre)
```

Planche regardée : `native/build/luxcore_layer_out/real_planche.png` (×25
d'exposition) — en haut avant/après déplacement, sphère et ombres passées à
droite ; en bas sans soleil (lampe seule, ombre vers la gauche, décroissance
visible) et sans lampe (soleil seul, ombre presque à la verticale). Images
débruitées sans défaut à ce passage (le serveur a corrigé les très bas spp).

**L'éclairage du premier essai** (« sphère sombre sur sol clair ») était normal
pour la scène : la `LightPhysicalDistant` créée par script a déjà une
rotation par défaut ; avec −45° en X elle éclaire vers le bas **en
s'éloignant de la caméra**, donc la face visible de la sphère est à l'ombre
sur un sol éclairé. La lampe aux valeurs par défaut (1 nit, rayon 5 mm) y
contribuait environ 40 fois moins que le soleil : présente mais invisible.

### Pièges rencontrés

1. Le minuteur peut resalir l'image pendant qu'un script attend qu'elle soit
   « propre » : une boucle `while is_image_dirty: wait_for_events` sans
   recalcul ne finit jamais. Le banc recalcule tant qu'elle est sale, borné.
2. `ix.save_image(…, "x.exr")` écrit `x.exr.exr`, avec plus de 4 canaux :
   relire par `iconvert` (sdk-clarisse.md §14).
3. Ordre des lignes : ligne 0 du tampon = haut de l'EXR écrit par Clarisse.
   **Pas de retournement** (`FLIP_ROWS = false`), mesuré au pixel.

---

## 4. Ce qui ne peut se vérifier qu'en interactif

- Que l'Image View redemande l'image à chaque resalissure (prouvé pour la
  sonde le 2026-12-02, même mécanisme ; à reconfirmer ici).
- Que `server_state` (écrit par `set_string` depuis le minuteur) se met à
  jour dans l'Attribute Editor sans effet secondaire (historique d'annulation).
- Coût d'une relecture complète des polymeshes à chaque édition non-mouvement
  sur une grosse scène (v1 empreinte tout ; le mouvement seul ne relit rien).

---

## 5. Procédure d'essai pour Romain, dans Clarisse ouvert

**Avant tout : enregistrer la scène en cours.** Rien à taper : tout se fait à la
souris, sauf l'ouverture d'un script dans le Script Editor.

### A. Monter la scène d'essai

1. **Relancer Clarisse** (une classe neuve n'est pas chargée à chaud).
   Contrôle : la dernière ligne de `%APPDATA%\Isotropix\Clarisse\clarisse_add.log`
   cite `luxcore_layer.dll`.
2. **Script Editor** → *Open* →
   `C:\Users\Anon\Desktop\ClarisseAdd\native\tests\luxcore_layer_make_scene.py`
   → *Run*. Il crée `lux_camera`, une sphère de verre (`LuxMaterialGlass`), une
   sphère rouge (`MaterialPhysicalStandard`), un sol en damier, une lampe, le
   renderer `lux_renderer` (`RendererLux`) et `lux_image` (960×540) avec un layer
   `LayerLux`. Le Log dit « LayerLux : scène d'essai prête ».
3. Afficher **`lux_image` dans l'Image View** ; ouvrir la fenêtre **Log**.

### B. Ce qu'il faut regarder (c'est ce qu'aucun banc ne peut prouver)

| # | Geste | Attendu |
|---|---|---|
| 1 | rien | après 2 à 5 s l'image LuxCore apparaît et s'affine ; *Server State* du layer : « rendering, N spp… » |
| 2 | déplacer `lux_red` | l'image repart aussitôt ; le Log dit « mise à jour (salissure 0x1…) » |
| 3 | changer `interiorior` de `lux_verre` (Shader Editor) | la réfraction change ; un seul message `material` |
| 4 | **ouvrir la 3D View** | la scène s'affiche comme d'habitude, rien ne plante |
| 5 | sélectionner le layer de `lux_image`, ouvrir l'**AOV Editor** | la liste de gauche montre `depth`, `albedo`, `world_normal`, `pbr_emission` et les `lux_*` ; glisser `depth` et `lux_light_group_0` à droite |
| 6 | `render_mode` du layer → **Final** | l'image attend la fin du rendu (`halt_spp` du `lux_renderer`, 256), puis s'affiche |
| 7 | sélecteur de canal de l'Image View | `depth`, `lux_light_group_0` apparaissent et montrent des valeurs (`lux_light_group_0` = `lux_lamp`, la 1re lumière ; le Log liste la correspondance) |
| 8 | **Render Manager** : cocher `lux_image`, *save as* un EXR, lancer | l'EXR contient `R G B A`, `depth.Z`, `lux_light_group_0.*` |
| 9 | Échap pendant un rendu Final | le layer rend la main avec l'image en cours |
| 10 | supprimer `lux_image` | le processus `python.exe` du serveur disparaît |

Réglages LuxCore (arrêt, caustiques, débruitage, interpréteur, ids des masques,
**motion blur**) : sur `lux_renderer`, pas sur le layer.

### C. Si quelque chose plante ou s'affiche mal : basculer en un clic

Le risque connu (§14) : Clarisse traite `LayerLux` comme un Layer 3D, et
l'Image View ou la 3D View pourraient essayer de piloter elles-mêmes son
renderer. Dans ce cas :

1. relancer Clarisse si elle a planté (noter la dernière ligne de
   `%APPDATA%\Isotropix\Clarisse\luxcore_layer.log`) ;
2. dans `luxcore_layer_make_scene.py`, remplacer `LUX_CLASS = "LayerLux"` par
   `LUX_CLASS = "LayerLuxSimple"` (ou, sur une image existante, *Add Layer* →
   `LayerLuxSimple`) et refaire A.2. Même rendu ; les AOV se cochent dans le
   groupe **aov** du layer, les réglages LuxCore sont sur le layer.

### D. En cas d'échec, noter

- Server State reste « démarrage du serveur… » puis « lien coupé » → lire
  `%APPDATA%\Isotropix\Clarisse\luxcore_server.log` ;
- « interpréteur introuvable » → relancer l'installation (elle écrit
  `%APPDATA%\Isotropix\Clarisse\clarisse_add_luxcore.json`) ;
- l'image reste noire mais Server State avance → la vue ne redemande pas l'image ;
- en rendu sur disque, une frame en échec (serveur impossible à lancer, `error`
  du serveur) sort en **image noire transparente** avec une ligne `ERREUR
  [LayerLux]` au Log (§19, L-5) : cnode, lui, sort quand même en code 0.

---

## 6. Risques et écarts

- **Calibrage des lumières** : mesuré contre le moteur de Clarisse, §7 ; la
  conversion est faite au serveur (contrat v2.1). Le spot Clarisse décroît en
  cosinus hors de l'axe (c'est une lumière plane), le spot LuxCore est uniforme
  dans son cône : jusqu'à ~13 % d'écart au bord d'un cône de 60°.
- **`cone_angle`** du spot : la doc de référence le décrit comme « the field
  angle of the outgoing beam » (`LightPhysicalSpot.html`), c'est-à-dire
  l'angle **total** du faisceau. Le client envoie donc `cone_deg =
  cone_angle / 2` (demi-angle LuxCore, attendu par le serveur). Lecture de la
  doc, pas encore confrontée à un rendu Clarisse.
- **Débruitage** : au premier passage, les images débruitées sous 8 spp
  étaient fausses (valeurs ~10⁹, alpha nul par blocs) ; le serveur ne les
  débruite plus (`contract-changes.md`, session serveur §3). Plus vu ensuite.
- **Pas de verre en v1** : la scène d'essai demandée (« sphère de verre »)
  ne peut être que grise tant que les matériaux v2 n'existent pas.
- **Fov vertical** de `CameraPerspective` : tiré de la doc de référence et
  cohérent avec l'image LuxCore ; pas encore comparé pixel à pixel à un rendu
  Clarisse. Idem pour le sens −Z des lumières `area`.
- **Primitives non polymesh** (`GeometrySphere`, `GeometryBox`…) ignorées.
- Le premier export a pris jusqu'à 1,6 s dans le fil d'évaluation (première
  construction des géométries par Clarisse) ; les mises à jour < 1 ms.
- Un serveur qui meurt n'est pas relancé tout seul : changer
  `server_python` le relance.

---

## 7. Calibrage des lumières contre le moteur de Clarisse

`luxcore_layer_calib.py` (2e passe de `luxcore_layer_run.py --real`) rend la
**même scène** deux fois dans cnode : moteur de Clarisse (Layer3d +
`RendererRaytracer`, 64 échantillons, matériau `MaterialPhysicalDiffuse` 0,5
en `override_material`, c'est-à-dire le gris par défaut du serveur, kd 0,5)
et LuxCore (LayerLux). Une lumière à la fois, intensity 1, exposure 0,
320×180. Régions : bande de sol en bas (`320x14+0+164`) et haut de la sphère
(`14x8+153+64`), vérifiées sur l'image.

### Mesures brutes (sans conversion), rapport Clarisse / LuxCore

| Lumière Clarisse | → LuxCore | sol | sphère | facteur retenu |
|---|---|---|---|---|
| `LightPhysicalEnvironment` (sans texture) | `constantinfinite` | 1,000 | 0,987 | **1,0** |
| `LightPhysicalPlane` | maillage émetteur | 0,989 | 0,930 | **1,0** |
| `LightPhysicalSphere` (rayon 0,005 et 0,5) | `point` | 3,135 | 3,10 | **3,12** (≈ π) |
| `LightPhysicalDistant` | `distant` | 10,55 | 10,35 | **10,45** |
| `LightPhysicalSpot` (cônes 120° et 60°, rayons 0,1 et 0,5) | `spot` | 0,873 au centre du faisceau | — | **0,87** |

Faits mesurés au passage :
- côté Clarisse, `intensity` du distant = **éclairement** : sol =
  0,5/π × 1 × cos 30° = 0,138, mesuré 0,1379 ;
- l'intensité de la sphère et du spot Clarisse **ne dépend pas du rayon** ;
- environnement : même niveau des deux côtés, mais LuxCore le montre en fond
  (ciel blanc à intensité 1), Clarisse non (fond noir) ;
- facteurs envoyés à la session serveur, qui les applique (conversion au
  serveur, contrat v2.1). Le banc `--real` vérifie ensuite moins de 20 %
  d'écart par lumière et par région.

### Transformation de vue : pas de double gamma

Le canal d'image est **linéaire de bout en bout** : serveur en
`TONEMAP_LINEAR` échelle 1 (`lux_server.py`), copie brute des float32 par le
layer, et le canvas du layer entre dans le même pipeline d'image que celui
d'un Layer 3D. Preuve chiffrée : environnement de 1 sur un gris 0,5 → sol à
**0,4990 côté Clarisse, 0,4988 côté LuxCore** dans les EXR écrits en
`ROLE_SCENE_LINEAR`. L'Image View applique donc la même LUT d'affichage aux
deux : aucun gamma n'est ajouté ni par le serveur ni par le layer.

### Cadrage

La comparaison a révélé un défaut de cadrage côté serveur : LuxCore applique
`fieldofview` au **plus grand côté** de l'image, le serveur supposait le plus
petit (image ×1,77 trop serrée). Signalé avec mesures (bord du sol à ±5 m :
x = 68…251 attendu et rendu par Clarisse), corrigé par la session serveur.
Le client continue d'envoyer le fov horizontal.

### Résultat avec les facteurs appliqués au serveur (`--real`, 2026-12-02)

Rapport LuxCore / Clarisse, sol / sphère : env 1,000 / 1,013 · distant
0,990 / 1,010 · point 0,995 / 1,007 (rayons 0,005 et 0,5) · spot 1,063 /
1,085 · area (plane, plane_r2) 1,010 / 1,080 et 1,009 / 1,082. **Tous à moins
de 9 %** (l'area, un temps à 4,04, est corrigée au serveur : facteur 0,25,
gain = I/A, `light_calibration.json`).
Fond : Clarisse ne montre pas ses lumières à la caméra (`unseen_by_camera` =
yes par défaut) ; le client envoie désormais `light.camera_visible`, au
serveur de cacher l'environnement.

Planches regardées : `native/build/luxcore_layer_out/calib/planche_clarisse_luxcore.png`
(gauche Clarisse, droite LuxCore, une ligne par lumière).

---

## 8. Robustesse (production ready, critères 1, 2, 7)

### Ce que fait le layer

- **Job Object** (`lux_link.cpp`, `server_job`) : le serveur est lancé
  suspendu, rangé dans un Job Object `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`
  propre au processus Clarisse, puis relâché. Quand `clarisse.exe` (ou
  `cnode.exe`) se termine, de quelque façon que ce soit, Windows tue le
  serveur : **aucun orphelin**.
- **Relance automatique** : si le processus meurt ou que le lien tombe, le
  minuteur resalit l'image (au plus 1 fois/s) et `get_image` relance le
  serveur, avec un export complet. Au plus **3 relances par fenêtre de
  60 s** ; au-delà, abandon avec un message. Tout réglage touché par
  l'utilisateur (`render_mode`, `caustics`, `halt_spp`, `server_python`)
  réautorise.
- **Message dans l'image** (`lux_font.h`, police 5×7) : tant qu'il n'y a pas
  d'image LuxCore — démarrage, relance, échec, abandon, interpréteur
  introuvable, aucune caméra active — l'image affiche l'état en clair sur fond
  sombre, avec le chemin du journal. Même texte dans `server_state` et le Log.
- **Données du serveur assainies** : NaN et infinis remplacés par 0 à la
  copie ; une trame annoncée à plus de 16 Mo coupe le lien (flux corrompu) →
  relance.

### Banc de pannes — `luxcore_layer_run.py --faults` : **20 verdicts, 0 échec**

Faux serveur à modes de panne (`CLARISSE_LUX_FAKE_FAULT`, lu à chaque
démarrage). Images classées automatiquement (`faults/*.png`, regardées).

| Panne provoquée | Résultat |
|---|---|
| serveur tué par `taskkill /F` en plein rendu | relancé (nouveau PID), image revenue, « relances : 1 » |
| serveur qui meurt à chaque démarrage (python cassé, port pris) | 3 relances puis abandon, plus aucune tentative ; message dans l'image |
| l'utilisateur touche un réglage | relance, rendu repris |
| interpréteur introuvable | « lancement du serveur impossible : interpréteur introuvable : … » dans l'image et le Log ; rendu repris quand on le remet |
| serveur qui publie NaN / ±infini | image à 0, aucune valeur non finie |
| trame de taille absurde | lien coupé, relance, rendu repris |
| aucune caméra active | message dans l'image, pas de plantage |
| scène vidée (géométrie et lumière supprimées) | `delete` envoyés, rendu continue |
| layer détruit | serveur terminé |
| **cnode tué brutalement** (`taskkill /F`, comme un plantage de Clarisse) | **serveur terminé avec lui** (Job Object) |

---

## 9. Scène lourde (production ready, critère 4) — `luxcore_layer_run.py --perf`

Grille de 708 × 708 spans = **1 002 528 triangles**, 502 681 sommets avec UV,
faux serveur (temps côté Clarisse, fil d'évaluation) :

| Opération | Avant optimisation | Après |
|---|---|---|
| export complet (construction de la géométrie par Clarisse comprise) | 610 ms | **272 ms** |
| déplacement d'un objet (`xform` seul) | 0,2 ms | 0,2 ms |
| changement de géométrie (relecture + envoi) | 588 ms | **219 ms** |
| lumière modifiée | 390 ms | **64 ms** |

Optimisations : la soudure des sommets passe par un chemin direct quand chaque
point n'a qu'une UV et une normale (sinon table de hachage) ; positions lues
d'un bloc (`get_positions`) ; empreinte par mots de 64 bits ; la charge est
**déplacée** jusqu'à la socket, jamais recopiée ; salissures par catégorie
(géométries / lumières / caméra). Le groupe `__geometries__` par défaut
contient aussi les lumières : toucher une lumière salit encore la géométrie
(0x7ff), d'où les 64 ms restants (empreinte d'1 M de triangles).

**Mémoire** : +283 Mo de mémoire privée **engagée mais non touchée**
(ensemble de travail +16 Mo), rendue à la destruction du layer, **fixe**
(même valeur à 160×90 et 1280×720, avec ou sans serveur, avec une grille de
10 spans ou d'1 M de triangles). La sonde `LayerProbe` fait exactement pareil
(+293 Mo), le Layer 3D non (+11 Mo) : c'est Clarisse qui réserve ce bloc pour
un layer qui rend son propre canvas. Piste pour l'éviter : écrire dans le
canvas de la pyramide (`get_pyramid_source_image`, déjà utilisé par la voie 0
de la sonde) au lieu de rendre un canvas à nous. Non fait.

Instances (critère 4) : pas encore — bloc « géométries » du v2.

Avec instances (même banc, `LUX_PERF_INSTANCES=10000`) : grille d'1 M de
triangles **+ un scatterer de 10 000 sphères** (2,2 M de triangles instanciés,
1 seule forme de 224 triangles + 10 000 matrices) — export complet **235 ms**,
déplacement du scatterer **5 ms** (les matrices seules), mémoire inchangée.

---

## 10. Géométries v2 : primitives, subdivision, instances

Sonde : `native/tests/luxcore_layer_geo_probe.py` avec `LUX_LAYER_DIAG=1` (le
layer journalise, pour chaque objet, ce que rendent `get_geometry`,
`get_tessellation`, `get_geometries` et l'API des arbres). Mesuré :

| Objet Clarisse | `get_geometry` / `get_tessellation` | Ce que le layer envoie |
|---|---|---|
| `GeometryPoly*`, Alembic/USD mesh | `PolyMesh` / `PolyMeshSmoothed` | `mesh` (comme avant) |
| polymesh avec `enable_subdivision_surface` | `PolyMesh` / `TessellationMesh` | `mesh` = la **cage** + `subdiv` = `raytrace_tessellation_level` (1..6) ; subdivision faite au serveur (forme LuxCore `subdiv`) |
| `GeometrySphere`, `GeometryBox`, `GeometryCylinder` | l'objet analytique lui-même, **aucun maillage** | `mesh` tessellé par le layer (`lux_prims.h`) : sphère 64×32, boîte 12 triangles, cylindre 64 segments ± couvercles (`show_caps`). Formes mesurées : centrées, cylindre d'axe Y, `size` = dimensions totales |
| `GeometryPointCloud` (et toute `GeometryParticle`) | `ParticleCloud` | rien : c'est un support d'instances |
| `SceneObjectScatterer`, `SceneObjectCombiner` (tout `SceneObjectTree`) | — | `get_geometries` : une entrée par instance (prototype, matrice monde). Une **`shape`** par prototype, envoyée une fois, et un ensemble **`instances`** par (arbre, prototype) |
| autres (volumes, fur, `GeometryUsd*` analytiques…) | — | ignoré, un avertissement par objet |

API (toutes trouvées dans les en-têtes) : `ModuleGeometry::get_tessellation`
(`module_geometry.h:213`), `ModuleSceneObject::get_geometries`
(`module_scene_object.h:665`, virtuelle — **vtable vérifiée** : combiner et
scatterer rendent les bonnes matrices), `ModuleSceneObjectGeometry::
get_scene_object / get_global_matrix`, `ModuleSceneObjectTree::
get_base_objects / get_instance_count / get_instance_final_matrix /
get_support` (`module_scene_object_tree.h`, exportées),
`ModuleObject::get_resource` (`module_object.h:422`, appel qualifié),
`CoreBaseObject::get_class_info_name` (`core_base_object.h:36`).

Ops nouveaux (`shape`, `instances`, `mesh.subdiv`) : demande dans
`docs/contract-changes.md`, envoyée à la session serveur.

**Piège pour les scripts** : la liste de prototypes d'un scatterer est une
**table** (`geometry`, `id`, `probability`). Remplir la seule colonne
`geometry` laisse le scatterer vide — 0 instance, même pour le moteur de
Clarisse. Il faut `AddValues` sur les trois colonnes.

### Banc — `luxcore_layer_run.py --geo` : **13 verdicts, 0 échec**

Faux serveur (valide `shape`/`instances`/`subdiv`) : sphère analytique de
rayon 0,75 → boîte englobante ±0,75 ; boîte 1×2×3 → 12 triangles ±(0,5, 1,
1,5) ; cylindre r 0,25 h 2 fermé ; polysphère subdivisée → cage + `subdiv=3` ;
nuage support non envoyé ; scatterer → 1 forme + 50 instances ; combiner → 2
ensembles d'1 instance, matrice = place de la boîte (2, 1, 0) ; déplacement du
scatterer → `instances` seul (x +3 mesuré) ; prototype modifié → `shape` +
`instances` ; scatterer supprimé → ensemble et forme retirés.

Reste : les shading groups multiples (un `mesh` par groupe, v2.3) arrivent
avec le bloc matériaux ; le rendu réel des instances attend les ops côté
serveur.

---

## 11. Caméras (v2.5), visibilités et lumières par layer (v2.6)

Attributs relevés dans cnode (`CameraPerspective`, `…Advanced`,
`CameraOrthographic`, `CameraPanoramic`, `CameraFisheye`, `CameraBokeh`). La
scène est en **mètres** : `focal_length` vaut 0,05, `horizontal_aperture`
0,036.

| Caméra Clarisse | `camera` envoyé |
|---|---|
| `CameraPerspective` | `perspective`, `fov_deg` horizontal depuis `field_of_view` (vertical) ; DOF : focale = celle d'un film de 24 mm de haut au même champ vertical (approximation, la classe n'a pas de focale) |
| `CameraPerspectiveAdvanced`, `CameraBokeh` | `perspective`, `horizontal_field_of_view`, DOF avec `focal_length` ; `blades` de la caméra bokeh |
| `CameraOrthographic` | `orthographic`, `ortho_width` = `size` |
| `CameraPanoramic` | `spherical` (360 × 180 ; partiel ou stéréo → avertissement) |
| `CameraFisheye` | perspective plafonnée à 170°, avertissement |

DOF : `lens_radius` = focale / (2 · `f_stop`), `focus_distance` = attribut ou
distance au `focus_object` le long de l'axe de visée (−Z de la caméra).

**Par layer** : le layer n'envoie que les objets de ses groupes
`__geometries__` / `__lights__` (comme un Layer 3D). Visibilités par objet
(`unseen_by_camera/reflections/refractions/gi`, `cast_shadows`) →
`visibility` sur `mesh`/`instances`. Chaque lumière reçoit un `group` de
radiance stable (AOV `RADIANCE_GROUP`). Le light linking objet ↔ lumière n'a
pas d'équivalent dans LuxCore : non traduit.

Banc `--geo` : **22 verdicts** (les 13 des géométries + visibilité, groupes,
6 caméras dont DOF par objet : focus 10,0000 et `lens_radius` 0,003600
attendus et mesurés ; avancée 0,05 / 5,6 = 0,008929).

---

## 12. Rendu final bloquant — batch et Render Manager (étude Render/AOV, étape 1)

- `get_image` en `QUALITY_FULL` **bloque** jusqu'à la fin du rendu quand
  `render_mode` = Final, **ou hors interface** (`AppBase::get_type() !=
  TYPE_GUI`, lu par `GetProcAddress` comme la sonde) : synchronisation, `render
  final` (`halt_spp`, `halt_time` si > 0) envoyé à chaque fois, puis attente
  d'un `status done` **compté** (`LuxStatus::done_count`) et d'une image publiée
  après la demande. Nouvel attribut `halt_time` (s).
- Les bancs cnode qui jouent l'Image View demandent l'interactif par
  `CLARISSE_LUX_CNODE_INTERACTIVE=1` (posé par `luxcore_layer_run.py`).
- Pièges mesurés en route (tous corrigés) :
  1. un `get_image` d'aperçu (qualité réduite) renvoyait le serveur en
     interactif → seuls les appels en pleine qualité décident du mode ;
  2. dans `cnode <projet>`, `must_stop_evaluation()` répond **vrai** dès le
     premier rendu → 1000 rendus avortés en 300 s, aucun fichier : l'attente
     n'écoute l'interruption qu'en interface ;
  3. le minuteur resalissait l'image à chaque image publiée → en final il ne
     resalit plus rien ;
  4. **écrire `server_state` resalit l'image** (même en `output "none"`) →
     254 rendus finals en 120 s : en final, l'état n'est écrit que dans le Log ;
  5. le n° d'image doit être relevé **après** la synchronisation (un changement
     de résolution recrée la mémoire partagée, numérotée à partir de 1) ;
  6. un `done` suivi aussitôt d'un autre `status` se perdait au sondage →
     compteur de `done`.
- Banc `luxcore_layer_run.py --batch` : **6 verdicts, 0 échec** — rendu
  bloquant dans un script (32 spp atteints, 1,4 s), puis `cnode batch.project`
  **sans script** (le chemin du Render Manager) : `batch_layer00001.exr` et
  `batch_image00001.exr` écrits avec l'image du rendu fini, un seul rendu final
  par image.
- Non vérifiable sans interface : progression (`update_region` en tuiles) dans
  l'Image View en mode Final — non fait, le Final GUI bloque sans barre.

## 13. État au 2026-12-02 (nuit) et suite (pour la reprise)

Bancs verts, **pour les deux classes** (`LayerLux` et `LayerLuxSimple`) :
faux serveur 26, `--faults` 20, `--geo` 23, `--batch` 12 (AOV dans les EXR de `cnode <projet>`, un seul final par frame, échecs L-5/L-6), `--aov` 38, `--real`
25 (éditions vues, calibrage 14 régions à moins de 9 %, DEPTH en Z). Image
`--look` regardée (§16). Étapes de l'étude Render/AOV §7 faites : 1 à 8 ; 9
caduque (le serveur a mesuré que `visibility.indirect.*` ne fait rien dans
LuxCore 2.11).

Reste, hors de ce que le layer peut faire seul :
1. **Serveur** : `render.denoise` ignoré ; `SAMPLECOUNT` non publié
   (`contract-changes.md`, entrée « refonte AOV »).
2. **Renderer** : ses groupes `lux_*` déclarés à l'enregistrement ne sont plus
   dans le registre au rendu (le layer compense, §14).
3. **Romain, dans Clarisse ouvert** : §5 (Image View, 3D View, AOV Editor,
   sélecteur de canal, Render Manager). C'est le seul juge de la variante
   `ModuleLayer3d` ; `LayerLuxSimple` est prête en cas de refus.
4. Non fait : `hello_ok.gpu = false` n'est pas lu à part (l'`error` du serveur
   s'affiche déjà dans l'image et le Log) ; les AOV ne sont pas
   dé-prémultipliés à la main (Clarisse le fait sur les AOV, non mesuré sur
   une silhouette) ; mémoire engagée fixe de ~283 Mo par layer (§9).

---

## 14. Refonte AOV : `LayerLux` en `ModuleLayer3d` (étude Render/AOV §2.6)

**Pourquoi** : l'AOV Editor natif ne s'ouvre que sur un `ModuleLayer3d` et
liste les AOV que le renderer du layer annonce (`cb_get_aovs`). Décision de
Romain : AOV dans l'AOV Editor. Donc :

- `LayerLux` = module C++ dérivé de `ModuleLayer3d` (disposition de l'en-tête
  vérifiée par l'étude : 960 octets, comme le natif), CID qui recopie les
  attributs de Layer3d (généré, `luxcore_layer_gen_cid.py`). Il hérite donc de
  `selected_aov_list`, `enabled_aov_list`, `matte_objects`… ;
- son renderer est un `RendererLux` (`native/luxcore_renderer/`) : l'AOV Editor
  y trouve les 28 AOV de `luxcore_aov_table.h` ; les réglages LuxCore y sont
  lus (`halt_spp`, `halt_time`, `caustics`, `caustics_idle_s`, `denoise`,
  `server_python`, `object_mask_id`, `material_mask_id`, motion blur). Sans
  `RendererLux` : valeurs par défaut et un avertissement dans le Log. Un
  changement sur le renderer est relevé par le minuteur (4 fois par seconde) ;
- `LayerLuxSimple` = l'ancienne base `ModuleLayerScene`, même code (template
  `LayerLuxT<Base>`), AOV par cases `aov_<groupe>`.

**Chemin d'un AOV** :
1. liste voulue : `selected_aov_list[i]` dont `enabled_aov_list[i]` est vrai
   (ou cases cochées) ; un nom hors table (AOV natif de Clarisse) → avertissement ;
2. `render` porte `outputs: [{type}, {type, id}]` — en final et en batch
   toujours, en interactif seulement si `aov_interactive` ;
3. mémoire partagée dimensionnée par le client pour l'ancienne ET la nouvelle
   table (le serveur rouvre le mapping à `hello` avec l'ancienne) ; `n_aov` et
   les offsets sont relus dans l'en-tête à chaque image, bornes vérifiées ;
4. canaux du canvas : noms lus dans le registre (`get_channel_names`), créés en
   32 bits, écrits par `fill_tiles` ; l'EXR prend la profondeur **du groupe**
   (mesuré : `depth.Z` FLOAT, `albedo.*`, `lux_*` HALF). `albedo.alpha`
   (LuxCore n'a que RGB) = alpha du beauty. Le canvas est recréé quand la liste
   change : un AOV décoché disparaît de l'image et de l'EXR (mesuré).

**Piège mesuré** : les groupes `lux_*` que `RendererLux` déclare dans
`on_register_module` ne sont plus dans le registre au moment du rendu ; seul
`cb_get_aovs` (appelé par l'AOV Editor) les redéclare. `LayerLuxSimple` (sans
AOV Editor) écrivait donc `depth`/`albedo` mais pas les `lux_*`. Le layer
déclare lui-même un groupe manquant, avec les paramètres de la même table.

**Banc `--aov`** (faux serveur qui publie, pour la sortie k, la valeur
10(k+1)+canal, +0,5 dans le quart haut) : EXR relu par OpenEXR, 11 canaux
vérifiés pour chaque classe, lignes dans le bon sens.

## 15. Interpréteur de l'installeur

`server_python` vide **ou** égal à l'ancienne valeur par défaut
(`…\Python313\python.exe`) → `server_python` de
`%APPDATA%\Isotropix\Clarisse\clarisse_add_luxcore.json` (écrit par
`install.py`) ; fichier absent → l'ancienne valeur. `server_script` du même
fichier est pris s'il existe (après `CLARISSE_LUX_SERVER_SCRIPT`). Le Log dit
d'où vient l'interpréteur. Banc `--aov` : json pointant vers un chemin absent →
« interpréteur introuvable : C:\nexistepas\python.exe » dans l'image ; json
corrigé + un réglage touché → serveur lancé.

## 16. Matériaux, shading groups, overrides, mattes (étapes 6-7, contrat v2.2-v2.4)

**Affectation** (lue par attributs, mesurée par `luxcore_layer_mat_probe.py`) :
`shading_groups` (noms) et `materials` (un objet par groupe,
`default://material` si rien). Priorité : `override_material` du layer >
`override_material` de l'objet > matériau du groupe. `shading_layer` du layer :
non traduit (avertissement). Un objet à plusieurs groupes → **un `mesh` par
groupe utilisé**, id `<objet>|<groupe>`, sommets compactés
(`PolyMesh::get_polygon_shading_groups`). Instances : matériau du 1er groupe
du prototype.

**Lecture** (`lux_scene.h`, `MatExport`) : nodes `Lux*` par l'algorithme
générique de `docs/luxcore-materials.md` (groupes `lux`/`lux_common`, `__`→`.`,
`lux_optional`, `{"tex"}`, `{"mat"}`, chaînes vides omises) ; une référence de
`mix`/`twosided`/`glossycoating` vide → gris + avertissement. Ordre : textures,
puis matériaux en post-fixe, puis les maillages. Un matériau ou une texture
n'est renvoyé que si son message change ; les inutilisés sont retirés.

**Traduction des natifs (v2.4)** — noms d'attributs relevés dans cnode :

| Clarisse | LuxCore |
|---|---|
| `MaterialPhysicalDiffuse` | `matte`, kd = `front_color` × `front_gain` |
| `MaterialPhysicalStandard` | `disney` (basecolor = `diffuse_front_color` × strength, roughness = `specular_1_roughness`, specular = ½ `specular_1_strength`) ; si `transmission_strength` ≥ 0,5 → `glass`/`roughglass` (kt, kr, `transmission_index_of_refraction`) ; `emission_*` → `emission` |
| `MaterialPhysicalDielectric` | `glass` / `roughglass` (kr, kt × gains, `index_of_refraction`, `roughness`) |
| `MaterialPhysicalDisneyPrincipled` | `disney`, propriété pour propriété |
| `MaterialPhysicalEmitter` | `matte` noir + `emission` = couleur × poids × 2^exposure |
| `MaterialPhysicalShadowCatcher` | `matte` blanc + `shadowcatcher.enable` |
| `MaterialPhysicalReflection` | `mirror` (rugosité 0) ou `metal2` + texture `fresnelcolor` |
| `TextureMapFile` sur une entrée couleur | `imagemap` (gamma 1 pour .exr/.hdr/.tx, 2,2 sinon ; `uv_scale`) |
| `TextureConstantColor` | `constfloat3` |
| gain ≠ 1 sur une entrée texturée | texture `scale` intermédiaire |
| `opacity` < 1 | `transparency.front` (une OPACITÉ dans LuxCore, sans inversion) |
| autre | gris du serveur + avertissement nommant le node |

Ces correspondances sont des approximations raisonnables (unités d'émission,
Fresnel, SSS non calibrés contre le moteur de Clarisse).

**Mattes** : `matte_objects` du layer et `matte_object` de chaque objet.
Clarisse : `matte_alpha` 0 = trou dans le layer, 1 = noir opaque — **défaut 1
sur un objet, 0 sur le layer**. LuxCore : `lux:holdout` (alpha 0, l'objet
garde son ombre) ou `lux:matte_noir` ; valeurs intermédiaires et couleurs de
matte non noires → le plus proche + avertissement. Piège de script :
`matte_alpha` d'un objet est grisé tant que `matte_object` est faux, une
valeur posée avant est ignorée.

**Light linking** (`lights` d'un objet, `shadow_group` d'une lumière) : sans
équivalent LuxCore, avertissement ; à refaire au compositing avec les AOV
`lux_light_group_N` (le Log liste « groupe de lumières N = <lumière> » ; les
1re lumière → `lux_light_group_0` (groupe de radiance LuxCore 1), jusqu'à 8
lumières ; au-delà, pas d'AOV et un avertissement — revue L-19). `object_id` : un par objet (Log : « id d'objet LuxCore N »),
pour `lux_object_id`/`lux_object_mask`.

**Banc `--aov`** : 25 verdicts côté cnode (ordre textures/matériaux/maillages,
glass générique, Diffuse + constante × gain, damier branché, Standard→disney,
OBJ à 2 groupes → 2 meshes matA/matB, object_id partagé, édition d'un matériau
→ un seul `material`, édition d'une texture → un seul `texture`, override du
layer posé/retiré, matte posé/retiré, motion blur, AOV).

**Image regardée** (`--look`, vrai serveur, 320×180) :
`native/build/luxcore_layer_out/LayerLux/look_planche.png` — sphère de verre
(réfraction du damier), sphère rouge (Standard → disney), sol en damier
`Lux*`, boîte matte : noire dans le beauty, **trou dans l'alpha**, ombre
conservée sur le sol.

## 17. Motion blur (étape 8)

Réglages : renderer du layer (RendererLux, ou tout RendererRaytracer pour
`LayerLuxSimple`) — `motion_blur_mode` 2 ou 3 ; `motion_blur_settings` 1 =
attributs du renderer (`sample_count`, `direction` −1/0/1, `length` en part de
frame, `shutter_begin/end`), 0 = préférences du projet (lues sur `AppBase`,
garde-fou si les valeurs sont absurdes). Sans renderer : pas de flou.

Obturateur : frame évaluée (`AppBase::get_evaluation_frame`) → secondes par
l'horloge du projet (`OfTime::frame_to_time`) ; intervalle de longueur
`length × durée d'une frame`, arrière/centré/avant, puis réduit à
`[shutter_begin, shutter_end]`. Clés : `get_global_matrix_at(t)` à N temps
réguliers ; un objet immobile n'en reçoit pas. Messages : `mesh.motion` /
`xform.motion` et `camera.shutter_open/close` (+ `camera.motion` si la caméra
bouge). Des clés qui disparaissent → le maillage est renvoyé (un `xform` ne les
efface pas côté serveur). Instances : pas de flou (avertissement). Pas de flou
de déformation (LuxCore ne l'a pas).

Banc `--aov` : sphère animée (clés ±10 m à ±10 frames), 3 clés sur une
demi-frame centrée : temps −0,0104 / 0 / +0,0104 s à 24 i/s, x = −0,25 / 0 /
+0,25 — **le temps est bien en secondes** ; obturateur caméra identique ; flou
coupé → sphère renvoyée sans clés.

**Vrai serveur** : un temps, `lux_server.py` mourait sur tout `mesh.motion`
(maillage d'origine libéré alors que LuxCore l'enveloppait dans un maillage en
mouvement) ; corrigé côté serveur le 2026-12-02. La reproduction
`native/tests/luxcore_layer_mb_repro.py` passe dans les 5 cas, et l'image
`--look` avec flou a été regardée :
`native/build/luxcore_layer_out/LayerLux/look_planche_flou.png` (sphère rouge
étirée horizontalement, alpha adouci de même).

## 18. Prises de banc (variables d'environnement)

| Variable | Effet |
|---|---|
| `CLARISSE_LUX_SERVER_SCRIPT` | remplace `lux_server.py` (faux serveur) |
| `CLARISSE_LUX_CONFIG` | remplace `%APPDATA%\…\clarisse_add_luxcore.json` |
| `CLARISSE_LUX_ALLOW_SCENE_PYTHON` | `1` : accepte un `server_python` de scène (`python*.exe` seulement) ; posée par le lanceur, sauf au banc `--aov` |
| `CLARISSE_LUX_SERVER_LOG` | journal du serveur ailleurs (le chemin par défaut est commun à tous les serveurs de la machine : deux bancs en parallèle s'écrasent leur journal) |
| `CLARISSE_LUX_CNODE_INTERACTIVE` | cnode en interactif au lieu du final bloquant |
| `LUX_LAYER_DIAG` | sonde des géométries (§10) |
| `LUX_LAYER_CLASS`, `LUX_TESTS_DIR` | posées par le lanceur pour les scripts cnode |

## 19. Revue indépendante (`docs/revue-luxcore.md`) : constats L-*

| Réf. | Gravité | Traitement | Preuve |
|---|---|---|---|
| L-1 | critique | **corrigé** : vue de la mémoire partagée lue et (dé)mappée sous `m_shm_mutex` (`peek_frame`, `read_image`, `read_aov`, `create_shm`) | lecture du code ; bancs base (changement de résolution sous minuteur) verts. La course elle-même ne se provoque pas à coup sûr |
| L-2 | majeur | **corrigé** : handle du processus lu, écrit, fermé sous `m_mutex` ; les autres fils lisent un drapeau atomique | bancs `--faults` (serveur tué, relances) |
| L-3 | majeur | **corrigé** : `TerminateProcess` après la grâce de 3 s, **avant** de joindre le fil d'entrées-sorties (un `send` bloqué échoue alors) | `--faults` (destruction, serveur tué) |
| L-4 | majeur | **corrigé** : `clarisse_add_luxcore.json` fait foi. Un `server_python` de scène différent n'est accepté que s'il désigne un `python*.exe` **et** qu'il figure dans la liste `allowed_python` du json (ou que la variable de banc `CLARISSE_LUX_ALLOW_SCENE_PYTHON=1` est posée) ; sinon il est **refusé** (Log, état du layer) et l'interpréteur du json sert. `server_script` ne vient jamais de la scène | `--aov` : cmd.exe refusé sans json ; `C:\Autre\python.exe` hors liste refusé avec json, pas de relance |
| L-5 | majeur | **corrigé, avec une limite** : en batch, un final en échec rend « pas d'image » et une ligne `ERREUR` au Log. Clarisse écrit alors un fichier **noir transparent** (mesuré) et cnode sort en 0 : aucune API connue ne fait échouer le job depuis un layer | `--batch` : interpréteur introuvable et `error` serveur → EXR max 0, ERREUR au Log |
| L-6 | majeur | **corrigé** : `wait_final` sort sur une `error` dont `failed_op` vaut `render` | `--batch` : faux serveur `render_error` → 4,5 s au lieu de 6 h |
| L-7 | hypothèse | non changé : `done` compté + image publiée après la demande ; un id de requête demanderait le serveur | à voir si une animation batch écrit l'image d'avant |
| L-8 | majeur | **non fait** : file d'envoi sans borne (défilement de timeline sur un gros maillage déformé) | à faire avec le serveur (remplacer un `mesh` en attente du même id) |
| L-9 | majeur | **corrigé** : charge > 4 Gio refusée avec un message clair au Log | lecture |
| L-10 | hypothèse | **atténué** : compteur d'évaluations en cours, attendu (30 s max) par le destructeur ; `wait_final` sort si le layer est détruit | à tester dans Clarisse (supprimer le layer pendant un Final) |
| L-11 | hypothèse | **atténué** : l'ancien canvas est gardé un appel de plus avant libération | à tester dans Clarisse |
| L-12 | mineur | **réglé par la refonte** : `on_attribute_change` ne prend plus aucun verrou (drapeaux atomiques) | — |
| L-13 | mineur | **corrigé** : journal du serveur en ajout, une ligne d'en-tête par lancement, remis à zéro au-delà de 20 Mo ; `CLARISSE_LUX_SERVER_LOG` pour les bancs | — |
| L-14 | mineur | **corrigé** : handle du journal héritable seulement le temps du `CreateProcess` ; repli explicite sans liste de handles | — |
| L-15 | mineur | non fait (côté serveur : écouter sur le port 0 et publier le port) | — |
| L-16 | mineur | **corrigé** : échec de `create_shm` au changement de résolution → réexport complet au prochain essai, raison affichée | — |
| L-17 | mineur | **corrigé** : indices vérifiés sur tous les chemins, positions non finies → 0 (noté au Log) | — |
| L-18 | mineur | **corrigé** : focale / ouvertures ≤ 0 → valeurs par défaut + avertissement | — |
| L-19 | mineur | **corrigé** : `lux_light_group_k` = groupe de radiance k+1 = (k+1)-e lumière ; au-delà de 8, avertissement | `--aov`, `--batch` (`lux_light_group_0` dans l'EXR) |
| L-20 | mineur | **réglé par la refonte** : table v2.7 lue, `n_aov` ≤ 64, canaux ≤ 4, offsets bornés en 64 bits, nom borné à 32 | `--aov` |
| L-21 | mineur | **réglé par la refonte** : les réglages de RendererLux sont lus. Le `\` du CID de RendererLux (fichier de la session renderer) n'importe plus : avec le json de l'installeur, l'attribut n'est pas utilisé | — |
| L-22 | mineur | **corrigé** : paires de substitution UTF-16 combinées | lecture |

Étude méga-scènes (`docs/megascenes-luxcore.md` §5), côté layer :
- **n° 1, double rendu** : corrigé. Un maillage n'est renvoyé que si son
  empreinte change, et un final n'est pas relancé si rien n'a été envoyé
  depuis le dernier final mené à `done` avec le même en-tête. Banc `--batch` :
  1 rendu final par frame dans `cnode <projet>`.
- **n° 3, matrices d'instances** : lues par `get_base_objects` /
  `get_instances` / `get_instance_final_matrix` (ressources de l'arbre
  réclamées d'abord), repli sur `get_geometries`. Banc `--geo` vert (positions
  du scatterer et du combiner vérifiées) ; gain mémoire à 10⁷ instances non
  remesuré ici.
- **n° 4, erreur « scène trop grande »** : une `error` arrivée depuis la
  dernière demande de rendu, sans image publiée depuis, est affichée dans
  l'image (texte) et au Log ; en batch, L-5.
