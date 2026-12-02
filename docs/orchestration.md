# Orchestration — chantier « pont LuxCore »

Tenu par la session maître. Mis à jour à chaque session lancée ou terminée et à
chaque décision.

## Décisions de Romain

- 2026-12-02 : **priorité = intégrer un moteur de rendu GPU**. LuxCore retenu
  (étude `moteur-gpu.md`, sonde `luxcore-sonde.md`).
- 2026-12-02 : **rendu interactif dès le début**, dans l'**Image View**
  (pas le 3D View).
- 2026-12-02 : les shaders du moteur doivent se retrouver comme nodes dans le
  **Shader Editor**.
- 2026-12-02 : besoin d'alpha, holdout, shadow catcher, masques d'ombre —
  vérifiés sur GPU.
- 2026-12-02 : **tout sort en EXR** (linéaire, multicanal, AOV en couches nommées).
- 2026-12-02 : **« code tout, go »** — pas d'essai dans Clarisse pour
  l'instant ; tout doit fonctionner : **système de caméras, lumières par
  layer, Render Manager, AOV Manager**, matériaux. Contrat v2 publié (c4e6d32).

## Fichiers partagés (au maître seul)

`docs/contrat-pont-luxcore.md` (le contrat), `docs/orchestration.md`,
`native/build.py`, `install.py`, `.gitignore`, `README`.
Demandes de changement du contrat : `docs/contract-changes.md` (ajout seulement).

## Sessions

| Nom | Id | Modèle | Fichiers attribués | Statut |
|---|---|---|---|---|
| lux-serveur | local_42789caa-6442-4103-b2c8-8d58ff61ddf1 | Opus | `luxcore/server/`, `luxcore/tests/`, `docs/luxcore-serveur.md` | v1 commité f100c55 ; v2 en cours (calibrage au serveur, textures, caméras, groupes, final+AOV, cache) |
| lux-layer | local_328f169a-12d1-495f-86e8-ba34aa340339 | Opus | `native/luxcore_layer/`, `native/tests/luxcore_layer_*`, `docs/luxcore-layer.md` | v1 commité 11b1b4c ; en cours : calibrage, puis matériaux, géométries/instances, caméras, lumières par layer, Render/AOV |
| lux-materiaux | local_c441658c-b1e0-4a49-a231-614a43c3823f | Opus | `native/luxcore_materials/`, `native/tests/luxcore_materials_*`, `docs/luxcore-materials.md` | lancée 2026-12-02 |
| etude-render-aov | local_3edaccee-9220-4553-b23b-4b140ffaa1b9 | Opus | `docs/clarisse-render-aov.md`, `native/tests/etude_*` | lancée 2026-12-02 (étude, pas de code de production) |
| fix-mirror | local_44ea3b90-9e13-49a1-9670-9c3a64f459eb | Sonnet | `native/mirror/`, `native/tests/mirror_*` | terminé, vérifié, commité a8bd2b7 |

Règle git pour toutes : lecture seule (status, diff, log). Le maître commite.
Ne jamais lancer ni tuer `clarisse.exe` ; `cnode.exe` seulement, tué par PID.

## En attente (maître)

- Brancher `luxcore/server/prefill_cache.py` dans `install.py` quand il existe.
- Contrat v3 quand `docs/clarisse-render-aov.md` et les demandes de
  `contract-changes.md` arrivent.
- Essai de bout en bout dans Clarisse ouvert par Romain — **quand il le
  demandera**.

## Reprise

Un nouveau maître lit ce fichier, puis `docs/contrat-pont-luxcore.md`,
`docs/contract-changes.md`, `docs/rendu-interactif.md`, `docs/luxcore-sonde.md`,
`git log -15`, et envoie un message aux sessions en cours pour qu'elles lui
adressent leurs rapports.

## Barre « production ready » (Romain, 2026-12-02)

Romain exige que tout soit prêt pour la production. Critères, vérifiés par le
maître avant de déclarer fini :

1. **Aucun plantage de Clarisse** quoi qu'il arrive au serveur (tué, planté,
   GPU absent, port pris, scène vide, objets sans UV, NaN) : le layer affiche
   un message clair dans l'image et le Log, et repart.
2. **Relance automatique** du serveur s'il meurt ; fermeture propre de tous
   les processus à la fermeture de Clarisse (aucun orphelin).
3. **Installation sans commande** : `install.py` installe pyluxcore, pré-remplit
   le cache des noyaux, construit les modules ; un seul clic.
4. **Scènes réelles** : tenue sur une scène de production (≥ 1 M triangles,
   instances, textures 4K, plusieurs matériaux) avec mesures de temps et de
   mémoire.
5. **Rendu batch** : Render Manager et `cnode -image` produisent les fichiers
   et les AOV attendus, sans intervention.
6. **Docs utilisateur** : une page « LuxCore dans Clarisse » pour Romain
   (créer, régler, rendre, limites connues).
7. **Bancs** : chaque session laisse un banc relançable ; le maître les relance
   tous avant le dernier commit.
8. **Revue** : une relecture indépendante du code (sécurité des tampons,
   threads, fuites) avant la fin.

Ce qui ne peut pas être prouvé sans Romain : le comportement dans Clarisse
ouvert sur ses propres scènes. Il reste la dernière étape.
