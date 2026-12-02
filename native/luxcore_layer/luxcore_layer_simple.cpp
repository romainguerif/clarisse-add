// LayerLuxSimple -- la variante « Layer Scene » de LayerLux, gardee en
// assurance : si l'Image View ou la 3D View de Clarisse n'acceptent pas un
// module derive de ModuleLayer3d (docs/clarisse-render-aov.md §2.6, risque
// verifiable seulement en interface), on bascule sur cette classe en un clic.
//
// Meme code que LayerLux (lux_layer_impl.h) ; base ModuleLayerScene, AOV par
// cases (groupe `aov` du CID) et reglages LuxCore sur le layer lui-meme.

#include <module_layer_scene.h>

#include "lux_layer_impl.h"

#include <luxcore_layer_simple.cma>

class LayerLuxSimpleModule : public LayerLuxT<ModuleLayerScene> {
public:
    LayerLuxSimpleModule() : LayerLuxT<ModuleLayerScene>(false) {}
};

IX_BEGIN_DECLARE_MODULE_CALLBACKS(LayerLuxSimple, ModuleLayerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static const ImageCanvas *get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                        const GMathVec4f *region);
IX_END_DECLARE_MODULE_CALLBACKS(LayerLuxSimple)

// Appele par on_register_module (luxcore_layer.cpp) : une DLL, deux classes.
void register_layer_lux_simple(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(LayerLuxSimple);
    new_classes.add(new_class);

    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
    module_callbacks->cb_get_image = IX_MODULE_CLBK::get_image;
}

OfModule *
IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    LayerLuxSimpleModule *module = new LayerLuxSimpleModule();
    module->set_object(object);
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
    return lux_get_image<LayerLuxSimpleModule>(object, quality, region);
}
