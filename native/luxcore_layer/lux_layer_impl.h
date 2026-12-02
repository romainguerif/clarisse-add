// lux_layer_impl.h -- le module des layers LuxCore, commun aux deux classes :
//
//   LayerLux        module derive de ModuleLayer3d, renderer RendererLux :
//                   AOV choisis dans l'AOV Editor natif (selected_aov_list),
//                   reglages LuxCore portes par le renderer.
//                   docs/clarisse-render-aov.md §2.6 et §2.8.
//   LayerLuxSimple  la variante d'avant (ModuleLayerScene), AOV par cases et
//                   reglages sur le layer : l'assurance si l'Image View ou la
//                   3D View n'acceptent pas un « faux » Layer 3D.
//
// Le reste est identique (contrat docs/contrat-pont-luxcore.md v3) :
//   - VOIE 1 : cb_get_image rend tout de suite la derniere image de la
//     memoire partagee ; un minuteur de l'application (fil principal) resalit
//     le layer quand le serveur a publie plus recent. Jamais d'update_region.
//   - un export complet au premier rendu, puis le MINIMUM a chaque changement
//     (comparaison a l'etat precedent, objet par objet).
//   - rendu final BLOQUANT en batch et en mode Final.
//
// Template sur la classe de base : les appels a la base passent par this->.

#ifndef LUX_LAYER_IMPL_H
#define LUX_LAYER_IMPL_H

#include <dso_export.h>
#include <of_app.h>
#include <of_object_factory.h>
#include <of_time.h>
#include <of_channel_manager.h>
#include <app_base.h>
#include <module_layer_scene.h>
#include <module_image.h>
#include <module_group.h>
#include <module_scene_item.h>
#include <module_scene_object_tree.h>
#include <image_canvas.h>
#include <image_handle.h>
#include <image_map.h>
#include <image_map_channel.h>

#include "lux_scene.h"
#include "lux_font.h"
#include "../luxcore_renderer/luxcore_aov_table.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <deque>
#include <thread>

// AppBase::get_type vit dans ix_app_base.dll, que build.py ne lie pas : on va
// chercher le symbole exporte, comme la sonde (layer_probe.cpp:314-330).
extern "C" __declspec(dllimport) void *__stdcall GetModuleHandleA(const char *name);
extern "C" __declspec(dllimport) void *__stdcall GetProcAddress(void *module, const char *name);
typedef const AppBase::Type& (*LuxAppTypeFn)(const AppBase *);

static int lux_app_type(const AppBase& app)
{
    static LuxAppTypeFn fn = 0;
    static bool looked = false;
    if (!looked) {
        looked = true;
        void *dll = GetModuleHandleA("ix_app_base.dll");
        if (dll) fn = (LuxAppTypeFn)GetProcAddress(dll, "?get_type@AppBase@@QEBAAEBW4Type@1@XZ");
    }
    return fn ? (int)fn(&app) : -1;
}

static const unsigned LUX_TIMER_MS = 50;
// Ordre des lignes : ligne 0 de la memoire partagee = haut de l'image = ligne 0
// d'un ImageMap (mesure, docs/luxcore-layer.md §3). Aucun retournement.
static const bool LUX_FLIP_ROWS = false;
// Valeur historique de `server_python` (CID d'avant l'installeur) : vide ou
// egale a celle-ci -> l'interpreteur vient de clarisse_add_luxcore.json.
static const char *LUX_LEGACY_PYTHON = "C:\\Users\\Anon\\AppData\\Local\\Programs\\Python\\Python313\\python.exe";

// ---------------------------------------------------------------------------
// Reglage de l'installation (contract-changes, entree serveur « installation »)
//   %APPDATA%\Isotropix\Clarisse\clarisse_add_luxcore.json
// CLARISSE_LUX_CONFIG le remplace (prise des bancs).
// ---------------------------------------------------------------------------

static std::string lux_config_path()
{
    const char *over = getenv("CLARISSE_LUX_CONFIG");
    if (over && *over) return over;
    return appdata_file("clarisse_add_luxcore.json");
}

static std::string lux_config_value(const char *key)
{
    const std::string path = lux_config_path();
    if (path.empty()) return std::string();
    FILE *f = fopen(path.c_str(), "rb");
    if (!f) return std::string();
    std::string text;
    char buf[4096];
    size_t n;
    while ((n = fread(buf, 1, sizeof(buf), f)) > 0 && text.size() < (1u << 20)) text.append(buf, n);
    fclose(f);
    if (text.size() >= 3 && (unsigned char)text[0] == 0xEF && (unsigned char)text[1] == 0xBB && (unsigned char)text[2] == 0xBF)
        text.erase(0, 3);   // BOM UTF-8
    bool found = false;
    const std::string v = json_get(text, key, &found);
    return found ? v : std::string();
}

static bool lux_file_exists(const std::string& p)
{
    if (p.empty()) return false;
    FILE *f = fopen(p.c_str(), "rb");
    if (!f) return false;
    fclose(f);
    return true;
}

// ---------------------------------------------------------------------------
// Reglages du rendu : sur le RendererLux (LayerLux) ou sur le layer
// (LayerLuxSimple). Le motion blur vient du renderer du layer s'il y en a un.
// ---------------------------------------------------------------------------

struct LuxSettings {
    long halt_spp = 256;
    double halt_time = 0.0;
    bool caustics = false;
    double caustics_idle = 1.0;
    bool denoise = true;
    std::string python_attr;
    long object_mask_id = 0, material_mask_id = 0;
    bool aov_interactive = false;
    // motion blur (RendererRaytracer : motion_blur_*)
    bool mb = false;
    long mb_samples = 3, mb_dir = 0;
    double mb_length = 0.5, mb_begin = 0.0, mb_end = 1.0;
    std::string mb_source;
    std::string source;     // d'ou viennent les reglages
    std::string warning;    // renderer absent ou d'un autre type
    std::string sig() const {
        std::ostringstream s;
        s << halt_spp << "|" << halt_time << "|" << caustics << "|" << caustics_idle << "|" << denoise << "|"
          << python_attr << "|" << object_mask_id << "|" << material_mask_id << "|" << aov_interactive << "|"
          << mb << "|" << mb_samples << "|" << mb_dir << "|" << mb_length << "|" << mb_begin << "|" << mb_end;
        return s.str();
    }
};

// Une sortie LuxCore demandee (table luxcore_aov_table.h).
struct AovReq {
    std::string group;      // groupe Clarisse (selected_aov_list)
    std::string type;       // film.outputs.N.type
    int id = -1;            // id (RADIANCE_GROUP, masques)
    unsigned channels = 0;  // canaux publies par le serveur
    std::string label() const { return id < 0 ? type : type + "_" + std::to_string(id); }
};

// Canaux de chaque sortie, comme AOV_CHANNELS de lux_server.py.
static unsigned lux_output_channels(const std::string& t)
{
    if (t == "DEPTH" || t == "OBJECT_ID" || t == "MATERIAL_ID" || t == "OBJECT_ID_MASK" || t == "MATERIAL_ID_MASK"
        || t == "DIRECT_SHADOW_MASK" || t == "INDIRECT_SHADOW_MASK" || t == "ALPHA") return 1;
    if (t == "UV") return 2;
    if (t == "RGBA") return 4;
    if (t == "SAMPLECOUNT") return 0;   // pas publie par lux_server.py (contract-changes)
    return 3;
}

static std::string aov_list_sig(const std::vector<AovReq>& v)
{
    std::string s;
    for (const AovReq& a : v) s += a.group + "=" + a.label() + ";";
    return s;
}

// Intervalle de l'obturateur (secondes, temps Clarisse) et nombre de cles.
struct MotionCfg {
    bool on = false;
    double t_open = 0.0, t_close = 0.0;
    int samples = 2;
};

// ---------------------------------------------------------------------------
// Le module
// ---------------------------------------------------------------------------

template <class Base>
class LayerLuxT : public Base {
public:
    explicit LayerLuxT(bool aov_editor) : Base(), m_aov_editor(aov_editor) {}

    ~LayerLuxT() override {
        // Revue L-10 (hypothese : Clarisse detruit-elle un layer pendant son
        // evaluation ?) : on fait sortir wait_final et on attend, borne, la
        // fin d'un get_image en cours avant de liberer quoi que ce soit.
        m_destroying = true;
        for (int i = 0; i < 600 && m_busy.load() > 0; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(50));
        if (m_busy.load() > 0) LWARN(m_name << " : layer detruit alors qu'une evaluation tourne encore (30 s d'attente)");
        if (m_timer_on && this->get_object()) {
            this->get_object()->get_application().remove_timer(&LayerLuxT::on_timer, this);
        }
        if (m_link.server_started()) LLOG(m_name << " : layer detruit, arret du serveur (pid " << m_link.process_id() << ")");
        m_link.stop_server();
        for (int q = 0; q < ModuleImageQuality::QUALITY_COUNT; ++q) { delete m_canvases[q]; delete m_retired[q]; }
    }

    OfObject *obj() const { return this->get_object(); }

    // --- etat partage --------------------------------------------------------
    const bool m_aov_editor;              // LayerLux (true) ou LayerLuxSimple
    std::atomic<int> m_busy{0};           // get_image en cours (revue L-10)
    std::atomic<bool> m_destroying{false};
    // Rendu final : demande envoyee par le dernier update_server, et en-tete du
    // dernier final mene a bien (etude mega-scenes n. 1 : ne pas relancer un
    // final identique quand rien n'a change).
    bool m_final_requested = false;
    std::string m_final_done_sig;
    // Erreur du serveur apres la derniere demande de rendu (mega-scenes n. 4).
    unsigned long long m_errors_at_render = 0, m_frame_at_render = 0;
    LuxLink m_link;
    std::string m_name;
    std::mutex m_sync_mutex;
    bool m_started = false;
    bool m_start_failed = false;
    static const int MAX_RESTARTS = 3;
    std::deque<std::chrono::steady_clock::time_point> m_deaths;
    unsigned m_restarts = 0;
    std::atomic<bool> m_reset_failures{false};   // un reglage a change : reautoriser le lancement
    std::mutex m_reason_mutex;
    std::string m_fail_reason;
    void set_reason(const std::string& r) { std::lock_guard<std::mutex> l(m_reason_mutex); m_fail_reason = r; }
    std::string reason() { std::lock_guard<std::mutex> l(m_reason_mutex); return m_fail_reason; }
    std::string m_started_python;
    bool m_exported = false;

    // Objets envoyes : un enregistrement par objet Clarisse, qui peut faire
    // plusieurs `mesh` (un par shading group, contrat v2.3).
    struct ObjRec {
        Matrix16 matrix;
        std::string motion;
        uint64_t geo_sig = 0;
        uint64_t state_sig = 0;
        std::vector<std::string> parts;
    };
    std::map<std::string, ObjRec> m_objs;
    std::map<std::string, int> m_object_ids;        // objet -> id LuxCore (AOV OBJECT_ID)
    int object_id(const std::string& id) {
        auto it = m_object_ids.find(id);
        if (it != m_object_ids.end()) return it->second;
        const int n = (int)m_object_ids.size() + 1;
        m_object_ids[id] = n;
        LLOG(m_name << " : id d'objet LuxCore " << n << " = " << id << " (AOV lux_object_id / lux_object_mask)");
        return n;
    }
    std::map<std::string, int> m_light_groups;      // lumiere -> groupe de radiance (1, 2, ...)
    int light_group(const std::string& id) {
        auto it = m_light_groups.find(id);
        if (it != m_light_groups.end()) return it->second;
        // Revue L-19 : groupe de radiance LuxCore g >= 1 (contrat) <-> AOV
        // lux_light_group_<g-1> de la table (0..7) : la 1re lumiere tombe dans
        // lux_light_group_0. Au-dela de 8 lumieres : pas d'AOV, on le dit.
        const int g = (int)m_light_groups.size() + 1;
        m_light_groups[id] = g;
        if (g <= 8) LLOG(m_name << " : lumiere " << id << " -> AOV lux_light_group_" << (g - 1) << " (groupe de radiance " << g << ")");
        else LWARN(m_name << " : lumiere " << id << " : 9e lumiere ou plus, pas d'AOV lux_light_group (table de 8), "
                          "elle reste dans le beauty");
        return g;
    }
    std::map<std::string, uint64_t> m_shape_sig;   // shape:<prototype> -> empreinte
    std::map<std::string, uint64_t> m_set_sig;     // <arbre>|<prototype> -> empreinte
    std::map<std::string, std::string> m_light_sig;
    std::map<std::string, std::string> m_tex_sig, m_mat_sig;   // id -> en-tete envoye
    std::string m_camera_sig;
    std::string m_render_sig;
    std::map<std::string, bool> m_warned;

