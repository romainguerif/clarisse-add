// LayerProbe -- sonde de rendu interactif.
//
// Question tranchee : un layer custom peut-il servir de fenetre a un moteur de
// rendu EXTERNE (le futur LuxCore, dans un autre processus) dans l'Image View
// de Clarisse ? Il faut deux choses :
//
//   (a) que l'image se rafraichisse toute seule pendant qu'elle converge ;
//   (b) que le layer sache quand la scene change, pour relancer le moteur.
//
// Aucun moteur ici. Un fil de fond (FakeEngine) en joue le role : il
// accumule des passes bruitees d'un motif fixe, exactement comme un path
// tracer progressif accumule ses echantillons. Le bruit decroit en
// 1/sqrt(passes). Le motif porte un disque dont la position suit la
// translation de `watched_object` : deplacer l'objet doit deplacer le disque.
//
// Deux voies de rafraichissement, au choix par `refresh_mode` :
//
//   0  PROGRESSIF DANS L'EVALUATION -- la voie du Layer 3D. cb_get_image
//      ecrit directement dans l'image pyramide du layer (celle que
//      prepare_source_image a creee) et appelle update_region a chaque passe,
//      jusqu'a convergence. Clarisse reconnait ce cas : si le pointeur rendu
//      EST le canvas de la pyramide, il ne recopie rien (desassemblage de
//      ModuleLayer::prepare_source_image, ix_module.dll RVA 0x11ACA3).
//
//   1  REEVALUATION A CHAQUE PASSE -- cb_get_image rend tout de suite l'etat
//      courant ; un minuteur de l'application (AppBase::add_timer, rearme par
//      repeat_timer dans son callback, fil
//      principal) resalit la source du layer (ModuleLayer::dirty_layer) et
//      l'objet (OfObject::propagate_dirtiness) a chaque
//      nouvelle passe, et l'Image View redemande l'image.
//
// Aucune de ces API n'est inventee : chaque appel est dans un en-tete du SDK
// reconstruit, voir docs/rendu-interactif.md pour les fichiers:lignes.

#include <dso_export.h>
#include <of_app.h>
#include <of_object_factory.h>
#include <of_object.h>
#include <of_attr.h>
#include <app_base.h>
#include <module_layer_scene.h>
#include <module_image.h>
#include <image_canvas.h>
#include <image_handle.h>
#include <image_map.h>
#include <core_log.h>

#include <layer_probe.cma>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <math.h>
#include <stdio.h>
#include <mutex>
#include <thread>
#include <vector>

// GetProcAddress sans <windows.h> : ses macros (min, max, ERROR...) se
// battent avec les en-tetes de Clarisse. Le nom suffit a l'edition de liens,
// kernel32.lib est implicite.
extern "C" __declspec(dllimport) void *__stdcall GetModuleHandleA(const char *name);
extern "C" __declspec(dllimport) void *__stdcall GetProcAddress(void *module, const char *name);

#define PROBE "[LayerProbe] "
static const unsigned TIMER_MS = 50;

// ---------------------------------------------------------------------------
// Journal fichier, independant de la fenetre Log : une ligne, un fflush. Au
// prochain plantage de Clarisse, la derniere ligne dit ou l'on en etait.
// %APPDATA%\Isotropix\Clarisse\layer_probe.log
// ---------------------------------------------------------------------------

#include <sstream>
#include <string>
#include <stdlib.h>
#include <time.h>

static std::ostream& operator<<(std::ostream& o, const CoreString& s) { return o << s.get_data(); }

