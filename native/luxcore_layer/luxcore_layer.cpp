// LayerLux -- le client Clarisse du pont LuxCore, en « Layer 3D ».
//
// Module derive de ModuleLayer3d (docs/clarisse-render-aov.md §2.6) : Clarisse
// le traite comme un Layer 3D, donc l'AOV Editor natif s'ouvre dessus et liste
// les AOV LuxCore annonces par son renderer RendererLux (cb_get_aovs,
// native/luxcore_renderer). Le layer lit lui-meme selected_aov_list /
// enabled_aov_list, demande ces sorties au serveur et les ecrit en canaux du
// canvas (EXR multicanal). Les reglages LuxCore vivent sur le RendererLux.
//
// La variante d'avant, LayerLuxSimple (ModuleLayerScene, AOV par cases), est
// dans luxcore_layer_simple.cpp : meme code (lux_layer_impl.h), autre base.
//
// Contrat : docs/contrat-pont-luxcore.md v3. Documentation :
// docs/luxcore-layer.md.

#include <module_layer_3d.h>

#include "lux_layer_impl.h"

#include <luxcore_layer.cma>

class LayerLuxModule : public LayerLuxT<ModuleLayer3d> {
public:
    LayerLuxModule() : LayerLuxT<ModuleLayer3d>(true) {}
};

IX_BEGIN_DECLARE_MODULE_CALLBACKS(LayerLux, ModuleLayerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static const ImageCanvas *get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                        const GMathVec4f *region);
IX_END_DECLARE_MODULE_CALLBACKS(LayerLux)

// luxcore_layer_simple.cpp
void register_layer_lux_simple(OfApp& app, CoreVector<OfClass *>& new_classes);

IX_BEGIN_EXTERN_C

DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(LayerLux);
    new_classes.add(new_class);

    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
    module_callbacks->cb_get_image = IX_MODULE_CLBK::get_image;   // module_layer.h:44-45

    register_layer_lux_simple(app, new_classes);
}

IX_END_EXTERN_C

OfModule *
IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    LayerLuxModule *module = new LayerLuxModule();
    module->set_object(object);   // sans ca, plantage (docs/sdk-clarisse.md §3)
    return module;
}

bool
IX_MODULE_CLBK::destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl)
{
    delete impl;
    return true;
}

const ImageCanvas *
IX_MODULE_CLBK::get_image(OfObject& object, const ModuleImageQuality::Level& quality, const GMathVec4f *region)
{
    return lux_get_image<LayerLuxModule>(object, quality, region);
}