    // Sorties (AOV) : celles du dernier `render` envoye, et celles que le
    // get_image courant doit ecrire dans le canvas.
    std::vector<AovReq> m_server_aovs;
    std::mutex m_aov_mutex;
    std::vector<AovReq> m_canvas_aovs;

    std::atomic<int> m_pending_dirt{0};   // __geometries__ (+ mattes, materiaux du layer)
    std::atomic<int> m_light_dirt{0};     // __lights__
    std::atomic<int> m_camera_dirt{0};    // active_camera
    bool any_dirt() const { return m_pending_dirt.load() || m_light_dirt.load() || m_camera_dirt.load(); }
    std::atomic<bool> m_settings_dirty{true};
    std::atomic<bool> m_armed{false};
    std::atomic<bool> m_no_camera{false};
    std::atomic<bool> m_final_mode{false};

    std::mutex m_canvas_mutex;
    ImageCanvas *m_canvases[ModuleImageQuality::QUALITY_COUNT] = {};
    ImageCanvas *m_retired[ModuleImageQuality::QUALITY_COUNT] = {};
    std::string m_canvas_channels[ModuleImageQuality::QUALITY_COUNT];

    // Minuteur (fil principal seulement).
    bool m_timer_on = false;
    bool m_self_change = false;
    unsigned long long m_shown_frame = 0;
    unsigned m_ticks = 0, m_redirties = 0;
    std::string m_shown_state;
    std::string m_settings_seen;
    std::chrono::steady_clock::time_point m_state_time, m_nudge_time, m_poll_time;

    // --- compteurs pour le banc ---------------------------------------------
    unsigned m_sent_shape = 0, m_sent_instances = 0, m_sent_material = 0, m_sent_texture = 0;
    unsigned m_sent_mesh = 0, m_sent_xform = 0, m_sent_delete = 0, m_sent_light = 0, m_sent_camera = 0;

    void send(const std::string& header, std::vector<char> payload, const std::string& what) {
        const size_t bytes = payload.size();
        m_link.send(header, std::move(payload));
        if (attr_b(obj(), "log_messages", false)) {
            LLOG(m_name << " : -> " << what << " (" << header.size() << " + " << bytes << " octets)");
        }
    }

    void warn_once(const std::string& key, const std::string& text) {
        if (m_warned[key]) return;
        m_warned[key] = true;
        LWARN(m_name << " : " << text);
    }

    // ------------------------------------------------------------------------
    // Reglages
    // ------------------------------------------------------------------------
    OfObject *renderer_object() const { return attr_o(obj(), "renderer"); }

    LuxSettings read_settings() const {
        LuxSettings s;
        OfObject *layer = obj();
        OfObject *rend = renderer_object();
        if (m_aov_editor) {
            if (rend && rend->is_kindof("RendererLux")) {
                s.source = "renderer " + full_name(rend);
                s.halt_spp = attr_l(rend, "halt_spp", 256);
                s.halt_time = attr_d(rend, "halt_time", 0.0);
                s.caustics = attr_b(rend, "caustics", false);
                s.caustics_idle = attr_d(rend, "caustics_idle_s", 1.0);
                s.denoise = attr_b(rend, "denoise", true);
                s.python_attr = attr_s(rend, "server_python");
                s.object_mask_id = attr_l(rend, "object_mask_id", 0);
                s.material_mask_id = attr_l(rend, "material_mask_id", 0);
            } else {
                s.source = "valeurs par defaut";
                s.warning = rend ? "le renderer " + full_name(rend) + " (" + class_name(rend)
                                   + ") n'est pas un RendererLux : reglages LuxCore par defaut, aucun AOV LuxCore dans l'AOV Editor"
                                 : "aucun renderer : assigner un RendererLux a l'attribut Renderer du layer "
                                   "(reglages LuxCore, AOV dans l'AOV Editor) ; valeurs par defaut en attendant";
            }
        } else {
            s.source = "layer";
            s.halt_spp = attr_l(layer, "halt_spp", 256);
            s.halt_time = attr_d(layer, "halt_time", 0.0);
            s.caustics = attr_b(layer, "caustics", false);
            s.python_attr = attr_s(layer, "server_python");
            s.object_mask_id = attr_l(layer, "object_mask_id", 0);
            s.material_mask_id = attr_l(layer, "material_mask_id", 0);
        }
        s.aov_interactive = attr_b(layer, "aov_interactive", false);
        // Motion blur : reglages du renderer du layer (RendererLux ou
        // RendererRaytracer), comme un Layer 3D. Sans renderer : pas de flou.
        if (rend && rend->is_kindof("RendererRaytracer")) {
            const long mode = attr_l(rend, "motion_blur_mode", 0);
            s.mb = (mode == 2 || mode == 3);
            if (s.mb) {
                if (attr_l(rend, "motion_blur_settings", 0) == 1) {
                    s.mb_source = "renderer";
                    s.mb_samples = attr_l(rend, "motion_blur_sample_count", 3);
                    s.mb_dir = attr_l(rend, "motion_blur_direction", 0);
                    s.mb_length = attr_d(rend, "motion_blur_length", 0.5);
                    s.mb_begin = attr_d(rend, "motion_blur_shutter_begin", 0.0);
                    s.mb_end = attr_d(rend, "motion_blur_shutter_end", 1.0);
                } else {
                    // Preferences du projet (AppBase, app_base.h:280-282).
                    const AppBase& app = layer->get_application();
                    s.mb_source = "preferences du projet";
                    s.mb_samples = (long)app.get_motion_blur_sample_count();
                    s.mb_dir = app.get_motion_blur_direction();
                    s.mb_length = app.get_motion_blur_length();
                    // Garde-fou : valeurs hors de toute plage raisonnable (lecture
                    // d'un membre inline) -> defaut de Clarisse.
                    if (s.mb_samples < 1 || s.mb_samples > 1024 || s.mb_dir < -1 || s.mb_dir > 1
                        || !(s.mb_length >= 0.0 && s.mb_length <= 100.0)) {
                        s.mb_source = "defauts (preferences illisibles)";
                        s.mb_samples = 3; s.mb_dir = 0; s.mb_length = 0.5;
                    }
                }
            }
        }
        if (s.mb_samples < 2) s.mb_samples = 2;
        if (s.mb_samples > 16) s.mb_samples = 16;   // cles de mouvement LuxCore : 16 suffisent
        return s;
    }

    // AOV voulus par l'utilisateur : selected_aov_list/enabled_aov_list
    // (LayerLux, AOV Editor) ou cases aov_<groupe> (LayerLuxSimple).
    std::vector<AovReq> wanted_aovs(const LuxSettings& s, std::vector<std::string>* unknown = 0) const {
        std::vector<AovReq> out;
        OfObject *layer = obj();
        std::vector<std::string> groups;
        if (m_aov_editor) {
            const OfAttr *sel = attr_of(layer, "selected_aov_list");
            const OfAttr *en = attr_of(layer, "enabled_aov_list");
            const unsigned n = sel ? sel->get_value_count() : 0;
            for (unsigned i = 0; i < n; ++i) {
                const bool enabled = !en || i >= en->get_value_count() || en->get_bool(i);
                if (enabled) groups.push_back(str(sel->get_string(i)));
            }
        } else {
            for (unsigned i = 0; i < LUX_AOV_COUNT; ++i) {
                const std::string a = std::string("aov_") + LUX_AOVS[i].group;
                if (attr_b(layer, a.c_str(), false)) groups.push_back(LUX_AOVS[i].group);
            }
        }
        std::set<std::string> seen;
        for (const std::string& g : groups) {
            if (!seen.insert(g).second) continue;
            const LuxAovDesc *d = 0;
            for (unsigned i = 0; i < LUX_AOV_COUNT; ++i) if (g == LUX_AOVS[i].group) { d = &LUX_AOVS[i]; break; }
            if (!d) { if (unknown) unknown->push_back(g); continue; }
            AovReq r;
            r.group = d->group;
            r.type = d->lux_type;
            r.id = d->lux_id >= 0 ? d->lux_id
                 : d->lux_id == -2 ? (int)(r.type == "OBJECT_ID_MASK" ? s.object_mask_id : s.material_mask_id) : -1;
            if (r.type == "RADIANCE_GROUP") r.id = d->lux_id + 1;   // L-19 : lux_light_group_k = groupe k+1
            r.channels = lux_output_channels(r.type);
            if (r.channels == 0) { if (unknown) unknown->push_back(g + " (" + r.type + " non publie par le serveur)"); continue; }
            out.push_back(r);
        }
        return out;
    }

    // Signature de tout ce qui change le rendu sans passer par la salissure
    // du layer (attributs du renderer, liste d'AOV). Lue par le minuteur.
    std::string settings_signature() const {
        const LuxSettings s = read_settings();
        return s.sig() + "#" + aov_list_sig(wanted_aovs(s)) + "#" + attr_s(obj(), "server_python")
             + "#" + full_name(renderer_object()) + "#" + std::to_string(attr_l(obj(), "render_mode", 0));
    }

    // L'interpreteur (revue L-4 : une scene ne doit pas choisir l'executable
    // lance). Regle :
    //   - clarisse_add_luxcore.json (reglage de l'utilisateur, ecrit par
    //     l'installeur) fait foi ;
    //   - un `server_python` de scene different n'est accepte que s'il designe
    //     un python*.exe ET qu'il est liste dans le json (`allowed_python`, liste
    //     de chemins) ou que CLARISSE_LUX_ALLOW_SCENE_PYTHON=1 (bancs) ;
    //   - sinon il est REFUSE, avec un message clair, et l'interpreteur du json
    //     (a defaut, l'ancienne valeur par defaut, une constante du module) sert.
    static bool is_python_exe(const std::string& path) {
        const size_t cut = path.find_last_of("\\/");
        std::string base = path.substr(cut == std::string::npos ? 0 : cut + 1);
        for (char& c : base) c = (char)tolower((unsigned char)c);
        return base.compare(0, 6, "python") == 0 && base.size() >= 10 && base.compare(base.size() - 4, 4, ".exe") == 0;   // "python.exe" = 10
    }

    std::string resolve_python(const std::string& attr, std::string& from) const {
        const std::string cfg = lux_config_value("server_python");
        const std::string fallback = cfg.empty() ? std::string(LUX_LEGACY_PYTHON) : cfg;
        const std::string fallback_from = cfg.empty() ? std::string("valeur par defaut (clarisse_add_luxcore.json absent)") : lux_config_path();
        const bool attr_set = !attr.empty() && attr != LUX_LEGACY_PYTHON && attr != cfg;
        if (!attr_set) { from = fallback_from; return fallback; }
        const char *allow_env = getenv("CLARISSE_LUX_ALLOW_SCENE_PYTHON");
        const bool env_ok = allow_env && std::string(allow_env) == "1";
        bool listed = false;
        if (!cfg.empty()) {
            // `allowed_python` : liste JSON brute ; on y cherche le chemin echappe.
            const std::string list = lux_config_value("allowed_python");
            listed = !list.empty() && list.find(json_escape(attr)) != std::string::npos;
        }
        if (is_python_exe(attr) && (listed || env_ok)) {
            from = std::string("attribut server_python (") + (listed ? "liste allowed_python du json" : "CLARISSE_LUX_ALLOW_SCENE_PYTHON") + ")";
            return attr;
        }
        from = fallback_from + " ; server_python de la scene (" + attr + ") REFUSE : "
             + (is_python_exe(attr) ? "absent de allowed_python dans clarisse_add_luxcore.json"
                                    : "pas un python*.exe")
             + " (revue L-4 : une scene ne choisit pas l'executable lance)";
        return fallback;
    }

