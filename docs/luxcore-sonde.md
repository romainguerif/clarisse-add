# Sonde LuxCore : caustiques PhotonGI sur GPU, hors de Clarisse

Date : 2026-12-02. Suite de `docs/moteur-gpu.md` §7 (« le premier pas »).
Script : `luxcore/sonde_caustiques.py`. Images, journaux LuxCore complets et
chiffres bruts (JSON) : `luxcore/out/`.

## En une phrase

**Oui, LuxCore sort de vraies caustiques sur la 3090 en CUDA/OptiX** (tache focale
nette de la sphère de verre, caustique de l'anneau miroir), mais **PhotonGI ne suit
pas les éditions interactives** : après `BeginSceneEdit`/`EndSceneEdit` le cache de
photons reste celui de la scène d'origine (caustique « fantôme » à l'ancienne place).
Pour la rafraîchir il faut une nouvelle session (≈ 1,8 s ici), puis ≈ 10 s pour
une image propre. Sans PhotonGI, l'interactif est excellent (première passe en
≈ 60 ms), mais une lumière ponctuelle ne donne **aucune** caustique.

## Environnement

- pyluxcore 2.11.2 (wheel PyPI), Python 3.13 (`C:\Users\Anon\AppData\Local\Programs\Python\Python313\python.exe`).
- Compilé avec CUDA, OptiX, OpenCL, OIDN (`GetPlatformDesc()`).
- Devices vus par LuxCore (`GetOpenCLDeviceDescs()`), dans cet ordre :
  - 0 : `NVIDIA GeForce RTX 3090`, type `OPENCL_GPU` (OpenCL 3.0 CUDA)
  - 1 : `NVIDIA GeForce RTX 3090`, type `CUDA_GPU` (compute 8.6)
- **Device réellement utilisé** (stats de session, tous les rendus) :
  `stats.renderengine.devices = NVIDIA GeForce RTX 3090 CUDAIntersect-0`, type
  `CUDA_GPU`, journal : `[NVIDIA GeForce RTX 3090 CUDAIntersect (Optix enabled: 1)]`,
  `Adding DataSet accelerator: OPTIX`, `Starting 0 native render threads`.
  **Aucun thread CPU de rendu.** Le CPU ne sert qu'au pré-calcul PhotonGI (voir plus bas)
  et à OIDN.

## Scène (construite par script, pas de .lxs/.scn)

- Sol : quad 12×12 m, `matte`, kd 0.7.
- Sphère de verre r = 0.5 (64×128, normales lisses), `glass`, kr = kt = 1, interiorior 1.5.
- Anneau miroir (cylindre ouvert r = 0.8, h = 0.3, 192 segments), `mirror`, kr 0.9 → caustique en cardioïde.
- Lumière `point`, gain 100, en (-2.5, -0.3, 2.5) : source ponctuelle, la pire pour un path tracer, la meilleure pour des caustiques nettes.
- Caméra `perspective`, fov 42, 640×360.
- Géométrie par `Scene.DefineMesh(nom, points, triangles, normales, None, None, None)` ; objets, matériaux, lumière par `Scene.Parse(Properties)`.

## Propriétés utilisées

Noms vérifiés dans le source LuxCore (`oclrenderengine.cpp`, `pgicproperties.cpp`,
`parsematerials.cpp`, `parselights.cpp`, `filmparse.cpp`) — le wiki SDL v2.6 renvoie 403 aux robots.

```
renderengine.type = PATHOCL
sampler.type = SOBOL
opencl.cpu.use = 0
opencl.gpu.use = 1
opencl.devices.select = 01          # ne garde que le device CUDA (index 1), pas l'OpenCL
cuda.optix.devices.select = 1       # OptiX sur ce device CUDA
opencl.native.threads.count = 0     # PATHOCL lance sinon des threads CPU en plus du GPU !
path.pathdepth.total = 12 / diffuse = 4 / glossy = 4 / specular = 12

path.photongi.sampler.type = METROPOLIS
path.photongi.photon.maxcount = 20000000
path.photongi.photon.maxdepth = 8
path.photongi.indirect.enabled = 0
path.photongi.caustic.enabled = 1
path.photongi.caustic.maxsize = 100000
path.photongi.caustic.lookup.radius = 0.04
path.photongi.caustic.updatespp = 8
path.photongi.caustic.updatespp.radiusreduction = 0.96
path.photongi.caustic.updatespp.minradius = 0.003

film.imagepipelines.0 : TONEMAP_LINEAR (scale 1) + GAMMA_CORRECTION 2.2      -> brut
film.imagepipelines.1 : INTEL_OIDN + TONEMAP_LINEAR + GAMMA_CORRECTION       -> OIDN
film.imagepipelines.2 : OPTIX_DENOISER + TONEMAP_LINEAR + GAMMA_CORRECTION   -> OptiX
film.outputs.N.type = RGB_IMAGEPIPELINE, .index = 0/1/2
```