static void probe_file(const char *level, const std::string& line)
{
    static std::mutex file_mutex;
    std::lock_guard<std::mutex> lock(file_mutex);
    const char *appdata = getenv("APPDATA");
    if (!appdata) { static bool said = false; if (!said) { said = true; LOG_WARNING(PROBE "journal fichier : APPDATA absent"); } return; }
    const std::string path = std::string(appdata) + "/Isotropix/Clarisse/layer_probe.log";
    FILE *f = fopen(path.c_str(), "a");
    if (!f) { static bool said2 = false; if (!said2) { said2 = true; LOG_WARNING(PROBE "journal fichier : ouverture impossible de " << path.c_str()); } return; }
    char stamp[32];
    const time_t now = time(0);
    strftime(stamp, sizeof(stamp), "%Y-%m-%d %H:%M:%S", localtime(&now));
    fprintf(f, "%s %s %s\n", stamp, level, line.c_str());
    fflush(f);
    fclose(f);
}

#define PLOG(msg)  do { std::ostringstream _s; _s << msg; const std::string _l = _s.str(); \
                        LOG_INFO(PROBE << _l.c_str()); probe_file("INFO", _l); } while (0)
#define PWARN(msg) do { std::ostringstream _s; _s << msg; const std::string _l = _s.str(); \
                        LOG_WARNING(PROBE << _l.c_str()); probe_file("WARN", _l); } while (0)

// ---------------------------------------------------------------------------
// Le faux moteur externe.
// ---------------------------------------------------------------------------

struct EngineConfig {
    int width = 0, height = 0;
    int max_passes = 64;
    int delay_ms = 100;
    float disk_x = 0.5f, disk_y = 0.5f;   // centre du disque, en fraction d'image
    unsigned scene_generation = 0;        // change a chaque changement de scene

    bool operator!=(const EngineConfig& o) const {
        return width != o.width || height != o.height || max_passes != o.max_passes
            || delay_ms != o.delay_ms || disk_x != o.disk_x || disk_y != o.disk_y
            || scene_generation != o.scene_generation;
    }
};

class FakeEngine {
public:
    FakeEngine() {}
    ~FakeEngine() { stop(); }

    // Pose la configuration. Toute difference relance le rendu de zero, comme
    // le ferait un vrai moteur a qui l'on pousse une scene modifiee.
    // Rend vrai si le rendu a ete relance.
    bool configure(const EngineConfig& cfg) {
        std::unique_lock<std::mutex> lock(m_mutex);
        if (!m_thread.joinable()) {
            m_thread = std::thread(&FakeEngine::run, this);
        }
        if (!m_configured || cfg != m_cfg) {
            m_cfg = cfg;
            m_configured = true;
            restart_locked();
            return true;
        }
        return false;
    }

    void stop() {
        {
            std::unique_lock<std::mutex> lock(m_mutex);
            m_quit = true;
        }
        m_cv.notify_all();
        if (m_thread.joinable()) m_thread.join();
    }

    int passes() const { std::unique_lock<std::mutex> l(m_mutex); return m_passes; }
    unsigned run_id() const { std::unique_lock<std::mutex> l(m_mutex); return m_run_id; }
    int max_passes() const { std::unique_lock<std::mutex> l(m_mutex); return m_cfg.max_passes; }

    // Attend qu'une passe plus recente que `seen` soit disponible.
    void wait_new_pass(unsigned run, int seen, int timeout_ms) const {
        std::unique_lock<std::mutex> lock(m_mutex);
        m_cv.wait_for(lock, std::chrono::milliseconds(timeout_ms), [&] {
            return m_quit || m_run_id != run || m_passes > seen;
        });
    }

