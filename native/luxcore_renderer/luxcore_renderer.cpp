// RendererLux -- le renderer LuxCore cote Clarisse.
//
// Role : etre l'objet `renderer` d'un LayerLux (module ModuleLayer3d), pour que
//   1. l'AOV Editor natif liste les AOV LuxCore : ModuleLayer3d::
//      build_available_aov_list lit l'attribut `renderer` du layer, teste
//      is_kindof(ModuleRendererRaytracer) puis appelle cb_get_aovs
//      (desassemblage ix_module.dll 0x18010E9B5-0x18010EA62,
//      docs/clarisse-render-aov.md §2.6) ;
//   2. les reglages LuxCore (arret, caustiques, debruitage, serveur) vivent sur
//      le renderer, comme pour un Layer 3D.
// Il ne rend rien : LayerLux pilote le serveur LuxCore et ne fait jamais
// rasteriser ce renderer.
//
// Le module est un ModuleRendererRaytracer nu (constructeur exporte par
// ix_module.dll ; sizeof 112 = 0x70, la taille que renderer_raytracer.dll
// alloue pour le raytracer natif -- verifie, docs §2.6). La classe CID derive de
// RendererRaytracer : son module_constructor trouve ses attributs.
//
// Les groupes d'AOV `lux_*` sont declares au OfChannelManager a
// l'enregistrement du module (table luxcore_aov_table.h).

#include <dso_export.h>
#include <of_app.h>
#include <of_object.h>
#include <of_channel_manager.h>
#include <module_renderer_raytracer.h>
#include <core_log.h>

#include <luxcore_renderer.cma>
#include "luxcore_aov_table.h"

#include <string>

static void split_components(const char *list, CoreVector<CoreString>& out)
{
    std::string s(list), cur;
    for (char c : s) {
        if (c == ',') { if (!cur.empty()) out.add(cur.c_str()); cur.clear(); }
        else cur += c;
    }
    if (!cur.empty()) out.add(cur.c_str());
}

// Declare les groupes `lux_*` absents du registre. Idempotent.
static void register_lux_groups(OfChannelManager& cm)
{
    for (unsigned i = 0; i < LUX_AOV_COUNT; ++i) {
        const LuxAovDesc& d = LUX_AOVS[i];
        if (d.factory || cm.layer_exists(d.group)) continue;
        CoreVector<CoreString> comps;
        split_components(d.components, comps);
        cm.add_layer(d.group, comps,
                     (OfChannelManager::AovBlendingMode)d.blending,
                     (OfChannelManager::AovFilteringMode)d.filtering,
                     (OfChannelManager::AovVisualHintMode)d.visual_hint,
                     d.description, 0, d.bit_depth, 2 /* BIT_TYPE_FLOAT */);
    }
}

IX_BEGIN_DECLARE_MODULE_CALLBACKS(RendererLux, ModuleRendererRaytracerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static void get_aovs(OfObject& object, CoreVector<short>& aov_list);
IX_END_DECLARE_MODULE_CALLBACKS(RendererLux)

IX_BEGIN_EXTERN_C

DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(RendererLux);
    new_classes.add(new_class);

    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
    module_callbacks->cb_get_aovs = IX_MODULE_CLBK::get_aovs;   // module_renderer_raytracer.h:99-106

    register_lux_groups(app.get_channel_manager());              // of_app.h:90
}

IX_END_EXTERN_C

OfModule *
IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    ModuleRendererRaytracer *module = new ModuleRendererRaytracer();
    module->set_object(object);   // sans ca, plantage (docs/sdk-clarisse.md §3)
    return module;
}

bool
IX_MODULE_CLBK::destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl)
{
    delete impl;
    return true;
}

// Liste des AOV « disponibles » : indices des groupes de la table dans le
// registre. Un groupe absent (supprime par l'utilisateur) est redeclare.
void
IX_MODULE_CLBK::get_aovs(OfObject& object, CoreVector<short>& aov_list)
{
    OfChannelManager& cm = object.get_channel_manager();   // of_item.h:356
    register_lux_groups(cm);
    for (unsigned i = 0; i < LUX_AOV_COUNT; ++i) {
        const short index = cm.get_layer_index(LUX_AOVS[i].group);
        if (index >= 0) aov_list.add(index);
    }
}