Piège noté : par défaut `opencl.native.threads.count` = nombre de cœurs, donc
PATHOCL rend **aussi sur le CPU** sans le dire. Et sans `opencl.devices.select`,
LuxCore prend de lui-même les seuls devices CUDA s'il en trouve (source
`oclrenderengine.cpp`), mais on le force pour ne rien laisser au hasard.

## Chiffres mesurés

### Démarrage de session

| | Avec PhotonGI | Sans PhotonGI |
|---|---|---|
| **1er lancement absolu** (noyaux non compilés, `HasCachedKernels() = False`) | `Start()` = **321 s**, dont **317 s** de compilation NVRTC des noyaux PATHOCL | — (noyaux partagés, déjà compilés) |
| Lancements suivants (`HasCachedKernels() = True`) | `Start()` = **1,7 s** | `Start()` = **0,19 s** |
| … puis 1re passe | +0,32 s | +0,05 s |

- Les 1,5 s supplémentaires avec PhotonGI sont du **CPU** : particules de visibilité
  (≈ 1,1 s) + tracé de 650 000 photons → 117 000 photons caustiques stockés (≈ 0,4 s)
  + BVH (30 ms), puis téléversement du cache sur le GPU (11,8 Mo).
- **Cache des noyaux** : `J:\_WINDOWSTEMP\luxcorerender.org\cuda_kernel_cache\LUXRAYS_2_11_2`
  (sous le dossier TEMP : un nettoyage de TEMP coûtera à nouveau ~5 min au lancement suivant).
  Cache OptiX : `C:\Users\Anon\AppData\Local\NVIDIA\OptixCache`. Les deux variantes
  (avec/sans PhotonGI) ont réutilisé les mêmes noyaux. Un exportateur devrait
  pré-chauffer ce cache à l'installation (`pyluxcore.KernelCacheFill` existe).

### Rendu final, 30 s, 640×360

| | Avec PhotonGI | Sans PhotonGI |
|---|---|---|
| Échantillons/s | **1,3–1,4 M/s** | **24,7 M/s** |
| spp atteints en ~30 s | 210 | 3 521 |
| Caustiques | oui | **aucune** (physiquement impossible pour un path tracer avec une source ponctuelle) |
| OIDN (CPU, AVX-512) | 0,27 s | 0,23 s |
| Débruiteur OptiX (GPU) | 0,12 s | 0,14 s |

PhotonGI divise le débit par **~18** sur cette scène : chaque point diffus vu par la
caméra interroge le BVH de photons, et les photons sont concentrés précisément là où
on regarde. Le coût augmente avec photons × rayon² : essai à 1 M photons / rayon
0,015 → `Start()` 5,8 s et **0,7 M échantillons/s** (images `out/essais/1M_r0015_*`,
avec une lumière plus basse, scène moins lisible).

### Édition interactive (session lancée, `BeginSceneEdit` / `EndSceneEdit`)

Deux éditions : déplacer la lumière (re-`Parse` de `scene.lights.pl.*`), puis déplacer
la sphère (`Scene.UpdateObjectTransformation`).

| | Avec PhotonGI | Sans PhotonGI |
|---|---|---|
| `BeginSceneEdit` | 0,05–0,21 s | 0,03–0,07 s |
| `EndSceneEdit` | 15–23 ms | 6–14 ms |
| Film remis à zéro, 1res passes visibles | 0,17–0,22 s après (2 spp) | **0,06 s** après (6 spp) |
| spp à 1 s / à 5 s | 6–13 / 66 | 34–59 / 745 |
| Échantillons/s après édition | ~3 M/s | ~33 M/s |
| **Caustique correcte après édition** | **NON** (cache périmé) | sans objet |

