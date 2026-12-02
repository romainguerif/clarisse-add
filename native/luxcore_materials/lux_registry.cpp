// GENERE par generate.py a partir de lux_table.py -- ne pas editer.
//
// Chaque .cma definit deux fonctions statiques au meme nom (declare_class
// et create_cma). On les renomme par macro a l'inclusion pour en loger
// plusieurs dans une seule unite de compilation.

#include "lux_runtime.h"

#define declare_class declare_class_LuxMaterialMatte
#define create_cma create_cma_LuxMaterialMatte
#include <lux_mat_matte.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialRoughmatte
#define create_cma create_cma_LuxMaterialRoughmatte
#include <lux_mat_roughmatte.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialMattetranslucent
#define create_cma create_cma_LuxMaterialMattetranslucent
#include <lux_mat_mattetranslucent.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialRoughmattetranslucent
#define create_cma create_cma_LuxMaterialRoughmattetranslucent
#include <lux_mat_roughmattetranslucent.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialMirror
#define create_cma create_cma_LuxMaterialMirror
#include <lux_mat_mirror.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialGlass
#define create_cma create_cma_LuxMaterialGlass
#include <lux_mat_glass.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialArchglass
#define create_cma create_cma_LuxMaterialArchglass
#include <lux_mat_archglass.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialRoughglass
#define create_cma create_cma_LuxMaterialRoughglass
#include <lux_mat_roughglass.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialGlossy2
#define create_cma create_cma_LuxMaterialGlossy2
#include <lux_mat_glossy2.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialMetal2
#define create_cma create_cma_LuxMaterialMetal2
#include <lux_mat_metal2.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialVelvet
#define create_cma create_cma_LuxMaterialVelvet
#include <lux_mat_velvet.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialCloth
#define create_cma create_cma_LuxMaterialCloth
#include <lux_mat_cloth.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialCarpaint
#define create_cma create_cma_LuxMaterialCarpaint
#include <lux_mat_carpaint.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialGlossytranslucent
#define create_cma create_cma_LuxMaterialGlossytranslucent
#include <lux_mat_glossytranslucent.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialGlossycoating
#define create_cma create_cma_LuxMaterialGlossycoating
#include <lux_mat_glossycoating.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialDisney
#define create_cma create_cma_LuxMaterialDisney
#include <lux_mat_disney.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialMix
#define create_cma create_cma_LuxMaterialMix
#include <lux_mat_mix.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialTwosided
#define create_cma create_cma_LuxMaterialTwosided
#include <lux_mat_twosided.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxMaterialNull
#define create_cma create_cma_LuxMaterialNull
#include <lux_mat_null.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureConstfloat1
#define create_cma create_cma_LuxTextureConstfloat1
#include <lux_tex_constfloat1.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureConstfloat3
#define create_cma create_cma_LuxTextureConstfloat3
#include <lux_tex_constfloat3.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureImagemap
#define create_cma create_cma_LuxTextureImagemap
#include <lux_tex_imagemap.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureCheckerboard2d
#define create_cma create_cma_LuxTextureCheckerboard2d
#include <lux_tex_checkerboard2d.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureDots
#define create_cma create_cma_LuxTextureDots
#include <lux_tex_dots.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureUv
#define create_cma create_cma_LuxTextureUv
#include <lux_tex_uv.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBombing
#define create_cma create_cma_LuxTextureBombing
#include <lux_tex_bombing.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureCheckerboard3d
#define create_cma create_cma_LuxTextureCheckerboard3d
#include <lux_tex_checkerboard3d.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureFbm
#define create_cma create_cma_LuxTextureFbm
#include <lux_tex_fbm.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureMarble
#define create_cma create_cma_LuxTextureMarble
#include <lux_tex_marble.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureWrinkled
#define create_cma create_cma_LuxTextureWrinkled
#include <lux_tex_wrinkled.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureWindy
#define create_cma create_cma_LuxTextureWindy
#include <lux_tex_windy.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBrick
#define create_cma create_cma_LuxTextureBrick
#include <lux_tex_brick.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureTriplanar
#define create_cma create_cma_LuxTextureTriplanar
#include <lux_tex_triplanar.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderBlend
#define create_cma create_cma_LuxTextureBlenderBlend
#include <lux_tex_blender_blend.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderClouds
#define create_cma create_cma_LuxTextureBlenderClouds
#include <lux_tex_blender_clouds.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderDistortednoise
#define create_cma create_cma_LuxTextureBlenderDistortednoise
#include <lux_tex_blender_distortednoise.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderMagic
#define create_cma create_cma_LuxTextureBlenderMagic
#include <lux_tex_blender_magic.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderMarble
#define create_cma create_cma_LuxTextureBlenderMarble
#include <lux_tex_blender_marble.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderMusgrave
#define create_cma create_cma_LuxTextureBlenderMusgrave
#include <lux_tex_blender_musgrave.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderNoise
#define create_cma create_cma_LuxTextureBlenderNoise
#include <lux_tex_blender_noise.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderStucci
#define create_cma create_cma_LuxTextureBlenderStucci
#include <lux_tex_blender_stucci.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderWood
#define create_cma create_cma_LuxTextureBlenderWood
#include <lux_tex_blender_wood.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlenderVoronoi
#define create_cma create_cma_LuxTextureBlenderVoronoi
#include <lux_tex_blender_voronoi.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureScale
#define create_cma create_cma_LuxTextureScale
#include <lux_tex_scale.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureAdd
#define create_cma create_cma_LuxTextureAdd
#include <lux_tex_add.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureSubtract
#define create_cma create_cma_LuxTextureSubtract
#include <lux_tex_subtract.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureDivide
#define create_cma create_cma_LuxTextureDivide
#include <lux_tex_divide.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureMix
#define create_cma create_cma_LuxTextureMix
#include <lux_tex_mix.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTexturePower
#define create_cma create_cma_LuxTexturePower
#include <lux_tex_power.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureAbs
#define create_cma create_cma_LuxTextureAbs
#include <lux_tex_abs.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureClamp
#define create_cma create_cma_LuxTextureClamp
#include <lux_tex_clamp.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureRemap
#define create_cma create_cma_LuxTextureRemap
#include <lux_tex_remap.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureDotproduct
#define create_cma create_cma_LuxTextureDotproduct
#include <lux_tex_dotproduct.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureLessthan
#define create_cma create_cma_LuxTextureLessthan
#include <lux_tex_lessthan.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureGreaterthan
#define create_cma create_cma_LuxTextureGreaterthan
#include <lux_tex_greaterthan.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureRounding
#define create_cma create_cma_LuxTextureRounding
#include <lux_tex_rounding.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureModulo
#define create_cma create_cma_LuxTextureModulo
#include <lux_tex_modulo.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureMakefloat3
#define create_cma create_cma_LuxTextureMakefloat3
#include <lux_tex_makefloat3.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureSplitfloat3
#define create_cma create_cma_LuxTextureSplitfloat3
#include <lux_tex_splitfloat3.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBilerp
#define create_cma create_cma_LuxTextureBilerp
#include <lux_tex_bilerp.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureRandom
#define create_cma create_cma_LuxTextureRandom
#include <lux_tex_random.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBand
#define create_cma create_cma_LuxTextureBand
#include <lux_tex_band.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureHsv
#define create_cma create_cma_LuxTextureHsv
#include <lux_tex_hsv.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBrightcontrast
#define create_cma create_cma_LuxTextureBrightcontrast
#include <lux_tex_brightcontrast.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureColordepth
#define create_cma create_cma_LuxTextureColordepth
#include <lux_tex_colordepth.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureBlackbody
#define create_cma create_cma_LuxTextureBlackbody
#include <lux_tex_blackbody.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureFresnelcolor
#define create_cma create_cma_LuxTextureFresnelcolor
#include <lux_tex_fresnelcolor.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureFresnelconst
#define create_cma create_cma_LuxTextureFresnelconst
#include <lux_tex_fresnelconst.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureNormalmap
#define create_cma create_cma_LuxTextureNormalmap
#include <lux_tex_normalmap.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureDistort
#define create_cma create_cma_LuxTextureDistort
#include <lux_tex_distort.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureHitpointcolor
#define create_cma create_cma_LuxTextureHitpointcolor
#include <lux_tex_hitpointcolor.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureHitpointalpha
#define create_cma create_cma_LuxTextureHitpointalpha
#include <lux_tex_hitpointalpha.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureHitpointgrey
#define create_cma create_cma_LuxTextureHitpointgrey
#include <lux_tex_hitpointgrey.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureWireframe
#define create_cma create_cma_LuxTextureWireframe
#include <lux_tex_wireframe.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureObjectid
#define create_cma create_cma_LuxTextureObjectid
#include <lux_tex_objectid.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureObjectidcolor
#define create_cma create_cma_LuxTextureObjectidcolor
#include <lux_tex_objectidcolor.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureObjectidnormalized
#define create_cma create_cma_LuxTextureObjectidnormalized
#include <lux_tex_objectidnormalized.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTexturePosition
#define create_cma create_cma_LuxTexturePosition
#include <lux_tex_position.cma>
#undef declare_class
#undef create_cma
#define declare_class declare_class_LuxTextureShadingnormal
#define create_cma create_cma_LuxTextureShadingnormal
#include <lux_tex_shadingnormal.cma>
#undef declare_class
#undef create_cma