    // Copie l'image courante, reechantillonnee au plus proche a dw x dh, en
    // plans separes R, G, B, A -- le format de ImageMap::fill_from_buffer_rgba.
    // Rend aussi l'ecart RMS au motif sans bruit : c'est la preuve chiffree
    // que l'image s'affine.
    void snapshot(std::vector<float>& out, int dw, int dh,
                  int& pass, unsigned& run, double& rms) const {
        std::unique_lock<std::mutex> lock(m_mutex);
        const size_t n = (size_t)dw * dh;
        out.assign(n * 4, 0.0f);
        pass = m_passes;
        run = m_run_id;
        rms = 0.0;
        const int sw = m_cfg.width, sh = m_cfg.height;
        if (m_passes == 0 || sw <= 0 || sh <= 0 || m_accum.empty()) return;
        const float inv = 1.0f / (float)m_passes;
        const size_t sn = (size_t)sw * sh;
        double err = 0.0;
        for (int y = 0; y < dh; ++y) {
            const int sy = (int)(((long long)y * sh) / dh);
            for (int x = 0; x < dw; ++x) {
                const int sx = (int)(((long long)x * sw) / dw);
                const size_t s = (size_t)sy * sw + sx, d = (size_t)y * dw + x;
                for (int c = 0; c < 3; ++c) {
                    const float v = m_accum[c * sn + s] * inv;
                    out[c * n + d] = v;
                    const double e = v - m_base[c * sn + s];
                    err += e * e;
                }
                out[3 * n + d] = 1.0f;
            }
        }
        rms = sqrt(err / (double)(n * 3));
    }

private:
    void restart_locked() {
        const size_t sn = (size_t)m_cfg.width * m_cfg.height;
        m_accum.assign(sn * 3, 0.0f);
        m_base.assign(sn * 3, 0.0f);
        build_base();
        m_passes = 0;
        ++m_run_id;
        m_cv.notify_all();
    }

    // Le motif « vrai » : un degrade dont la teinte change a chaque changement
    // de scene, un damier, et le disque qui suit l'objet observe.
    void build_base() {
        const int w = m_cfg.width, h = m_cfg.height;
        const size_t sn = (size_t)w * h;
        const float hue = 0.37f * (float)(m_cfg.scene_generation % 16);
        const float tint[3] = { 0.5f + 0.5f * cosf(hue),
                                0.5f + 0.5f * cosf(hue + 2.094f),
                                0.5f + 0.5f * cosf(hue + 4.189f) };
        const float cx = m_cfg.disk_x * w, cy = m_cfg.disk_y * h;
        const float r = 0.18f * (float)(w < h ? w : h);
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                const size_t i = (size_t)y * w + x;
                const float u = (float)x / (float)(w > 1 ? w - 1 : 1);
                const float checker = (((x / 16) + (y / 16)) & 1) ? 0.08f : 0.0f;
                const float dx = x - cx, dy = y - cy;
                const bool disk = dx * dx + dy * dy < r * r;
                for (int c = 0; c < 3; ++c) {
                    float v = (0.15f + 0.6f * u) * tint[c] + checker;
                    if (disk) v = (c == 0) ? 1.0f : (c == 1 ? 0.85f : 0.2f);
                    m_base[c * sn + i] = v;
                }
            }
        }
    }

    void run() {
        std::vector<float> sample;
        unsigned state = 0x9E3779B9u;
        for (;;) {
            EngineConfig cfg;
            unsigned run;
            std::vector<float> base;
            {
                std::unique_lock<std::mutex> lock(m_mutex);
                m_cv.wait(lock, [&] {
                    return m_quit || (m_configured && m_passes < m_cfg.max_passes);
                });
                if (m_quit) return;
                cfg = m_cfg;
                run = m_run_id;
                base = m_base;   // copie : le rendu de la passe se fait hors verrou
            }
            // Une passe : le motif plus un bruit fort, centre.
            const size_t total = base.size();
            sample.resize(total);
            for (size_t i = 0; i < total; ++i) {
                state ^= state << 13; state ^= state >> 17; state ^= state << 5;
                const float noise = ((state & 0xFFFFFF) / 16777215.0f - 0.5f) * 1.6f;
                sample[i] = base[i] + noise;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(cfg.delay_ms));
            {
                std::unique_lock<std::mutex> lock(m_mutex);
                if (m_quit) return;
                if (run != m_run_id || m_accum.size() != total) continue;   // relance pendant la passe
                for (size_t i = 0; i < total; ++i) m_accum[i] += sample[i];
                ++m_passes;
            }
            m_cv.notify_all();
        }
    }

    mutable std::mutex m_mutex;
    mutable std::condition_variable m_cv;
    std::thread m_thread;
    bool m_quit = false;
    bool m_configured = false;
    EngineConfig m_cfg;
    std::vector<float> m_accum, m_base;
    int m_passes = 0;
    unsigned m_run_id = 0;
};

