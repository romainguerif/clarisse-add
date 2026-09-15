# Le baking low-poly / high-poly : ce que font les autres

> Recherche menée le 15 septembre 2026 par un agent dédié, sur documentation
> constructeur (Marmoset, Adobe/Substance, Blender, Khronos) et, faute de mieux,
> sur Polycount pour xNormal — dont le site et le wiki sont hors ligne. Le corps
> du document commence à la section 1 et n'a pas été retouché. Sa dernière
> section liste ce qu'il n'a **pas** pu vérifier ; elle se lit avant de
> construire quoi que ce soit dessus.
>
> Ce document dit ce que font **les autres outils**. Ce que Clarisse sait déjà
> faire est dans `texturing-plan.md`, et l'inventaire mesuré du bake natif est
> en cours au moment où j'écris.

## Les huit points qui décident de l'architecture

**1. La granularité n'est pas l'objet, c'est le groupe.** C'est la réponse à la
question « pourquoi mes objets doivent-ils être séparés ». Aucun outil ne bake
« un low, un high, une image » : tous partitionnent. Substance le fait par
**appariement de noms** (`_low` / `_high`, sensible à la casse), Marmoset par
**bake groups** déduits des mêmes suffixes (insensible à la casse, lui). Et le
mécanisme qui empêche la pièce A d'imprimer son voisin B n'est ni la distance ni
la ruse : **quand on bake A, B n'est pas dans la structure d'accélération**.
C'est la seule méthode fiable ; la cage serrée et l'exploded bake ne sont que
des rattrapages.

**2. Un jeu de textures, c'est un matériau — et c'est un axe indépendant de
l'UDIM.** Substance crée un texture set **par material ID trouvé dans le mesh**,
point. Vingt sous-objets partageant un matériau font **un** jeu ; un objet
unique portant cinq matériaux en fait **cinq**. Marmoset sépare proprement les
deux axes : *Multiple Texture Sets* se règle **par matériau**, *UDIM* se déduit
**du placement des UV**, et il prévient qu'on ne peut pas piloter le premier
depuis un seul matériau. **Donc : groupe de projection et cible d'écriture sont
deux notions distinctes, et il ne faut pas les confondre dans le modèle de
données.**

**3. Une cage n'est pas un décalage de normale.** Deux différences, et les deux
comptent. La direction du rayon est celle de **la cage**, pas du low-poly ; et
la cage est **lissée**, c'est-à-dire un seul vecteur par position même là où le
low-poly a des normales dédoublées. Sans ce lissage, une arête dure fait
diverger deux directions et ouvre un **trou de projection** entre elles. C'est
pour ça qu'un simple offset le long des normales ne marche pas sur un modèle
qui a des hard edges — c'est-à-dire sur tout modèle réel.

**4. Le skew est géométrique, pas un défaut d'implémentation.** Lisser la cage
donne une direction moyenne qui ne pointe dans l'axe d'aucune des deux faces :
tout relief posé près d'une arête est enregistré penché. **On ne peut pas avoir
à la fois « pas de trou » et « pas de skew » avec une seule direction par
sommet.** La réponse de Marmoset est une carte 512×512 qui interpole par texel
entre normale de cage et normale de face — noir vaut correction totale. C'est
trois canaux par texel au total : où partir, dans quelle direction, jusqu'où.

**5. Baker en object space, convertir ensuite.** C'est la recommandation
d'architecture la plus utile du dossier. Une normal map object-space n'a
**aucune convention à respecter** : ni base tangente, ni Y+/Y−, ni triangulation
figée, ni problème d'UV miroir. On la convertit en tangent-space après coup,
avec la base du moteur cible en paramètre — c'est exactement ce que fait
Handplane. Ça découple le problème de projection du problème de convention, et
ça laisse un seul chemin de code là où il y en aurait cinq.

**6. Les fibres ne se bakent pas par projection, et il ne faut pas essayer.**
Vérifié : **aucun baker ne projette depuis des courbes**. Substance, Marmoset,
xNormal et Blender opèrent tous sur des triangles. Ce que fait la production,
c'est un **rendu orthographique cadré sur le quad**, dont on récupère les AOV —
diffus, alpha, normale, profondeur. Autrement dit ce n'est pas du baking, c'est
du rendu. Et Clarisse sait déjà rendre. Les deux fonctions sont distinctes ; les
confondre ferait perdre du temps sur notre chantier de toiles et de fibres.

**7. L'anti-aliasing coûte ce qu'il a l'air de coûter, et ne sert pas à ce qu'on
croit.** 2×2 vaut **quatre fois** le temps, 8×8 en vaut **soixante-quatre**. Et
Adobe recommande explicitement, contre l'intuition, de monter les **rayons
secondaires** plutôt que l'AA quand c'est le bruit qui gêne : l'AA traite
l'escalier géométrique, pas le bruit de Monte-Carlo. Le dithering, lui, permet
de baisser le nombre de rayons à qualité perçue égale.

**8. L'UDIM ne coûte presque rien si l'architecture est bonne.** La formule est
`1001 + u + 10·v`, dix colonnes maximum. Algorithmiquement, toute la différence
tient en une ligne : rasteriser dans l'image de la tuile avec les UV
fractionnaires. **Le high-poly et sa structure d'accélération sont partagés
entre toutes les tuiles** — une construction, N images. Ce qui coûte, c'est de
ne pas l'avoir prévu.

## Ce qui doit voyager avec la géométrie

