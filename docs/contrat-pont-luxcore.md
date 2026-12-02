# Contrat du pont Clarisse ⇄ LuxCore — v1

Tenu par la session maître. **Aucune sous-session ne le modifie** : une demande
de changement s'écrit dans `docs/contract-changes.md` (date, qui, quoi, pourquoi),
le maître tranche et publie une nouvelle version ici.

Contexte : `docs/moteur-gpu.md` (pourquoi LuxCore hors processus),
`docs/luxcore-sonde.md` (ce que LuxCore fait sur la 3090, propriétés vérifiées),
`docs/rendu-interactif.md` (ce que le layer custom sait faire dans Clarisse).

---

## 1. Les deux processus

| | **Client** | **Serveur** |
|---|---|---|
| Quoi | node Clarisse `LayerLux` (dérivé de `LayerScene`), DLL C++ dans `native/luxcore_layer/` | `luxcore/server/lux_server.py`, Python 3.13 + `pyluxcore` 2.11.2 |
| Vit dans | `clarisse.exe` (ou `cnode.exe`) | son propre processus |
| Rôle | parcourt la scène, envoie géométrie / caméra / lumières / matériaux et leurs changements, affiche l'image | tient la session LuxCore, applique les éditions, rend sur GPU, publie l'image |

**Le client lance le serveur** (`CreateProcess`) au premier besoin, avec :
`<python> <repo>\luxcore\server\lux_server.py --port <p> --shm <nom>`.
`<python>` vient de l'attribut `server_python` du layer (défaut
`C:\Users\Anon\AppData\Local\Programs\Python\Python313\python.exe`), `<repo>`
est déduit du chemin de la DLL (`native/build/..` → racine). Le client tue
**son** serveur (par handle de processus, jamais par nom) à la destruction du
layer. Le serveur s'arrête aussi seul si la connexion se ferme.

Un serveur = un layer = une session LuxCore. Port TCP `127.0.0.1`, choisi par le
client (0 interdit : le client prend un port libre et le passe).

---

## 2. Canal de commandes : TCP local, messages encadrés

Chaque message, dans les deux sens :

```
uint32 LE  longueur_entete
uint32 LE  longueur_charge
<entete>   JSON UTF-8, objet, toujours un champ "op"
<charge>   octets bruts (tableaux binaires), éventuellement vide
```

Les tableaux binaires sont décrits dans l'en-tête par
`"arrays": [{"name": "points", "dtype": "f32"|"u32", "count": N}, ...]`
et posés **dans cet ordre, bout à bout, little-endian** dans la charge.

### Client → serveur

| op | champs | charge | effet |
|---|---|---|---|
| `hello` | `version: 1`, `width`, `height` | — | réponse `hello_ok` |
| `begin` | — | — | ouvre un lot d'éditions (`BeginSceneEdit`) |
| `end` | — | — | ferme le lot (`EndSceneEdit`), le rendu repart |
| `mesh` | `id`, `matrix` (16 f64, ligne par ligne, objet→monde, convention Clarisse), `material` (id ou `null`) | `points` f32×3N, `triangles` u32×3T, optionnels `normals` f32×3N, `uvs` f32×2N (par sommet) | crée ou remplace l'objet `id` |
| `xform` | `id`, `matrix` | — | ne change que la transformation |
| `delete` | `id` | — | supprime objet, lumière ou matériau `id` |
| `camera` | `matrix` (caméra→monde, Clarisse : regarde vers −Z local, Y haut), `fov_deg` (champ de vision **horizontal**), `near`, `far` (optionnels) | — | — |
| `light` | `id`, `kind` (`point`/`spot`/`distant`/`area`/`env`), `matrix`, `color` (3 f64, linéaire), `intensity`, plus selon le type : `cone_deg`, `size`, `file` | `area` : maillage comme `mesh` | crée ou remplace |
| `material` | `id`, `props` : dict de propriétés LuxCore **sans préfixe**, ex. `{"type": "glass", "kr": [1,1,1], "interiorior": 1.5}` | — | le serveur préfixe `scene.materials.<id>.` |
| `texture` | `id`, `props` (idem, préfixe `scene.textures.<id>.`) | — | |
| `render` | `mode`: `interactive` | `final`, `caustics`: bool, `halt_spp` (option) | — | voir §4 |
| `stop` | — | — | arrête le rendu, garde la scène |
| `quit` | — | — | ferme proprement |

