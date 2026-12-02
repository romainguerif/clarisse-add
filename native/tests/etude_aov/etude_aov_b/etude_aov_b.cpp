// Sonde jetable, etude Render/AOV -- variante B : module derive de ModuleLayer3d.
#include <module_layer_3d.h>
#include "../etude_aov_common.inl"
#include <etude_aov_b.cma>

std::string etude_sizes();
class EtudeAovBModule : public ModuleLayer3d {
public:
    EtudeState st;
protected:
    void module_constructor(OfObject& object) override
    {
        ModuleLayer3d::module_constructor(object);
        elog(std::string("module_constructor EtudeAovB (ModuleLayer3d) ") + object.get_full_name().get_data());
        register_group(object);
        elog(etude_sizes());
    }
};

IX_BEGIN_DECLARE_MODULE_CALLBACKS(EtudeAovB, ModuleLayerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static const ImageCanvas *get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                        const GMathVec4f *region);
IX_END_DECLARE_MODULE_CALLBACKS(EtudeAovB)

IX_BEGIN_EXTERN_C
DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(EtudeAovB);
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
    EtudeAovBModule *m = new EtudeAovBModule();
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
    EtudeAovBModule *m = (EtudeAovBModule *)object.get_module();
    if (!m) return &ImageCanvas::get_no_image();
    elog(std::string("  ModuleLayer3d : export_aovs=") + std::to_string(m->get_export_aovs()) + " canaux AOV choisis=" + std::to_string(m->get_selected_aovs_channels().get_count()));
    return etude_get_image(m->st, *m, object, quality);
}