    // <depot>\luxcore\server\lux_server.py. CLARISSE_LUX_SERVER_SCRIPT (bancs)
    // d'abord, puis server_script de clarisse_add_luxcore.json s'il existe,
    // puis le depot deduit de la DLL (<depot>\native\build\luxcore_layer.dll).
    static std::string server_script() {
        const char *over = getenv("CLARISSE_LUX_SERVER_SCRIPT");
        if (over && *over) return over;
        const std::string cfg = lux_config_value("server_script");
        if (lux_file_exists(cfg)) return cfg;
        std::string p = LuxLink::module_path();
        for (int i = 0; i < 3; ++i) {
            const size_t cut = p.find_last_of("\\/");
            if (cut == std::string::npos) break;
            p.resize(cut);
        }
        return p + "\\luxcore\\server\\lux_server.py";
    }

    // ------------------------------------------------------------------------
    // Minuteur : fil principal, libre de toucher au graphe d'objets. add_timer
    // est A UN COUP, d'ou repeat_timer dans le callback.
    // ------------------------------------------------------------------------
    static void on_timer(void *data) {
        LayerLuxT *self = (LayerLuxT *)data;
        ++self->m_ticks;
        self->obj()->get_application().repeat_timer(LUX_TIMER_MS, &LayerLuxT::on_timer, self);

        for (const std::string& line : self->m_link.drain_messages()) LLOG(self->m_name << " : " << line);

        const auto now0 = std::chrono::steady_clock::now();
        // Reglages lus ailleurs que sur le layer (renderer, liste d'AOV) : leur
        // changement ne salit pas forcement le layer. Sonde 4 fois par seconde.
        bool settings_changed = false;
        if (now0 - self->m_poll_time > std::chrono::milliseconds(250)) {
            self->m_poll_time = now0;
            const std::string sig = self->settings_signature();
            if (sig != self->m_settings_seen) {
                settings_changed = !self->m_settings_seen.empty();
                self->m_settings_seen = sig;
                if (settings_changed) {
                    self->m_settings_dirty = true;
                    self->m_reset_failures = true;
                }
            }
        }
        const unsigned long long frame = self->m_link.peek_frame();
        // Rendu final bloquant : le minuteur ne resalit que sur un changement
        // de reglage (une fois). Chaque resalissure relancerait un rendu final
        // complet (mesure : 512 rendus en 300 s quand il resalissait a chaque
        // image) ; il n'ecrit pas non plus server_state (resalit l'image).
        if (self->m_final_mode.load()) {
            self->m_shown_frame = frame;
            if (settings_changed && self->m_armed) self->redirty();
            return;
        }
        // Resalir : image plus recente publiee, edition en attente (au plus
        // toutes les 200 ms), serveur mort (au plus 1 fois par seconde).
        const bool broken = self->m_armed && self->m_link.broken()
            && now0 - self->m_nudge_time > std::chrono::seconds(1);
        const bool edit_waiting = broken || (self->m_armed
            && (self->any_dirt() || self->m_settings_dirty.load())
            && now0 - self->m_nudge_time > std::chrono::milliseconds(200));
        if (edit_waiting || (frame != 0 && frame != self->m_shown_frame)) {
            if (edit_waiting) self->m_nudge_time = now0;
            self->m_shown_frame = frame;
            ++self->m_redirties;
            self->redirty();
        }
        self->update_state_attr();
    }

    void redirty() {
        m_self_change = true;
        this->ModuleLayer::dirty_layer(true);
        OfAttr *carrier = obj()->get_attribute("render_mode");
        obj()->propagate_dirtiness(OfAttr::DIRTINESS_IMAGE, OfAttr::DIRTINESS_FLAG_NONE, carrier);
        m_self_change = false;
    }

    void update_state_attr() {
        const auto now = std::chrono::steady_clock::now();
        if (now - m_state_time <= std::chrono::milliseconds(250)) return;
        m_state_time = now;
        const std::string state = state_text();
        if (state == m_shown_state) return;
        m_shown_state = state;
        OfAttr *a = obj()->get_attribute("server_state");
        if (a) {
            m_self_change = true;
            a->set_string(CoreString(state.c_str()));
            m_self_change = false;
        }
    }

    std::string state_text() {
        if (!m_link.server_started()) {
            const std::string r = reason();
            return r.empty() ? std::string("arrete") : r;
        }
        const LuxStatus s = m_link.status();
        char b[512];
        if (!s.process_alive) { snprintf(b, sizeof(b), "serveur termine : %s", s.failure.c_str()); return b; }
        if (!s.connected) return s.failure.empty() ? reason() : "lien coupe : " + s.failure;
        if (!s.hello_ok) return "connecte, en attente de hello_ok";
        snprintf(b, sizeof(b), "%s, %llu spp, %.1f Ms/s, %.1f s, image %llu%s%s%s",
                 s.state.empty() ? "pret" : s.state.c_str(), s.spp, s.samples_per_sec / 1e6, s.elapsed,
                 s.frame, m_restarts ? (", relances : " + std::to_string(m_restarts)).c_str() : "",
                 s.last_error.empty() ? "" : " -- derniere erreur : ", s.last_error.c_str());
        return b;
    }

    // Une `error` est arrivee depuis la derniere demande de rendu, et aucune
    // image n'a ete publiee depuis.
    bool server_error_since_render() {
        if (!m_link.server_started()) return false;
        const LuxStatus st = m_link.status();
        return st.error_count > m_errors_at_render && m_link.peek_frame() == m_frame_at_render
            && (st.last_failed_op == "render" || st.last_failed_op.empty() || st.last_failed_op == "mesh"
                || st.last_failed_op == "instances" || st.last_failed_op == "shape" || st.last_failed_op == "hello");
    }

    std::vector<std::string> message_lines() {
        std::vector<std::string> lines;
        lines.push_back("LuxCore (" + class_name(obj()) + ")");
        lines.push_back("");
        lines.push_back(state_text());
        const LuxStatus s = m_link.status();
        if (!s.last_error.empty()) lines.push_back("Derniere erreur du serveur : " + s.last_error);
        lines.push_back("");
        lines.push_back("Journal : " + appdata_file("luxcore_layer.log"));
        return lines;
    }

protected:
    void module_constructor(OfObject& object) override {
        Base::module_constructor(object);
        m_name = str(object.get_full_name());
        object.get_application().add_timer(LUX_TIMER_MS, &LayerLuxT::on_timer, this);
        m_timer_on = true;
        LLOG(m_name << " : module construit (" << str(object.get_class_name()) << ", "
                 << (m_aov_editor ? "ModuleLayer3d, AOV Editor" : "ModuleLayerScene, AOV par cases")
                 << "), minuteur pose (" << LUX_TIMER_MS << " ms)");
    }

    void on_attribute_change(const OfAttr& attr, int& dirtiness, const int& dirtiness_flags) override {
        if (m_self_change) {
            Base::on_attribute_change(attr, dirtiness, dirtiness_flags);
            return;
        }
        const std::string name = str(attr.get_name());
        if (name == "server_state" || name == "log_messages") {
            Base::on_attribute_change(attr, dirtiness, dirtiness_flags);
            return;
        }
        if (dirtiness != OfAttr::DIRTINESS_NONE) {
            // Categories, pour ne relire que ce qui a pu changer.
            if (name == "__geometries__") {
                m_pending_dirt |= dirtiness;
            } else if (name == "geometries") {
                m_pending_dirt |= OfAttr::DIRTINESS_GEOMETRY;
            } else if (name == "__lights__" || name == "lights") {
                m_light_dirt |= (dirtiness | OfAttr::DIRTINESS_SHADING_LIGHT);
            } else if (name == "active_camera") {
                m_camera_dirt |= dirtiness;
            } else if (starts_with(name, "__") || name == "shadows" || name == "raytracing" || name == "global_illumination") {
                // groupes internes de Layer3d (__shadows__...) : sans objet pour LuxCore
            } else if (name == "matte_objects" || name == "visibility" || name == "override_material"
                       || name == "shading_layer" || name == "matte_color" || name == "matte_alpha") {
                // mattes et materiaux du layer : reaffecter sans relire les maillages
                m_pending_dirt |= OfAttr::DIRTINESS_SHADING_MATERIAL;
            } else {
                // reglage du layer (render_mode, AOV, renderer...) : le message
                // render sera recompare ; un reglage reautorise le lancement.
                m_settings_dirty = true;
                m_reset_failures = true;
            }
            if (m_armed) this->ModuleLayer::dirty_layer(true);
        }
        Base::on_attribute_change(attr, dirtiness, dirtiness_flags);
    }

public:
    // ------------------------------------------------------------------------
    // Serveur. Sous m_sync_mutex, fil d'evaluation.
    // ------------------------------------------------------------------------
    bool ensure_server(int w, int h, size_t shm_bytes, const LuxSettings& settings) {
        if (m_reset_failures.exchange(false)) {
            m_start_failed = false;
            m_deaths.clear();
        }
        std::string python_from;
        const std::string python = resolve_python(settings.python_attr, python_from);
        if (python_from.find("REFUSE") != std::string::npos)
            warn_once("python:" + python_from, "interpreteur : " + python_from);
        const bool python_changed = m_started && python != m_started_python;
        const bool dead = m_started && m_link.broken();
        if (dead) {
            const LuxStatus s = m_link.status();
            const std::string why = s.failure.empty() ? std::string("processus termine") : s.failure;
            const auto now = std::chrono::steady_clock::now();
            m_deaths.push_back(now);
            while (!m_deaths.empty() && now - m_deaths.front() > std::chrono::seconds(60)) m_deaths.pop_front();
            m_link.stop_server();
            m_started = false;
            m_exported = false;
            if ((int)m_deaths.size() > MAX_RESTARTS) {
                set_reason("serveur mort " + std::to_string(m_deaths.size()) + " fois en 60 s (" + why
                           + ") : abandon. Changer un reglage du layer pour relancer ; sortie du serveur : "
                           + appdata_file("luxcore_server.log"));
                LWARN(m_name << " : " << reason());
                m_start_failed = true;
                return false;
            }
            ++m_restarts;
            LWARN(m_name << " : serveur mort (" << why << "), relance automatique "
                         << m_deaths.size() << "/" << MAX_RESTARTS);
            set_reason("serveur mort (" + why + "), relance " + std::to_string(m_deaths.size()) + "/"
                       + std::to_string(MAX_RESTARTS) + "...");
        }
        if (m_started && !python_changed) {
            if (w != m_link.shm_width() || h != m_link.shm_height() || m_link.shm_size() < shm_bytes) {
                // Contrat §3 : nouvelle resolution (ou AOV plus gros) -> nouveau
                // mapping sous un nouveau nom, et `hello` le dit au serveur.
                std::string err;
                if (!m_link.create_shm(w, h, err, shm_bytes)) {
                    // Revue L-16 : tout reexporter au prochain essai, et le dire.
                    m_exported = false;
                    set_reason("memoire partagee impossible (" + std::to_string(w) + "x" + std::to_string(h) + ") : " + err);
                    LWARN(m_name << " : " << reason());
                    m_link.stop_server();
                    m_started = false;
                    return false;
                }
                m_shown_frame = 0;
                send(hello(w, h), std::vector<char>(), "hello (nouvelle memoire partagee)");
                m_render_sig.clear();
                LLOG(m_name << " : memoire partagee " << m_link.shm_name() << " " << w << "x" << h << ", "
                         << m_link.shm_size() << " octets");
            }
            return true;
        }
        if (m_start_failed && !python_changed) return false;
        if (python_changed) LLOG(m_name << " : interpreteur change, relance du serveur");
        m_link.stop_server();
        m_started = false;
        m_exported = false;
        m_server_aovs.clear();

        std::string err;
        if (!m_link.create_shm(w, h, err, shm_bytes)) {
            set_reason("memoire partagee impossible : " + err);
            LWARN(m_name << " : " << reason());
            m_start_failed = true;
            return false;
        }
        const std::string script = server_script();
        // CLARISSE_LUX_SERVER_LOG : journal du serveur ailleurs (bancs en parallele).
        const char *log_over = getenv("CLARISSE_LUX_SERVER_LOG");
        const std::string log_path = (log_over && *log_over) ? std::string(log_over) : appdata_file("luxcore_server.log");
        if (!m_link.start_server(python, script, log_path, err)) {
            set_reason("lancement du serveur impossible : " + err
                       + ". Verifier Server Python (" + (m_aov_editor ? "renderer RendererLux" : "layer")
                       + ") ou relancer l'installation (clarisse_add_luxcore.json).");
            LWARN(m_name << " : " << reason());
            m_start_failed = true;
            return false;
        }
        if (!dead) set_reason("demarrage du serveur LuxCore...");
        m_started = true;
        m_start_failed = false;
        m_started_python = python;
        m_shown_frame = 0;
        LLOG(m_name << " : serveur lance (pid " << m_link.process_id() << ", port " << m_link.port()
                 << ", memoire partagee " << m_link.shm_name() << " " << w << "x" << h << ") : "
                 << python << " [" << python_from << "] " << script << " ; sorties dans " << log_path);
        send(hello(w, h), std::vector<char>(), "hello");
        return true;
    }

