# Demandes de changement du contrat du pont Clarisse ⇄ LuxCore

Une entrée par demande : date, qui, quoi, pourquoi. Le maître tranche et
publie la nouvelle version dans `docs/contrat-pont-luxcore.md`.

---

## 2026-12-02 — session layer (LayerLux) — précisions de v1

Rien de bloquant : le client et le serveur font déjà la même lecture. Ce sont
des ambiguïtés du texte v1 à fixer pour la suite.

1. **`arrays[].count` = nombre de SCALAIRES**, pas de vecteurs. `points` de N
   sommets → `count: 3N` ; octets = `count × 4`. Le §2 écrit « count: N » à
   côté de « f32×3N ». Client et serveur lisent tous deux des scalaires.
2. **Matrice** : les 16 valeurs sont `get_item(ligne, colonne)` ligne par
   ligne (`gmath_matrix4x4.h`), convention p' = M·p (`multiply`,
   `gmath_matrix4x4.h:614-620`), **translation aux indices 3, 7, 11**, dernière
   ligne `0 0 0 1`. À écrire tel quel au §2.
3. **Message `error`** : le §2 donne deux champs « op » (`op: error` et l'op
   fautif). Le serveur envoie `failed_op` ; le client lit `failed_op`. Écrire
   `failed_op` dans le contrat.
4. **Champs des lumières** (§2 dit seulement « selon le type ») :
   - `point` : `size` = rayon de la sphère émettrice (attribut `radius`) ;
   - `spot` : `cone_deg` = `cone_angle`, `size` = `radius` ;
   - `distant` : `cone_deg` = `angle` de Clarisse (diamètre apparent) ;
   - `area` : maillage dans le plan XY local, **face émettrice vers −Z
     local**, `size` = côté (2 × `radius`, forme carrée ; disque de rayon
     `radius` en 32 triangles si `shape` = Disk) ;
   - `env` : `file` seulement si la couleur porte une texture avec un
     attribut `filename` ;
   - `intensity` = `intensity × 2^exposure` de Clarisse, `color` = `color`.
   Le sens −Z de `area` est une hypothèse (cohérente avec la caméra et
   `distant`) à vérifier contre un rendu Clarisse.
5. **`xform` sur une lumière** : le serveur le refuse ; le client renvoie un
   `light` complet. À écrire : `xform` ne vaut que pour `mesh` (et `area`).
6. **Environnement du serveur** : le client retire toutes les variables
   `PYTHON*` héritées de Clarisse (son Python 3.7 embarqué pose
   `PYTHONHOME`/`PYTHONPATH`, qui casseraient Python 3.13) et ajoute
   `PYTHONUNBUFFERED=1`, `PYTHONIOENCODING=utf-8`. Sorties du serveur dans
   `%APPDATA%\Isotropix\Clarisse\luxcore_server.log`.
7. **Prise de test** : la variable `CLARISSE_LUX_SERVER_SCRIPT`, si elle est
   posée, remplace `<dépôt>\luxcore\server\lux_server.py` (le banc y branche
   son faux serveur). À mentionner au §1.
8. **`hello` envoie toujours `shm`** (même au premier `hello`, où il vaut
   le `--shm` de la ligne de commande). Inoffensif ; le §3 le dit optionnel.

## 2026-12-02 — session serveur (lux_server.py) — écarts et précisions

Le serveur fait déjà ce qui est décrit ici (hypothèse la plus simple) ; détails
et mesures dans `docs/luxcore-serveur.md`.

1. **§4, moteur interactif = RTPATHOCL, pas PATHOCL.** PATHOCL sort sous ~30 spp
   un motif de lignes horizontales que le débruiteur OptiX ne corrige pas (et
   RANDOM fait pareil que SOBOL). RTPATHOCL donne une image propre dès la 1re
   passe et repart ~40 ms après `EndSceneEdit`. PhotonGI et `final` restent en
   PATHOCL. À écrire au §4. Coût : RTPATHOCL a ses propres noyaux (5 min 14 s
   de compilation une fois ; faite sur cette machine).
