# Revue indépendante du C++ LuxCore (critère 8 de la barre « production ready »)

Date : 2026-12-02, nuit. Relecture **en lecture seule**, par une session qui
n'est l'autrice d'aucun de ces fichiers (session serveur). Rien n'a été
modifié, compilé ni lancé. Les numéros de ligne renvoient à l'état du dépôt
au commit 6328eda plus l'arbre de travail du moment.

Méthode : deux relectures parallèles et indépendantes (l'une sur
`native/luxcore_layer/` + `native/luxcore_renderer/`, l'autre sur
`native/luxcore_materials/`). Ensuite, chaque constat CRITIQUE ou MAJEUR a été
**revérifié dans le code** par la session serveur (mention « vérifié »).
Gravités :
- **CRITIQUE** : plantage ou corruption mémoire plausible en usage normal ;
- **MAJEUR** : fuite, blocage, course entre fils ou résultat faux réaliste ;
- **MINEUR** : robustesse ou qualité.

Ce que la relecture **n'a pas pu trancher** (modèle de fils de Clarisse,
comportement compilé de `resync_attribute`) est marqué « hypothèse ». Ces
points se règlent par un test dans Clarisse, pas par la lecture.

## Synthèse

| | CRITIQUE | MAJEUR | MINEUR |
|---|---|---|---|
| `luxcore_layer` + `luxcore_renderer` | 1 | 10 | 11 |
| `luxcore_materials` | 0 (1 si l'hypothèse se confirme) | 4 | 10 |

Les trois sujets à traiter d'abord :
1. **L-1 :** le minuteur lit la mémoire partagée pendant qu'un changement de
   résolution la démappe. Plantage de Clarisse possible.
2. **M-1 / M-2 / M-3 :** les matériaux recalculent leurs constantes depuis les
   fils de rendu, sans synchronisation, et peut-être avec des évaluateurs
   périmés (texture supprimée encore référencée).
3. **L-5 / L-6 :** en batch, un échec produit un fichier « réussi », ou une
   attente de 6 h par frame.

---

## A. `native/luxcore_layer/` et `native/luxcore_renderer/`

### CRITIQUE

**L-1. `lux_link.cpp:270-275` (`peek_frame`), `:226-234` (`close_shm`) ; appelants `luxcore_layer.cpp:507` (minuteur) et `:668-672` (changement de résolution). Vérifié.**
- **Défaut :** le minuteur (fil principal, toutes les 50 ms) lit `m_view` sans verrou. Pendant ce temps, le fil d'évaluation peut faire `create_shm` → `close_shm` → `UnmapViewOfFile`.
- **Scénario :** on change la résolution du layer, ou une Image View demande une autre taille, pendant que l'image s'affiche. Si `UnmapViewOfFile` passe entre le test `if (!m_view)` (l.272) et la lecture (l.274), c'est une violation d'accès dans `clarisse.exe`. La fenêtre est étroite, mais elle se présente 20 fois par seconde.
- **Hypothèse :** `read_image` (l.282-311) est exposé de la même façon si deux get_image (deux qualités) peuvent tourner en parallèle.
- **Piste :** un `std::mutex` (ou `shared_mutex`) autour de `m_view`, `m_shm_w` et `m_shm_h` dans LuxLink, ou garder l'ancienne vue mappée jusqu'au tick suivant.

### MAJEUR

**L-2. `lux_link.cpp:458`, `:498-499` contre `:530` et `lux_link.h:68` — `m_process` lu et fermé sans verrou.**
- **Défaut :** `stop_server`/`start_server` (fil d'évaluation) ferment et réaffectent le handle, tandis que `status()`, `server_started()` et `broken()` le lisent depuis le minuteur (`luxcore_layer.cpp:522`, `:558`).
- **Scénario :** pendant une relance automatique, `WaitForSingleObject` est appelé sur un handle fermé, voire réattribué à un autre objet. L'état affiché est faux (comportement indéfini).
- **Piste :** lire, écrire et fermer `m_process` sous `m_mutex`.

**L-3. `lux_link.cpp:486-496`, `:636-641`, `:681` — `stop_server` peut geler Clarisse sans limite.**
- **Défaut :** `join()` du fil d'entrées-sorties passe avant `TerminateProcess`, alors que ce fil peut être bloqué dans un `::send` bloquant sans délai.
- **Scénario :** le serveur est figé (compilation de noyaux, pilote GPU) avec un maillage de plusieurs centaines de Mo en file. Supprimer le layer, fermer Clarisse ou changer `server_python` gèle l'interface jusqu'à ce que le serveur lise.
- **Piste :** `TerminateProcess` (ou `closesocket`) avant `join` après le délai de grâce, et `SO_SNDTIMEO` sur la socket.

**L-4. `luxcore_layer.cpp:639`, `:695` ; `lux_link.cpp:388-442` — l'exécutable lancé vient de la scène.**
- **Défaut :** `server_python` est un attribut du `.project`, et seule son existence est vérifiée.
- **Scénario :** un projet reçu d'un tiers, dont `server_python` pointe vers un autre exécutable, le lance dès l'affichage du layer ou au rendu cnode.
- **Nuance :** les projets Clarisse peuvent déjà embarquer des scripts.
- **Piste :** prendre l'interpréteur dans le réglage de l'utilisateur `%APPDATA%\Isotropix\Clarisse\clarisse_add_luxcore.json`, écrit par l'installeur (voir `contract-changes.md`), et ignorer l'attribut de scène s'il diffère, ou au moins exiger un `python*.exe` et l'écrire au Log.

**L-5. `luxcore_layer.cpp:1472`, `:1500-1506`, `:659` — en batch, un échec donne une image « réussie ».**
- **Défaut :** le canvas est rendu normalement dans trois cas : serveur absent ou abandonné (image de texte), serveur mort pendant le final (image partielle), ou après un abandon (dernière image de l'ancien mapping, car `ensure_server` sort l.659 sans le recréer).
- **Scénario :** sur une machine de ferme sans Python 3.13, chaque frame écrit un EXR « LANCEMENT DU SERVEUR IMPOSSIBLE » et le job est déclaré réussi.
- **Piste :** en mode bloquant, `get_no_image()`, une erreur au Log et un échec signalé ; ne pas relire un mapping abandonné.

**L-6. `luxcore_layer.cpp:1321-1350` — `wait_final` ignore les `error` du serveur. Vérifié.**
- **Défaut :** la boucle ne sort que sur `done`, sur la mort du serveur, sur une interruption (en interface seulement) ou au garde-fou. Ce garde-fou vaut **6 h** si `halt_time` = 0 (l.1324).
- **Scénario :** le serveur répond `error` au `render` (scène sans lumière, échec de session) mais reste vivant. cnode attend alors 6 h par frame.
- **Piste :** mémoriser le nombre d'erreurs avant la demande, et sortir sur une nouvelle `error` dont le `failed_op` vaut `render`. Le serveur rend aussi `hello_ok.gpu` et des erreurs explicites (`docs/luxcore-serveur.md`, section production ready).

**L-7. `luxcore_layer.cpp:1335`, `:1471` — risque d'écrire l'image d'avant la demande (hypothèse).**
- **Défaut :** la condition `frame > frame_before` peut être vraie tout de suite.
- **Scénario :** en animation batch, `state` vaut encore `done` depuis la frame précédente, et le serveur publie une image interactive après le `end` des éditions et avant de traiter `render`. C'est alors cette image qui est écrite.
- **Nuance côté serveur :** il compte `done` (`done_count`), ce qui limite le risque, mais une image publiée entre-temps reste possible.
- **Piste :** un identifiant de requête dans `render`, renvoyé par `status`.

**L-8. `lux_link.cpp:518-523` ; `luxcore_layer.cpp:1381-1388` — file d'envoi sans borne.**
- **Défaut :** rien ne regroupe les messages par id et rien ne freine l'émetteur.
- **Scénario :** on fait défiler la timeline sur un maillage déformé d'1 M de triangles. Chaque get_image met un `mesh` complet en file ; si le serveur ingère moins vite, la mémoire de Clarisse monte à plusieurs Go.
- **Piste :** remplacer un `mesh` non encore envoyé du même id, et ne pas resynchroniser tant que la file dépasse un seuil.

**L-9. `lux_link.cpp:515-516`, `:681` — longueur de charge tronquée.**
- **Défaut :** la longueur est tronquée à 32 bits, et un `(int)` coupe à 2 Gio.
- **Scénario :** une charge de plus de 4 Gio (≈ 150 M de triangles avec normales et UV, ou plus de 67 M d'instances) désynchronise le flux. Le serveur le détecte (trame illisible → `error` + fermeture), mais l'erreur reste incompréhensible pour l'utilisateur.
- **Piste :** refuser au-delà de 4 Gio avec un message clair.

**L-10. `luxcore_layer.cpp:391-398` contre `:1321-1350` et `:1477-1511` — destruction pendant une évaluation (hypothèse : dépend de ce que Clarisse garantit).**
- **Défaut :** le destructeur ne prend ni `m_sync_mutex` ni `m_canvas_mutex`, et rien n'attend un get_image en cours.
- **Scénario :** en mode Final, l'utilisateur supprime le layer pendant `wait_final`. Le fil d'évaluation continue d'utiliser `m_link` et `this` libérés.
- **Piste :** un compteur atomique d'appels en cours, attendu par le destructeur.

**L-11. `luxcore_layer.cpp:1478-1486`, `:1511` — canvas libéré pendant son utilisation (hypothèse).**
- **Défaut :** le pointeur rendu sort du verrou, puis un appel suivant de même qualité mais de taille différente fait `delete canvas`.
- **Scénario :** si Clarisse lit encore l'ancien canvas à ce moment, c'est une utilisation après libération.
- **Piste :** garder l'ancien canvas un appel de plus, ou vérifier dans le SDK que Clarisse recopie avant l'appel suivant.

### MINEUR

| Réf. | Lieu | Constat | Piste |
|---|---|---|---|
| L-12 | `luxcore_layer.cpp:622` / `:1360` | `on_attribute_change` (fil principal) attend `m_sync_mutex`, tenu pendant un export ou un `stop_server` : changer `render_mode` pendant une relance gèle l'interface plusieurs secondes (sans limite avec L-3). | drapeaux atomiques, ou `try_lock` avec report |
| L-13 | `lux_link.cpp:402` ; `luxcore_layer.cpp:654-656`, `:694` | Tous les layers et toutes les relances écrivent le même `luxcore_server.log` en `CREATE_ALWAYS`. Le second layer efface le journal du premier, et après trois morts le message renvoie à un journal qui ne garde que la dernière tentative. | un nom par layer et par pid, ou ajout en fin |
| L-14 | `lux_link.cpp:401`, `:427-441` | Le handle du journal reste héritable dans `clarisse.exe` (tout autre `CreateProcess` héritant l'emporte). Si la liste de handles échoue, `STARTF_USESTDHANDLES` part sans héritage et les sorties sont perdues. | héritable seulement le temps du `CreateProcess` ; repli explicite |
| L-15 | `lux_link.cpp:323-339`, `:396`, `:603-608` | Le port est choisi puis libéré avant le lancement : un autre processus peut le prendre, et le client lui envoie la scène. Côté serveur : port pris → code 3. | serveur sur port 0, port publié dans le mapping |
| L-16 | `luxcore_layer.cpp:672`, `:1361` | Si `create_shm` échoue au changement de résolution, les salissures sont remises à zéro alors que `m_exported` reste vrai : des éditions sont perdues, sans `set_reason`. | remettre `m_exported` à faux dans ce chemin |
| L-17 | `luxcore_layer.cpp:301-326` (vérifié) | Sans UV ni normales, les indices `vidx` ne sont pas vérifiés (la boucle `p >= npts` est sautée) et les positions NaN partent telles quelles. Atténué côté serveur : indice hors limites → `error` claire, NaN → 0 + `log warn`, mais le maillage est perdu. | vérifier sur tous les chemins |
| L-18 | `luxcore_layer.cpp:1152-1169` | `focal_length` = 0 ou `vertical_aperture` = 0 donne inf/NaN, transformé en 0 par `json_number` : `screen_window [0,0,0,0]` ou fov ramené à 170, sans avertissement. | tester > 0, avertir |
| L-19 | `luxcore_layer.cpp:422-428` / `luxcore_aov_table.h:57-64` (vérifié) | Les groupes de radiance commencent à 1, la table AOV va de 0 à 7 : `lux_light_group_0` est toujours vide, et la 8e lumière n'a pas d'AOV. | aligner, avertir au-delà de 8 |
| L-20 | `lux_link.cpp:240-241`, `:296` | La table AOV du contrat v2.7/v3 n'est **pas implémentée** côté client : beauty lu à 64, mapping de `64 + 2·plan`, pas d'`outputs`. Un serveur v3 qui reçoit `outputs` écrirait la table sur le début du tampon 0. | à l'implémentation : borner `n_aov`, `offset + w·h·canaux·4 ≤ taille` en 64 bits, `canaux ≤ 4`, nom terminé par un zéro |
| L-21 | `luxcore_renderer.cid:5-45`, `:34` ; `luxcore_layer.cpp` (vérifié) | Les réglages de RendererLux (halt_spp, halt_time, caustics, denoise, server_python…) ne sont jamais lus par le layer. La valeur par défaut de `server_python` a des `\` simples (`\\` dans `luxcore_layer.cid:35`) : le chemin risque d'être altéré, selon les règles d'échappement des CID, non vérifiées. | lire le renderer ou retirer les attributs ; doubler les `\` |
| L-22 | `lux_link.cpp:128-135` | Une paire de substitution `😀` est décodée en UTF-8 invalide (affichage du Log seulement). | combiner les paires |

### Bien fait (layer)
- **`read_image` ne fait pas confiance au serveur :**
  - dimensions du client ;
  - `front & 1` ;
  - bornes de construction ;
  - filtre NaN et infinis ;
  - `frame` lu en u64 aligné, volatile, avec barrières.
- **Trames entrantes :** plafond 16 Mo, calcul en 64 bits. Le parseur JSON vérifie ses bornes, sans récursion. 1000 messages au plus en file.
- **Envois :** les envois partiels sont gérés (boucle, morceaux de 1 Mo, rupture détectée).
- **Processus :**
  - Job Object `KILL_ON_JOB_CLOSE` avec `CREATE_SUSPENDED` ;
  - `--parent-pid` ;
  - arrêt par handle, jamais par nom ;
  - liste de handles hérités explicite ;
  - variables `PYTHON*` retirées.
- **Tailles :** en `size_t`, résolution ≤ 0 refusée. Relances bornées (`MAX_RESTARTS`), jamais d'`update_region`.

---

## B. `native/luxcore_materials/`

### MAJEUR (CRITIQUE si l'hypothèse se confirme)

**M-1. `lux_runtime.cpp:195-201` (`changed`), `:92`, `:265-266`, `:507-508`. Vérifié pour l'ordre ; hypothèse pour le cache.**
- **Défaut :** les évaluateurs `OfAttrDynEvaluator` ne sont resynchronisés que dans `changed()`. Or ce callback passe **avant** que Clarisse enregistre la nouvelle valeur, comme l'autrice l'a mesuré (`docs/luxcore-materials.md:228-231`). Le chemin `stale` recalcule les constantes, jamais les évaluateurs.
- **Hypothèse :** les évaluateurs mettent en cache le module texture branché.
- **Scénario :** on branche une texture sur `kd` : l'aperçu garde la constante jusqu'à l'édition suivante. On débranche puis on **supprime** cette texture : l'évaluateur pointe vers un module libéré, et le `eval` suivant lit de la mémoire libérée.
- **Contradiction :** la doc dit la suppression testée sans plantage. Ce test serait à refaire à la loupe.
- **Piste :** resynchroniser après l'enregistrement de la valeur (propagation de dirtiness, ou report sur le fil principal), ou évaluer par la CMA enregistrée.

**M-2. `lux_runtime.cpp:204-235`, appelée depuis `:265-266` (et `TexState::refresh` `:476-491` depuis `:507-508`). Vérifié.**
- **Défaut :** `refresh_constants` s'exécute dans un fil de rendu (`const_cast`). Il réécrit `has_preset`, `preset_col`, `emission_gain`, `file`, `uvscale`, `rotation`…, et appelle `set_is_transparent`/`set_max_transparency`, pendant que d'autres fils lisent ces champs. Le fil principal peut aussi appeler `changed()` en même temps : il y a deux écrivains.
- **Scénario :** on change le preset d'un Metal2 pendant un rendu progressif. Un fil met `has_preset = false` (l.218) avant de relire le preset ; un autre ombre pendant ce temps avec la couleur n/k. Des tuiles sortent de la mauvaise couleur, et le masque de transparence bascule en pleine image.
- **Piste :** calculer dans une struct locale puis publier d'un coup (pointeur atomique ou mutex court) ; `set_is_transparent` seulement depuis le fil principal.

**M-3. `lux_runtime.cpp:201`, `:265` (textures `:474`, `:507`) — drapeau `stale` consommé trop tôt (hypothèse : les rendus ne sont pas arrêtés avant l'enregistrement).**
- **Défaut :** un fil de rendu qui consomme `stale` entre le callback et l'enregistrement relit l'**ancienne** valeur et remet le drapeau à faux. La nouvelle valeur n'est alors jamais prise. Par ailleurs, `get_string()` (l.222, l.479) lit une `CoreString` en cours de réassignation.
- **Scénario :** on change `file` d'un imagemap pendant un rendu Image View : l'ancienne image reste, avec un plantage possible sur la chaîne.
- **Piste :** comparer à la valeur précédente avant d'éteindre le drapeau, ou réarmer sur la propagation de dirtiness.

**M-4. `lux_runtime.cpp:209-216` — transparence calculée avec l'ancienne valeur. Vérifié.**
- **Défaut :** `is_transparent` est consulté par le moteur **avant** d'ombrer, alors que la correction n'arrive qu'au premier `shade`.
- **Scénario :** on passe `transparency__front` à 0,5, ou on y branche une découpe : l'objet reste opaque pour le passage en cours.
- **Piste :** déclarer transparent dès que cet attribut change, et ne revenir à opaque qu'au rafraîchissement suivant.

### MINEUR

| Réf. | Lieu | Constat | Piste |
|---|---|---|---|
| M-5 | `lux_runtime.cpp:679`, `:243` | Les garde-fous limitent la profondeur (32 textures, 8 matériaux), pas le nombre d'évaluations. 25 `LuxTextureAdd` en chaîne avec `texture1 = texture2 = précédent` donnent environ 33 M d'évaluations par échantillon : l'Image View fige. | budget d'évaluations par échantillon (`thread_local`) |
| M-6 | `lux_runtime.cpp:360`, `:664`, `:702` | `std::map::operator[]` sert à consulter, donc insère en cas d'absence. Course possible si un autre fil crée un objet ; callback de base sauté en silence. | `find()` sur une map figée |
| M-7 | `lux_runtime.cpp:529-532` | `file_bad` reste collé : un fichier lu trop tôt (réseau, écriture en cours) donne du magenta jusqu'à l'édition suivante. | réessayer au rendu suivant |
| M-8 | `lux_registry.cpp:430` ; `lux_runtime.cpp:467` | Le slot `file` de l'imagemap lie un évaluateur numérique à un attribut chaîne. Il n'est jamais évalué aujourd'hui, mais c'est un piège pour une future recette (pointeur d'évaluation nul). `generate.py` ne valide pas les slots. | `nullptr` pour ce slot ; validation au générateur |
| M-9 | `lux_runtime.cpp:394`, `:541`, `:545`, `:553`, `:563`, `:620` | Conversions float → int sans borne : comportement indéfini pour NaN ou hors de l'intervalle int (`noisesize = 0` → `p·1e4`, objet loin de l'origine, `uvscale` énorme). | `fmod` sur la période, ou clamp à ±2^30 |
| M-10 | `lux_runtime.cpp:97`, `:103` | Le booléen de `ev.eval` est ignoré : un échec rend 0 au lieu de la valeur `def` (imagemap noir pour un `gain` non évaluable). | `if (!ev.eval(...)) return def;` |
| M-11 | `lux_registry.cpp:446` ; `lux_runtime.cpp:557-558` | `BlenderMarble` lit `noisesize` comme une fréquence (sens inversé par rapport à `BNOISE`/`WOOD`) : l'aperçu s'affine quand LuxCore grossit. | inverser ou kind dédié |
| M-12 | `lux_runtime.cpp:213`, `:233`, `:486-490` | `uvscale`, `uvdelta`, `rotation`, `emission__gain`, `transparency__front` sont animables mais mis en cache à la page courante : figés en séquence si `on_attribute_change` ne passe pas à chaque frame (hypothèse). | lire via l'évaluateur au temps du `CtxEval` |
| M-13 | `module_material.h:108-114` via `lux_runtime.cpp:250` | `shade_basic` n'est pas testé nul pour un matériau tiers (OSL…) référencé par `LuxMaterialMix` (hypothèse). | tester le callback avant l'appel |
| M-14 | `docs/luxcore-materials.md:66-68` ; contrat §v2.2 | `@unlinked` n'est pas défini pour une texture **native** branchée non traduisible : risque d'envoyer la constante (1,1,1) à `metal2.fresnel`, qu'ensuite LuxCore refuse. Les tableaux `double[2]`/`double[16]` ne sont pas encore au §v2.2. | préciser la règle au contrat |

### Bien fait (matériaux)
- **Sorties et calculs :**
  - `sane()` élimine NaN et inf en sortie ;
  - divisions protégées ;
  - `fbm` borné à 1..10 octaves ;
  - tailles plancher sur brick et les bruits.
- **Pointeurs :** les pointeurs nuls des attributs, modules, références et du rayon sont testés, avec des recettes de repli.
- **Mémoire :** aucune allocation par évaluation ; un seul callback par classe, comme le SDK.
- **Générateur :** source unique, 79 classes cohérentes avec leur base et leur mapping. `.`→`__` ne crée aucune collision. Chaînes des `.cid` échappées.
- **JSON :** `json_escape` côté layer gère `\\`, `"` et les caractères de contrôle.

---

## Ce qui reste à vérifier dans Clarisse (et non par lecture)
- **Modèle de fils :** get_image concurrents entre qualités ? `destroy_module` attend-il les évaluations ? Les rendus sont-ils suspendus pendant l'enregistrement d'un attribut ? Les constats L-1 (partie get_image), L-10, L-11, M-2 et M-3 en dépendent.
- **`resync_attribute` (compilé) :** met-il en cache le module texture ? M-1 en dépend.
- **Sémantique de `get_visible_window()` :** largeur/hauteur ou coin opposé ?
- **Règles d'échappement** des chaînes dans les `.cid` (L-21).
- **Traduction JSON des nodes `Lux*` côté layer :** pas encore écrite au moment de la revue, donc vérifiable seulement au niveau de la spécification.
