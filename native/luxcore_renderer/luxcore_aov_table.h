// Table des AOV LuxCore dans Clarisse : groupe du OfChannelManager -> sortie
// LuxCore (film.outputs.N.type, et .id pour les sorties indexees).
//
// Source unique, partagee par RendererLux (qui annonce ces groupes a l'AOV
// Editor par cb_get_aovs) et par LayerLux (qui lit selected_aov_list /
// enabled_aov_list, demande les sorties au serveur et remplit les canaux).
// Documentee dans docs/clarisse-render-aov.md §2.8.
//
// - `factory` : groupe d'usine de Clarisse reutilise tel quel (meme sens) ;
//   ne pas le redeclarer.
// - sinon le groupe est declare par RendererLux (on_register_module) avec les
//   composantes, la profondeur de bits et les modes donnes ici.
// - `lux_id` : -1 pour une sortie non indexee ; >= 0 pour RADIANCE_GROUP ;
//   -2 = id lu sur le renderer (attributs object_mask_id / material_mask_id).
#ifndef LUXCORE_AOV_TABLE_H
#define LUXCORE_AOV_TABLE_H

struct LuxAovDesc {
    const char *group;        // nom du groupe Clarisse (= valeur de selected_aov_list)
    bool factory;             // groupe d'usine de Clarisse
    const char *components;   // composantes separees par des virgules (groupes declares)
    short bit_depth;          // 2 = 16 bits (HALF), 4 = 32 bits (FLOAT) ; docs §2.5
    short blending;           // OfChannelManager::AovBlendingMode
    short filtering;          // OfChannelManager::AovFilteringMode
    short visual_hint;        // OfChannelManager::AovVisualHintMode
    const char *lux_type;     // film.outputs.N.type
    int lux_id;               // film.outputs.N.id, voir plus haut
    const char *description;
};

// Modes (of_channel_manager.h) : blending 0 BLEND, 1 FIRST ; filtering 0
// USE_FILTER, 2 FIRST ; hint 0 COLOR, 2 BLACK_AND_WHITE, 3 B&W NORMALIZED,
// 6 NORMAL.
static const LuxAovDesc LUX_AOVS[] = {
    // groupes d'usine (sens identique)
    {"depth",               true,  "",                  4, 1, 0, 3, "DEPTH",                -1, "Profondeur"},
    {"albedo",              true,  "",                  2, 1, 0, 0, "ALBEDO",               -1, "Albedo"},
    {"world_normal",        true,  "",                  4, 1, 0, 6, "SHADING_NORMAL",       -1, "Normale d'ombrage, monde"},
    {"pbr_emission",        true,  "",                  2, 0, 0, 0, "EMISSION",             -1, "Emission"},
    // groupes LuxCore
    {"lux_position",        false, "x,y,z",             4, 1, 0, 1, "POSITION",             -1, "LuxCore : position monde"},
    {"lux_geometry_normal", false, "x,y,z",             4, 1, 0, 6, "GEOMETRY_NORMAL",      -1, "LuxCore : normale geometrique, monde"},
    {"lux_direct_diffuse",  false, "red,green,blue",    2, 0, 0, 0, "DIRECT_DIFFUSE",       -1, "LuxCore : diffus direct"},
    {"lux_indirect_diffuse",false, "red,green,blue",    2, 0, 0, 0, "INDIRECT_DIFFUSE",     -1, "LuxCore : diffus indirect"},
    {"lux_direct_glossy",   false, "red,green,blue",    2, 0, 0, 0, "DIRECT_GLOSSY",        -1, "LuxCore : brillant direct"},
    {"lux_indirect_glossy", false, "red,green,blue",    2, 0, 0, 0, "INDIRECT_GLOSSY",      -1, "LuxCore : brillant indirect"},
    {"lux_indirect_specular",false,"red,green,blue",    2, 0, 0, 0, "INDIRECT_SPECULAR",    -1, "LuxCore : speculaire indirect"},
    {"lux_caustic",         false, "red,green,blue",    2, 0, 0, 0, "CAUSTIC",              -1, "LuxCore : caustiques (PhotonGI)"},
    {"lux_irradiance",      false, "red,green,blue",    2, 0, 0, 0, "IRRADIANCE",           -1, "LuxCore : irradiance"},
    {"lux_direct_shadow",   false, "value",             2, 0, 0, 2, "DIRECT_SHADOW_MASK",   -1, "LuxCore : masque d'ombre directe"},
    {"lux_indirect_shadow", false, "value",             2, 0, 0, 2, "INDIRECT_SHADOW_MASK", -1, "LuxCore : masque d'ombre indirecte"},
    {"lux_object_id",       false, "value",             4, 1, 2, 3, "OBJECT_ID",            -1, "LuxCore : id d'objet"},
    {"lux_material_id",     false, "value",             4, 1, 2, 3, "MATERIAL_ID",          -1, "LuxCore : id de materiau"},
    {"lux_object_mask",     false, "value",             2, 0, 0, 2, "OBJECT_ID_MASK",       -2, "LuxCore : masque de l'objet object_mask_id"},
    {"lux_material_mask",   false, "value",             2, 0, 0, 2, "MATERIAL_ID_MASK",     -2, "LuxCore : masque du materiau material_mask_id"},
    {"lux_samplecount",     false, "value",             4, 1, 2, 3, "SAMPLECOUNT",          -1, "LuxCore : echantillons par pixel"},
    {"lux_light_group_0",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        0, "LuxCore : groupe de lumieres 0"},
    {"lux_light_group_1",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        1, "LuxCore : groupe de lumieres 1"},
    {"lux_light_group_2",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        2, "LuxCore : groupe de lumieres 2"},
    {"lux_light_group_3",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        3, "LuxCore : groupe de lumieres 3"},
    {"lux_light_group_4",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        4, "LuxCore : groupe de lumieres 4"},
    {"lux_light_group_5",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        5, "LuxCore : groupe de lumieres 5"},
    {"lux_light_group_6",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        6, "LuxCore : groupe de lumieres 6"},
    {"lux_light_group_7",   false, "red,green,blue",    2, 0, 0, 0, "RADIANCE_GROUP",        7, "LuxCore : groupe de lumieres 7"},
};
static const unsigned LUX_AOV_COUNT = sizeof(LUX_AOVS) / sizeof(LUX_AOVS[0]);

#endif
