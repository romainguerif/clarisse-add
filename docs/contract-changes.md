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