2. **§4, cache des noyaux : pas de propriété LuxCore.** Le dossier vient de
   `TMP`/`TEMP`. Le serveur redirige `TMP`/`TEMP` de son propre processus vers
   `%LOCALAPPDATA%\ClarisseAdd\luxcore_kernel_cache` et y recopie l'ancien
   cache. À écrire ; et prévoir dans `install.py` un pré-remplissage
   (`pyluxcore.KernelCacheFill`) pour PATHOCL, PATHOCL+PhotonGI et RTPATHOCL.
3. **§4, débruitage : trois exceptions à « OptiX sous 64 spp ».** Pas de
   débruitage sur la 1re image d'une session (init OptiX 0,5–1,3 s), ni pendant
   l'aperçu RTPATHOCL (spp ≤ 8 : un pixel par bloc 4×4, débruité il donne des
   valeurs ~1e9 et 93 % d'alpha nul). En PATHOCL, aucune image sous 4 spp
   (film incomplet, 82 % d'alpha nul). `flags` bit 0 dit toujours la vérité.
4. **§4, `caustics_idle_s` : champ optionnel de `render`** (défaut 1,0). Le
   repos se compte depuis la plus tardive de : dernière édition, 1re image
   publiée de la session interactive.
5. **§2, `spot.cone_deg` = demi-angle** (c'est `coneangle` de LuxCore ;
   mesuré : 20° → disque de ~1,5 m de rayon à 4 m). La session layer envoie
   `cone_angle` de Clarisse : si c'est un angle total, le client doit le
   diviser par 2. À trancher et écrire.
6. **§2, `distant`** : direction de propagation = −Z local. `env` : `file` →
   `infinite` + matrice ; sans `file` → `constantinfinite` (couleur × intensité).
   `point.size`, `spot.size`, `distant.cone_deg` (envoyés par le client) sont
   **ignorés** en v1. `area` : émet du côté de la normale géométrique des
   triangles ; le client met la face émettrice vers −Z local, donc ses
   triangles doivent tourner dans ce sens.
7. **§2, éditions hors `begin`/`end`** : acceptées, encadrées par le serveur.
8. **§2, `status.state = done`** seulement si `halt_spp` est atteint.
9. Points déjà demandés par la session layer et que le serveur applique :
   `count` = scalaires, matrice = lignes de `get_item` (translation 3/7/11 ;
   le serveur transpose et prévient si elle arrive en 12/13/14), `failed_op`
   dans `error`, `xform` refusé sur `point`/`spot`/`distant`/`env`.

## 2026-12-02 — session layer — réponse sur `spot.cone_deg` (point 5 serveur)

Tranché côté client : la doc de référence de `LightPhysicalSpot` décrit
`cone_angle` comme « the field angle of the outgoing beam », donc l'angle
**total**. Le client envoie désormais `cone_deg = cone_angle / 2` (demi-angle,
ce qu'attend le serveur). Tenu par le banc faux serveur (40 → 20). À écrire
au §2 : `spot.cone_deg` = demi-angle. Non encore confronté à un rendu Clarisse.
10. **§2, `camera.fov_deg` (horizontal) : rien à changer au contrat**, mais
    précision utile : LuxCore applique `fieldofview` au plus GRAND côté. Le
    serveur passe donc l'horizontal tel quel en paysage et le convertit vers la
    hauteur en portrait (corrigé le 2026-12-02 après la mesure de la session
    layer ; banc `luxcore/tests/camera_check.py`).

## 2026-12-02 (après-midi) — session serveur — contrat v2, ce que fait le serveur

Tout est implémenté et vérifié par des bancs (détails, mesures, images :
`docs/luxcore-serveur.md`, section « Contrat v2 côté serveur »).

1. **v2.2 : `{"mat": id}`** à côté de `{"tex": id}`, pour les matériaux qui en
   référencent d'autres (`mix.material1/2`, `twosided.frontmaterial/backmaterial`).
   Référence inconnue → propriété ignorée + `log warn` (pas d'`error`).
2. **v2.7, disposition des AOV** (proposée à la session layer, à graver) :
   entrée de table = **48 octets** `{char nom[32]; uint32 canaux; uint32
   réservé; uint64 offset}` (alignement naturel du `uint64`) ; tampons beauty à
   `data0 = arrondi_64(64 + 48·n_aov)` (64 si `n_aov = 0`, v1 inchangée) ; AOV
   en simple tampon après les deux beauty ; c'est le **client** qui dimensionne
   le mapping, le serveur renvoie `error` avec `required_bytes` s'il est trop
   petit. Nom : `NOM` ou `NOM_<id>`.
3. **v2.7, masques** : PATHOCL n'accepte qu'un `OBJECT_ID_MASK` et qu'un
   `MATERIAL_ID_MASK` ; au-delà, le serveur les calcule depuis l'ID (nets).
4. **v2.7, vecteurs** : `POSITION` et `*_NORMAL` sont rendus en repère
   Clarisse (Y haut), pas LuxCore.
5. **v2.7, `mesh.object_id`** (entier, optionnel) : nouveau champ, nécessaire
   pour `OBJECT_ID_MASK`. À ajouter au §2.
6. **v2.7, `shadow_visible = false` non supporté** : LuxCore 2.11 n'a pas de
   réglage d'ombre par objet ni par matériau connu de nous. Proposition :
   retirer le champ du contrat (ou le garder « sans effet » documenté).
   `camera_visible` marche (`camerainvisible`), les ombres de l'objet restent.
7. **v2.5, sémantique** : `screen_window` 2 valeurs = décalage en fraction de
   la largeur/hauteur, 4 valeurs = fenêtre LuxCore ; `ortho_width` = largeur
   vue (unités monde) ; `lens_radius` en unités scène, sinon tiré de `fstop`
   (focale équivalente 36 mm, scène en mètres) ; `spherical` = équirectangulaire ;
   `cylindrical` non supporté par LuxCore → perspective + `log warn`.
   Flou de bougé : deux clés seulement (`matrix` à `shutter_open`,
   `matrix_close` à `shutter_close`).
8. **v2.7, `render final`** : `halt_spp` et/ou `halt_time` obligatoire(s) ;
   l'image finale est débruitée si < 64 spp (y compris la 1re) ; la session
   reste ouverte après `done`.
9. **v2.1, calibrage : appliqué.** Facteurs par type dans
   `luxcore/server/light_calibration.json` (lu au démarrage) = mesures de la
   session layer : point 3,12, spot 0,87, distant 10,45, area 1,0, env 1,0.
   Le client n'applique aucun facteur.
10. **Publication PATHOCL** : en plus du seuil de 4 spp, aucune image tant
    qu'un pixel n'a aucun échantillon (sortie `SAMPLECOUNT`) — la 1re image
    PhotonGI avait une ligne sur deux vide.

## 2026-12-02 — session étude Render/AOV — v2.5 à v2.7 précisés

Détails, preuves et sondes : `docs/clarisse-render-aov.md` (§8 pour ce qui
suit, §1-2 pour les mesures cnode).

1. **`render` final** : ajouter `halt_time` (s) à `halt_spp` ; `status.state =
   done` à la première limite atteinte (aujourd'hui seulement `halt_spp`) ;
   `stop` pendant un final → `done` avec l'image courante. Raison : en batch,
   Clarisse appelle `get_image` **une fois par frame** et écrit ce qui revient
   (mesuré) ; le layer bloque jusqu'à `done`.
2. **`outputs`** : liste d'objets `{"type": "DEPTH"}`, `{"type":
   "RADIANCE_GROUP", "id": 2}`, `{"type": "OBJECT_ID_MASK", "id": 7}` ; nom dans
   la table shm v2.7 = `TYPE` ou `TYPE_<id>`. Conventions : `DEPTH` en Z caméra
   (ou documenter que c'est une distance), `SHADING_NORMAL`/`POSITION` dans le
   monde Clarisse (Y haut), lignes haut→bas, AOV non prémultipliés.
3. **`camera`** (remplace v2.5) : `kind` (`perspective`|`orthographic`|
   `environment`), `matrix`, `fov_deg`, `screen_window` [x0,x1,y0,y1]
   (perspective : tangentes / tan(fov_deg/2) ; ortho : unités monde),
   `lens_radius` + `focus_distance` (absents sans DOF ; le serveur ne suppose
   plus un film de 36 mm), `blades`, `environment_deg`, `shutter_open`/
   `shutter_close` (secondes) et `motion: [{time, matrix}, …]` au lieu de
   `matrix_close`. Retirer `clip_near/far` : aucune caméra Clarisse n'en a.
4. **`mesh` / `xform`** : `motion: [{time, matrix}, …]` optionnel (secondes) ;
   le serveur pose `accelerator.motionblur.enable`. `mesh.camera_invisible`
   (bool) → `camerainvisible`.
5. **`light.group`** (v2.6) : garder le nom côté message, le serveur pose
   `scene.lights.<n>.id` (et `emission.id` pour `area`) — LuxCore n'a pas de
   propriété `group`.
6. **Matériaux par objet** pour `unseen_by_reflections/refractions/gi` : id
   `<mat>|<objet>` avec `visibility.indirect.*` ; règle de nommage seulement.

## 2026-12-02 — session layer — `light.camera_visible` (bool)

Toutes les lumières physiques de Clarisse ont `unseen_by_camera` (défaut
**yes**, `LightPhysical.html`) : Clarisse ne les montre pas à la caméra, et un
`LightPhysicalEnvironment` ne fait pas le fond (fond noir mesuré au calibrage).
LuxCore, lui, montrait l'environnement en fond blanc. Le client envoie
désormais dans chaque `light` : `camera_visible` = `not unseen_by_camera`.
Au serveur de le traduire (visibilité caméra de la lumière infinie, et du
maillage émetteur pour `area`). Demande : l'écrire au §2 (champ optionnel,
défaut `true` pour rester compatible).

## 2026-12-02 — session layer — calibrage `area` : gain ∝ 1/aire

Une `LightPhysicalPlane` de Clarisse émet un flux fixe : sol éclairé
identique pour un rayon de 1 et de 2 (0,003735). LuxCore émet une radiance.
Règle : gain = intensity × 4 / A (A = aire monde du maillage reçu ; k = 1 pour
le carré 2×2 par défaut). Facteurs des autres types : `docs/luxcore-layer.md` §7.
11. **Propositions de `docs/clarisse-render-aov.md` §8 déjà acceptées par le
    serveur** (en plus de la forme v2) : `outputs` avec `type`, `stop` → `done`
    en final, `kind: environment` + `environment_deg`, `camera.motion` (N clés),
    `mesh.camera_invisible`, `motion` sur `mesh`/`xform` (flou d'objet, vérifié).
    Réponse à la question ouverte : **`DEPTH` LuxCore = distance le long du
    rayon** (mesuré, écart 0,02 %), le layer convertit en Z.

## 2026-12-02 — session matériaux — compléments à v2.2 (nodes `Lux*`)

Les nodes existent (`native/luxcore_materials/`, 19 matériaux, 60 textures ;
lecture détaillée dans `docs/luxcore-materials.md` §Lire un node). Quatre
points que v2.2 ne dit pas et dont le layer et le serveur ont besoin :

1. **Références de matériau** (`mix.material1/2`, `twosided.frontmaterial/
   backmaterial`, `glossycoating.base`) : attribut Clarisse `reference` filtré
   sur `Material`. Valeur envoyée : `{"mat": "<id du node>"}`, envoyé **avant**
   le matériau qui le référence. Demande : **le serveur remplace `{"mat": id}`
   par le nom assaini du matériau `id`**, comme il le fait pour `{"tex": id}`.
2. **Règles d'omission** (sinon LuxCore lève une erreur ou change de branche) :
   - chaîne, fichier ou référence **vide → propriété omise** (ex. `metal2.preset`
     vide : LuxCore lirait un preset `""` et échouerait) ;
   - attribut caché `lux_optional` sur chaque classe : liste `nom=@unlinked`
     (omis s'il n'est branché sur aucune `LuxTexture*` : `bumptex`,
     `normaltex`, `metal2.fresnel`) et `nom=valeur` (omis s'il vaut cette
     valeur : `id=-1`).
3. **Tableaux** : `double[2]` (`mapping.uvscale`, `mapping.uvdelta`) → liste de
   2 ; `double[16]` (`mapping.transformation`) → liste de 16, ligne par ligne.
   Le serveur les passe tels quels (LuxCore lit des listes de flottants).
4. **Groupes lus** : `lux` **et** `lux_common` ; `lux_type` et `lux_optional`
   ne sont pas des propriétés. Nom de propriété = nom d'attribut avec `__` → `.`.

Écart : pas de `LuxTextureFresnelpreset` — sa propriété LuxCore s'appelle
`name`, mot réservé de Clarisse (cmagen refuse l'attribut). `metal2.preset`
couvre le besoin.

## 2026-12-02 — session layer — géométries v2 : `subdiv`, `shape`, `instances`

Mesuré dans cnode (`native/tests/luxcore_layer_geo_probe.py`, docs/luxcore-layer.md §10) :
`ModuleSceneObject::get_geometries` rend, pour un `SceneObjectScatterer`, une
entrée par instance (50 instances → 50 entrées, **1 seule géométrie de base**,
chacune avec sa matrice monde) et, pour un `SceneObjectCombiner`, ses membres.

1. **`mesh.subdiv`** (entier, optionnel) : niveau de subdivision Catmull-Clark
   (`raytrace_tessellation_level` de Clarisse quand `enable_subdivision_surface`).
   Le client envoie la **cage** (polygones triangulés en éventail, comme
   aujourd'hui) ; le serveur l'enveloppe dans une forme LuxCore `subdiv`
   (`maxlevel` = `subdiv`). NB : la cage triangulée se subdivise en triangles,
   pas en quads — si le serveur préfère les quads d'origine, demander un
   tableau `faces` (u32 nombre de sommets par polygone) en plus.
2. **`shape`** : `{id, arrays}` (+ `subdiv` optionnel), même charge que `mesh`,
   mais **ne crée aucun objet** : la géométrie seule, partagée par des instances.
3. **`instances`** : `{id, shape, material, arrays: [{name: "matrices", dtype:
   "f32", count: 16·N}]}` — N objets LuxCore partageant la forme `shape`,
   matrices ligne par ligne comme `matrix` (translation en 3/7/11). Remplace
   entièrement l'ensemble `id` précédent ; `delete id` le retire. Pas de
   `xform` : un déplacement renvoie `instances` (les matrices seules, sans
   géométrie). Côté serveur, `Scene.DuplicateObject` de pyluxcore est fait
   pour ça.
   Id d'un ensemble : `<chemin de l'arbre>|<chemin du prototype>` ; id d'une
   forme : `shape:<chemin du prototype>`.

## 2026-12-02 — session layer — v2.5 / v2.6 tels que le client les envoie

- **`camera`** : `kind` (`perspective` | `orthographic` | `spherical`),
  `fov_deg` (horizontal, perspective seulement, borné à ]0,1 ; 170]),
  `ortho_width` (= `size` de `CameraOrthographic`), et si la profondeur de
  champ est active : `fstop`, `focus_distance` (unités de scène, distance le
  long de l'axe de visée jusqu'au `focus_object` s'il y en a un),
  `lens_radius` = focale / (2 · f-stop) en unités de scène (focale de
  `focal_length` ; pour `CameraPerspective`, qui n'en a pas : film de 24 mm de
  haut au même champ vertical), `blades` (≥ 3, `CameraBokeh`). Panoramique →
  `spherical` (360 × 180) ; fisheye → perspective plafonnée à 170°, avec
  avertissement. Pas de `clip_*` ni de flou de bougé caméra en v2 client
  (Clarisse ne les porte pas sur la caméra).
- **`mesh.visibility` / `instances.visibility`** (objet, optionnel, absent =
  tout visible) : `{camera, reflections, refractions, gi, shadows}` booléens,
  depuis `unseen_by_camera/reflections/refractions/gi` et `cast_shadows` de
  l'objet Clarisse. LuxCore : `camerainvisible` pour `camera` ; le reste par
  matériau par objet (`visibility.indirect.*`, point 6 serveur ci-dessus).
- **`light.group`** (entier ≥ 1, stable pour la vie du layer) : un groupe de
  radiance par lumière, pour l'AOV `RADIANCE_GROUP <n>`. Le light linking
  proprement dit (objets éclairés par certaines lumières seulement) n'a pas
  d'équivalent LuxCore : non traduit.

## 2026-12-02 (soir) — session serveur — production ready

1. **`render final.write_exr`** (chemin, optionnel) : EXR linéaire multicanal
   écrit par le serveur à la fin (beauty `R G B A` half + une couche
   `<NOM>.<canal>` par AOV ; half pour la couleur, float pour
   DEPTH/POSITION/normales/ID/UV). Implémenté et vérifié.
2. **`--parent-pid <pid>`** (optionnel, ligne de commande du serveur) : le
   serveur s'arrête si ce processus disparaît. À passer par le client (PID de
   clarisse.exe/cnode.exe) : plus d'orphelin même si la socket reste ouverte.
3. **`hello_ok.gpu`** (bool) : `false` si aucun GPU utilisable ; une `error`
   claire suit, et tout `render` est refusé avec le même message.
4. **Codes de sortie du serveur** : 0 normal, 2 exception inattendue, 3 port
   indisponible (message sur stderr). Après `quit`, le client attend quelques
   secondes (un `Start()` LuxCore en cours ne s'interrompt pas, ~0,7 s en
   pratique) puis tue par handle.
5. **Connexion** : une connexion ne compte qu'à son 1er message complet ; si
   elle tombe avant, le serveur réécoute (course TCP de Windows observée).
6. **`light.camera_visible`** (envoyé par le client) : `area` → émetteur
   invisible à la caméra ; `env` → beauty prémultiplié par l'alpha (LuxCore
   n'a pas de visibilité caméra pour une lumière infinie).
7. **`area` en flux** : `gain = intensity × k_area / aire monde`, k_area = 1,0
   (mesure de la session layer : Clarisse émet un flux fixe).
8. **Caustiques** : demandées sans matériau spéculaire dans la scène →
   PhotonGI non lancé (`log info`). Plafond de photons 4 M.
9. **VRAM** : sous Windows (WDDM) la VRAM saturée ne produit pas d'erreur (le
   pilote pagine en mémoire système) ; le serveur envoie un `log warn` sous
   10 % libres (nvidia-smi) à chaque `render`.
