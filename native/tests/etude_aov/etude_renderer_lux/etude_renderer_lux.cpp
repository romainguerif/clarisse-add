// Sonde jetable, etude Render/AOV : un renderer qui annonce des AOV.
// ModuleLayer3d::build_available_aov_list lit l'attribut `renderer` du layer,
// verifie que son module est un ModuleRendererRaytracer et appelle
// cb_get_aovs (desassemblage ix_module.dll 0x18010E9B5-0x18010EA62).
#include <module_renderer_raytracer.h>
#include <module_layer.h>
#include "../etude_aov_common.inl"
#include <etude_renderer_lux.cma>

IX_BEGIN_DECLARE_MODULE_CALLBACKS(EtudeRendererLux, ModuleRendererRaytracerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static void get_aovs(OfObject& object, CoreVector<short>& aov_list);
IX_END_DECLARE_MODULE_CALLBACKS(EtudeRendererLux)

IX_BEGIN_EXTERN_C
DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(EtudeRendererLux);
    new_classes.add(new_class);
    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
    module_callbacks->cb_get_aovs = IX_MODULE_CLBK::get_aovs;
}
IX_END_EXTERN_C

OfModule *IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    ModuleRendererRaytracer *m = new ModuleRendererRaytracer();
    m->set_object(object);
    register_group(object);
    return m;
}

bool IX_MODULE_CLBK::destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl)
{
    delete impl;
    return true;
}

void IX_MODULE_CLBK::get_aovs(OfObject& object, CoreVector<short>& aov_list)
{
    OfChannelManager& cm = object.get_channel_manager();
    const char *names[] = {"lux_caustic", "lux_half", "depth", "albedo"};
    std::string s;
    for (const char *n : names) {
        short i = cm.get_layer_index(n);
        if (i >= 0) { aov_list.add(i); s += std::string(" ") + n + "=" + std::to_string(i); }
    }
    elog(std::string("renderer cb_get_aovs ->") + s);
}
