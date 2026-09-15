# Les outils de texturing, et ce qui les rend viables

> Recherche menée le 15 septembre 2026 par un agent dédié, sur documentation
> constructeur (Adobe/Substance, Foundry/Mari, SideFX, Autodesk, Khronos, ASWF)
> et sur des retours d'artistes et de responsables de pipeline. Le corps du
> document commence à la section 0 et n'a pas été retouché. Il marque lui-même
> **(V)** ce qui est vérifié avec son URL et **(INT)** ce qui est son
> interprétation — c'est une distinction à respecter en le lisant.
>
> **Réserve importante** : `clarissewiki.com` était injoignable pendant toute
> la recherche. Tout ce que ce document dit de Clarisse vient de sources
> indirectes. L'autorité sur ce point, c'est l'inventaire mesuré en local, pas
> cette page-ci.

## Les huit points qui décident de ce qu'on construit

**1. Le verrou n'est pas une liste de nodes, c'est un contexte d'évaluation.**
Un graphe de shading est évalué **par point de shading**, isolément : il ne
connaît pas ses voisins. Donc il ne peut ni flouter, ni propager une distance,
ni identifier un îlot — et aucune quantité de nodes ajoutés n'y changera rien.
Ce n'est pas une opinion : **MaterialX le dit dans sa propre spécification**,
en classant blur, heighttonormal et ambientocclusion en « nodes de convolution »
non implémentables dans une application de ray tracing, et Karma refuse
effectivement `mtlxblur`. Substance travaille sur un **raster à résolution
déclarée** ; c'est de là que viennent le flood fill, le slope blur et le
distance, et de nulle part ailleurs.

**La bonne question pour nous n'est donc pas « comment ajouter des nodes de
texturing au graphe de shading », c'est « comment obtenir un contexte
d'évaluation en espace UV, à résolution déclarée ». Et Clarisse en a déjà un :
le bake du Layer 3D.** Une fois ce point acquis, les opérateurs manquants
deviennent de simples filtres raster.

**2. Il n'y a aucune magie dans les générateurs.** Les vingt-et-un générateurs
de Painter sont tous, sans exception, des fonctions de **(courbure, occlusion,
position, normale monde, épaisseur) × un bruit × une courbe de remap**. C'est
tout. La conséquence est directe : **le substrat vaut plus que les générateurs**,
et il faut le construire en premier. Sans lui, un masque « intelligent » n'existe
pas ; avec lui, quatre-vingts pour cent du pouvoir de Painter se reproduit avec
des nodes que Clarisse a déjà.