    std::string hello(int w, int h) {
        return "{\"op\":\"hello\",\"version\":1,\"width\":" + std::to_string(w) + ",\"height\":" + std::to_string(h)
             + ",\"shm\":" + json_escape(m_link.shm_name()) + "}";
    }

    // ------------------------------------------------------------------------
    // Synchronisation de la scene. Sous m_sync_mutex, fil d'evaluation.
    // ------------------------------------------------------------------------
    struct Edits {
        std::vector<std::pair<std::string, std::vector<char>>> msgs;
        std::vector<std::string> what;
        void add(const std::string& h, std::vector<char> p, const std::string& w) { msgs.emplace_back(h, std::move(p)); what.push_back(w); }
        void append(Edits& o) {
            for (size_t i = 0; i < o.msgs.size(); ++i) { msgs.push_back(std::move(o.msgs[i])); what.push_back(o.what[i]); }
            o.msgs.clear(); o.what.clear();
        }
    };

    static ModuleGroup *group_of(OfObject *o, const char *attr_name) {
        OfObject *g = attr_o(o, attr_name);
        return g ? g->get_module<ModuleGroup>() : 0;
    }

    // Sonde (LUX_LAYER_DIAG=1) : ce que Clarisse rend pour un objet de scene.
    void diagnose(OfObject *o) {
        std::ostringstream s;
        s << "DIAG " << full_name(o) << " (" << class_name(o) << ")";
        ModuleSceneObject *so = o->get_module<ModuleSceneObject>();
        ModuleGeometry *geo = o->get_module<ModuleGeometry>();
        s << " so=" << (so ? 1 : 0) << " geo=" << (geo ? 1 : 0);
        if (geo) {
            const GeometryObject *g = geo->get_geometry(true);
            const GeometryObject *t = geo->get_tessellation(true);
            s << " geometry=" << (g ? str(g->get_class_info_name()) : std::string("-"))
              << " tessellation=" << (t ? str(t->get_class_info_name()) : std::string("-"));
        }
        if (so) {
            CoreArray<ModuleSceneObjectGeometry> gs;
            so->get_geometries(gs);
            s << " get_geometries=" << gs.get_count();
        }
        if (ModuleSceneObjectTree *tree = o->get_module<ModuleSceneObjectTree>()) {
            s << " instances=" << tree->get_instance_count();
        }
        LLOG(m_name << " : " << s.str());
    }

    // Intervalle de l'obturateur (contrat v3 : secondes, temps Clarisse).
    // Frame evaluee (AppBase, app_base.h:204) convertie par l'horloge du
    // projet (of_time.h:38), longueur = part de la duree d'une frame.
    MotionCfg motion_cfg(const LuxSettings& s) {
        MotionCfg m;
        if (!s.mb) return m;
        OfObject *layer = obj();
        AppBase& app = layer->get_application();
        OfTime& clock = layer->get_factory().get_time();   // of_item.h:355, of_object_factory.h:225
        const double frame = app.get_evaluation_frame();
        const double t = clock.frame_to_time(frame);
        const double spf = clock.frame_to_time(frame + 1.0) - t;
        if (!(spf > 0.0)) return m;
        const double L = s.mb_length * spf;
        double a = t - 0.5 * L, b = t + 0.5 * L;          // centre
        if (s.mb_dir < 0) { a = t - L; b = t; }            // arriere
        else if (s.mb_dir > 0) { a = t; b = t + L; }       // avant
        m.t_open = a + (b - a) * s.mb_begin;
        m.t_close = a + (b - a) * s.mb_end;
        if (!(m.t_close > m.t_open)) return m;
        m.on = true;
        m.samples = (int)s.mb_samples;
        return m;
    }

    // Cles de mouvement d'un objet ("" s'il ne bouge pas pendant l'obturateur).
    static std::string motion_json(ModuleSceneItem *item, const MotionCfg& mc) {
        if (!mc.on || !item) return std::string();
        std::vector<Matrix16> keys;
        bool moves = false;
        for (int k = 0; k < mc.samples; ++k) {
            const double t = mc.t_open + (mc.t_close - mc.t_open) * k / (mc.samples - 1);
            keys.push_back(to16(item->get_global_matrix_at(t)));       // module_scene_item.h:246
            if (k && keys[k] != keys[0]) moves = true;
        }
        if (!moves) return std::string();
        std::string j = ",\"motion\":[";
        for (int k = 0; k < mc.samples; ++k) {
            const double t = mc.t_open + (mc.t_close - mc.t_open) * k / (mc.samples - 1);
            if (k) j += ",";
            j += "{\"time\":" + json_number(t) + ",\"matrix\":" + json_matrix(keys[k]) + "}";
        }
        return j + "]";
    }

    // Materiaux d'un objet, un par shading group (attributs `shading_groups`
    // et `materials`, mesure : luxcore_layer_mat_probe.py), avec les
    // surcharges : override du layer > override de l'objet > materiau du groupe.
    // Les objets mattes prennent le materiau holdout.
    // matte : 0 aucun, 1 trou (holdout LuxCore, alpha 0), 2 noir opaque.
    void object_materials(OfObject *o, MatExport& mx, int matte, OfObject *layer_override,
                          std::vector<std::string>& sg_names, std::vector<std::string>& mats) {
        sg_names.clear();
        mats.clear();
        const OfAttr *sg = attr_of(o, "shading_groups");
        const OfAttr *ma = attr_of(o, "materials");
        const unsigned n = sg ? sg->get_value_count() : 0;
        for (unsigned i = 0; i < n; ++i) sg_names.push_back(str(sg->get_string(i)));
        if (sg_names.empty()) sg_names.push_back("");
        OfObject *obj_override = attr_o(o, "override_material");
        for (size_t i = 0; i < sg_names.size(); ++i) {
            if (matte == 1) { mats.push_back(mx.holdout()); continue; }
            if (matte == 2) { mats.push_back(mx.black_matte()); continue; }
            OfObject *m = layer_override ? layer_override : obj_override ? obj_override
                        : (ma && i < ma->get_value_count() ? ma->get_object((unsigned)i) : 0);
            mats.push_back(mx.material(m));
        }
    }

    static std::string material_json(const std::string& id) { return id.empty() ? std::string("null") : json_escape(id); }

    // Un arbre d'instances : une forme par prototype (`shape`, une fois) et un
    // ensemble `instances` par (arbre, prototype).
    void sync_tree(OfObject *o, ModuleSceneObjectTree *tree, bool geometry_maybe_changed, Edits& ed,
                   std::map<std::string, bool>& shapes_present, std::map<std::string, bool>& sets_present,
                   MatExport& mx, int matte, OfObject *layer_override, const MotionCfg& mc) {
        const std::string tid = full_name(o);
        if (mc.on) warn_once("mbtree:" + tid, tid + " : pas de flou de bouge pour les instances (non traduit)");
        std::map<ModuleSceneObject *, std::vector<float>> matrices;
        std::vector<ModuleSceneObject *> order;
        auto push = [&](ModuleSceneObject *so, const GMathMatrix4x4d& g) {
            if (!so || !so->get_object()) return;
            std::vector<float>& m = matrices[so];
            if (m.empty()) order.push_back(so);
            for (unsigned r = 0; r < 4; ++r)
                for (unsigned c = 0; c < 4; ++c) m.push_back((float)g.get_item(r, c));
        };
        // Etude mega-scenes n. 3 : les matrices par l'API de l'arbre
        // (module_scene_object_tree.h) plutot que get_geometries, qui construit
        // un objet par instance (pic de memoire de Clarisse 7,4 Go a 10^7). Les
        // ressources de l'arbre se construisent a la demande : on les reclame
        // (appel qualifie, module_object.h:422). Repli sur get_geometries si
        // l'arbre ne repond pas.
        const int ids[3] = { ModuleSceneObjectTree::RESOURCE_ID_BASE_OBJECTS, ModuleSceneObjectTree::RESOURCE_ID_TOPOLOGY,
                             ModuleSceneObjectTree::RESOURCE_ID_MATRICES };
        for (int r = 0; r < 3; ++r) tree->ModuleObject::get_resource(ids[r]);
        const CoreBasicArray<ModuleSceneObject *>& bases = tree->get_base_objects();
        const CoreBasicArray<unsigned int>& inst = tree->get_instances();
        const unsigned n = tree->get_instance_count();
        if (n > 0 && inst.get_count() >= n && bases.get_count() > 0) {
            // get_instance_final_matrix est dans le repere de l'arbre (mesure,
            // banc --geo : deplacer le scatterer ne la changeait pas) : monde =
            // globale de l'arbre x instance (p' = M p, produit explicite).
            const GMathMatrix4x4d tg = tree->get_global_matrix();
            for (unsigned k = 0; k < n; ++k) {
                const unsigned b = inst[k];
                if (b >= bases.get_count() || !bases[b] || !bases[b]->get_object()) continue;
                const GMathMatrix4x4d f = tree->get_instance_final_matrix(k, 0);
                std::vector<float>& m = matrices[bases[b]];
                if (m.empty()) order.push_back(bases[b]);
                for (unsigned r = 0; r < 4; ++r)
                    for (unsigned c = 0; c < 4; ++c) {
                        double v = 0.0;
                        for (unsigned q = 0; q < 4; ++q) v += tg.get_item(r, q) * f.get_item(q, c);
                        m.push_back((float)v);
                    }
            }
        } else {
            CoreArray<ModuleSceneObjectGeometry> gs;
            tree->get_geometries(gs, 0);                                        // module_scene_object.h:665
            for (unsigned k = 0; k < gs.get_count(); ++k) push(gs[k].get_scene_object(), gs[k].get_global_matrix());
        }
        for (ModuleSceneObject *so : order) {
            OfObject *po = so->get_object();
            const std::string pid = full_name(po);
            const std::string shape_id = "shape:" + pid, set_id = tid + "|" + pid;
            if (!m_shape_sig.count(shape_id) || geometry_maybe_changed) {
                ModuleGeometry *pgeo = po->get_module<ModuleGeometry>();
                MeshData md;
                int subdiv = 0;
                std::string why = "pas une geometrie";
                if (!pgeo || !object_mesh(po, pgeo, md, subdiv, why, false)) {
                    warn_once("geo:" + shape_id, tid + " : prototype " + pid + " : " + why + ", instances ignorees");
                    continue;
                }
                Arrays arr = mesh_arrays(md);
                const uint64_t sig = fnv1a(arr.payload) ^ (uint64_t)subdiv;
                if (!m_shape_sig.count(shape_id) || m_shape_sig[shape_id] != sig) {
                    m_shape_sig[shape_id] = sig;
                    m_set_sig.erase(set_id);
                    ed.add("{\"op\":\"shape\",\"id\":" + json_escape(shape_id)
                           + (subdiv ? ",\"subdiv\":" + std::to_string(subdiv) : std::string())
                           + ",\"arrays\":" + arr.json() + "}", std::move(arr.payload),
                           "shape " + shape_id + " : " + std::to_string(md.triangles.size() / 3) + " triangles, " + md.note);
                    ++m_sent_shape;
                }
            }
            shapes_present[shape_id] = true;
            // Materiau des instances : celui du prototype (1er shading group),
            // ou le holdout si l'arbre est matte.
            std::vector<std::string> sgn, mats;
            object_materials(po, mx, matte, layer_override, sgn, mats);
            if (mats.size() > 1) warn_once("sgtree:" + pid, tid + " : prototype " + pid + " a " + std::to_string(mats.size())
                                            + " shading groups ; les instances prennent le materiau du premier");
            const std::string mat = mats.empty() ? std::string() : mats[0];
            const std::vector<float>& m = matrices[so];
            std::vector<char> bytes((const char *)m.data(), (const char *)(m.data() + m.size()));
            const std::string extra = visibility_json(o) + ",\"object_id\":" + std::to_string(object_id(tid));
            const uint64_t sig = fnv1a(bytes) ^ m_shape_sig[shape_id] ^ str_hash(extra + "|" + mat);
            sets_present[set_id] = true;
            if (m_set_sig.count(set_id) && m_set_sig[set_id] == sig) continue;
            m_set_sig[set_id] = sig;
            Arrays arr;
            arr.add("matrices", "f32", m.data(), m.size());
            ed.add("{\"op\":\"instances\",\"id\":" + json_escape(set_id) + ",\"shape\":" + json_escape(shape_id)
                   + ",\"material\":" + material_json(mat) + extra + ",\"arrays\":" + arr.json() + "}", std::move(arr.payload),
                   "instances " + set_id + " : " + std::to_string(m.size() / 16) + " instances de " + shape_id);
            ++m_sent_instances;
        }
    }

