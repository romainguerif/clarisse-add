# Instances et méga-scènes : LayerLux + LuxCore contre le raytracer de Clarisse

Mesures du 2026-12-02, RTX 3090 (24 Go), 64 Go de RAM, Clarisse 5.0 SP14,
LuxCore 2.11.2. Question de Romain : « ça gérera les instances et les
méga-scènes de Clarisse ? ». Tout ce qui suit est **mesuré** (bancs au §8) ;
les extrapolations sont signalées comme telles. Aucun correctif n'est appliqué :
le layer et le serveur sont à leurs sessions, les propositions sont au §5.

## 0. Réponse courte

- **Oui jusqu'à ~10⁶ instances en confort, 10⁷ en batch.** 10⁷ instances
  passent (image juste, rien ne casse) mais coûtent **3 min 46 s** jusqu'à
  l'image et **33 Go de RAM** dans le serveur LuxCore. Le raytracer de
  Clarisse fait la même scène en **13,6 s / 1,8 Go**, et la version imbriquée
  en **0,09 s**.
- **Limite chiffrée sur cette machine** (extrapolée des mesures, linéaires de
  10⁵ à 10⁷) : **~1,5 × 10⁷ instances** (borne : RAM du serveur, ~3,3 Ko par
  instance) et **~120 M triangles uniques** (borne : RAM du serveur, ~260 o
  par triangle ; la VRAM tient plus loin). La VRAM n'est jamais la première
  limite : 10⁷ instances = 6 à 9 Go.
- **L'imbrication de Clarisse est aplatie** : Clarisse garde 1 000 instances au
  sommet d'un arbre 100 × 100 × 1 000 ; LuxCore reçoit **10 000 000 matrices**.
  LuxCore n'a qu'un niveau d'instanciation. **Mais sa forme `group` permet de
  fusionner les niveaux intérieurs** : ce même cas passe de 226 s / 33 Go à
  **1,5 s / 1,5 Go** (prototype mesuré, §7) — à adopter pour les scatterers
  imbriqués.
- **LuxCore partage bien un maillage entre ses instances en VRAM** (100
  instances d'un maillage de 100 k triangles : 939 Mo, contre 1 415 Mo pour 100
  copies).
- **`opencl.outofcore.enable` ne sert à rien ici** : sous Windows, le pilote
  déborde de lui-même en mémoire système (WDDM). Une scène de 3,9 Go rend avec
  2,6 Go libres, avec ou sans le drapeau.
- **Le plus gros gain immédiat** : le layer rend **deux fois** chaque image (et,
  dans la version du 2026-12-02 14 h 26, renvoie le maillage entier une seconde
  fois). Le corriger divise par ~1,5 à 2 le temps jusqu'à l'image (§5, n° 1).

## 1. Scènes

Construites par script avec les outils natifs (`native/tests/mega_scene.py`) :
prototype = `GeometryPolygrid` (2 s² triangles exacts : 968 ou 100 352),
`GeometryPointCloud` sur une grille support, `SceneObjectScatterer` ; les
niveaux imbriqués scatterent le scatterer du niveau inférieur (instances
d'instances). Grilles uniques de 1 à 32 M triangles. Image 320×180, un soleil.
Natif : `Layer3d` + `RendererRaytracer`, 2 échantillons d'anti-crénelage.
LuxCore : `LayerLux` + vrai serveur (`lux_server.py`), rendu final bloquant
(comme en batch). Le serveur tourne derrière un lanceur de mesure
(`mega_server_wrap.py`) qui ne le modifie pas.

## 2. Résultats

« 1er rendu » = durée du premier `rendu final` dans le journal du layer
(construction de la scène LuxCore + démarrage de session + rendu) ; « jusqu'à
l'image » = tout, depuis la demande d'image dans cnode, **deux rendus compris**
(défaut du layer, §5 n° 1). RAM Clarisse = pic de travail de cnode. VRAM =
pic global de nvidia-smi moins l'état de départ (une autre session utilisait
le GPU ; ordre de grandeur).

