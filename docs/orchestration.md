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
- 2026-12-02 : AOV gérés **dans l'AOV Editor natif** ; Romain : « fonce »
  sans vérification GUI préalable → refonte de LayerLux en `ModuleLayer3d` +
  `RendererLux`, avec une variante `LayerLuxSimple` de secours.

## Fichiers partagés (au maître seul)

`docs/contrat-pont-luxcore.md` (le contrat), `docs/orchestration.md`,
`native/build.py`, `install.py`, `.gitignore`, `README`.
Demandes de changement du contrat : `docs/contract-changes.md` (ajout seulement).

## Sessions

| Nom | Id | Modèle | Fichiers attribués | Statut |
|---|---|---|---|---|
| lux-serveur | local_42789caa-6442-4103-b2c8-8d58ff61ddf1 | Opus | `luxcore/server/`, `luxcore/tests/`, `docs/luxcore-serveur.md`, `install.py`, `luxcore/install_luxcore.py` | au repos ; serveur v3, installeur, calibrage, revue commités |
| lux-layer | local_328f169a-12d1-495f-86e8-ba34aa340339 | Opus | (rendus à lux-layer-2) | **arrêtée** (contexte saturé) ; dernier commit 1a38700 ; répond aux questions |
| lux-layer-2 | local_518016ce-d78c-43bf-a5db-131dffc97f17 | Opus | `native/luxcore_layer/`, `native/tests/luxcore_layer_*`, `docs/luxcore-layer.md` | en cours : constats L-* de la revue, puis refonte `ModuleLayer3d` + AOV (+ `LayerLuxSimple`), lumières par layer, mattes, matériaux, motion blur |
| lux-materiaux | local_c441658c-b1e0-4a49-a231-614a43c3823f | Opus | `native/luxcore_materials/`, `native/tests/luxcore_materials_*`, `docs/luxcore-materials.md` | nodes commités 9c31647 ; en cours : constats M-* de la revue |
| etude-render-aov | local_3edaccee-9220-4553-b23b-4b140ffaa1b9 | Opus | `docs/clarisse-render-aov.md`, `native/tests/etude_*`, `native/luxcore_renderer/`, `native/tests/luxcore_renderer_*`, `docs/megascenes-luxcore.md`, `native/tests/mega_*` | RendererLux commité e4edf86 ; en cours : mesure des méga-scènes |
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

## Point du 2026-12-02 soir

- Commités et vérifiés : serveur v3 + installeur (32d352f, 6328eda, 68fd6f4),
  calibrage area (a3d7496, `--real` 24/24), matériaux (9c31647),
  RendererLux (e4edf86), layer batch (1a38700).
- Revue indépendante `docs/revue-luxcore.md` : à corriger avant la
  production. M-* → session lux-materiaux (en cours). L-* (dont **L-1
  critique** : lecture de la mémoire partagée sans verrou pendant un
  changement de résolution) → **en tête** de la nouvelle session layer.
- Ancienne session lux-layer saturée, arrêtée ; nouvelle session
  `lux-layer-2` proposée (task_09964493), reprise par `docs/luxcore-layer.md` §13.
- etude-render-aov : mesure des méga-scènes (`docs/megascenes-luxcore.md`).

## Pause demandée par Romain (2026-12-02, après-midi) — sessions laissées finir (décision de Romain)

État à la pause :
- Commité et vérifié jusqu'à 6cf504b (méga-scènes) ; matériaux M-* 37e4840.
- **Non commité** : refonte de LayerLux (`ModuleLayer3d` + `LayerLuxSimple`) de
  lux-layer-2 — bancs base/faults/geo/batch verts pour les deux classes, **--aov
  en échec** (1/33 et 6/24) au dernier passage du maître. Restent pour elle :
  constats L-* de la revue (dont L-1 critique, L-4 sécurité), double rendu
  (méga-scènes n° 1), lecture des matrices par l'arbre (n° 3).
- Serveur : en cours sur les blocs d'instances et le refus « scène trop grande ».
- Étude : sonde `GroupShape` (méga-scènes n° 7).
- Ensuite : doc utilisateur, relance de tous les bancs, essai de Romain dans
  Clarisse ouvert.
- Garde-fou ajouté dans `~/.claude/settings.json` : tout heredoc/stdin vers
  Python est bloqué.

## VRAIE PAUSE — 2026-12-02 en fin d'après-midi (Romain reprend le soir)

**Toutes les sessions sont arrêtées.** Tout est commité et poussé (dernier
commit : celui de ce fichier). Rien ne tourne : ni cnode, ni serveur LuxCore.

### Pour reprendre (maître du soir)

1. Lire ce fichier, puis `git log --oneline -25`.
2. **À valider en premier**, avant tout nouveau travail :
   - `15f2dfe` **wip serveur** (blocs d'instances, refus « scène trop grande »,
     op `group`) : NON vérifié. Relancer les 8 bancs serveur +
     `luxcore/tests/group_check.py` et `megascene_check.py`. La session serveur
     (`local_42789caa-…`) a été interrompue en plein travail : lui demander où
     elle en était.
   - `427538d` layer refondu : base/faults/geo/batch vérifiés ×2 ; relancer
     `--aov` et `--real` (annoncés verts, pas relancés par le maître).
3. Ensuite, dans l'ordre :
   - op `group` côté layer (après le serveur) ;
   - **visibilités par objet** (reflets/réfractions/GI/ombres) : enquête de
     l'étude (`local_3edaccee-…`) interrompue au début, sonde
     `native/tests/vis_probe.py` en wip. Romain y tient : source LuxCore 2.11,
     `transparency.shadow`, patch du noyau éventuel → `docs/visibilites-luxcore.md` ;
   - L-7, L-8, L-15 de la revue (côté serveur) ;
   - contrat v4 (regrouper `contract-changes.md`) ;
   - doc utilisateur « LuxCore dans Clarisse » ;
   - relance de tous les bancs, dernier commit ;
   - essai de Romain dans Clarisse ouvert : `docs/luxcore-layer.md` §5.

### Sessions (toutes au repos, réutilisables par SendMessage)

lux-serveur `local_42789caa-6442-4103-b2c8-8d58ff61ddf1` ·
lux-layer-2 `local_518016ce-d78c-43bf-a5db-131dffc97f17` ·
lux-materiaux `local_c441658c-b1e0-4a49-a231-614a43c3823f` ·
etude-render-aov `local_3edaccee-9220-4553-b23b-4b140ffaa1b9` ·
(lux-layer `local_328f169a-…` et fix-mirror : terminées).
