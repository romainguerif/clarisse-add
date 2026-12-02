# `LayerLux` dans le rendu de Clarisse — Render Manager, AOV, caméras, lumières, motion blur

Étude du 2026-12-02, sans code de production. Elle précise les §v2.5 à v2.7 du
contrat (`docs/contrat-pont-luxcore.md`) et se termine par les étapes
d'implémentation pour la session layer (§7) et les changements de contrat
proposés (§8, recopiés dans `docs/contract-changes.md`).

Sources, notées ainsi :
- **[H]** en-têtes du SDK reconstruit, `J:\Clarisse-SDK\include\` (fichier:ligne) ;
- **[CID]** texte des CID de `J:\Clarisse-SDK\docs\reference\technical\<Classe>.html` ;
- **[B]** chaînes / imports des binaires de Clarisse 5.0 SP14 ;
- **[S]** sonde cnode de cette étude (§9), mesurée ;
- **[L]** chaînes de `pyluxcore.pyd` 2.11.2 et source LuxCore (le wiki SDL répond 403).

---

## 0. Verdict

| Question | Réponse | Preuve |
|---|---|---|
| Le batch (cnode, Render Manager) rend-il un layer custom ? | **Oui**, comme un Layer 3D : il hérite de `Layer` les attributs `render_to_disk`, `save_as`, `first/last_frame`, `frame_step`, `format`, `LUT`, compression ; Clarisse écrit le fichier lui-même. | [CID] Layer ; [S] `customA_layer00001.exr` |
| Qu'appelle-t-il ? | **Un** `cb_get_image` par frame, en `QUALITY_FULL` (4), à la résolution de sortie, dans le fil d'évaluation. | [S] journal |
| Peut-on bloquer dans `get_image` ? | **Oui** : le batch attend (1,5 s de sommeil → « Computed in 1.665s »), puis écrit. | [S] |
| Frames | Le batch pose la frame (`AppBase::get_evaluation_frame()` = 2 à la frame 2) et **ne redemande l'image que si le layer est sale** : scène statique → l'image de la frame 1 est réécrite telle quelle ; caméra animée → `get_image` rappelé. Même comportement que le Layer 3D natif. | [S] |
| AOV : un layer custom peut-il en produire ? | **Oui, sans rien déclarer** : tout canal ajouté au canvas rendu par `cb_get_image` (`ImageMap::add_channel`) est écrit dans l'EXR multicanal du layer **et** de l'image. | [S] `depth.Z`, `lux_caustic.*`, `luxfree.value` dans l'EXR |
| Peut-il déclarer ses AOV au système ? | **Oui** : `OfChannelManager::add_layer` crée un groupe d'AOV (`lux_caustic` → canaux `lux_caustic.red/green/blue`). Il entre dans l'énumération `channel_groups` (le tag `output_layer` des layers, le sélecteur de canal). | [H] of_channel_manager.h ; [S] |
| L'**AOV Editor** (AOV Manager) | **Faisable** (§2.6, remplace la conclusion du §2.3) : LayerLux = module C++ dérivé de `ModuleLayer3d` (disposition de l'en-tête vérifiée contre le binaire), CID qui reprend les attributs de Layer3d, et un **renderer LuxCore** (module `ModuleRendererRaytracer`) dont `cb_get_aovs` annonce les AOV LuxCore : ils apparaissent dans la liste « disponibles » du layer. Reste à valider en GUI (Image View, 3D View traitent alors LayerLux comme un Layer 3D). | [B] ; [S] `disponibles AVEC renderer Lux : lux_caustic, lux_half, depth, albedo` |
| Caméras | Perspective, Perspective avancée (fit, film offset), DOF, orthographique, panoramique 360×180 : **traduisibles**. Fisheye, lames de diaphragme, squeeze, stéréo : non ou partiellement. | §4 |
| Lumières par layer | `lights` / `geometries` du layer : oui (déjà fait). Light linking par objet (`SceneObject.lights`, `shadow_group`) : **non traduisible en un rendu** (LuxCore n'a que des groupes de radiance). | §5 |
| Motion blur | Transformations d'objets et de caméra : oui (`motion.N.*`). Déformation : **non** (LuxCore ne l'a pas). | §6 |

---

## 1. Rendu batch et Render Manager

### 1.1 Les chemins de rendu

- **cnode sans `-image`** rend toutes les images et tous les layers marqués
  `render_to_disk` — c'est ce que fait le Render Manager. [S] : « Images to be
  rendered : imgA, imgA.layer_etude_aova, imgB, … ». Un layer custom y figure
  comme un Layer 3D, puisqu'il hérite des attributs du groupe `output` de
  `Layer` [CID Layer : `render_to_disk`, `save_as`, `first_frame`,
  `last_frame`, `frame_step`, `format`, `LUT`,
  `open_exr_output_compression_mode`, `metadata`].
- **cnode `-image <image>` ou `-image <image>.<layer>`** avec `-output`,
  `-format`, `-image_frames_list` : surcharge les mêmes réglages
  (`cnode -help`).
- **cnode `-script`** : après le script, cnode rend aussi les images marquées
  (constaté : `get_image` appelé après `save_project`, à la fin du script).
- `widget_render_manager.dll` [B] importe `ModuleImage::get_all_layers`,
  `ModuleImage::is_image_dirty`, `ModuleImage::get_image(quality)`,
  `RMan::use_all_images_and_layers_from_current_project` : il pilote des
  `ModuleImage` et leurs layers, sans rien d'exigé du type de layer.
- Python : `clarisse_helper.render_image(image)` (`python3/clarisse_helper.py:64-87`)
  = `compute_image(QUALITY_FULL)` puis attente de `is_image_dirty` → `get_image`.

**Le layer n'écrit aucun fichier.** Chemins, numéro de frame (`<save_as>NNNNN.exr`),
padding, format, LUT : tout est fait par Clarisse après `get_image`.

### 1.2 Ce que le batch demande au layer [S]

```
get_image #1 qualite=4 1920x1080 frame_eval=1 layer=build://project/imgA.layer_etude_aova
  attente 1,5 s finie