Le dossier le détaille en §7.4, et c'est la liste à garder sous la main quand on
décidera ce qu'on lit à l'import : **nom du mesh** (pour l'appariement),
**matériau par face** (pour le jeu de textures et la map d'ID), **hiérarchie**
(en repli quand les noms ne suivent aucune convention), **UV du low**,
**normales avec leurs ruptures** — les hard edges doivent survivre à l'import,
sinon la cage est fausse —, et une **triangulation figée**, faute de quoi on
récupère des erreurs de lissage en croix.

---

# BAKING HIGH‑POLY → LOW‑POLY : ce que font réellement Substance, Marmoset, xNormal et Blender

*(tous les chiffres en gras sont sourcés ; une section « non vérifié » est à la fin)*

---

## 1. L'algorithme de projection

### 1.1 Le principe, tel que documenté

Marmoset le formule de la façon la plus utile pour un implémenteur :

> « the geometry from the high poly source mesh is projected (ray traced) onto the low poly mesh. […] imagine a camera looking at the high poly and capturing the direction of the surface for every pixel in the normal map. […] **For each pixel, the camera angle is set by the normal direction of the cage.** »
> — https://docs.marmoset.co/docs/setting-up-a-bake-project/

Point crucial : **la direction du rayon n'est pas la normale du low‑poly, c'est la normale de la CAGE**. C'est la différence centrale entre un baker naïf et un baker correct.

Blender décrit le sens inverse (rayon rentrant) :

> « The rays are cast **from the low-poly object inwards towards the high-poly object**. »
> — https://docs.blender.org/manual/en/latest/render/cycles/baking.html

Les deux descriptions sont le même algorithme vu des deux bouts : on part d'un point gonflé (la cage), on tire vers l'intérieur. Substance expose littéralement les deux moitiés du segment : **Max Frontal Distance** = « how far above the low-poly surface the ray should start », **Max Rear Distance** = « how far below the low-poly surface the ray should stop » (https://experienceleague.adobe.com/en/docs/substance-3d/bakers/bakers-settings/common-parameters). Donc : segment de ray‑cast `[P + n·frontal , P − n·rear]`, et non un rayon infini.

### 1.2 Ce qui décide de la ray distance

Trois régimes, par ordre de sophistication :

| Régime | Qui l'implémente | Ce qui fixe la distance |
|---|---|---|
| Distance uniforme (offset scalaire) | Substance (Frontal/Rear), Blender (`cage_extrusion`, `max_ray_distance`), xNormal (« uniform ray distances », mode par défaut) | Une valeur globale, éventuellement **relative à la bounding box** (Substance : option *Relative to Bounding Box*) |
| Cage maillée explicite | Blender (*Cage Object*), Substance (*Cage File*), xNormal (*Use cage*), Marmoset (cage interne) | La position de chaque vertex de la cage |
| Cage + carte d'offset peinte | Marmoset uniquement | Une texture **512×512** qui module l'offset par texel |

Valeurs par défaut vérifiables dans l'API Blender (https://docs.blender.org/api/current/bpy.types.BakeSettings.html) :
- `cage_extrusion` : **défaut 0.0**, range [0, ∞]
- `max_ray_distance` : **défaut 0.0**, et **0 = pas de limite**
- `use_cage` : **défaut False**
- et « **Ray distance is only available when not using Cage** » (manuel) — c'est-à-dire que cage et ray distance sont mutuellement exclusifs chez Blender.

Chez Substance, dès qu'on fournit un *Cage File*, **les champs Frontal/Rear sont verrouillés** (rapporté de façon constante par la communauté, ex. https://polycount.com/discussion/193126/ — voir la section « non vérifié »).

Marmoset a ajouté récemment le troisième terme, séparé de la cage :

> « **Toolbag 5.03 introduced a Maximum Ray Distance slider in the Low object**, which can be used to limit how far Baker rays travel from the cage during projection. […] when baking chain mail armor, rays can pass through the gaps between the rings and intersect the back side of the chain »
> — https://docs.marmoset.co/docs/cage/

Autrement dit, en 2026 le modèle complet est : **origine = cage, direction = normale de cage, longueur = min(distance cage→low, maxRayDistance)**.

### 1.3 CAGE vs simple offset de normale — la vraie différence

Un offset de normale, c'est `P' = P + n·d` avec `d` constant. Une cage, c'est un maillage **de même topologie** dont chaque vertex est déplacé arbitrairement. Trois différences opérationnelles :

**a) La cage lisse les normales de projection.** C'est le point que tout le monde rate. Marmoset :

> « a smoothed (or averaged) cage **ignores the low poly mesh normals** when determining the projection direction. **Smoothing the cage is essential to ensure the baked result is seamless, with no gaps in the projection along hard edges.** An unsmoothed cage uses the explicit mesh normals of the low poly for projection. This method **results in gaps or seams at hard-edge borders** and is generally not recommended. The main benefit […] it can yield less-skewed detail. »
> — https://docs.marmoset.co/docs/cage/

Donc sur un low‑poly avec hard edges (normales dédoublées), un offset le long des normales *explicites* fait **éclater la cage aux arêtes dures** : deux directions divergentes, un trou de projection entre les deux. La cage lissée (moyenne des normales de face, un seul vecteur par position) referme le trou. Substance fait la même chose via l'option **Average Normals** : « computes the average normal of a vertex » (https://experienceleague.adobe.com/en/docs/substance-3d/bakers/bakers-settings/common-parameters), et Marmoset via **Smooth Cage** dans l'onglet Geometry (https://docs.marmoset.co/docs/baking-attributes/).

**b) La cage borne la distance *par texel*.** Marmoset : « **Cages tell the rays the maximum distance to fire. This helps control the rays on concave faces from projecting onto themselves or other faces.** » (https://docs.marmoset.co/docs/cage/). Un offset uniforme est un compromis unique pour tout le modèle : trop court là où le high dépasse (rayons qui ratent → texels noirs), trop long ailleurs (rayons qui traversent et tapent la mauvaise pièce).

**c) La cage permet de dévier la direction.** Puisque les vertices sont libres, le vecteur `cageVert − lowVert` n'est plus forcément colinéaire à la normale. C'est ce qui permet la correction de skew (§2).

### 1.4 Quand la cage est indispensable

Consensus des docs :
- Modèles **concaves** ou à parois rapprochées (auto‑intersection des rayons) — https://docs.marmoset.co/docs/cage/
- **Hard edges** + UV splits sur le low‑poly (sinon gaps aux bordures) — idem
- Objets composés de plusieurs pièces proches, si on ne fait pas d'exploded bake (§7)
- Détails à dépassement **très variable** (un boulon de 5 mm et une poignée de 5 cm sur la même pièce) — sinon il faut choisir entre rater le boulon ou traverser la poignée

À l'inverse, Blender note un cas où la cage est *contre*-indiquée : « **it is a preferable method when baking into planes to avoid the need of adding extra loops around the edges** » (sans cage, les rayons épousent les normales du mesh).

### 1.5 Formats de cage

| Outil | Format | Contrainte |
|---|---|---|
| **Blender** | Objet de scène (*Cage Object*) | « Both meshes need to have **the same Topology (number of faces and face order)** » — https://docs.blender.org/manual/en/latest/render/cycles/baking.html |
| **Substance 3D Painter/Designer** | Fichier mesh externe (*Cage File*, .fbx/.obj) | « must **match base mesh vertex count** » — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/baking/how-to-bake-mesh-maps |
| **xNormal** | `.SBM` (format natif, cage embarquée, exportée depuis le Projection Modifier de 3ds Max) **ou** un OBJ séparé ; il faut cocher **Use cage** dans la liste low‑poly sinon la cage du .SBM est ignorée | https://polycount.com/discussion/115790/exporting-a-cage-from-max-into-xnormal |
| **Marmoset** | **Pas de fichier.** Cage générée en interne à partir du low, contrôlée par *Cage Min/Max Offset* + une **offset map 512×512 peinte**, plus *Estimate Offset* | https://docs.marmoset.co/docs/projection-tools/ |

Substance a aussi désormais une génération automatique :

> Cage generation : **Distance Based** (« Inflate the vertices away from the mesh a uniform distance across the model »), **Automatic (experimental)** (« analyses your mesh and generates a cage automatically while attempting to minimize surface distance without creating intersections »), **Custom File**.
> — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/baking/how-to-bake-mesh-maps

**À retenir pour un baker maison** : le format canonique d'une cage, c'est **un tableau de positions indexé de la même façon que le low‑poly** (même nombre de vertices, même ordre). C'est tout. Pas besoin d'UV ni de normales sur la cage.

---

## 2. Le SKEW

### 2.1 Pourquoi c'est géométrique, pas un bug

La cage lissée donne **une seule direction de projection par position**, obtenue en moyennant les normales des faces adjacentes. Sur une arête chanfreinée ou une jonction entre deux plans très divergents, cette moyenne ne pointe **dans la direction d'aucune des deux faces**. Le baker regarde donc la surface « de biais », et tout détail en relief (un boulon, une vis, une rainure) est enregistré **incliné et étiré** dans l'espace texture.

Formulation trouvée côté Marmoset :

> « the face normals between different parts represent an extreme change in normal direction. In this case, **the bake projection direction will be averaged between the divergent directions, resulting in the baker looking at this area from a skewed angle** »
> — (discussion Marmoset/Polycount, voir https://polycount.com/discussion/147227/skew-you-buddy-making-sense-of-skewed-normal-map-details)

C'est exactement le compromis annoncé par la doc cage : la cage **non** lissée « can yield less-skewed detail » mais crée des trous aux hard edges ; la cage lissée referme les trous mais introduit du skew (https://docs.marmoset.co/docs/cage/). **On ne peut pas avoir les deux avec une seule direction par vertex.** D'où la solution par carte.

### 2.2 La solution Marmoset : skew painting

> « Click **Paint Skew** to correct details recorded poorly due to an off-axis projection direction. **Skew maps create a per-pixel blend between the face normals of the low poly mesh and the cage normals.** […] **Black corresponds to full skew correction, while white corresponds to no correction.** »
> — https://docs.marmoset.co/docs/projection-tools/

Mathématiquement : `dir = lerp(cageNormal, faceNormal, skew(u,v))` (avec noir = 100 % faceNormal). C'est une **carte scalaire par texel** qui interpole la direction de projection entre « lissé, sans trou » et « plat, sans skew ». On peint en noir sur les faces planes qui portent des détails (donc projection frontale, pas de skew) et on laisse blanc/gris sur les congés où la continuité importe.

### 2.3 Les offset maps

Même mécanique, pour la distance :

> « The **Min and Max Offset** values correspond to the offset map's **minimum (black) and maximum (white)** extension points. […] **By default, the offset map is set to an even gray** to provide room to sculpt the cage in both directions. […] Once you've set your base values, you can click **Estimate Offset**, which will calculate the best guess based on the shape of your low poly mesh. »
> — https://docs.marmoset.co/docs/projection-tools/

Détails d'implémentation utiles :
- **Les deux cartes (offset et skew) font 512×512, taille fixe** — https://docs.marmoset.co/docs/projection-tools/
- Elles sont **stockées par bake group**, et **survivent au rechargement du mesh tant que les UV ne changent pas**
- Le paint 3D ne marche que sur les UV dans **0‑1**
- Workflow recommandé : régler Min/Max Offset **« to about 95% »** de l'enveloppe puis peindre — https://docs.marmoset.co/docs/cage/

**Conséquence pour un baker maison** : cage + offset map + skew map, c'est en réalité **trois canaux par texel** (ou par vertex + deux textures) : position de départ, direction, longueur max. C'est le modèle le plus complet actuellement documenté, et il est nettement plus simple à implémenter qu'à décrire.

---

## 3. Les espaces tangents

### 3.1 MikkTSpace : ce qu'il garantit exactement

Source primaire, l'en‑tête de la bibliothèque (Morten S. Mikkelsen, **2011**) : https://github.com/mmikk/MikkTSpace/blob/master/mikktspace.h

Garanties énoncées :
1. « designed to **consistently generate the same tangent spaces, for a given mesh, in any tool in which it is used** »
2. Résultats **order-independent** (indépendants de l'ordre des faces et des vertices)
3. « degenerate primitives will simply **inherit tangent space from neighboring non degenerate primitives** »
4. `fvTangent` est **unitaire**
5. Bitangente simplifiée : **`bitangent = fSign * cross(vN, tangent)`**
6. Pixel shader conforme : **`vNout = normalize( vNt.x * vT + vNt.y * vB + vNt.z * vN )`**, et le baker doit utiliser « **the exact inverse of the pixel shader transformation** »
7. Avertissement explicite : « **Averaging/overwriting tangent spaces by using an already existing index list WILL produce INCORRECT results. DO NOT use an already existing index list.** » ← MikkTSpace **produit son propre index buffer**, c'est le piège n°1 d'une intégration maison.

### 3.2 Pourquoi c'est devenu le standard de fait

Deux raisons, l'une sociale, l'autre normative.

**Sociale** : Marmoset, dans sa propre doc, oriente vers lui — « If you're not sure which tangent space to use, **Mikk / xNormal is a good choice, as that is what Unity, the Unreal engine, and a variety of other applications use** » (https://marmoset.co/posts/toolbag-baking-tutorial/). Unity l'a adopté explicitement en **5.3** pour redevenir compatible avec xNormal (https://discussions.unity.com/t/604370).

**Normative** : la spécification **glTF 2.0** l'a inscrit dans le texte :
> « When tangents are not specified, client implementations **SHOULD calculate tangents using default MikkTSpace algorithms** with the specified vertex positions, normals, and texture coordinates associated with the normal texture. »
> « The bitangent vectors **MUST** be computed by taking the cross product of the normal and tangent XYZ vectors and multiplying it against the W component of the tangent : **`bitangent = cross(normal.xyz, tangent.xyz) * tangent.w`** »
> « Vertices of the same triangle **SHOULD** have the same `tangent.w` value. When vertices of the same triangle have different `tangent.w` values, **its tangent space is considered undefined**. »
> — https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html (texte source : `specification/2.0/Specification.adoc`, lignes 1682‑1688)

### 3.3 Ce qui casse quand baker et renderer ne sont pas d'accord

Marmoset, mot pour mot :

> « The exact orientation of tangent space vectors is therefore of vital importance both during baking […] and rendering […]. **If different tangent spaces are used in each step, the orientation of the normals in the map will no longer match those of the original model, and potentially serious shading artifacts will result.** »
> — https://marmoset.co/posts/toolbag-baking-tutorial/

Symptômes concrets et leurs causes :
- **Coutures visibles le long des UV seams / hard edges** : l'erreur mathématique entre la base du baker et celle du shader ne s'annule plus (https://bgolus.medium.com/generating-perfect-normal-maps-for-unity-f929e673fc57)
- **Erreurs en X sur les quads** : « If your mesh is not triangulated the internal edges of quads and n-gons may vary between applications, resulting in a **triangulation mismatch which causes x-shaped smoothing errors. This is essentially a type of tangent space mismatch** » — https://docs.marmoset.co/docs/tips-tricks/. **Triangule avant de baker, et exporte la triangulation.**
- **Dégradés de shading sur les grandes faces lisses** : per‑vertex vs per‑pixel. Marmoset a un réglage explicite **Tangent Calculation — per‑vertex / per‑pixel** (https://docs.marmoset.co/docs/baking-attributes/). Adopter MikkTSpace **ne suffit pas** : « MikkTSpace defines how to calculate a tangent vector and sign per vertex […] but when using tangent space the **bitangent is recalculated either per vertex or per pixel, and that too needs to be the same for both baking and viewing** » (https://polycount.com/discussion/178897/).

Les espaces tangents proposés par Marmoset : **Mikk, Maya, 3DS Max, Marmoset** (https://marmoset.co/toolbag/baking/).

### 3.4 Y+ (OpenGL) vs Y− (DirectX)

Définition officielle Adobe :
> « The distinction involves **how the green channel of a RGB texture should be interpreted**. OpenGL is referred to as **Y+ (bottom-up)**, while DirectX is **Y− (top-down)**. »
> — https://experienceleague.adobe.com/en/docs/substance-3d/bakers/common-questions/what-is-the-difference-between-the-opengl-and-directx-normal-format

Marmoset :
> « **Right handedness is sometimes referred to as OpenGL or Maya style, while left handedness is referred to as DirectX or 3DS Max style.** […] In Toolbag, **handedness is automatically determined by your tangent space setting**. However, handedness can be overridden via the normal map settings […] by clicking the **Flip Y** checkbox. »
> — https://marmoset.co/posts/toolbag-baking-tutorial/

Répartition usuelle (attention, voir §11 : **les docs officielles ne publient pas ce tableau**, il vient de sources secondaires concordantes) :

| Y+ / OpenGL / right-handed | Y− / DirectX / left-handed |
|---|---|
| Maya, Blender, Unity, glTF, Godot, Substance (export par défaut) | 3ds Max, Unreal Engine, Direct3D |

Sources secondaires : https://cgaxis.com/which-normal-map-should-i-use-opengl-or-directx/ , https://www.texturecan.com/post/3/DirectX-vs-OpenGL-Normal-Map/ , et le fil Khronos https://github.com/KhronosGroup/glTF/issues/952.

Note d'implémentation : **c'est un simple `G = 1 − G`** au moment de l'écriture. Ne le fais pas dans le shader, fais‑le à l'export, avec un flag par map (Marmoset expose `flipX`, `flipY`, `flipZ` par map ; Blender expose **Swizzle R, G, B** par axe — https://docs.blender.org/manual/en/latest/render/cycles/baking.html).

### 3.5 Object-space vs tangent-space

| | Tangent space | Object space |
|---|---|---|
| Contenu | Normale exprimée dans la base (T, B, N) locale au texel | Normale dans le repère de l'objet |
| Indépendant de | transformation **et** déformation | transformation seule — « dependent on deformation » (Blender) |
| Aspect | bleuâtre (0.5, 0.5, 1) au repos | arc‑en‑ciel |
| Quand | animé/skinné, UV réutilisées/mirrorées/tilées, LOD | statique, ou comme **source intermédiaire** |
| Coût | nécessite tangentes cohérentes des deux côtés | **aucun problème de tangent space** |

Blender : « **Tangent : […] independent of object transformation and deformation. This is the default, and the right choice in most cases, since then the normal map can be used for animated objects too.** » vs « **Object : […] independent of object transformation, but dependent on deformation.** » — https://docs.blender.org/manual/en/latest/render/cycles/baking.html

Marmoset ajoute l'usage réel de l'object space dans un pipeline texturing :
> « Object space normal maps are **not commonly used in game or film assets but are an excellent source for generating directional masks** for your textures, for instance, adding a layer of dust to the top of your object. »
> — https://docs.marmoset.co/docs/map-types/

**Le pont : Handplane.** Outil gratuit qui prend une **object‑space map + le low‑poly** et en dérive une tangent‑space map synchronisée avec un moteur cible (3ds Max, Maya, Unreal, Source, Unity). « **Handplane ignores the tangents/binormals supplied with the mesh and creates its own, that are synced to the target engine.** » — https://polycount.com/discussion/159989/handplane

**C'est l'architecture que je recommanderais pour un baker maison** : bake en **object space** (aucune convention à respecter, aucun risque de mismatch, un seul chemin de code), puis conversion object→tangent en post‑process, avec la base tangente du moteur cible en paramètre. Ça découple complètement le problème « projection » du problème « convention ».

### 3.6 Les UV miroir

Le problème : une île UV mirrorée réutilise les mêmes texels mais **inverse le sens de la tangente**, donc `tangent.w` (le signe de la bitangente) change de signe. Sur la ligne de symétrie, si les vertices sont soudés, un même vertex doit porter **deux tangentes opposées** :

> « The problems that occur with mirrored normal mapping are the result of **forcing a single vertex to average the vectors of two opposing tangents** »
> — https://polycount.com/discussion/116922/

C'est exactement ce que glTF déclare indéfini : « When vertices of the same triangle have different `tangent.w` values, **its tangent space is considered undefined** ».

Remèdes documentés :
- **Splitter le mesh** sur la ligne de miroir (dédoubler les vertices) — le fix propre, et ce que fait MikkTSpace en produisant son propre index buffer
- **Décaler l'île mirrorée d'1 unité UV avant le bake** : « When baking any texture maps you do not want mirrored UV shells to be stacked on top of each other, and you will want to offset one of them […] **by 1 unit in any direction of UV space** » — https://polycount.com/discussion/95168/
- Marmoset a une case dédiée : **Fix Mirrored Tangents** — « Attempts to fix any issues arising from mirrored tangent spaces in low poly meshes » — https://docs.marmoset.co/docs/baking-attributes/
- Substance le mentionne au niveau du texture set : chaque material ID doit avoir « **unique UVs (or logical overlapping for mirrored geometry)** » — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/texture-set/texture-set

---

## 4. La liste exacte des maps, leur encodage et leur usage

### 4.1 Liste complète, telle que publiée

**Marmoset Toolbag 5** (https://docs.marmoset.co/docs/map-types/ et https://marmoset.co/toolbag/baking/) :
- *Surface* : Normals (tangent), Normals (Object), Height, Position, Curvature, Convexity, Cavity, Thickness, Bent Normals (tangent), Bent Normals (Object)
- *Lighting* : Ambient Occlusion, Ambient Occlusion (2), Complete Lighting, Diffuse Lighting, Specular Lighting, Indirect Lighting
- *IDs & Masks* : Material ID, Group ID, Object ID, UV ID, Wireframe, Alpha
- *Material channels* : Albedo, Albedo (Metal), Gloss, Specular, Roughness, Metalness, Emissive, Transparency, Vertex Color

**Substance 3D Painter** (https://experienceleague.adobe.com/en/docs/substance-3d/bakers/) : Ambient Occlusion, Ambient Occlusion from Mesh, Bent Normals from Mesh, Color Map from Mesh, Convert UV to SVG, Curvature, Curvature from Mesh, Height Map from Mesh, Normal Map from Mesh, Opacity Mask from Mesh, Position, Position Map from Mesh, Thickness Map from Mesh, Transferred Texture from Mesh, World Space Direction, World Space Normals.

### 4.2 Contenu, encodage, usage aval

| Map | Contenu | Signé ? | Encodage | Usage aval |
|---|---|---|---|---|
| **Normal (tangent)** | (T,B,N) de la normale high dans la base tangente du low | oui, remappé `0.5+0.5·n` | **linéaire / non‑color**, 8 bits typique, 16 si banding | shading ; **le seul consommé directement par le shader** |
| **Normal (object)** | normale dans le repère objet | oui, remappé | linéaire | masques directionnels (« dust on top »), source pour Handplane — https://docs.marmoset.co/docs/map-types/ |
| **World-space normal** | normale dans le repère monde | oui, remappé | linéaire | masques directionnels **fixes dans la scène** (Substance) |
| **AO** | occlusion ambiante, scalaire | non, [0,1] | **linéaire** | multiplication de l'ambiant, masque de saleté |
| **Bent normals** | direction moyenne non occultée | oui, remappé | linéaire | « a normal map which has **ambient occlusion baked into the normal vector data** », pour shaders dédiés — https://docs.marmoset.co/docs/map-types/ |
| **Curvature** | convexité/concavité | **signé par nature**, souvent remappé autour de 0.5 gris | linéaire | masques : « **concave details are brighter while convex shapes are darker** » par défaut chez Marmoset ; « useful for generating masks for **scratches, recessed dirt** » |
| **Convexity / Cavity** | les deux moitiés séparées | non, [0,1] chacune | linéaire | arêtes usées / crasse dans les creux |
| **Thickness** | épaisseur locale du high (rayons vers l'intérieur) | non | linéaire | SSS/translucidité ; « **Thinner areas create bright values while thicker areas are dark** » ; paramètres *Scale* (proportion des bounds) et *Gamma* |
| **Position** | XYZ → RGB | oui, normalisé | linéaire, **16/32 bits recommandé** | gradients verticaux, masques ; normalisation **Bounding Box ou Bounding Sphere** chez Marmoset |
| **Height / Displacement** | distance signée le long de la normale | **oui** | linéaire, **16 ou 32 bits obligatoire en pratique** | displacement, parallax. Marmoset : *Inner/Outer Distance* **en unités de scène**, « If you have detail that extends 2 units in, and 5 units out, you would set these values to **−2 and 5** […] To ensure that your zero point is 50 %, set the min and max values proportionally, for instance, **−5 and 5** » |
| **Material ID / Object ID / Group ID** | couleur plate unique par matériau/objet/groupe | non | **surtout pas de filtrage, pas d'AA, pas de compression avec perte** ; formellement sRGB si on veut retrouver les couleurs à l'œil, mais l'important est l'exactitude bit‑à‑bit | sélection par couleur au texturing. Marmoset choisit les couleurs « **as different as possible** » automatiquement |
| **UV ID / UV Island** | couleur unique par île UV | non | idem ID | masques par île, détection de seams |
| **Opacity / Alpha** | trous du high | non, binaire | linéaire | masque de découpe. Marmoset : « bakes a map of **the holes or gaps in a high poly mesh** » |
| **Wireframe** | layout UV du low | non | linéaire | contrôle, overlay |
| **Albedo / Emissive / couleur** | couleurs matériau du high | non | **sRGB** | base color |
| **Roughness / Metalness / Gloss** | scalaires matériau | non | **linéaire** | PBR |

**La règle d'encodage** (synthèse, sources secondaires concordantes) : *si la texture représente de la **donnée**, elle est linéaire / sRGB off ; si elle représente de la **couleur perçue**, elle est sRGB.* Donc : normal, height, AO, roughness, curvature, position, thickness → **linéaire** ; albedo et emissive → **sRGB**. Voir https://cgcookie.com/community/10066 et https://polycount.com/discussion/148088/. Blender appelle ça *Non‑Color*. Attention au piège Blender documenté : les images 32 bits y sont baked en linéaire mais ré‑importées comme sRGB → double correction (https://developer.blender.org/T52334).

---

## 5. La qualité du bake

### 5.1 Supersampling / anti-aliasing — les vrais facteurs

Substance donne les chiffres, et ils sont brutaux :

> « **2x2 AA** : casts **4x** initial rays ; computation equivalent to **4x** resolution increase ; ~**4x** baking time
> **8x8 AA** : casts **64x** initial rays ; ~**64x** baking time »
> — https://experienceleague.adobe.com/en/docs/substance-3d/bakers/guides/performances-and-optimizations

Options Substance : **None (défaut), Subsampling 2x2, 4x4, 8x8** (https://experienceleague.adobe.com/en/docs/substance-3d/bakers/bakers-settings/common-parameters).
Options Marmoset : **Samples Per Pixel — 1x, 2x, 4x, 8x, 16x, 32x** (https://marmoset.co/toolbag/baking/).

Recommandation officielle Adobe, contre‑intuitive et importante :
> « a good performance/quality setting for ambient occlusion from mesh is to use **AA 2x2 and at least 128 secondary rays** »
> — (même page). **Pour le bruit, augmente les rayons secondaires, pas l'AA.** L'AA sert à l'aliasing géométrique (bords des îles, silhouette des détails), pas au bruit de Monte‑Carlo.

Limite physique rappelée par Marmoset : « **Details smaller than 1 pixel will not be recorded properly** » (https://docs.marmoset.co/docs/tips-tricks/). L'AA ne crée pas de résolution.

Marmoset a aussi un filtre **Soften** post‑bake : « Applies a softening filter to the baked surface. This can be useful for smoothing borders around floaters or other hard edges » (https://docs.marmoset.co/docs/baking-attributes/).

### 5.2 Dilation / padding — combien de pixels

Définitions officielles :
> Substance : « **Dilate/extend the pixels of the UVs outside their border by the amount of pixels given**. […] allows avoiding seams at UV borders when these borders are not perfectly aligned to the texture pixels or **when the texture resolution is reduced (ex : mipmaps)** »
> — https://experienceleague.adobe.com/en/docs/substance-3d/bakers/bakers-settings/common-parameters

> Blender : « by default a margin is generated around UV "islands". This is important to **avoid discontinuities at UV seams, due to texture filtering and mip-mapping** ». Deux algorithmes : **Extend** (« Extend border pixels outwards ») et **Adjacent Faces** (« Fill margin using pixels from **adjacent faces across UV seams** »).
> — https://docs.blender.org/manual/en/latest/render/cycles/baking.html

Chiffres durs :
- **Blender : `margin` défaut = 16 px**, range **[0, 32767]** ; `margin_type` défaut = **`ADJACENT_FACES`** — https://docs.blender.org/api/current/bpy.types.BakeSettings.html
- **Substance : défaut 2048 px de résolution**, dilation exprimée en pixels (valeur par défaut non publiée dans la doc que j'ai lue)
- **Marmoset : pas de valeur en pixels du tout.** « Our padding algorithm is designed to provide enough padding to avoid mip-mapping problems and **automagically adjusts to your resolution, which is why there is no explicit pixel value option**. The **moderate** setting should be enough for most uses, and the **extreme** setting should fill out most of the empty space in the UV layout. » — https://marmoset.co/posts/toolbag-baking-tutorial/

**La règle** : le padding doit survivre au mip le plus bas que tu comptes utiliser. À chaque niveau de mip la taille effective du padding est divisée par 2 ; il faut donc **≈ 2^n pixels pour n niveaux de mip propres**. En pratique les valeurs citées par la communauté sont **4–8 px pour du 2K, 8–16 px (jusqu'à 32) pour du 4K**, et **le gutter entre deux îles doit valoir 2× le padding** puisque chaque île bave de son côté (https://polycount.com/discussion/191707/padding). *(Ces derniers chiffres sont communautaires, pas officiels — voir §11.)*

Variante Substance : **Apply Diffusion** — « the outside of the UVs will be filled with **smoothed gradient colors** » (au lieu d'une simple extension des bords).

### 5.3 Dithering

> « **Banding artifacts are caused by a lack of precision with 8-bit normal maps.** There aren't enough color values to accurately represent subtle differences between the high and low poly surfaces, which results in **stair-stepping artifacts**. Dithering will eliminate banding artifacts **at the expense of a bit of noise**. Noise is generally preferable, as most surfaces have some degree of texture, **so it is on by default in Toolbag.** »
> — https://docs.marmoset.co/docs/tips-tricks/

Et, effet secondaire précieux : « **When Dither is enabled, lower rays can generally be used while producing a superior bake** » (https://docs.marmoset.co/docs/map-types/). Le dithering casse la corrélation du bruit de quantification et fait paraître les maps stochastiques (AO, thickness, curvature) plus propres à nombre de rayons égal.

### 5.4 8 / 16 / 32 bits

Marmoset supporte **8, 16, 32 bits par canal** (https://marmoset.co/toolbag/baking/).

> « You can bake a **16-bit normal map**, which results in a smoother bake ; however, **many renderers require an 8-bit normal map**. If you bake a 16-bit map, you'll likely need to convert to 8-bit color for the final texture, **which can result in dithering and noise**. However, some artists prefer to work with 16-bit source content, **in order to defer dithering to the final stage.** »
> — https://docs.marmoset.co/docs/tips-tricks/

Recommandation pratique : **normal 8 bits + dither** pour la livraison moteur ; **16 bits** en master ; **height, position, world‑space position, vector displacement → 16 ou 32 bits obligatoirement** (ce sont des distances, pas des directions ; 8 bits y produit de l'escalier immédiat). Les maps scalaires (AO, curvature, thickness) tiennent en 8 bits + dither.

### 5.5 Mipmaps sur une normal map : le piège

Le problème est **mathématique**, pas un problème de filtrage.

Une normal map contient des **vecteurs unitaires**. Le mip‑mapping fait une **moyenne arithmétique** de ces vecteurs. Or :

> « When averaging or interpolating unit normals, **the result is less than unit length unless all normals within the footprint are identical**. »
> — https://gamedev.net/forums/topic/652584-toksvig-aa-and-normal-map-precision-issues/ (résumant Toksvig 2004)

Trois conséquences :
1. **Renormaliser détruit de l'information.** La plupart des pipelines renormalisent bêtement, ce qui « redresse » des zones qui devraient apparaître rugueuses → **specular aliasing / scintillement** quand l'objet s'éloigne.
2. **Le raccourcissement du vecteur EST l'information utile.** « the shortening of the normal vector can be used as **a measure of normal variation** ». C'est la base de **Toksvig** : convertir la longueur perdue en rugosité supplémentaire dans le mip correspondant (gloss‑from‑normal‑variance).
3. **Les formats 2 canaux tuent Toksvig.** « a major problem with Toksvig AA is that **you can't use it with two-component input normals, such as 3Dc and (typically) DXT5**, since the whole basis of the technique is that local roughness is captured by **the length** of the filtered normal » — même source. Donc si tu compresses en BC5 (2 canaux + Z reconstruit), tu perds la longueur, donc Toksvig.

Alternatives documentées : **LEAN / CLEAN mapping** (covariance complète de la distribution de normales par texel, « true anisotropic NDF filtering for any BRDF », mais coûteux), et l'approche Valve (« a **2D anisotropic roughness value per mip** (standard deviation of tangent normals in X and Y) […] fits neatly into a DXT5 RGBA texture ») — https://blog.selfshadow.com/2011/07/22/specular-showdown/

**Et l'implication amont, qui concerne le baker** : Marmoset recommande d'utiliser des **hard edges aux UV seams** précisément pour cette raison — « Using hard edges at UV seams can create less extreme smoothing on the low poly, which means that **the resulting bake will hold up better at lower resolutions or mip map levels, and when applied to LOD meshes** » (https://docs.marmoset.co/docs/tips-tricks/).

---

## 6. L'appariement par nom et l'exploded bake

### 6.1 Le problème

Un asset réel, c'est **N pièces**. Le rayon parti du texel d'une pièce A traverse l'espace vide et **touche la pièce B** située derrière/à côté. Résultat : du détail de B imprimé sur A, et une ombre de A imprimée dans l'AO de B alors que les deux pièces sont censées être indépendantes.

### 6.2 Le matching par nom chez Substance

Documentation officielle : https://experienceleague.adobe.com/en/docs/substance-3d/bakers/features/matching-by-name

Suffixes par défaut :

| Rôle | Suffixe par défaut |
|---|---|
| High poly | **`_high`** |
| Low poly | **`_low`** |
| Ignore backface (high uniquement) | **`_ignorebf`** |

Règles exactes :
- **Désactivé par défaut** : il faut passer *Match* de **`Always`** à **`By Mesh Name`** dans les Common Parameters
- **Sensible à la casse** : « **"Vela" won't match "vela"** »
- Le suffixe peut apparaître **n'importe où dans le nom**, ce qui autorise le multi‑high
- Exemples officiels : **`body_low` matche `body_high`, `body_high_top`, `body_high_1`** — mais **PAS `body-high` ni `body_top_high`**
- **`Head_low` ne matche que `Head_high`**, pas `head_high`
- Les suffixes sont **personnalisables** dans Painter comme dans Designer
- Cas ZBrush : les OBJ exportés nécessitent de désactiver le paramètre *group* par subtool et de nommer le fichier (`body_high.obj`)

Ce que ça résout, mot pour mot : « **prevents geometry bleeding and eliminates the need to physically separate meshes** to achieve clean textures ».

### 6.3 Le Quick Loader / bake groups chez Marmoset

Documentation : https://docs.marmoset.co/docs/baking-attributes/ et https://marmoset.co/posts/toolbag-baking-tutorial/

Syntaxe : `<nom>_<high|low>_<variante>`
- « Everything **before** high/low will be read as the object name »
- high/low décide du slot
- « Everything **after** high/low will be treated as **a variation** »
- « The names are **not case-sensitive**, so you can mix and match `object_HIGH` with `object_low` » ← **à l'inverse de Substance**

Exemple officiel : `Myobject1_high`, `Myobject1_high_bolt` et `Myobject1_low` → bake group **`Myobject1`** ; `Myobject2_high` + `Myobject2_low` → bake group **`Myobject2`**.

Et la fonction du groupe : « **Bake groups are useful for isolating geometry groups from one another to prevent unwanted intersections.** »

### 6.4 L'exploded bake

Définition : séparer physiquement les pièces dans l'espace monde **avant** le bake, en appliquant **le même vecteur de translation au high et au low** de chaque pièce, puis remettre en place après.

Pourquoi : « **Setting the ray distance too large will make the baker pick the other finger as the source normal, while setting the ray distance too small will lead to problems at other places on the mesh** where the distances between in-game mesh and high-poly mesh are greater » — https://polycount.com/discussion/139642/

**Le piège de l'exploded bake** : il casse l'AO inter‑pièces. Le remède classique est de faire **deux passes AO** (une explosée pour le normal/curvature, une non explosée pour l'AO) et de composer. Marmoset a industrialisé ça sans explosion via l'option **Ignore Groups** — « Bakes information between different bake groups. **This helps to ground the various parts of complex objects.** If you have certain elements that are removable or animate, a scope or magazine on a gun, you can move these bake groups off to the side so they don't influence one another » — plus **Exclude When Ignoring Groups** par groupe (https://docs.marmoset.co/docs/map-types/).

C'est d'ailleurs l'argument commercial de Marmoset : « The Baker's skew and offset correction painting, along with the Quick Loader, are unparalleled — **no more exploded bakes or awkward cage alterations** » (témoignage sur https://marmoset.co/toolbag/baking/).

---

## 7. TEXTURE SETS et bake d'une hiérarchie d'un seul geste

### 7.1 Ce qui définit un texture set

**Substance 3D Painter — c'est le matériau, point.**

> « Substance 3D Painter will **automatically create a new Texture Set each time it finds a material ID on an imported mesh** (unless a project uses the UV Tile workflow). »
> « Each Material ID is expected to have **unique UVs (or logical overlapping for mirrored geometry)**. »
> — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/texture-set/texture-set

Donc : **le nombre de texture sets = le nombre de material IDs distincts dans le FBX**. Ce n'est **ni** le nombre de sous‑objets, **ni** le nombre d'îles UV. Un FBX avec 20 sous‑objets partageant tous le même matériau → **1 texture set**. Un FBX avec 1 seul objet mais 5 matériaux assignés par faces → **5 texture sets**.

**Comment on le contrôle depuis le DCC en amont** : en assignant les matériaux. C'est la seule manette. Un artiste qui veut 3 texture sets crée 3 matériaux (même vides, même gris) dans Maya/Max/Blender et les assigne aux bons polygones. Le nom du matériau devient le nom du texture set.

**Marmoset — trois modes explicites**, pas un seul (https://docs.marmoset.co/docs/baking-attributes/) :

| Tile Mode | Ce qui définit la partition | Quand |
|---|---|---|
| **Single Texture Set** | rien, tout est dans 0‑1 | asset simple |
| **Multiple Texture Sets** | **le matériau appliqué au low‑poly** — « Each tile needs to have a unique material applied to the corresponding low poly mesh(es). **The tiles will automatically be detected based on the materials** » | plusieurs layouts UV **superposés** dans 0‑1 |
| **UDIM** | **le layout UV** — « **The UDIM tiles will automatically be detected based on the UV layout** » ; « Multiple tiles can be controlled by a **single material** » | tuiles non superposées 0‑1, 1‑2, 2‑3… |

Et l'avertissement, important :
> « It's **not possible to bake or control a MTS-style tile set from a single material** ; if you want to do that, you'll need to set the UVs up with the UDIM conventions »

Donc : **matériau ⇒ texture set** ; **tuile UV ⇒ UDIM**. Les deux axes sont orthogonaux et Marmoset les sépare proprement.

**xNormal** : pas de notion de texture set. Une liste high, une liste low, **une** image de sortie. Une passe = un fichier.

### 7.2 Baker une hiérarchie d'un seul geste : ce que fait chaque outil d'un FBX à 20 sous-objets

| | Substance Painter | Marmoset Toolbag | xNormal |
|---|---|---|---|
| Découpage auto | **Par material ID** → N texture sets | **Quick Loader** → N bake groups par nom `_low`/`_high` | **Aucun.** Tout est fusionné en une passe |
| Un bake, tous les sets ? | **Oui** : dans la fenêtre Bake Mesh Maps, « use the **checkbox next to each Texture set (and UV Tiles number)** to select which parts to bake » ; **Synchronize settings** propage les Common settings entre sets ; *Apply checked to all Texture sets* — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/baking-mode/mesh-map-bakers | **Oui** : un seul Bake Project contient N bake groups + N tuiles ; « **Bake several high-fidelity maps at once with UDIM and Multiple Texture Set support** […] conveniently manage your tiles **from a single Bake Project** » — https://marmoset.co/toolbag/baking/ | Non |
| Isolation A↔B | **Match = By Mesh Name** (`_low`/`_high`), sinon *Always* = tout contre tout | **Bake groups** : « isolating geometry groups from one another to **prevent unwanted intersections** » ; cage/offset/skew **stockés par bake group** | Exploded bake manuel obligatoire |
| Réglages par pièce | Common settings par texture set (résolution, dilation, frontal/rear, cage) | **Cage, offset map, skew map, Maximum Ray Distance par bake group** (et par Low object pour le ray distance) | Ray distance global |

**Réponse directe à « comment le baker évite‑t‑il que A projette sur B » :** trois mécanismes cumulables, et aucun n'est magique.
1. **Partition explicite** (bake group / match by name) : quand on bake le texel de A, **B n'est simplement pas dans la structure d'accélération**. C'est le mécanisme principal et le seul réellement fiable.
2. **Borne de distance** (cage serrée, Maximum Ray Distance) : B est dans la BVH mais hors de portée.
3. **Séparation spatiale** (exploded bake) : B est hors de portée parce qu'on l'a déplacé.

### 7.3 UV qui se recouvrent entre sous-objets

Deux stratégies, et elles sont exclusives :

**a) Superposition assumée dans 0‑1 → un fichier par set.** C'est le mode *Multiple Texture Sets* de Marmoset et le comportement par défaut de Painter. Chaque set a son propre fichier ; les UV peuvent parfaitement se chevaucher entre sets puisqu'ils n'écrivent pas dans la même image. **La discrimination se fait par matériau.** Painter le dit par la négative : un material ID **doit** avoir des UV uniques *dans son set*.

**b) Tuiles UDIM → un fichier par tuile.** Les UV ne se chevauchent pas, elles sont décalées d'un entier. Un seul matériau peut couvrir toutes les tuiles.

Cas particulier des **UV mirrorées** : Painter les tolère explicitement (« or **logical overlapping for mirrored geometry** »), parce qu'on veut justement qu'elles partagent les texels. Mais pour le bake du *normal*, il faut soit splitter la géométrie, soit décaler l'île mirrorée d'1 unité UV le temps du bake (§3.6).

### 7.4 Ce que ça implique pour un baker maison

**La granularité minimale viable, c'est le GROUPE, pas l'objet.** Un baker qui ne sait faire qu'« un low, un high, une image » est inutilisable sur un asset réel : l'artiste devra exploser à la main, baker N fois, et recomposer N fichiers. À l'inverse, un baker qui ne sait faire que « tout contre tout » produira du bleed.

Le modèle minimal qui fonctionne :

```
BakeJob
 ├─ outputs[]          (map type, suffixe, bit depth, flip Y…)
 ├─ resolution, AA, padding
 └─ groups[]           ← la granularité clé
     ├─ name
     ├─ lowMeshes[]    (+ tangentes, + UVs)
     ├─ highMeshes[]
     ├─ cage           (positions parallèles au low, ou offset scalaire)
     ├─ maxRayDistance
     └─ tileOrSetId    ← vers quelle image on écrit
```

**L'information qui doit voyager avec la géométrie** — c'est le point critique, et c'est ce qui manque le plus souvent dans un format d'import :

| Donnée | Pourquoi elle est indispensable | Qui la porte |
|---|---|---|
| **Nom de l'objet/mesh** | seul moyen d'appairer low↔high sans intervention (`_low`/`_high`) | FBX, OBJ (`o`), Alembic |
| **Matériau assigné (par face ou par objet)** | définit le texture set ET permet de baker le Material ID | FBX, OBJ (`usemtl`) |
| **Hiérarchie / groupe parent** | fallback de partition quand les noms ne suivent pas de convention | FBX, Alembic, USD |
| **UVs du low** | obligatoire ; c'est le domaine de rasterisation | tous |
| **Tuile UDIM implicite** | dérivée des UV : `tile = 1001 + floor(u) + 10·floor(v)` | déduite |
| **Normales du low (avec les splits)** | base de la cage et de la tangente ; **les hard edges doivent survivre à l'import** | FBX (smoothing groups / normales explicites) |
| **Tangentes, ou de quoi les recalculer de façon déterministe** | sinon mismatch garanti (§3) | à recalculer soi‑même avec MikkTSpace plutôt qu'à importer |
| **Triangulation figée** | sinon « x-shaped smoothing errors » (Marmoset) | FBX triangulé en amont |
| **Transform de l'objet** | avec une option « Ignore Transform » pour l'exploded bake — Marmoset expose exactement ça | FBX |

Trois recommandations de conception issues de cette recherche :

1. **Ne code pas la règle de nommage en dur.** Substance et Marmoset la rendent configurable, et ils divergent même sur la casse (Substance **sensible**, Marmoset **insensible**). Un paramètre `lowSuffix` / `highSuffix` / `caseSensitive`.
2. **Sépare « groupe de projection » et « cible d'écriture ».** Ce sont deux notions différentes : 12 bake groups peuvent tous écrire dans le même texture set (cas d'un asset hard‑surface à UV unifiées), et un bake group peut s'étaler sur 4 tuiles UDIM. Marmoset a précisément cette architecture (bake groups **×** tile mode).
3. **Propage les réglages par défaut au niveau job, surchargeables par groupe.** C'est ce que fait Painter avec son « Synchronize settings » et Marmoset avec ses réglages Geometry globaux qui « [are] equivalent to changing the same setting on each low poly mesh manually » (https://docs.marmoset.co/docs/baking-attributes/).

---

## 8. UDIM

### 8.1 La convention

Formule standard : **`UDIM = 1001 + u + 10·v`** avec `u ∈ [0,9]`, `v ≥ 0` (u et v = parties entières des coordonnées UV).
Variante Mari équivalente : **`1000 + (u + 1 + v·10)`**.

Exemples : la tuile (0,0) → **1001** ; à droite → **1002** ; au‑dessus de 1001 → **1011** ; la tuile (2,5) → **1001 + 2 + 50 = 1053**.
Sources : https://docs.blender.org/manual/en/latest/modeling/meshes/uv/workflows/udims.html , https://www.sidefx.com/docs/houdini/solaris/udim.html , http://bneall.blogspot.com/p/udim-guide.html

**La contrainte structurante : u est limité à 10 colonnes.** Au‑delà de u = 9 on passe à la rangée suivante. Un baker maison doit implémenter exactement cette formule, pas une numérotation ad hoc.

### 8.2 Comment les bakers les gèrent

**Substance Painter** : la feature s'appelle **UV Tiles**, la convention s'appelle UDIM.
> « **UV Tile is the feature and UDIM is the naming convention.** UV Tiles currently **only support the UDIM naming convention**. […] giving the texture maps the correct naming convention automatically makes Painter read it as a UDIM texture map, such as **`name.1001.png`, `name.1002.png`** »
> — https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/features/uv-tiles/uv-tiles et https://magazine.substance3d.com/paint-across-uv-tiles-udims-in-substance-painter/

Les UV Tiles **remplacent** la création automatique de texture sets par material ID (« unless a project uses the UV Tile workflow »). **Résolution réglable par tuile.**

**Marmoset** : mode **UDIM** décrit au §7.1. Points d'implémentation exposés :
- « Most bake settings are shared for UDIM tiles, however, **you can specify different resolutions for different tiles by clicking the lock button to unlink that tile's resolution** »
- **Append Tile** : « Determines whether the tile name will be added **before or after the map name** when creating a file on disk »
- **Separator** : « Determines the separator used between the tile name and the map name »
— https://docs.marmoset.co/docs/baking-attributes/

**xNormal** : pas de support UDIM natif documenté ; la pratique est d'exporter un low par tuile et de baker N fois (voir §11 — je n'ai pas trouvé de doc officielle xNormal accessible).

### 8.3 Ce que ça implique pour un baker maison

Concrètement, le support UDIM coûte **très peu** si l'architecture est bonne, et **très cher** si elle ne l'est pas :

1. À la rasterisation, calculer `tileU = floor(u)`, `tileV = floor(v)`, et **rasteriser dans l'image de la tuile avec les UV fractionnaires**. C'est toute la différence algorithmique.
2. **Le high‑poly et la BVH sont partagés entre toutes les tuiles** — c'est le gain principal : une seule construction de BVH, N images.
3. **La résolution doit pouvoir varier par tuile** (Marmoset et Painter le permettent tous les deux ; en prod la tuile du visage est en 4K et celle des chaussures en 1K).
4. **Le nommage des fichiers doit être paramétrable** : position du numéro (avant/après le suffixe de map) et séparateur. Le plus sûr par défaut : `basename.1001_normal.png` ou `basename_normal.1001.png` — Marmoset expose les deux, ce qui suggère qu'aucune des deux n'est universelle.
5. **Une géométrie qui traverse une frontière de tuile est un bug côté artiste**, pas côté baker : le baker doit le **détecter et l'avertir** (« no seams crossing the edges of the UV tile »).

---

## 9. Perfs et ordres de grandeur

### 9.1 Chiffres publiés

**Substance Painter, gain du GPU raytracing** (chiffres Adobe officiels, RTX 2060, annonce 2019.2) :
> AO **4096×4096** : « takes around **3 seconds** – instead of **more than 10 minutes** before the update »
> Thickness **4096×4096** : « takes around **2 seconds** – instead of **more than 2 minutes** »
> « On RTX 2060 and RTX 2080, baking speeds achieved **97 % to 99 % faster** and **96 % to 98 % faster** respectively »
> « all artists, no matter what their OS or hardware is, can notice a significant difference in baking times – **a minimum of twice faster** »
> — https://www.adobe.com/products/substance3d/magazine/substance-painter-lightning-fast-bakers.html

Doc officielle, facteur générique : « **usually increases computation speed by a factor of 25 or more** » — https://experienceleague.adobe.com/en/docs/substance-3d/bakers/features/gpu-raytracing

**Bakers accélérés GPU chez Substance** : Ambient occlusion, Bent normal, Color, Curvature, Height, Normal, Opacity mask, Position, Thickness, Transferred texture. **Non accélérés** : Normal world space, Position low, World to tangent. Prérequis : **GPU RTX / Titan V / GeForce 10xx** + **Windows 10 1809+** (même page).

**Limite dure** : « **DXR accelerated bakers : crashes may occur with high poly meshes exceeding 60 million triangles** » — https://experienceleague.adobe.com/en/docs/substance-3d/bakers/guides/performances-and-optimizations

**Coût de l'AA** (déjà cité, mais c'est LE facteur dominant) : **2x2 ⇒ ×4** temps, **8x8 ⇒ ×64** temps.

**Marmoset** : pas de benchmark chiffré publié. Ce qui est affirmé :
- « **Toolbag has no polygon limit** ; however, performance depends on the specific GPU that you're using » — https://docs.marmoset.co/docs/setting-up-a-bake-project/
- Rebake incrémental : « **Adjusting local areas of your mesh will rebake only the affected area**, resulting in a near-instantaneous update »
- Mode **Interactive** vs **Offline** (https://docs.marmoset.co/docs/baking-attributes/)
- Toolbag **5.02** : gestion VRAM de la structure d'accélération — « the backend **automatically switching and compressing ray tracing acceleration data in cases of high VRAM use** » (https://marmoset.co/posts/marmoset-toolbag-5-02-available-now/ — à noter, ce passage concerne le **rendu** ray tracé, pas explicitement le bake)

### 9.2 Tailles de maps et coût mémoire

Plafonds documentés : **8192×8192** chez Marmoset (« Up to 8192 x 8192 resolution », https://marmoset.co/toolbag/baking/) comme chez Substance (**32 → 8192**, non carré autorisé, ex. 2048×1024 ; **défaut 2048**).

Coût mémoire brut d'une map, non compressée (arithmétique simple, à vérifier contre ton implémentation) :

| Résolution | 8 bits RGB | 16 bits RGB | 32 bits float RGB |
|---|---|---|---|
| 1K (1024²) | 3 Mo | 6 Mo | 12 Mo |
| 2K | 12 Mo | 24 Mo | 48 Mo |
| **4K** | **48 Mo** | **96 Mo** | **192 Mo** |
| **8K** | **192 Mo** | **384 Mo** | **768 Mo** |

À multiplier par le nombre de maps **et** par le nombre de tuiles UDIM. Un personnage à 10 tuiles × 6 maps en 4K/16 bits = **~5,8 Go** juste en buffers de sortie. C'est pour ça que Painter recommande explicitement un **SSD** pour les projets UV Tiles et déporte le cache sur disque.

Côté géométrie : Blender avertit qu'« il y a **un coût mémoire CPU fixe pour chaque objet servant de source**. Pour éviter les crashs par manque de mémoire, **les high-poly peuvent être fusionnés avant le bake** » (https://docs.blender.org/manual/en/latest/render/cycles/baking.html). C'est un signal direct : **une BVH unique sur un mesh fusionné coûte beaucoup moins qu'une BVH par objet**.

### 9.3 Comment les bakers modernes accélèrent

Quatre leviers, tous documentés :

1. **BVH + ray tracing matériel.** Substance passe par **DXR** / **OptiX** (d'où l'exigence RTX/Pascal+ et la limite 60 M tris). Marmoset passe par son moteur GPU. Le facteur annoncé est **×25 à ×100+**.
2. **Rebake par région.** Marmoset ne recalcule que la zone affectée par une modification — c'est ce qui rend le mode Interactive utilisable.
3. **Réduire les rayons plutôt que l'AA**, et compenser le bruit résiduel par le **dither** (Marmoset : « When Dither is enabled, **lower rays can generally be used** while producing a superior bake »).
4. **Pré‑trianguler.** Adobe le liste dans ses optimisations : « **Pre-triangulation advised to avoid processing delays during baking** ». Et ça résout aussi le problème de tangent space (§3.3). Double bénéfice.

Réglages de rayons chez Marmoset, utiles comme ordres de grandeur : **Ray Count — défaut 256 (« medium quality »), 512+ « high quality », < 256 pour les tests rapides** ; range **32–4096** ; **Search Distance = 0 ⇒ distance illimitée** (https://docs.marmoset.co/docs/map-types/ , https://gist.github.com/cecilemuller/a6f64759a1b578e6381849c93cc5f874).

---

## 10. Le cas des CURVES / cheveux / fibres

**Réponse franche : il n'existe aucun baker qui projette depuis des courbes.** Substance, Marmoset, xNormal et Blender (en *Selected to Active*) opèrent tous sur des **triangles**. Je n'ai trouvé **aucune** documentation officielle décrivant un ray‑cast high→low avec des primitives courbes comme source.

Ce qui existe réellement en production, c'est un **détour** :

1. **Convertir le groom en géométrie**, puis baker normalement. « Converting the groom hair to actual geometry for high-poly mesh and creating a low-poly cage allows textures rendered by Arnold to be baked via xNormal » — https://polycount.com/discussion/221441/bake-xgen-fur-into-normal-map
2. **Rendre les passes plutôt que les baker.** Le workflow hair cards standard : on groome une mèche dans XGen/Ornatrix, on la rend **à plat, de face, en orthographique**, et on récupère depuis le **renderer** les AOV : diffuse, **alpha/opacity**, **normal**, **depth/root‑tip**, AO, ID. Ce n'est pas un bake par projection, c'est un **rendu orthographique cadré sur le quad**. La « projection » est triviale (une caméra ortho alignée avec la carte), et c'est précisément pour ça qu'on ne se sert pas d'un baker.
3. **Outils dédiés.** Ornatrix « creates hair cards from strands or strips for game engines, **generates UVs and bakes textures (color, alpha) for cards** » — https://yelzkizi.org/ornatrix/ . Blender Hair Tool fait l'équivalent.
4. **Blender** : les *Hair Curves* ne se convertissent pas directement en mesh ; il faut passer par *Convert to Particle System* puis en mesh — « if you try to convert hair to mesh normally, Blender doesn't do it, **since the mesh does not have any faces** » (https://blenderartists.org/t/baking-hair-normal-map/665664).

**Conséquence pour Clarisse et pour un baker maison** : si tu veux traiter des fibres, ne cherche pas à étendre le ray‑caster aux courbes. **Le bon mode, c'est le rendu orthographique dans un quad UV**, avec un jeu d'AOV — ce que Clarisse sait déjà faire en tant que renderer. Le baker par projection et le « bake » de fibres sont **deux features distinctes** ; les confondre ferait perdre du temps. À noter que si tu implémentes quand même un chemin « rendu vers UV », tu obtiens gratuitement l'équivalent des maps *Complete Lighting / Diffuse Lighting / Specular Lighting* de Marmoset, qui sont exactement ça : un rendu écrit dans l'espace UV du low.

---

## 11. Ce que je n'ai PAS pu vérifier

Explicitement, pour que tu ne construises rien dessus :

1. **La doc officielle xNormal est inaccessible.** Le site n'a pas répondu et le wiki Polycount (`wiki.polycount.com`, `104.131.207.231`) refuse les connexions — **il semble hors ligne**. Tout ce que je rapporte sur xNormal (format `.SBM`, case *Use cage*, mode « uniform ray distances » par défaut, absence de support UDIM natif) vient de **fils Polycount**, pas de la documentation constructeur. À considérer comme plausible mais non certifié.

2. **La valeur par défaut du Dilation Width de Substance** n'est pas publiée dans les pages que j'ai lues. Adobe documente le paramètre et son unité (pixels) mais pas le défaut.

3. **Les règles de padding en pixels (4–8 px pour 2K, 8–16 px pour 4K, gutter = 2× padding)** sont des règles **communautaires** (https://polycount.com/discussion/191707/padding), pas des chiffres constructeurs. Le seul chiffre officiel que j'aie : **Blender, margin = 16 px par défaut**. Marmoset **refuse délibérément** d'exposer une valeur en pixels.

4. **Le tableau « qui utilise Y+ / qui utilise Y− »** ne provient d'aucune doc officielle. Adobe définit les deux conventions mais ne publie pas la liste, et renvoie à « the target application ». Les assignations Unity/Unreal/Maya/Max sont issues de sources tierces concordantes. **Je n'ai pas pu confirmer la valeur par défaut de Marmoset** : la doc dit seulement que la handedness est dérivée du tangent space choisi, avec un override *Flip Y*.

5. **Le verrouillage des champs Frontal/Rear quand un Cage File est fourni dans Substance** est rapporté par la communauté, pas par la doc Adobe que j'ai lue.

6. **Aucun benchmark de bake publié par Marmoset.** Le chiffre qui circule (« 4K/16× AA ≈ 25 s ; 2,6 M triangles, 5 maps, 4K/16× AA ≈ 3 min 06 s ») vient d'un post utilisateur, **pas** de Marmoset. Le « 2× à 10× » de Toolbag 5.02 concerne les **rendus** ray tracés et pas nécessairement les bakes.

7. **Le gist Python listant les propriétés des BakerMap Marmoset** (rayCount 32–4096 / 256, AO floor 0.8, metalnessThreshold 0.5, curvature strength 0–3 / 1) est une **transcription communautaire** de l'API Toolbag 3 (https://gist.github.com/cecilemuller/a6f64759a1b578e6381849c93cc5f874). Les valeurs concordent avec la doc actuelle là où celle‑ci les mentionne (Ray Count 256), mais les autres sont à re‑vérifier contre l'API Toolbag 5.

8. **Le tableau de coût mémoire du §9.2 est un calcul de ma part**, pas une donnée publiée.

9. **Les docs `docs.marmoset.co` et `helpx.adobe.com` bloquent le fetch HTTP direct (403)** ; je les ai lues via un navigateur. Les citations sont exactes, mais les URL ne sont pas récupérables par un script sans navigateur.

---

## Sources

- https://docs.marmoset.co/docs/cage/
- https://docs.marmoset.co/docs/projection-tools/
- https://docs.marmoset.co/docs/setting-up-a-bake-project/
- https://docs.marmoset.co/docs/baking-attributes/
- https://docs.marmoset.co/docs/map-types/
- https://docs.marmoset.co/docs/tips-tricks/
- https://docs.marmoset.co/docs/udim-mode-texture-module/
- https://marmoset.co/posts/toolbag-baking-tutorial/
- https://marmoset.co/toolbag/baking/
- https://marmoset.co/posts/whats-new-in-baking-toolbag-5/
- https://gist.github.com/cecilemuller/a6f64759a1b578e6381849c93cc5f874
- https://experienceleague.adobe.com/en/docs/substance-3d/bakers/bakers-settings/common-parameters
- https://experienceleague.adobe.com/en/docs/substance-3d/bakers/features/matching-by-name
- https://experienceleague.adobe.com/en/docs/substance-3d/bakers/features/gpu-raytracing
- https://experienceleague.adobe.com/en/docs/substance-3d/bakers/guides/performances-and-optimizations
- https://experienceleague.adobe.com/en/docs/substance-3d/bakers/common-questions/what-is-the-difference-between-the-opengl-and-directx-normal-format
- https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/texture-set/texture-set
- https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/interface/baking-mode/mesh-map-bakers
- https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/baking/how-to-bake-mesh-maps
- https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/features/uv-tiles/uv-tiles
- https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/technical-support/workflow-issues/export-issues/texture-dilation-or-padding
- https://www.adobe.com/products/substance3d/magazine/substance-painter-lightning-fast-bakers.html
- https://magazine.substance3d.com/paint-across-uv-tiles-udims-in-substance-painter/
- https://docs.blender.org/manual/en/latest/render/cycles/baking.html
- https://docs.blender.org/api/current/bpy.types.BakeSettings.html
- https://docs.blender.org/manual/en/latest/modeling/meshes/uv/workflows/udims.html
- https://github.com/mmikk/MikkTSpace/blob/master/mikktspace.h
- https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html
- https://github.com/KhronosGroup/glTF/issues/952
- https://bgolus.medium.com/generating-perfect-normal-maps-for-unity-f929e673fc57
- https://discussions.unity.com/t/604370
- https://blog.selfshadow.com/2011/07/22/specular-showdown/
- https://gamedev.net/forums/topic/652584-toksvig-aa-and-normal-map-precision-issues/
- https://polycount.com/discussion/147227/skew-you-buddy-making-sense-of-skewed-normal-map-details
- https://polycount.com/discussion/191707/padding
- https://polycount.com/discussion/139642/questions-about-normal-baking-via-explosion
- https://polycount.com/discussion/116922/a-solution-to-normal-maps-with-mirrored-uvs-in-udk
- https://polycount.com/discussion/95168/overlapping-mirroring-uvs-and-normal-maps
- https://polycount.com/discussion/159989/handplane
- https://polycount.com/discussion/115790/exporting-a-cage-from-max-into-xnormal
- https://polycount.com/discussion/193126/substance-painter-normal-map-max-frontal-distance-problem
- https://polycount.com/discussion/221441/bake-xgen-fur-into-normal-map
- https://blenderartists.org/t/baking-hair-normal-map/665664
- https://www.sidefx.com/docs/houdini/solaris/udim.html
- http://bneall.blogspot.com/p/udim-guide.html
