// Runtime commun des nodes LuxCore : un module materiau et un module texture
// generiques, pilotes par une recette par classe (lux_registry.cpp, genere).
//
// Ces nodes ne rendent rien de LuxCore : ils portent les proprietes que
// LayerLux lit (contrat docs/contrat-pont-luxcore.md, v2.2) et calculent pour
// le moteur natif de Clarisse une approximation lisible -- couleur de base,
// rugosite, opacite, sous un eclairage frontal.

#ifndef LUX_RUNTIME_H
#define LUX_RUNTIME_H

#include <of_app.h>
#include <of_class.h>
#include <module_object.h>

class ModuleCma;
class CtxEval;

typedef ModuleCma *(*LuxCreateCma)(const CtxEval *);

enum LuxMatKind {
    LUX_MAT_DIFFUSE, LUX_MAT_TRANSLUCENT, LUX_MAT_GLOSSY, LUX_MAT_GLASS,
    LUX_MAT_MIRROR, LUX_MAT_METAL, LUX_MAT_DISNEY, LUX_MAT_NULL,
    LUX_MAT_MIX, LUX_MAT_TWOSIDED, LUX_MAT_COATING
};

enum LuxTexKind {
    LUX_TEX_NEUTRAL, LUX_TEX_PASS, LUX_TEX_CONST1, LUX_TEX_CONST3, LUX_TEX_IMAGEMAP,
    LUX_TEX_CHECKER2D, LUX_TEX_CHECKER3D, LUX_TEX_DOTS, LUX_TEX_UV,
    LUX_TEX_FBM, LUX_TEX_MARBLE, LUX_TEX_WRINKLED, LUX_TEX_WINDY, LUX_TEX_BNOISE,
    LUX_TEX_WOOD, LUX_TEX_BLEND, LUX_TEX_BRICK, LUX_TEX_AVG3, LUX_TEX_AVG4,
    LUX_TEX_MUL, LUX_TEX_ADD, LUX_TEX_SUB, LUX_TEX_DIV, LUX_TEX_MIX, LUX_TEX_POW,
    LUX_TEX_ABS, LUX_TEX_CLAMP, LUX_TEX_REMAP, LUX_TEX_DOT, LUX_TEX_LESS,
    LUX_TEX_GREATER, LUX_TEX_ROUND, LUX_TEX_MOD, LUX_TEX_MAKE3, LUX_TEX_SPLIT,
    LUX_TEX_BAND, LUX_TEX_HSV, LUX_TEX_BRIGHTCONTRAST, LUX_TEX_BLACKBODY,
    LUX_TEX_FRESNELNK, LUX_TEX_BMARBLE
};

// Noms d'attributs (deja convertis '.' -> '__'), nullptr si absent.
struct LuxMatRecipe {
    const char *cls;
    int kind;
    const char *color, *spec, *rough, *metal, *amount, *a, *b, *preset;
};

struct LuxTexRecipe {
    const char *cls;
    int kind;
    int mapping;            // 0, 2 (uv) ou 3
    const char *a, *b, *c, *d, *e;
};

void lux_register_material(CoreVector<OfClass *>& new_classes, OfClass *cls,
                           LuxCreateCma create_cma, const LuxMatRecipe *recipe);
void lux_register_texture(CoreVector<OfClass *>& new_classes, OfClass *cls,
                          LuxCreateCma create_cma, const LuxTexRecipe *recipe, bool spatial);

// Genere : enregistre toutes les classes de lux_table.py.
void lux_register_all(OfApp& app, CoreVector<OfClass *>& new_classes);

#endif
