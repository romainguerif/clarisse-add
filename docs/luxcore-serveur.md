# Serveur LuxCore du pont Clarisse ⇄ LuxCore

Date : 2026-12-02. Contrat : `docs/contrat-pont-luxcore.md` v1 (écarts plus bas
et dans `docs/contract-changes.md`). Sonde d'origine : `docs/luxcore-sonde.md`.

| Fichier | Rôle |
|---|---|
| `luxcore/server/lux_server.py` | le serveur (Python 3.13 + pyluxcore 2.11.2 + numpy) |
| `luxcore/tests/fake_client.py` | faux client = Clarisse : banc de bout en bout et référence pour `LayerLux` |
| `luxcore/tests/lights_check.py` | banc court des 5 types de lumière, `delete`, matériau absent/inconnu |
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
`lookat`. `fov_deg` horizontal converti vers le **petit côté** (convention
LuxCore) : `2·atan(tan(h/2)·H/W)` si W ≥ H.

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
- `final` (et `halt_spp`, état `done`) écrit mais **pas testé** par les bancs.
  Changement de résolution par `hello` + nouveau `shm` écrit, pas testé.
- `cone_deg` du spot = demi-angle LuxCore ; si Clarisse donne un angle total,
  le client doit le diviser par 2 (demande dans `contract-changes.md`).
- Pas de conversion d'unités de lumière : `intensity` → `gain` tel quel.
- Textures/matériaux : passe-plat de propriétés LuxCore (v2 pour les nodes).
- Instances, fur, flou de mouvement : hors v1.