// ---------------------------------------------------------------------------
// L'image pyramide du layer.
//
// ModuleLayer::get_pyramid_source_image est ecrite INLINE dans l'en-tete
// reconstruit (module_layer.h:158) : compilee ici, elle lirait m_source_pyramid
// a l'offset que NOTRE en-tete calcule, sans garantie qu'il soit le bon. Mais
// elle est aussi exportee par ix_module.dll (RVA 0xCB160) : on appelle donc
// le vrai corps, celui de Clarisse.
// ---------------------------------------------------------------------------

typedef ImageHandle *(*PyramidFn)(const ModuleLayer *, const ModuleImageQuality::Level&);

static PyramidFn pyramid_fn()
{
    static PyramidFn fn = 0;
    static bool looked = false;
    if (!looked) {
        looked = true;
        void *dll = GetModuleHandleA("ix_module.dll");
        if (dll) {
            fn = (PyramidFn)GetProcAddress(dll,
                "?get_pyramid_source_image@ModuleLayer@@QEBAPEAVImageHandle@@"
                "AEBW4Level@ModuleImageQuality@@@Z");
        }
        if (!fn) PWARN("get_pyramid_source_image introuvable dans ix_module.dll");
    }
    return fn;
}

// ---------------------------------------------------------------------------
// AppBase::get_type vit dans ix_app_base.dll, que build.py ne lie pas. Plutot
// que d'elargir la liste des bibliotheques de tous les modules pour un seul
// appel, on va chercher le symbole exporte. Rend -1 si introuvable.
typedef const AppBase::Type& (*AppTypeFn)(const AppBase *);

static int app_type(const AppBase& app)
{
    static AppTypeFn fn = 0;
    static bool looked = false;
    if (!looked) {
        looked = true;
        void *dll = GetModuleHandleA("ix_app_base.dll");
        if (dll) fn = (AppTypeFn)GetProcAddress(dll, "?get_type@AppBase@@QEBAAEBW4Type@1@XZ");
        if (!fn) PWARN("AppBase::get_type introuvable dans ix_app_base.dll");
    }
    return fn ? (int)fn(&app) : -1;
}

// Le module.
// ---------------------------------------------------------------------------

class LayerProbeModule : public ModuleLayerScene {
public:
    LayerProbeModule() : ModuleLayerScene() {}

    ~LayerProbeModule() override {
        if (m_timer_on && get_object()) {
            get_object()->get_application().remove_timer(&LayerProbeModule::on_timer, this);
        }
        m_engine.stop();
        for (int q = 0; q < ModuleImageQuality::QUALITY_COUNT; ++q) delete m_canvases[q];
    }

    FakeEngine m_engine;
    std::atomic<unsigned> m_scene_generation{0};
    std::atomic<unsigned> m_changes_seen{0};
    // Faux tant que l'image n'a jamais ete demandee : la creation d'un layer
    // declenche une rafale de on_attribute_change (un par attribut, sans le
    // drapeau DESERIALIZE), sans interet pour la sonde.
    std::atomic<bool> m_armed{false};
    std::mutex m_canvas_mutex;
    ImageCanvas *m_canvases[ModuleImageQuality::QUALITY_COUNT] = {};

    // Etat du minuteur (fil principal seulement).
    bool m_timer_on = false;
    bool m_self_dirtying = false;
    unsigned m_shown_run = 0;
    int m_shown_pass = -1;
    unsigned m_ticks = 0, m_redirties = 0;

