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
