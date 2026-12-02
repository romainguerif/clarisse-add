# Serveur LuxCore du pont Clarisse ⇄ LuxCore

Date : 2026-12-02. Contrat : `docs/contrat-pont-luxcore.md` v1 (écarts plus bas
et dans `docs/contract-changes.md`). Sonde d'origine : `docs/luxcore-sonde.md`.

| Fichier | Rôle |
|---|---|
| `luxcore/server/lux_server.py` | le serveur (Python 3.13 + pyluxcore 2.11.2 + numpy) |
| `luxcore/tests/fake_client.py` | faux client = Clarisse : banc de bout en bout et référence pour `LayerLux` |
| `luxcore/tests/lights_check.py` | banc court des 5 types de lumière, `delete`, matériau absent/inconnu |
| `luxcore/tests/camera_check.py` | banc de cadrage (fov horizontal, paysage et portrait) et changement de résolution par `hello` |
| `luxcore/tests/camera_v2_check.py` | caméras v2.5 : ortho, décalage de film, sphérique, profondeur de champ, flou de bougé, clipping |
| `luxcore/tests/robustness_check.py` | robustesse : messages malformés, client/parent disparus, port pris, sans GPU, sans lumière, VRAM saturée, arrêt, prefill |
| `luxcore/tests/load_check.py` | charge : 1,38 M triangles, 3 textures 4K, temps et mémoire |
| `luxcore/tests/v2_check.py` | contrat v2 : textures et matériaux référencés, `mix`, visibilité caméra, groupes de radiance, rendu final + AOV, changement de résolution |
| `luxcore/server/prefill_cache.py` | pré-remplit le cache des noyaux (3 configurations du serveur) ; à brancher dans `install.py` |
| `luxcore/tests/out/` | PNG, `mesures.json`, journaux `server.log` / `server_lights.log` du dernier passage |

Lancer les bancs (le faux client lance et arrête son serveur tout seul) :

```
C:\Users\Anon\AppData\Local\Programs\Python\Python313\python.exe luxcore\tests\fake_client.py     # ~50 s, code 0 = tout passe
C:\Users\Anon\AppData\Local\Programs\Python\Python313\python.exe luxcore\tests\lights_check.py    # ~15 s
```

## Comment c'est construit