    long attr_long(const char *name, long fallback) const {
        const OfAttr *a = get_object()->get_attribute(name);
        return a ? a->get_long() : fallback;
    }

    // Le minuteur : fil principal, donc libre de toucher au graphe d'objets.
    //
    // add_timer pose un minuteur A UN COUP. Pour qu'il revienne, le callback
    // doit se reprogrammer lui-meme par repeat_timer -- la semantique de
    // Fl::add_timeout / Fl::repeat_timeout (FLTK, sur lequel repose
    // l'interface). Mesure : repeat_timer appele une seule fois hors callback
    // ne donne qu'un seul tic.
    static void on_timer(void *data) {
        LayerProbeModule *self = (LayerProbeModule *)data;
        ++self->m_ticks;
        self->get_object()->get_application().repeat_timer(TIMER_MS, &LayerProbeModule::on_timer, self);
        if (self->m_ticks == 1) PLOG(self->get_object_name() << " : premier tic du minuteur");
        if (self->attr_long("refresh_mode", 1) != 1) return;
        const unsigned run = self->m_engine.run_id();
        const int pass = self->m_engine.passes();
        if (pass <= 0 || (run == self->m_shown_run && pass == self->m_shown_pass)) return;
        self->m_shown_run = run;
        self->m_shown_pass = pass;
        ++self->m_redirties;
        // Deux gestes, mesures necessaires tous les deux :
        //  - dirty_layer(true) salit la pyramide SOURCE du layer. Sans lui,
        //    l'image se recompose a partir de l'ancienne source et cb_get_image
        //    n'est jamais rappele ("Computed in 0.001s").
        //  - propagate_dirtiness pousse la salissure dans le graphe : l'image
        //    parente et ses vues apprennent que quelque chose a change. On lui
        //    passe un VRAI attribut : avec attr nul, on_attribute_change recoit
        //    une reference nulle et cnode meurt sans un mot (mesure).
        self->m_self_dirtying = true;
        self->ModuleLayer::dirty_layer(true);
        OfAttr *carrier = self->get_object()->get_attribute("refresh_mode");
        self->get_object()->propagate_dirtiness(OfAttr::DIRTINESS_IMAGE, OfAttr::DIRTINESS_FLAG_NONE, carrier);
        self->m_self_dirtying = false;
        const int max = self->m_engine.max_passes();
        if (pass == 1 || pass == max || (pass % 8) == 0) {
            PLOG(self->get_object_name() << " : minuteur, passe " << pass << "/" << max
                     << " -> layer resali (" << self->m_redirties << " fois, "
                     << self->m_ticks << " tics)");
        }
    }

protected:
    void module_constructor(OfObject& object) override {
        ModuleLayerScene::module_constructor(object);
        // Le minuteur vit tant que le module vit. 50 ms : assez fin pour suivre
        // un moteur rapide, assez lache pour ne rien couter quand rien ne bouge.
        object.get_application().add_timer(TIMER_MS, &LayerProbeModule::on_timer, this);
        m_timer_on = true;
        PLOG(object.get_full_name() << " : module construit, minuteur pose (50 ms)");
    }

