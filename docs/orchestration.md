# Orchestration — chantier « pont LuxCore »

Tenu par la session maître. Mis à jour à chaque session lancée ou terminée et à
chaque décision.

## Décisions de Romain

- 2026-12-02 : **priorité = intégrer un moteur de rendu GPU**. LuxCore retenu
  (étude `moteur-gpu.md`, sonde `luxcore-sonde.md`).
- 2026-12-02 : **rendu interactif dès le début**, dans l'**Image View**
  (pas le 3D View).
- 2026-12-02 : les shaders du moteur doivent se retrouver comme nodes dans le
  **Shader Editor** (v2, après le pont).
- 2026-12-02 : besoin d'alpha, holdout, shadow catcher, masques d'ombre —
  vérifiés sur GPU.

## Fichiers partagés (au maître seul)

`docs/contrat-pont-luxcore.md` (le contrat), `docs/orchestration.md`,
`native/build.py`, `install.py`, `.gitignore`, `README`.
Demandes de changement du contrat : `docs/contract-changes.md`.

## Sessions

| Nom | Id | Modèle | Fichiers attribués | Statut |
|---|---|---|---|---|
| serveur LuxCore (lux-serveur) | local_42789caa-6442-4103-b2c8-8d58ff61ddf1 | Opus | `luxcore/server/`, `luxcore/tests/`, `docs/luxcore-serveur.md` | en cours (lancée 2026-12-02) |
| layer Clarisse (lux-layer) | local_328f169a-12d1-495f-86e8-ba34aa340339 | Opus | `native/luxcore_layer/`, `native/tests/luxcore_layer_*`, `docs/luxcore-layer.md` | en cours (lancée 2026-12-02) |

Règle git pour toutes : lecture seule (status, diff, log). Le maître commite.
Ne jamais lancer ni tuer `clarisse.exe` ; `cnode.exe` seulement, tué par PID.

## En attente

- v2 : nodes de matériaux/textures LuxCore dans le Shader Editor (générés depuis
  le registre de LuxCore). Démarrer quand le pont v1 rend.
- `GeometryMirror` ne compile plus depuis `54020fd`.
- Essai de bout en bout dans Clarisse ouvert (Romain), après intégration v1.

## Reprise

Un nouveau maître lit ce fichier, puis `docs/contrat-pont-luxcore.md`,
`docs/rendu-interactif.md`, `docs/luxcore-sonde.md`, `git log -15`, et envoie
un message aux sessions en cours pour qu'elles lui adressent leurs rapports.