**3. La courbure en attribut coûte cent fois moins cher que la courbure en
map, et couvre l'essentiel.** Une map n'existe que pour découpler la résolution
du signal de celle du maillage. Si le maillage est dense, **l'attribut EST le
masque** : pas de cage, pas de lancer de rayons, pas d'UV, pas de dépliure. Deux
flottants par point — convexité et concavité **séparées**, comme le font
Marmoset et Houdini Labs, parce que ce sont deux masques différents (l'usure
d'arête et la crasse de creux) et que les fondre dans un seul canal signé oblige
à les re-séparer à chaque usage. C'est de très loin le meilleur rapport
travail/résultat de tout le dossier, et c'est exactement le genre de chose qu'un
module C++ à nous sait déjà faire.

**4. Le flood fill est la brique qui manque le plus, et on sous-estime
pourquoi.** Il convertit « des pixels blancs » en **objets numérotés**. Une fois
qu'une région a une identité, on lui attribue n'importe quoi : une couleur, une
rugosité, un gradient incliné, un décalage de motif. Sans lui, chaque brique a la
même couleur et chaque planche la même rugosité — et c'est précisément la
différence entre un mur de briques en image de synthèse et un mur de briques.
Formulé autrement : **il fait passer le traitement du pixel à la région**, ce
qui est une abstraction d'un cran au-dessus, et c'est pour ça qu'aucun graphe de
shading ne l'a.

**5. La hauteur est le canal générateur ; tout le reste en dérive.** Le
workflow de Designer n'est pas « une branche par canal », c'est : construire la
height, puis en **dériver** courbure et occlusion, puis colorer par masques, puis
préparer la rugosité depuis ces masques. Un outil qui traite basecolor, roughness
et normale comme trois branches indépendantes produit des matériaux incohérents.
Détail d'implémentation qu'on rate systématiquement : la height est **signée,
HDR, additive**, remappée de [0,255] vers **[-1,1]** avec le gris moyen à zéro.
La traiter comme une texture 0-1 fait perdre la composition.

**6. Une pile n'est pas un graphe, et les Anchor Points sont ce qui fait la
différence.** Un calque peut référencer ce qu'un calque **plus bas** a produit,
y compris sa normale et sa hauteur — c'est ce qui permet à une usure de suivre le
relief peint au lieu d'être une bande d'épaisseur constante. Et la règle
« seulement vers le bas » n'est pas une limitation d'implémentation : **c'est ce
qui garantit l'acyclicité**. Si on copie le mécanisme, on garde la règle.
Autre détail que les imitations ratent : dans Painter, un calque porte **une
opacité et un mode de fusion par canal**, pas un seul pour tout le calque.

**7. Il faut une échappatoire locale dès le premier jour.** C'est la contrainte
de conception numéro un, et elle vient des retours d'artistes, pas de la théorie.
La douleur du procédural n'est pas qu'il soit difficile : c'est que **« mets une
tache de rouille ici, juste ici, parce que le plan la montre » est gratuit au
pinceau et peut coûter une refonte de branche dans un graphe**. Un outil
procédural sans moyen de poser une valeur locale — un projecteur, un masque 2D
importé, une sélection d'îlots, même grossier — se fait rejeter à la première
note de réalisateur, pas à l'apprentissage.

**8. Deux dettes documentées ailleurs, gratuites à éviter chez nous.** La
première : **décider le rôle colorimétrique au niveau du canal, pas du fichier**.
Un canal `roughness` est data par définition, un `base_color` est couleur par
définition. Une rugosité écrite à 0,5 et relue en sRGB vaut 0,21, et l'écart est
maximal au milieu de la plage, là où vit toute la variation de matière. La
seconde : **ne jamais produire un binaire monolithique**. Le fichier projet de
Painter atteint plusieurs gigaoctets, change intégralement à chaque sauvegarde et
ne se fusionne pas — au point qu'il existe des greffons tiers dont l'unique
raison d'être est de le dégonfler. La recette doit être du texte, le résultat des
EXR UDIM.

## L'avertissement à garder en tête

Ptex était techniquement supérieur à l'UDIM, sorti par Disney, en production sur
*Bolt* en 2008, publié en open source. **Il a perdu.** L'UDIM a gagné parce
qu'il s'intégrait à ce que les gens faisaient déjà : un nom de fichier à parser,
un support universel, et des artistes qui savaient déjà déplier.

La supériorité technique ne fait pas l'adoption. La compatibilité avec
l'existant, si. Et pour nous, ça veut dire une chose précise : **tout ce qu'on
produit doit pouvoir sortir de Clarisse** — en EXR UDIM nommés selon une
convention stable, et si possible en MaterialX. Jamais de travail qui ne vive
que dans le `.project`.

---

# Ce qui rend un outil de texturing utilisable en production — et ce qui manque à un graphe de nodes

**Convention de lecture : (V)** = vérifié, URL à côté. **(INT)** = mon interprétation, non sourcée telle quelle.

**Limite méthodologique à signaler d'emblée :** `clarissewiki.com` était **injoignable** (échec DNS) pendant toute cette recherche. Je n'ai donc pas pu vérifier directement l'inventaire des texture operators de Clarisse 5.0 ; ce que j'en dis vient de sources indirectes et est marqué comme tel. À refaire quand le site répond.

---

## 0. La thèse, avant le détail

**(INT)** Un outil de texturing est utilisable en production quand il réunit cinq choses, et la cinquième est celle que les graphes de nodes n'ont pas :

1. **Un substrat géométrique bakée** — courbure, AO, position, épaisseur, world-space normal. C'est le carburant. Sans lui, pas de masque « intelligent ».
2. **Une pile ordonnée avec composition par canal** — pas un DAG, une *pile*, où l'ordre a un sens sémantique (la rouille est *sur* la peinture).
3. **Un mécanisme de rétroaction dans la pile** — les Anchor Points : un calque haut peut réagir à ce qu'un calque bas a produit, y compris sa normale et sa hauteur.
4. **Des opérateurs à voisinage spatial** — flou dirigé, distance transform, flood fill. Impossibles dans un shading graph, on y revient.
5. **Une évaluation en espace texture, à résolution déclarée** — et c'est là que tout se joue.

Le point 5 est le verrou architectural. Un graphe de shading est évalué **par point de shading**, isolément : il ne connaît pas ses voisins, donc il ne peut ni flouter, ni propager une distance, ni identifier un îlot. Substance travaille sur un **raster**, à une résolution déclarée, et c'est ce qui lui donne flood fill, slope blur et distance.

La preuve la plus nette est dans MaterialX lui-même : la spec classe blur / heighttonormal / ambientocclusion en « Convolution Nodes » et dit que certains **ne sont pas implémentables dans une application de ray tracing**, qu'ils existent pour le traitement d'image 2D pur (cité par Jason Iversen sur le forum SideFX — https://www.sidefx.com/forum/topic/81561/). La doc Houdini du node est explicite : *"Not supported by Karma"* et non supporté par la code-gen MaterialX, les autres langages faisant un pass-through — https://www.sidefx.com/docs/houdini/nodes/vop/mtlxblur.html **(V)**

**(INT)** Conclusion opérationnelle pour Clarisse : la question n'est pas « comment ajouter des nodes de texturing au graphe de shading », c'est « **comment obtenir un contexte d'évaluation en espace UV, à résolution déclarée** ». Et Clarisse en a déjà un : le **UV Baking / Projection Baking du Layer 3D**, qui rend une géométrie dans son espace UV avec gestion des UDIM, des AOV et du edge padding (documenté sur clarissewiki, page inaccessible aujourd'hui, mais décrite dans les extraits indexés et confirmée par les annonces produit — baking tools UDIM ajoutés en 3.0, https://www.cgchannel.com/2016/07/isotropix-ships-clarisse-ifx-3-0/). **(V, partiellement)**

---

## 1. Le modèle Substance Painter, en mécanismes

### 1.1 La pile

**(V)** Trois types d'éléments : **Paint layer** (pinceau/particules, multi-canaux), **Fill layer** (non peignable directement, charge un matériau, avec paramètres de transformation/répétition), **Folder** (évalué avant ses frères). Chaque calque est **multi-canaux avec un mode de blending et une opacité INDÉPENDANTS PAR CANAL**. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/layer-stack/layer-stack

**(INT)** Ce dernier point est le plus copié de travers par les imitations. Ce n'est pas « un calque = une opacité ». C'est « un calque = N opacités et N modes de blend », un par canal. La rouille peut être opaque en roughness et à 30 % en base color, dans le même calque. Un DAG de shading avec un seul node `mix` ne fait pas ça sans exploser en N branches parallèles.

### 1.2 Les canaux

**(V)** Canaux supportés : Base Color, Specular, Roughness, Metallic, Glossiness, Normal, Height, Displacement, Ambient Occlusion, Emissive, Anisotropy, Transmissive, Scattering, plus des **user channels**. Formats de stockage : sRGB8, L8, RGB8, L16, RGB16, L16F, RGB16F, L32F, RGB32F. **Résolution max en travail : 4096×4096 ; export jusqu'à 8192×8192 si le GPU suit.** Non-carré possible. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/texture-set/texture-set-settings

### 1.3 Les masques

**(V)** Un masque peut être : white mask, black mask, bitmap mask, **color selection mask** (sélection par ID), **height combination mask**. On y peint au pinceau en niveaux de gris, OU on y met des filtres et des substances pour un résultat procédural. — même URL

**(V)** Le **Compare Mask** compare deux canaux et en produit un masque — c'est ce qui permet de faire pousser des feuilles dans les creux d'un carrelage en comparant les hauteurs. — https://80.lv/articles/tutorial-blending-materials-based-on-height-data-with-substance-3d-painter-s-compare-mask

### 1.4 Les mesh maps — le substrat

**(V)** Painter bake dix types de maps, et la convention de nommage qui permet à un filtre custom de s'auto-connecter est publique :

| Map | usage | identifier |
|---|---|---|
| Ambient Occlusion | `ambientOcclusionBase` | `ambient_occlusion` |
| ID | `id` | `id` |
| Curvature | `curvature` | `curvature` |
| Normal | `normalBase` | `normal_base` |
| World Space Normals | `normalWS` | `world_space_normals` |
| Position | `position` | `position` |
| Thickness | `thickness` | `thickness` |
| Height | `heightBase` | `height_base` |
| Bent Normals | `bentNormalsBase` | `bent_normals_base` |
| Opacity | `opacityBase` | `opacity_base` |

L'usage a priorité sur l'identifier. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/content/creating-custom-effects/mesh-map

**(V)** Le baking se fait avec trois stratégies de cage : **distance-based** (inflation uniforme des vertices), **automatic** (expérimental, analyse de la géométrie), **fichier de cage custom** (même nombre de vertices). Les intersections de cage apparaissent en rouge et causent des artefacts. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/baking/how-to-bake-mesh-maps

**(V)** Convention d'encodage de la courbure : **gris moyen (0,5 / 128) = plat, blanc = convexe, noir = concave** ; certaines implémentations encodent concave et convexe dans deux canaux séparés. — https://polycount.com/discussion/130446/curvature-maps-and-convexity

### 1.5 Les générateurs — la liste complète et leurs entrées

**(V)** 21 générateurs, avec leurs mesh maps consommées — https://cg-journal.com/en/substance-3d-painter-generator-all-list/

| Générateur | Entrées | Effet |
|---|---|---|
| 3D Distance | Position | masques volumétriques sphériques |
| 3D Linear Gradient | Position | gradient par plage de position |
| Ambient Occlusion | AO, WSN, Position + Micro Normal/Height | masque de recoins |
| Auto Stitcher | Curvature ou input custom | coutures sur les bords UV / arêtes |
| Curvature | Curvature, WSN, Position + Micro Normal/Height | masque d'arêtes |
| Dirt | Curvature, AO, WSN, Position + grunge + Micro N/H | accumulation de crasse par topologie |
| Dripping Rust | Curvature, AO, Position | coulures de rouille |
| Fiber Glass Edge Wear | idem Metal Edge Wear | usure fibre de verre |
| Grayscale Conversion | (texture couleur) | couleur → masque |
| Inflate Shrinkwrap | Curvature | plis, sortie Height |
| Light | WSN, Position | masque d'éclairement directionnel |
| Mask Builder – Legacy | Curvature, AO, WSN, Position + 2 grunges + scatter + Micro N/H | le couteau suisse historique |
| Mask Editor | Curvature, AO, WSN, Position, **Thickness** + textures + Micro N/H | successeur moderne, sans scatter |
| Metal Edge Wear | Curvature, AO, WSN, Position + grunge + Micro N/H | usure métal |
| Position | WSN, Position + texture | gradients verticaux/horizontaux |
| Tri-Planar Advanced | WSN, Position + masque | projection triplanaire d'un grayscale |
| UV Border Distance | — | lignes aux seams |
| UV Checker / UV Random Color / UV Texel Density | — | diagnostics (sortie couleur) |
| World Space Normals | WSN, Position + texture | gradient sur les faces orientées vers le haut |

**(INT)** Le motif est limpide : **tous les générateurs utiles sont des fonctions de (courbure, AO, position, world normal, thickness) × (bruit) × (courbe de remap)**. Il n'y a pas de magie. Si Clarisse peut produire ces cinq entrées en espace UV, 80 % du pouvoir de Painter est reproductible avec des nodes que Clarisse a déjà (blend, curve, levels).

### 1.6 Les Anchor Points — le mécanisme central, et le plus difficile à copier

**(V)** Un Anchor Point expose un élément de la pile pour le référencer ailleurs, avec des ajustements différents. Règles dures :
- **seuls les anchors SITUÉS EN DESSOUS du calque qui les référence sont utilisables** ;
- **un anchor ne peut être référencé que dans le même texture set** ;
- consommateurs autorisés : Fill Layer, Fill Effect, et **les inputs d'un filtre substance (Effect, Procedural, Generator)**.
— https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/effects/anchor-point

**(V)** Les deux entrées qui changent tout, introduites en Painter 2017.2 : **Micro Normal** et **Micro Height**. Un générateur peut brancher un anchor sur ces slots et **mélanger l'information peinte avec les données bakées**, en temps réel. Cas d'usage donnés : usure qui suit la normale peinte ; **Height Blend filter** qui utilise le canal height/displacement d'un matériau comme son propre masque ; peinture de dégâts sur une coque de vaisseau qui révèle progressivement les couches internes (brûlures, brèche, circuits, feu) depuis un seul masque ancré. — https://80.lv/articles/anchor-points-new-feature-in-substance-painter

**(V)** Le geste concret côté UI : sélectionner le générateur, descendre dans le panneau Properties jusqu'à **Micro Normal**, cliquer le champ, onglet **Anchor Points**, choisir l'anchor — et **changer le Reference Channel** vers le canal voulu (Normal, Height…). — https://oldetinkererstudio.com/adding-normal-details-with-anchor-points-substance-painter/

**(INT)** C'est la fonctionnalité qui transforme une pile en machine. Sans anchor, chaque calque est aveugle à ce qui est en dessous, sauf par le blending final. Avec anchor, la pile devient un **graphe avec des arêtes de retour contrôlées** — un DAG où l'ordre de la pile définit la direction autorisée des arêtes. La contrainte « seulement vers le bas » n'est pas une limitation d'implémentation, c'est **ce qui garantit l'acyclicité**. Toute copie de ce mécanisme doit garder cette règle.

### 1.7 Height et Normal — comment ils se combinent exactement

**(V)** Le canal **Height** :
- format **HDR, valeurs positives ET négatives** ;
- une source bitmap/substance est remappée de [0,255] vers **[-1,1]**, le gris moyen (127) valant zéro ; en dessous ça creuse, au-dessus ça sort ;
- mode de blending par défaut : **Linear Dodge** (additif) ;
- la hauteur est **composée à travers tous les calques, convertie en normal map en temps réel, puis mélangée avec la normale issue du high poly**.
— https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/painting/advanced-channel-painting/height-map-painting

**(V)** Le canal **Normal** a ses propres modes de blending : **Normal map Detail** (défaut), **Normal map Inverse Detail**, **Normal map Combine**. Par défaut Painter calcule **séparément** le canal normal et la normale bakée ; pour peindre par-dessus la normale bakée il faut passer le réglage du Texture Set de `combine` à `replace`, puis remettre la normale bakée dans un fill layer. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/painting/advanced-channel-painting/normal-map-painting

**(V)** À l'export, les normales « converties » (DirectX ou OpenGL) **incorporent l'information de height dans la normal map exportée**. Alternative : un filtre Height to Normal explicite dans la pile. — https://www.worldofleveldesign.com/categories/substance/painter/height-to-normal-maps.php

**(INT)** Le modèle mental correct : il y a **deux normales et une hauteur**. La hauteur est le canal *d'auteur* (additif, HDR, signé, facile à composer). La normale peinte est un canal secondaire pour les cas où on veut du détail non dérivable d'une hauteur. La normale bakée est un fond. Et la sortie est `combine(baked, heightToNormal(height_composited), painted_normal)`. C'est la partie que les gens se plantent le plus souvent en réimplémentant : ils traitent la height comme une texture 0-1 et perdent la composition additive signée.

### 1.8 Smart materials

**(V)** Un smart material est **un preset de pile de calques entière** — un dossier de calques sauvegardé et réutilisable. Il s'adapte au mesh **parce que les générateurs et filtres qu'il contient consomment les mesh maps**, pas parce qu'il y aurait une intelligence propre. **Il faut donc avoir baké avant.** — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/features/smart-materials-and-masks

**(INT)** C'est une clé d'adoption sous-estimée : le smart material est le **format de partage réel** entre artistes. Ce n'est pas le projet qui circule, c'est l'ingrédient. Même constat chez Weta avec les « shelves » de Mari (voir §3).

### 1.9 Projection, triplanaire, stencil

**(V)** Modes de projection d'un fill : **UV, Tri-planar, Planar, Spherical, Cylindrical, Warp**. Le triplanaire combine plusieurs projections planaires et les blende pour couvrir tout le mesh, utile pour projeter bruits et motifs **sans seams**. Filtrage Bilinear-HQ / Bilinear-Sharp / Nearest ; tiling, rotation ; **l'Offset n'est pas disponible en triplanaire**. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/painting/fill-projections/tri-planar-projection

**(V)** L'outil **Projection** peint un matériau en le projetant en espace écran/viewport, et partage ses contrôles avec le **stencil** : `S` + clic gauche = rotation, `S` + shift = snap, `S` + clic droit = zoom, `S` + clic milieu = translation. Variante **Physical projection** avec propriétés physiques basées sur des presets de particules. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/painting/paint-tools/projection

### 1.10 UDIM et export

**(V)** Depuis Painter 2020.2, les UV tiles ne sont plus éclatées en texture sets : **elles vivent dans un seul texture set** basé sur l'assignation matériau, et on peut **peindre à travers les tuiles sans seam**, en 2D comme en 3D. Résolution surchargeable **par tuile**. UDIM est pour l'instant la seule convention de nommage supportée, et les coordonnées négatives ne sont pas possibles avec ce schéma. — https://www.adobe.com/products/substance3d/magazine/paint-across-uv-tiles-udims-in-substance-painter.html

**(V)** Les **Output templates** définissent quels canaux vont dans quels fichiers, le format, la profondeur de bits, et **l'affectation canal par canal R/G/B/A** — c'est là qu'on fabrique un ORM (R=AO, G=Roughness, B=Metallic). — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/export/output-templates/creating-export-presets

---

## 2. Le modèle Substance Designer — ce qu'un graphe de shading n'a pas

### 2.1 Les 28 nodes atomiques

**(V)** Tout Designer est construit sur 28 nodes atomiques : Bitmap, Blend, Blur, Curve, **Directional Blur**, **Directional Warp**, Emboss, **Distance**, Gradient (Dynamic), Gradient Map, **FX-Map**, Grayscale Conversion, HSL, Input Color, Input Grayscale, Input Value, Levels, Normal, Output, **Pixel Processor**, Sharpen, Channels Shuffle, SVG, Text, Transformation 2D, Uniform Color, **Value Processor**, Warp. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/atomic-nodes/atomic-nodes

**(INT)** Sur ces 28, **six n'ont aucun équivalent possible dans un shading graph** : Blur, Directional Blur, Distance, FX-Map, Pixel Processor (dans sa capacité à échantillonner les voisins), et Warp/Directional Warp dans leur forme raster. Toutes les autres sont triviales à porter. C'est la liste des trous, et elle est courte.

### 2.2 Le FX-Map — le moteur de génération

**(V)** Un FX-Map est un graphe basé sur des **chaînes de Markov** : on réplique et subdivise une image encore et encore, en la tournant, translatant et blendant à chaque étape.
- Le node **Quadrant** découpe en quatre à chaque niveau (une « octave ») ; chaque Quadrant connu représente **un niveau entier de l'arbre**, ce qui évite de représenter des centaines de nodes.
- **Iterate** répète une image sur une autre N fois, typiquement piloté par des fonctions dynamiques.
- **Switch** choisit entre deux entrées selon un sélecteur, lui aussi pilotable par fonction.
- Variables système disponibles à l'intérieur : **`$depth`/`$depthpow2`** (octave courante), **`$number`** (itération courante), **`$pos`** (position de naissance du motif, 0-1), `$time`, `$size`/`$sizelog2`.
- Motifs intégrés : Square, Disc, Paraboloid, Bell, Gaussian, Thorn, Pyramid, Brick, Gradation, Waves, Half Bell, Ridged Bell, Crescent, Capsule.
- Usages principaux : motifs répétitifs (rayures, briques) et bruits (Perlin, brownien, gaussien).
— https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-function-graphs/fx-maps/fxmaps

**(INT)** Le FX-Map est un **rasteriseur programmable de motifs avec randomisation hiérarchique**. Tous les Tile Generator / Splatter / Tile Sampler sont des FX-Maps emballés. Le plus proche équivalent conceptuel ailleurs, c'est de scatter de la vraie géométrie et de la rasteriser — ce que fait Houdini. Il n'y a **aucun équivalent listé dans la table de correspondance officielle SideFX** (voir §6), ce qui confirme que c'est un mécanisme sans substitut direct.

### 2.3 Le Flood Fill — la brique qu'il faut comprendre

**(V)** Le node **Flood Fill** prend une image **binaire** (noir et blanc uniquement) où **chaque tuile est séparée des autres par une bordure entièrement noire (0,0,0) sur chaque pixel**. Il identifie les régions connexes. Il n'est **pas fait pour être utilisé seul** : c'est le point de départ des autres nodes Flood Fill. Il échoue sur des valeurs en dégradé — symptôme : manque de rouge dans le résultat, lignes d'artefacts. Paramètres : compromis **Safety/Speed** (formes simples / complexes / quelconques) et son override (-1 à 100). — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/effects/flood-fill

**(V)** La famille qui consomme sa sortie :
- **Flood Fill to Random Color / Random Grayscale** — une valeur aléatoire **par tuile** — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/effects/flood-fill-to-random-color
- **Flood Fill to Gradient** — gradients orientés aléatoirement par tuile, pour des tuiles inclinées en heightmap — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/effects/flood-fill-to-gradient
- **Flood Fill to Position** — le centre X/Y de chaque tuile encodé en R/G — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/effects/flood-fill-to-position
- **Flood Fill to BBox Size**, **to Index**, **Flood Fill Mapper** (remappe un motif/texture sur chaque cellule, au lieu d'une valeur unie) — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/effects/flood-fill-mapper

**Pourquoi c'est central (INT).** Un motif procédural sans flood fill est un motif **uniforme**. Chaque brique a la même couleur, chaque planche la même rugosité, chaque écaille la même orientation. Le flood fill est **le seul mécanisme qui donne une identité à une région** : il convertit « des pixels blancs » en « des OBJETS numérotés », et une fois qu'on a un identifiant par objet, on peut lui attribuer n'importe quoi — couleur, gradient, rotation, hauteur, décalage de tiling. C'est la différence entre un carrelage en image de synthèse et un carrelage crédible.

Formulé autrement : le flood fill fait passer le graphe d'un traitement **par pixel** à un traitement **par région**. C'est une abstraction d'un niveau au-dessus, et c'est pour ça qu'aucun shading graph ne l'a.

### 2.4 Le Distance — le cousin du flood fill

**(V)** Le node **Distance** crée un fondu linéaire vers l'extérieur depuis les pixels au-dessus de 0,5. Il seuille à 0,5, calcule la distance au pixel le plus proche au-dessus du seuil, et les zones en expansion **s'arrêtent quand elles se rencontrent, elles ne se chevauchent jamais**. Modes : **Euclidean, Manhattan, Chebyshev**. Paramètres : **Maximum Distance en pixels**, **Combine Source/Distance** (blend ou remplacement), **Color Mode**. Usages : dilater un masque de façon fiable, générer du **Voronoi**, faire des biseaux linéaires nets remappables ensuite. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/atomic-nodes/distance

**(INT)** Distance + Flood Fill + Blend, c'est le cœur de la génération de matériaux durs (carrelage, brique, pavage, écailles). Les trois sont des opérateurs à propagation spatiale. Aucun ne survit à une évaluation par point de shading.

### 2.5 Les flous dirigés

**(V)**
- **Slope Blur** : flou de haute qualité dont **l'anisotropie et la direction sont pilotées par une slope map en niveaux de gris**, traitée comme une heightmap. Ce que la doc cite comme usages : écaillage, usure d'arêtes, étalement et coulure de crasse ou de rouille. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/blurs/slope-blur
- **Directional Warp** : déplace les pixels dans une direction donnée, d'une quantité multipliée par une intensity map. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/atomic-nodes/directional-warp
- **Non Uniform Directional Warp** : version avancée où **intensité ET direction** sont pilotées par une image. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/effects/non-uniform-directional-warp
- **Warp** (atomique) : déplace selon les pentes calculées depuis un gradient d'entrée, en poussant uniformément **loin des zones blanches**, contrairement au Directional Warp. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/atomic-nodes/warp

**(INT)** Le slope blur est probablement le node le plus artistiquement rentable de tout Designer. Il produit en un node ce qu'un artiste passerait une heure à peindre : la trace directionnelle d'un écoulement ou d'une érosion. Et il est structurellement impossible en shading graph (voisinage + itération).

### 2.6 Les nodes qui fabriquent le substrat depuis une height

**(V)** **Ambient Occlusion (HBAO)** prend une **heightmap** en entrée et en génère un AO par Horizon-Based Ambient Occlusion (algorithme de départ screen-space temps réel). Paramètres : Use World Units, Radius, Quality (4, 8 ou 16 échantillons). Variante **RTAO**, plus exacte, déconseillée sur le moteur CPU à cause du temps de calcul. — https://helpx.adobe.com/substance-3d-designer/substance-compositing-graphs/nodes-reference-for-substance-compositing-graphs/node-library/filters/effects/ambient-occlusion-hbao-filter-node.html

**(INT)** C'est le pendant purement 2D des mesh maps de Painter : **on n'a pas besoin de géométrie pour avoir un AO et une courbure, une heightmap suffit**. C'est le pivot du workflow « height first » de Designer.

### 2.7 Les mesh-based generators

**(V)** Designer a une catégorie entière de nodes conçus pour traiter des **maps bakées**, en trois familles : **Mask Generators** (masques N&B depuis une ou plusieurs maps bakées), **Weathering** (effets de vieillissement matériau complet), **Utilities**. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/mesh-based-generators/mesh-based-generators

### 2.8 Les samplers de motifs

**(V)**
- **Tile Generator** / **Tile Sampler** : le sampler est la version évoluée, avec **sept slots de maps** pour piloter Scale, Position, Rotation, Size, Color et Masking, blendables séparément. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/texture-generators/patterns/tile-sampler
- **Shape Splatter** : node complexe accompagné de Shape Splatter Blend / to Mask / Data Extract ; présenté comme **une version plus avancée du Flood Fill**, qui génère la map ET les données associées en une passe. But affiché : placer des formes **sur et pilotées par une heightmap** (cailloux, brindilles, feuilles sur un terrain, orientés par des maps). — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/texture-generators/patterns/shape-splatter
- **Splatter Circular**, **Splatter** : placement circulaire / libre. — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/texture-generators/patterns/splatter-circular

### 2.9 Le Pixel Processor

**(V)** Il exécute **une fonction custom pour chaque pixel**. Une seule fonction tourne en parallèle pour tous les pixels, chacun ignorant le résultat des autres — **mais on peut échantillonner les pixels voisins dans la fonction** (c'est comme ça qu'on fait de la détection de contours). Décrit comme le node le plus polyvalent de Designer. — https://substance3d.adobe.com/documentation/sddoc/pixel-processor-172825311.html

### 2.10 Le graphe est RÉSOLU, pas résolution-indépendante

**(V)** Chaque node a une **Output Size** qui peut être héritée « Relative to parent » ; la variable `$size` renvoie la résolution du node courant en pixels, `$sizelog2` en puissance de deux (1024×512 → `$size` = (1024,512), `$sizelog2` = (10,9)). — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/output-size et https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-function-graphs/variables/system-variables

**(INT)** C'est **la** différence conceptuelle avec un graphe de shading, et elle est plus profonde que la liste de nodes manquants. Dans Designer, la résolution est une **propriété de première classe qui descend dans le graphe** — un flou de 16 pixels a un sens, un Distance de 50 pixels a un sens, un flood fill a un sens. Dans un shading graph, il n'y a pas de pixel : il y a un point 3D et sa dérivée. Toute tentative d'ajouter « un node de flou » à un graphe de shading bute là-dessus, et c'est exactement pourquoi Karma refuse `mtlxblur`.

---

## 3. Mari — pourquoi le cinéma l'utilise

### 3.1 Les chiffres qui justifient l'outil

**(V)** Mari a été développé **en interne chez Weta Digital** (R&D + département texture), forgé sur *Lord of the Rings*, *King Kong* et *Avatar*. **Academy Sci-Tech Award 2016** pour Jack Greasley, Kiyoyuki Nakagaki, Duncan Hopkins, Carl Rand. — https://www.wetafx.co.nz/research-and-tech/technology/mari

**(V)** Sur *Avatar* : **2,5 millions de textures** sur le film ; un personnage type = **150 à 170 patches × 30+ canaux** ; le plus gros asset (la navette) = **30 GB par canal**, ~500 textures 4K ; géométrie peignable au-delà de **20 millions de polygones**. — https://www.foundry.com/insights/film-tv/mari-avatar

**(V)** Aujourd'hui Foundry annonce des milliers de textures par modèle via UDIM, **jusqu'en 32K en 32 bits par UDIM**. Studios cités : ILM, Marvel TV. — https://www.foundry.com/products/mari

### 3.2 L'architecture : virtual texturing

**(V)** Mari utilise du **virtual texturing** pour tenir de grandes données de texture en mémoire GPU :
- il garde en VRAM autant de chunks qu'il peut ;
- quand c'est plein, il **évince le moins récemment utilisé (LRU)** et uploade un nouveau chunk depuis le **Project Location sur SSD** ;
- s'il ne suit pas, il **bascule le viewport sur des mipmaps plus basses** — sans affecter les textures exportées.
**SSD fortement recommandé**, le disque est le goulot ; tout est écrit sur disque, la RAM sert de cache. Le **Bakery exige un GPU avec ray tracing accéléré**. — https://learn.foundry.com/mari/Content/getting_started_guide/installation_licensing/hardware_use_in_mari.html

**(V)** Résolutions de patch : **256×256 à 32768×32768**, **toujours carrées**. Point architectural majeur : **la résolution est par patch ET par canal** (exemple de la doc : 512 en bump, 2k en diffuse sur le même patch). **Limite matérielle : 4096 patches sur NVIDIA/AMD, 1024 sur Intel** — limite portant sur la visibilité/verrouillage/sélection. Bit depth 8/16/32 ; en 16 ou 32 on peut cloner et peindre depuis des sources **hors plage 0-1**. — https://learn.foundry.com/mari/Content/user_guide/working_with_patches/working_with_patches.html et https://learn.foundry.com/mari/Content/user_guide/channels/channels.html

**(INT)** C'est un système à trois étages : disque SSD (la vérité) → VRAM (cache LRU de tiles) → atlas de virtual texture (ce que le shader échantillonne). **Le shader ne voit jamais 500 textures 4K, il voit un atlas de taille fixe, indirecté.** C'est exactement pour ça que Mari tient 150 UDIM là où un peintre classique qui bind une texture par UDIM explose.

### 3.3 UDIM

**(V)** Inventé par **Richard Addison-Wood chez Weta début 2002**, pendant *Les Deux Tours* : encoder l'ID de map directement dans les coordonnées UV. **Martin Hill** a proposé de verrouiller la dimension U à 10. Convention Weta pour la symétrie : gauche en 1001+n, droite en 2001+n. Ptex a perdu malgré sa supériorité théorique pour des raisons de parsing trivial, de support universel, d'habitude des artistes et de performance (problèmes de multi-threading documentés par Marcos Fajardo côté Arnold). — https://www.fxguide.com/fxfeatured/udim-uv-mapping/

**(V)** Formule officielle dans la doc Mari : **`udim = 1001 + u + (10 * v)`**. Les indices U vont **de 0 à 9 inclus** et **cette limite de dix est câblée en dur** ; les indices V peuvent être n'importe quel entier positif. — https://learn.foundry.com/mari/Content/user_guide/working_with_patches/using_udim_values.html

### 3.4 Le Paint Buffer

**(V)** La doc Foundry le décrit comme une vitre placée entre la vue de l'artiste et le canvas : **on peint sur la vitre, pas sur le modèle**. Tant que ce n'est pas baké, la peinture reste éditable, effaçable, purgeable, et **flotte visiblement au-dessus du modèle** quand on bouge la caméra. — https://learn.foundry.com/mari/Content/user_guide/painting/paint_buffer.html et https://learn.foundry.com/mari/Content/user_guide/painting/painting.html

**(V)** **Bake = touche `B`**. Trois Bake Behaviors : **AutoBakeAndClear**, **ClearOnly**, **Manual**. Le truc de production qui justifie Manual : le buffer se bake **dans un canal à la fois**, donc en Manual on peut baker, changer de canal, re-baker le même contenu, et projeter une même passe dans diffuse, spec et bump avant de clear. — même URL

**(V)** Sur la peinture **non bakée** on peut appliquer **Warp, Slerp, Pinup, Towbrush**, smudge, pull, warp par grille, repositionnement. **Buffer Size max : 16384×16384** ; la doc avertit qu'augmenter le buffer ralentit Mari même si la carte suit, et recommande pour les patches > 4K **de zoomer sur la surface plutôt que de gonfler le buffer**. Décocher **Clamp** pour cloner/peindre depuis une source HDR au-delà de 1. — https://learn.foundry.com/mari/Content/user_guide/controlling_paint/configure_paint_buffer.html

**(INT)** Trois raisons d'exister : découplage résolution d'écran / résolution de texture (le bake est une projection résolue vers les UV des patches touchés, ce qui permet de peindre d'un seul geste sur 40 UDIM à résolutions hétérogènes) ; le buffer est **l'unité de projection**, donc réifié et transformable ; et le coût d'écriture disque est batché. Le prix payé est réel : **on attend le bake**, et les artistes de perso le citent comme irritant principal.

### 3.5 Projection

**(V)** **Paint Through** : drag & drop d'une image depuis l'Image Manager sur le canvas, puis taille/position/rotation/opacité ; touche `'` pour appliquer l'image entière d'un coup. Options : Reset Size (ToOriginalSize en pixels écran, ou RelativeToPaintBuffer), Pan Lock / Scale Lock, Preview Alpha, Image Scale. — https://learn.foundry.com/mari/Content/user_guide/painting_through/set_paint_through_options.html

**(V)** Un **Projector** est un bookmark de vue augmenté : rotation, zoom, orientation, **plus la zone peignable, le mode de peinture et les réglages de masque**. Cycle **Unproject** (exporte ce que le buffer voit vers un fichier) → édition Photoshop/Nuke → **Project** (réimporte exactement à sa position). Export PSD calqué, batch multi-canaux, quick modes sans créer de projector. — https://learn.foundry.com/mari/Content/user_guide/projectors/projectors.html

**(V)** Masques de projection : **Channel Mask, Ambient Occlusion Mask, Backface Mask, Depth Mask, Edge Mask**. Le Depth Mask a **Start / End / Falloff**. L'Edge Mask masque les zones obliques à la vue courante. Détail d'implémentation : **tous ces masques utilisent le canal rouge en dur**. — https://learn.foundry.com/mari/Content/user_guide/controlling_paint/mask_what_you_can_paint_on.html et https://learn.foundry.com/mari/Content/user_guide/controlling_paint/depth_masking.html

**(INT)** Point crucial et contre-intuitif : **la projection Mari traverse la géométrie par défaut**. La doc ne le dit pas, mais l'existence même du Backface Mask et du Depth Mask le prouve — s'il y avait un depth-test implicite, ils n'auraient aucune raison d'exister. Le modèle mental correct est : **le paint buffer est un projecteur de cinéma, pas un pinceau**. Tout ce que le rayon touche reçoit la peinture. Le Depth Mask est le z-clip manuel, le Backface Mask le culling manuel, l'Edge Mask le garde-fou anti-étirement au rasant. C'est l'inverse de l'intuition d'un artiste Substance, et la source n°1 d'erreurs.

### 3.6 Layers et nodes ne sont pas deux systèmes

**(V)** La doc Foundry tranche : **les nodes sont les briques de base qui représentent les layers, les channels et les shaders** dans Mari. — https://learn.foundry.com/mari/Content/user_guide/node_graph/working_nodes.html

**(INT)** Le layer stack n'est donc pas un système parallèle au graphe, c'est **une vue d'édition sur un sous-graphe**. Les graph layers sont des Group nodes. C'est le modèle Katana — et l'UI Network Material de Mari 4.6 s'aligne explicitement dessus.

### 3.7 État du produit

**(V)** Chronologie : node graph exposé en **3.0** (2015) ; **4.6** (nov. 2019) apporte le **Materials System**, le **Material Ingest Tool** et les **Geo-Channels** (slots par objet pour des mesh maps nommées) — https://www.foundry.com/news-and-awards/mari-4-6-release ; **6.0** (déc. 2022) ajoute les matériaux USD — https://www.cgchannel.com/2022/12/foundry-releases-mari-6-0/ ; **7.0** (2023) apporte **The Bakery** (Vulkan, ray tracing GPU) — https://www.cgchannel.com/2023/12/foundry-releases-mari-7-0/ ; **7.1** ajoute le mode 2D Painting et un **Smart Mask Shelf de 50+ presets** — https://learn.foundry.com/mari/Content/release_notes/Mari_7_series.html ; **7.5** (déc. 2025) apporte le **Multi-Paint**, co-développé avec Wētā FX : peindre/projeter dans **jusqu'à 8 canaux simultanément** depuis un Multi-Channel Paint Node — https://www.cgchannel.com/2025/12/foundry-releases-mari-7-5/ ; **8.0 en open beta juillet 2026** avec 50+ nouveaux nodes, Hex Tile, Compare A/B — https://www.cgchannel.com/2026/07/foundry-releases-mari-8-0-in-open-beta/

**(V)** Licence **location uniquement**, pas de perpétuel, pas d'Indie. Individual ~86 $/mois ou 689 $/an ; Teams 1 289 $/an. En euros côté Foundry : 629 €/an individuel, 1 009 €/an Teams. — https://www.cgchannel.com/2025/12/foundry-releases-mari-7-5/ et https://www.foundry.com/products/mari

**(V)** Le PM Mari : le Multi-Paint est de loin la fonctionnalité la plus demandée de l'outil. — https://www.foundry.com/news-and-awards/foundry-introduces-multi-paint-support-mari-75

**(INT)** Que la feature la plus demandée de l'outil de référence du cinéma ait été livrée fin 2025 dit à quel point la collaboration et l'efficacité de geste en texturing restent des problèmes ouverts.

### 3.8 Le Bakery et les Bake Point nodes — ne pas confondre

**(V)** **The Bakery** (Mari 7.0+) bake six types par défaut : **Ambient Occlusion, Curvature, Position, Thickness, Normal, Displacement**. Deux modes de recherche de rayons low→high : **Closest** (perpendiculaire) et **Cage**. Sorties : Paint Nodes, **Geo-Channels**, nouveaux Channels, export disque optionnel. — https://learn.foundry.com/mari/Content/user_guide/baking/bakery.html

**(V)** Le **Bake Point node** ne bake PAS des mesh maps : il **cache le réseau amont** pour arrêter le recalcul et accélérer le canvas. Il a des **Bake Point Filters** appliqués au cache de façon non destructive, passe **au rouge** quand l'amont est périmé, et il faut le désactiver ou le re-baker pour modifier l'amont. — https://learn.foundry.com/mari/Content/reference_guide/nodes/BakePointNode.html

**(V)** Avant Mari 7, le bake dépendait de **MODO** (Modo Bake Presets) — https://learn.foundry.com/mari/Content/user_guide/previewing_rendering/baking_from_modo.html. Les Smart Masks de l'Extension Pack exigent des maps pré-bakées (AO et Curvature obligatoires), **bakées ailleurs : xNormal, MightyBake, Substance Painter/Designer**, ou via les presets Modo. — https://www.campi3d.com/External/MariExtensionPack/userGuide5R1v1/SmartMaskSetupTool.html

**(INT)** En studio, le bake reste souvent hors Mari : c'est une tâche de ferme, versionnée, déclenchée par le publish de l'asset, pas un geste d'artiste ; et la même map alimente aussi le lookdev. Les **Geo-Channels** sont précisément conçus comme des slots nommés par objet pour des mesh maps venues d'ailleurs. Le Bakery est surtout une victoire pour le freelance et l'itération rapide.

### 3.9 Mari vs Painter, honnêtement

**(V / INT mélangés, marqués)**

| Axe | Mari | Painter |
|---|---|---|
| Résolution par tuile | **32K/32 bits** (V, foundry.com) | 8K en travail, 16K export ; Adobe confirme en community qu'on peut exporter plusieurs 8K UDIM **mais pas les visualiser** dans la 3D view (V — https://community.adobe.com/t5/substance-3d-designer-discussions/16k-32k-textures-support-for-all-substance-3d-software/m-p/12189796) |
| Résolution hétérogène | par patch **et** par canal (V) | par texture set (V) |
| Projection photo | Projectors persistants, unproject/project PSD calqué, batch, 5 masques (V) | projection écran + stencil, sans projectors persistants (V) |
| Preview PBR temps réel | faible, les artistes testent dans un renderer externe (source forum, fiabilité moyenne) | excellent, c'est son argument principal (V) |
| Generators / smart materials | rattrapage partiel, Smart Mask Shelf seulement en 7.1 ; l'écosystème réel est tiers (Extension Pack) (V) | 21 générateurs natifs + smart materials (V) |
| Courbe d'apprentissage | raide (patches, channels, node graph, setup projet) | douce |

**(INT)** La ligne de fracture n'est pas la résolution, c'est **la nature de l'asset**. Substance est un système de **matériaux procéduraux paramétriques appliqués à une surface**. Mari est un système de **transport de pixels sur une surface arbitrairement grande**. Sur un hero character à 170 UDIM texturé depuis 200 photos, le procédural n'apporte presque rien et le transport de pixels est tout le travail. Sur un prop de jeu à un texture set en edge wear, c'est l'inverse.

---

## 4. Le texturing procédural sans peinture — recettes concrètes

### 4.1 Les entrées indispensables

**(INT, mais adossée aux listes vérifiées ci-dessus)** Le minimum vital, par ordre de rendement décroissant :

| # | Entrée | À quoi ça sert | Sans elle |
|---|---|---|---|
| 1 | **Curvature** (signée, 0,5 neutre) | tout ce qui touche les arêtes : usure, peinture écaillée, lumière d'arête, poussière dans les rainures | pas d'usure crédible, point |
| 2 | **Ambient Occlusion** | recoins, crasse, humidité, contact | matériau « propre » qui ne colle pas à sa forme |
| 3 | **World Space Normal** | tout ce qui est directionnel : poussière sur le dessus, ruissellement, mousse au nord | pas de gravité |
| 4 | **Position** (world/object) | variation grande échelle, dégradés de salissure, masque volumétrique | l'objet a l'air uniforme d'un bout à l'autre |
| 5 | **Thickness** | SSS, et surtout masquer les parties fines (bords de tôle, oreilles, feuilles) | approximation par AO, moins bon |
| 6 | **ID / masques matière** | séparer les matériaux sans peindre | tout doit être séparé par géométrie |
| 7 | **Height** (peinte ou procédurale) | le liant : blending par hauteur, dérivation d'AO/courbure 2D | on empile des couches qui ne s'interpénètrent pas |

### 4.2 Recette — usure d'arêtes (edge wear)

```
Curvature (convexe)
  -> Levels / Curve  : resserrer sur le haut de la plage (ne garder que les arêtes franches)
  -> Blur léger      : adoucir le liseré, sinon c'est un contour de dessin animé
  -> Multiply         par un bruit fractal (2-3 octaves, échelle ~ taille de l'objet)
  -> Multiply         par (1 - AO)          [l'usure vient du frottement : pas dans les recoins]
  -> Multiply         par un gradient de Position Y  [le bas d'un meuble s'use plus que le haut]
  -> [optionnel] Slope Blur piloté par la height du matériau dessous
                                             [l'écaillage suit le relief au lieu d'être une bande]
  = masque de métal nu
```
**(V)** sur les entrées : les générateurs Metal Edge Wear / Curvature de Painter consomment exactement Curvature + AO + WSN + Position + grunge + Micro Normal/Height — https://cg-journal.com/en/substance-3d-painter-generator-all-list/
**(V)** sur le principe : arêtes convexes = éclats/rayures/usure claire ; creux concaves = crasse, poussière ; multiplier courbure et AO donne de la crasse qui respecte creux ET points de contact — https://www.strayspark.studio/learn/tutorials/procedural-edge-wear-blender

**(INT)** L'étape que tout le monde saute et qui fait toute la différence : le **slope blur** à la fin. Une usure d'arête sans lui est une bande d'épaisseur constante — l'œil la lit immédiatement comme procédurale. Avec lui, l'écaillage « coule » le long du relief et devient plausible.

### 4.3 Recette — poussière et salissure

```
AO
  -> Invert -> Levels    : ne garder que les recoins profonds
  -> Add / Max avec  clamp(WorldSpaceNormal.Y, 0, 1) ^ k
                           [k entre 2 et 8 : plus k est grand, plus c'est strictement horizontal]
  -> Multiply  par un bruit basse fréquence (pour que ce ne soit pas uniforme)
  -> Multiply  par (1 - Curvature convexe)   [pas de poussière sur les arêtes vives]
  -> [optionnel] Directional Warp vertical léger  [amorce de coulure]
  = masque de poussière
```
**(V)** Le générateur Dirt de Painter consomme Curvature + AO + WSN + Position + un grunge custom + Micro Normal/Height — même URL. Le générateur World Space Normals applique un gradient **aux surfaces orientées vers le haut** — même URL.

### 4.4 Recette — coulures et ruissellement

```
Point de départ : masque de source (rouille, joint, boulon, bord de toit)
  -> Distance / Feather vers le bas
  OU
  -> Slope Blur piloté par un gradient vertical, intensité forte, samples élevés
  -> Directional Warp vertical piloté par un bruit fibreux (pour que les coulures ne soient pas parallèles)
  -> Multiply par (1 - AO) partiel   [la coulure s'arrête dans les creux où elle stagne]
  = masque de coulure
```
**(V)** La doc du Slope Blur cite explicitement « smearing et coulure de crasse ou de rouille » comme usage — https://experienceleague.adobe.com/en/docs/substance-3d-designer/using/substance-graphs/nodes-reference-for-substance-graphs/node-library/filters/blurs/slope-blur

### 4.5 Recette — variation par région (le flood fill)

```
Motif binaire (briques, planches, écailles, îlots) avec bordures NOIRES
  -> Flood Fill                          [chaque région reçoit un identifiant]
  -> Flood Fill to Random Grayscale      -> module la roughness par brique
  -> Flood Fill to Random Color          -> teinte chaque brique différemment
  -> Flood Fill to Gradient              -> incline chaque brique en height
  -> Flood Fill to BBox Size             -> les grandes tuiles plus sombres / plus usées
  -> Flood Fill Mapper                   -> une texture différente par cellule
```
**(V)** sur les nodes et leur comportement, cf. §2.3.

**(INT)** C'est la recette qui n'a **aucune traduction dans un shading graph**, et c'est celle qui manque le plus à Clarisse. Sans identité par région, un mur de briques procédural reste un mur de briques procédural.

### 4.6 La méthode générale de Designer : height first

**(V)** Le workflow canonique : créer les heightmaps de motif, ajouter le détail par la height, puis **dériver la courbure et l'AO de cette height** pour souligner crêtes et creux, colorer par masques + gradient map, et **préparer la roughness à partir des masques de coloration et de la height**. — sources convergentes, dont https://www.exp-points.com/dylan-salvaio-stylized-materials-in-substance-designer-with-dylan-salvaio et le node HBAO cité en §2.6

**(INT)** La leçon d'architecture est là : **la height est le canal générateur, tout le reste en dérive**. Un outil procédural qui traite basecolor / roughness / normal comme trois branches indépendantes produit des matériaux incohérents. Un outil qui construit d'abord une height et en dérive AO, courbure, couleur et roughness produit des matériaux qui « tiennent ». C'est vrai en 2D (Designer) comme en 3D (mesh maps).

### 4.7 Courbure au rendu, sans baking

**(V)** Arnold a un shader **Curvature** qui échantillonne autour du point de shading dans un rayon donné et sort la courbure. Paramètres : **Radius** (petit = détails fins, grand = lissé), **Samples** (le nombre réel de rayons est le **carré** de cette valeur), **Spread**, et un mode **convexe / concave / les deux** (convexe en rouge, concave en vert). La doc le présente explicitement comme utile pour des cartes d'usure et de crasse procédurales en conjonction avec un bruit. — https://help.autodesk.com/cloudhelp/ENU/AR-Core/files/ac-shading/ac-surface-shaders/arnold_user_guide_ac_surface_shaders_ac_surface_curvature_html.html

**(V)** Côté géométrie plutôt que rendu, Houdini a **Labs Measure Curvature 3.1** qui écrit **deux attributs de points** (convexité et concavité, ajustables séparément), avec Method (dont Volume Analysis, qui voxelise), Multiplier, **Blur Amount** (lissage entre points voisins), Remap Range. Visualisation : vert = convexe, rouge = concave. — https://www.sidefx.com/docs/houdini/nodes/sop/labs--measure_curvature-3.1.html

**(INT)** La distinction la plus utile de tout ce document :

| | Courbure en **attribut** | Courbure en **map** |
|---|---|---|
| Résolution | densité du maillage | résolution de texture |
| UV requis | non | oui |
| Lu par | primvar / user data | texture lookup |
| Coût | calculé une fois au cook | calculé une fois au bake |
| Quand | maillage dense, masque de shading | asset game, export, réutilisation |

**Si le maillage est assez dense, l'attribut EST le masque et le baking ne sert à rien.** Le baking n'existe que pour découpler la résolution du signal de la résolution du maillage. Pour un addon Clarisse, la courbure en attribut est infiniment plus simple à implémenter qu'un baker avec cage et raycasting, et couvre l'essentiel des usages. **Clarisse a déjà, d'après les sources indirectes, un shader d'arête basé courbure et un texture node de courbure échantillonnée** (mentionnés dans les annonces produit, https://forum.isotropix.com/viewtopic.php?p=13607) — à vérifier quand le wiki répond.

---

## 5. Les standards d'échange

### 5.1 MaterialX

**(V)** Standard ouvert de description et d'échange de contenu de look-dev : réseaux de shading, patterns, texturing, matériaux imbriqués, **assignations géométriques**. Créé à ILM en 2012, open source en 2017, projet hébergé **ASWF** depuis 2021. Licence **Apache 2.0**. Génération de shaders vers **GLSL, MDL, OSL, Metal, WebGPU**. Dernière version au moment de la recherche : **v1.39.4 (15 septembre 2025)**. — https://materialx.org/

**(V)** v1.39.2 (janvier 2025) : Chiang Hair BSDF, Disney Principled, color ramps génériques, Worley amélioré. v1.39.4 : **WGSL**, images **hex-tiled** et lat-long, espaces NanoColor, fractales 2D, matériaux animés. — https://github.com/AcademySoftwareFoundation/MaterialX/releases

**(V)** Les nodes standard, par catégorie — https://github.com/AcademySoftwareFoundation/MaterialX/blob/main/documents/Specification/MaterialX.StandardNodes.md
- **Texture** : image, tiledimage, latlongimage, **hextiledimage**, **triplanarprojection**
- **Procédural** : constant, ramplr, ramptb, ramp4, splitlr, splittb, randomfloat, randomcolor
- **Bruits** : noise2d/3d, fractal2d/3d, cellnoise2d/3d, worleynoise2d/3d, unifiednoise2d/3d, flake2d/3d
- **Formes** : checkerboard, line, circle, cloverleaf, hexagon, grid, crosshatch, tiledcircles, tiledcloverleafs, tiledhexagons
- **Géométrie** : position, normal, tangent, bitangent, bump, texcoord, geomcolor, **geompropvalue**, geompropvalueuniform
- **Math / logique / canaux / ajustement / compositing** : la liste habituelle
- **Convolution** : heighttonormal, **blur**, ambientocclusion

**(V) Le point critique :** la spec dit que **certains nodes de convolution ne sont pas implémentables dans les applications de ray tracing** et qu'ils existent pour le traitement d'image 2D pur. Confirmé côté implémentation : `mtlxblur` n'est **pas supporté par Karma** ni par la code-gen MaterialX (pass-through dans les autres langages). — https://www.sidefx.com/forum/topic/81561/ et https://www.sidefx.com/docs/houdini/nodes/vop/mtlxblur.html

**(V)** Il n'y a **aucun node de type distance transform ni flood fill** dans la spec MaterialX, et aucun node dédié à la lecture de mesh maps bakées — les données géométriques passent par `geompropvalue`. — analyse de la spec, URL ci-dessus

**(V)** Support tiers — http://materialx.org/ThirdPartySupport.html : USD (via UsdMtlx, HdStorm et HdPrman) ; **Houdini 19+** (Solaris, rendu Karma CPU/XPU) ; **Maya 2024+** (LookdevX) ; **3ds Max 2024+** ; VRED 2024+ ; **visionOS** ; **Unreal 5.1+** (import), 5.3+ (USD) ; Omniverse Kit 1.0.1+ (via MDL) ; **Arnold 5.1+** (référence et rendu) ; **RenderMan 24+** (via HdPrman et Lama) ; **V-Ray 6+** (pattern nodes via VRayScene-USD).

**(V)** État 2026 : **RenderMan 27.3** ajoute l'évaluation **native** des BSDF/EDF MaterialX dans XPU, y compris les réseaux Standard Surface et OpenPBR — https://digitalproduction.com/2026/08/04/renderman-27-3-adds-materialx-to-xpu/. Karma est natif MaterialX en CPU et XPU. Arnold, Redshift et V-Ray passent par des couches d'intégration (Solaris, USD). — https://cglounge.studio/journal/materialx-one-material-standard

**(V)** MaterialX a un **TextureBaker** (classe `TextureBaker`, implémentation GLSL `TextureBakerGlsl`) et un script Python `baketextures.py` pour baker des matériaux procéduraux en textures, **avec support multi-UDIM et cibles de rendu float (HDR)**. — https://github.com/AcademySoftwareFoundation/MaterialX/blob/main/python/Scripts/baketextures.py et https://materialx.org/docs/api/class_texture_baker.html

**(INT)** MaterialX est un excellent **format d'échange de réseaux de shading** et un mauvais **langage de génération de textures**. Il le sait et le dit (la clause sur les nodes de convolution). Pour un addon Clarisse, MaterialX est le bon format de sortie pour les matériaux, et **pas** le bon modèle pour le graphe de texturing.

### 5.2 OpenPBR

**(V)** Fusion d'**Autodesk Standard Surface** et **Adobe Standard Material**, sous la direction du MaterialX TSC, hébergé par l'ASWF. **Spécification v1.1.1, 17 avril 2026.** — https://academysoftwarefoundation.github.io/OpenPBR/

**(V)** Structure en « slabs » empilées : base (mélange métal/diélectrique via `base_metalness`) → dielectric-base (opaque / translucide via transmission) → opaque-base (glossy-diffuse / subsurface) ; plus **Coat**, **Fuzz**, **Thin-film iridescence**, et une émission par slab. Paramètres principaux : `base_weight/color/metalness/diffuse_roughness`, `specular_weight/color/roughness/ior/roughness_anisotropy`, `subsurface_*`, `transmission_*` (dont dispersion et Abbe number), `coat_*`, `thin_film_*`, `fuzz_*`, `geometry_opacity/normal/coat_normal/tangent/coat_tangent`. Implémentation MaterialX de référence fournie. — même URL

**(V)** Adoption : **Maya 2025.3** l'a en natif par défaut ; **3ds Max 2026** en fait le shader de surface par défaut ; Maya 2026 le rend avec Arnold 7.4 / MtoA 5.5 et en Viewport 2.0 ; **Unreal 5.6** supporte largement OpenPBR 1.1 dans Substrate ; implémentations aussi dans Cycles et Redshift. OpenPBR est supporté dans **MaterialX 1.39.3+** et **OpenUSD 0.25.05+**. — https://blog.4dpipeline.com/customer-insights-where-are-openpbr-and-material-x-supported et https://blog.adobe.com/en/publish/2024/06/04/openpbr-surface-v-10-major-step-forward-for-digital-materials

### 5.3 UsdPreviewSurface

**(V)** Inputs complets, types et valeurs par défaut — https://openusd.org/release/spec_usdpreviewsurface.html

| Input | Type | Défaut |
|---|---|---|
| diffuseColor | color3f | (0.18, 0.18, 0.18) |
| emissiveColor | color3f | (0,0,0) |
| useSpecularWorkflow | int | 0 |
| specularColor | color3f | (0,0,0) |
| metallic | float | 0.0 |
| roughness | float | 0.5 |
| clearcoat / clearcoatRoughness | float | 0.0 / 0.01 |
| opacity / opacityMode / opacityThreshold | float / token / float | 1.0 / transparent / 0.0 |
| ior | float | 1.5 |
| normal | normal3f | (0,0,1) |
| displacement | float | 0.0 |
| occlusion | float | 1.0 |

**(V)** `UsdUVTexture` lit les fichiers **y compris les UDIM via le token `<UDIM>` à la Mari** ; outputs r/g/b/a et rgb ; wrap modes black/clamp/repeat/mirror/useMetadata ; **sourceColorSpace raw / sRGB / auto** ; transformation `(textureValue × scale) + bias`.
**(V)** `UsdPrimvarReader_*` existe en float, float2, float3, float4, int, string, normal, point, vector, matrix ; inputs **`varname`** et **`fallback`**, output **`result`**. Le pattern UV canonique est `UsdPrimvarReader_float2(varname="st") → UsdUVTexture.st`.
**(V)** La spec précise elle-même que c'est un shader **minimalement complet**, conçu pour l'interchange de 2018, et que subsurface, anisotropie, tissu exigent des surfaces custom. — même URL

### 5.4 glTF et le channel packing

**(V)** Dans le core glTF 2.0, la texture metallic-roughness encode **roughness en G et metalness en B**, en transfert linéaire ; **R et A doivent être ignorés** s'ils sont présents. — https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html
**(V)** La convention **ORM** de fait est donc **R = Occlusion, G = Roughness, B = Metallic**, puisque le slot R est libre. Des extensions vendeur formalisent des variantes : `MSFT_packing_occlusionRoughnessMetallic` (ORM, ou RMO) et `MSFT_packing_normalRoughnessMetallic`. — https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Vendor/MSFT_packing_occlusionRoughnessMetallic/README.md

**(INT)** La règle de packing à retenir : **on empile dans un même fichier les canaux qui partagent le même espace colorimétrique (linéaire/data) et la même profondeur de bits**. C'est pour ça qu'ORM marche et qu'on ne peut pas y mettre la base color. Une profondeur commune impose aussi le plus exigeant : si la roughness a besoin de 16 bits, les trois y passent.

### 5.5 Nommage en production

**(V)** Formule UDIM : **`1001 + u + (v × 10)`**, coordonnée du coin inférieur gauche, base zéro. Première rangée 1001-1010, deuxième à partir de 1011. — https://learn.foundry.com/mari/Content/user_guide/working_with_patches/using_udim_values.html
**(V)** La convention la plus sûre place le token UDIM **juste avant l'extension** : `asset_map.<UDIM>.ext`. Techniquement l'index peut être n'importe où tant que c'est la seule différence entre les noms. — https://www.craftpbr.com/guides/udim-textures

**(V)** Un exemple de convention de studio complète, formalisée (CAVE Academy) :
```
<SHOW>_<assetType>_<assetName>_surface_texture_<variant>_<lod>_<mapType>_<version>.<udimID>.<filetype>
EOT_character_yuki_surface_texture_default_lod0_base_v001.1001.png
```
— https://caveacademy.com/wiki/general/published-file-naming-convention/assets-published-file-naming-convention/

**(INT)** Ce qui compte dans une convention n'est pas le vocabulaire (`base` vs `basecolor` vs `diffuse`), c'est que **les champs soient à position fixe et le token UDIM isolé**. Tout pipeline qui regroupe des séquences UDIM fait un glob sur le nom en remplaçant l'index ; si l'index n'est pas la seule variation, le regroupement casse.

### 5.6 Color management — la classe d'erreur n°1

**(V)** Règle : **seules les textures qui décrivent une COULEUR sont converties**. `Utility - sRGB - Texture` pour l'albedo/base color ; **`Utility - Raw` pour roughness, normal, metallic, displacement, AO, height** — Raw laisse les valeurs numériques intactes. — https://garagefarm.net/blog/what-is-color-space-and-why-you-should-use-aces

**(V)** Le coût chiffré d'une erreur : une roughness authorée à **0,5** lue à tort en sRGB rend autour de **0,21** — plus brillante et plus sombre que voulu, et **l'écart est maximal au milieu de la plage**, exactement là où vit la variation de matière. Une normal map lue en sRGB perd le détail subtil ou produit du facettage. — https://www.tripo3d.ai/blog/pbr-maps-look-wrong-in-engine

**(V)** Côté Painter spécifiquement, l'analyse la plus fouillée est celle du technical artist Liam Collod : Painter **fusionne display / view / look OCIO dans un seul menu déroulant** ; support partiel des « looks » (édition manuelle de la config nécessaire) ; config livrée en **OCIO v1** et non v2 ; **color picker clampé en 0-1** ; et surtout **aucune option d'espace colorimétrique dans le dialogue d'export** — seuls les défauts projet s'appliquent. Sa formule : il faut toujours savoir d'où on part. — https://liamcollod.xyz/blog/substance-painter-color-management/

**(V)** Détail opérationnel lourd : **OCIO n'est pas activé par défaut** dans Painter, il faut l'activer à la création de chaque projet, et la config vit dans un `config.ocio` embarqué dans le projet. — https://www.adobe.com/products/substance3d/magazine/substance-3d-painter-color-management-with-opencolorio.html

**(V)** Et ACES ne réconcilie que les espaces, le gamma et le tonemapping — **pas les moteurs** : Arnold et V-Ray continueront de différer par leur calcul de rebonds, même parfaitement managés. — https://www.linkedin.com/pulse/aces-color-management-pipeline-computer-graphics-visual-onni-li

**(INT)** Pour un outil maison, c'est la décision de design la plus rentable de tout le document : **tagger le rôle colorimétrique du canal à la SOURCE, pas au fichier**. Un canal `roughness` est *par définition* data ; un canal `base_color` est *par définition* couleur. Si le rôle est porté par le canal et pas par une case à cocher à l'import et une autre à l'export, une classe entière de retakes disparaît. Painter ne l'a pas fait, et c'est sa plus grosse dette.

---

## 6. Ce que font les DCC sans outil de peinture

### 6.1 Houdini — le seul à avoir fermé la boucle

**(V)** **Copernicus** (COPs réécrits, sortis en beta avec 20.5) est un framework GPU de traitement d'image 2D et 3D, avec deux cas d'usage annoncés : **construire des texture maps** et le slap comp. — https://www.sidefx.com/docs/houdini/copernicus/index.html et https://www.sidefx.com/products/whats-new-in-h205/copernicus/

**(V)** La brique clé : **`Rasterize Geometry`** rasterise de la géométrie sur un layer, **y compris des attributs arbitraires** (int/float ≤4 composantes). Moteur Vulkan. Deux modes : caméra, ou **espace UV** via `Rasterize Setup`. Quick-setups Alpha / Position (P monde) / Normal / UV / Depth. — https://www.sidefx.com/docs/houdini/nodes/cop/rasterizegeo.html

**(V)** Le système **`Adjacency`** (node `Geometry to Adjacency`) stocke comment trouver les pixels des îlots UV voisins. Consommateurs : Attribute Sample with Adjacency, Space Transform with Adjacency, Distort with Adjacency, et **`Extrapolate with Adjacency`** qui remplit les zones hors îlots avec l'information des îlots voisins — c'est-à-dire un padding **topologiquement correct**, pas un flood de bordure. — https://www.sidefx.com/docs/houdini/copernicus/adjacency.html et https://www.sidefx.com/docs/houdini/nodes/cop/adjacency_extrapolate.html

**(V)** **SideFX publie une table de correspondance officielle Substance Designer → Copernicus** — https://www.sidefx.com/docs/houdini/copernicus/substance_designer.html :

| Designer | Copernicus |
|---|---|
| Flood Fill (famille) | **Segment by Connectivity**, UV Map by ID, Random Mono, Random RGB |
| Distance | Feather + Extrapolate Boundaries |
| Tile Generator / Tile Sampler | Tile Pattern / Scatter Shapes |
| Warp | Distort |
| Histogram Scan | Remap (Threshold) |
| Ambient Occlusion (HBAO) | Height to Ambient Occlusion |
| Directional Blur | Streak Blur |
| Make It Tile | Tile Pattern + Feather |

**Absents de la table : FX-Map, Pixel Processor, Value Processor, Curvature 2D, Bitmap/SVG.** Le FX-Map n'a aucun équivalent listé.

**(V)** Houdini 21 ajoute **`Bake Geometry Textures` COP** (transfert de données géométriques d'un mesh à un autre), **`Ray Trace` COP** (intersection de rayons contre la géométrie entrante), **`Fill Connected` COP**, et le **support UDIM dans les réseaux COP**. — https://www.sidefx.com/docs/houdini/news/21/copernicus.html

**(V)** **Les Labs bakers sont morts** : `Labs Maps Baker 5.0` et `Labs Simple Baker 2.0` sont marqués remplacés par Bake Geometry Textures COP et Karma Texture Baker LOP, **à retirer en Houdini 23.0**. — https://www.sidefx.com/docs/houdini/nodes/sop/labs--maps_baker-5.0.html

**(V)** Le remplaçant, **`Bake Geometry Textures` COP**, bake entre low et high **à vitesse interactive** : Tangent Normal, Rounded Edge Normal, World Normal, Position, AO, **Curvature**, **Edge**, **Cavity**, Thickness, Height, Alpha, **et des attributs géométriques définis par l'utilisateur**. Entrées low / high / cage optionnelle. Auto-génération de cage avec offset et adoucissement. — https://www.sidefx.com/docs/houdini/nodes/cop/bakegeometrytextures.html

**(V)** Et le **`Karma Texture Baker` LOP**, avec ses codes d'AOV : `Nt` tangent normal, `Rn` rounded normal, `P` position, `N`/`Ng` normales, `Oc` occlusion, `Cu` curvature, `Cv` cavity, `Th` thickness, `Eg` edge, `Ds`/`Vd`/`Vdt` displacement, `Af` alpha ; plus les valeurs de shader (base color, metalness, roughness — **exige MtlX Standard Surface ou OpenPBR**). Modes **Trace / UV Match / Single Mesh**, cage mesh, **Trace Bias**. Karma CPU uniquement, mais le GPU est utilisé pour l'AO et la courbure. Débruiteurs OIDN et OptiX intégrés. **Compatible husk** en ligne de commande. — https://www.sidefx.com/docs/houdini/nodes/lop/karmatexturebaker.html

**(V)** Le vieux **`Bake Texture` ROP** (Mantra) reste documenté, avec son option **UDIM Post Process** qui est la référence du padding : Border Expansion, Fill Background With Average Color, et **Diffuse Fill** (remplissage par diffusion hors îlots). — https://www.sidefx.com/docs/houdini/nodes/out/baketexture.html

**(V)** Le revers : des retours pratiques signalent que **COPs est lent** — modifier un node fait recompiler/recooker tout le réseau et rend Houdini non réactif pendant de longues périodes. — https://github.com/emllnd/copstance

**(V)** Un tiers payant, **COPstance**, porte les nodes Designer manquants vers Copernicus ; **ses nodes Flood Fill sont téléchargeables gratuitement** séparément. — https://copsubstance.com/

### 6.2 Maya / Arnold — le maillon faible

**(V)** Arnold **Render Selection to Texture** convertit éclairage, ombres, shading et textures en un fichier de texture. **Contrainte dure : les UV doivent être uniques** — Arnold n'autorise pas différents sets d'UV, donc les textures tuilées ne fonctionnent pas comme attendu. Contrôles : destination, résolution, qualité d'AA, **choix des AOV**, **choix des UDIM**. — https://help.autodesk.com/view/ARNOL/ENU/?guid=arnold_for_maya_utils_am_Render_Selection_to_Texture_html

**(INT)** Ce n'est pas un baker high→low, c'est un « rends-moi ce shader en espace UV ». Pour du high→low en Maya, la pratique est de sortir vers xNormal / Marmoset / Substance.

**(V)** Ce qui tient réellement debout côté Maya, c'est le shading procédural : `cell_noise` (marbre, granit, cuir), `noise` (fractal multi-octaves), `flakes`, `checkerboard`, `triplanar`, et surtout **`layer_rgba`** qui empile **jusqu'à 8 shaders** de bas en haut avec un mode de blending par couche. — https://help.autodesk.com/cloudhelp/ENU/AR-Maya/files/am-Arnold_for_Maya_User_Guide/shaders/texture/arnold_for_maya_texture_am_Layer_RGBA_html.html

**(V)** Porte de sortie : **OSL supporté depuis Arnold 5.2**, activable par « Enable OSL Shaders » ; les `.osl` placés dans le search path sont **auto-enregistrés comme nodes Arnold**. Limites : pas de support des inputs Array et Matrix, et Arnold préfixe les paramètres par `param_`. — https://help.autodesk.com/view/ARNOL/ENU/?guid=arnold_for_maya_shaders_am_OSL_Shaders_html

**(INT)** `layer_rgba` + `triplanar` + `aiUserData*` + une courbure bakée ailleurs, c'est exactement le pattern « Painter sans Painter » côté Maya. Et c'est aussi, mot pour mot, la structure que Clarisse peut déjà reproduire.

### 6.3 Blender

**(V)** Passes de bake Cycles : Combined, **Ambient Occlusion**, Shadow, **Position**, **Normal**, **UV**, Roughness, Emit, Environment, Diffuse, Glossy, Transmission. Le bake AO **ignore toutes les lumières de la scène**. Mode **Selected to Active** pour le high→low, avec **Cage object**, **Cage Extrusion**, **Max Ray Distance** (disponible **uniquement sans cage**), **Margin**. — https://docs.blender.org/manual/en/latest/render/cycles/baking.html

**(V)** Ce que Blender n'a **PAS nativement** : **curvature, cavity, thickness, color ID, vertex color bake**. D'où SimpleBake / BakeLab2, qui les ajoutent — mais en les **émulant par des setups de matériaux sensibles au nombre d'échantillons**, pas par de vraies passes de renderer. — https://www.toohey.co.uk/SimpleBake/support/common_baking_issues.html

**(V)** La partie solide de Blender, ce sont les **attributs** : le node Attribute lit un attribut par nom (Color / Vector / Fac / Alpha), et `Store Named Attribute` en Geometry Nodes écrit ce que le shader relit. — https://docs.blender.org/manual/en/latest/render/shader_nodes/input/attribute.html
**(V)** Projection sans UV : le node Image Texture en projection **Box** projette sur plusieurs faces et blende, avec un paramètre **Blend** (plus haut = plus lisse). — https://docs.blender.org/manual/en/latest/render/shader_nodes/textures/image.html

### 6.4 Le triplanaire — mécanisme, limites, conventions

**(V)** La formule canonique (Inigo Quilez) :
```glsl
vec3 w = pow( abs(n), vec3(k) );
return (x*w.x + y*w.y + z*w.z) / (w.x + w.y + w.z);
```
avec `n` la normale, `k` la netteté du blend. — https://iquilezles.org/articles/biplanar/
**(V)** Décomposition : `blendWeights = abs(worldNormal)` → `pow(blendWeights, sharpness)` → normalisation somme = 1 ; UV par axe : **projection Y → coordonnées XZ, X → ZY, Z → XY**. — https://www.martinpalko.com/triplanar-mapping/
**(V)** Coût : **3 texture fetches par pixel**, multipliés par map (normal + rough + AO = 9 lookups). Le **biplanaire** d'iq identifie l'axe majeur et l'axe médian et ne sample que **2 projections**, avec passage explicite des gradients pour ne pas casser le mipmapping — qualité quasi identique, 33 % de bande passante en moins. — https://iquilezles.org/articles/biplanar/

**Limites (V sauf mention) :** étirement aux ~45° et sur les faces obliques ; **smearing sur les normales lissées** (sur une arête adoucie, la normale interpolée choisit la mauvaise projection — https://medium.com/@jasonbooth_86226/improved-triplanar-projections-b990a49637f9) ; **texture swimming** en animation/déformation si on projette en world space ; coût ×3 ; **(INT)** aucun contrôle artistique local.

**(V)** La solution au swimming a un nom précis : **Pref** (vertex in reference pose). Arnold expose `coord_space` en **World / Object / Pref** — le plugin pousse les vertices de la pose de repos vers Arnold en plus des vertices déformés. — https://arnoldsupport.com/2013/02/04/pref-coordinates-and-bind-poses/. Redshift a **Object Space** (pas de swimming au déplacement/instanciation) et **Reference Space** (pas de swimming **même en déformation**) — https://docs.redshift3d.com/display/RSDOCS/Tri+Planar. V-Ray a **Local Object / Reference Object** — https://documentation.chaos.com/space/VRAYHOUDINI/113280020

**Implémentations, paramètre par paramètre (V) :**
- **Arnold `triplanar`** : Input, Input Per Axis, Coord Space (Object/World/Pref), Pref Name, Nref Name, **Blend** (0 = aucun blend par défaut → 1), Normal Type, Flip on Opposite Direction, Scale/Rotate/Offset, et **`Cell`** — un motif de tuilage aléatoire projeté à travers des cellules de Voronoï, c'est-à-dire de l'anti-répétition intégrée. — https://help.autodesk.com/cloudhelp/ENU/AR-Core/files/ac-shading/ac-texture-shaders/arnold_user_guide_ac_texture_shaders_ac_texture_triplanar_html.html
- **Redshift `TriPlanar`** : **Blend** (largeur du recouvrement) **+ Blend Power** (courbe de puissance) séparés. Fonctionne pour color, bump **et displacement**.
- **V-Ray** : Texture Mode = Same / Different Per Axis / **Cubic Projection** (une texture par direction, ±X ±Y ±Z) ; randomisation d'offset, de rotation de texture, de frame et **d'axe de projection**, avec Random Mode par Face Material ID / Object Render ID / Particle ID / Instance ID / **User Attribute** ; Use Displaced Surface. **Limite documentée : en IPR GPU, V-Ray Triplanar ne supporte que les bitmaps**, pas les textures procédurales.
- **MaterialX / Karma `mtlxtriplanarprojection`** : trois **URIs de fichiers** (`filex/y/z`), `upaxis`, `blend`, `filtertype`. Il prend des fichiers, pas des branches de shader. — https://www.sidefx.com/docs/houdini/nodes/vop/mtlxtriplanarprojection.html
- **Karma `kma_hextiled_triplanar`** : tuiles hexagonales aléatoirement scalées/tournées pour casser la répétition, signatures Color et Normal, Contrast & Falloff, Triplanar Blend, Seed. Coût ×3 par rapport au hex tiling mono-axe. — https://www.sidefx.com/docs/houdini/nodes/vop/kma_hextiled_triplanar.html

**Piège à documenter (V) :** **la convention de `blend` est INVERSÉE entre implémentations.** Chez V-Ray, des valeurs plus basses produisent des transitions plus nettes. Chez MaterialX/Karma, des valeurs plus hautes donnent un blending plus doux.

**(V)** Pour Clarisse spécifiquement : le **Projection Triplanar** sort les **6 projections** pour piloter des textures, qu'il faut ensuite mélanger avec le shader **Blend Triplanar** de la catégorie Shading ; il existe aussi Projection Cubic (version simplifiée), Cylindrical, Planar, Environment, et **Projection UV** qui sort les coordonnées d'un UV set donné (par défaut l'UV paramétrique). — sources indirectes via les snippets de clarissewiki 3.6/5.0, site injoignable au moment de la rédaction

### 6.5 Les attributs de géométrie — la brique la plus rentable

**(INT)** C'est la partie la plus sous-exploitée du sujet. Une texture peinte n'est qu'un signal spatial ; si le signal peut vivre sur les points du maillage et être interpolé par le renderer, **l'étape texture disparaît entièrement**. Tous les renderers modernes savent le faire, avec cinq vocabulaires différents pour la même chose.

| Écosystème | Terme | Node lecteur |
|---|---|---|
| RenderMan (origine) | primitive variable / primvar | — |
| USD | primvar (`primvars:`) | `UsdPrimvarReader_*` |
| MaterialX | geometric property | **`geompropvalue`** |
| Arnold | user data | `aiUserDataColor/Float/Int/Vector/Bool/Pnt2/String` |
| Redshift | user data | `Color User Data` / `rsAttributeLookup` |
| V-Ray | user attribute | `VRayUserColor` / `VRayUserScalar` |
| Houdini VEX | attribute | `bind` |
| Blender | named attribute | `Attribute` node |

**(V)** Arnold : chaque variante a un **Attr Name** + **Default Value**. Côté Maya la déclaration passe par un attribut custom sur le **shape node** préfixé **`mtoa_constant_`** (`mtoa_constant_MyRed` → user data `MyRed`) ; **les attributs ne sont pas exportés automatiquement**. — https://help.autodesk.com/cloudhelp/2024/ENU/AR-Maya/files/am-Arnold_for_Maya_User_Guide/shaders/arnold_for_maya_shaders_userdata_html.html et https://arnoldsupport.com/2013/01/16/using-the-aiuserdata-shaders/
**(V)** V-Ray : les user attributes se posent sur les **transform nodes**, et la chaîne finale est **la concaténation des attributs du shape ET de tous ses parents le long du DAG path**. — https://docs.chaos.com/pages/viewpage.action?pageId=62446713
**(V)** MaterialX/Karma : `mtlxgeompropvalue` avec Geomprop, **Signature** (un mismatch fait silencieusement tomber sur le fallback) et Default. **Toutes les interpolations sont supportées.** Les primvars string/asset exigent le node `Uniform` séparé. — https://www.sidefx.com/docs/houdini/nodes/vop/mtlxgeompropvalue.html
**(V)** Le chemin retour existe aussi : le SOP **`Attribute from Map`** échantillonne une texture vers un attribut de point, avec remap, filtre, wrap, **expansion UDIM** ; **si aucun UV n'est trouvé, un mapping orthographique par défaut est appliqué**. — https://www.sidefx.com/docs/houdini/nodes/sop/attribfrommap.html

### 6.6 Les bakers externes scriptables

**(V)**
- **sbsbaker** (Substance Automation Toolkit) : **CLI pur**, passes `ambient-occlusion`, `ambient-occlusion-from-mesh`, `bent-normal-from-mesh`, `color-from-mesh`, `curvature`, **`curvature-from-mesh-v2`**, `height-from-mesh`, `normal-from-mesh`… **La résolution s'exprime en puissance de deux (`10` → 1024).** SAT est une **licence séparée et payante**. — https://helpx.adobe.com/substance-3d-sat/command-line-tools/sbsbaker.html
- La suite complète : **sbsbaker, sbscooker, sbsmtools, sbsmutator, sbsrender, sbsupdater** — https://helpx.adobe.com/substance-3d-sat/command-line-tools.html
- **xNormal** : batch par fichiers XML (`xNormal.exe set1.xml set2.xml`). Windows uniquement, plus maintenu activement.
- **Houdini** : `husk` pour Karma Texture Baker, `hython`/`hbatch` pour ROP Image Output COP. **Le plus scriptable du lot.**
- **Blender** : `blender --background --python bake.py`, mais **fuite mémoire documentée entre deux bakes** — la pratique est de relancer Blender par objet depuis un wrapper. — https://blenderartists.org/t/b3-2-automatic-bake-sequence/1416420
- **Marmoset Toolbag** : API Python (`BakerObject`, `BakeGroup`, `bake()` vers PSD multi-calques), mais **pas un vrai headless** — Toolbag démarre son UI. Inventaire complet de ses maps : Normals, Normals (Object), Height, Position, **Curvature, Convexity, Concavity** (séparées), **Thickness**, Bent Normals, AO (avec floor, ignoreGroups, **addCavity**), Diffuse/Specular/Complete Lighting, **Material ID, Object ID, Group ID, UV Island** (export SVG), **Wireframe**, Alpha Mask, Albedo, Gloss, Roughness, Metalness, Emissive, Transparency, **Vertex Color**. — https://gist.github.com/cecilemuller/a6f64759a1b578e6381849c93cc5f874 et https://marmoset.co/toolbag/baking/

**(INT)** Que Marmoset et Houdini Labs exposent tous deux **Convexity et Concavity séparément** (et pas seulement une courbure signée) n'est pas un hasard : ce sont deux masques différents (usure d'arête vs crasse de creux), et les fusionner dans un seul canal signé oblige l'artiste à les re-séparer par un Levels à chaque usage.

---

## 7. Les points de douleur réels

### (a) Ce qui tue un outil de peinture

**a.1 — La performance qui s'effondre exactement quand l'asset devient sérieux.**
**(V)** Cas documenté : **5 UDIM en 4K, 4,6 M triangles, 7 mesh maps 4K, ~30 calques**, sur RTX 4090 / Ryzen 9 7950X / 64 Go / NVMe. Basculer la visibilité d'un calque : 30 secondes. Un coup de pinceau : 30 secondes. Aucune erreur dans le log. **Et ce n'est qu'un seul texture set.** — https://community.adobe.com/bug-reports-58/substance-painter-with-udim-works-super-slow-it-s-hard-to-work-with-it-1186296
**(V)** Dans le même fil, **Adobe reconnaît le problème et en donne la cause** : désactiver un calque **au milieu ou en bas de la pile déclenche un recalcul complet de la pile**. C'est un aveu d'architecture — le coût n'est pas linéaire dans la profondeur.
**(V)** Autres mesures : 3 à 20 minutes pour un seul coup de pinceau sur un gros projet ; dégradation progressive après 15-30 min (fuite mémoire apparente) — https://community.adobe.com/bug-reports-58/the-app-always-slows-down-after-a-certain-amount-of-time-1186511
**(V)** Le mal est **symétrique chez Mari** : hang > 5 min pour retirer un objet, 4-5 min pour importer un OBJ avec une texture 4K, > 10 min puis crash pour créer un canal sur 6 patches. Foundry documente officiellement des imports UDIM plus lents en Mari 4 qu'avant et des ralentissements UI selon les versions de projet. — https://learn.foundry.com/mari/Content/release_notes/4.x/Mari_4.7v1_release_notes.html
**(V)** La PM de Painter chez Adobe reconnaît que pour les utilisateurs avancés le défi est la performance et l'optimisation du workflow, et que la migration vers Vulkan visait le scaling. — https://80.lv/articles/3d-artist-on-substance-3d-painter-s-role-in-modern-pipelines

**(INT)** Ce qui fait abandonner n'est pas « c'est lent », c'est **le caractère non prévisible**. L'artiste ne peut pas anticiper le moment où son asset franchira le seuil. Un outil qui dégrade proprement (proxy, tuiles, résolution adaptative — ce que fait Mari avec ses mipmaps de secours) est pardonné. Un outil qui passe de fluide à inutilisable en ajoutant un calque ne l'est pas.

**a.2 — La falaise VRAM, pas la pente.**
**(V)** Doc officielle Adobe : **plus de 2 Go de VRAM requis pour un export 8K** ; l'export consomme beaucoup de RAM et **crashe si la mémoire virtuelle est trop petite**. Le **TDR de Windows** est décrit par Adobe comme trop restrictif pour Painter par défaut — c'est-à-dire que l'OS tue le GPU. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/technical-support/technical-issues/stability-issues/crash-during-export

**a.3 — Le fichier projet, et l'impossibilité de versionner.**
**(V)** Adobe documente la cause : le projet embarque tout (mesh traité, mesh maps bakées, matériaux, bitmaps, brushes, cache de previews) pour rester autonome ; **les mesh maps bakées sont le premier contributeur au poids**. Mitigations officielles : File > Clean, baisser la résolution, Save and Compact. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/technical-support/workflow-issues/project-issues/projects-are-really-big
**(V)** Terrain : `.spp` à **5 Go** après un bake high→low, poids qui ne redescend pas après suppression du high poly. Une routine antérieure (supprimer les mesh maps + Clean pour passer de 2-3 Go à ~100 Mo avant de commiter) **a cessé de fonctionner**. — https://polycount.com/discussion/203870/substance-painter-huge-files
**(V)** Un plugin tiers existe **uniquement pour contourner ça** : `spp-archiver` rebake toutes les mesh maps à résolution minimale. — https://github.com/Matusson/spp-archiver

**(INT)** C'est le point le plus sous-estimé et le plus déterminant en studio. Un format **binaire, monolithique, multi-Go, qui change intégralement à chaque save, sans merge possible** est incompatible avec git/Perforce, avec la revue et avec le travail à plusieurs. Personne n'écrit « j'ai abandonné Painter à cause du .spp » — mais qu'un écosystème de plugins de contournement existe prouve que la douleur est structurelle, pas anecdotique.

**a.4 — Le re-import de géométrie : la peur de tout perdre.**
**(V)** Mécanique officielle : Painter **ne stocke pas la peinture en UV**, il rejoue les strokes à partir de (stroke, position caméra, bounding box) et reprojette. Si la géo a beaucoup changé, ou si les **unités/échelles diffèrent**, le process échoue — et **en cas d'échec, tous les canaux créés par l'utilisateur sont supprimés, avec les mesh maps**. Recommandation d'Adobe : sauvegarder avant tout re-import. — https://community.adobe.com/bug-reports-58/substance-painter-deletes-all-the-work-when-geo-is-updated-1186204

**(INT)** En VFX, la géo change *toujours*. Un outil dont le contrat implicite est « ne change pas ton mesh » perd sa place dès la première review. C'est la douleur qui ne se voit pas sur un asset de démo et qui tue l'outil en production.

**a.5 — Le baking : cage, ray distance, skew.**
**(V)** Cage trop fine → rayons qui traversent ou ratent → sorties noires/bruitées. Détail agaçant : **avec une cage custom, Max Frontal/Rear Distance sont verrouillés dans Painter**, il faut retourner régler ça dans le DCC. — https://community.adobe.com/questions-59/baking-issues-in-substance-painter-suspecting-inner-cage-rays-not-reaching-the-model-629548
**(V)** Sur les seams : causes documentées = UV non alignées à la grille de pixels, résolution insuffisante, padding mal réglé, ngons non triangulés, densité de texel hétérogène. Et le détail qui compte : **certaines seams visibles dans le viewport n'apparaissent pas dans les textures exportées** — l'outil ment à l'artiste pendant qu'il travaille. — https://polycount.com/discussion/225266/substance-painter-and-visible-seams

**a.6 — Ergonomie et répétitivité.**
**(V)** Un utilisateur polycount de longue date : **pas d'actions enregistrables** (il faut reconstruire la même structure de calques à la main, là où Photoshop le fait en un clic), **anchors à poser calque par calque**, pas d'auto-masking immédiat pour les cavités. Demande récurrente et significative : **« copier l'approche Mari » — layers OU nodes, au choix de l'artiste.** — https://polycount.com/discussion/231867/substance-painter-vs-photoshop-or-even-vs-corel-painter
**(V)** Le **flatten**, demandé depuis des années, est arrivé en **Painter 12.0 (mars 2026)**, présenté explicitement comme réponse aux problèmes de performance. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/layer-stack/flatten-layers

**a.7 — Le cas le plus instructif : pourquoi les gens refusent le texture paint de Blender, alors qu'il est gratuit.**
**(V)** Fonctions cachées dans des sous-menus au lieu d'être visibles pendant qu'on peint ; mise en place pénible avec trop de choses qui peuvent mal tourner et **difficulté à diagnostiquer quand ça se passe mal** ; **suppression accidentelle de texture** en touchant un panneau sans rapport ; **pas d'autosave** du travail de texture. — https://blenderartists.org/t/blender-texture-painting-vs-substance-painter/1391186

**(INT)** Ce fil vaut plus que tous les autres pour un outil maison, parce que le prix n'est pas en cause. Le rejet porte sur la **découvrabilité**, la **diagnosticabilité** et la **sécurité du travail**. Trois choses qui ne coûtent presque rien à bien faire, et qui ne se rattrapent jamais après coup.

### (b) Ce qui fait renoncer au procédural pur

**(V)** Retours très durs sur Substance Designer, venant d'utilisateurs de longue date : système de nodes jugé chronophage et surcompliqué pour des éditions de masse triviales. — https://polycount.com/discussion/228333/are-people-actually-use-substance-designer-for-a-job
**(V)** Le « graphe spaghetti » n'est pas un fantasme de détracteurs : **Adobe communique dessus elle-même** en vendant la fonction Flow Highlight comme remède. Les artistes décrivent se perdre après des heures si on ne tient pas le graphe propre, le désordre s'aggravant à l'approche du node de sortie. — https://medium.com/gametextures/a-substance-designer-deep-dive-2d5fd9c557e8
**(V)** Painter offre un résultat **moins contraint par les règles procédurales** ; le procédural reste peu répandu pour le stylisé peint à la main. — https://www.gamedeveloper.com/art/procedural-texturing-for-hand-painted-stylized-character-pipelines
**(V)** Et il n'y a **pas vraiment d'alternative** à Designer ; les substituts sont jugés loin du compte. — https://polycount.com/discussion/211739/can-we-replace-substance-designer-with-something

**(INT)** La douleur réelle du procédural n'est pas « c'est difficile », c'est que **le coût marginal d'une note de réalisateur locale est disproportionné**. « Mets une tache de rouille ici, juste ici, parce que le plan la montre » est gratuit au pinceau et peut coûter une refonte de branche du graphe. Un outil procédural qui n'offre **aucune échappatoire de peinture locale** se fait rejeter au premier retour client, pas à l'apprentissage. C'est, à mon sens, la contrainte de design n°1 pour un outil de texturing par nodes dans Clarisse : **il faut un moyen de poser une valeur locale, même grossier** — un projecteur, un masque peint en 2D importé, un gizmo de forme, une sélection d'îlots. Sans ça, tout l'édifice procédural est invalidé par une note de trois mots.

### (c) Pipeline et échange

Déjà couvert en §5.6 pour le color management. À ajouter :

**(V)** « Ce que je vois n'est pas ce que je rends » : le LUT viewport par défaut de Substance est jugé problématique et les résultats varient d'un moteur à l'autre. Contournement officiel d'Adobe pour Arnold : **utiliser le même HDRI dans le moteur que dans Painter**. — https://experienceleague.adobe.com/en/docs/substance-3d/ecosystem/renderers/arnold/arnold-substance-painter
**(V)** Un outil tiers existe uniquement pour recâbler automatiquement les textures Painter vers Arnold / V-Ray / Redshift / RenderMan dans Maya — signe que le branchement manuel est assez douloureux pour justifier un outil. — https://github.com/Strangenoise/SubstancePainterToMaya
**(V)** Aveu direct d'Adobe sur USD dans Painter : ils ne sont pas encore au niveau, et gérer les variants matière implique de redessiner la logique des Texture Sets **et tout le système d'import de mesh**. — https://80.lv/articles/3d-artist-on-substance-3d-painter-s-role-in-modern-pipelines
**(V)** Le poids en aval : la conversion en `.tx` tuilé mipmappé est la pratique standard parce qu'elle ne charge que le niveau de mip nécessaire ; des sets qui demanderaient 8 Go passent. Les workflows UDIM **multiplient la VRAM par le nombre de tuiles**. — https://novedge.com/blogs/design-news/v-ray-tip-v-ray-texture-optimization-mipmaps-resolutions-and-formats
**(V)** Licences : **novembre 2019**, fin des perpétuelles Substance Pro, annoncée discrètement sur le forum Adobe et pas par les canaux Substance. — https://www.cgchannel.com/2019/11/adobe-changes-licensing-for-substance-products/. Point critique pour un studio : **les licences flottantes ne sont disponibles que pour les perpétuelles legacy** — https://substance3d.adobe.com/documentation/spdoc/floating-license-149291145.html. Point critique VFX : les éditions **Linux natives** des outils Substance ne sont accessibles que via abonnement Teams ou perpétuelles Steam, et CG Channel note que les studios VFX sur pipelines Linux ont un choix limité d'outils d'authoring matériau — https://www.cgchannel.com/2026/05/instamat-and-instalod-now-support-linux-natively/

### (d) Ce qui fait qu'un outil est ADOPTÉ malgré ses défauts

**(V)** La source la plus dense est Andy Green, 15 ans de pipeline art chez Bossa Games — https://andytech.art/tools-are-easy-pipelines-are-hard-15-years-building-an-art-pipeline-at-bossa-games :
- **Si le contournement est plus rapide, les gens l'utiliseront.** Une mise en place longue pousse mécaniquement au contournement, et le contournement tue l'adoption.
- **Les échecs silencieux détruisent la confiance.** Sans confirmation qu'une action a abouti, l'artiste se méfie de l'automatisation.
- **Cacher l'implémentation ne rend pas capable, ça rend dépendant** : quand l'outil casse, l'artiste n'a aucun modèle mental.
- Chiffrage d'un gain qui convainc : passer un export de 15-30 s à un clic libère 5-10 min/jour/artiste — visible, cumulatif.
- **Messages d'erreur explicites** plutôt que sortie console cryptique.
- **Doc courte, proche de l'outil** : une aide au clic droit sur la shelf bat un manuel.
- Le signal d'adoption réelle : un artiste qui *demande* à réutiliser le pipeline dans son nouveau job.

**(V)** Convergent, côté 80.lv : plus un outil est intuitif, plus il a de chances d'être réellement utilisé — les outils inutilisés n'apportent aucune valeur ; **intégrer l'outil dans l'espace familier** (menus custom dans l'éditeur) augmente l'adoption ; ce qui déclenche le rejet, c'est ce qui paraît confus, ce qui ralentit, ce qui exige une longue explication. Douleurs à viser en priorité : **tâches de setup répétitives, validation, nettoyage**. — https://80.lv/articles/technical-artist-on-building-tools-pipelines-and-blending-art-with-engineering

**(V)** Pourquoi Painter a gagné malgré tout : le trio **feedback instantané dans le viewport** + **smart materials pré-montés** + **adaptation automatique au mesh via les mesh maps**, qui donne un résultat plausible sans rien comprendre. — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/features/smart-materials-and-masks

**(V)** Et l'avertissement le plus utile du dossier : **Ptex**. Créé par Disney parce que les UV étaient un goulot d'étranglement, en production dès *Bolt* (2008), publié en open source, techniquement supérieur sur le papier — **et il n'est jamais devenu le standard.** C'est UDIM qui a gagné, parce qu'UDIM s'intégrait à l'existant : parsing trivial d'un nom de fichier, support universel, et les artistes savaient déjà faire des UV. — https://www.fxguide.com/fxfeatured/ptex_the_other_side/ et https://www.fxguide.com/fxfeatured/udim-uv-mapping/

**(INT)** La supériorité technique ne fait pas l'adoption. La compatibilité avec ce que les gens font déjà, si.

---

## 8. Synthèse — ce qui manque à un graphe de nodes, et ce que Clarisse a déjà

### 8.1 Les cinq manques structurels, par ordre de difficulté

| # | Manque | Pourquoi un shading graph ne peut pas | Comment le combler |
|---|---|---|---|
| 1 | **Contexte d'évaluation en espace texture à résolution déclarée** | pas de pixel, seulement un point 3D | **Clarisse l'a déjà** : UV Baking / Projection Baking du Layer 3D, avec UDIM, AOV et edge padding |
| 2 | **Opérateurs à voisinage** (blur, distance, slope blur) | pas d'accès aux voisins (V : clause MaterialX sur les nodes de convolution) | ils deviennent triviaux dès que 1 est résolu — ce sont des filtres raster |
| 3 | **Identité par région** (flood fill) | notion d'objet absente d'une évaluation par point | idem, dès que 1 est résolu : segmentation par connexité sur un raster |
| 4 | **Pile ordonnée avec blend par canal + anchors** | un DAG n'a pas d'ordre sémantique ni de retour contrôlé | c'est une couche d'UI et de sémantique au-dessus du graphe, pas un problème de moteur |
| 5 | **Générateur de motifs hiérarchique** (FX-Map) | — | le plus coûteux, et le plus facile à contourner : scatter de géométrie + rasterisation (approche Houdini), ou renoncer et se contenter des bruits |

### 8.2 Ce que Clarisse a déjà, et qui change le calcul

**(V, sources indirectes — wiki injoignable, à revérifier)**
- **UV Baking / Projection Baking** via le Layer 3D : rendu dans l'espace UV d'une ou plusieurs géométries, mode projection low→high, accès aux **AOV**, aux séquences, **gestion automatique des UDIM et de l'edge padding** via un script Python fourni dans la shelf par défaut. C'est le point 1 du tableau, résolu.
- **Projections** : Triplanar (6 textures, à mélanger avec Blend Triplanar), Cubic, Cylindrical, Planar, Environment, UV (avec choix du UV set).
- Un **texture node de courbure échantillonnée** et un **shader d'arête basé courbure** pour l'usure.
- **OSL** pour la génération de motifs scriptée.
- Un **exporteur USD** (5.0) et, côté Angie, un support MaterialX annoncé.

**(V)** Contexte à garder en tête : **le développement de Clarisse est arrêté depuis avril 2023**, confirmé par le support Isotropix. Les licences existantes restent valides indéfiniment. Site passé en mode connexion obligatoire, doc et forum en 404. — https://www.cgchannel.com/2023/04/isotropix-may-have-discontinued-clarisse-and-angie/

**(INT)** Ce qui, précisément, rend un addon C++ pertinent plutôt qu'absurde : l'outil est figé, donc la cible ne bouge plus, et il n'y aura jamais de version officielle qui rendrait le travail caduc. Mais ça impose aussi une contrainte de sortie : **tout ce qui est produit doit pouvoir sortir de Clarisse** — en EXR UDIM nommés selon une convention stable, et si possible en MaterialX. Ne jamais faire du travail qui ne vit que dans le .project.

### 8.3 Les décisions de design que je recommanderais

**(INT, entièrement — mais adossé aux points vérifiés ci-dessus)**

1. **Construire d'abord le baker, pas le graphe.** Courbure, AO, position, world-space normal, thickness, ID. Sans substrat, aucun générateur ne sert à rien — c'est le constat commun à Painter (mesh maps), Designer (mesh-based generators) et Mari (Geo-Channels).
2. **Commencer par la courbure en ATTRIBUT avant la courbure en MAP.** Deux floats par point (convexité, concavité séparées, comme Labs et Marmoset), lus par un node de shading. Ça ne demande ni cage, ni raycasting, ni UV, et ça couvre la majorité des usages.
3. **Le contexte espace-texture est le verrou : y aller par le baking existant.** La stratégie la plus économique n'est pas d'ajouter des nodes de flou au shading graph — c'est de faire tourner un **petit graphe raster en espace UV**, via le Layer 3D, dont la sortie est une texture UDIM que le shading graph consomme normalement. Le graphe de texturing et le graphe de shading restent deux choses distinctes, comme chez Adobe.
4. **Porter en priorité six opérateurs, dans cet ordre :** Blur, **Distance**, **Flood Fill** (+ to Random Grayscale / to Gradient), **Slope Blur**, Directional Warp, Curve/Levels. C'est le noyau. Le reste est du confort.
5. **Décider le rôle colorimétrique au niveau du CANAL, pas du fichier.** Un canal `roughness` est data par définition. C'est la dette la mieux documentée de Painter, et elle ne coûte rien à éviter au départ.
6. **Prévoir l'échappatoire locale dès le jour un.** Un projecteur, un masque 2D importé, une sélection d'îlots — même grossier. Sans ça, une note de réal de trois mots invalide tout l'édifice procédural.
7. **Ne jamais échouer en silence, et versionner ce qui sort.** Les deux critères d'adoption les plus cités par ceux qui ont construit des pipelines. Un format texte/graphe mergeable pour la recette, des EXR UDIM pour le résultat — jamais un binaire monolithique.
8. **Documenter la convention de blend du triplanaire.** V-Ray et MaterialX sont inversés l'un par rapport à l'autre. C'est un piège utilisateur classique et gratuit à éviter.

---

### Réserves et trous à combler

- **`clarissewiki.com` injoignable (DNS)** pendant toute la session : l'inventaire exact des texture operators de Clarisse 5.0, la page UV Baking et la page Triplanar n'ont pas pu être lues directement. Tout ce qui concerne Clarisse ici vient de snippets d'index, d'annonces produit CG Channel et du README de `clarisse_survival_kit`. **À refaire en priorité.**
- `helpx.adobe.com` renvoie **403** à la lecture automatisée (les mêmes pages passent par `experienceleague.adobe.com`). Idem `docs.blender.org`, `docs.marmoset.co`, `polycount.com` (contenu récupéré via index de recherche) et `reddit.com` (inaccessible).
- Deux articles support Foundry sur le dimensionnement VRAM du virtual texturing (Q100313, Q100078) renvoient 403 — ils contiennent la formule exacte, à ouvrir dans un navigateur si le sujet devient important.
- La section « Convolution Nodes » de la spec MaterialX n'a pas pu être lue en entier (fichier tronqué par le convertisseur) ; la clause citée l'est via le forum SideFX et la doc du node Houdini, deux sources concordantes.