    void sync_scene(bool full, int dirt, Edits& ed, const MotionCfg& mc) {
        OfObject *layer = obj();
        // Relire les maillages seulement si la salissure n'est ni QUE du
        // mouvement ni QUE du shading (materiaux, mattes).
        const int cheap = OfAttr::DIRTINESS_MOTION | OfAttr::DIRTINESS_SHADING | OfAttr::DIRTINESS_MOTION_BLUR;
        const bool geometry_maybe_changed = full || (dirt & ~cheap) != 0;
        const bool geometry_dirty = full || dirt != 0;

        MatExport mx;
        Edits geo_ed;
        std::map<std::string, bool> present, shapes_present, sets_present;

        // Mattes (etape 7) : groupe matte_objects du layer + matte_object de
        // chaque objet -> holdout LuxCore (alpha 0, noir).
        std::set<std::string> mattes;
        if (ModuleGroup *mg = group_of(layer, "matte_objects")) {
            CoreArray<OfObject *> objs;
            mg->get_objects(objs);
            for (unsigned i = 0; i < objs.get_count(); ++i) if (objs[i]) mattes.insert(full_name(objs[i]));
        }
        // Clarisse : matte_alpha 0 = trou dans le layer, 1 = noir opaque. LuxCore
        // n'a que les deux extremes (holdout / materiau noir) : on prend le plus
        // proche ; une couleur de matte non noire n'est pas traduite.
        const double layer_alpha = attr_d(layer, "matte_alpha", 0.0);
        if (!mattes.empty() && ((layer_alpha > 0.01 && layer_alpha < 0.99) || attr_d(layer, "matte_color", 0.0, 0) > 0.0
                                || attr_d(layer, "matte_color", 0.0, 1) > 0.0 || attr_d(layer, "matte_color", 0.0, 2) > 0.0))
            warn_once("mattecolor", "matte_color / matte_alpha intermediaire du layer non traduits : LuxCore detoure en noir, alpha 0 ou 1 (le plus proche)");
        OfObject *layer_override = attr_o(layer, "override_material");
        if (attr_o(layer, "shading_layer"))
            warn_once("shadinglayer", "shading_layer du layer non traduit : materiaux des objets (et override_material) seulement");

        if (!geometry_dirty) {
            for (auto& kv : m_objs) present[kv.first] = true;
            for (auto& kv : m_shape_sig) shapes_present[kv.first] = true;
            for (auto& kv : m_set_sig) sets_present[kv.first] = true;
        } else if (ModuleGroup *group = group_of(layer, "__geometries__")) {
            CoreArray<OfObject *> objects;
            group->get_objects(objects);              // module_group.h:84
            for (unsigned i = 0; i < objects.get_count(); ++i) {
                OfObject *o = objects[i];
                if (!o) continue;
                if (full && getenv("LUX_LAYER_DIAG")) diagnose(o);
                if (attr_b(o, "unseen_by_renderer", false)) continue;
                const std::string id = full_name(o);
                int matte = 0;
                if (mattes.count(id)) matte = layer_alpha < 0.5 ? 1 : 2;
                else if (attr_b(o, "matte_object", false)) {
                    const double a = attr_d(o, "matte_alpha", 1.0);   // defaut Clarisse : 1 (noir opaque)
                    matte = a < 0.5 ? 1 : 2;
                    if ((a > 0.01 && a < 0.99) || attr_d(o, "matte_color", 0.0, 0) > 0.0 || attr_d(o, "matte_color", 0.0, 1) > 0.0
                        || attr_d(o, "matte_color", 0.0, 2) > 0.0)
                        warn_once("mattealpha:" + id, id + " : matte_color / matte_alpha intermediaire non traduits (noir, alpha 0 ou 1)");
                }
                if (attr_o(o, "lights"))
                    warn_once("linking:" + id, id + " : light linking (attribut lights de l'objet) sans equivalent "
                              "LuxCore, ignore -- a refaire au compositing (AOV lux_light_group_N)");
                if (ModuleSceneObjectTree *tree = o->get_module<ModuleSceneObjectTree>()) {
                    sync_tree(o, tree, geometry_maybe_changed, geo_ed, shapes_present, sets_present,
                              mx, matte, layer_override, mc);
                    continue;
                }
                ModuleGeometry *geo = o->get_module<ModuleGeometry>();   // of_object.h:209
                if (!geo) continue;
                if (o->is_kindof("GeometryParticle")) continue;          // supports d'instances
                const Matrix16 matrix = to16(geo->get_global_matrix());   // module_scene_item.h:194
                const std::string motion = motion_json(geo, mc);
                std::vector<std::string> sg_names, mats;
                object_materials(o, mx, matte, layer_override, sg_names, mats);
                const std::string vis = visibility_json(o);
                const int oid = object_id(id);
                std::string state = vis + "|" + std::to_string(oid);
                for (size_t k = 0; k < mats.size(); ++k) state += "|" + sg_names[k] + "=" + mats[k];
                const uint64_t state_sig = str_hash(state);

                auto known_it = m_objs.find(id);
                const bool known = known_it != m_objs.end();
                if (known) present[id] = true;
                // Des cles de mouvement qui disparaissent ne s'effacent pas par
                // xform (le serveur garde les anciennes) : renvoyer le maillage.
                const bool motion_dropped = known && !known_it->second.motion.empty() && motion.empty();
                if (known && !geometry_maybe_changed && known_it->second.state_sig == state_sig && !motion_dropped) {
                    ObjRec& rec = known_it->second;
                    if (rec.matrix != matrix || rec.motion != motion) {
                        rec.matrix = matrix;
                        rec.motion = motion;
                        for (const std::string& part : rec.parts) {
                            geo_ed.add("{\"op\":\"xform\",\"id\":" + json_escape(part) + ",\"matrix\":" + json_matrix(matrix)
                                       + motion + "}", std::vector<char>(), "xform " + part);
                            ++m_sent_xform;
                        }
                    }
                    continue;
                }
                MeshData md;
                int subdiv = 0;
                std::string why;
                if (!object_mesh(o, geo, md, subdiv, why, sg_names.size() > 1)) {
                    warn_once("geo:" + id, id + " (" + class_name(o) + ") : " + why + ", ignore");
                    continue;
                }
                // Un `mesh` par shading group utilise (contrat v2.3), id
                // <chemin>|<groupe> ; un seul groupe -> id = chemin.
                std::map<uint32_t, MeshData> split;
                std::vector<uint32_t> used;
                if (sg_names.size() > 1) used = split_by_sg(md, split);
                std::vector<std::pair<std::string, const MeshData *>> parts;
                std::vector<std::string> part_mats;
                if (used.size() > 1) {
                    for (uint32_t g : used) {
                        const std::string sgn = g < sg_names.size() ? sg_names[g] : std::to_string(g);
                        parts.push_back(std::make_pair(id + "|" + sgn, &split[g]));
                        part_mats.push_back(g < mats.size() ? mats[g] : std::string());
                    }
                } else {
                    const uint32_t g = used.size() == 1 ? used[0] : 0;
                    parts.push_back(std::make_pair(id, &md));
                    part_mats.push_back(g < mats.size() ? mats[g] : (mats.empty() ? std::string() : mats[0]));
                }
                std::vector<Arrays> arrays(parts.size());
                uint64_t geo_sig = (uint64_t)subdiv;
                for (size_t k = 0; k < parts.size(); ++k) {
                    arrays[k] = mesh_arrays(*parts[k].second);
                    geo_sig ^= fnv1a(arrays[k].payload) + 0x9e3779b97f4a7c15ull * (k + 1);
                }
                present[id] = true;
                ObjRec& rec = m_objs[id];
                if (known && rec.geo_sig == geo_sig && rec.state_sig == state_sig && !motion_dropped) {
                    // Geometrie et etat identiques : peut-etre seulement deplace.
                    if (rec.matrix != matrix || rec.motion != motion) {
                        rec.matrix = matrix;
                        rec.motion = motion;
                        for (const std::string& part : rec.parts) {
                            geo_ed.add("{\"op\":\"xform\",\"id\":" + json_escape(part) + ",\"matrix\":" + json_matrix(matrix)
                                       + motion + "}", std::vector<char>(), "xform " + part);
                            ++m_sent_xform;
                        }
                    }
                    continue;
                }
                // Morceaux qui disparaissent (shading groups changes).
                std::set<std::string> new_parts;
                for (auto& p : parts) new_parts.insert(p.first);
                for (const std::string& old : rec.parts) {
                    if (new_parts.count(old)) continue;
                    geo_ed.add("{\"op\":\"delete\",\"id\":" + json_escape(old) + "}", std::vector<char>(), "delete " + old);
                    ++m_sent_delete;
                }
                rec.parts.clear();
                rec.matrix = matrix;
                rec.motion = motion;
                rec.geo_sig = geo_sig;
                rec.state_sig = state_sig;
                for (size_t k = 0; k < parts.size(); ++k) {
                    const MeshData& pm = *parts[k].second;
                    rec.parts.push_back(parts[k].first);
                    const std::string what = "mesh " + parts[k].first + " : " + std::to_string(pm.points.size() / 3) + " sommets, "
                                           + std::to_string(pm.triangles.size() / 3) + " triangles, materiau "
                                           + (part_mats[k].empty() ? std::string("gris") : part_mats[k]) + ", " + pm.note;
                    geo_ed.add("{\"op\":\"mesh\",\"id\":" + json_escape(parts[k].first) + ",\"matrix\":" + json_matrix(matrix)
                               + ",\"material\":" + material_json(part_mats[k])
                               + (subdiv ? ",\"subdiv\":" + std::to_string(subdiv) : std::string())
                               + vis + ",\"object_id\":" + std::to_string(oid) + motion
                               + ",\"arrays\":" + arrays[k].json() + "}", std::move(arrays[k].payload), what);
                    ++m_sent_mesh;
                }
            }
        }
        Edits del_ed;
        for (auto it = m_objs.begin(); it != m_objs.end();) {
            if (present.count(it->first)) { ++it; continue; }
            for (const std::string& part : it->second.parts) {
                del_ed.add("{\"op\":\"delete\",\"id\":" + json_escape(part) + "}", std::vector<char>(), "delete " + part);
                ++m_sent_delete;
            }
            it = m_objs.erase(it);
        }
        for (auto it = m_set_sig.begin(); it != m_set_sig.end();) {
            if (sets_present.count(it->first)) { ++it; continue; }
            del_ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
            ++m_sent_delete;
            it = m_set_sig.erase(it);
        }
        for (auto it = m_shape_sig.begin(); it != m_shape_sig.end();) {
            if (shapes_present.count(it->first)) { ++it; continue; }
            del_ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
            ++m_sent_delete;
            it = m_shape_sig.erase(it);
        }

        // Materiaux et textures : d'abord (un mesh ne reference qu'un materiau
        // deja defini), seulement ceux qui ont change ; les inutilises sont
        // retires apres les objets. Pas d'export si la geometrie n'a pas ete
        // parcourue (mx vide : on garde l'etat).
        if (geometry_dirty) {
            for (const std::string& w : mx.warnings) warn_once("mat:" + w, w);
            std::set<std::string> tex_now, mat_now;
            for (auto& t : mx.textures) {
                tex_now.insert(t.first);
                auto it = m_tex_sig.find(t.first);
                if (it != m_tex_sig.end() && it->second == t.second) continue;
                m_tex_sig[t.first] = t.second;
                ed.add(t.second, std::vector<char>(), "texture " + t.first);
                ++m_sent_texture;
            }
            for (auto& m : mx.materials) {
                mat_now.insert(m.first);
                auto it = m_mat_sig.find(m.first);
                if (it != m_mat_sig.end() && it->second == m.second) continue;
                m_mat_sig[m.first] = m.second;
                ed.add(m.second, std::vector<char>(), "material " + m.first);
                ++m_sent_material;
            }
            ed.append(geo_ed);
            ed.append(del_ed);
            for (auto it = m_mat_sig.begin(); it != m_mat_sig.end();) {
                if (mat_now.count(it->first)) { ++it; continue; }
                ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
                ++m_sent_delete;
                it = m_mat_sig.erase(it);
            }
            for (auto it = m_tex_sig.begin(); it != m_tex_sig.end();) {
                if (tex_now.count(it->first)) { ++it; continue; }
                ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
                ++m_sent_delete;
                it = m_tex_sig.erase(it);
            }
        } else {
            ed.append(geo_ed);
            ed.append(del_ed);
        }

        sync_camera(ed, mc);

        // --- lumieres (groupe __lights__ du layer : lumieres par layer, v2.6)
        std::map<std::string, bool> lights_present;
        if (ModuleGroup *group = group_of(layer, "__lights__")) {
            CoreArray<OfObject *> objects;
            group->get_objects(objects);
            for (unsigned i = 0; i < objects.get_count(); ++i) {
                OfObject *o = objects[i];
                // Le groupe par defaut contient tout le contexte : lumieres seules.
                if (!o || !o->is_kindof("Light")) continue;
                std::string header;
                std::vector<char> payload;
                const std::string id = full_name(o);
                if (!light_message(o, id, header, payload)) continue;
                lights_present[id] = true;
                const std::string sig = header + std::to_string(fnv1a(payload));
                auto it = m_light_sig.find(id);
                if (it != m_light_sig.end() && it->second == sig) continue;
                m_light_sig[id] = sig;
                ed.add(header, std::move(payload), "light " + id);
                ++m_sent_light;
            }
        }
        for (auto it = m_light_sig.begin(); it != m_light_sig.end();) {
            if (lights_present.count(it->first)) { ++it; continue; }
            ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
            ++m_sent_delete;
            it = m_light_sig.erase(it);
        }
    }

