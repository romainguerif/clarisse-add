# -*- coding: utf-8 -*-
"""Genere les deux CID du module luxcore_layer (a relancer si la table des AOV
change) :

  native/luxcore_layer/luxcore_layer.cid         LayerLux : attributs de Layer3d
      recopies (ceux que LuxCore ignore sont caches) + groupe luxcore ;
  native/luxcore_layer/luxcore_layer_simple.cid  LayerLuxSimple : reglages et
      AOV par cases sur le layer.

Les AOV viennent de native/luxcore_renderer/luxcore_aov_table.h (source unique).
Le texte de Layer3d vient de la sonde de l'etude (tests/etude_aov/etude_aov_b).

    python native/tests/luxcore_layer_gen_cid.py
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = os.path.dirname(HERE)
TABLE = os.path.join(NATIVE, "luxcore_renderer", "luxcore_aov_table.h")
LAYER3D = os.path.join(HERE, "etude_aov", "etude_aov_b", "etude_aov_b.cid")
OUT = os.path.join(NATIVE, "luxcore_layer")

# Attributs de Layer3d laisses visibles : ceux que LayerLux traduit.
VISIBLE = {"matte_objects", "matte_color", "matte_alpha"}


def aov_table():
    rows = []
    for m in re.finditer(r'\{"(\w+)",\s*(true|false),\s*"[^"]*",\s*\d+,\s*\d+,\s*\d+,\s*\d+,\s*"(\w+)",\s*(-?\d+),\s*"([^"]*)"\}',
                         open(TABLE, encoding="utf-8").read()):
        rows.append((m.group(1), m.group(3), int(m.group(4)), m.group(5)))
    return rows


def layer3d_groups():
    """Les groupes d'attributs de Layer3d (texte de la sonde), avec `hidden yes`
    ajoute a chaque attribut que LuxCore ne traduit pas."""
    text = open(LAYER3D, encoding="utf-8").read()
    body = text[text.index("attribute_group"):text.rstrip().rindex("}")]
    out = []
    for line in body.splitlines():
        out.append(line)
        m = re.match(r'^(\s{8})(\w[\w<>\[\]]*) "(\w+)" \{\s*$', line)
        if m and m.group(3) not in VISIBLE and "hidden yes" not in body.split(line, 1)[1].split("}", 1)[0]:
            out.append(m.group(1) + "    hidden yes")
    return "\n".join(out).rstrip() + "\n"


COMMON_DOC = ("Rendu GPU par LuxCoreRender, interactif dans l'Image View et final (Render Manager, cnode). "
              "Le layer lance un serveur LuxCore dans un processus a part (Python + pyluxcore), lui envoie la "
              "scene (geometries, instances, materiaux, camera active, lumieres du layer) puis seulement ce qui "
              "change. L'image revient par memoire partagee et s'affine toute seule. Documentation : "
              "docs/luxcore-layer.md.")

RENDER_MODE = '''        long "render_mode" {
            doc "Interactif : le rendu repart a chaque changement de la scene et s'affine sans fin.\\nFinal : rend jusqu'a Halt Spp echantillons par pixel (ou Halt Time) ; l'evaluation de l'image ATTEND la fin du rendu.\\n\\nRendu sur disque (cnode, Render Manager en batch) : toujours en Final, quel que soit ce reglage. Dans Clarisse ouvert, choisir Final avant de lancer le Render Manager, sinon c'est l'image du moment qui est ecrite."
            preset "Interactif" "0"
            preset "Final" "1"
            output "image"
            value 0
        }
'''
AOV_INTERACTIVE = '''        bool "aov_interactive" {
            doc "Demande aussi les AOV pendant le rendu interactif (sinon seulement en Final et en rendu sur disque). Chaque AOV coute une copie par image publiee."
            output "image"
            value no
        }
'''
STATE = '''        string "server_state" {
            doc "Etat du serveur LuxCore, mis a jour par le layer : demarrage, connecte, rendu, echantillons par pixel, dernier message d'erreur. Lecture seule."
            read_only yes
            output "none"
            value "arrete"
        }
        bool "log_messages" {
            doc "Ecrit dans le log chaque message envoye au serveur (op, id, tailles)."
            output "none"
            value no
        }
'''


def layer_lux():
    return ('class "LayerLux" "LayerScene" {\n'
            '    #version 0.2\n'
            '    doc "%s Les AOV se choisissent dans l\'AOV Editor (Layer 3D) ; les reglages LuxCore (arret, '
            'caustiques, interpreteur) sont sur le renderer : assigner un RendererLux a l\'attribut Renderer. '
            'En cas de souci d\'affichage, LayerLuxSimple fait la meme chose sans se presenter comme un Layer 3D."\n'
            % COMMON_DOC
            + '    attribute_group "luxcore" {\n' + RENDER_MODE + AOV_INTERACTIVE + STATE + '    }\n'
            + "    " + layer3d_groups().strip() + "\n}\n")


def layer_lux_simple():
    aovs = ""
    for group, typ, lux_id, desc in aov_table():
        aovs += ('        bool "aov_%s" {\n'
                 '            doc "AOV %s : sortie LuxCore %s%s, canaux du groupe %s dans l\'image et l\'EXR."\n'
                 '            output "image"\n'
                 '            value no\n'
                 '        }\n' % (group, desc, typ, (" (id %d)" % lux_id) if lux_id >= 0 else "", group))
    return ('class "LayerLuxSimple" "LayerScene" {\n'
            '    #version 0.2\n'
            '    doc "%s Variante sans AOV Editor : AOV et reglages sur le layer lui-meme."\n' % COMMON_DOC
            + '    attribute_group "luxcore" {\n' + RENDER_MODE + '''        bool "caustics" {
            doc "Caustiques par PhotonGI (verre, eau). En interactif, elles se calculent quand la scene ne bouge plus depuis une seconde ; toute nouvelle edition les suspend."
            output "image"
            value no
        }
        long "halt_spp" {
            doc "Mode Final : nombre d'echantillons par pixel ou le rendu s'arrete (0 = pas de limite en echantillons)."
            numeric_range yes 0 1000000
            ui_range yes 16 4096
            output "image"
            value 256
        }
        double "halt_time" {
            doc "Mode Final : duree maximale du rendu, en secondes (0 = pas de limite de temps). Le rendu s'arrete a la premiere des deux limites."
            numeric_range yes 0 1000000
            ui_range yes 0 3600
            output "image"
            value 0
        }
        string "server_python" {
            doc "L'interpreteur Python qui porte pyluxcore. Vide : celui choisi a l'installation (%APPDATA%\\\\Isotropix\\\\Clarisse\\\\clarisse_add_luxcore.json). Le changer relance le serveur."
            output "image"
            value ""
        }
''' + STATE + '    }\n'
            + '    attribute_group "aov" {\n' + AOV_INTERACTIVE + aovs + '''        long "object_mask_id" {
            doc "Id d'objet LuxCore de l'AOV lux_object_mask (le Log liste les ids des objets)."
            numeric_range yes 0 2147483647
            output "image"
            value 0
        }
        long "material_mask_id" {
            doc "Id de materiau LuxCore de l'AOV lux_material_mask."
            numeric_range yes 0 2147483647
            output "image"
            value 0
        }
    }
    attribute_group "rendering>visibility" {
        group "matte_objects" {
            doc "Objets detoures (holdout LuxCore : noir, alpha 0)."
            filter "SceneObject"
            input "shading" "motion" "geometry"
            dirtiness_pass_through yes
            value ""
        }
    }
}
''')


def main():
    for name, text in (("luxcore_layer.cid", layer_lux()), ("luxcore_layer_simple.cid", layer_lux_simple())):
        path = os.path.join(OUT, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("%s : %d lignes" % (path, text.count("\n")))
    print("AOV de la table : %d" % len(aov_table()))


if __name__ == "__main__":
    main()