| Cas | Instances | Triangles instanciés | Natif : jusqu'à l'image | Natif : RAM | LuxCore : export layer | Transmis | 1er rendu | Jusqu'à l'image | RAM Clarisse | RAM serveur (privée) | VRAM |
|---|---|---|---|---|---|---|---|---|---|---|---|
| témoin | 1 | 968 | 0,11 s | 0,5 Go | 2 ms | 1 Ko | 1,9 s | 2,8 s | 0,5 Go | 2,3 Go | 0,5 Go |
| `i1e4_p1k` | 10⁴ | 9,7 M | 0,11 s | 0,5 Go | 22 ms | 0,6 Mo | 2,0 s | 3,0 s | 0,5 Go | 2,3 Go | 0,3 Go |
| `i1e5_p1k` | 10⁵ | 97 M | 0,22 s | 0,5 Go | 125 ms | 6,1 Mo | 2,9 s | 4,4 s | 0,5 Go | 2,6 Go | 0,5 Go |
| `i1e6_p1k` | 10⁶ | 968 M | 1,3 s | 0,7 Go | 1,0 s | 61 Mo | 13,1 s | 19,9 s | 1,2 Go | 5,3 Go | 1,7 Go |
| `i1e7_p1k` | 10⁷ | 9,7 G | 13,6 s | 2,9 Go | 10,1 s | 610 Mo | 145,5 s | **226 s** | 7,4 Go | **33,4 Go** | 6,4 Go |
| `i1e4_p100k` | 10⁴ | 1 G | 0,13 s | 0,5 Go | 70 ms | 2,7 Mo | 2,0 s | 3,1 s | 0,5 Go | 2,3 Go | 0,5 Go |
| `i1e5_p100k` | 10⁵ | 10 G | 0,25 s | 0,5 Go | 164 ms | 8,2 Mo | 2,9 s | 4,6 s | 0,5 Go | 2,6 Go | 0,7 Go |
| `nest2_1e6` (1 000 × 1 000) | 10⁶ | 968 M | 0,09 s | 0,5 Go | 349 ms | 61 Mo | 13,8 s | 18,9 s | 1,0 Go | 5,3 Go | 1,9 Go |
| `nest3_1e6` (100 × 100 × 100) | 10⁶ | 968 M | 0,10 s | 0,5 Go | 329 ms | 61 Mo | 13,7 s | 18,8 s | 1,0 Go | 5,4 Go | 1,7 Go |
| `nest3_1e7` (100 × 100 × 1 000) | 10⁷ | 9,7 G | 0,09 s | 0,5 Go | 3,4 s | 610 Mo | 147,5 s | **203 s** | 6,3 Go | **33,5 Go** | 9,4 Go |
| `u1m` (unique) | — | 1,0 M | 0,6 s | 0,5 Go | 207 ms | 21 Mo ×2 | 3,5 s | 7,2 s | 0,5 Go | 2,5 Go | 1,3 Go |
| `u4m` | — | 4,0 M | 3,1 s | 0,8 Go | 1,0 s | 84 Mo ×2 | 4,0 s | 9,5 s | 0,8 Go | 3,2 Go | 1,4 Go |
| `u16m` | — | 16 M | 6,9 s | 2,0 Go | 3,1 s | 336 Mo ×2 | 5,4 s | 16,1 s | 1,9 Go | 6,3 Go | 1,7 Go |
| `u32m` | — | 32 M | 10,0 s | 3,6 Go | 6,5 s | 671 Mo ×2 | 8,4 s | 27,8 s | 3,5 Go | 10,3 Go | 5,6 Go |

Aucun cas n'a planté ni dépassé son délai. Images toutes en 320×180.

Décomposition côté serveur à 10⁷ instances (`server_ops_s` + événements) :
op `instances` (conversion des matrices + `Scene.DuplicateObject` + liste des
noms) **100 s**, démarrage de session (construction des BVH OptiX) **41 s**,
rendu 10 s, puis un second démarrage de 57 s pour le second rendu. À 10⁶ :
8,7 s / 3,5 s / 1,1 s.

Pentes (de 10⁶ à 10⁷, linéaires) : RAM serveur **~3,1 Ko par instance** ;
VRAM **~0,5 à 0,9 Ko par instance** ; transmis **64 o par instance** (matrice
4×4 float) ; export du layer **~1 µs par instance** (Clarisse aplatit).
Triangles uniques (1 → 32 M) : RAM serveur **~260 o/triangle** (au-delà des 2,3 Go du témoin),
transmis **21 o/triangle** (points, indices, UV), VRAM **~50 o/triangle**
selon LuxCore (§3) et ~170 o/triangle en pic global (tampons de construction
des BVH compris).