    void on_attribute_change(const OfAttr& attr, int& dirtiness, const int& dirtiness_flags) override {
        if (m_self_dirtying) {   // notre propre resalissure (minuteur) : rien a journaliser
            ModuleLayerScene::on_attribute_change(attr, dirtiness, dirtiness_flags);
            return;
        }
        const bool deserialize = (dirtiness_flags & OfAttr::DIRTINESS_FLAG_DESERIALIZE) != 0;
        const CoreString name = attr.get_name();
        const bool quiet = name == "log_changes";
        if (!deserialize && !quiet && dirtiness != OfAttr::DIRTINESS_NONE) {
            const unsigned n = ++m_changes_seen;
            ++m_scene_generation;     // la boucle progressive s'arrete, le moteur repart
            // ModuleLayer ne salit pas sa source pour les attributs qu'il ne
            // connait pas (mesure : changer max_passes recomposait l'ancienne
            // image sans rappeler cb_get_image). On le fait nous-memes.
            if (m_armed) ModuleLayer::dirty_layer(true);
            if (m_armed && attr_long("log_changes", 1)) {
                const char *source = "";
                if (attr.get_type() == OfAttr::TYPE_REFERENCE) {
                    OfObject *target = attr.get_object();
                    if (target) source = target->get_full_name().get_data();
                }
                char hex[64];
                snprintf(hex, sizeof(hex), " salissure=0x%x drapeaux=0x%x", dirtiness, dirtiness_flags);
                PLOG(get_object_name() << " : changement #" << n
                         << " attribut '" << name << "'"
                         << (*source ? " -> " : "") << source << hex
                         << " -> le moteur repart de zero");
            }
        }
        ModuleLayerScene::on_attribute_change(attr, dirtiness, dirtiness_flags);
    }

    void on_geometries_change(const OfAttr& attr, int& dirtiness, const int& dirtiness_flags) override {
        if (m_armed && attr_long("log_changes", 1) && !(dirtiness_flags & OfAttr::DIRTINESS_FLAG_DESERIALIZE)) {
            PLOG(get_object_name() << " : on_geometries_change '" << attr.get_name()
                     << "' salissure=" << dirtiness);
        }
        ModuleLayerScene::on_geometries_change(attr, dirtiness, dirtiness_flags);
    }
};

// ---------------------------------------------------------------------------
// Callbacks.
// ---------------------------------------------------------------------------

IX_BEGIN_DECLARE_MODULE_CALLBACKS(LayerProbe, ModuleLayerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static const ImageCanvas *get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                        const GMathVec4f *region);
IX_END_DECLARE_MODULE_CALLBACKS(LayerProbe)

IX_BEGIN_EXTERN_C

DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(LayerProbe);
    new_classes.add(new_class);

    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
    // module_layer.h:44-45 -- l'unique point d'entree d'un layer.
    // ModuleLayer::get_source_image n'est qu'un saut vers ce callback
    // (ix_module.dll RVA 0x119470 : jmp [callbacks+0x170]).
    module_callbacks->cb_get_image = IX_MODULE_CLBK::get_image;
}

IX_END_EXTERN_C

OfModule *
IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    LayerProbeModule *module = new LayerProbeModule();
    module->set_object(object);   // sans ca, plantage (docs/sdk-clarisse.md §3)
    return module;
}

bool
IX_MODULE_CLBK::destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl)
{
    delete impl;
    return true;
}

// Lit la configuration du moteur dans les attributs. Appele dans le fil
// d'evaluation, comme tout module qui lit ses attributs pour calculer.
static EngineConfig read_config(LayerProbeModule& m)
{
    EngineConfig cfg;
    cfg.width = (int)m.get_width();
    cfg.height = (int)m.get_height();
    cfg.max_passes = (int)m.attr_long("max_passes", 64);
    cfg.delay_ms = (int)m.attr_long("pass_delay_ms", 100);
    cfg.scene_generation = m.m_scene_generation.load();
    const OfAttr *watched = m.get_object()->get_attribute("watched_object");
    OfObject *target = watched ? watched->get_object() : 0;
    if (target) {
        const OfAttr *t = target->get_attribute("translate");
        if (t) {
            // Une unite de deplacement = un quart d'image. Le signe de Y est
            // inverse : en haut dans la scene, en haut dans l'image.
            cfg.disk_x = 0.5f + 0.25f * (float)t->get_double(0);
            cfg.disk_y = 0.5f - 0.25f * (float)t->get_double(1);
        }
    }
    return cfg;
}

