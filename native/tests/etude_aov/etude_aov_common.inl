// Sonde jetable de l'etude Render/AOV (docs/clarisse-render-aov.md).
// Incluse par etude_aov_a.cpp (module ModuleLayerScene) et etude_aov_b.cpp
// (module ModuleLayer3d). Pas de code de production.
//
// Questions :
//  1. Que demande le rendu batch a un layer custom (qualite, nombre d'appels,
//     frame d'evaluation) ? Un get_image bloquant est-il attendu ?
//  2. Des canaux ajoutes au canvas rendu par cb_get_image sont-ils ecrits dans
//     l'EXR du batch (layer et image) ? Faut-il qu'ils soient declares au
//     gestionnaire de canaux ?
//  3. (B) Un module derive de ModuleLayer3d sous une classe LayerScene :
//     tient-il, et ses AOV choisis (selected_aov_list) arrivent-ils dans l'EXR ?

#include <dso_export.h>
#include <of_app.h>
#include <of_object.h>
#include <of_attr.h>
#include <of_channel_manager.h>
#include <app_base.h>
#include <module_image.h>
#include <image_canvas.h>
#include <image_map.h>
#include <image_map_channel.h>

#include <chrono>
#include <stdio.h>
#include <stdlib.h>
#include <string>
#include <thread>
#include <vector>

static void elog(const std::string& text)
{
    const char *dir = getenv("ETUDE_OUT");
    std::string path = std::string(dir ? dir : ".") + "\\etude_aov_cpp.log";
    FILE *f = fopen(path.c_str(), "a");
    if (!f) return;
    using namespace std::chrono;
    long long ms = duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
    fprintf(f, "%lld %s\n", ms, text.c_str());
    fclose(f);
}

// Groupe d'AOV propre a la sonde, declare au gestionnaire de canaux.
static const char *LUX_GROUP = "lux_caustic";

static void register_group(OfObject& object)
{
    OfChannelManager& cm = object.get_channel_manager();          // of_item.h:356
    if (!cm.layer_exists(LUX_GROUP)) {
        CoreVector<CoreString> names;
        names.add("red"); names.add("green"); names.add("blue");
        short id = cm.add_layer(LUX_GROUP, names, OfChannelManager::AOVBLENDINGMODE_BLEND);   // of_channel_manager.h
        elog(std::string("add_layer lux_caustic -> ") + std::to_string(id));
        CoreVector<CoreString> one; one.add("value");
        short id2 = cm.add_layer("lux_half", one, OfChannelManager::AOVBLENDINGMODE_BLEND, OfChannelManager::AOVFILTERINGMODE_USE_FILTER, OfChannelManager::AOVVISUALHINTMODE_COLOR, "", 0, 2, 2);
        elog(std::string("add_layer lux_half (16 bits) -> ") + std::to_string(id2));
    }
    CoreVector<CoreString> got;
    cm.get_channel_names(CoreString(LUX_GROUP), got);
    std::string s;
    for (unsigned i = 0; i < got.get_count(); ++i) s += std::string(" '") + got[i].get_data() + "'";
    elog(std::string("canaux de lux_caustic :") + s + " ; groupes=" + std::to_string(cm.get_layer_count()));
}

static void fill(ImageMap *map, const char *name, float value, const GMathVec4i& win)
{
    ImageMapChannel *ch = map->get_channel_by_name(name);
    if (!ch) ch = map->add_channel(name, ImagePixel::BIT_DEPTH_32, ImagePixel::BIT_TYPE_FLOAT);   // image_map.h:64
    if (!ch) { elog(std::string("add_channel echec ") + name); return; }
    std::vector<float> buf((size_t)win[2] * win[3], value);
    ch->fill_tiles(buf.data(), win);                                   // image_map_channel.h:117
}

struct EtudeState {
    ImageCanvas *canvas[ModuleImageQuality::QUALITY_COUNT] = {};
    int calls = 0;
};

static const ImageCanvas *etude_get_image(EtudeState& st, ModuleLayer& layer, OfObject& object,
                                          const ModuleImageQuality::Level& quality)
{
    const int w = (int)layer.get_width(), h = (int)layer.get_height();
    AppBase& app = object.get_application();
    st.calls++;
    elog(std::string("get_image #") + std::to_string(st.calls) + " qualite=" + std::to_string((int)quality)
         + " " + std::to_string(w) + "x" + std::to_string(h)
         + " frame_eval=" + std::to_string(app.get_evaluation_frame())   // app_base.h:204
         + " layer=" + object.get_full_name().get_data());
    if (w <= 0 || h <= 0) return &ImageCanvas::get_no_image();

    // Bloquant : simule l'attente d'un rendu final (1,5 s) en qualite pleine.
    if (quality == ModuleImageQuality::QUALITY_FULL) {
        std::this_thread::sleep_for(std::chrono::milliseconds(1500));
        elog("  attente 1,5 s finie");
    }

    ImageCanvas *& c = st.canvas[quality];
    if (!c || (int)c->get_width() != w || (int)c->get_height() != h) {
        delete c;
        c = new ImageCanvas((unsigned)w, (unsigned)h, 4u);
        if (!c->get_image()) { const GMathVec4i full(0, 0, w, h); c->create_image(&full); }
    }
    ImageMap *map = c->get_image();
    const GMathVec4i win = c->get_visible_window();
    std::vector<float> rgba((size_t)win[2] * win[3] * 4);
    const size_t n = (size_t)win[2] * win[3];
    for (size_t i = 0; i < n; ++i) { rgba[i] = 0.25f; rgba[n + i] = 0.5f; rgba[2 * n + i] = 0.75f; rgba[3 * n + i] = 1.0f; }
    map->fill_from_buffer_rgba(win, rgba.data());                       // image_map.h:256 (plans R,G,B,A)

    fill(map, "depth.z", 3.0f, win);              // groupe d'usine 'depth'
    fill(map, "lux_caustic.red", 0.1f, win);      // groupe declare par la sonde
    fill(map, "lux_caustic.green", 0.2f, win);
    fill(map, "lux_caustic.blue", 0.3f, win);
    fill(map, "luxfree.value", 7.0f, win);        // canal jamais declare
    fill(map, "lux_half.value", 0.1f, win);       // groupe declare en 16 bits, canal cree en 32 bits

    std::string s;
    for (unsigned i = 0; i < map->get_channel_count(); ++i) s += std::string(" ") + map->get_channels()[i]->get_name().get_data();
    elog(std::string("  canvas rendu :") + s);
    return c;
}