Les `id` sont des chaînes libres côté client (le chemin complet Clarisse de
l'objet, ex. `project://scene/ball`). **Le serveur les assainit** pour LuxCore
(caractères non alphanumériques → `_`, plus un suffixe de hachage pour
l'unicité) et garde la table ; le client n'en sait rien.

**Conversion de repère : au serveur, une seule fois.** Clarisse est Y-haut,
mètres/unités libres. Le serveur convertit matrices et caméra vers LuxCore ;
le client envoie le monde Clarisse tel quel.

Un matériau absent ou inconnu → matériau gris mat par défaut, et un `log`.

### Serveur → client

| op | champs |
|---|---|
| `hello_ok` | `version: 1`, `devices`: liste (nom, type), `luxcore`: version |
| `status` | `state` (`idle`/`rendering`/`caustics`/`done`), `spp`, `samples_per_sec`, `elapsed`, `frame` (n° de la dernière image publiée) |
| `log` | `level` (`info`/`warn`/`error`), `msg` |
| `error` | `msg`, `op` fautif |

Le serveur envoie un `status` au plus 4 fois par seconde.

---

## 3. Canal d'image : mémoire partagée Windows

Mapping nommé `Local\<shm>` (`CreateFileMapping` côté client, ouvert en
Python par `mmap.mmap(-1, taille, tagname=<shm>)`), **créé par le client**,
taille fixe = en-tête + 2 tampons pleine résolution.

```
offset 0   char[8]   "LUXSHM01"
       8   uint32    width
      12   uint32    height
      16   uint32    channels        = 4 (RGBA float32, linéaire, non pré-tonemappé)
      20   uint32    front           index du tampon lisible : 0 ou 1
      24   uint64    frame           incrémenté à chaque publication
      32   uint32    spp
      36   uint32    flags           bit0 = débruité, bit1 = caustiques actives
      40   ...       réservé jusqu'à 64
      64   float32[w*h*4]  tampon 0
      ...  float32[w*h*4]  tampon 1
```

**Protocole double tampon** : le serveur écrit dans le tampon `1 - front`,
puis écrit `spp`/`flags`, puis `front`, puis `frame` en dernier. Le client lit
`frame`, lit `front`, copie, relit `frame` : s'il a changé pendant la copie, il
recopie. Pas de verrou.

Ordre des lignes : **première ligne = haut de l'image**. Le client retourne si
le canvas Clarisse l'exige.

Changement de résolution : le client recrée le mapping sous un nouveau nom et
renvoie `hello` avec le nouveau `shm` (champ `shm` optionnel de `hello`).

---

## 4. Politique de rendu (serveur)

Mesures de `docs/luxcore-sonde.md` : le cache PhotonGI **n'est pas recalculé**
par `EndSceneEdit`.

- `render interactive, caustics=false` : `PATHOCL`, CUDA+OptiX sur la 3090,
  `opencl.native.threads.count = 0`, pas de PhotonGI. Chaque `end` relance.
- `render interactive, caustics=true` : comme ci-dessus pendant les éditions ;
  quand **aucune édition n'est arrivée depuis `caustics_idle_s`** (défaut 1,0 s),
  le serveur **recrée** une session avec PhotonGI caustiques et continue
  dessus. Toute nouvelle édition repasse en mode sans PhotonGI.
- `final` : session PhotonGI si `caustics`, jusqu'à `halt_spp`.
- Débruitage OptiX (GPU) appliqué à l'image publiée quand `spp` < 64 ; au-delà,
  image brute. `flags` le dit.
- Publication d'image : au plus toutes les 100 ms.
- Cache des noyaux GPU : le serveur fixe le dossier de cache hors de `TEMP`,
  dans `%LOCALAPPDATA%\ClarisseAdd\luxcore_kernel_cache` (voir la sonde pour
  le nom de la propriété ; si LuxCore ne l'expose pas, le signaler dans
  `contract-changes.md`).

---

## 5. Côté Clarisse : ce que `LayerLux` doit faire

- Hériter de `LayerScene` (geometries, lights, active_camera, et les références
  cachées `__geometries__`/`__lights__` qui portent la salissure).
- Afficher par la **voie 1** (minuteur qui resalit le layer, `get_image` rend la
  dernière image de la mémoire partagée). La voie 0 reste possible plus tard.
- **Ne jamais appeler `update_region` sur plus de 4096 pixels** (tuiles 64×64) :
  au-delà, `widget_image_view.dll` plante.
- Détecter les changements et envoyer le **minimum** : `xform` si seule la
  salissure de mouvement est présente, `mesh` si la géométrie change, export
  complet au premier rendu. Comparer à l'état précédent (table id → matrice,
  id → compteur de géométrie) pour savoir *quel* objet a changé.
- v1 géométrie : polymeshes (triangulées côté client), avec normales et UV si
  présentes. Instances et fur : hors v1.
- v1 matériaux : un matériau Clarisse inconnu → `null` (gris). Les nodes de
  matériaux LuxCore viendront en v2 et n'émettront que des `material`/`texture`
  conformes au §2 — **rien dans le client v1 ne doit supposer leur forme**.

---

## 6. Versions

- **v1 — 2026-12-02** : première version.

---

# Contrat v2 — 2026-12-02 (complète et, en cas de conflit, remplace la v1)

Intègre `docs/contract-changes.md` jusqu'au 2026-12-02 midi, et ouvre le
périmètre complet demandé par Romain : **matériaux dans le Shader Editor,
système de caméras, lumières par layer, Render Manager, AOV Manager**.

## v2.1 — Précisions de la v1 (désormais la règle)

- `arrays[].count` = nombre de **scalaires** (`points` de N sommets → 3N).
- Matrices : 16 valeurs `get_item(ligne, colonne)` ligne par ligne, p' = M·p,
  translation aux indices 3, 7, 11. Le serveur convertit.
- `error` porte `failed_op`.
- `xform` ne vaut que pour `mesh` et `light area` ; les autres lumières sont
  renvoyées entières par `light`.
- Éditions hors `begin`/`end` acceptées, encadrées par le serveur.
- Lumières : `spot.cone_deg` = **demi-angle** (le client divise `cone_angle`
  de Clarisse par 2) ; `distant` propage vers −Z local ; `area` émet vers −Z
  local ; `env` : `file` → `infinite`, sinon `constantinfinite`.
  `intensity` = `intensity × 2^exposure`. **La conversion d'unités
  Clarisse → LuxCore (calibrage) est faite au serveur**, par type de lumière,
  pour que le client envoie le monde Clarisse tel quel.
- Environnement du serveur : le client retire `PYTHON*` hérités, pose
  `PYTHONUNBUFFERED=1`, `PYTHONIOENCODING=utf-8` ; journal serveur dans
  `%APPDATA%\Isotropix\Clarisse\luxcore_server.log` ; `CLARISSE_LUX_SERVER_SCRIPT`
  remplace le script du serveur (bancs).
- §4 : interactif = **RTPATHOCL** ; PhotonGI et `final` = PATHOCL. Cache des
  noyaux par redirection de `TMP`/`TEMP` du processus serveur vers
  `%LOCALAPPDATA%\ClarisseAdd\luxcore_kernel_cache`. Débruitage : jamais sur
  la 1re image d'une session ni sur l'aperçu RTPATHOCL ; en PATHOCL rien sous
  4 spp. `render.caustics_idle_s` optionnel (défaut 1,0).

## v2.2 — Matériaux et textures : nodes Clarisse `Lux*`

Les nodes vivent dans `native/luxcore_materials/` (session matériaux). Le
layer ne les connaît **que par cette convention**, jamais par leur code :

- Classe Clarisse `LuxMaterial<Type>` (dérivée de `Material`) et
  `LuxTexture<Type>` (dérivée de `Texture` ou `TextureSpatial`).
- Attribut chaîne caché `lux_type` = la valeur LuxCore de `type`
  (`glass`, `disney`, `matte`, `imagemap`, …).
- Chaque autre attribut du groupe `lux` porte une propriété LuxCore : nom de
  l'attribut = nom de la propriété avec `.` remplacé par `__`
  (`transparency.front` → `transparency__front`). Types : double/long/bool →
  scalaire, couleur/vec3 → 3 valeurs, chaîne/fichier → chaîne.
- Un attribut **texturable** branché sur un autre node `LuxTexture*` → la
  valeur envoyée est `{"tex": "<id du node branché>"}` ; branché sur une
  texture **native** Clarisse → le layer tente la traduction v2.4, sinon
  valeur constante de l'attribut.
- Attributs de réglage communs à tous les `LuxMaterial*` (groupe `lux_common`) :
  `holdout__enable`, `shadowcatcher__enable`,
  `shadowcatcher__onlyinfinitelights`, `photongi__enable`,
  `transparency__front`, `transparency__back`, `id`, `emission*`,
  `visibility__indirect__*`.
- Le layer parcourt le graphe en profondeur, envoie d'abord les `texture`,
  puis les `material`, avec `props` = dict des attributs convertis + `type`.
- **Dans le serveur**, une valeur `{"tex": id}` est remplacée par le nom
  assaini de la texture `id`.
- Rendu Clarisse natif et 3D View : chaque `LuxMaterial*` évalue une
  approximation CPU (couleur diffuse, rugosité, opacité) pour que la scène
  reste lisible hors LuxCore.

## v2.3 — Affectation et shading groups

Un polymesh à plusieurs shading groups est envoyé en **un `mesh` par groupe**,
id = `<chemin>|<shading group>`. Un `xform` du parent est répété pour chaque
sous-mesh. Matériau d'un groupe : celui que Clarisse affecte (y compris par
override du layer) ; `LuxMaterial*` → son id ; matériau natif → traduction
v2.4 ; sinon `null`.