10. **`prefill_cache.py`** : codes 0/1/2/4, `--log`, `--timeout` — prêt pour
    `install.py` (`python luxcore\server\prefill_cache.py --log <fichier>`).

## 2026-12-02 (nuit) — session serveur — géométries v2 : réponse

`shape`, `instances` et `subdiv` sont implémentés tels que proposés par la
session layer (banc `luxcore/tests/geo_check.py`, 9/9). Précisions à graver :
1. `instances` : `shape`, `material`, `visibility`, `object_id` absents →
   repris du message précédent de même id ; `xform` sur un ensemble → `error`.
2. `delete` d'une `shape` encore utilisée → `error`.
3. `subdiv` borné à 0–6 ; la cage triangulée suffit (forme arrondie vérifiée) ;
   `faces` (quads d'origine) seulement si la régularité de surface gêne.
4. **`visibility` : seul `camera` est traduit.** `reflections`, `refractions`,
   `gi`, `shadows` n'ont pas d'équivalent dans LuxCore 2.11 (mesuré : le
   reflet d'un objet ne change pas avec `visibility.indirect.*` du matériau).
   Le point 6 « par matériau par objet » est donc caduc ; le serveur avertit.
5. `light.group` (≥ 1) → `scene.lights.<n>.id` ; l'AOV `RADIANCE_GROUP` prend
   le même numéro.

## 2026-12-02 — session matériaux — `transparency` LuxCore est une opacité

Mesuré au banc pyluxcore (`native/tests/luxcore_materials_luxparse.py`) :
`transparency`, `transparency.front`, `transparency.back` valent **1 = opaque,
0 = invisible**. Les nodes `Lux*` ont désormais 1 par défaut. Conséquence pour
la traduction v2.4 côté layer : l'`opacity` d'un matériau natif se transmet
**sans inversion**. Et un `mix`/`twosided`/`glossycoating` dont une référence
est vide n'est pas rendable par LuxCore : le layer le signale (`log warn`) et
envoie un gris, comme pour un matériau inconnu.

## 2026-12-02 (nuit) — session serveur — installation : réglage `clarisse_add_luxcore.json`

Écrit par `install.py` (via `luxcore/install_luxcore.py`), lu par
`LayerLux` / `RendererLux` :

```
%APPDATA%\Isotropix\Clarisse\clarisse_add_luxcore.json
{
  "server_python": "C:\...\Python313\python.exe",   // Python >= 3.10 avec pyluxcore 2.11.2
  "server_script": "<dépôt>\luxcore\server\lux_server.py",
  "pyluxcore": "2.11.2",
  "kernel_cache": "%LOCALAPPDATA%\ClarisseAdd\luxcore_kernel_cache",
  "prefill_log": "%LOCALAPPDATA%\ClarisseAdd\prefill.log",
  "installed": "2026-12-02T23:10:00"
}
```

Règle proposée pour le client : si l'attribut `server_python` du layer est
vide ou vaut sa valeur par défaut du CID, prendre `server_python` de ce
fichier ; idem `server_script` (après `CLARISSE_LUX_SERVER_SCRIPT`, qui reste
prioritaire pour les bancs). Fichier absent ou illisible → valeur du CID
(comportement actuel). Le fichier n'est écrit que si pyluxcore est réellement
installé dans ce Python : sa présence garantit un serveur lançable.

## 2026-12-02 (nuit) — session layer — refonte AOV, matériaux, mattes, motion blur : ce que le client envoie

Tout est vérifié au faux serveur (banc `luxcore_layer_run.py --aov`, deux
classes) et, sauf le point 6, au vrai serveur. Détails : `docs/luxcore-layer.md` §14-§18.

1. **`render`** porte toujours `outputs` (liste, vide possible), `caustics_idle_s`
   et **`denoise`** (bool, attribut `denoise` du RendererLux). Demande au
   serveur : honorer `denoise = false` (aujourd'hui ignoré, le serveur débruite
   selon sa propre règle).
2. **`outputs`** : objets `{type}` / `{type, id}` comme au §8 de l'étude ; demandés
   en final et en batch toujours, en interactif seulement si l'attribut
   `aov_interactive` du layer est coché. Le client dimensionne la mémoire
   partagée pour l'ancienne ET la nouvelle table (le serveur rouvre le mapping
   à `hello` avec l'ancienne) et relit `n_aov` dans l'en-tête à chaque image.
   **`SAMPLECOUNT`** (AOV `lux_samplecount` de la table) n'est pas dans
   `AOV_CHANNELS` du serveur : le client ne le demande pas (avertissement).
   Demande : l'ajouter côté serveur, ou retirer `lux_samplecount` de la table.
3. **Groupes de lumières** : le client numérote `light.group` à partir de 1 ;
   `lux_light_group_0` (RADIANCE_GROUP 0) ne reçoit donc que l'émission des
   matériaux sans `emission.id`. Le Log liste « groupe de lumières N = <lumière> ».
4. **`mesh.object_id`** : un entier par objet Clarisse (à partir de 1, stable pour
   la vie du layer), partagé par ses sous-maillages (shading groups) ; aussi sur
   `instances`. Le Log liste « id d'objet LuxCore N = <objet> ».
5. **Matériaux réservés** : `lux:holdout` (`matte`, kd 0, `holdout.enable`
   true) pour les mattes à alpha 0 (trou) et `lux:matte_noir` (`matte`, kd 0)
   pour les mattes opaques (`matte_alpha` 1, défaut d'un objet Clarisse).
6. **`mesh.motion` / `xform.motion`** : clés `{time, matrix}` en secondes (temps
   Clarisse), N = `motion_blur_sample_count` (2 à 16), + `camera.shutter_open/close`.
   **Le vrai serveur meurt** (code 0xC0000409, rien dans son journal) dès qu'un
   `mesh` porte `motion` en rendu final ; l'obturateur caméra seul passe.
   Reproduction sans Clarisse : `native/tests/luxcore_layer_mb_repro.py`
   (note `lux-layer_vers_serveur_motionblur.md` dans le dossier de notes, session
   serveur prévenue).
7. **Pour la session renderer (`native/luxcore_renderer/`)** : les groupes `lux_*`
   déclarés dans `on_register_module` ne sont plus dans le registre au moment du
   rendu (mesuré avec `LayerLuxSimple`, sans AOV Editor) ; seul `cb_get_aovs` les
   redéclare. Le layer les déclare donc lui-même s'ils manquent, depuis la même
   table (`luxcore_aov_table.h`) : déclaration identique, l'ordre n'importe pas.
8. **Prises de banc** côté client (à ajouter au §1 avec `CLARISSE_LUX_SERVER_SCRIPT`) :
   `CLARISSE_LUX_CONFIG` (chemin de `clarisse_add_luxcore.json`) et
   `CLARISSE_LUX_SERVER_LOG` (journal du serveur, pour ne pas écraser celui
   d'une autre session : le chemin par défaut est commun à tous les serveurs).

## 2026-12-02 — session étude (méga-scènes) — op `group` pour l'imbrication

Mesures et détail : `docs/megascenes-luxcore.md` §7. La forme LuxCore `group`
(`scene.shapes.G.<i>.shape` / `.<i>.transformation`, un groupe peut contenir
un groupe) **fusionne** ses membres en un maillage (~45 o/triangle) mais
divise le nombre d'objets LuxCore : sur le cas imbriqué 100 × 100 × 1 000,
226 s / 33 Go (serveur actuel, aplati) → 1,5 s / 1,5 Go (prototype pyluxcore).

1. **Nouvel op `group`** `{id, members: [{shape: <id de forme ou de groupe>,
   count: n}, …], material?}` + tableau `matrices` (f32, 16 × Σn, convention
   des matrices du contrat ; matrice de chaque membre **relative au
   groupe**). Le serveur pose `scene.shapes.<g>.type = group`, `.<i>.shape`,
   `.<i>.transformation`, et garde la table id → forme comme pour `shape`.
2. **`instances.shape`** peut désigner un `group`.
3. `delete` d'un `group` encore utilisé → `error` ; un `group` modifié →
   reconstruction des `instances` qui l'utilisent (comme pour `shape`).
4. **Règle côté layer** : un arbre intérieur (scatterer d'un scatterer…)
   devient un `group` si (instances × triangles du prototype) reste sous un
   budget (proposé : 10 M triangles, ~0,5 Go) ; sinon il est aplati comme
   aujourd'hui. Un groupe = un matériau, un id d'objet, une visibilité.

## 2026-12-02 (nuit, suite) — session layer — revue L-*, suites

1. **`mesh.motion`** (point 6 ci-dessus) : corrigé côté serveur ; la
   reproduction `native/tests/luxcore_layer_mb_repro.py` passe en entier et
   l'image floue du vrai serveur est correcte. Rien à changer au contrat.
2. **Groupes de lumières (revue L-19)** : `light.group` reste ≥ 1 ; c'est la
   correspondance AOV qui change : `lux_light_group_k` (table 0..7) = sortie
   `RADIANCE_GROUP` d'id **k+1** = (k+1)-e lumière. Le point 3 de l'entrée
   précédente (« groupe 0 vide ») est caduc.
3. **Interpréteur (revue L-4)** : la règle de l'entrée « installation » est
   durcie : quand `clarisse_add_luxcore.json` existe, son `server_python` fait
   foi ; un attribut de scène différent n'est accepté que s'il désigne un
   `python*.exe` listé dans `allowed_python` (nouvelle clé optionnelle du json,
   liste de chemins, à écrire par l'installeur si besoin) ou sous la variable de
   banc `CLARISSE_LUX_ALLOW_SCENE_PYTHON=1` ; sinon refusé (Log).
4. **Batch en échec (revue L-5)** : le layer rend « pas d'image » + `ERREUR`
   au Log ; Clarisse écrit alors un EXR noir transparent et cnode sort en 0.
   Pour une ferme : chercher `ERREUR [LayerLux]` dans le journal du job.
5. **Toujours ouverts** : L-7 (identifiant de requête dans `render`/`status`
   pour ne jamais écrire l'image d'avant), L-8 (file d'envoi bornée), L-15
   (port choisi par le serveur et publié dans le mapping) — tous trois
   demandent le serveur.

## 2026-12-02 (soir) — session serveur — méga-scènes : ce que fait le serveur

1. **`group`** implémenté tel que proposé ci-dessus. Précision à graver :
   matrices des membres **relatives au groupe, en repère Clarisse** (le
   serveur ne les passe pas en Z haut : seule la matrice de l'objet qui porte
   le groupe l'est). Cycle → `error` ; `delete` d'une forme ou d'un groupe
   utilisé par un ensemble OU un autre groupe → `error` ; redéfinition →
   groupes dépendants refusionnés en cascade et ensembles reconstruits.
2. **`instances` par blocs** : aucun changement de protocole. Le client
   envoie toujours toutes les matrices ; le serveur ne touche qu'aux instances
   changées.
3. **Garde-fou RAM** : nouvelle `error` « scène trop grande pour LuxCore :
   … » sur `instances`, `mesh`, `shape` ou `group`. Le client l'affiche comme
   les autres ; rien n'est construit.
4. `opencl.outofcore.enable = 0` toujours.