// Ecrit l'image courante du moteur dans un canvas, a sa taille.
static bool fill_canvas(LayerProbeModule& m, ImageCanvas& canvas, int& pass, unsigned& run, double& rms)
{
    ImageMap *map = canvas.get_image();
    const GMathVec4i window = canvas.get_visible_window();
    if (!map || window[2] <= 0 || window[3] <= 0) return false;
    std::vector<float> buffer;
    m.m_engine.snapshot(buffer, window[2], window[3], pass, run, rms);
    map->fill_from_buffer_rgba(window, buffer.data());
    return true;
}

const ImageCanvas *
IX_MODULE_CLBK::get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                          const GMathVec4f *region)
{
    LayerProbeModule *m = (LayerProbeModule *)object.get_module();
    if (!m) return &ImageCanvas::get_no_image();

    m->m_armed = true;
    const EngineConfig cfg = read_config(*m);
    if (cfg.width <= 0 || cfg.height <= 0) return &ImageCanvas::get_no_image();
    if (m->m_engine.configure(cfg)) {
        PLOG(m->get_object_name() << " : moteur (re)lance " << cfg.width << "x"
                 << cfg.height << ", " << cfg.max_passes << " passes de " << cfg.delay_ms
                 << " ms, disque en (" << cfg.disk_x << ", " << cfg.disk_y << ")");
    }

    const long mode = m->attr_long("refresh_mode", 1);
    const char *qname = ModuleImageQuality::get_quality_name(quality);
    if (quality == ModuleImageQuality::QUALITY_FULL) PLOG(m->get_object_name() << " : get_image " << qname << " mode " << mode
             << " (tics du minuteur jusqu'ici : " << m->m_ticks << ")");

    // --- Voie 0 : progressif dans l'evaluation, sur la qualite pleine. ----
    // Les qualites reduites rendent l'etat courant tout de suite : bloquer sur
    // elles retarderait la pleine resolution d'autant.
    if (mode == 0 && quality == ModuleImageQuality::QUALITY_FULL) {
        PyramidFn fn = pyramid_fn();
        ImageHandle *handle = fn ? fn(m, quality) : 0;
        ImageCanvas *canvas = handle ? **handle : 0;
        if (canvas && canvas->get_image()) {
            const unsigned generation = m->m_scene_generation.load();
            const unsigned run = m->m_engine.run_id();
            const GMathVec4i window = canvas->get_visible_window();
            AppBase& app = object.get_application();
            // Le protocole du Layer 3D, lu dans les imports de layer_builtin.dll :
            // get_pyramid_source_image, start_progress, (bucket_render_start/end,
            // non utilises ici : pur surlignage, inutile au test),
            // update_region, stop_progress. Les trois appels de progression ne
            // valent qu'en interface graphique : ModuleLayer::start_progress ne
            // fait rien hors TYPE_GUI, et ModuleImage::update_region dereference
            // alors un ImageProgress nul (ix_module.dll RVA 0x109503 -> 0xCF410).
            // Dans cnode (TYPE_PROCESS), update_region plante : mesure du
            // 2026-12-02. D'ou la garde.
            const bool gui = app_type(app) == AppBase::TYPE_GUI;
            int pass = 0, shown = 0;
            unsigned got_run = 0;
            double rms = 0.0, first_rms = -1.0;
            const auto start = std::chrono::steady_clock::now();
            PLOG(m->get_object_name() << " : evaluation progressive " << qname << " "
                     << window[2] << "x" << window[3] << " dans le canvas de la pyramide"
                     << (gui ? " (interface : update_region actif)" : " (sans interface : update_region saute)"));
            if (gui) m->start_progress(quality);
            for (;;) {
                m->m_engine.wait_new_pass(run, shown, 250);
                if (m->m_scene_generation.load() != generation || m->m_engine.run_id() != run) {
                    PLOG(m->get_object_name() << " : scene changee pendant l'evaluation, abandon a la passe " << shown);
                    break;
                }
                if (app.must_stop_evaluation() || app.is_evaluation_interrupted()) {
                    PLOG(m->get_object_name() << " : evaluation interrompue par Clarisse a la passe " << shown);
                    break;
                }
                if (m->m_engine.passes() <= shown) continue;
                fill_canvas(*m, *canvas, pass, got_run, rms);
                if (first_rms < 0.0) first_rms = rms;
                shown = pass;
                if (gui) {
                    // update_region PAR TUILE DE 64x64 AU PLUS, jamais l'image
                    // entiere. L'Image View recoit chaque region signalee et la
                    // televerse en texture ; pour son masque de couverture elle
                    // passe a glTexSubImage2D un tampon de PILE de 4096 octets
                    // (memset 0xFF, 0x1000) en lui annoncant w*h octets
                    // (widget_image_view.dll RVA 0x713DC / 0x7154D). Une region
                    // de plus de 4096 pixels fait lire le pilote au-dela de la
                    // pile : c'est le plantage de clarisse.exe du 2026-12-02
                    // (glTexSubImage2D <- widget_image_view+0x71553), a la
                    // premiere passe affichee. Le Layer 3D ne le voit jamais :
                    // ses buckets font 64x64.
                    const int T = 64;
                    int tiles = 0;
                    if (pass == 1) PLOG(m->get_object_name() << " : premiere passe, update_region en tuiles de " << T << " px");
                    for (int ty = 0; ty < window[3]; ty += T) {
                        for (int tx = 0; tx < window[2]; tx += T) {
                            const GMathVec4i tile(window[0] + tx, window[1] + ty,
                                                  (window[2] - tx < T) ? window[2] - tx : T,
                                                  (window[3] - ty < T) ? window[3] - ty : T);
                            m->update_region(tile, true, (float)pass / (float)cfg.max_passes);
                            ++tiles;
                        }
                    }
                    if (pass == 1) PLOG(m->get_object_name() << " : premiere passe signalee (" << tiles << " tuiles)");
                }
                if (pass == 1 || pass >= cfg.max_passes || (pass % 8) == 0) {
                    PLOG(m->get_object_name() << " : passe " << pass << "/" << cfg.max_passes
                             << " ecrite, bruit RMS " << rms);
                }
                if (pass >= cfg.max_passes) break;
            }
            if (gui) m->stop_progress(handle);
            const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
            PLOG(m->get_object_name() << " : fin d'evaluation " << qname << " apres "
                     << shown << " passes en " << seconds << " s (bruit RMS " << first_rms
                     << " -> " << rms << ")");
            return canvas;
        }
        PWARN("canvas de pyramide indisponible : repli sur l'image instantanee");
    }

    // --- Voie 1, et qualites reduites : l'etat courant, tout de suite. ----
    std::unique_lock<std::mutex> lock(m->m_canvas_mutex);
    const int w = cfg.width, h = cfg.height;
    ImageCanvas *& canvas = m->m_canvases[quality];
    if (!canvas || canvas->get_width() != w || canvas->get_height() != h) {
        delete canvas;
        canvas = new ImageCanvas((unsigned)w, (unsigned)h, 4u);
        if (!canvas->get_image()) {
            const GMathVec4i full(0, 0, w, h);
            canvas->create_image(&full);
        }
    }
    int pass = 0;
    unsigned run = 0;
    double rms = 0.0;
    if (!fill_canvas(*m, *canvas, pass, run, rms)) {
        PWARN("impossible d'ecrire dans le canvas " << w << "x" << h);
        return &ImageCanvas::get_no_image();
    }
    if (mode == 1 && quality == ModuleImageQuality::QUALITY_FULL) {
        PLOG(m->get_object_name() << " : image instantanee " << qname << " " << w << "x" << h
                 << ", passe " << pass << "/" << cfg.max_passes << ", bruit RMS " << rms);
    }
    // Le canvas reste a nous : prepare_source_image le recopie (create_from /
    // resize / fill_from) et ne le detruit jamais.
    return canvas;
}