## v2.4 — Traduction des matériaux natifs (best effort, côté layer)

`MaterialPhysicalStandard` → `disney` ; `MaterialPhysicalDiffuse` → `matte` ;
`MaterialPhysicalDielectric` → `glass`/`roughglass` ; `MaterialPhysicalConductor`
→ `metal2` ; `TextureMapFile` → `imagemap` ; constantes → valeurs. Le reste →
gris et un `log warn` qui nomme le node. La table exacte est tenue dans
`docs/luxcore-layer.md`.

## v2.5 — Caméras

`camera` gagne : `kind` (`perspective`/`orthographic`/`spherical`/`cylindrical`
selon ce que LuxCore sait faire), `ortho_width`, `fstop` + `focus_distance` +
`lens_radius` (profondeur de champ), `blades`, `screen_window` (décalage de
film), `shutter_open`/`shutter_close` et `matrix_close` (flou de bougé caméra),
`clip_near`/`clip_far`. Le layer lit les attributs de la caméra Clarisse
active du layer ; ce qu'il ne sait pas traduire → `log warn`.

## v2.6 — Lumières par layer

Le layer n'envoie **que** les lumières de son groupe `lights` (et les
géométries de son groupe `geometries`), comme un Layer 3D. Le light linking
(si Clarisse l'expose sur le layer ou l'objet) se traduit en **groupes de
radiance** LuxCore : champ `light.group` (entier), et l'AOV `RADIANCE_GROUP`
correspondant.