    void sync_camera(Edits& ed, const MotionCfg& mc) {
        OfObject *cam = attr_o(obj(), "active_camera");
        ModuleSceneItem *item = cam ? cam->get_module<ModuleSceneItem>() : 0;
        m_no_camera = (item == 0);
        if (!item) {
            warn_once("nocam", "aucune camera active : rien ne sera rendu (attribut Active Camera du layer)");
            return;
        }
        m_warned.erase("nocam");
        const double w = (double)this->get_width(), h = (double)this->get_height();
        const double aspect = (h > 0.0) ? w / h : 1.0;
        const std::string cname = full_name(cam);
        auto num = [&](const char *n, double fb) { return attr_d(cam, n, fb); };
        const GMathMatrix4x4d& cm = item->get_global_matrix();
        std::string kind = "perspective", extra;
        double hfov = 45.0;
        double focal = 0.0;
        if (cam->is_kindof("CameraOrthographic")) {
            // `size` = etendue VERTICALE : largeur = size x rapport de l'image.
            kind = "orthographic";
            const double sz = num("size", 1.0);
            extra += ",\"ortho_width\":" + json_number(sz * aspect)
                   + ",\"screen_window\":[" + json_number(-sz * aspect / 2) + "," + json_number(sz * aspect / 2)
                   + "," + json_number(-sz / 2) + "," + json_number(sz / 2) + "]";
        } else if (cam->is_kindof("CameraPanoramic")) {
            kind = "spherical";
            const double hf = num("horizontal_field_of_view", 360.0), vf = num("vertical_field_of_view", 180.0);
            if (hf < 359.9 || vf < 179.9)
                warn_once("campano:" + cname, "camera " + cname + " : panoramique partielle (" + std::to_string((int)hf)
                          + " x " + std::to_string((int)vf) + ") rendue en 360 x 180");
            if (attr_l(cam, "stereoscopic_mode", 0) != 0) warn_once("camstereo:" + cname, "camera " + cname + " : stereoscopie non traduite (oeil central)");
        } else {
            if (cam->is_kindof("CameraFisheye"))
                warn_once("camfish:" + cname, "camera " + cname + " : fisheye non disponible dans LuxCore, rendue en perspective");
            if (cam->is_kindof("CameraFisheye")) {
                hfov = num("field_of_view", 180.0);
            } else if (cam->get_attribute("focal_length") && cam->get_attribute("horizontal_aperture")) {
                // Camera avancee (et CameraBokeh) : formules du generateur de
                // rayons de Clarisse (docs/clarisse-render-aov.md §4.3).
                focal = num("focal_length", 0.05);
                double hap = num("horizontal_aperture", 0.036), vap = num("vertical_aperture", 0.024);
                // Revue L-18 : une focale ou une ouverture nulle donnerait inf/NaN.
                if (!(focal > 0.0) || !(hap > 0.0) || !(vap > 0.0)) {
                    warn_once("camfocal:" + cname, "camera " + cname + " : focal_length / horizontal_aperture / vertical_aperture "
                              "nul ou negatif, valeurs par defaut (0,05 / 0,036 / 0,024)");
                    if (!(focal > 0.0)) focal = 0.05;
                    if (!(hap > 0.0)) hap = 0.036;
                    if (!(vap > 0.0)) vap = 0.024;
                }
                long fit = attr_l(cam, "fit_mode", 0);
                if (fit == 3) fit = (aspect >= hap / vap) ? 0 : 1;          // Fill
                double sx, sy;
                if (fit == 1) { sy = vap / focal; sx = sy * aspect; }      // Vertical
                else if (fit == 2) { sx = hap / focal; sy = vap / focal; } // Remap
                else { sx = hap / focal; sy = sx / aspect; }               // Horizontal
                const double ox = attr_d(cam, "film_offset", 0.0, 0) / focal, oy = attr_d(cam, "film_offset", 0.0, 1) / focal;
                hfov = 2.0 * atan(sx * 0.5) * 180.0 / LUX_PI;
                const double t = sx * 0.5;
                if (ox != 0.0 || oy != 0.0 || fit == 2 || fabs(sy - sx / aspect) > 1e-9) {
                    extra += ",\"screen_window\":[" + json_number((-sx / 2 + ox) / t) + "," + json_number((sx / 2 + ox) / t)
                           + "," + json_number((-sy / 2 + oy) / t) + "," + json_number((sy / 2 + oy) / t) + "]";
                }
            } else if (const OfAttr *hf = cam->get_attribute("horizontal_field_of_view")) {
                hfov = hf->get_double();
                focal = num("focal_length", 0.05);
            } else if (const OfAttr *vf = cam->get_attribute("field_of_view")) {
                // CameraPerspective : `field_of_view` est VERTICAL.
                const double v = vf->get_double() * LUX_PI / 180.0;
                hfov = 2.0 * atan(tan(v * 0.5) * aspect) * 180.0 / LUX_PI;
                focal = 0.05;   // focale implicite de Clarisse pour le DOF
            } else {
                warn_once("camfov:" + cname, "camera " + cname + " sans champ de vision lisible : 45 degres");
            }
            if (!(hfov > 0.1)) hfov = 0.1;
            if (hfov > 170.0) {
                warn_once("camwide:" + cname, "camera " + cname + " : champ horizontal " + std::to_string((int)hfov)
                          + " degres ramene a 170 (limite d'une perspective)");
                hfov = 170.0;
            }
            extra += ",\"fov_deg\":" + json_number(hfov);
            if (attr_b(cam, "enable_dof", false) && focal > 0.0) {
                const double fstop = num("f_stop", 5.6);
                double focus = num("focus_distance", 5.0);
                OfObject *fobj = attr_o(cam, "focus_object");
                ModuleSceneItem *fitem = fobj ? fobj->get_module<ModuleSceneItem>() : 0;
                if (fitem) {
                    const GMathMatrix4x4d& fm = fitem->get_global_matrix();
                    double d = 0.0;
                    for (unsigned r = 0; r < 3; ++r) d += (fm.get_item(r, 3) - cm.get_item(r, 3)) * -cm.get_item(r, 2);
                    double zlen = 0.0;
                    for (unsigned r = 0; r < 3; ++r) zlen += cm.get_item(r, 2) * cm.get_item(r, 2);
                    if (zlen > 0.0) d /= sqrt(zlen);
                    if (d > 1e-6) focus = d;
                }
                if (fstop > 0.0) {
                    extra += ",\"fstop\":" + json_number(fstop) + ",\"focus_distance\":" + json_number(focus)
                           + ",\"lens_radius\":" + json_number(focal / (2.0 * fstop));
                }
                if (attr_l(cam, "blades", 0) >= 3) extra += ",\"blades\":" + std::to_string(attr_l(cam, "blades", 0));
            }
        }
        // Obturateur (contrat v3) : toujours donne quand le flou est actif,
        // cles de mouvement si la camera bouge pendant l'obturateur.
        if (mc.on) {
            extra += ",\"shutter_open\":" + json_number(mc.t_open) + ",\"shutter_close\":" + json_number(mc.t_close)
                   + motion_json(item, mc);
        }
        const std::string header = "{\"op\":\"camera\",\"kind\":" + json_escape(kind)
                                 + ",\"matrix\":" + json_matrix(to16(cm)) + extra + "}";
        if (header == m_camera_sig) return;
        m_camera_sig = header;
        ed.add(header, std::vector<char>(), "camera " + cname);
        ++m_sent_camera;
    }