**Le cache PhotonGI n'est PAS recalculé à l'édition.** Le journal le montre :
`Edit actions: EditActionList[LIGHTS_EDIT, LIGHT_TYPES_EDIT]` puis
`Compile PhotonGI caustic cache` — mais c'est le même cache qui est re-téléversé,
aucune ligne `PhotonGI tracing caustic cache photons`. Le source le confirme :
`PathOCLBaseRenderEngine::EndSceneEditLockLess` ne fait que `compiledScene->Recompile()`,
la création du cache n'a lieu qu'au `StartLockLess`. Résultat visible dans
`out/pgi_verre_5s.png` : la sphère est partie à gauche, **la tache caustique est
restée à son ancienne place** sur le sol nu. Après déplacement de la lumière
(`out/pgi_lumiere_5s.png`), la caustique ne correspond plus à la nouvelle lumière.

Le paramètre `caustic.updatespp = 8` (re-tracé périodique, censé affiner le rayon)
**n'a jamais déclenché** en 30 s / 210 spp : aucune ligne
`Updating PhotonGI caustic cache` dans les journaux. Non élucidé.

**Contournement mesuré : nouvelle session** (Stop, nouvelle `RenderConfig` sur la
scène éditée, Start) : **1,8 s** jusqu'au `Start()` rendu (photons retracés,
nouvelle caustique au bon endroit), 1re passe +0,15 s, 34 spp à 5 s, 79 spp à 10 s,
154 spp à 20 s (`out/pgi_redemarrage_*.png`). Sans PhotonGI le même redémarrage coûte 0,45 s.

**« Première image utilisable »** : en dessous de ~50 spp, l'image PATHOCL sort avec
un motif de lignes/damier très marqué (`out/pgi_debut_16spp.png`,
`out/pgi_redemarrage_5s.png`) — ce n'est pas l'échantillonneur (même chose en
`RANDOM`, `out/essais/random/`). Avec PhotonGI il faut donc compter **~5–10 s** pour une
image regardable ; sans PhotonGI **~0,5–1 s**.

Note de source : le moteur interactif de LuxCore, `RTPATHOCL` (celui du viewport de
Blender), **désactive PhotonGI** (`pathoclbase.cpp` : `if (GetType() != RTPATHOCL ...)`).
Non testé ici, mais cela confirme que LuxCore ne prévoit pas de caustiques PhotonGI
en interactif.

## Images à regarder

| Fichier | Contenu |
|---|---|
| `luxcore/out/pgi_brut.png` | PhotonGI, 30 s, brut |
| `luxcore/out/pgi_oidn.png` | idem, OIDN |
| `luxcore/out/pgi_optixdenoise.png` | idem, débruiteur OptiX |
| `luxcore/out/nopgi_brut.png`, `nopgi_oidn.png` | même scène, même durée, sans PhotonGI |
| `luxcore/out/pgi_lumiere_1s.png`, `_5s.png` | après déplacement de la lumière (cache périmé) |
| `luxcore/out/pgi_verre_1s.png`, `_5s.png` | après déplacement de la sphère : caustique fantôme |
| `luxcore/out/pgi_redemarrage_{1,5,10,20}s.png` | nouvelle session sur la scène éditée : caustique recalculée |
| `luxcore/out/pgi_debut_16spp.png` | l'aspect d'une image PATHOCL à ~16 spp |
| `luxcore/out/nopgi_lumiere_1s.png` etc. | réactivité sans PhotonGI |

## Avis sur la qualité des caustiques

- **Sphère de verre** : tache focale nette et brillante dans l'ombre, exactement
  ce qu'un path tracer ne peut pas produire avec une source ponctuelle. C'est la
  bonne réponse physique.
