// Sonde jetable, etude Render/AOV -- variante A : module derive de ModuleLayerScene.
#include <module_layer_scene.h>
#include "../etude_aov_common.inl"
#include <etude_aov_a.cma>

class EtudeAovAModule : public ModuleLayerScene {
public:
    EtudeState st;
protected:
    void module_constructor(OfObject& object) override
    {
        ModuleLayerScene::module_constructor(object);
        elog(std::string("module_constructor EtudeAovA (ModuleLayerScene) ") + object.get_full_name().get_data());
        register_group(object);
    }
};

IX_BEGIN_DECLARE_MODULE_CALLBACKS(EtudeAovA, ModuleLayerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static const ImageCanvas *get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                        const GMathVec4f *region);
IX_END_DECLARE_MODULE_CALLBACKS(EtudeAovA)

IX_BEGIN_EXTERN_C
DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(EtudeAovA);
    new_classes.add(new_class);
    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
    module_callbacks->cb_get_image = IX_MODULE_CLBK::get_image;
}
IX_END_EXTERN_C

OfModule *IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    EtudeAovAModule *m = new EtudeAovAModule();
    m->set_object(object);
    return m;
}

bool IX_MODULE_CLBK::destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl)
{
    delete impl;
    return true;
}

const ImageCanvas *IX_MODULE_CLBK::get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                             const GMathVec4f *region)
{
    EtudeAovAModule *m = (EtudeAovAModule *)object.get_module();
    if (!m) return &ImageCanvas::get_no_image();

    return etude_get_image(m->st, *m, object, quality);
}