    // Lumieres physiques de Clarisse 5. Intensite = intensity * 2^exposure.
    bool light_message(OfObject *o, const std::string& id, std::string& header, std::vector<char>& payload) {
        ModuleSceneItem *item = o->get_module<ModuleSceneItem>();
        if (!item) return false;
        if (!attr_b(o, "enable", true)) return false;
        std::string kind, extra;
        Arrays arr;
        auto num = [&](const char *n, double fb) { return attr_d(o, n, fb); };
        if (o->is_kindof("LightPhysicalSphere") || o->is_kindof("LightPhysicalPoint")) {
            kind = "point";
            extra = ",\"size\":" + json_number(num("radius", 0.0));
        } else if (o->is_kindof("LightPhysicalSpot")) {
            kind = "spot";
            // cone_angle Clarisse = angle TOTAL ; LuxCore coneangle = demi-angle.
            extra = ",\"cone_deg\":" + json_number(0.5 * num("cone_angle", 30.0)) + ",\"size\":" + json_number(num("radius", 0.0));
        } else if (o->is_kindof("LightPhysicalDistant")) {
            kind = "distant";
            extra = ",\"cone_deg\":" + json_number(num("angle", 0.0));
        } else if (o->is_kindof("LightPhysicalPlane")) {
            kind = "area";
            const double r = num("radius", 1.0);
            std::vector<float> pts;
            std::vector<uint32_t> tri;
            if (attr_l(o, "shape", 0) == 1) {
                const int seg = 32;
                pts.push_back(0.f); pts.push_back(0.f); pts.push_back(0.f);
                for (int s = 0; s < seg; ++s) {
                    const double t = 2.0 * LUX_PI * s / seg;
                    pts.push_back((float)(r * cos(t))); pts.push_back((float)(r * sin(t))); pts.push_back(0.f);
                }
                for (int s = 0; s < seg; ++s) { tri.push_back(0); tri.push_back(1 + (s + 1) % seg); tri.push_back(1 + s); }
            } else {
                const float f = (float)r;
                const float q[12] = { -f, -f, 0.f,  f, -f, 0.f,  f, f, 0.f,  -f, f, 0.f };
                pts.assign(q, q + 12);
                const uint32_t t[6] = { 0, 2, 1,  0, 3, 2 };   // normale -Z
                tri.assign(t, t + 6);
            }
            arr.add("points", "f32", pts.data(), pts.size());
            arr.add("triangles", "u32", tri.data(), tri.size());
            extra = ",\"size\":" + json_number(2.0 * r) + ",\"arrays\":" + arr.json();
        } else if (o->is_kindof("LightPhysicalEnvironment")) {
            kind = "env";
            const OfAttr *c = o->get_attribute("color");
            OfObject *tex = c ? c->get_texture() : 0;                    // of_attr.h:1924
            const std::string file = attr_s(tex, "filename");
            if (!file.empty()) extra = ",\"file\":" + json_escape(file);
        } else {
            warn_once("light:" + id, id + " (" + class_name(o) + ") : type de lumiere non traduit, ignore");
            return false;
        }
        if (attr_o(o, "shadow_group")) warn_once("shadowgroup:" + id, id + " : shadow_group sans equivalent LuxCore, ignore");
        const double intensity = num("intensity", 1.0) * pow(2.0, num("exposure", 0.0));
        header = "{\"op\":\"light\",\"id\":" + json_escape(id) + ",\"kind\":" + json_escape(kind)
               + ",\"matrix\":" + json_matrix(to16(item->get_global_matrix()))
               + ",\"color\":[" + json_number(attr_d(o, "color", 1.0, 0)) + "," + json_number(attr_d(o, "color", 1.0, 1))
               + "," + json_number(attr_d(o, "color", 1.0, 2)) + "]"
               + ",\"intensity\":" + json_number(intensity)
               + ",\"group\":" + std::to_string(light_group(id))
               + ",\"camera_visible\":" + (attr_b(o, "unseen_by_camera", false) ? "false" : "true")
               + extra + "}";
        payload = std::move(arr.payload);
        return true;
    }

    std::string render_header(const LuxSettings& s, const std::vector<AovReq>& aovs, bool final_mode) {
        long halt_spp = s.halt_spp;
        if (final_mode && halt_spp <= 0 && !(s.halt_time > 0.0)) {
            warn_once("nohalt", "rendu final sans limite (halt_spp = 0 et halt_time = 0) : 256 spp");
            halt_spp = 256;
        }
        std::string outs;
        for (const AovReq& a : aovs) {
            if (!outs.empty()) outs += ",";
            outs += "{\"type\":" + json_escape(a.type) + (a.id >= 0 ? ",\"id\":" + std::to_string(a.id) : std::string()) + "}";
        }
        return std::string("{\"op\":\"render\",\"mode\":") + (final_mode ? "\"final\"" : "\"interactive\"")
             + ",\"caustics\":" + (s.caustics ? "true" : "false")
             + ",\"caustics_idle_s\":" + json_number(s.caustics_idle)
             + ",\"denoise\":" + (s.denoise ? "true" : "false")
             + (final_mode && halt_spp > 0 ? ",\"halt_spp\":" + std::to_string(halt_spp) : std::string())
             + (final_mode && s.halt_time > 0.0 ? ",\"halt_time\":" + json_number(s.halt_time) : std::string())
             + ",\"outputs\":[" + outs + "]}";
    }

    // Attente de la fin d'un rendu final, dans le fil d'evaluation.
    // Rend vrai si le rendu est alle jusqu'a done (revue L-5 : sinon le batch
    // ne doit pas ecrire l'image comme un succes).
    bool wait_final(AppBase& app, unsigned long long frame_before, bool gui, const LuxSettings& s) {
        const double limit = s.halt_time > 0.0 ? s.halt_time + 120.0 : 6.0 * 3600.0;
        const auto t0 = std::chrono::steady_clock::now();
        LLOG(m_name << " : rendu final bloquant (halt_spp " << s.halt_spp
                 << (s.halt_time > 0.0 ? ", halt_time " + std::to_string(s.halt_time) + " s" : std::string()) << ")");
        std::string end_reason = "termine";
        const LuxStatus st0 = m_link.status();
        const unsigned long long done_before = st0.done_count;
        for (;;) {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
            for (const std::string& line : m_link.drain_messages()) LLOG(m_name << " : " << line);
            const double elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
            if (m_link.broken()) { end_reason = "serveur perdu pendant le rendu final"; break; }
            const LuxStatus st = m_link.status();
            if (st.done_count > done_before && m_link.peek_frame() > frame_before) break;
            // Revue L-6 : une `error` du serveur sur le render (ou sans op) ne
            // donnera jamais de done -- sortir tout de suite, pas apres 6 h.
            if (st.error_count > m_errors_at_render && (st.last_failed_op == "render" || st.last_failed_op.empty())) {
                end_reason = "erreur du serveur : " + st.last_error;
                break;
            }
            if (m_destroying.load()) { end_reason = "layer detruit"; break; }
            // Interruption : en interface seulement (en batch, must_stop_evaluation
            // repond vrai des le premier rendu -- mesure).
            if (gui && (app.must_stop_evaluation() || app.is_evaluation_interrupted())) {
                m_link.send("{\"op\":\"stop\"}");
                end_reason = "interrompu par Clarisse";
                break;
            }
            if (elapsed > limit) {
                m_link.send("{\"op\":\"stop\"}");
                end_reason = "garde-fou de duree atteint";
                break;
            }
        }
        const LuxStatus st = m_link.status();
        const double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        if (end_reason == "termine") LLOG(m_name << " : rendu final " << end_reason << " en " << secs << " s, " << st.spp << " spp");
        else LWARN(m_name << " : rendu final " << end_reason << " apres " << secs << " s, " << st.spp << " spp");
        if (end_reason == "termine") return true;
        set_reason("rendu final : " + end_reason);
        return end_reason == "interrompu par Clarisse";   // l'utilisateur garde ce qui est rendu
    }

    // blocking : rendu final attendu par l'evaluation (batch ou mode Final).
    // Rend les reglages utilises (pour wait_final).
    LuxSettings update_server(int w, int h, bool blocking, bool full_quality) {
        std::lock_guard<std::mutex> lock(m_sync_mutex);
        const LuxSettings settings = read_settings();
        if (!settings.warning.empty()) warn_once("settings:" + settings.warning, settings.warning);
        const bool final_mode = blocking || attr_l(obj(), "render_mode", 0) == 1;
        // Sorties : en final toujours, en interactif si aov_interactive.
        std::vector<std::string> unknown;
        std::vector<AovReq> aovs = wanted_aovs(settings, &unknown);
        for (const std::string& u : unknown)
            warn_once("aov:" + u, "AOV " + u + " : pas une sortie LuxCore (table docs/clarisse-render-aov.md §2.8), ignore");
        if (!final_mode && !settings.aov_interactive) aovs.clear();
        if (!full_quality) aovs = m_server_aovs;   // un apercu ne change pas la demande
        // Memoire partagee : assez grande pour la table actuelle du serveur ET
        // la nouvelle (il rouvre le mapping a `hello` avec l'ancienne).
        unsigned ch_new = 0, ch_old = 0;
        for (const AovReq& a : aovs) ch_new += a.channels;
        for (const AovReq& a : m_server_aovs) ch_old += a.channels;
        const size_t need = std::max(LuxLink::shm_required(w, h, (unsigned)aovs.size(), ch_new),
                                     LuxLink::shm_required(w, h, (unsigned)m_server_aovs.size(), ch_old));
        m_final_requested = false;
        if (!ensure_server(w, h, need, settings)) {
            m_settings_dirty = false; m_pending_dirt = 0; m_light_dirt = 0; m_camera_dirt = 0;
            std::lock_guard<std::mutex> l(m_aov_mutex);
            m_canvas_aovs.clear();
            return settings;
        }
        const bool full = !m_exported;
        if (full) {
            m_objs.clear(); m_light_sig.clear(); m_shape_sig.clear(); m_set_sig.clear();
            m_tex_sig.clear(); m_mat_sig.clear(); m_camera_sig.clear(); m_render_sig.clear();
            m_server_aovs.clear();
            m_final_done_sig.clear();
        }
        const MotionCfg mc = motion_cfg(settings);
        if (full && mc.on)
            LLOG(m_name << " : flou de bouge, obturateur " << mc.t_open << " .. " << mc.t_close << " s, " << mc.samples
                     << " cles (" << settings.mb_source << ")");
        const int dirt = m_pending_dirt.exchange(0);
        const int light_dirt = m_light_dirt.exchange(0), camera_dirt = m_camera_dirt.exchange(0);
        // Un changement d'obturateur (frame, reglage) doit recalculer les cles :
        // toute la scene repasse (sans relire les maillages).
        const int mb_dirt = m_settings_dirty.load() ? OfAttr::DIRTINESS_MOTION_BLUR : 0;
        Edits ed;
        if (full || dirt != 0 || light_dirt != 0 || camera_dirt != 0 || mb_dirt) {
            const auto t0 = std::chrono::steady_clock::now();
            sync_scene(full, dirt | mb_dirt, ed, mc);
            const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
            if (full || !ed.msgs.empty()) {
                char hex[48];
                snprintf(hex, sizeof(hex), "0x%x/0x%x/0x%x", dirt, light_dirt, camera_dirt);
                LLOG(m_name << " : " << (full ? "export complet" : "mise a jour") << " (salissure " << hex << ") : "
                         << ed.msgs.size() << " message(s) en " << ms << " ms");
            }
        }
        if (!ed.msgs.empty()) {
            send("{\"op\":\"begin\"}", std::vector<char>(), "begin");
            for (size_t i = 0; i < ed.msgs.size(); ++i) {
                if (full || attr_b(obj(), "log_messages", false)) LLOG(m_name << " :   " << ed.what[i]);
                send(ed.msgs[i].first, std::move(ed.msgs[i].second), ed.what[i]);
            }
            send("{\"op\":\"end\"}", std::vector<char>(), "end");
            m_final_done_sig.clear();      // la scene a change : le dernier final ne vaut plus
        }
        m_exported = true;
        m_settings_dirty = false;
        {
            std::lock_guard<std::mutex> l(m_aov_mutex);
            m_canvas_aovs = aovs;
        }
        // Seuls les appels en pleine qualite decident du mode de rendu (un
        // apercu reduit pendant un rendu final renverrait sinon le serveur en
        // interactif -- mesure, banc --batch).
        if (!full_quality) return settings;
        const std::string rh = render_header(settings, aovs, final_mode);
        // Etude mega-scenes n. 1 : en batch, une salissure juste apres le 1er
        // rendu redemandait l'image, et chaque demande relancait un final
        // complet (chaque image rendue deux fois). Si rien n'a ete envoye et que
        // le dernier final, au meme en-tete, est alle jusqu'a done : on rend
        // l'image deja la.
        if (blocking && rh == m_final_done_sig && m_link.peek_frame() > 0) {
            LLOG(m_name << " : rendu final deja fait pour cette scene et ces reglages, image reprise telle quelle");
            return settings;
        }
        if (rh != m_render_sig || blocking) {
            m_render_sig = rh;
            m_server_aovs = aovs;
            const LuxStatus st = m_link.status();
            m_errors_at_render = st.error_count;
            m_frame_at_render = m_link.peek_frame();
            send(rh, std::vector<char>(), "render");
            m_final_requested = blocking;
            LLOG(m_name << " : " << rh << " [reglages : " << settings.source << "]");
        }
        return settings;
    }