static const LuxMatRecipe s_mat_recipes[] = {
    { "LuxMaterialMatte", LUX_MAT_DIFFUSE, "kd", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialRoughmatte", LUX_MAT_DIFFUSE, "kd", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialMattetranslucent", LUX_MAT_TRANSLUCENT, "kr", "kt", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialRoughmattetranslucent", LUX_MAT_TRANSLUCENT, "kr", "kt", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialMirror", LUX_MAT_MIRROR, "kr", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialGlass", LUX_MAT_GLASS, "kt", "kr", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialArchglass", LUX_MAT_GLASS, "kt", "kr", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialRoughglass", LUX_MAT_GLASS, "kt", "kr", "uroughness", nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialGlossy2", LUX_MAT_GLOSSY, "kd", "ks", "uroughness", nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialMetal2", LUX_MAT_METAL, nullptr, nullptr, "uroughness", nullptr, nullptr, nullptr, nullptr, "preset" },
    { "LuxMaterialVelvet", LUX_MAT_DIFFUSE, "kd", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialCloth", LUX_MAT_DIFFUSE, "warp_kd", nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, "preset" },
    { "LuxMaterialCarpaint", LUX_MAT_GLOSSY, "kd", "ks1", "m1", nullptr, nullptr, nullptr, nullptr, "preset" },
    { "LuxMaterialGlossytranslucent", LUX_MAT_GLOSSY, "kd", "ks", "uroughness", nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialGlossycoating", LUX_MAT_COATING, nullptr, "ks", "uroughness", nullptr, nullptr, "base", nullptr, nullptr },
    { "LuxMaterialDisney", LUX_MAT_DISNEY, "basecolor", nullptr, "roughness", "metallic", nullptr, nullptr, nullptr, nullptr },
    { "LuxMaterialMix", LUX_MAT_MIX, nullptr, nullptr, nullptr, nullptr, "amount", "material1", "material2", nullptr },
    { "LuxMaterialTwosided", LUX_MAT_TWOSIDED, nullptr, nullptr, nullptr, nullptr, nullptr, "frontmaterial", "backmaterial", nullptr },
    { "LuxMaterialNull", LUX_MAT_NULL, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr },
};

static const LuxTexRecipe s_tex_recipes[] = {
    { "LuxTextureConstfloat1", LUX_TEX_CONST1, 0, "value", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureConstfloat3", LUX_TEX_CONST3, 0, "value", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureImagemap", LUX_TEX_IMAGEMAP, 2, nullptr, "gain", "gamma", nullptr, nullptr },
    { "LuxTextureCheckerboard2d", LUX_TEX_CHECKER2D, 2, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureDots", LUX_TEX_DOTS, 2, "inside", "outside", nullptr, nullptr, nullptr },
    { "LuxTextureUv", LUX_TEX_UV, 2, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBombing", LUX_TEX_PASS, 2, "background", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureCheckerboard3d", LUX_TEX_CHECKER3D, 3, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureFbm", LUX_TEX_FBM, 3, "octaves", "roughness", nullptr, nullptr, nullptr },
    { "LuxTextureMarble", LUX_TEX_MARBLE, 3, "octaves", "roughness", "scale", "variation", nullptr },
    { "LuxTextureWrinkled", LUX_TEX_WRINKLED, 3, "octaves", "roughness", nullptr, nullptr, nullptr },
    { "LuxTextureWindy", LUX_TEX_WINDY, 3, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBrick", LUX_TEX_BRICK, 3, "bricktex", "mortartex", "brickwidth", "brickheight", "mortarsize" },
    { "LuxTextureTriplanar", LUX_TEX_AVG3, 3, "texture1", "texture2", "texture3", nullptr, nullptr },
    { "LuxTextureBlenderBlend", LUX_TEX_BLEND, 3, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderClouds", LUX_TEX_BNOISE, 3, "noisesize", "noisedepth", nullptr, nullptr, nullptr },
    { "LuxTextureBlenderDistortednoise", LUX_TEX_BNOISE, 3, "noisesize", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderMagic", LUX_TEX_BNOISE, 3, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderMarble", LUX_TEX_BMARBLE, 3, nullptr, nullptr, "noisesize", nullptr, nullptr },
    { "LuxTextureBlenderMusgrave", LUX_TEX_BNOISE, 3, "noisesize", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderNoise", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderStucci", LUX_TEX_BNOISE, 3, "noisesize", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderWood", LUX_TEX_WOOD, 3, "noisesize", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlenderVoronoi", LUX_TEX_BNOISE, 3, "noisesize", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureScale", LUX_TEX_MUL, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureAdd", LUX_TEX_ADD, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureSubtract", LUX_TEX_SUB, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureDivide", LUX_TEX_DIV, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureMix", LUX_TEX_MIX, 0, "amount", "texture1", "texture2", nullptr, nullptr },
    { "LuxTexturePower", LUX_TEX_POW, 0, "base", "exponent", nullptr, nullptr, nullptr },
    { "LuxTextureAbs", LUX_TEX_ABS, 0, "texture", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureClamp", LUX_TEX_CLAMP, 0, "texture", "min", "max", nullptr, nullptr },
    { "LuxTextureRemap", LUX_TEX_REMAP, 0, "value", "sourcemin", "sourcemax", "targetmin", "targetmax" },
    { "LuxTextureDotproduct", LUX_TEX_DOT, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureLessthan", LUX_TEX_LESS, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureGreaterthan", LUX_TEX_GREATER, 0, "texture1", "texture2", nullptr, nullptr, nullptr },
    { "LuxTextureRounding", LUX_TEX_ROUND, 0, "texture", "increment", nullptr, nullptr, nullptr },
    { "LuxTextureModulo", LUX_TEX_MOD, 0, "texture", "modulo", nullptr, nullptr, nullptr },
    { "LuxTextureMakefloat3", LUX_TEX_MAKE3, 0, "texture1", "texture2", "texture3", nullptr, nullptr },
    { "LuxTextureSplitfloat3", LUX_TEX_SPLIT, 0, "texture", "channel", nullptr, nullptr, nullptr },
    { "LuxTextureBilerp", LUX_TEX_AVG4, 0, "texture00", "texture01", "texture10", "texture11", nullptr },
    { "LuxTextureRandom", LUX_TEX_PASS, 0, "texture", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBand", LUX_TEX_BAND, 0, "amount", "offset0", "value0", "offset1", "value1" },
    { "LuxTextureHsv", LUX_TEX_HSV, 0, "texture", "hue", "saturation", "value", nullptr },
    { "LuxTextureBrightcontrast", LUX_TEX_BRIGHTCONTRAST, 0, "texture", "brightness", "contrast", nullptr, nullptr },
    { "LuxTextureColordepth", LUX_TEX_PASS, 0, "kt", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureBlackbody", LUX_TEX_BLACKBODY, 0, "temperature", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureFresnelcolor", LUX_TEX_PASS, 0, "kr", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureFresnelconst", LUX_TEX_FRESNELNK, 0, "n", "k", nullptr, nullptr, nullptr },
    { "LuxTextureNormalmap", LUX_TEX_PASS, 0, "texture", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureDistort", LUX_TEX_PASS, 0, "texture", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureHitpointcolor", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureHitpointalpha", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureHitpointgrey", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureWireframe", LUX_TEX_PASS, 0, "inside", nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureObjectid", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureObjectidcolor", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureObjectidnormalized", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTexturePosition", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
    { "LuxTextureShadingnormal", LUX_TEX_NEUTRAL, 0, nullptr, nullptr, nullptr, nullptr, nullptr },
};

void
lux_register_all(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClassFactory& classes = app.get_factory().get_classes();
    lux_register_material(new_classes, declare_class_LuxMaterialMatte(classes, true), (LuxCreateCma)create_cma_LuxMaterialMatte, &s_mat_recipes[0]);
    lux_register_material(new_classes, declare_class_LuxMaterialRoughmatte(classes, true), (LuxCreateCma)create_cma_LuxMaterialRoughmatte, &s_mat_recipes[1]);
    lux_register_material(new_classes, declare_class_LuxMaterialMattetranslucent(classes, true), (LuxCreateCma)create_cma_LuxMaterialMattetranslucent, &s_mat_recipes[2]);
    lux_register_material(new_classes, declare_class_LuxMaterialRoughmattetranslucent(classes, true), (LuxCreateCma)create_cma_LuxMaterialRoughmattetranslucent, &s_mat_recipes[3]);
    lux_register_material(new_classes, declare_class_LuxMaterialMirror(classes, true), (LuxCreateCma)create_cma_LuxMaterialMirror, &s_mat_recipes[4]);
    lux_register_material(new_classes, declare_class_LuxMaterialGlass(classes, true), (LuxCreateCma)create_cma_LuxMaterialGlass, &s_mat_recipes[5]);
    lux_register_material(new_classes, declare_class_LuxMaterialArchglass(classes, true), (LuxCreateCma)create_cma_LuxMaterialArchglass, &s_mat_recipes[6]);
    lux_register_material(new_classes, declare_class_LuxMaterialRoughglass(classes, true), (LuxCreateCma)create_cma_LuxMaterialRoughglass, &s_mat_recipes[7]);
    lux_register_material(new_classes, declare_class_LuxMaterialGlossy2(classes, true), (LuxCreateCma)create_cma_LuxMaterialGlossy2, &s_mat_recipes[8]);
    lux_register_material(new_classes, declare_class_LuxMaterialMetal2(classes, true), (LuxCreateCma)create_cma_LuxMaterialMetal2, &s_mat_recipes[9]);
    lux_register_material(new_classes, declare_class_LuxMaterialVelvet(classes, true), (LuxCreateCma)create_cma_LuxMaterialVelvet, &s_mat_recipes[10]);
    lux_register_material(new_classes, declare_class_LuxMaterialCloth(classes, true), (LuxCreateCma)create_cma_LuxMaterialCloth, &s_mat_recipes[11]);
    lux_register_material(new_classes, declare_class_LuxMaterialCarpaint(classes, true), (LuxCreateCma)create_cma_LuxMaterialCarpaint, &s_mat_recipes[12]);
    lux_register_material(new_classes, declare_class_LuxMaterialGlossytranslucent(classes, true), (LuxCreateCma)create_cma_LuxMaterialGlossytranslucent, &s_mat_recipes[13]);
    lux_register_material(new_classes, declare_class_LuxMaterialGlossycoating(classes, true), (LuxCreateCma)create_cma_LuxMaterialGlossycoating, &s_mat_recipes[14]);
    lux_register_material(new_classes, declare_class_LuxMaterialDisney(classes, true), (LuxCreateCma)create_cma_LuxMaterialDisney, &s_mat_recipes[15]);
    lux_register_material(new_classes, declare_class_LuxMaterialMix(classes, true), (LuxCreateCma)create_cma_LuxMaterialMix, &s_mat_recipes[16]);
    lux_register_material(new_classes, declare_class_LuxMaterialTwosided(classes, true), (LuxCreateCma)create_cma_LuxMaterialTwosided, &s_mat_recipes[17]);
    lux_register_material(new_classes, declare_class_LuxMaterialNull(classes, true), (LuxCreateCma)create_cma_LuxMaterialNull, &s_mat_recipes[18]);
    lux_register_texture(new_classes, declare_class_LuxTextureConstfloat1(classes, true), (LuxCreateCma)create_cma_LuxTextureConstfloat1, &s_tex_recipes[0], false);
    lux_register_texture(new_classes, declare_class_LuxTextureConstfloat3(classes, true), (LuxCreateCma)create_cma_LuxTextureConstfloat3, &s_tex_recipes[1], false);
    lux_register_texture(new_classes, declare_class_LuxTextureImagemap(classes, true), (LuxCreateCma)create_cma_LuxTextureImagemap, &s_tex_recipes[2], true);
    lux_register_texture(new_classes, declare_class_LuxTextureCheckerboard2d(classes, true), (LuxCreateCma)create_cma_LuxTextureCheckerboard2d, &s_tex_recipes[3], true);
    lux_register_texture(new_classes, declare_class_LuxTextureDots(classes, true), (LuxCreateCma)create_cma_LuxTextureDots, &s_tex_recipes[4], true);
    lux_register_texture(new_classes, declare_class_LuxTextureUv(classes, true), (LuxCreateCma)create_cma_LuxTextureUv, &s_tex_recipes[5], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBombing(classes, true), (LuxCreateCma)create_cma_LuxTextureBombing, &s_tex_recipes[6], true);
    lux_register_texture(new_classes, declare_class_LuxTextureCheckerboard3d(classes, true), (LuxCreateCma)create_cma_LuxTextureCheckerboard3d, &s_tex_recipes[7], true);
    lux_register_texture(new_classes, declare_class_LuxTextureFbm(classes, true), (LuxCreateCma)create_cma_LuxTextureFbm, &s_tex_recipes[8], true);
    lux_register_texture(new_classes, declare_class_LuxTextureMarble(classes, true), (LuxCreateCma)create_cma_LuxTextureMarble, &s_tex_recipes[9], true);
    lux_register_texture(new_classes, declare_class_LuxTextureWrinkled(classes, true), (LuxCreateCma)create_cma_LuxTextureWrinkled, &s_tex_recipes[10], true);
    lux_register_texture(new_classes, declare_class_LuxTextureWindy(classes, true), (LuxCreateCma)create_cma_LuxTextureWindy, &s_tex_recipes[11], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBrick(classes, true), (LuxCreateCma)create_cma_LuxTextureBrick, &s_tex_recipes[12], true);
    lux_register_texture(new_classes, declare_class_LuxTextureTriplanar(classes, true), (LuxCreateCma)create_cma_LuxTextureTriplanar, &s_tex_recipes[13], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderBlend(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderBlend, &s_tex_recipes[14], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderClouds(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderClouds, &s_tex_recipes[15], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderDistortednoise(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderDistortednoise, &s_tex_recipes[16], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderMagic(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderMagic, &s_tex_recipes[17], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderMarble(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderMarble, &s_tex_recipes[18], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderMusgrave(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderMusgrave, &s_tex_recipes[19], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderNoise(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderNoise, &s_tex_recipes[20], false);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderStucci(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderStucci, &s_tex_recipes[21], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderWood(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderWood, &s_tex_recipes[22], true);
    lux_register_texture(new_classes, declare_class_LuxTextureBlenderVoronoi(classes, true), (LuxCreateCma)create_cma_LuxTextureBlenderVoronoi, &s_tex_recipes[23], true);
    lux_register_texture(new_classes, declare_class_LuxTextureScale(classes, true), (LuxCreateCma)create_cma_LuxTextureScale, &s_tex_recipes[24], false);
    lux_register_texture(new_classes, declare_class_LuxTextureAdd(classes, true), (LuxCreateCma)create_cma_LuxTextureAdd, &s_tex_recipes[25], false);
    lux_register_texture(new_classes, declare_class_LuxTextureSubtract(classes, true), (LuxCreateCma)create_cma_LuxTextureSubtract, &s_tex_recipes[26], false);
    lux_register_texture(new_classes, declare_class_LuxTextureDivide(classes, true), (LuxCreateCma)create_cma_LuxTextureDivide, &s_tex_recipes[27], false);
    lux_register_texture(new_classes, declare_class_LuxTextureMix(classes, true), (LuxCreateCma)create_cma_LuxTextureMix, &s_tex_recipes[28], false);
    lux_register_texture(new_classes, declare_class_LuxTexturePower(classes, true), (LuxCreateCma)create_cma_LuxTexturePower, &s_tex_recipes[29], false);
    lux_register_texture(new_classes, declare_class_LuxTextureAbs(classes, true), (LuxCreateCma)create_cma_LuxTextureAbs, &s_tex_recipes[30], false);
    lux_register_texture(new_classes, declare_class_LuxTextureClamp(classes, true), (LuxCreateCma)create_cma_LuxTextureClamp, &s_tex_recipes[31], false);
    lux_register_texture(new_classes, declare_class_LuxTextureRemap(classes, true), (LuxCreateCma)create_cma_LuxTextureRemap, &s_tex_recipes[32], false);
    lux_register_texture(new_classes, declare_class_LuxTextureDotproduct(classes, true), (LuxCreateCma)create_cma_LuxTextureDotproduct, &s_tex_recipes[33], false);
    lux_register_texture(new_classes, declare_class_LuxTextureLessthan(classes, true), (LuxCreateCma)create_cma_LuxTextureLessthan, &s_tex_recipes[34], false);
    lux_register_texture(new_classes, declare_class_LuxTextureGreaterthan(classes, true), (LuxCreateCma)create_cma_LuxTextureGreaterthan, &s_tex_recipes[35], false);
    lux_register_texture(new_classes, declare_class_LuxTextureRounding(classes, true), (LuxCreateCma)create_cma_LuxTextureRounding, &s_tex_recipes[36], false);
    lux_register_texture(new_classes, declare_class_LuxTextureModulo(classes, true), (LuxCreateCma)create_cma_LuxTextureModulo, &s_tex_recipes[37], false);
    lux_register_texture(new_classes, declare_class_LuxTextureMakefloat3(classes, true), (LuxCreateCma)create_cma_LuxTextureMakefloat3, &s_tex_recipes[38], false);
    lux_register_texture(new_classes, declare_class_LuxTextureSplitfloat3(classes, true), (LuxCreateCma)create_cma_LuxTextureSplitfloat3, &s_tex_recipes[39], false);
    lux_register_texture(new_classes, declare_class_LuxTextureBilerp(classes, true), (LuxCreateCma)create_cma_LuxTextureBilerp, &s_tex_recipes[40], false);
    lux_register_texture(new_classes, declare_class_LuxTextureRandom(classes, true), (LuxCreateCma)create_cma_LuxTextureRandom, &s_tex_recipes[41], false);
    lux_register_texture(new_classes, declare_class_LuxTextureBand(classes, true), (LuxCreateCma)create_cma_LuxTextureBand, &s_tex_recipes[42], false);
    lux_register_texture(new_classes, declare_class_LuxTextureHsv(classes, true), (LuxCreateCma)create_cma_LuxTextureHsv, &s_tex_recipes[43], false);
    lux_register_texture(new_classes, declare_class_LuxTextureBrightcontrast(classes, true), (LuxCreateCma)create_cma_LuxTextureBrightcontrast, &s_tex_recipes[44], false);
    lux_register_texture(new_classes, declare_class_LuxTextureColordepth(classes, true), (LuxCreateCma)create_cma_LuxTextureColordepth, &s_tex_recipes[45], false);
    lux_register_texture(new_classes, declare_class_LuxTextureBlackbody(classes, true), (LuxCreateCma)create_cma_LuxTextureBlackbody, &s_tex_recipes[46], false);
    lux_register_texture(new_classes, declare_class_LuxTextureFresnelcolor(classes, true), (LuxCreateCma)create_cma_LuxTextureFresnelcolor, &s_tex_recipes[47], false);
    lux_register_texture(new_classes, declare_class_LuxTextureFresnelconst(classes, true), (LuxCreateCma)create_cma_LuxTextureFresnelconst, &s_tex_recipes[48], false);
    lux_register_texture(new_classes, declare_class_LuxTextureNormalmap(classes, true), (LuxCreateCma)create_cma_LuxTextureNormalmap, &s_tex_recipes[49], false);
    lux_register_texture(new_classes, declare_class_LuxTextureDistort(classes, true), (LuxCreateCma)create_cma_LuxTextureDistort, &s_tex_recipes[50], false);
    lux_register_texture(new_classes, declare_class_LuxTextureHitpointcolor(classes, true), (LuxCreateCma)create_cma_LuxTextureHitpointcolor, &s_tex_recipes[51], false);
    lux_register_texture(new_classes, declare_class_LuxTextureHitpointalpha(classes, true), (LuxCreateCma)create_cma_LuxTextureHitpointalpha, &s_tex_recipes[52], false);
    lux_register_texture(new_classes, declare_class_LuxTextureHitpointgrey(classes, true), (LuxCreateCma)create_cma_LuxTextureHitpointgrey, &s_tex_recipes[53], false);
    lux_register_texture(new_classes, declare_class_LuxTextureWireframe(classes, true), (LuxCreateCma)create_cma_LuxTextureWireframe, &s_tex_recipes[54], false);
    lux_register_texture(new_classes, declare_class_LuxTextureObjectid(classes, true), (LuxCreateCma)create_cma_LuxTextureObjectid, &s_tex_recipes[55], false);
    lux_register_texture(new_classes, declare_class_LuxTextureObjectidcolor(classes, true), (LuxCreateCma)create_cma_LuxTextureObjectidcolor, &s_tex_recipes[56], false);
    lux_register_texture(new_classes, declare_class_LuxTextureObjectidnormalized(classes, true), (LuxCreateCma)create_cma_LuxTextureObjectidnormalized, &s_tex_recipes[57], false);
    lux_register_texture(new_classes, declare_class_LuxTexturePosition(classes, true), (LuxCreateCma)create_cma_LuxTexturePosition, &s_tex_recipes[58], false);
    lux_register_texture(new_classes, declare_class_LuxTextureShadingnormal(classes, true), (LuxCreateCma)create_cma_LuxTextureShadingnormal, &s_tex_recipes[59], false);
}