- **Anneau miroir** : caustique de réflexion visible (arc lumineux à l'intérieur),
  correcte mais moins spectaculaire dans ce cadrage (lumière en partie masquée par la paroi).
- Défauts : flou proportionnel au rayon de recherche (0,04 m ici) — le rayon ne
  rétrécit pas tout seul faute de mise à jour périodique ; bruit « en taches »
  basse fréquence quand le cache ne correspond plus à la scène ; quelques lucioles
  sur le verre à faible spp. OIDN et OptiX nettoient bien le reste.
- Bilan honnête : **qualité finale bonne, interactivité mauvaise avec caustiques.**
  Pour un rendu final lancé depuis Clarisse : oui. Pour l'Image View interactive :
  il faudrait soit rendre sans PhotonGI pendant les manipulations et relancer une
  session PhotonGI au repos (≈ 2 s + ~10 s de convergence), soit accepter une
  caustique figée pendant l'édition.

## Passes de compositing sur GPU (alpha, holdout, shadowcatcher, masque d'ombre)

Deux rendus PATHOCL CUDA/OptiX de 15 s avec PhotonGI (modes `passes` et `masque`
du script). Valeurs lues dans le film par `Film.GetOutputFloat`.

| Fonction | Résultat sur GPU | Preuve |
|---|---|---|
| Sortie `ALPHA` / `RGBA_IMAGEPIPELINE` / `RGBA` (fond transparent) | **marche** | `masque_alpha.png` : fond hors sol à 0, sol à 1, bas de la sphère de verre partiellement transparent (on voit le vide à travers par réfraction) ; `masque_rgba.png`, `.exr` |
| Matériau `holdout.enable = 1` (sur l'anneau) | **marche** | `passes_alpha.png` / `passes_rgba.png` : la silhouette de l'anneau est découpée à alpha 0 |
| Sol `shadowcatcher.enable = 1` (repris de `scenes/luxball/luxball-shadowcatcher.scn`) | **marche** | `passes_rgba.png` : sol transparent (88 % des pixels à alpha < 0,5), ombres opaques noires, **la caustique de la sphère reste visible dans l'ombre** |
| Sortie `DIRECT_SHADOW_MASK` | **marche** sans attrape-ombres ; **toute à 1,0 si le sol est shadowcatcher** | `masque_direct_shadow_mask.png` : ombres (et objets non éclairés directement) à 1, sol éclairé à 0, moyenne 0,25. `passes_direct_shadow_mask.png` : uniforme (min 0,99999994, max 1) |

Conséquence : avec un attrape-ombres, l'ombre est portée par l'alpha du RGBA, pas
par `DIRECT_SHADOW_MASK` — il faut choisir l'une ou l'autre méthode côté compositing.

## Ce qui a marché, ce qui a coincé

Marché :
- pyluxcore 2.11.2 depuis PyPI, sans rien compiler ; CUDA + OptiX sur la 3090 du premier coup.
- Construction de scène 100 % par script (`DefineMesh` + propriétés texte).
- `BeginSceneEdit`/`EndSceneEdit` : transactions très rapides (< 25 ms), film relancé en 60–200 ms.
- `UpdateObjectTransformation` (matrice 4×4 en colonnes, comme la propriété `.transformation`).
- OIDN et débruiteur OptiX dans le pipeline d'image, < 0,3 s.
- Alpha, holdout, shadowcatcher, `DIRECT_SHADOW_MASK` sur GPU.

Coincé :
- 1er lancement : **5 min 17 s** de compilation des noyaux (une seule fois, puis cache).
- PhotonGI : cache **non mis à jour** à l'édition, `updatespp` sans effet observé.
- PhotonGI coûte ~18× en débit sur cette petite scène.
- Image très structurée en dessous de ~50 spp (lignes/damier), ce qui allonge le « temps jusqu'à une image regardable ».
- `stats.renderengine.pass` n'est rafraîchi que par à-coups (PATHOCL ne rapatrie le film que quand le transfert coûte < 1 % du temps noyau) : les mesures de temps « jusqu'à N spp » sont à ±0,05–0,5 s près.

## Rejouer

```
python luxcore/sonde_caustiques.py pgi      # ~60 s
python luxcore/sonde_caustiques.py nopgi    # ~65 s
python luxcore/sonde_caustiques.py passes   # ~25 s
python luxcore/sonde_caustiques.py masque   # ~25 s
```
Variables d'environnement facultatives : `SONDE_DUREE` (défaut 30), `PGI_MAXSIZE`,
`PGI_RAYON`, `PGI_UPDATESPP`, `SONDE_SAMPLER`, `SONDE_OUT`.