**Un seul thread Python.** LuxCore rend dans ses propres threads ; la boucle
principale fait `select` sur le socket (20 ms), traite tous les messages
arrivés, puis le ménage : bascule caustiques, publication d'image (≤ 1 / 100 ms,
seulement si `spp` a changé), `status` (≤ 4 / s, seulement s'il a changé),
renvoi des erreurs LuxCore en `log`. Pas de verrou, pas de file.

**Réseau.** Le serveur écoute `127.0.0.1:--port`, accepte **une** connexion
(sortie après 60 s sans connexion, `--accept-timeout`), et s'arrête quand elle
se ferme ou sur `quit`. Il sort par `os._exit` : laisser Python se finaliser
pendant que des threads LuxCore appellent le gestionnaire de journal donnait
`Fatal Python error: PyThreadState_Get`.

**Scène.** Une `pyluxcore.Scene` vit toute la durée du serveur ; les sessions
(`RenderConfig` + `RenderSession`) se recréent par-dessus. Tables : id client →
nom LuxCore (assaini : `c_<alnum>_<sha1[:8]>`), id → nature (objet, lumière,
area, matériau, texture), objet → matériau demandé.
- `mesh` : `DefineMesh` sous un nom versionné (`<id>_m<n>`), objet
  re-`Parse`, `RemoveUnusedMeshes` : remplacer un maillage ne laisse rien derrière.
- `xform` : `UpdateObjectTransformation` (objets et `area`). Refusé sur les
  autres lumières (renvoyer `light`).
- `material`/`texture` : préfixe `scene.materials.<id>.` / `scene.textures.<id>.` ;
  une valeur chaîne égale à un id client de texture/matériau est traduite.
  Un objet qui attendait un matériau pas encore défini le reçoit à sa définition.
- Matériau `null` → gris mat par défaut ; matériau inconnu → gris + `log warn`.
- Éditions hors `begin`/`end` acceptées (encadrées par le serveur).

**Repère.** Matrice reçue = lignes de `get_item(i, j)`, translation en 3/7/11
(convention Clarisse vérifiée dans le SDK : `set_translation` écrit `(i, 3)`,
`multiply` fait p' = M·p). Le serveur fait `L = C·M` avec
C : (x, y, z) → (x, −z, y) (Y haut → Z haut) et envoie `Lᵀ` aplati (format
colonne de LuxCore). Si la translation arrive en ligne 4 (le client aurait
envoyé `get_data()` brut), il transpose et le dit une fois en `log warn`.
Caméra : origine, cible = origine − Z local, haut = +Y local, passés en
`lookat`. LuxCore applique `fieldofview` au **plus grand côté** : en paysage le
`fov_deg` horizontal passe tel quel, en portrait il devient `2·atan(tan(h/2)·H/W)`.
Vérifié par `luxcore/tests/camera_check.py` (carré à 80 % de la largeur en
320×180 et 180×320) ; une 1re version visait le petit côté (image zoomée ×1,77,
trouvé par la session layer contre un rendu Clarisse).

**Lumières** (vérifiées par `lights_check.py`, images `out/lumiere_*.png`) :
`point` (position), `spot` (position, cible = −Z local, `coneangle = cone_deg`,
c'est un **demi-angle** : 20° donnent un disque de ~1,5 m de rayon à 4 m),
`distant` (`direction` = −Z local = sens de propagation), `area` (maillage +
matériau `matte` noir émissif `emission = color`, `emission.gain = intensity`,
émet du côté de la normale géométrique), `env` (`infinite` + `file` +
matrice si `file`, sinon `constantinfinite`). Partout `gain = intensity` ×3,
`color` tel quel, aucune conversion d'unité.

**Mémoire partagée.** `mmap.mmap(-1, 64 + 2·W·H·16, tagname=<shm>)`. Si
l'en-tête `LUXSHM01` manque, le serveur l'écrit et le signale. Publication :
`GetOutputFloat(RGBA_IMAGEPIPELINE, index)` dans un tampon numpy, retournement
vertical (LuxCore donne la ligne du bas en premier), copie dans le tampon
`1 − front`, puis `spp`/`flags`, puis `front`, puis `frame` en dernier.

**Pipelines d'image.** `0` = `TONEMAP_LINEAR` échelle 1 (identité : linéaire,
non tonemappé), `1` = `OPTIX_DENOISER` + identité. L'image publiée est la 1
sous 64 spp, la 0 au-delà ; `flags` bit 0 le dit, bit 1 = session PhotonGI.

**Politique de rendu.**

| Situation | Moteur | Pourquoi |
|---|---|---|
| `interactive`, pendant les éditions | **RTPATHOCL** (aperçu /4 pendant 8 passes après chaque édition) | image propre dès la 1re passe, repart ~40 ms après `EndSceneEdit` |
| `interactive, caustics=true`, au repos | PATHOCL + PhotonGI caustiques (réglages de la sonde) | RTPATHOCL désactive PhotonGI |
| `final` | PATHOCL (+ PhotonGI si `caustics`), `batch.haltspp = halt_spp` | |

- Repos = rien reçu depuis `caustics_idle_s` (défaut 1,0 s, champ optionnel de
  `render`), compté à partir de la **plus tardive** de : dernière édition,
  1re image publiée de la session interactive. Sans ça la bascule partait avant
  que l'image interactive ait été vue.
- Une édition pendant une session PhotonGI interactive : la session est arrêtée
  à `begin`, les éditions vont dans la scène, `end` relance une session RTPATHOCL.
- Débruitage OptiX sous 64 spp **sauf** : 1re image de chaque session (l'init
  du débruiteur coûte 0,5–1,3 s : on montre d'abord l'image brute) et aperçu
  RTPATHOCL (spp ≤ 8 : un pixel échantillonné par bloc 4×4 ; débruité, ça
  donnait des valeurs ~1e9 et 93 % d'alpha nul — trouvé par la session layer).
- PATHOCL ne publie rien sous 4 spp : le 1er film rapatrié n'a qu'une partie des
  pixels (82 % d'alpha nul mesuré). L'image précédente reste à l'écran.
- `opencl.devices.select` = devices CUDA seuls, `cuda.optix.devices.select` =
  `"1"` × nombre de devices CUDA (**index parmi les devices CUDA**, pas parmi
  tous : `"01"` désactivait OptiX, et sans OptiX `EndSceneEdit` d'une
  transformation plantait : `CUDA_ERROR_NOT_FOUND named symbol not found`),
  `opencl.native.threads.count = 0`.
- Reprise : si `EndSceneEdit` lève, la session est jetée et recréée ; 10 erreurs
  de suite dans la boucle → nouvelle session ; les 3 premières partent en `log`.

**Cache des noyaux GPU.** LuxCore n'a pas de propriété pour ce dossier : il
prend `<temp>\luxcorerender.org\` (temp = `TMP`, puis `TEMP`). Le serveur pose
`TMP`/`TEMP` **de son propre processus** sur
`%LOCALAPPDATA%\ClarisseAdd\luxcore_kernel_cache` avant d'importer pyluxcore,
puis y recopie les fichiers qui manquent depuis l'ancien cache
(`<TMP d'origine>\luxcorerender.org`, quelques Mo). Vérifié dans le journal :
`Cache directory: ...\ClarisseAdd\luxcore_kernel_cache\...`, `Program cached`.
Le cache OptiX reste dans `%LOCALAPPDATA%\NVIDIA\OptixCache`.
**RTPATHOCL a ses propres noyaux** : 1re compilation = 5 min 14 s (faite une
fois sur cette machine le 2026-12-02, maintenant en cache). Un installateur
devrait les pré-remplir (`pyluxcore.KernelCacheFill`) pour PATHOCL, PATHOCL
PhotonGI et RTPATHOCL. Si les noyaux manquent, le serveur envoie un `log warn`
avant `Start()` (qui bloque alors ~5 min).

**Options.** `--log <fichier>` (sinon stderr), `--lux-log` (recopie tout le
journal LuxCore, verbeux), `--accept-timeout`. Variables d'essai :
`LUX_SERVER_INTERACTIVE_ENGINE` (défaut `RTPATHOCL`), `LUX_SERVER_TASK_COUNT`
(PATHOCL, défaut W×H), `LUX_SERVER_FILM_OPENCL` (non posée par défaut ; `0`
désactive le pipeline d'image GPU — essayé : le débruiteur OptiX ne s'applique
plus, et la cadence PhotonGI cale quand même).

## Mesures (RTX 3090, 640×360, scène sol + sphère de verre + point)

Machine chargée pendant les mesures : **CPU à ~80 %** (une vingtaine de
serveurs MCP/Gaffer d'autres sessions). Les phases CPU de PhotonGI en pâtissent
(voir plus bas). Chiffres de 4 passages complets du faux client.

| | Mesure |
|---|---|
| lancement du processus → `hello_ok` | 1,3–2,3 s, une fois 5 s (import pyluxcore, `Init`, devices) |
| `render` → 1re image | 1,4–1,9 s (1re session du processus 0,9–1,4 s + 1re publication) |
| `EndSceneEdit` (xform) | 15–130 ms |
| **`xform` → 1re image après l'édition** | **43–460 ms, typiquement 100–250 ms** (RTPATHOCL seul : 1re passe 40 ms après `EndSceneEdit`, sonde `rtprobe`) |
| spp 0,4 s après un `xform` | 7–23 |
| démarrage session PhotonGI | **4,1–7,4 s** (sonde : 1,7 s). Phases CPU 3 à 5× plus lentes que dans la sonde : rayon 1,8 s (0,37), visibilité 2,1 s (0,68), photons 1,8 s (0,42) |
| dernière édition → 1re image caustique publiée | 5,8–14,8 s |
| édition pendant les caustiques → 1re image interactive | 1,7–2,8 s (arrêt PhotonGI 0,15–1 s + démarrage RTPATHOCL 0,34–0,6 s + init débruiteur) |
| débit PhotonGI | 0,45–1,2 M échantillons/s (sonde : 1,3 M) |
| coût d'une publication (lecture film + débruitage + copie) | 10–20 ms en régime, 0,5–1,3 s la 1re fois avec débruiteur dans une session |

## Limites et pistes

- **Cadence d'image PhotonGI irrégulière** : PATHOCL ne rapatrie le film du GPU
  que quand le transfert coûte < 1 % du temps noyau. Observé : des images
  toutes les 0,2 s, puis rien pendant 5 à 10 s. Le `spp` des `status` suit les
  mêmes à-coups. Pas de réglage trouvé ; `film.opencl.enable = 0` ne règle rien.
  Piste : source `PathOCLOpenCLRenderThread` (règle du 1 %).
- Démarrage PhotonGI lent sur machine chargée (CPU) ; une édition dans les ~5 s
  de ce démarrage attend la fin (thread unique). Piste : démarrer la session
  PhotonGI dans un thread et ne la substituer qu'une fois prête.
- Revenir des caustiques coûte ~2 s (arrêt + nouvelle session + init du
  débruiteur). Piste : garder la session RTPATHOCL en pause au lieu de l'arrêter.
- Aperçu RTPATHOCL brut (bruité) pendant ~8 passes après chaque édition, puis
  débruité.
- `final` testé par `v2_check.py` (halt_spp, halt_time, AOV, état `done`).
  Changement de résolution par `hello` + nouveau `shm` : testé par `camera_check.py`.
- `cone_deg` du spot = demi-angle LuxCore ; si Clarisse donne un angle total,
  le client doit le diviser par 2 (demande dans `contract-changes.md`).
- Calibrage des lumières : facteurs par type dans le serveur (contrat v2.1), voir la section v2.
- Textures/matériaux : passe-plat de propriétés LuxCore + références `{"tex"}` / `{"mat"}` (section v2).
- Instances, fur, flou de mouvement : hors v1.

## Contrat v2 côté serveur (2026-12-02)

Bancs : `v2_check.py` (20 contrôles), `camera_v2_check.py` (9), `camera_check.py`
(3), plus `fake_client.py` et `lights_check.py` (non-régression). Images
`out/v2_*.png`, `out/cam2_*.png`, chiffres `out/v2_mesures.json`.

**Références de matériaux et de textures (v2.2).** Dans `props`, une valeur
`{"tex": id}` devient le nom LuxCore de la texture `id`, `{"mat": id}` celui
du matériau `id` (pour `mix`, `twosided` : `material1`, `material2`,
`frontmaterial`…). La cible doit avoir été envoyée avant ; sinon la propriété
est ignorée (LuxCore prend sa valeur par défaut) et un `log warn` nomme la
référence manquante. Vérifié : damier `checkerboard2d` sur le sol (UV), `mix`
rouge/bleu à 0,5 → albédo (0,40 ; 0,03 ; 0,40).

**Visibilité et identifiants d'objet (v2.7).** `mesh.camera_visible = false` →
`scene.objects.<n>.camerainvisible = 1` : l'objet disparaît de l'image et des
AOV d'identité, **ses ombres restent** (vu sur `v2_final_beauty.png`).
`shadow_visible = false` : LuxCore 2.11 n'a pas de réglage par objet → ignoré
avec un `log warn` (une fois). Champ optionnel `mesh.object_id` (entier) →
`scene.objects.<n>.id`, utilisé par `OBJECT_ID` et `OBJECT_ID_MASK`.

**Groupes de radiance (v2.6).** `light.group` (entier) → `scene.lights.<n>.id`
(ou `emission.id` du matériau émissif pour `area`). Vérifié : lumière rouge en
groupe 0, bleue en groupe 1 → `RADIANCE_GROUP_0` rouge (R/B ≈ 11),
`RADIANCE_GROUP_1` bleu (B/R ≈ 10).

**Caméras (v2.5).** `kind` : `perspective`, `orthographic`, `spherical`
(→ `environment` de LuxCore, équirectangulaire) ; autre (`cylindrical`) →
perspective + `log warn`. `ortho_width` = largeur vue en unités monde.
`screen_window` : 2 valeurs = décalage de film en fraction de la largeur /
hauteur (`[0.25, 0]` fait glisser l'image de 25 % vers la gauche), 4 valeurs =
fenêtre LuxCore brute. Profondeur de champ : `lens_radius` (unités scène) ou, à
défaut, tiré de `fstop` avec une focale équivalente 36 mm de large en mètres ;
`focus_distance` → `focaldistance` ; `blades` → `bokeh.blades` (non vérifié à
l'image). Obturateur : `shutter_open`/`shutter_close` ; avec `matrix_close`,
deux clés `scene.camera.motion.N` portant la matrice **caméra → monde non
inversée** (l'inverse donne une image noire : vérifié). `clip_near`/`clip_far`
(et `near`/`far` de la v1). Le dernier message `camera` est rejoué au
changement de résolution (fov et fenêtre dépendent de W/H).

**Rendu final (v2.7).** `render mode=final` exige `halt_spp` et/ou
`halt_time` (sinon `error`) ; moteur PATHOCL (+ PhotonGI si `caustics`),
`batch.haltspp` / `batch.halttime`. À l'arrêt : publication forcée (beauty
débruité si < 64 spp, même la 1re image ; AOV), puis `status state=done`. La
session reste ouverte (le client lit) ; un nouveau `render` repart. Mesures
(400×224, scène v2) : `halt_spp 64` → `done` en 0,9–2,2 s (s'arrête à 83–504
spp : PATHOCL dépasse le seuil d'une passe de transfert) ; `halt_time 2` →
`done` en 2,3 s, session comprise.

**AOV dans la mémoire partagée (v2.7).** Disposition retenue (à confirmer
par le maître, voir `contract-changes.md`) :

```
offset 40  uint32 n_aov
offset 64  n_aov entrées de 48 octets : char nom[32] ; uint32 canaux ; uint32 réservé ; uint64 offset
data0 = 64 si n_aov = 0, sinon arrondi au multiple de 64 de (64 + 48·n_aov)
data0      tampon beauty 0, puis tampon beauty 1 (RGBA f32, comme en v1)
puis       chaque AOV en simple tampon f32 × canaux, ligne du haut d'abord, à son offset
```

Le **client** dimensionne le mapping (`data0 + 2·W·H·16 + Σ W·H·canaux·4`) ;
le serveur écrit `n_aov` et la table au `render` qui porte `outputs` (et à
chaque `hello`), et renvoie `error` « required_bytes=… » si le mapping est trop
petit. Les AOV sont écrits avant le beauty à chaque publication (le `frame`
incrémenté en dernier couvre tout) : en final à la fin, en interactif à chaque
image si des `outputs` ont été demandés. Nom dans la table : `NOM` ou
`NOM_<id>` (`OBJECT_ID_MASK_3`, `RADIANCE_GROUP_1`).

| Sortie | Canaux | Remarque |
|---|---|---|
| `RGBA` | 4 | radiance brute |
| `ALPHA`, `DEPTH`, `DIRECT_SHADOW_MASK`, `INDIRECT_SHADOW_MASK` | 1 | `DEPTH` = distance caméra ; ciel très grand |
| `OBJECT_ID`, `MATERIAL_ID` | 1 | entiers convertis en f32 ; fond = 4294967295 (≈ 4,29e9 en f32) |
| `OBJECT_ID_MASK`, `MATERIAL_ID_MASK` (+ `id`) | 1 | **PATHOCL n'en accepte qu'un par type** : au-delà, tous ceux du type sont calculés au serveur depuis l'ID (masque net, sans anticrénelage) |
| `RADIANCE_GROUP` (+ `id` = groupe) | 3 | |
| `POSITION`, `SHADING_NORMAL`, `GEOMETRY_NORMAL`, `AVG_SHADING_NORMAL` | 3 | **reconvertis en repère Clarisse (Y haut)** ; vérifié : normale du sol (0, 1, 0), position du sol y = 0 |
| `ALBEDO`, `DIRECT_*`, `INDIRECT_*`, `EMISSION`, `CAUSTIC`, `IRRADIANCE` | 3 | `CAUSTIC` n'a de contenu qu'avec PhotonGI |
| `UV` | 2 | |

Pièges rencontrés : `OBJECT_ID` déclaré avec un nom de fichier `.exr` →
« Object ID image can be saved only in non HDR formats » (le serveur donne
`.png` aux sorties entières) ; deux `OBJECT_ID_MASK` → « PathOCL supports only
1 OBJECT_ID_MASK ».

**Changement de résolution.** `hello` avec nouvelles dimensions et nouveau
`shm` : arrêt de la session, ouverture du nouveau mapping, caméra rejouée,
redémarrage. Mesure : 1re image à la nouvelle taille en 0,7 s ; cadrage
conservé (`v2_interactif_320x180.png` / `_400x224.png`).

**Lumière `area`.** Contrat v2.1 : émission vers −Z local. Pour un maillage
plan dans XY local, le serveur oriente lui-même les triangles (normale −Z) ;
un maillage non plan est pris tel quel (émet du côté de sa normale géométrique).

**Pré-remplissage du cache** (`prefill_cache.py`). Démarre une session 64×36
pour chacune des trois configurations du serveur (mêmes propriétés que
`config_props`) jusqu'à la 1re passe, puis vérifie `HasCachedKernels()`.
`--cache-dir` / `--no-seed` pour tester à froid, `--full` ajoute
`pyluxcore.KernelCacheFill()` (toutes combinaisons, non mesuré). À chaud :
0,5 + 0,7 + 1,8 s.

**Calibrage des lumières (v2.1).** `gain LuxCore = intensity reçue × facteur
du type`, facteurs lus au démarrage dans `luxcore/server/light_calibration.json`
(tracés dans le journal : « calibrage lumieres »). Valeurs = mesures de la
session layer contre le moteur de Clarisse (`docs/luxcore-layer.md` §7) :
point 3,12 (≈ π), spot 0,87, distant 10,45, area 1,0, env 1,0. Le client envoie
`intensity × 2^exposure` sans facteur. Vérifié côté serveur : le journal montre
les facteurs chargés, `lights_check.py` voit le sol ×3,1 (point, à cadrage
égal) et ×10,4 (distant). La confirmation contre Clarisse revient au banc
`--real` de la session layer.

**Couverture des pixels en PATHOCL.** Avec PhotonGI (passes lentes), la 1re
image publiée (≈ 10 spp, au-delà du seuil de 4) avait une ligne sur deux sans
aucun échantillon (67 % d'alpha nul, motif de lignes). Le serveur déclare
maintenant une sortie `SAMPLECOUNT` sur les sessions PATHOCL et ne publie
qu'une fois que tous les pixels ont au moins un échantillon (vérifié une fois
par session). Coût : la 1re image caustique arrive ~11 s après la dernière
édition sur cette machine chargée (au lieu de ~3 s, mais c'était une image à
moitié vide) ; elle sort autour de 36 spp.

**Pré-remplissage mesuré à froid** (`--cache-dir` vide, `--no-seed`) :
RTPATHOCL 18,9 s, PATHOCL 15,4 s, PATHOCL + PhotonGI 1,7 s (noyaux partagés
avec PATHOCL) ; les trois en cache à la fin. Les caches NVIDIA du pilote
(OptiX, ComputeCache) étaient chauds : sur une machine neuve, compter les
~5 min par famille mesurées par la sonde.

État des bancs au 2026-12-02 (fin d'après-midi) : `fake_client` 28/28,
`lights_check` 7/7, `camera_check` 3/3, `camera_v2_check` 9/9, `v2_check`
20/20.

**Ajouts compatibles avec `docs/clarisse-render-aov.md` §8** (acceptés en plus
de la forme v2, rien retiré ; le maître tranche) :
- `outputs` : objets `{"type": …, "id": …}` comme `{"name": …}` ;
- `stop` pendant un `final` : publication de ce qui est rendu puis `done`
  (mesuré : `done` 0,3 s après `stop`) ;
- caméra `kind: environment` (= `spherical`) et `environment_deg`
  (`environment.degrees`) ; `motion: [{time, matrix}, …]` en plus de
  `matrix_close` (N clés) ;
- `mesh.camera_invisible` (alias inverse de `camera_visible`) ;
- **flou de bougé d'objet** : `motion: [{time, matrix}, …]` sur `mesh` ou
  `xform` → `scene.objects.<n>.motion.N.{time,transformation}` ; les temps
  sont ceux de l'obturateur de la caméra. Un `xform` avec `motion` redéfinit
  l'objet (même forme, même matériau, `id` et visibilité reposés). Vérifié :
  sphère de x = −1 à −0,3 pendant l'obturateur → masque `OBJECT_ID_MASK`
  étiré (109 × 66 px, 73 % de pixels partiels), beauty étalé.

**`DEPTH` = distance le long du rayon**, pas profondeur Z : comparé à
`POSITION` et à la caméra, écart médian 0,02 % pour la distance contre 5,5 %
pour la profondeur Z. Le layer doit convertir (`z = d·cos θ`) s'il remplit le
canal `depth` de Clarisse.

Bancs à jour : `fake_client` 28/28, `lights_check` 7/7, `camera_check` 3/3,
`camera_v2_check` 10/10, `v2_check` 23/23.

## Barre « production ready » (2026-12-02, soir)

Bancs : `robustness_check.py` (cas 1 à 11), `load_check.py` (charge), et tous
les précédents. Résultats chiffrés : `out/robustesse.json`, `out/load_mesures.json`.

### Robustesse : ce que le serveur garantit

| Situation | Comportement vérifié |
|---|---|
| JSON invalide, entête sans `op`, `op` inconnu, champ manquant, `count` faux, indice de triangle hors limites, matrice NaN ou de mauvaise taille, maillage vide, `material` non chaîne, `render final` sans arrêt, sortie inconnue | une `error` claire par message (`failed_op`), la connexion continue, le rendu marche ensuite (12 cas sur une même connexion) |
| Points NaN/infinis | remplacés par 0 + `log warn`, rendu normal ; normales NaN ignorées ; UV NaN → 0 |
| Trame aux longueurs absurdes (entête > 16 Mo, charge > 3 Go) | `error` puis fermeture : le flux n'est plus resynchronisable ; serveur terminé (code 0) en 0,02 s |
| Client qui disparaît (RST, en plein rendu) | serveur terminé en 0,13 s |
| Processus parent tué, socket encore ouverte | `--parent-pid <pid du client>` : serveur terminé en ~1 s (contrôle chaque seconde) |
| Connexion perdue avant le 1er message | le serveur retourne écouter (course réelle sous Windows : une tentative refusée est rejouée par la pile TCP et arrive après l'abandon du client ; vue et rattrapée par les bancs) |
| Port déjà pris | code de sortie **3**, « ERREUR : port … indisponible » sur stderr et au journal |
| Personne ne se connecte | sortie (code 0) après `--accept-timeout` |
| Pas de GPU | `hello_ok.gpu = false` + `error` « aucun GPU NVIDIA (CUDA) ni OpenCL utilisable … » ; tout `render` refusé avec ce message ; `quit` propre (simulé par `LUX_SERVER_FAKE_NO_GPU=1`) |
| Scène sans lumière | `error` « scène sans lumière : ajouter au moins une lumière… », puis rendu dès qu'une lumière arrive |
| VRAM saturée | testé en occupant 24 Go par `cuMemAlloc` (40 Mo libres vus par CUDA) : **pas d'erreur, pas de plantage, le rendu continue**. Windows (WDDM) virtualise la VRAM et le pilote déplace les blocs en mémoire système (nvidia-smi voyait encore 12,9 Go libres). Le serveur lit nvidia-smi à chaque `render` et envoie un `log warn` « VRAM presque pleine… » sous 10 % libres. Les vraies erreurs d'allocation CUDA, si elles arrivent, sont traduites en « mémoire GPU (VRAM) saturée — <nvidia-smi> » |
| Erreur LuxCore au démarrage, à l'édition ou dans la boucle | message clair (`friendly_error`), session recréée si l'édition l'a cassée, 3 messages au plus pour une erreur répétée |
| `quit` pendant un final PhotonGI | arrêt en 0,21 s |
| Ctrl+C / Ctrl+Break | sortie par le chemin normal (session arrêtée, mapping fermé) |

**Arrêt propre** : tous les chemins (quit, fin de connexion, parent mort, flux
illisible, interruption, exception) passent par `stop_session`, fermeture du
mapping et de la socket, puis `os._exit(code)` (codes : 0 normal, 2 exception
inattendue, 3 port pris). **Limite** : un `Start()` LuxCore en cours ne
s'interrompt pas. Le pire cas mesuré est 14,6 s, avant le correctif PhotonGI
ci-dessous ; ~0,7 s maintenant. Le client doit donc attendre quelques secondes
après `quit`, puis tuer son serveur par handle.

**PhotonGI inutile non lancé.** Sans matériau spéculaire (`glass`,
`archglass`, `roughglass`, `mirror`, `metal2`, `glossy2`, `glossycoating`,
`disney`), PhotonGI trace des photons jusqu'au plafond sans en garder un :
14,6 s de démarrage mesurés sur 2 objets mats. Le serveur ne lance plus
PhotonGI dans ce cas (un `log info` le dit), et le plafond passe de 20 M à 4 M
de photons (la sonde n'en traçait que 0,7 M pour sa caustique).

### Tenue en charge (`load_check.py`, 640×360, RTX 3090, CPU chargé par d'autres sessions)

Scène : **1 376 386 triangles** (un objet de 1 000 000, trois de 120 000, sol,
verre), normales et UV, 39 Mo de géométrie ; **3 textures 4096×4096**
(imagemap PNG) ; 5 matériaux (matte, disney, glossy2 texturés, glass).

| Mesure | Valeur |
|---|---|
| envoi de la scène par le client (TCP local) | 1,3 s, dont l'objet de 1 M : 0,04 s côté client |
| traitement serveur d'une texture 4K | 0,40 s chacune |
| `render` → 1re image | 1,2 s (session 0,7 s) |
| **début d'envoi → 1re image** | **2,5 s** |
| spp interactifs à 3 s | 190–240 |
| `xform` → 1re image | **150–170 ms**, même sur l'objet de 1 M (`EndSceneEdit` 0,11–0,13 s) |
| rendu final 15 s + DEPTH/ALBEDO/OBJECT_ID + EXR | 15,7 s au total, 1 390–1 900 spp, EXR 2,1 Mo |
| RAM du serveur | 104 Mo après `hello` ; **~1,04 Go** de working set en rendu (pointe 1,05 Go), 3,4–3,6 Go de mémoire privée engagée |
| VRAM | **+1,5 Go** (nvidia-smi, delta) |
| `quit` | 0,22 s |

Accélération apportée par ce travail : les maillages passent par
`Scene.DefineMeshExt` (tableaux numpy) au lieu de `DefineMesh` (listes),
qui coûtait 1,7 s de conversion pour 2 M de triangles.

Limites : instances et fur toujours hors protocole (un objet = un maillage
complet) ; la mémoire privée engagée (3,4 Go) est surtout de la réservation
LuxCore/CUDA, le working set réel reste ~1 Go.

### `write_exr` (rendu final sans Clarisse)

`render {mode: final, …, write_exr: "<chemin>.exr"}` : à la fin (ou sur
`stop`), le serveur écrit un EXR linéaire multicanal (zip) : `R G B A` (half)
pour le beauty, puis une couche par AOV `<NOM>.<canal>`. La couleur est en
half (`ALBEDO`, `DIRECT_*`, `RADIANCE_GROUP_n`, masques…). Sont en float :
`DEPTH.Z`, `POSITION.XYZ`, `*_NORMAL.XYZ`, `OBJECT_ID.Y`, `MATERIAL_ID.Y` et
`UV.UV`. L'écriture passe par un fichier `.part` renommé à la fin, pour ne
jamais laisser d'EXR à moitié écrit. Vérifié par `v2_check.py` : 28 couches,
types relus, beauty identique à la mémoire partagée.

### `prefill_cache.py` pour l'installeur

Aucune interaction ; `--log`, `--timeout` (défaut 900 s par configuration,
chien de garde). Codes de sortie : **0** noyaux en cache, **1** il en manque,
**2** pas de GPU ou LuxCore inutilisable, **4** délai dépassé. Vérifié par
le cas 11 du banc de robustesse.

### Lecture des AOV par le client (accord avec la session layer)

Le beauty garde son double tampon ; les AOV sont en **simple tampon**. Le
client ne les lit qu'à `status.state = done` (final) ou, en interactif, juste
après avoir vu `frame` changer et avant la publication suivante. Pour ne
jamais lire un AOV à moitié écrit en interactif, préférer la lecture sur `done`.

### Lumières : derniers changements (calibrage avec la session layer)

- `area` : Clarisse émet un **flux fixe** (même éclairage pour 4 m² et 16 m²,
  mesuré par la session layer). Le serveur divise donc l'émission LuxCore
  (une radiance) par l'aire monde du maillage reçu (échelle de la matrice
  comprise) : `gain = intensity × k_area / A`, `k_area = 1,0`. Partant de la
  mesure « LuxCore/Clarisse = A » sans division, on attend ~1,0 ; la session
  layer confirme avec son banc `--real`.
- `light.camera_visible = false` : `area` → objet émetteur en
  `camerainvisible`. `env` → LuxCore n'a pas de visibilité caméra pour une
  lumière infinie : le beauty publié est **prémultiplié par l'alpha** (fond
  noir, alpha 0), comme le « film transparent » de BlendLuxCore. Limite : les
  bords d'objets et le verre devant le fond sont multipliés par leur alpha.

## Géométries v2 : `shape`, `instances`, `subdiv`, `visibility` (proposition de la session layer)

Banc : `luxcore/tests/geo_check.py` (9 contrôles), images `out/geo_*.png`.

- **`shape`** `{id, arrays (+ subdiv)}` : la géométrie seule, sans objet
  (`DefineMeshExt`). Renvoyer une forme reconstruit d'elle-même tous les
  ensembles qui l'utilisent (vérifié : sphère grossie → instances grossies
  sans renvoyer `instances`). `delete` d'une forme encore utilisée → `error`.
- **`instances`** `{id, shape, material, object_id?, visibility?, arrays:
  [matrices f32 16·N]}` : un objet modèle + N−1 copies par
  `Scene.DuplicateObject` en un seul appel. Le message remplace tout
  l'ensemble précédent ; `shape`, `material`, `visibility`, `object_id` absents
  → ceux du message précédent (un déplacement n'envoie que les matrices).
  `delete id` retire l'ensemble ; `xform` sur un ensemble → `error` « renvoyer
  'instances' ». Mesures : 50 instances → 50 taches dans le masque ; **10 000
  instances : envoi → rendu final `done` en 2,4 s** (320×180, 32 spp).
- **`subdiv`** (entier 0–6, sur `mesh` et `shape`) : forme LuxCore `subdiv`
  (`maxlevel`) au-dessus de la cage. Cage triangulée en éventail : la forme
  limite est plus petite et un peu bosselée (cube subdivisé 3 fois = 44 % de la
  couverture du cube). Des quads d'origine donneraient une surface plus
  régulière : à ajouter (`faces`) si le rendu le demande.
- **`visibility`** `{camera, reflections, refractions, gi, shadows}` : seul
  **`camera`** est traduit (`camerainvisible`, vérifié : absent du masque,
  ombre conservée). Les autres **n'ont pas d'équivalent dans LuxCore 2.11** :
  mesuré sur GPU, `visibility.indirect.{specular,glossy,diffuse}.enable = 0`
  sur le matériau ne change pas le reflet d'un objet dans un miroir (en
  RTPATHOCL comme en PATHOCL). Le serveur l'ignore avec un `log warn` (une fois
  par drapeau).
- **Bug corrigé au passage** : `delete` appelait `RemoveUnusedMaterials` et
  `RemoveUnusedTextures`. Ils retiraient de LuxCore un matériau encore défini
  côté serveur dès qu'aucun objet ne l'utilisait à cet instant, d'où
  « Unknown material » au `mesh` suivant qui le demandait. Ces appels sont
  supprimés. `RemoveUnusedMeshes` n'est plus appelé que si toutes les formes
  sont utilisées par un ensemble ; sinon il effacerait une forme en attente.

## Alignement sur le contrat v3 (2026-12-02, nuit)

- **Area : `gain = intensity × k_area × 4 / A`** (A = aire monde du maillage,
  4 m² = `LightPhysicalPlane` par défaut). Cela remplace le `1 / A` écrit plus
  haut. Pour le plan par défaut, on retrouve donc `gain = intensity`, ce que la
  1re mesure de la session layer validait (0,99 / 0,93). Vérifié côté serveur
  par `lights_check.py` : même intensité, carré de 1 m² puis de 4 m² → même
  éclairement du sol (rapport 1,03). Niveau absolu : banc `--real` de la
  session layer.
- **`DEPTH` = profondeur Z caméra** (convention v3), et non plus la distance
  LuxCore : le serveur convertit par pixel (`z = d·cos θ`, θ tiré de la
  fenêtre écran et du fov). Vérifié par `v2_check.py` : écart médian à la
  profondeur Z calculée depuis `POSITION` = 0,03 % (la distance brute
  s'écartait de 5,2 %). Orthographique : déjà en Z. Sphérique : distance laissée
  telle quelle.
- Le reste du v3 était déjà en place : `halt_time` et `done` à la première
  limite ; `outputs` `{type, id}` ; normales et positions en Y haut ; lignes
  du haut d'abord ; AOV non prémultipliés (seul le beauty l'est, quand un
  `env` est invisible à la caméra) ; caméra v3 (`screen_window` 4 valeurs
  passées telles quelles, `motion`, `environment_deg`, `lens_radius`) ;
  flou de bougé des objets ; `shape`, `instances`, `subdiv` ;
  `light.camera_visible` ; `write_exr`.

## Installation sans commande (`install.py` + `luxcore/install_luxcore.py`)

`python install.py` (n'importe quel Python 3.7+) fait, dans l'ordre :
1. refuse si Clarisse est ouvert (code 5 ; lecture seule de la liste des
   processus, Clarisse n'est jamais touché) ;
2. shelf et script de démarrage, comme avant ;
3. LuxCore :
   - Python du serveur, choisi parmi le courant, `py -0p`,
     `%LOCALAPPDATA%\Programs\Python\Python3*`, `C:\Python3*` et le registre :
     version 3.10 à 3.13, avec pip ; préférence à celui qui a déjà pyluxcore
     2.11.2 ; pip réparé par `ensurepip` si besoin ;
   - `pip install pyluxcore==2.11.2 numpy OpenEXR` seulement s'il en manque ;
     hors ligne → code 3 et message clair ;
   - réglage `clarisse_add_luxcore.json` (voir `contract-changes.md`) ;
   - `prefill_cache.py` lancé en arrière-plan, sans fenêtre, journal
     `%LOCALAPPDATA%\ClarisseAdd\prefill.log` ; pas relancé s'il tourne déjà ;
4. modules C++ : construit ceux qui n'ont pas de DLL ou dont une source est
   plus récente (`native/build.py`, un par un ; `*_sonde`, `*_test`, `*_probe`
   exclus). Un échec n'empêche pas le reste (code 4).
Options : `--check`, `--no-luxcore`, `--build auto|plan|skip`, `--no-prefill`.
Codes : 0 tout en place, 1 Clarisse introuvable, 2 pas de Python utilisable,
3 pyluxcore non installé, 4 module(s) C++ en échec, 5 Clarisse ouvert.

Banc `luxcore/tests/install_check.py` (9/9) : `--check` ; Clarisse « ouvert »
→ code 5 sans aucune écriture ; deux installations de suite → codes 0 / 0,
`shelf.cfg` et réglage identiques, rien retéléchargé, pré-remplissage terminé
« OK » ; venv sans pyluxcore + pip hors ligne → code 3, message clair, réglage
intact ; vraie construction de `hello` puis « à jour ». Une installation déjà
faite prend 2,5 s.

**Calibrage area, mesure finale (banc `--real` de la session layer, contrat v3) :**
avec `gain = intensity × 4 / A`, l'area sortait 4,04 fois trop forte pour
4 m² comme pour 16 m². Le flux fixe était donc juste, seule l'échelle était
fausse. `light_calibration.json` porte maintenant `area = 0,25` : au total,
`gain = intensity / A`. Les autres types sont à moins de 9 % de Clarisse
(env 1,00, distant 0,99, point 1,00, spot 1,06–1,09 au centre du faisceau).

## Correctif : plantage sur `mesh` avec `motion` (2026-12-02)

**Signalé par la session layer :** un `mesh` portant `motion` faisait mourir
le serveur au rendu final (0xC0000409, journal vide) ; repro
`native/tests/luxcore_layer_mb_repro.py`.

**Cause :** pour un objet à clés de mouvement, LuxCore enveloppe le maillage
dans un maillage « en mouvement ». `RemoveUnusedMeshes`, appelé par le serveur
après chaque `mesh`, jugeait le maillage d'origine inutilisé et le détruisait
alors qu'il restait référencé. OptiX lisait ensuite de la mémoire libérée
(« illegal memory access », CUDA 700) et le processus était tué. Mon banc ne le
voyait pas : il posait le mouvement par `xform`, un chemin qui ne nettoie pas.

**Correctif :** le nettoyage des maillages est suspendu tant qu'un objet a des
clés de mouvement. Les anciennes versions de maillage restent alors en mémoire
jusqu'à ce qu'il n'y ait plus de flou.

**Vérifié :** les 5 cas de la repro passent (base, objet, caméra, les deux,
interactif) ; `geo_check.py` a un cas de régression (`mesh` créé avec `motion`,
final, objet flou) ; les 8 bancs repassent.

## Méga-scènes : instances par blocs, garde-fou RAM, `group` (étude `docs/megascenes-luxcore.md` §5 et §7)

Bancs :
- `luxcore/tests/megascene_check.py` : scatterer plat de 10⁶ à 10⁷ ; `--server` mesure une autre version (l'« avant ») ; `--guard` teste le garde-fou ;
- `luxcore/tests/group_check.py` : cas imbriqué prototype × 100 × 100 × N, aplati contre `group`.

### Ensembles d'instances par blocs (n° 2)

- **Découpage :** un ensemble est fait de blocs de `LUX_SERVER_INSTANCE_BLOCK` matrices (10⁵ par défaut). Chaque bloc est un objet modèle plus ses copies (`DuplicateObject`). Le serveur ne garde plus aucune liste de noms : préfixe et compte suffisent, et les noms sont régénérés à la demande pour une suppression.
- **Édition :** quand forme, matériau, visibilité et id sont inchangés, seules les instances dont la matrice a changé sont **déplacées sur place** (`UpdateObjectTransformation`). Un bloc entier n'est refait que si sa taille change. C'est plus rapide que détruire et recréer, même quand tout bouge (10⁶ : 3,5 s contre 12,8 s).
- **Nettoyage des maillages :** `RemoveUnusedMeshes` parcourt **tous** les objets (1,2 à 15 s à 10⁶). Il n'est plus appelé par l'op `instances`, ni en général tant qu'il n'y a pas de triangles orphelins. Sur une grosse scène, il attend d'avoir au moins ~512 Mo à libérer.
- **Conversion des matrices** en Z haut : par permutation de lignes en float32, au lieu d'un produit matriciel en float64. Résultat identique au bit près, 10 fois plus rapide (10⁶ : 0,6 → 0,07 s).

Mesures (320×180, RTPATHOCL interactif, prototype de 960 triangles). Sous les
mêmes conditions, l'« avant » est la version commitée du serveur.

| | 10⁶ avant | 10⁶ après | 10⁷ (étude) avant | 10⁷ après |
|---|---|---|---|---|
| op `instances` (construction) | 9,7 s | 8,4 s | 100 s | 73,6 s |
| 1re image | 14,3 s | 13,9 s | 148 s (1er rendu) | 122 s |
| op `instances`, édition de 1 % | 24,1 s | **0,18 s** | 100 s | **7,5 s** |
| édition de 1 % → image | 28,5 s | **3,9 s** | ~140 s | 51 s |
| édition globale → image | 26,8 s | **7,7 s** | — | 61 s |
| RAM privée du serveur | 5,1 Go | 5,0 Go | 33,4 Go | 30,1 Go |

Ce qui reste est **dans LuxCore** : `EndSceneEdit` reconstruit l'arbre OptiX
de tous les objets, environ 3 s à 10⁶ et 39 à 46 s à 10⁷, et le démarrage de
session coûte 3 s et 45 s. Un scatterer plat de 10⁷ points reste donc lent
en interactif. Pour les scatterers imbriqués, la vraie réponse est `group`
(ci-dessous). À 10⁷, `quit` prend 39 s (destruction de la scène) : le client
doit l'attendre avant de tuer le serveur.

### Garde-fou RAM (n° 4, côté serveur)

**Estimation :** avant de construire un ensemble ou un maillage, le serveur
estime sa RAM : ≈ 3,3 Ko × instances + 260 o × triangles uniques (fusionnés
compris) + 2,3 Go.

**Refus :** si ce qu'il faudrait **en plus** de ce qu'il tient déjà dépasse
la RAM physique libre moins 1 Go, il répond `error` : « scène trop grande pour
LuxCore : … N instances et M triangles uniques demanderaient ~X Go de RAM au
serveur, Y Go libres… réduire la densité, découper en layers, ou rendre avec
le moteur natif ». Rien n'est construit et la machine ne pagine pas.

**Vérifié** (`megascene_check.py --guard`, machine simulée à 4 Go libres par
`LUX_SERVER_FAKE_FREE_RAM_GB`) : 10⁶ instances refusées en 0,28 s, serveur
resté à 0,9 Go. Le cas réel de 10⁷ (35 Go estimés, 43 Go libres) est accepté
et tient (30 Go).

**Bug corrigé au passage :** la mémoire privée du serveur était lue à 0. Le
pseudo-handle `GetCurrentProcess()` était passé à ctypes en entier 32 bits.

### Out-of-core (n° 6)

`opencl.outofcore.enable = 0` est posé explicitement dans toutes les
configurations. Il n'a aucun effet mesuré, et Windows (WDDM) déborde déjà de
lui-même en mémoire système.

### Op `group` (§7, proposé dans `contract-changes.md`)

**Message :** `{op: "group", id, members: [{shape: <id de forme ou de
groupe>, count}], arrays: [matrices f32 16 × Σcount]}`, matrices relatives au
groupe, lignes de `get_item`.

**Traduction LuxCore :** forme `group` (`scene.shapes.<g>.<i>.shape` /
`.transformation`). LuxCore **fusionne** les membres en un maillage au
`Parse` ; les objets qui y pointent (`instances.shape = <groupe>`) en sont de
vraies instances. Un groupe peut contenir un groupe.

**Repère :** les matrices des membres restent en repère Clarisse (seulement
transposées), car le groupe vit dans l'espace local de l'objet qui le porte.
Seule la matrice de cet objet passe en Z haut ; sinon la conversion serait
appliquée deux fois.

**Robustesse :**
- cycle → `error` ; `delete` d'une forme ou d'un groupe encore utilisé par un ensemble ou un autre groupe → `error` ;
- une forme ou un groupe redéfini → les groupes qui le contiennent sont refusionnés, en cascade, et leurs ensembles reconstruits ;
- garde-fou RAM sur les triangles fusionnés.

**Mesures**, cas imbriqué prototype (960 triangles) × 100 × 100 × N, rendu
final 32 spp, 320×180 :

| | 1re image | RAM privée | Objets LuxCore |
|---|---|---|---|
| 10⁶ aplati (avant) | 13,2 s | 5,0 Go | 10⁶ |
| 10⁶ `g1` (groupe de 100 prototypes) | **1,1 s** | **2,3 Go** | 10⁴ |
| 10⁶ `g2` (groupe de 100 `g1`) | 1,9–3,4 s | 4,2 Go | 100 |
| 10⁷ aplati (avant, mesuré ci-dessus) | 122 s | 30,1 Go | 10⁷ |
| 10⁷ `g1` | **2,0 s** | **2,6 Go** | 10⁵ |
| 10⁷ `g2` | 1,9 s | 4,2 Go | 10³ |

Les trois variantes rendent **la même image** : écart moyen 0,1 % sur le
canal « rouge moins bleu », à 10⁶. La redéfinition d'un groupe intérieur
refusionne le groupe extérieur et reconstruit les instances en 1 s.

**Limites, celles de l'étude :**
- un groupe = un matériau, un id d'objet et une visibilité ;
- la fusion coûte ~45 o de VRAM par triangle fusionné : c'est au client de ne grouper que des niveaux intérieurs petits (budget proposé : 10 M triangles) ;
- pas de flou de bougé à l'intérieur d'un groupe.