Versions : les cas `base` à `nest3_1e7` ont tourné sur la DLL du layer
d'avant la refonte `ModuleLayer3d` ; les cas `u*` sur celle de 14 h 26 (la
session layer l'a reconstruite pendant la matrice). Le serveur est le même.
Dans la nouvelle version, sans `RendererLux` assigné, `halt_spp` vaut 256 :
les rendus `u*` vont jusqu'à ~1 200 spp (le rendu s'arrête au temps), les
autres à 10–48 spp. Les temps de rendu ne sont donc pas comparables entre les
deux groupes ; les temps de construction le sont.

## 3. Les trois questions

**L'instanciation imbriquée est-elle aplatie ? Oui.** Pour `nest3_1e7`,
`get_instance_count()` de l'arbre du haut vaut **1 000** dans Clarisse ; le
layer envoie **un** ensemble de **10 000 000** matrices (journal :
`instances … : 10000000 instances de shape:…proto`).
`ModuleSceneObject::get_geometries` rend une entrée par feuille, et LuxCore
n'a qu'un niveau d'instances (un objet = un maillage + une matrice ;
`DuplicateObject` n'accepte qu'un objet modèle). C'est la raison de l'écart
avec le natif : Clarisse rend 10⁷ instances imbriquées en 0,09 s sans jamais
les développer ; LuxCore doit en construire 10⁷. LuxCore 2.11 contient une
forme `group` (`GroupShape` dans `pyluxcore.pyd`) : **non mesurée** — si elle
fusionne ses sous-formes en un seul maillage, elle recopie la géométrie et ne
remplace pas l'instanciation. À sonder avant d'en faire un correctif.

**LuxCore duplique-t-il les instances en VRAM ? Non.** Sonde pyluxcore directe
(`mega_lux_probe.py`, VRAM rapportée par LuxCore lui-même,
`stats.renderengine.devices.*.memory.used`) :

| Scène | VRAM LuxCore |
|---|---|
| témoin (1 maillage de 968 triangles) | 934 Mo |
| 100 instances d'un maillage de 100 k triangles (`DuplicateObject`) | **939 Mo** |
| 100 maillages distincts de 100 k triangles | 1 415 Mo |
| 10⁶ instances d'un maillage de 968 triangles | 1 411 Mo (+0,5 Ko/instance) |
| idem avec `accelerator.instances.enable = 0` | 1 411 Mo (sans effet en CUDA/OptiX) |
| 1 maillage de 20 M triangles | 1 916 Mo (+49 o/triangle) |

Une instance ne coûte que sa matrice et son entrée dans l'arbre OptiX du haut.
Ce qui coûte, c'est **le nombre d'objets** : en RAM côté serveur (~3 Ko
chacun, objets et propriétés LuxCore + tables Python) et en temps
(`DuplicateObject` + construction des BVH).