## v2.7 — Rendu final, Render Manager, AOV

À préciser par la session d'étude Render/AOV (`docs/clarisse-render-aov.md`),
mais le serveur doit déjà savoir :

- `render` `mode: final` avec `halt_spp` et/ou `halt_time`, `outputs` : liste
  de noms de sorties LuxCore (`RGBA`, `ALPHA`, `DEPTH`, `SHADING_NORMAL`,
  `POSITION`, `DIRECT_DIFFUSE`, `INDIRECT_DIFFUSE`, `DIRECT_GLOSSY`,
  `INDIRECT_GLOSSY`, `INDIRECT_SPECULAR`, `EMISSION`, `CAUSTIC`, `ALBEDO`,
  `OBJECT_ID`, `MATERIAL_ID`, `OBJECT_ID_MASK` avec `id`, `MATERIAL_ID_MASK`
  avec `id`, `DIRECT_SHADOW_MASK`, `INDIRECT_SHADOW_MASK`,
  `RADIANCE_GROUP` avec `id`).
- Chaque sortie demandée est publiée dans la mémoire partagée à la suite du
  beauty : l'en-tête gagne à l'offset 40 un `uint32 n_aov`, et à l'offset 64
  une **table** de `n_aov` entrées `{char[32] nom, uint32 canaux, uint64
  offset}` avant les tampons (la v1 reste valide pour `n_aov = 0`). Les AOV
  sont publiés à la fin du rendu final et, en interactif, seulement si
  demandés.
- `status.state = done` quand le rendu final est terminé ; le client lit
  alors tout et rend la main.

---

# Contrat v3 — 2026-12-02 soir

**Adopte tel quel** :
- toutes les entrées de `docs/contract-changes.md` à cette date (sessions
  layer, serveur, matériaux), dont `shape`, `instances`, `mesh.subdiv`,
  `light.camera_visible`, `{"mat": id}`, `write_exr`, calibrage au serveur
  (`luxcore/server/light_calibration.json`) ;
- les changements proposés au §8 de `docs/clarisse-render-aov.md` :
  `render.halt_time`, `done` à la première limite atteinte, `outputs` en
  objets `{type, id}`, nommage `TYPE` / `TYPE_<id>`, conventions des AOV
  (DEPTH en Z caméra, normales et positions dans le monde Clarisse, lignes
  haut → bas, non prémultipliés), `camera` v3 (`kind`, `screen_window`,
  `lens_radius`/`focus_distance`, `blades`, `environment_deg`,
  `shutter_open`/`shutter_close`, `motion: [{time, matrix}]` qui remplace
  `matrix_close`), et le flou de bougé des objets par `motion`.

**AOV Manager** : l'AOV Editor natif de Clarisse ne travaille que sur un
`ModuleLayer3d` (étude §2.3). `LayerLux` porte donc **sa propre liste d'AOV**
(groupe `aov` du CID) ; chaque AOV coché devient un groupe du
`OfChannelManager` et des canaux du canvas, écrits dans l'EXR multicanal.
