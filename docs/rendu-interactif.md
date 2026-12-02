# Rendu interactif d'un moteur externe dans l'Image View — la sonde `LayerProbe`

Sonde du 2026-12-02. Question tranchée : **un layer custom peut-il servir de
fenêtre à un moteur de rendu externe (le futur LuxCore, dans un autre
processus) dans l'Image View de Clarisse**, avec (a) une image qui s'affine
toute seule pendant qu'elle converge et (b) un layer qui sait quand la scène
change ? Aucun LuxCore ici : un fil de fond simule le moteur.

Code : `native/layer_probe/` · banc : `native/tests/run_layer_probe.py` +
`native/tests/layer_probe_check.py` · scène d'essai pour Clarisse ouvert :
`native/tests/make_layer_probe_scene.py`.

---

## 0. Verdict

| | Statut |
|---|---|
| Dériver un layer de `LayerScene`, le charger, le créer dans une image | **prouvé** (cnode) |
| `cb_get_image` rend une image de la bonne taille, écrite sur disque | **prouvé** (cnode, 320×180, EXR relus) |
| Le layer reçoit les changements : objet observé déplacé, caméra déplacée, attribut de géométrie, ses propres réglages | **prouvé** (cnode, journal ci-dessous) |
| Chaque changement relance le moteur de zéro, l'image suivante le montre | **prouvé** (le disque suit l'objet, la teinte change) |
| Rafraîchissement **sans intervention** : un minuteur de l'application resalit le layer à chaque passe, l'image est redemandée et s'affine | **prouvé** jusqu'à « l'image est sale et se recalcule » (cnode, 6 resalissures en 2,5 s, bruit RMS 0,46 → 0,19) |
| Que l'**Image View** redemande l'image quand elle est resalie | **non vérifiable sans interface** — procédure §5 |
| Rafraîchissement **dans** une évaluation (`update_region`, la voie du Layer 3D) | **a fait planter Clarisse** au premier essai (régions trop grandes pour l'Image View, §5 bis) ; corrigé par tuiles de 64×64, **non revérifié sous interface** |

Les deux voies de rafraîchissement sont branchées, au choix par l'attribut
`refresh_mode`. **Par défaut : la voie 1** (resalissure par minuteur), qui
n'emprunte pas le chemin `update_region` qui a planté. Un essai dans Clarisse
ouvert dira si elle suffit ; la voie 0 corrigée reste à essayer ensuite.

---

## 1. Pourquoi `LayerScene` et pas `Layer`

`Layer` et `LayerScene` sont dérivables ; `Layer3d` ne l'est pas. Revérifié
par sonde `cmagen` ce jour (règle corrigée de `docs/sdk-clarisse.md` §1 :
`layer.dll` et `layer_scene.dll` existent dans `module/`, `Layer3d` vit dans
`layer_builtin.dll`) :

```
class "SondeLayer"      "Layer"      {}  -> .cma produit
class "SondeLayerScene" "LayerScene" {}  -> .cma produit
class "SondeLayer3d"    "Layer3d"    {}  -> error: OfClassFactory.add: Failed to create class
```

Le §1 de `moteur-gpu.md` (« Layer3d non dérivable ») reste donc juste, mais
pour la bonne raison maintenant : ce n'est pas l'abstraction, c'est le nom de
la DLL.

`LayerScene` apporte gratuitement ce qu'un moteur externe devra de toute façon
lire, et surtout **le câblage de dépendances** qui fait remonter les
changements de la scène jusqu'au layer :

- `active_camera`, `renderer`, et les groupes `geometries` / `lights` avec
  leurs références cachées `__geometries__` / `__lights__` déclarées
  `input "shading" "motion" "parenting" "geometry"` + `dirtiness_pass_through`
  (CID de `LayerScene`, extrait de la doc de référence) ;
- `get_camera()`, `get_scene_objects()`, `get_lights()`
  (`module_layer_scene.h:19-51`), `on_geometries_change`
  (`module_layer_scene.h:91`).

Partir de `Layer` aurait obligé à redéclarer tout ça à la main.

---

## 2. Ce qui a été vérifié dans les en-têtes et les binaires

En-têtes du SDK reconstruit, `J:\Clarisse-SDK\include\`. **[B]** = lu dans le
code machine de Clarisse (`dumpbin /disasm`, appels d'import résolus par la
table d'adresses), quand l'en-tête ne dit pas tout.

### Le point d'entrée

- `module/module_layer.h:44-45` — `typedef const ImageCanvas *(*GetImageCallback)(OfObject&, const ModuleImageQuality::Level&, const GMathVec4f*)` ; `cb_get_image`.
- `module/module_layer.h:210` — `ModuleLayer::get_source_image` (protégé, virtuel). **[B]** `ix_module.dll` RVA `0x119340` : son corps finit par `jmp [callbacks+0x170]`, c'est-à-dire **un saut vers `cb_get_image`**. Enregistrer le callback suffit.
- **Propriété du canvas rendu [B]** — `ModuleLayer::prepare_source_image` (RVA `0x11ABB0`) appelle `create_pyramid_image` (vtable +0x170), puis `get_source_image` (vtable +0x168), puis compare le pointeur rendu au canvas de la pyramide (`0x11ACA3`) : identique → rien n'est recopié ; sinon → `ImageCanvas::create_from` / `resize` / `ImageMap::fill_from`. **Aucune destruction** du pointeur rendu : le canvas reste au module, qui le garde et le réutilise.
- `image/image_map.h:256` — `ImageMap::fill_from_buffer_rgba(region, float*)` ; la doc Doxygen précise le format : plans séparés R, G, B, A de `region[2]*region[3]` flottants.
- `image/image_canvas.h:37` (constructeur w, h, canaux), `:169` `get_image()`, `image/image_handle.h:64` (`operator*` → `ImageCanvas*`).
- `module/module_layer.h:65-67` — `get_width()` / `get_height()` du layer.

### Le rafraîchissement dans une évaluation (voie 0)

- `module/module_layer.h:103-111` — `start_progress(quality)`, `stop_progress(ImageHandle*)`, `update_region(region, set_progress, progress)`, `bucket_render_start/end(region, thread_id)`.
- `module/module_layer.h:158` — `get_pyramid_source_image(quality)` : **inline** dans l'en-tête reconstruit, donc compilée chez nous elle lirait `m_source_pyramid` à un offset non garanti. Elle est aussi **exportée** (`ix_module.dll` RVA `0xCB160`) : la sonde appelle le vrai corps par `GetProcAddress`.
- **Le protocole du Layer 3D [B]** — `layer_builtin.dll` importe de `ix_module.dll` exactement : `get_pyramid_source_image`, `start_progress`, `stop_progress`, `update_region`, `bucket_render_start`, `bucket_render_end`, `get_parent_image`, `get_width`, `get_height`. Le Layer 3D écrit donc **dans le canvas de la pyramide** et signale ses tuiles par `update_region`. La sonde fait pareil.
- **[B]** `ModuleLayer::update_region` (RVA `0x11C100`) → `ModuleImage::update_region` (`module/module_image.h:307`, RVA `0x109440`) → `ImageProgress::update_region` sur `m_image_progress`, **sans tester sa nullité** (`0xCF410`). Et `ModuleLayer::start_progress` (RVA `0x11B970`) ne fait rien si `AppBase::get_type() != TYPE_GUI` (`app_base/app_base.h:67-72, 184`). Conséquence mesurée : **dans cnode, `update_region` plante** (`EXCEPTION_ACCESS_VIOLATION`). La sonde ne l'appelle qu'en `TYPE_GUI`.
- `module/module_image.h:317` — `add_draw_region_callback` : c'est par là que l'Image View s'abonne aux régions signalées. Côté vue, donc hors de notre portée.
- **[B] Limite côté vue : une région signalée ne doit pas dépasser 4096 pixels** (64×64). Le masque de couverture de l'Image View est un tampon de pile de 4 Ko (`widget_image_view.dll` RVA `0x713DC`, `0x7154D`). Dépasser fait planter `clarisse.exe` — c'est arrivé, §5 bis.

### Le rafraîchissement par resalissure (voie 1)

- `app_base/app_base.h:60` — `typedef void (*AppCallback)(void *)`.
- `app_base/app_base.h:327-331` — `add_to_event_loop`, `add_timer(ms, cb, data, update)`, `repeat_timer(ms, cb, data)`, `remove_timer(cb, data)`, virtuels, réimplémentés par `AppObject` (`app/app_object.h:245-249`). Accessibles depuis un module par `OfModule::get_application()` (`of/of_module.h:57`).
- **Sémantique mesurée** : `add_timer` est **à un coup** ; le callback doit se réarmer par `repeat_timer` (c'est `Fl::add_timeout` / `Fl::repeat_timeout`). Un `repeat_timer` appelé une fois hors callback ne donne qu'un tic.
- `module/module_layer.h:115` — `dirty_layer(dirty_source)`. **[B]** RVA `0x118160` : salit la pyramide du layer et remet à zéro le compteur de progression de l'image parente, **sans rien propager** — seul, il ne prévient personne.
- `of/of_object.h:224` — `OfObject::propagate_dirtiness(dirtiness, flags, attr)` : pousse une salissure dans le graphe, l'image parente l'apprend. `of/of_attr.h:284` — `DIRTINESS_IMAGE = 1 << 11`.

### Être prévenu des changements de la scène

- `of/of_module.h:80` / `module/module_layer_scene.h:93` — `on_attribute_change(attr, dirtiness, flags)`, surchargé ; `module/module_layer_scene.h:91` — `on_geometries_change`.
- `of/of_attr.h:262-301` — les bits de salissure (`MOTION_TRANSLATE = 1`, `GEOMETRY = 0x600`, `IMAGE = 0x800`, `ALL = 0x3fff`) et les drapeaux (`DESERIALIZE = 2`, `GRAPH = 4`).
- Une référence déclarée avec `input "motion" "geometry" "shading" "parenting"` dans le CID (notre `watched_object`) reçoit les salissures de l'objet visé — même mécanisme que `docs/sdk-clarisse.md` §3.
- `app_base/app_base.h:200-201` — `must_stop_evaluation()`, `is_evaluation_interrupted()` : la boucle progressive les consulte pour rendre la main.

---

## 3. Ce qui est prouvé dans cnode

`python native/tests/run_layer_probe.py` → **5 verdicts, 0 échec**. Le banc
charge tous les modules de `native/build`, monte caméra + sphère + image
320×180 + layer `LayerProbe`, et regarde.

Mode 0, évaluation progressive (8 passes de 20 ms) :

```
[LayerProbe] ... : moteur (re)lance 320x180, 8 passes de 20 ms, disque en (0.5, 0.5)
[LayerProbe] ... : evaluation progressive QUALITY_FULL 320x180 dans le canvas de la pyramide (sans interface : update_region saute)
[LayerProbe] ... : passe 1/8 ecrite, bruit RMS 0.462
[LayerProbe] ... : passe 8/8 ecrite, bruit RMS 0.163
PROBE| mode0_initial : taille (320, 180), fichiers ['mode0_initial.exr']
```

Changements faits par le script, tels que le layer les reçoit :

```
ball.translate[0] = 1   -> changement #39 attribut 'watched_object' -> build://project/ball salissure=0x1
                           changement #40 attribut '__geometries__' -> ...__context_objects__ salissure=0x1
                           on_geometries_change '__geometries__' salissure=1
cam.translate[1] = 0.5  -> changement #41 attribut 'active_camera' -> build://project/cam salissure=0x1
                           changement #42 attribut '__geometries__' ... salissure=0x1
ball.radius = 0.5       -> changement #43 attribut 'watched_object' -> build://project/ball salissure=0x7ff
                           changement #44 attribut '__lights__' ... salissure=0x20
                           changement #45 attribut '__geometries__' ... salissure=0x7ff
max_passes = 6          -> changement #46 attribut 'max_passes' salissure=0x800
```

L'image recalculée ensuite a son disque à x = 0,75 (l'objet a bougé d'une
unité) et une autre teinte de fond : le moteur est bien reparti de zéro sur la
nouvelle scène (`native/build/layer_probe_out/mode0_*.exr`).

Mode 1, le minuteur seul (6 passes de 150 ms, le script ne fait qu'attendre
et recalculer quand l'image se dit sale) :

```
[LayerProbe] ... : minuteur, passe 1/6 -> layer resali (1 fois, 32 tics)
[LayerProbe] ... : image instantanee QUALITY_FULL 320x180, passe 1/6, bruit RMS 0.460
[LayerProbe] ... : image instantanee QUALITY_FULL 320x180, passe 2/6, bruit RMS 0.326
...
[LayerProbe] ... : image instantanee QUALITY_FULL 320x180, passe 6/6, bruit RMS 0.188
PROBE| mode 1 : l'image s'est resalie seule 6 fois en 2,5 s
```

Le bruit RMS (écart au motif sans bruit) décroît en 1/√passes : c'est la
signature d'un rendu progressif.

### Pièges trouvés en route — tous mesurés

1. **`update_region` plante hors interface** (§2). Le Layer 3D, lui, rend
   dans cnode : il doit garder le même test de type d'application.
2. **Changer un attribut propre au layer ne salit pas sa source.** L'image se
   recompose depuis l'ancienne source (« Computed in 0.001s ») sans rappeler
   `cb_get_image`. Il faut appeler `ModuleLayer::dirty_layer(true)` soi-même
   dans `on_attribute_change`.
3. **`propagate_dirtiness` avec `attr` nul tue cnode sans un mot** : la
   salissure revient dans `on_attribute_change` avec une référence nulle. On
   lui passe un vrai attribut du layer.
4. **`add_timer` est à un coup** (§2).
5. **Créer un layer déclenche une rafale de `on_attribute_change`** — un par
   attribut, sans le drapeau `DESERIALIZE`. La sonde ne journalise qu'après la
   première demande d'image.
6. `AppBase::get_type` vit dans `ix_app_base.dll`, que `build.py` ne lie pas :
   la sonde le prend par `GetProcAddress` plutôt que d'ajouter une
   bibliothèque à tous les modules.
7. Côté script : `resolution_multiplier` de l'image est un **preset**
   (`"2"` = 100 %, `"1"` = 50 %), pas un facteur ; et `resolution` est
   `read_only` tant que `resolution_mode` ne vaut pas `1`.

---

## 4. Ce qui ne peut se vérifier qu'en interactif

- **Que l'Image View redemande l'image** quand le minuteur la resalit (voie 1).
  Dans cnode, c'est le script qui joue la vue.
- **Que `update_region` affiche les passes pendant l'évaluation** (voie 0).
  Les appels de progression sont neutres hors `TYPE_GUI`.
- **Que `must_stop_evaluation()` / `is_evaluation_interrupted()` tombent sur
  la bonne entrée de vtable.** Ce sont des virtuels de l'en-tête reconstruit ;
  dans cnode ils rendent faux sans planter, ce qui ne prouve pas que ce soit
  la bonne fonction.
- Que la boucle progressive (jusqu'à 6,4 s par défaut) ne gèle pas
  l'interface : elle tourne dans un fil d'évaluation, en principe.
- Que le menu « New Layer » du Layer Editor propose `LayerProbe` (les layers
  livrés n'ont pas de `category` ; non vérifié). D'où le script de scène.

---

## 5. Procédure d'essai pour Romain, dans Clarisse ouvert

*(Révisée le 2026-12-02 après le plantage du premier essai, §5 bis.)*

**Avant tout : enregistrer la scène en cours.** C'est une sonde, un plantage
de Clarisse n'est pas exclu.

**Journal de secours** : chaque ligne `[LayerProbe]` est aussi écrite, et
vidée sur disque aussitôt, dans
`%APPDATA%\Isotropix\Clarisse\layer_probe.log`
(`C:\Users\Anon\AppData\Roaming\Isotropix\Clarisse\layer_probe.log`). Si
Clarisse plante, la dernière ligne de ce fichier dit où l'on en était.

### Charger

1. **Relancer Clarisse** si elle tournait déjà (une classe n'est pas chargée à
   chaud — c'est indispensable ici : l'ancienne `layer_probe.dll` est celle
   qui plantait). Le chargement automatique ne dépend pas du raccourci : il
   vient de `clarisse.env` (`CLARISSE_STARTUP_SCRIPT` →
   `clarisse_add_startup.py` → `scan_modules` sur
   `C:\Users\Anon\Desktop\ClarisseAdd\native\build`), donc n'importe quel
   lancement de Clarisse iFX 5.0 le fait. *(Aucun raccourci nommé « Clarisse
   iFX 5.0 SP14 (ClarisseAdd) » n'a été trouvé ni sur le bureau ni dans le
   menu Démarrer de cette machine ; le menu Démarrer convient.)*
2. Contrôle : la dernière ligne de
   `%APPDATA%\Isotropix\Clarisse\clarisse_add.log` doit citer
   `layer_probe.dll` dans « classe(s) native(s) déclarée(s) depuis … ».

### Monter la scène d'essai

3. Ouvrir le **Script Editor**, **ouvrir** le fichier
   `C:\Users\Anon\Desktop\ClarisseAdd\native\tests\make_layer_probe_scene.py`,
   puis **l'exécuter** (bouton Run/Execute). Rien à taper.
   Il crée `probe_camera`, `probe_ball` et `probe_image` (640×360) dont le
   layer `LayerProbe` regarde la caméra et la sphère. Le log dit
   « LayerProbe : scène d'essai prête ».
   *(Alternative à essayer : Layer Editor → bouton « New Layer » → chercher
   « LayerProbe ». S'il n'y figure pas, c'est l'information.)*
4. Ouvrir la fenêtre **Log** pour voir les lignes `[LayerProbe]`.
5. Afficher **`probe_image` dans l'Image View**.

L'ordre des essais a changé : on commence par la voie 1, **désormais le
réglage par défaut**, qui n'appelle jamais `update_region`.

### Essai A — voie 1, « Réévaluation à chaque passe » (réglage par défaut)

Ce qu'il faut voir **si ça marche** : un fond dégradé à damier et un disque
jaune au centre, **très bruités au début, qui se nettoient en ~6 s** (64
passes de 100 ms) : l'image se met à jour **une dizaine de fois par seconde
sans qu'on touche à rien**. Le log dit « minuteur, passe 8/64 -> layer resali
… » et « image instantanee QUALITY_FULL 640x360, passe …, bruit RMS … ».

**Si ça échoue**, noter lequel :
- le log dit « minuteur … resali » mais l'Image View ne bouge pas → la vue
  n'écoute pas cette salissure-là ;
- l'image apparaît propre d'emblée ou jamais → noter les dernières lignes ;
- Clarisse plante → dernière ligne de `layer_probe.log`.

### Essai B — les changements de scène

6. Sélectionner `probe_ball` et la **déplacer en X** dans la vue 3D.
   **Si ça marche** : le log écrit
   `changement #… attribut 'watched_object' -> …probe_ball salissure=0x1`,
   l'image **repart bruitée**, le disque s'est **décalé vers la droite**, la
   teinte du fond a changé.
7. Déplacer **`probe_camera`** : ligne `attribut 'active_camera' -> …probe_camera`.
8. Changer le **rayon** de la sphère : `salissure=0x7ff`.
   **Si ça échoue** : aucune ligne `changement` alors que la vue 3D bouge.

### Essai C — voie 0, « Progressif dans l'évaluation » (corrigée, à risque)

**Enregistrer avant.** C'est la voie qui a planté ; elle est corrigée (§5 bis)
mais le correctif ne peut pas se vérifier hors interface.

9. Dans l'Attribute Editor du layer (`probe_image` → layer `layer_probe`),
   groupe *probe*, passer **Refresh Mode** à « Progressif dans l'évaluation ».
   **Si ça marche** : même image qui se nettoie, mais **pendant une seule
   évaluation**, la barre de progression avançant. Le log dit « évaluation
   progressive … (interface : update_region actif) », « première passe,
   update_region en tuiles de 64 px », « première passe signalée (60
   tuiles) », puis « passe 8/64 … » jusqu'à « fin d'évaluation ».
   **Si ça échoue** :
   - plantage → si la dernière ligne de `layer_probe.log` est « première
     passe, update_region en tuiles… » sans « première passe signalée », la
     cause n'est pas (seulement) la taille des régions ;
   - l'image apparaît **d'un coup** à la fin → `update_region` n'affiche pas
     en cours d'évaluation ;
   - « évaluation interrompue par Clarisse à la passe 0 » à chaque fois →
     `must_stop_evaluation` tombe sur une mauvaise entrée de vtable ;
   - l'interface gèle → l'évaluation n'est pas dans un fil.
10. Refaire l'essai B dans ce mode.

Pour ralentir et mieux voir : `pass_delay_ms` à 300–500. Pour un essai court :
`max_passes` à 16.

**À rapporter** : pour A et C, « s'affine tout seul / d'un coup / jamais », et
la fin de `layer_probe.log` en cas de doute ou de plantage.

## 5 bis. Le plantage du premier essai (2026-12-02, 11:35)

**Symptôme.** `clarisse.exe` meurt en `EXCEPTION_ACCESS_VIOLATION` à
l'affichage de `probe_image` dans l'Image View, essai voie 0, avant tout
déplacement. Pile : pilote NVIDIA ← `glTexSubImage2D` ←
`widget_image_view.dll +0x71553` ← paint du `GuiGlWidget`, fil principal.

**Cause — certitude élevée, lue dans le binaire [B].** La fonction de
`widget_image_view.dll` à RVA `0x71370` vide la file des régions que
`update_region` lui envoie. Pour chaque région `{données, x, y, w, h}` elle
téléverse les quatre plans RGBA (copie au tas, bien dimensionnée), puis un
**masque de couverture** : `memset(pile+0x50, 0xFF, 0x1000)` (`0x713DC`), puis
`glTexSubImage2D(…, x, y, w, h, GL_RED, GL_UNSIGNED_BYTE, pile+0x50)`
(`0x7154D`, alignement 1). Le tampon fait **4096 octets** ; le pilote en lit
**w×h**. La vue suppose donc des régions de **64×64 pixels au plus** — la
taille des buckets du Layer 3D, qui ne la dépasse jamais. La sonde signalait
l'image entière : 640×360 = 230 400 octets lus depuis un tampon de pile de
4 Ko, le pilote sort de la pile du fil principal et plante. L'adresse de
retour de la pile (`+0x71553`) est exactement l'instruction qui suit ce
second `glTexSubImage2D`.

**Correctif.** (1) La voie 0 n'appelle plus `update_region` que par **tuiles
de 64×64 au plus** (60 tuiles pour 640×360), avec la progression explicite.
Les `bucket_render_start/end` (surlignage seul) sont retirés. (2) **La voie 1
devient le réglage par défaut** : elle n'emprunte pas ce chemin du tout.
(3) Journal fichier `layer_probe.log`, vidé ligne à ligne.

**Ce qui reste non prouvé.** Le correctif de la voie 0 ne peut s'exercer que
sous interface (`update_region` est sauté dans cnode, §3). Le banc cnode reste
vert (5/5) après correctif.

**Leçon pour LuxCore.** Un moteur externe qui pousse ses passes dans l'Image
View par `update_region` doit les découper en tuiles de ≤ 4096 pixels, quelle
que soit la taille de ce qu'il a reçu.

---


## 6. Risques pour la suite (LuxCore)

- **On sait QUE la scène a changé, pas QUOI.** Le déplacement d'une
  géométrie quelconque arrive comme une salissure sur `__geometries__` (le
  groupe entier), sans le nom de l'objet. Seule une référence nommée
  (`watched_object`) dit qui. Pour des mises à jour incrémentales de LuxCore
  (ne renvoyer que l'objet bougé), il faudra comparer la scène à la
  précédente (transformations de `get_scene_objects()`) ou poser des
  observateurs par objet. Le type de salissure (`MOTION` seul vs `GEOMETRY`,
  `SHADING`) suffit déjà à distinguer « déplacer » de « réexporter ».
- **En-tête reconstruit = vtable supposée.** `on_attribute_change`,
  `on_geometries_change`, `module_constructor` tombent juste (prouvé : ils
  sont appelés avec les bons arguments). `must_stop_evaluation` n'est pas
  prouvé (§4). Toute méthode `inline` qui lit un membre privé est suspecte :
  passer par l'export (`GetProcAddress`), comme pour
  `get_pyramid_source_image`.
- **La voie 0 bloque un fil d'évaluation** pendant toute la convergence. C'est
  ce que fait le Layer 3D, mais un rendu LuxCore de plusieurs minutes doit
  rendre la main proprement (scène changée, arrêt demandé) — la boucle de la
  sonde le fait toutes les 250 ms au plus.
- **La voie 1 resalit le graphe à chaque passe.** À surveiller en interactif :
  effets sur l'historique, sur les autres vues de l'image, sur le coût de
  recomposition à grande résolution.
- **Qualités réduites.** L'Image View demande aussi les qualités 1/16 à 1/2 ;
  la sonde ne bloque que sur la pleine qualité et rend l'état courant pour les
  autres. Si la vue ne demande jamais la pleine qualité (zoom arrière), la
  voie 0 ne progresse pas : à observer.
- **Aucun transfert inter-processus testé.** Le moteur simulé est dans le même
  processus ; la copie d'un tampon venant de LuxCore (mémoire partagée,
  socket) n'est pas couverte.

---

## 7. Fichiers

| | |
|---|---|
| `native/layer_probe/layer_probe.cid` | la classe `LayerProbe` (base `LayerScene`) et ses 5 réglages |
| `native/layer_probe/layer_probe.cpp` | module, faux moteur, deux voies de rafraîchissement |
| `native/tests/layer_probe_check.py` | script cnode, 5 verdicts |
| `native/tests/run_layer_probe.py` | lanceur du banc ; sorties dans `native/build/layer_probe_out/` |
| `native/tests/make_layer_probe_scene.py` | scène d'essai pour Clarisse ouvert |

`build.py` n'a pas été modifié.

### État de `native/build` au 2026-12-02

Le dépôt venait d'être recloné : `native/build` n'existait pas, Clarisse
aurait démarré sans aucun module natif. Reconstruits : `bokeh`,
`bokeh_camera`, `cable_field`, `chroma`, `cloth_panel`, `curve_deform`,
`curve_points`, `face_select`, `hello`, `pen`, `qwen_test`, `sdf`, `select`,
`tube`, `web`, et `layer_probe`. Contrôle de chargement `tests/run.py` vert
sur `hello`, `bokeh`, `web`.

**`mirror` ne compile plus** depuis le commit `54020fd` (« V2 ») :
`vnorm`, `vsub`, `vdot`, `vscale` introuvables et `CoreArray::data`
inexistant (`mirror.cpp:255, 353, 355, 429-430`) — un en-tête d'aide n'a
manifestement pas été commité. `mirror.dll` est donc absent : la node
GeometryMirror manquera au prochain lancement tant que ce n'est pas réparé.

---

## 7. Résultat de l'essai dans Clarisse ouvert (2026-12-02, 11:40-11:48)

Fait par Romain après le correctif `b034afc`. **Tout marche, sans plantage.**

- **Voie 1 (minuteur, défaut)** : l'image s'affine seule dans l'Image View.
- **Changements de scène** : 244 déplacements de `probe_ball` (vus en
  `watched_object` et `__geometries__`), la caméra (`active_camera`), une
  lumière (`__lights__`) ; l'image repart à chaque fois.
- **Voie 0 (progressif en tuiles 64x64)** : 64 passes en 12,9 s à 1920x1080,
  bruit RMS 0,33 -> 0,058, affichage en cours d'évaluation.
- **`must_stop_evaluation` tombe sur la bonne entrée de vtable** : « évaluation
  interrompue par Clarisse à la passe 8 » quand la scène change pendant
  l'évaluation, puis reprise.

Journal complet : `%APPDATA%\Isotropix\Clarisse\layer_probe.log`.
Le côté Clarisse du pont interactif est donc établi ; le reste du risque est
dans le transfert entre processus et la traduction de scène vers LuxCore.