**L'out-of-core aide-t-il au-delà de 24 Go ? Non, et il n'en a pas besoin sous
Windows.** Lest de 20,7 Go réservé par l'API CUDA (`mega_vram_ballast.py`),
2,57 Go restant libres ; scène de 60 M triangles uniques (3,9 Go selon
LuxCore) : **rendue dans les deux cas**, `opencl.outofcore.enable` = 0 ou 1,
mêmes 3,9 Go déclarés, image complète. Le pilote WDDM déborde de lui-même en
mémoire système partagée (jusqu'à la moitié de la RAM, 32 Go ici) — c'est ce
que `lux_server.py` avait déjà observé (« 40 Mo libres … rendu continu »).
Non mesuré : la perte de vitesse quand une grande partie de la scène est en
mémoire système (à 320×180 et 36 spp, rien de visible).

## 4. Où ça casse

Rien n'a cassé jusqu'à 10⁷ instances et 32 M triangles uniques. Ce qui
cassera en premier, en montant :

1. **La RAM du serveur** : 33 Go à 10⁷ instances. Avec Clarisse (7 Go en pic)
   et le système, la machine de 64 Go est pleine vers **1,5 × 10⁷ instances**,
   puis Windows pagine (pas d'erreur, tout ralentit). Côté triangles uniques :
   ~260 o/triangle → **~120 M triangles** pour ~33 Go.
2. **Le temps** : 3,5 à 4 min jusqu'à l'image à 10⁷ — inutilisable en
   interactif. Toute édition d'un scatterer reconstruit son ensemble en entier
   (op `instances` = 100 s à 10⁷).
3. **La VRAM** ensuite seulement (6 à 9 Go à 10⁷ instances ; ~50 à 170
   o/triangle unique), et WDDM la prolonge en mémoire système.
4. Clarisse lui-même : 7,4 Go de pic dans cnode à 10⁷ (contre 2,9 Go pour le
   natif) — l'aplatissement par `get_geometries` et le tableau de matrices.

## 5. Correctifs proposés, classés par gain

| # | Où | Correctif | Gain attendu |
|---|---|---|---|
| 1 | layer | **Ne pas rendre deux fois.** Chaque cas fait deux `rendu final` (deux sessions LuxCore). Ancienne version : `get_image` rappelé sans édition ; version 14 h 26 : une salissure 0x7d0 juste après le 1er rendu renvoie **le maillage entier** (« mise a jour (salissure 0x7d0) : 1 message », 671 Mo de plus à 32 M triangles) puis relance le rendu. Comparer la signature d'un `mesh` avant de l'envoyer (comme le layer le fait déjà pour `shape`), et ne pas relancer un rendu final si rien n'a été envoyé. | ÷1,5 à ÷2 sur le temps jusqu'à l'image (10⁷ : 226 → ~150 s ; 16 M : 16 → ~9 s), transfert ÷2 sur les maillages |
| 2 | serveur | **Ensembles d'instances par blocs** (par ex. 10⁵ matrices par objet modèle) : une édition ne reconstruit que les blocs touchés, et la liste Python de 10⁷ noms disparaît (garder le préfixe et le compte, pas les noms). | Édition interactive d'un scatterer de 10⁷ : de ~100 s à quelques secondes ; quelques Go de RAM en moins |
| 3 | layer | **Lire les matrices par l'API de l'arbre** (`ModuleSceneObjectTree::get_instance_final_matrix` / `get_instance_matrices`, déjà utilisées par le diagnostic du layer) au lieu de `get_geometries`, qui construit une entrée `ModuleSceneObjectGeometry` par feuille. | Pic RAM Clarisse 7,4 → ~3 Go à 10⁷ ; export 10 s → quelques s (à mesurer) |
| 4 | layer + serveur | **Garde-fou** : estimer la RAM du serveur (≈ 3,3 Ko × instances + 260 o × triangles uniques + 2,3 Go) et, au-delà de la RAM libre, refuser avec un message clair (« scène trop grande pour LuxCore : N instances… ») au lieu de faire paginer la machine. | Robustesse (pas de machine figée) |
| 5 | protocole | Matrices en 3×4 float (48 o au lieu de 64). | −25 % de transfert sur les instances (610 → 460 Mo à 10⁷) ; faible devant le reste |
| 6 | serveur | Ne pas activer `opencl.outofcore.enable` (aucun effet mesuré) ; garder l'avertissement VRAM existant. | — (évite une fausse piste) |
| 7 | layer + serveur + contrat | **Forme `group` pour les niveaux intérieurs de l'imbrication** (mesuré au §7 : elle recopie, mais réduit le nombre d'objets de 10⁷ à 10³). | Cas 100 × 100 × 1 000 : **226 s / 33 Go → 1,5 s / 1,5 Go** (prototype pyluxcore) |

Le n° 1 et le n° 3 relèvent de la session layer, les n° 2 et n° 6 de la
session serveur, le n° 5 du maître (contrat).

## 7. La forme `group` de LuxCore : garder l'imbrication — à adopter

Correctif n° 7, mesuré le 2026-12-02 (prototype pyluxcore direct, sans
`luxcore/server/` ni Clarisse ; même matériel et mêmes réglages que le
serveur : PATHOCL, CUDA + OptiX, 320×180, 4 spp).

### 7.1 Syntaxe (trouvée par essais, `mega_group_syntax.py`)

```
scene.shapes.G.type = group
scene.shapes.G.<i>.shape = <nom d'une forme : maillage, ou autre groupe>
scene.shapes.G.<i>.transformation = <16 valeurs, matrice LuxCore>
```

Refusées (« Unknown shape name in a group shape G: shape ») :
`G.shape.<i>.name`, `G.shape.<i>.shape`, `G.shape.<i>` + `G.transformation.<i>`,
`G.<forme>.transformation`, `G.<i>.name`. **Un groupe peut contenir un groupe**
(`G2.<i>.shape = G1` accepté et rendu). Un objet pointe sur un groupe comme
sur un maillage (`scene.objects.o.shape = G`), et `DuplicateObject` marche
dessus.

### 7.2 Recopie-t-il ? Oui — c'est une fusion, pas une instance

À la relecture (`Scene.ToProperties`), l'objet ne référence plus `G` mais un
maillage appliqué (`…objects.o.ply`, `…appliedtransformation`) : le groupe est
fusionné en **un maillage** au `Parse`. La VRAM le confirme : `g2` (groupe de
100 × 100 = 10 000 prototypes de 968 triangles = 9,68 M triangles) coûte
**434 Mo de plus** que `g1` (groupe de 100 prototypes), soit **45 o par
triangle fusionné** — le tarif d'un maillage unique (49 o/triangle, §3). Les
objets qui pointent sur le groupe, eux, sont de vraies instances (le groupe
fusionné n'existe qu'une fois en VRAM).

Donc `group` ne remplace pas l'instanciation : il permet de **recopier les
niveaux intérieurs d'une imbrication, tant qu'ils sont petits, et d'instancier
le niveau extérieur**. C'est exactement ce qui manque : le coût de LuxCore est
le **nombre d'objets**, pas le nombre de triangles d'un niveau intérieur.

### 7.3 Mesures sur le cas imbriqué 100 × 100 × 1 000 (`mega_group_probe.py`)

| Variante | Objets LuxCore | Triangles fusionnés (VRAM) | Construction de la scène | Jusqu'à l'image | RAM (privée / pic de travail) | VRAM LuxCore |
|---|---|---|---|---|---|---|
| serveur actuel, aplati (§2, `nest3_1e7`) | 10⁷ | 968 | 100 s (op `instances`) | **226 s** (2 rendus) ; 1er rendu 148 s | **33,5 Go** / 27,5 Go | 6 à 9 Go (global) |
| `g1` : G1 = 100 prototypes ; 10⁵ objets de G1 | 10⁵ | 96 800 | 0,66 s | **1,64 s** | 2,9 Go / 0,6 Go | **987 Mo** |
| `g2` : G2 = 100 × G1 ; 10³ objets de G2 | 10³ | 9,68 M | 0,24 s | **1,54 s** | 4,2 Go / 1,5 Go | **1 421 Mo** |

Même cas à 10⁶ (100 × 100 × 100) : aplati 9,4 s / 5,1 Go / 1 411 Mo ;
`g1` 0,6 s / 2,6 Go / 944 Mo ; `g2` 1,3 s / 4,2 Go / 1 420 Mo. LuxCore compte
bien 9,68 × 10⁹ triangles (resp. 9,68 × 10⁸) dans les trois variantes : toutes
les instances sont rendues.

Le témoin aplati à 10⁷ vient du vrai serveur (§2) ; en pyluxcore direct, je
ne l'ai rendu qu'à 10⁶ (9,4 s contre 19,9 s par le serveur : le reste est le
coût du serveur et du double rendu).

Gain sur le cas demandé : **×140 en temps, ×20 en RAM, ×4 à ×6 en VRAM**.
`g1` (fusionner le seul niveau intérieur) donne déjà presque tout, avec la
VRAM la plus basse.

### 7.4 Limites

- **Budget de recopie** : fusionner un niveau coûte ~45 o par triangle
  fusionné. Un scatterer intérieur de 10⁴ points d'un prototype de 100 k
  triangles = 10⁹ triangles = 45 Go : **impossible**. Règle : fusionner un
  niveau seulement si (points × triangles du prototype) reste sous un budget,
  par exemple **10 M triangles (~0,5 Go)** ; sinon, l'instancier comme
  aujourd'hui (objets aplatis).
- **Un matériau par groupe** : le groupe devient un seul maillage, donc un
  seul matériau, un seul id d'objet (AOV `lux_object_id` / masques) et une
  seule visibilité. Un scatterer à plusieurs prototypes de matériaux
  différents → un groupe par (niveau, matériau).
- **Édition** : changer le niveau extérieur ne touche que ses objets (10³ ou
  10⁵ matrices) ; changer un niveau intérieur refait la fusion (0,2 s pour
  10⁴ membres de 968 triangles ; proportionnelle aux triangles fusionnés).
- Non mesuré : flou de bougé à l'intérieur d'un groupe (la fusion fige les
  matrices intérieures ; seul le niveau extérieur peut porter `motion`) ;
  groupes de plusieurs millions de membres (les propriétés sont construites
  une par membre en Python : 0,2 s pour 10⁴, à vérifier à 10⁶).

### 7.5 Verdict : à adopter

Pour les scatterers imbriqués de Clarisse (le cas « méga-scène » typique :
forêts de bosquets d'arbres), `group` ramène LuxCore dans la course : 10⁷
instances imbriquées en 1,5 s au lieu de près de 4 min, sans dépasser 1,5 Go
de VRAM. Pour un scatterer **plat** de 10⁷ points, il n'apporte rien (pas de
niveau intérieur à fusionner) : là, les correctifs n° 1 à n° 3 restent la voie.

**Côté Clarisse (session layer)** : ne plus aplatir par
`ModuleSceneObject::get_geometries`, mais descendre l'arbre :
`ModuleSceneObjectTree::get_base_objects()` (les prototypes — pour un
scatterer de scatterer, ce sont les arbres du niveau inférieur),
`get_instances()` (indice de prototype par instance) et
`get_instance_final_matrix(k, 0)` (`module_scene_object_tree.h`, déjà
appelées par le diagnostic du layer). Pour chaque arbre intérieur dont
(instances × triangles) tient dans le budget : un message `group` ; sinon,
aplatir ce sous-arbre comme aujourd'hui. **À vérifier par la session layer :
`get_instance_final_matrix` rend-il la matrice relative à l'arbre parent ou
la matrice monde** (la composition des niveaux en dépend).

**Changement de contrat proposé** (écrit aussi dans `docs/contract-changes.md`) :

- Nouvel op **`group`** `{id, members: [{shape: <id de forme ou de groupe>,
  count: n}, …], material?}` + tableau `matrices` (f32, 16 × Σn, convention
  des matrices du contrat, matrice de chaque membre **relative au groupe**).
  Le serveur pose `scene.shapes.<g>.type = group`, `.<i>.shape`,
  `.<i>.transformation`, et garde la table id → forme comme pour `shape`.
- `instances.shape` peut désigner un `group`.
- `delete` d'un `group` encore utilisé → `error` (comme pour `shape`).
- Un `group` qui change → le serveur reconstruit les ensembles `instances`
  qui l'utilisent (comme pour `shape`).

## 8. Bancs

- `native/tests/mega_run.py` (Python 3.13) — matrice des cas, cnode tué par
  PID au-delà du délai ; sorties dans `native/build/mega_out/<cas>_<moteur>/`
  (`result.json`, `server_stats.json`, `server.log`, `layer.log`,
  `image.exr`) et `summary.jsonl`. `python tests/mega_run.py [cas…] [--lux|--native]`.
- `native/tests/mega_scene.py` — script cnode qui construit et rend un cas.
- `native/tests/mega_server_wrap.py` — lanceur du vrai serveur
  (`CLARISSE_LUX_SERVER_SCRIPT`) : journal à part, RAM et VRAM par processus
  (compteur Windows « GPU Process Memory » ; trop lent pour les rendus de
  3 s, d'où les VRAM globales du §2).
- `native/tests/mega_lux_probe.py` — sonde pyluxcore directe (instances
  partagées ou copiées, `accelerator.instances.enable`, `opencl.outofcore.enable`).
- `native/tests/mega_vram_ballast.py` — lest de VRAM par l'API driver CUDA.
- `native/tests/mega_group_syntax.py` — syntaxe de la forme LuxCore `group` (essais).
- `native/tests/mega_group_probe.py` — cas imbriqué A × B × C : `flat`, `g1`, `g2` (forme `group`). `python tests/mega_group_probe.py g2 100 100 1000`.

Précautions : une autre session faisait tourner son banc layer (cnode + faux
serveur) pendant la matrice ; d'où les VRAM globales en ordre de grandeur
seulement. La VRAM rapportée par LuxCore (§3) n'a pas ce défaut.
