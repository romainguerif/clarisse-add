// Sonde jetable : taille et offsets de ModuleLayer3d selon l'en-tete reconstruit,
// a comparer au code machine (get_available_aovs lit +0x229 et +0x240).
#define _ALLOW_KEYWORD_MACROS
#include <string>
#include <cstddef>
#define private public
#define protected public
#include <module_layer_3d.h>
#include <module_renderer_raytracer.h>
#include <cstddef>
#include <string>
std::string etude_sizes()
{
    return "sizeof(ModuleLayer3d)=" + std::to_string(sizeof(ModuleLayer3d))
         + " sizeof(ModuleRendererRaytracer)=" + std::to_string(sizeof(ModuleRendererRaytracer))
         + " off(m_aov_list_available_dirty)=" + std::to_string(offsetof(ModuleLayer3d, m_aov_list_available_dirty))
         + " off(m_aovs_available_groups)=" + std::to_string(offsetof(ModuleLayer3d, m_aovs_available_groups))
         + " off(m_need_add_aovs_from_shading)=" + std::to_string(offsetof(ModuleLayer3d, m_need_add_aovs_from_shading))
         + " off(m_cache)=" + std::to_string(offsetof(ModuleLayer3d, m_cache));
}