    // Un groupe `lux_*` absent du registre. Mesure (banc --aov, LayerLuxSimple) :
    // ceux que RendererLux declare dans on_register_module n'y sont plus au
    // rendu ; seul son cb_get_aovs (appele par l'AOV Editor) les redeclare.
    // Meme declaration, depuis la meme table (luxcore_aov_table.h), donc rien
    // ne differe selon qui declare le premier.
    void declare_group(OfChannelManager& cm, const std::string& group) {
        for (unsigned i = 0; i < LUX_AOV_COUNT; ++i) {
            const LuxAovDesc& d = LUX_AOVS[i];
            if (group != d.group || d.factory) continue;
            CoreVector<CoreString> comps;
            std::string cur;
            for (const char *p = d.components;; ++p) {
                if (*p == ',' || *p == 0) { if (!cur.empty()) comps.add(cur.c_str()); cur.clear(); if (!*p) break; }
                else cur += *p;
            }
            cm.add_layer(d.group, comps, (OfChannelManager::AovBlendingMode)d.blending,
                         (OfChannelManager::AovFilteringMode)d.filtering,
                         (OfChannelManager::AovVisualHintMode)d.visual_hint,
                         d.description, 0, d.bit_depth, 2 /* BIT_TYPE_FLOAT */);
            LLOG(m_name << " : groupe d'AOV " << group << " declare (" << (d.bit_depth == 2 ? "16" : "32") << " bits)");
        }
    }

    // Remplit les canaux AOV du canvas depuis la memoire partagee. Nom des
    // canaux : celui du registre (get_channel_names), jamais reconstruit.
    void fill_aovs(ImageMap *map, const GMathVec4i& window, const std::vector<AovReq>& aovs, const std::vector<float>& beauty) {
        if (aovs.empty()) return;
        OfChannelManager& cm = obj()->get_channel_manager();            // of_item.h:356
        const size_t npx = (size_t)window[2] * window[3];
        std::vector<float> zero(npx, 0.0f), planes;
        for (const AovReq& a : aovs) {
            CoreVector<CoreString> names;
            if (!cm.layer_exists(CoreString(a.group.c_str()))) declare_group(cm, a.group);
            if (cm.layer_exists(CoreString(a.group.c_str()))) cm.get_channel_names(CoreString(a.group.c_str()), names);
            if (names.get_count() == 0) {
                warn_once("nogroup:" + a.group, "groupe d'AOV " + a.group + " absent du registre (luxcore_renderer.dll non charge ?) : AOV non ecrit");
                continue;
            }
            unsigned ch = 0;
            const bool have = m_link.read_aov(a.label(), window[2], window[3], planes, ch);
            if (!have) warn_once("noaov:" + a.label(), "AOV " + a.label() + " pas encore publie par le serveur : canaux a zero");
            for (unsigned c = 0; c < names.get_count(); ++c) {
                const std::string cname = str(names[c]);
                ImageMapChannel *chn = map->get_channel_by_name(names[c]);
                if (!chn) chn = map->add_channel(names[c], ImagePixel::BIT_DEPTH_32, ImagePixel::BIT_TYPE_FLOAT);   // image_map.h:64
                if (!chn) { warn_once("addch:" + cname, "canal " + cname + " impossible a creer"); continue; }
                const float *src = zero.data();
                if (have && c < ch) src = planes.data() + (size_t)c * npx;
                else if (cname.size() > 6 && cname.compare(cname.size() - 6, 6, ".alpha") == 0 && beauty.size() >= 4 * npx)
                    src = beauty.data() + 3 * npx;   // albedo.alpha : l'alpha du beauty
                chn->fill_tiles(src, window);                                   // image_map_channel.h:117
            }
        }
    }
};

// ---------------------------------------------------------------------------
// cb_get_image, commun aux deux classes
// ---------------------------------------------------------------------------

template <class M>
const ImageCanvas *lux_get_image(OfObject& object, const ModuleImageQuality::Level& quality, const GMathVec4f *)
{
    M *m = (M *)object.get_module();
    if (!m || m->m_destroying.load()) return &ImageCanvas::get_no_image();
    struct Busy { std::atomic<int>& n; Busy(std::atomic<int>& c) : n(c) { ++n; } ~Busy() { --n; } } busy(m->m_busy);
    m->m_armed = true;
    const int w = (int)m->get_width(), h = (int)m->get_height();   // module_layer.h:65-67
    if (w <= 0 || h <= 0) return &ImageCanvas::get_no_image();

    // Rendu final BLOQUANT (docs/clarisse-render-aov.md §1.3) : en mode Final,
    // et hors interface (cnode, Render Manager en batch). Les bancs cnode qui
    // veulent l'interactif le demandent par CLARISSE_LUX_CNODE_INTERACTIVE.
    const bool gui = lux_app_type(object.get_application()) == AppBase::TYPE_GUI;
    const bool full_q = quality == ModuleImageQuality::QUALITY_FULL;
    const bool blocking = full_q && (attr_l(&object, "render_mode", 0) == 1 || (!gui && !getenv("CLARISSE_LUX_CNODE_INTERACTIVE")));
    if (full_q) m->m_final_mode = blocking;
    const LuxSettings settings = m->update_server(w, h, blocking, full_q);
    // Releve APRES la synchronisation : un changement de resolution recree la
    // memoire partagee, dont les numeros d'image repartent de 1.
    const unsigned long long frame_before = m->m_link.peek_frame();
    bool final_ok = true;
    if (blocking) {
        if (!m->m_link.server_started() || m->m_no_camera) final_ok = false;
        else if (m->m_final_requested) {
            final_ok = m->wait_final(object.get_application(), frame_before, gui, settings);
            if (final_ok) {
                std::lock_guard<std::mutex> l(m->m_sync_mutex);
                m->m_final_done_sig = m->m_render_sig;
            }
        }
    }
    // Revue L-5 : en rendu final bloquant (batch, Render Manager), un echec ne
    // doit pas produire un fichier qui a l'air reussi (image de texte, image
    // partielle, image d'un mapping abandonne) : pas d'image, et le Log dit
    // pourquoi. En interface (mode Final), le message reste dans l'image.
    if (blocking && !final_ok && !gui) {
        LERR(m->m_name << " : rendu final en echec (" << (m->m_no_camera ? std::string("aucune camera active") : m->state_text())
                       << ") : aucune image rendue pour cette frame");
        return &ImageCanvas::get_no_image();
    }

    std::vector<AovReq> aovs;
    {
        std::lock_guard<std::mutex> l(m->m_aov_mutex);
        aovs = m->m_canvas_aovs;
    }
    std::string chan_sig = aov_list_sig(aovs);

    std::lock_guard<std::mutex> lock(m->m_canvas_mutex);
    ImageCanvas *& canvas = m->m_canvases[quality];
    // Canvas recree quand la taille ou la liste des AOV change (les canaux
    // retires disparaissent ainsi de l'image et de l'EXR).
    if (!canvas || (int)canvas->get_width() != w || (int)canvas->get_height() != h || m->m_canvas_channels[quality] != chan_sig) {
        // Revue L-11 (hypothese : Clarisse lit-elle encore l'ancien canvas ?) :
        // il est garde un appel de plus avant d'etre libere.
        delete m->m_retired[quality];
        m->m_retired[quality] = canvas;
        canvas = new ImageCanvas((unsigned)w, (unsigned)h, 4u);   // image_canvas.h:37
        if (!canvas->get_image()) {
            const GMathVec4i full(0, 0, w, h);
            canvas->create_image(&full);
        }
        m->m_canvas_channels[quality] = chan_sig;
    }
    ImageMap *map = canvas->get_image();                           // image_canvas.h:169
    const GMathVec4i window = canvas->get_visible_window();
    if (!map || window[2] <= 0 || window[3] <= 0) return &ImageCanvas::get_no_image();
    std::vector<float> buffer;
    unsigned long long frame = 0;
    unsigned spp = 0, flags = 0;
    bool image_ok = false;
    static const float bg[3] = { 0.02f, 0.02f, 0.025f }, fg[3] = { 0.85f, 0.85f, 0.85f };
    if (m->m_no_camera) {
        std::vector<std::string> lines;
        lines.push_back("LuxCore (" + class_name(&object) + ")");
        lines.push_back("");
        lines.push_back("Aucune camera active : choisir l'attribut Active Camera du layer.");
        luxfont::draw(buffer, window[2], window[3], lines, bg, fg);
    } else if (m->server_error_since_render()) {
        // Etude mega-scenes n. 4 : le serveur a refuse le rendu (scene trop
        // grande, GPU absent...) : le dire dans l'image plutot que montrer
        // l'image d'avant.
        luxfont::draw(buffer, window[2], window[3], m->message_lines(), bg, fg);
    } else if (!m->m_link.read_image(buffer, window[2], window[3], LUX_FLIP_ROWS, frame, spp, flags)) {
        // Pas encore d'image LuxCore : l'etat est ecrit dans l'image.
        luxfont::draw(buffer, window[2], window[3], m->message_lines(), bg, fg);
    } else {
        image_ok = true;
    }
    map->fill_from_buffer_rgba(window, buffer.data());              // image_map.h:256
    if (image_ok) m->fill_aovs(map, window, aovs, buffer);
    if (full_q && (frame <= 1 || frame % 50 == 0 || blocking)) {
        LLOG(m->m_name << " : get_image " << w << "x" << h << ", image " << frame << ", " << spp << " spp, drapeaux "
                 << flags << (aovs.empty() ? std::string() : ", AOV " + chan_sig));
    }
    return canvas;
}

#endif