Computed 'build://project/imgA' in 1.665s.
Writing '.../customA_layer00001.exr' ... Writing '.../customA_image00001.exr'
...
get_image #2 qualite=4 1920x1080 frame_eval=2 layer=...imgA.layer_etude_aova   (caméra animée)
```

- Qualité `QUALITY_FULL` (= 4, `module/module_image_quality.h:14-24`), taille =
  `get_width()/get_height()` du layer = résolution de sortie (ici le preset
  du projet, 1920×1080).
- **Un seul appel par frame**, et le pointeur rendu est écrit tel quel : le
  batch ne refait pas de passes. Le rendu doit donc être **terminé** au retour.
- `AppBase::get_evaluation_frame()` / `get_evaluation_time()`
  (`app_base/app_base.h:204-205`) donnent la frame évaluée.
- Ordre : par frame, image après image (imgA f1, imgB f1, imgA f2).
- Le layer n'est redemandé à la frame suivante **que s'il est sale**. Scène
  statique → frame 2 écrite sans appel (aussi vrai pour le Layer 3D natif,
  [S] fichiers identiques). Caméra animée (clés `SetKey`) → appel avec
  `frame_eval=2`, natif comme custom. Les salissures arrivent par
  `active_camera`, `__geometries__`, `__lights__` comme en interactif
  (`docs/rendu-interactif.md` §3).

### 1.3 Ce que LayerLux doit faire en batch

1. Savoir qu'il est en batch : `AppBase::get_type() != TYPE_GUI`
   (`app_base/app_base.h:67-72, 184` ; dans `ix_app_base.dll`, appelé par
   `GetProcAddress` comme `layer_probe.cpp:314-327`). En batch, **ignorer
   `render_mode`** et rendre en final.
2. Dans `get_image(QUALITY_FULL)` : synchroniser la scène (`begin`… `end`),
   envoyer `render {mode: final, halt_spp, halt_time, outputs}`, puis
   **attendre** `status.state == done`, en sondant toutes les ~50 ms
   `AppBase::must_stop_evaluation()` / `is_evaluation_interrupted()`
   (`app_base.h:200-201`) ; si l'un est vrai : `stop` au serveur et rendre ce
   qu'on a. Garde-fou : `halt_time` du layer + marge, sinon erreur dans le log.
3. Lire beauty + AOV dans la mémoire partagée (§v2.7 du contrat), remplir le
   canvas (§2.3), le rendre.
4. En batch, le minuteur de la voie 1 ne sert à rien (pas de boucle
   d'événements) : ne pas l'armer.
5. Changement de résolution (sortie ≠ interactif) : déjà prévu par le contrat
   (`hello` avec nouveau `shm`).

### 1.4 Dans Clarisse ouvert (Render Manager de l'interface)

Non vérifiable sans interface. Le Render Manager appelle aussi `get_image`
en `QUALITY_FULL` ; rien ne distingue cet appel de celui de l'Image View.
Règle proposée : **en GUI, `render_mode = Final` bloque** (rendu final dans
l'évaluation, avec `start_progress`/`update_region` en tuiles ≤ 64×64 pour la
progression — `docs/rendu-interactif.md` §2) ; **`Interactif` rend l'image
courante** (voie 1). Donc un rendu disque lancé depuis le Render Manager en
mode Interactif écrirait l'image du moment : la doc de l'attribut doit le
dire. Procédure d'essai : §10.

---

## 2. AOV

### 2.1 Où vivent les AOV en Clarisse 5

- **Registre global** : `OfChannelManager` (`of/of_channel_manager.h`),
  obtenu par `OfObject::get_channel_manager()` (`of/of_item.h:356`) ou
  `OfApp::get_channel_manager()` (`of/of_app.h:89-90`). 134 groupes
  d'usine [S] : `rgba`, `depth` (`depth.z`), `albedo` (`albedo.red/green/blue/alpha`),
  `world_normal` (`.x/.y/.z`), `camera_position`, `motion_vector`,
  `pbr_*`, `lpe_*`, `cryptomatte_*`, diagnostics. Chaque groupe porte
  blending, filtrage, indice visuel (B&W, normal…), profondeur de bits.
  Canal = `groupe.composante`.
- **Choix par layer** : uniquement sur **Layer 3D** — groupe `AOV`
  [CID Layer3d : `export_shading_aovs`, `light_path_expressions`,
  `arbitrary_output_variables`, `selected_aov_list` (string[] caché),
  `enabled_aov_list`, `aov_blend_override_list`]. `LayerScene` et `Layer` n'en
  ont pas.
- **Dans l'image** : ce sont des **canaux du canvas** (`ImageMap::add_channel`,
  `image/image_map.h:64`). `ModuleLayer3d` les ajoute à son canvas pyramide
  par `create_pyramid_image` / `update_channels` (`module/module_layer.h:211-212`,
  `module_layer_3d.h`, protégés).
- **Écriture** : l'EXR prend **tous les canaux du canvas**. [S] natif :
  `R G B A` + `albedo.*` (HALF) + `depth.Z` (FLOAT) dans `natif_layer00001.exr`
  **et** `natif_image00001.exr`. Préférences d'application
  `output_aovs_in_all_format` et `split_aovs_in_separate_files` (framework.py:25692-25702,
  toutes deux `False` ici) : AOV dans les autres formats / un fichier par AOV.
- Noms dans l'EXR : `depth.z` devient `depth.Z` (table
  `OfChannelManager::convert_channel_name`) ; les autres gardent leur nom.

### 2.2 Ce qu'un layer custom peut faire — mesuré

Sonde C++ `native/tests/etude_aov/` (deux modules jetables, §9) :
`cb_get_image` rend un canvas RGBA (0,25 0,5 0,75 1) auquel il ajoute
`depth.z`=3, `lux_caustic.red/green/blue`=0,1/0,2/0,3 (groupe déclaré par
`add_layer`), `luxfree.value`=7 (jamais déclaré). Rendu batch → **les neuf
canaux sont dans les deux EXR** (layer et image), valeurs exactes, en FLOAT :

```
customA_layer00001.exr  A B G R  depth.Z=3  lux_caustic.{red,green,blue}=0.1/0.2/0.3  luxfree.value=7
customA_image00001.exr  (identique)
```

- `ModuleLayer::prepare_source_image` recopie donc les canaux supplémentaires
  du canvas rendu dans la pyramide, et l'image les compose.
- `add_layer("lux_caustic", {"red","green","blue"}, AOVBLENDINGMODE_BLEND)` →
  canaux `lux_caustic.red …` (le registre préfixe lui-même), groupe 134. À faire
  **une fois** (tester `layer_exists`), dans `module_constructor`.

### 2.3 AOV Editor — pourquoi non, et ce qu'on fait à la place

- `widget_aov_editor.dll` importe `ModuleLayer3d::class_info`,
  `CoreBaseObject::is_kindof` et `ModuleLayer3d::get_available_aovs` [B] : il
  ne travaille que sur un `ModuleLayer3d`. `LayerLux` est un `ModuleLayerScene`.
- Variante B de la sonde : module C++ dérivé de `ModuleLayer3d` (exporté par
  `ix_module.dll`) sous une classe CID `LayerScene` recopiant les attributs de
  Layer3d. Il se crée, passe `isinstance(ModuleLayer3d)`, mais
  `get_available_aovs` = [] et `get_selected_aovs_channels` = **0** avec
  `selected_aov_list = [depth, albedo, lux_caustic]` : la liste « disponibles »
  vient du shading Clarisse, qui ne connaît pas LuxCore. Le panneau
  s'ouvrirait vide, et on dépendrait des internes de Layer3d (270 lignes de
  CID recopiées, `layer_builtin.dll` absent). **Écarté.**
- **Recommandation** : un groupe d'attributs `aov` dans le CID de LayerLux, un
  `bool` par sortie LuxCore (+ entiers d'id pour les masques et les groupes de
  radiance), comme les cases d'un Layer 3D ; chaque AOV coché devient un
  groupe du `OfChannelManager` et des canaux du canvas. Ils apparaissent dans
  le tag `output_layer` du layer (filtre `channel_groups`) et, à vérifier en
  GUI, dans le sélecteur de canal de l'Image View.
- L'interactif ne publie les AOV que si demandés (contrat v2.7) : en GUI,
  remplir les canaux à chaque image coûte une copie par AOV ; option
  `aov_interactive` (défaut non) → canaux remplis seulement en final/batch.

### 2.4 Correspondance LuxCore → canaux Clarisse

On réutilise un groupe d'usine **quand le sens est le même** (le compositing
et les outils Clarisse les reconnaissent), sinon un groupe `lux_*` déclaré.

| Sortie LuxCore (`film.outputs.N.type`) | Groupe Clarisse | Canaux | Remarque |
|---|---|---|---|
| `RGBA` (beauty) | `rgba` | r g b a | déjà le canvas |
| `ALPHA` | — | dans `a` | |
| `DEPTH` | `depth` | `depth.z` | Clarisse = profondeur **Z** projetée (`docs/sdk-clarisse.md` §7). Si LuxCore rend une distance le long du rayon, convertir au layer (`z = d·cos θ`, θ = angle au centre) — **à mesurer** |
| `SHADING_NORMAL` | `world_normal` | `.x .y .z` | monde Clarisse : le serveur reconvertit Z-haut → Y-haut |
| `POSITION` | `lux_position` | `.x .y .z` | monde ; Clarisse n'a que `camera_position` |
| `ALBEDO` | `albedo` | `.red .green .blue .alpha` | |
| `DIRECT_DIFFUSE` | `lux_direct_diffuse` | rgb | les `pbr_*`/`lpe_*` Clarisse découpent autrement (réflexion/transmission, k/i) : pas d'équivalence propre |
| `INDIRECT_DIFFUSE` | `lux_indirect_diffuse` | rgb | |
| `DIRECT_GLOSSY` / `INDIRECT_GLOSSY` | `lux_direct_glossy` / `lux_indirect_glossy` | rgb | |
| `INDIRECT_SPECULAR` | `lux_indirect_specular` | rgb | |
| `EMISSION` | `pbr_emission` | rgb | même sens |
| `CAUSTIC` | `lux_caustic` | rgb | |
| `OBJECT_ID` / `MATERIAL_ID` | `lux_object_id` / `lux_material_id` | `.id` | ids entiers en float ; filtrage `FIRST` (pas de moyenne) |
| `OBJECT_ID_MASK` / `MATERIAL_ID_MASK` (id) | `lux_object_mask_<id>` / `lux_material_mask_<id>` | `.value` | |
| `DIRECT_SHADOW_MASK` / `INDIRECT_SHADOW_MASK` | `lux_direct_shadow` / `lux_indirect_shadow` | `.value` | |
| `RADIANCE_GROUP` (id) | `lux_light_group_<id>` | rgb | un par groupe de lumières (§5.3) |

Déclaration : `add_layer(nom, composantes, blend, filtrage, indice visuel)` —
`AOVFILTERINGMODE_FIRST` pour les ids, `AOVVISUALHINTMODE_NORMAL` pour les
normales, `BLACK_AND_WHITE_NORMALIZED` pour la profondeur (copie des réglages
d'usine de `depth`/`world_normal` relevés en [S]).

> **§2.3 dépassé** : sa conclusion (« AOV Editor non utilisable ») tenait à
> l'absence de renderer. Le §2.6 montre comment l'AOV Editor peut gérer les
> AOV LuxCore ; c'est la voie retenue si Romain l'exige.

### 2.6 AOV Editor : la variante B jusqu'au bout — faisable

Demande de Romain : gérer les AOV LuxCore **dans l'AOV Editor natif**. Les
trois questions, avec preuves.

**(1) Peut-on surcharger `get_available_aovs` / `get_selected_aovs_channels` ?
Non, elles ne sont pas virtuelles.**
Décoration `?get_available_aovs@ModuleLayer3d@@QEBA…` (`Q` = public **non
virtuel** ; une virtuelle serait `U`), exportée par `ix_module.dll` RVA
`0xCA6C0`. Son corps [B] : `if (byte [this+0x229]) build_available_aov_list();
return this+0x240` — c'est l'inline de `module_layer_3d.h`, rien à surcharger.
`get_selected_aovs_channels` est inline dans l'en-tête, même cas. Mais ce n'est
pas nécessaire, voir (2).

**(2) D'où vient la liste « disponibles » ? Du renderer du layer, et c'est un
point d'extension officiel.**
`ModuleLayer3d::build_available_aov_list` (`ix_module.dll` RVA `0x10DE80`,
appels résolus par l'IAT avec `native/tests/etude_asm_calls.py`) réunit :
- les AOV des **matériaux** de la scène (`OfObject::gather_branch` puis
  `ModuleMaterial::build_aov_list`) ;
- les **LPE** du layer (`scan_lpes`) et les AOV stores ;
- les AOV du **renderer** : il lit l'attribut nommé `renderer` (chaîne à
  `0x180257ED0`), prend son module, teste
  `is_kindof(ModuleRendererRaytracer::class_info())` (`0x18010EA01`), puis appelle
  le callback de classe `cb_get_aovs` (`[callbacks+0x1B0]`, `0x18010EA2D`) —
  `ModuleRendererRaytracerCallbacks::cb_get_aovs`
  (`module/module_renderer_raytracer.h:99-106, 130`), qui remplit une liste
  d'indices de groupes du `OfChannelManager`.
  Attention : si l'objet `renderer` existe mais n'est **pas** un
  `ModuleRendererRaytracer`, le code déréférence un pointeur nul (`mov rax,[rdi+30h]`
  avec `rdi = 0`). Le renderer d'un LayerLux doit donc être un raytracer.

Sonde [S] (`native/tests/etude_aov_editor.py`, modules `EtudeAovB` et
`EtudeRendererLux`) — renderer de classe CID `EtudeRendererLux` dérivée de
`RendererRaytracer`, module `ModuleRendererRaytracer` (constructeur exporté),
`cb_get_aovs` qui renvoie les indices de `lux_caustic`, `lux_half`, `depth`,
`albedo` :

```
renderer : build://project/lux_renderer, module ModuleRendererRaytracer, ModuleRendererRaytracer? True
layer : build://project/img.layer_etude_aovb, module ModuleLayer3d, ModuleLayer3d? True
disponibles SANS renderer : []
disponibles AVEC renderer Lux : [(134, 'lux_caustic'), (135, 'lux_half'), (22, 'depth'), (21, 'albedo')]
```

C'est exactement ce que lit le widget : il importe
`ModuleLayer3d::get_available_aovs` et affiche les noms par
`OfChannelManager::get_layer_name` / `get_channel_name` / `get_blending_mode`
(imports de `widget_aov_editor.dll`).

**(3) Le widget accepte-t-il un objet dont la classe CID n'est pas `Layer3d` ?
Oui : il teste la classe C++ du module, pas l'`OfClass`.**
Imports du widget [B] : `ModuleWidgetSelection::get_typed_selection`,
`OfObject::get_module`, `ModuleLayer3d::class_info`, `ModuleImage::class_info`,
`ModuleImage::build_layers`, `CoreBaseObject::is_kindof` ; aucun accès à
l'`OfClass` par nom (`get_classes` / `OfClassFactory::add` servent à déclarer
le widget lui-même). `is_kindof` est virtuel et compare la `CoreClassInfo` du
module. Un module C++ dérivé de `ModuleLayer3d` qui ne déclare pas sa propre
`CoreClassInfo` répond `true` [S : `isinstance(mod, ModuleLayer3d)` = True].
Le widget écrit ensuite les attributs `selected_aov_list`, `enabled_aov_list`
et `aov_blend_override_list` du layer (chaînes du widget,
« Setting Aov configuration for layer: »).

**Dériver de `ModuleLayer3d` est-il sûr ? La disposition de l'en-tête
reconstruit est celle du binaire** [S + B] :

| Mesure | En-tête reconstruit | Binaire |
|---|---|---|
| `sizeof(ModuleLayer3d)` | 960 | `layer_builtin.dll` alloue `0x3C0` = 960 avant `??0ModuleLayer3d` (RVA `0x16B37`) |
| `offsetof(m_aov_list_available_dirty)` | 553 | `0x229` lu par `get_available_aovs` |
| `offsetof(m_aovs_available_groups)` | 560 | `0x240` renvoyé par `get_available_aovs` |
| `sizeof(ModuleRendererRaytracer)` | 112 | `renderer_raytracer.dll` alloue `0x70` = 112 (RVA `0x1D287`) |

Le Layer 3D natif n'ajoute donc aucun membre à `ModuleLayer3d` : notre
sous-classe est dans la même situation que lui. Le module `EtudeAovB` s'est
créé, a été rendu en batch (cnode passe par `ix_rman.dll`) et a écrit son EXR
sans erreur.

**Ce qui ne marche pas tel quel, et ce qu'on fait à la place.** Avec
`selected_aov_list = [lux_caustic, lux_half, depth]`, la mécanique interne de
Layer3d donne encore `get_selected_aovs_channels` = **0 canal** (la liste
« choisis » est construite par des fonctions privées
— `build_defined_aov_group_list`, `build_selected_aov_list` — appelées sur
événements). Ce n'est pas un obstacle : **LayerLux lit lui-même
`selected_aov_list` et `enabled_aov_list`** (des chaînes, noms de groupes) et
ajoute les canaux à son canvas, ce qui suffit pour l'Image View et l'EXR
(§2.2, §2.5).

**Le prix : Clarisse traitera LayerLux comme un Layer 3D partout.** Les DLL qui
testent `ModuleLayer3d::class_info` [B, imports] : `widget_aov_editor`,
`widget_image_view`, `widget_3d_view`, `ix_image_cache_objects`, `ix_rman`,
`ix_shader`, `sub_pixel_filters` ; `renderer_raytracer` et
`ix_image_cache_objects` appellent aussi `build_selected_aov_list`. Le batch
(`ix_rman`) est mesuré sans problème. **Les chemins GUI (Image View, 3D View,
cache d'image) ne se vérifient que dans Clarisse ouvert.** Le risque est
qu'une de ces DLL, voyant un « Layer 3D », pilote elle-même le renderer
(`rasterize`) au lieu d'appeler `get_image`.

**Plan exact**
1. **Renderer LuxCore** : nouvelle classe `RendererLux`, CID dérivé de
   `RendererRaytracer` (dérivable : `renderer_raytracer.dll` existe), module
   `new ModuleRendererRaytracer()` + `set_object`, callbacks
   `ModuleRendererRaytracerCallbacks` avec `cb_get_aovs` → indices des groupes
   LuxCore (§2.4). Les groupes `lux_*` se déclarent dans `on_register_module`
   (`app.get_channel_manager().add_layer`, avec `bit_depth`, §2.5). Les réglages
   LuxCore (`halt_spp`, `halt_time`, `caustics`, `server_python`) peuvent migrer
   du layer vers ce renderer, comme sur un Layer 3D ; masquer les attributs
   hérités du raytracer qui n'ont pas de sens (`set "<nom>" { hidden yes }`,
   motif du CID de Layer3d pour `comp_mode`).
2. **LayerLux** : module C++ dérivé de **`ModuleLayer3d`** (au lieu de
   `ModuleLayerScene`) ; CID de classe `LayerScene` qui recopie les
   groupes d'attributs de Layer3d (texte au §9 : `etude_aov_b.cid`), en
   cachant ceux que LuxCore ignore (deep, uv_baking, sub_pixel_filters,
   LPE, AOV stores). `filter` de `renderer` restreint à `RendererLux` si
   possible (sinon le layer contrôle la classe et rend une erreur au lieu
   de laisser un autre renderer — risque de pointeur nul du point (2)).
3. **get_image** : lire `selected_aov_list` + `enabled_aov_list` (et
   `aov_blend_override_list` ignoré), traduire chaque nom en sortie LuxCore
   (§2.4), les demander au serveur (`outputs`), remplir les canaux du canvas.
4. **Création** : un script de shelf crée `RendererLux` et l'assigne au layer
   (le layer sans renderer n'a aucun AOV disponible). Le layer journalise un
   avertissement si `renderer` est vide.
5. **Vérification GUI avant d'aller plus loin** (Romain, avec les modules de
   sonde, sans LuxCore) : charger `native/tests/etude_aov/build`, créer une
   image + `EtudeAovB`, un `EtudeRendererLux`, l'assigner ; ouvrir l'Image View
   (l'image constante doit s'afficher, rien ne doit planter), la 3D View, puis
   l'AOV Editor sur le layer : la liste de gauche doit montrer `lux_caustic`,
   `lux_half`, `depth`, `albedo` ; glisser `lux_caustic` à droite et lire
   `selected_aov_list` du layer. Si l'Image View plante ou rend autre chose
   que l'image constante, la variante B tombe et on revient au §2.3.

### 2.8 `RendererLux` et la table des AOV — fait (2026-12-02)

Romain a tranché « fonce » pour l'AOV Editor natif. Étape 1 du plan §2.6
réalisée : module `native/luxcore_renderer/`.

**Le renderer** — classe `RendererLux`, CID dérivé de `RendererRaytracer`,
catégorie `/LuxCore`, module `ModuleRendererRaytracer` nu, callback
`cb_get_aovs`. Il ne rend rien : LayerLux pilote le serveur.
- Attributs (groupe `luxcore`) : `halt_spp` (256 ; 0 = sans limite),
  `halt_time` (s, 0 = sans limite ; arrêt à la première limite), `caustics`,
  `caustics_idle_s` (1,0), `denoise` (oui), `server_python`,
  `object_mask_id`, `material_mask_id` (ids des AOV masques).
- Masqués (`set "<nom>" { hidden yes }`) : tous les réglages du raytracer
  Clarisse **sauf le motion blur** (`motion_blur_mode`, `_settings`,
  `_sample_count`, `_direction`, `_length`, `_shutter_begin`, `_shutter_end`),
  que LayerLux traduit (§6). `motion_blur_shutter_curve` est masqué : LuxCore
  n'a qu'un obturateur linéaire.
- Groupes `lux_*` déclarés au `OfChannelManager` dans `on_register_module`
  (et redéclarés au besoin par `cb_get_aovs`), avec profondeur explicite.
  Le registre est global : **le premier qui déclare un nom gagne**. Ne
  déclarer `lux_*` nulle part ailleurs (la sonde `EtudeAovB` le fait pour
  `lux_caustic`, d'où un `lux_caustic` en 32 bits quand elle est chargée).

**La table** — source unique : `native/luxcore_renderer/luxcore_aov_table.h`
(`LUX_AOVS[]`, `LUX_AOV_COUNT`), à inclure par LayerLux. La valeur écrite par
l'AOV Editor dans `selected_aov_list` est le **nom de groupe** ; LayerLux la
traduit ainsi (noms de sortie vérifiés dans `pyluxcore.pyd` 2.11.2) :

| Groupe Clarisse (`selected_aov_list`) | Usine ? | Canaux | Bits | Sortie LuxCore `{type, id}` |
|---|---|---|---|---|
| `depth` | oui | `depth.z` (EXR `depth.Z`) | 32 | `{DEPTH}` |
| `albedo` | oui | `albedo.red/green/blue/alpha` | 16 | `{ALBEDO}` |
| `world_normal` | oui | `world_normal.x/y/z` | 32 | `{SHADING_NORMAL}` |
| `pbr_emission` | oui | `pbr_emission.red/green/blue` | 16 | `{EMISSION}` |
| `lux_position` | | `.x .y .z` | 32 | `{POSITION}` |
| `lux_geometry_normal` | | `.x .y .z` | 32 | `{GEOMETRY_NORMAL}` |
| `lux_direct_diffuse` | | `.red .green .blue` | 16 | `{DIRECT_DIFFUSE}` |
| `lux_indirect_diffuse` | | rgb | 16 | `{INDIRECT_DIFFUSE}` |
| `lux_direct_glossy` | | rgb | 16 | `{DIRECT_GLOSSY}` |
| `lux_indirect_glossy` | | rgb | 16 | `{INDIRECT_GLOSSY}` |
| `lux_indirect_specular` | | rgb | 16 | `{INDIRECT_SPECULAR}` |
| `lux_caustic` | | rgb | 16 | `{CAUSTIC}` (PhotonGI : `caustics` du renderer) |
| `lux_irradiance` | | rgb | 16 | `{IRRADIANCE}` |
| `lux_direct_shadow` | | `.value` | 16 | `{DIRECT_SHADOW_MASK}` |
| `lux_indirect_shadow` | | `.value` | 16 | `{INDIRECT_SHADOW_MASK}` |
| `lux_object_id` | | `.value` | 32, filtrage FIRST | `{OBJECT_ID}` |
| `lux_material_id` | | `.value` | 32, filtrage FIRST | `{MATERIAL_ID}` |
| `lux_object_mask` | | `.value` | 16 | `{OBJECT_ID_MASK, id: renderer.object_mask_id}` |
| `lux_material_mask` | | `.value` | 16 | `{MATERIAL_ID_MASK, id: renderer.material_mask_id}` |
| `lux_samplecount` | | `.value` | 32, filtrage FIRST | `{SAMPLECOUNT}` |
| `lux_light_group_0` … `_7` | | rgb | 16 | `{RADIANCE_GROUP, id: 0 … 7}` (groupe = `light.group` du contrat v2.6) |

Les canaux se nomment `<groupe>.<composante>` ; le nom exact se lit dans le
registre (`OfChannelManager::get_channel_names(index)`), jamais reconstruit à
la main. `enabled_aov_list[i] = faux` → AOV ignoré.
`aov_blend_override_list` : sans objet pour LuxCore, ignoré.

**Création** : `native/tests/luxcore_renderer_make.py` (script de shelf) crée
un `RendererLux` dans `project:/` et l'assigne aux layers sélectionnés (une
image sélectionnée donne ses layers). Fonctions réutilisables
`create_renderer(context)`, `assign_renderer(layer, renderer)`.

**Banc** : `python native/tests/luxcore_renderer_run.py` (Python 3.13) →
**11 verdicts, 0 échec** (2026-12-02) : création, module raytracer,
attributs, masquage, catégorie `/LuxCore`, assignation par le script de
shelf à la sonde `EtudeAovB` (ModuleLayer3d), `get_available_aovs` du layer =
les **28 groupes de la table, dans l'ordre** (0 sans renderer), noms de canaux,
profondeurs (16 / 32 bits), projet sauvé puis relu et rendu en batch, EXR
écrit. Le banc n'appelle pas LuxCore.

**Reste** (session layer) : LayerLux en `ModuleLayer3d` (plan §2.6 étape 2),
lecture de `selected_aov_list`, réglages lus sur le renderer au lieu du layer.
Et la vérification GUI de l'AOV Editor, de l'Image View et de la 3D View
(§2.6 étape 5), que Romain a choisi de faire sur le vrai LayerLux.

### 2.5 Sortie EXR — décision de Romain : tout en EXR

Mesures [S] sur les EXR du batch (lus par `native/tests/etude_exr_channels.py`,
Python 3.13 + OpenEXR), layer et image donnant le même fichier :

| Point | Ce qui est écrit | Qui le décide |
|---|---|---|
| Fichier | **un seul EXR multicanal** par layer (et par image) et par frame : `R G B A` + une couche nommée `groupe.composante` par AOV (`depth.Z`, `albedo.red`…, `lux_caustic.red`…) | `save_as` + numéro de frame ; `split_aovs_in_separate_files` (préférence, `False`) éclaterait par AOV |
| RGBA half/float | `format` = Open EXR 16 bits → **HALF**, 32 bits → **FLOAT** | attribut `format` du layer/de l'image, ou `cnode -format exr16/exr32` |
| AOV half/float | **ne suit pas `format`** : profondeur de bits **du groupe** dans `OfChannelManager`. Groupe déclaré avec `bit_depth = 2` → HALF (`lux_half.value` = 0,0999756 au lieu de 0,1) ; `bit_depth = 4` (défaut de `add_layer`) ou canal non déclaré → FLOAT. Natif : `albedo` HALF, `depth` FLOAT, même en format 32 bits | `add_layer(…, bit_depth, bit_type)` (`of_channel_manager.h`) |
| Compression | appliquée à tout le fichier : ZIPS par défaut (« Use project preferences »), PIZ quand `open_exr_output_compression_mode = 5` | attribut du layer/de l'image |
| Valeurs | **linéaires, exactes** : 0,25 / 0,5 / 0,75 / 1 / 3 / 7 relus à l'identique, sans transformation de vue | `LUT` du layer/de l'image laissé vide (défaut) → aucune conversion |
| OCIO de Romain (config AgX Blender v2, `OCIO=…\BlenderOCIO\config.ocio`) | cnode journalise « Unsupported transform type ! BuiltinTransform » (9 fois par rendu) et retombe sur sa config par défaut ; **les pixels écrits ne changent pas** (valeurs exactes ci-dessus, OCIO actif pendant le rendu) | ne pas renseigner `LUT` sur un layer LuxCore : un LUT s'appliquerait au RGBA, et avec cette config son effet n'est pas garanti (non mesuré) |
| Métadonnées | layer custom : `type = scanlineimage` + les attributs standard (fenêtres, compression) ; le Layer 3D natif ajoute `worldToCamera` / `worldToNDC` | `metadata` (script, en-tête EXR) existe sur `Layer`/`Image` mais sa syntaxe n'a pas été essayée |

**Pour que les AOV LuxCore sortent comme ceux du Layer 3D** :
1. réutiliser les groupes d'usine quand le sens est le même (`depth`,
   `albedo`, `world_normal`, `pbr_emission`, §2.4) : nom, profondeur de bits,
   indice visuel et filtrage viennent alors du registre, comme pour le natif ;
2. déclarer les autres (`lux_*`) avec `add_layer` en donnant **explicitement**
   `bit_depth` : 2 (HALF) pour les couleurs comme `albedo`/`pbr_*`, 4 (FLOAT)
   pour profondeur, position, ids et masques ;
3. créer les canaux du canvas avec le nom complet du registre
   (`get_channel_names(groupe)`) — c'est le nom qui fait la couche EXR ;
4. ne rien faire pour la sortie : `save_as`, `format`, compression et frames
   sont ceux du layer, réglés dans le Render Manager comme pour un Layer 3D.

Attention [`docs/sdk-clarisse.md` §7] : Clarisse **dé-prémultiplie les AOV par
l'alpha de sortie**. LuxCore rend des AOV non prémultipliés pour la plupart :
non mesuré ici (la sonde avait alpha = 1). À vérifier sur une silhouette.

---

## 3. Sorties, formats, frames — rien à coder

Tout est hérité de `Layer` (et l'`Image` a les mêmes) [CID] :
`save_as` (sans extension, frame ajoutée : `natif_layer00001.exr`),
`format` (EXR 16/32, JPEG, BMP, TGA, PNG 8/16, TIFF 8/16/32), `LUT`,
`open_exr_output_compression_mode`, `metadata` (en-tête EXR), plage
`first_frame`/`last_frame`/`frame_step`. [S] : à l'activation de
`render_to_disk`, Clarisse a posé `first_frame 0 / last_frame 50` (plage du
projet) dans le `.project` sauvé — Romain le sait, noté pour les bancs. Le
format 16 bits n'affecte que RGBA ; les AOV gardent la profondeur de leur
groupe (`albedo` en HALF, `depth` en FLOAT dans le natif ; nos canaux non
déclarés en FLOAT). Le deep (`enable_deep_output`) est propre à Layer3d : hors
périmètre.

---

## 4. Caméras

Toutes dérivent de `Camera` → `SceneItem` ; regard −Z local, Y haut. Le layer
lit aujourd'hui `horizontal_field_of_view` ou `field_of_view`
(`luxcore_layer.cpp:691-719`) : faux dès que `fit_mode` ≠ Horizontal, et 45°
pour Ortho/Fisheye/Panoramique.

### 4.1 Types et attributs [CID]

| Classe | Attributs utiles (défaut) |
|---|---|
| `CameraPerspective` | `field_of_view` (**vertical**, 45,24°) ; `enable_dof` ; `f_stop` 5,6 (« pour une focale de 5 cm ») ; `focus_distance` 5 ; `focus_object` |
| `CameraPerspectiveAdvanced` | `horizontal/vertical_field_of_view` ; `focal_length` 0,05 ; `horizontal/vertical_aperture` 0,036/0,024 ; `film_offset[2]` ; `lens_ratio` 1 ; `fit_mode` (0 Horizontal, 1 Vertical, 2 Remap, 3 Fill) ; `overscan` ; DOF comme ci-dessus |
| `CameraOrthographic` | `size` 1 = étendue **verticale** (largeur = size × ratio) |
| `CameraFisheye` | `field_of_view` 180 (équidistante, cercle inscrit) |
| `CameraPanoramic` | `horizontal_field_of_view` 360, `vertical_field_of_view` 180 (équirectangulaire), stéréo (`stereoscopic_mode`, `eye_separation_distance`, parallaxe) |
| `CameraAlembic` / `CameraUsd` | jeu proche d'Advanced : passer par l'API ci-dessous, pas par les noms |
| Toutes | `enable_motion_blur` (SceneItem) |

Pas de near/far sur les caméras Clarisse (le Layer 3D a `near_clip` /
`far_clip_mode` / `custom_far_clip` [CID Layer3d], LayerScene non).

### 4.2 API à lire (au lieu des noms d'attributs)

- `ModuleCamera::get_camera_configuration(CameraConfig&)` (`module/module_camera.h:217`) :
  focale, apertures, film offset, lens_ratio, f_stop, focus_distance, overscan.
- `ModuleCamera::get_fovs(ratio, h, v)` (`:205`), `get_offsets(h, v)` (`:210`).
- `create_ray_generator(motion_blur)` (`:78`) puis `dynamic_cast` vers
  `RayGeneratorCameraPerspective/Orthographic/Fisheye/Panoramic` pour la
  **classe effective** et ses accesseurs (`get_focal_length`, `get_size`,
  `get_horizontal_fov`…, `raytrace/ray_generator_camera_*.h`).

### 4.3 Traduction (formules de `ray_generator_camera_perspective_impl.h`)

Clarisse lance `d = ((u−½)·Sx + Ox, (½−v)·Sy + Oy, −1)` (impl:231-232) avec
`O = film_offset / focal` et `S` selon `fit_mode` (Horizontal : `Sx = Hap/F`,
`Sy = Sx/A` ; Vertical : `Sy = Vap/F`, `Sx = Sy·A` ; Remap : `(Hap, Vap)/F` ;
Fill : Horizontal si `A ≥ Hap/Vap`, sinon Vertical — impl:149-193 ; `A` =
largeur/hauteur de l'image).

| Clarisse | LuxCore | Statut |
|---|---|---|
| cadrage perspective, tous `fit_mode`, `film_offset` | `type perspective`, `fieldofview = fov_ref`, `screenwindow = [−Sx/2+Ox, Sx/2+Ox, −Sy/2+Oy, Sy/2+Oy] / tan(fov_ref/2)` | exact (convention de signes identique, à confirmer par sonde) |
| DOF | `lensradius = focal / (2·f_stop)` (impl:379 ; `CameraPerspective` : focal 0,05) ; `focaldistance = focus_distance` (plan, comme Clarisse) ; `autofocus.enable 0` | exact (disque uniforme des deux côtés) |
| `focus_object` | `focaldistance` = profondeur de l'objet sur l'axe −Z caméra | calcul au layer |
| `enable_dof = no` | `lensradius 0` | |
| lames (seulement `CameraBokeh` du dépôt) | `bokeh.blades N`, `bokeh.distribution.type UNIFORM` | partiel : pas de rotation, courbure, swirl dans LuxCore |
| `lens_ratio` (squeeze) | facteur sur `screenwindow` x | **à sonder** (absent de l'impl. lue) |
| orthographique | `type orthographic`, `screenwindow = [−size·A/2, size·A/2, −size/2, size/2]` (unités monde) | exact |
| panoramique 360×180 | `type environment` (`environment.degrees` 360) | exact à l'orientation près (sonde) ; < 360×180 non garanti |
| stéréo panoramique | — | non (deux rendus décalés à la main) |
| fisheye | — | non : `log warn`, repli perspective ≤ 170° |
| obturateur | `shutteropen/close`, `motion.N.time/transformation` | §6 |
| near/far du Layer 3D | `cliphither/clipyon` | seulement si on ajoute ces attributs à LayerLux |

Le serveur suppose aujourd'hui un film de 36 mm pour le DOF
(`lux_server.py` ~814-819) : il doit **recevoir `lens_radius`** du layer.

---

## 5. Lumières et géométries par layer

### 5.1 Ce que le layer choisit

- `lights` / `geometries` de `LayerScene` (« Use Current Context » si vide)
  [CID LayerScene]. API : `ModuleLayerScene::get_lights()`
  (`module/module_layer_scene.h:33`, déjà filtrée), `get_scene_objects()`
  (`:19`), `get_override_material()` (`:69`), `get_shading_layer()` (`:59`),
  `get_renderer()` (`:78`). Le layer lit aujourd'hui les groupes cachés : passer
  à ces accesseurs.
- `shadows`, `raytracing`, `global_illumination`, `matte_objects`,
  `matte_color`, `matte_alpha`, `near_clip`… sont **déclarés par Layer3d
  seulement** [CID]. LayerLux doit les redéclarer dans son CID s'il les veut
  (§7) ; LuxCore n'a qu'une scène pour tous les rayons, donc seuls
  `matte_objects` (→ `holdout.enable`) et le clipping se traduisent.

### 5.2 Visibilités par objet [CID SceneObject] → LuxCore [L]

| Clarisse | LuxCore | Statut |
|---|---|---|
| `unseen_by_renderer` | objet non envoyé | fait |
| `unseen_by_camera` | `scene.objects.<n>.camerainvisible 1` | exact |
| `unseen_by_reflections` / `_refractions` | `scene.materials.<m>.visibility.indirect.glossy/specular.enable 0` | partiel : par **matériau** → le layer doit dupliquer le matériau de cet objet (`<mat>|<objet>`) |
| `unseen_by_gi` | `…visibility.indirect.diffuse.enable 0` | partiel, idem |
| `unseen_by_rays`, `unseen_by_sss` | — | non |
| `cast_shadows = no`, `receive_shadows` | — | non (`log warn`) |
| `matte_object` (+ `matte_objects` du layer) | `holdout.enable 1` | partiel : `matte_color`, `matte_alpha < 1` non |
| `override_material` objet / layer, `shading_layer` | matériau envoyé (v2.3) | layer : lire `get_override_material()` du layer (`ModuleSceneObject::get_material` n'applique que celui de l'objet) ; shading layer : à faire par `get_shading_layer()` |

### 5.3 Light linking

Trois niveaux en Clarisse 5 : `lights` du layer ; `lights` **de chaque
SceneObject** (`null_label "Use 3D Layer"`) ; `shadow_group` de chaque
lumière physique [CID LightPhysical]. LuxCore n'a **aucun lien lumière→objet**
[L] : seulement l'**id de lumière** (`scene.lights.<n>.id`,
`scene.materials.<m>.emission.id` — la propriété s'appelle `id`, pas `group`)
et la sortie `RADIANCE_GROUP` par id, avec `film.imagepipeline.radiancescales`
pour les remixer.

Proposition : un **groupe de radiance par lumière** (ou par ensemble de
lumières de même liaison), AOV `lux_light_group_<id>` ; si un objet a des
`lights` non vides ou une lumière un `shadow_group`, `log warn` nommant
l'objet : le lien se refait au compositing (masque d'objet × groupe), pas dans
le rendu.

Réglages des lumières : `enable`, `color`, `intensity`, `exposure` → faits ;
`unseen_by_camera` (défaut oui) → pour les lumières de géométrie / area,
`camerainvisible` de l'objet émissif ; poids par lobe
(`diffuse_weight`, `reflection_weight`…) et `indirect_*_weight` : non, sauf 0
→ `visibility.indirect.*.enable 0` sur les lumières infinies ; atténuations,
profondeurs, `shadow_color` : non.

---

## 6. Motion blur et animation

- **Réglages** [CID RendererRaytracer, H] : `motion_blur_mode` (0 aucun, 1
  vecteurs, 2 flou 3D, 3 les deux), `motion_blur_settings` (0 = préférences
  du projet → `AppBase::get_motion_blur_sample_count/direction/length`,
  `app_base/app_base.h:280-282` ; 1 = custom → attributs du renderer
  `motion_blur_sample_count`, `_direction` (−1/0/1), `_length` (part de la
  frame, 0,5), `_shutter_begin/_end`, `_shutter_curve`). cnode :
  `-motion_blur_sample/direction/length`. LayerLux n'a pas de renderer Clarisse
  obligatoire : **lire `get_renderer()` du layer s'il y en a un, sinon les
  préférences du projet**.
- **Par objet** : `SceneItem.enable_motion_blur`,
  `ModuleSceneItem::is_motion_blur_enabled()` / `is_animation_motion_blurred()`
  (`module/module_scene_item.h:267, 271`).
- **Évaluer à un instant** (secondes) : `get_global_matrix_at(time)`
  (`module_scene_item.h:246`) pour objets, caméra, lumières ;
  `get_global_matrix_motion_blur_samples(CtxEval)` (`:248`).
- **Intervalle** : longueur `L = length × durée de frame`, autour du temps
  évalué selon la direction (backward `[t−L, t]`, centered `[t−L/2, t+L/2]`,
  forward `[t, t+L]`), échantillons uniformes. Placement exact **à sonder**.
- **LuxCore** [L] : `scene.camera.shutteropen/shutterclose`,
  `scene.camera.motion.N.time/transformation`,
  `scene.objects.<n>.motion.N.time/transformation` (temps monotones),
  `accelerator.motionblur.enable`. **Pas de flou de déformation**, pas de
  mouvement de lumière (sauf area = objet émissif).
- **Minimum viable** : caméra (2 matrices : ouverture/fermeture) + objets
  rigides animés (N matrices) ; déformation : géométrie au temps de référence,
  `log warn`.

---

## 7. Étapes d'implémentation pour la session layer (dans l'ordre)

1. **Rendu batch bloquant** (`luxcore_layer.cpp`, `get_image`) : si
   `AppBase::get_type() != TYPE_GUI` ou `render_mode == Final`, et
   `quality == QUALITY_FULL` : sync scène → `render final` (`halt_spp`,
   `halt_time`, `outputs`) → attente de `done` en sondant
   `must_stop_evaluation()`/`is_evaluation_interrupted()` toutes les 50 ms →
   lecture shm → canvas rendu. En batch, ne pas armer le minuteur. Banc :
   `cnode <projet>` sans `-image`, image + layer `render_to_disk`, 320×180,
   `halt_spp` 16 ; vérifier que l'EXR n'est pas l'image d'aperçu (spp du
   `status` ≥ halt).
2. **Attribut `halt_time`** (s) et texte de `render_mode` : « En rendu sur
   disque (cnode / Render Manager), le layer rend toujours en Final ; dans
   Clarisse ouvert, choisir Final avant de lancer le Render Manager ».
3. **Frames** : rien à faire si les salissures arrivent (prouvé pour la
   caméra) ; vérifier sur une géométrie animée que `get_image` est rappelé,
   et lire les matrices au temps d'évaluation.
4. **AOV** — si l'AOV Editor est retenu (demande de Romain) : suivre le plan
   du §2.6 (module `ModuleLayer3d` + `RendererLux`), après sa vérification
   GUI ; les cases ci-dessous deviennent alors la lecture de
   `selected_aov_list`. Sinon — CID : groupe `aov` avec un `bool` par sortie du §2.4 +
   `long object_mask_id`, `material_mask_id`, `bool aov_interactive`. Code :
   `module_constructor` → `add_layer` des groupes `lux_*` (une fois,
   `layer_exists`) ; `get_image` → `outputs` demandés au serveur ;
   `add_layer` avec `bit_depth` explicite (§2.5 : 2 = HALF pour les couleurs,
   4 = FLOAT pour profondeur/position/ids) ;
   pour chaque AOV publié, `map->add_channel(nom, BIT_DEPTH_32, BIT_TYPE_FLOAT)`
   puis `fill_tiles(plan, fenêtre)` (`image_map_channel.h:117`), en
   retournant les lignes comme le beauty ; retirer les canaux décochés
   (`ImageMap::update_custom_channels`, `image_map.h:308`, ou recréer le canvas).
   Banc : EXR lu par `native/tests/etude_exr_channels.py`.
5. **Caméra** (`sync_camera`) : passer par `get_camera_configuration` +
   classe effective ; calculer `fov_ref` et `screen_window` (§4.3) ;
   `lens_radius`, `focus_distance` (focus_object), `blades` (CameraBokeh),
   `kind` ortho/environment ; `log warn` fisheye/stéréo ; étendre la
   signature de dédoublonnage.
6. **Lumières/géométries** : `get_lights()`/`get_scene_objects()` du module ;
   `unseen_by_camera` → `camerainvisible` ; `get_override_material()` du
   layer ; `id` de lumière = un groupe par lumière, AOV `lux_light_group_<id>` ;
   `log warn` pour `SceneObject.lights`, `shadow_group`, `cast_shadows`.
7. **Mattes** : redéclarer `matte_objects` (group, filtre SceneObject,
   `input "shading" "motion" "geometry"`, `dirtiness_pass_through`) dans le CID
   → holdout. Puis, si voulu, `near_clip`/`far_clip_mode`/`custom_far_clip`.
8. **Motion blur** : lire réglages (renderer ou projet), N matrices par objet
   animé et 2 pour la caméra, champs `motion`/`shutter` (§8).
9. **Visibilités par matériau** (`unseen_by_reflections/refractions/gi`) :
   duplication de matériau par objet — en dernier, c'est le plus coûteux.
10. **GUI** : procédure §10 avec Romain (Render Manager, sélecteur de canal,
    mode Final dans l'Image View avec progression).

---

## 8. Changements de contrat proposés

(Recopiés dans `docs/contract-changes.md`.)

1. **`render` final** : `halt_time` (s) en plus de `halt_spp` ; le serveur
   renvoie `status.state = done` à la **première** des deux limites atteinte
   (aujourd'hui `done` seulement sur `halt_spp`, contract-changes serveur
   point 8). `stop` pendant un final → `done` avec ce qui est rendu.
2. **`outputs`** : liste d'objets `{"type": "DEPTH"}`,
   `{"type": "RADIANCE_GROUP", "id": 2}`, `{"type": "OBJECT_ID_MASK", "id": 7}` ;
   le nom dans la table shm v2.7 = `TYPE` ou `TYPE_<id>`. Conventions : `DEPTH`
   en profondeur Z caméra (ou dire que c'est une distance, le layer convertit) ;
   `SHADING_NORMAL`/`POSITION` dans le **monde Clarisse** (Y haut) ; lignes
   haut→bas comme le beauty ; AOV non prémultipliés.
3. **`camera`** (remplace v2.5) : `kind` (`perspective`|`orthographic`|`environment`),
   `matrix`, `fov_deg` (côté de référence, voir `screen_window`),
   `screen_window` [x0,x1,y0,y1] (perspective : tangentes / tan(fov/2) ;
   ortho : unités monde), `lens_radius` + `focus_distance` (absents si pas de
   DOF ; le serveur n'infère plus de 36 mm), `blades`, `environment_deg`,
   `shutter_open`/`shutter_close` (secondes, temps Clarisse) et
   `motion: [{time, matrix}, …]` au lieu de `matrix_close`. Retirer
   `clip_near/far` (aucune caméra Clarisse n'en a) sauf si LayerLux reprend
   les attributs de clipping du Layer 3D.
4. **`mesh` / `xform`** : champ optionnel `motion: [{time, matrix}, …]`,
   temps en secondes ; le serveur pose `accelerator.motionblur.enable` et
   ramène les temps dans l'intervalle de l'obturateur. Champ
   `camera_invisible` (bool) sur `mesh` (le serveur sait déjà poser
   `camerainvisible`).
5. **`light`** : `group` (v2.6) s'appelle côté LuxCore `id` : garder `group`
   dans le message, le serveur pose `scene.lights.<n>.id` (et `emission.id`
   pour les area).
6. **`material`** : variantes par objet pour les visibilités : le layer envoie
   un matériau d'id `<mat>|<objet>` avec `visibility.indirect.*` — aucune
   nouveauté de protocole, juste une règle de nommage.

---

## 9. Sondes de cette étude (jetables)

- `native/tests/etude_aov_natif.py` — Layer 3D natif, AOV `depth`+`albedo`,
  dump du `OfChannelManager` et des préférences ; option `ETUDE_ANIM`
  (caméra animée, frames 1-2).
- `native/tests/etude_aov/` — modules C++ `EtudeAovA` (ModuleLayerScene) et
  `EtudeAovB` (ModuleLayer3d + CID de Layer3d recopié),
  `etude_aov_common.inl` (get_image bloquant 1,5 s, canaux en plus),
  `build_etude.py` (sorties dans `etude_aov/build`, pas `native/build`).
- `native/tests/etude_aov_custom.py` — monte imgA/imgB avec ces layers,
  `render_to_disk`, sauve ; puis `cnode custom.project -module_path <install>/module <etude_aov/build>`.
- `native/tests/etude_exr_channels.py` — Python 3.13 + OpenEXR : canaux, type,
  valeur centrale et max (magick refuse > 4 canaux).

Coût : 320×180 demandé, 1920×1080 obtenu (preset du projet), images
constantes ; aucun rendu LuxCore.

## 10. À vérifier dans Clarisse ouvert (Romain)

1. Image avec un `LayerLux` en mode Final, AOV `depth` coché : le sélecteur
   de canal de l'Image View liste-t-il `depth` et les `lux_*` ?
2. Render Manager : le layer apparaît-il, le rendu attend-il la fin du rendu
   LuxCore (barre de progression), l'EXR contient-il les AOV ?
3. Interrompre un rendu Final (Échap) : le layer rend-il la main ?

## 11. Ce qui reste incertain

- `DEPTH` LuxCore : distance ou Z ? ; dé-prémultiplication des AOV par Clarisse ;
  `lens_ratio` ; signe de `film_offset` ; orientation de `environment` ;
  placement exact de l'intervalle de motion blur ; `motion.N.time` LuxCore
  absolu ou relatif à l'obturateur. Chacun se tranche par une sonde 320×180
  d'une image (listées dans les rapports d'agents, reprises ici en §7).
