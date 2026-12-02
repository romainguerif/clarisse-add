// LayerLux -- le client Clarisse du pont LuxCore.
//
// Contrat : docs/contrat-pont-luxcore.md v1. Documentation : docs/luxcore-layer.md.
// Part de la sonde qui marche dans Clarisse ouvert (native/layer_probe,
// docs/rendu-interactif.md) et en garde le squelette :
//
//   - LayerScene comme base : les references cachees __geometries__ /
//     __lights__ / active_camera portent la salissure de la scene jusqu'ici ;
//   - VOIE 1 seulement : cb_get_image rend tout de suite la derniere image de
//     la memoire partagee, et un minuteur de l'application (fil principal)
//     resalit le layer quand le serveur a publie une image plus recente.
//     Jamais d'update_region : au-dela de 4096 pixels, widget_image_view.dll
//     plante (rendu-interactif.md §5 bis), et la voie 1 n'en a pas besoin.
//
// Le serveur (luxcore/server/lux_server.py, Python 3.13 + pyluxcore) tourne
// dans son propre processus ; tout ce qui est systeme vit dans lux_link.cpp.
//
// Ce que le layer envoie (contrat §2) : un export complet au premier rendu,
// puis le MINIMUM a chaque changement. Il compare la scene a l'etat precedent
// (table id -> matrice, id -> empreinte de la geometrie) pour savoir QUEL
// objet a change : la salissure de Clarisse ne dit que « le groupe a change »
// (rendu-interactif.md §6). Une salissure de mouvement seule n'empreinte
// meme pas les geometries : seules les matrices sont comparees, et seul un
// `xform` part.
//
// Appels du SDK : tous trouves dans un en-tete de J:\Clarisse-SDK\include,
// liste avec fichier:ligne dans docs/luxcore-layer.md §2. Les methodes
// virtuelles des classes de geometrie sont appelees QUALIFIEES
// (mesh->PolyMesh::f()) : l'appel va droit au symbole exporte par ix_poly.dll
// au lieu de passer par une vtable reconstruite.

#include <dso_export.h>
#include <of_app.h>
#include <of_object_factory.h>
#include <of_object.h>
#include <of_attr.h>
#include <app_base.h>
#include <module_layer_scene.h>
#include <module_image.h>
#include <module_group.h>
#include <module_scene_item.h>
#include <module_geometry.h>
#include <module_light.h>
#include <module_scene_object_tree.h>
#include <image_canvas.h>
#include <image_handle.h>
#include <image_map.h>
#include <poly_mesh.h>
#include <geometry_object.h>
#include <geometry_point_cloud.h>
#include <core_log.h>

#include <luxcore_layer.cma>

#include "lux_link.h"
#include "lux_font.h"
#include "lux_prims.h"

#include <atomic>
#include <deque>
#include <chrono>
#include <cstdint>
#include <map>
#include <math.h>
#include <mutex>
#include <sstream>
#include <stdio.h>
#include <stdlib.h>
#include <string>
#include <time.h>
#include <unordered_map>
#include <vector>

#include <thread>

// AppBase::get_type vit dans ix_app_base.dll, que build.py ne lie pas : on va
// chercher le symbole exporte, comme la sonde (layer_probe.cpp:314-330). Sans
// <windows.h>, dont les macros se battent avec les en-tetes de Clarisse.
extern "C" __declspec(dllimport) void *__stdcall GetModuleHandleA(const char *name);
extern "C" __declspec(dllimport) void *__stdcall GetProcAddress(void *module, const char *name);
typedef const AppBase::Type& (*AppTypeFn)(const AppBase *);

static int app_type(const AppBase& app)
{
    static AppTypeFn fn = 0;
    static bool looked = false;
    if (!looked) {
        looked = true;
        void *dll = GetModuleHandleA("ix_app_base.dll");
        if (dll) fn = (AppTypeFn)GetProcAddress(dll, "?get_type@AppBase@@QEBAAEBW4Type@1@XZ");
    }
    return fn ? (int)fn(&app) : -1;
}

#define LUX "[LayerLux] "
static const unsigned TIMER_MS = 50;
static const double LUX_PI = 3.14159265358979323846;

// Ordre des lignes. Contrat §3 : premiere ligne de la memoire partagee = haut
// de l'image. Mesure dans cnode (docs/luxcore-layer.md §3) : la ligne 0 d'un
// ImageMap rempli par fill_from_buffer_rgba est AUSSI le haut de l'EXR ecrit,
// donc aucun retournement.
static const bool FLIP_ROWS = false;

// ---------------------------------------------------------------------------
// Journal : fenetre Log + fichier %APPDATA%\Isotropix\Clarisse\luxcore_layer.log
// vide ligne a ligne (meme principe que la sonde : au plantage, la derniere
// ligne dit ou l'on en etait).
// ---------------------------------------------------------------------------

static std::string appdata_file(const char *name)
{
    const char *appdata = getenv("APPDATA");
    if (!appdata) return std::string();
    return std::string(appdata) + "\\Isotropix\\Clarisse\\" + name;
}

static void lux_file(const char *level, const std::string& line)
{
    static std::mutex file_mutex;
    std::lock_guard<std::mutex> lock(file_mutex);
    const std::string path = appdata_file("luxcore_layer.log");
    if (path.empty()) return;
    FILE *f = fopen(path.c_str(), "a");
    if (!f) return;
    char stamp[32];
    const time_t now = time(0);
    strftime(stamp, sizeof(stamp), "%Y-%m-%d %H:%M:%S", localtime(&now));
    fprintf(f, "%s %s %s\n", stamp, level, line.c_str());
    fflush(f);
    fclose(f);
}

#define LLOG(msg)  do { std::ostringstream _s; _s << msg; const std::string _l = _s.str(); \
                        LOG_INFO(LUX << _l.c_str()); lux_file("INFO", _l); } while (0)
#define LWARN(msg) do { std::ostringstream _s; _s << msg; const std::string _l = _s.str(); \
                        LOG_WARNING(LUX << _l.c_str()); lux_file("WARN", _l); } while (0)

static std::string str(const CoreString& s) { return s.get_data() ? std::string(s.get_data()) : std::string(); }

// ---------------------------------------------------------------------------
// Construction des messages
// ---------------------------------------------------------------------------

// Matrice 4x4 de Clarisse, ligne par ligne : get_item(ligne, colonne)
// (gmath_matrix4x4.h:929-930). Convention de GMathMatrix4x4::multiply
// (gmath_matrix4x4.h:614-620) : point colonne, p' = M p, translation dans la
// 4e COLONNE (valeurs 3, 7, 11 du tableau envoye).
struct Matrix16 {
    double v[16];
    bool operator==(const Matrix16& o) const { for (int i = 0; i < 16; ++i) if (v[i] != o.v[i]) return false; return true; }
    bool operator!=(const Matrix16& o) const { return !(*this == o); }
};

static Matrix16 to16(const GMathMatrix4x4d& m)
{
    Matrix16 r;
    for (unsigned i = 0; i < 4; ++i)
        for (unsigned j = 0; j < 4; ++j)
            r.v[i * 4 + j] = m.get_item(i, j);
    return r;
}

static std::string json_matrix(const Matrix16& m)
{
    std::string s = "[";
    for (int i = 0; i < 16; ++i) { if (i) s += ","; s += json_number(m.v[i]); }
    return s + "]";
}

// Tableaux binaires d'un message (contrat §2) : poses bout a bout dans la
// charge, decrits dans l'en-tete. `count` = nombre de SCALAIRES (3N pour des
// points), voir docs/contract-changes.md.
struct Arrays {
    std::vector<char> payload;
    std::string desc;
    void add(const char *name, const char *dtype, const void *data, size_t count) {
        if (!desc.empty()) desc += ",";
        desc += "{\"name\":" + json_escape(name) + ",\"dtype\":" + json_escape(dtype)
              + ",\"count\":" + std::to_string((unsigned long long)count) + "}";
        const char *p = (const char *)data;
        payload.insert(payload.end(), p, p + count * 4);
    }
    std::string json() const { return "[" + desc + "]"; }
};

// Empreinte d'une charge : par mots de 64 bits (8 fois moins de tours que
// FNV-1a octet par octet ; un maillage d'1 M de triangles fait ~20 Mo).
static uint64_t fnv1a(const std::vector<char>& data, uint64_t h = 1469598103934665603ull)
{
    const size_t words = data.size() / 8;
    const char *p = data.data();
    for (size_t i = 0; i < words; ++i) {
        uint64_t w;
        memcpy(&w, p + i * 8, 8);
        h ^= w;
        h *= 1099511628211ull;
        h ^= h >> 29;
    }
    for (size_t i = words * 8; i < data.size(); ++i) { h ^= (unsigned char)p[i]; h *= 1099511628211ull; }
    return h;
}

// Une polymesh triangulee, prete a partir. Les UV et normales de Clarisse
// sont par coin de polygone (indexees) ; le contrat les veut par sommet. Les
// sommets sont donc dedoubles la ou un meme point porte des UV ou des
// normales differentes (couture), et seulement la.
struct MeshData {
    std::vector<float> points, normals, uvs;
    std::vector<uint32_t> triangles;
    std::string note;   // ce qui a ete lu ou ignore, pour le journal
};

struct CornerKey {
    uint32_t p, uv, n;
    bool operator==(const CornerKey& o) const { return p == o.p && uv == o.uv && n == o.n; }
};
struct CornerHash {
    size_t operator()(const CornerKey& k) const {
        return ((size_t)k.p * 73856093u) ^ ((size_t)k.uv * 19349663u) ^ ((size_t)k.n * 83492791u);
    }
};

// Rend un tableau d'indices par coin (taille = nombre de coins) pour une carte
// d'attributs, ou vide si la forme n'est pas reconnue.
static bool corner_indices(const CoreArray<unsigned int>& idx, unsigned value_count,
                           unsigned corner_count, unsigned point_count,
                           const CoreArray<unsigned int>& poly_vertices,
                           std::vector<uint32_t>& out, std::string& how)
{
    out.clear();
    if (idx.get_count() == corner_count) {
        out.assign(idx.get_data(), idx.get_data() + corner_count);
        how = "par coin, indexees";
    } else if (idx.get_count() == 0 && value_count == corner_count) {
        out.resize(corner_count);
        for (unsigned i = 0; i < corner_count; ++i) out[i] = i;
        how = "par coin, directes";
    } else if (idx.get_count() == 0 && value_count == point_count) {
        out.assign(poly_vertices.get_data(), poly_vertices.get_data() + corner_count);
        how = "par sommet";
    } else {
        return false;
    }
    for (uint32_t v : out) if (v >= value_count) { out.clear(); how = "indices hors bornes"; return false; }
    return true;
}

static bool read_polymesh(const PolyMesh& mesh, MeshData& md)
{
    const GeometryPointCloud *cloud = mesh.PolyMesh::get_point_cloud();
    if (!cloud) return false;
    const unsigned npts = cloud->get_point_count();
    CoreArray<unsigned int> vidx, vcount;
    mesh.get_polygon_vertex_indices(vidx);    // poly_mesh.h:200
    mesh.get_polygon_vertex_count(vcount);    // poly_mesh.h:205
    const unsigned ncorner = vidx.get_count();
    if (npts == 0 || ncorner == 0) return false;

    // UV : premiere carte. poly_mesh.h:44, :53.
    std::vector<uint32_t> uv_corner;
    CoreArray<GMathVec3f> uv_values;
    if (mesh.PolyMesh::get_uv_map_count() > 0) {
        CoreArray<unsigned int> uv_idx;
        std::string how;
        if (mesh.PolyMesh::get_polygon_uv_map_data(0, uv_values, uv_idx, true)
            && corner_indices(uv_idx, uv_values.get_count(), ncorner, npts, vidx, uv_corner, how)) {
            md.note += "UV " + how + " (" + std::to_string(uv_values.get_count()) + ")";
        } else {
            md.note += "UV ignorees (valeurs " + std::to_string(uv_values.get_count())
                     + ", indices " + std::to_string(uv_idx.get_count()) + ", coins "
                     + std::to_string(ncorner) + ")";
            uv_corner.clear();
        }
    } else {
        md.note += "pas d'UV";
    }
    // Normales : premiere carte. poly_mesh.h:75, :84.
    std::vector<uint32_t> n_corner;
    CoreArray<GMathVec3f> n_values;
    if (mesh.PolyMesh::get_normal_map_count() > 0) {
        CoreArray<unsigned int> n_idx;
        std::string how;
        if (mesh.PolyMesh::get_polygon_normal_map_data(0, n_values, n_idx)
            && corner_indices(n_idx, n_values.get_count(), ncorner, npts, vidx, n_corner, how)) {
            md.note += ", normales " + how + " (" + std::to_string(n_values.get_count()) + ")";
        } else {
            md.note += ", normales ignorees";
            n_corner.clear();
        }
    } else {
        md.note += ", pas de normales";
    }

    // Chemin rapide : si chaque point n'a qu'UNE valeur d'UV et UNE normale
    // (cas d'une grille, d'un maillage sans couture), les attributs se
    // rangent par point sans dedoubler aucun sommet ni passer par une table
    // de hachage. Mesure : c'est l'essentiel du temps d'export d'1 M de
    // triangles (docs/luxcore-layer.md §8).
    const uint32_t NONE = 0xFFFFFFFFu;
    bool split = !uv_corner.empty() || !n_corner.empty();
    std::vector<uint32_t> uv_of, n_of;
    if (split) {
        bool consistent = true;
        if (!uv_corner.empty()) uv_of.assign(npts, NONE);
        if (!n_corner.empty()) n_of.assign(npts, NONE);
        for (unsigned c = 0; c < ncorner && consistent; ++c) {
            const uint32_t p = vidx[c];
            if (p >= npts) { consistent = false; break; }
            if (!uv_corner.empty()) {
                if (uv_of[p] == NONE) uv_of[p] = uv_corner[c];
                else if (uv_of[p] != uv_corner[c] && !(uv_values[uv_of[p]] == uv_values[uv_corner[c]])) consistent = false;
            }
            if (!n_corner.empty()) {
                if (n_of[p] == NONE) n_of[p] = n_corner[c];
                else if (n_of[p] != n_corner[c] && !(n_values[n_of[p]] == n_values[n_corner[c]])) consistent = false;
            }
        }
        split = !consistent;
    }
    std::vector<uint32_t> corner_vertex(ncorner);
    if (!split) {
        static_assert(sizeof(GMathVec3f) == 3 * sizeof(float), "GMathVec3f doit faire 3 flottants");
        md.points.resize((size_t)npts * 3);
        cloud->get_positions(reinterpret_cast<GMathVec3f *>(md.points.data()));   // geometry_point_cloud.h:304
        for (unsigned c = 0; c < ncorner; ++c) corner_vertex[c] = vidx[c];
        if (!uv_of.empty()) {
            md.uvs.resize((size_t)npts * 2);
            for (unsigned i = 0; i < npts; ++i) {
                if (uv_of[i] == NONE) { md.uvs[i * 2] = md.uvs[i * 2 + 1] = 0.f; continue; }
                const GMathVec3f& t = uv_values[uv_of[i]];
                md.uvs[i * 2] = t[0]; md.uvs[i * 2 + 1] = t[1];
            }
        }
        if (!n_of.empty()) {
            md.normals.resize((size_t)npts * 3);
            for (unsigned i = 0; i < npts; ++i) {
                if (n_of[i] == NONE) { md.normals[i * 3] = md.normals[i * 3 + 2] = 0.f; md.normals[i * 3 + 1] = 1.f; continue; }
                const GMathVec3f& v = n_values[n_of[i]];
                md.normals[i * 3] = v[0]; md.normals[i * 3 + 1] = v[1]; md.normals[i * 3 + 2] = v[2];
            }
        }
    } else {
        std::unordered_map<CornerKey, uint32_t, CornerHash> seen;
        seen.reserve(ncorner);
        for (unsigned c = 0; c < ncorner; ++c) {
            const CornerKey k = { vidx[c], uv_corner.empty() ? 0u : uv_corner[c], n_corner.empty() ? 0u : n_corner[c] };
            auto it = seen.find(k);
            if (it != seen.end()) { corner_vertex[c] = it->second; continue; }
            const uint32_t v = (uint32_t)(md.points.size() / 3);
            seen.emplace(k, v);
            corner_vertex[c] = v;
            if (k.p >= npts) return false;
            const GMathVec3f p = cloud->get_position(k.p);
            md.points.push_back(p[0]); md.points.push_back(p[1]); md.points.push_back(p[2]);
            if (!uv_corner.empty()) {
                const GMathVec3f& t = uv_values[k.uv];
                md.uvs.push_back(t[0]); md.uvs.push_back(t[1]);
            }
            if (!n_corner.empty()) {
                const GMathVec3f& n = n_values[k.n];
                md.normals.push_back(n[0]); md.normals.push_back(n[1]); md.normals.push_back(n[2]);
            }
        }
    }
    // Triangulation en eventail : suffisante pour les polygones convexes que
    // produisent les primitives et la plupart des maillages ; un n-gone
    // concave sera mal decoupe (limite v1, documentee).
    unsigned cursor = 0;
    for (unsigned f = 0; f < vcount.get_count(); ++f) {
        const unsigned n = vcount[f];
        if (cursor + n > ncorner) break;
        for (unsigned k = 1; k + 1 < n; ++k) {
            md.triangles.push_back(corner_vertex[cursor]);
            md.triangles.push_back(corner_vertex[cursor + k]);
            md.triangles.push_back(corner_vertex[cursor + k + 1]);
        }
        cursor += n;
    }
    return !md.triangles.empty();
}

// ---------------------------------------------------------------------------
// Le module
// ---------------------------------------------------------------------------

class LayerLuxModule : public ModuleLayerScene {
public:
    LayerLuxModule() : ModuleLayerScene() {}

    ~LayerLuxModule() override {
        if (m_timer_on && get_object()) {
            get_object()->get_application().remove_timer(&LayerLuxModule::on_timer, this);
        }
        if (m_link.server_started()) LLOG(m_name << " : layer detruit, arret du serveur (pid " << m_link.process_id() << ")");
        m_link.stop_server();
        for (int q = 0; q < ModuleImageQuality::QUALITY_COUNT; ++q) delete m_canvases[q];
    }

    // --- etat partage --------------------------------------------------------
    LuxLink m_link;
    std::string m_name;
    std::mutex m_sync_mutex;              // tout ce qui suit jusqu'aux canvas
    bool m_started = false;               // serveur lance (avec ce python-la)
    bool m_start_failed = false;          // ne pas relancer en boucle
    // Relance automatique (production ready, critere 2) : au plus
    // MAX_RESTARTS morts du serveur par fenetre de 60 s, puis abandon avec un
    // message ; tout changement de reglage du layer reautorise.
    static const int MAX_RESTARTS = 3;
    std::deque<std::chrono::steady_clock::time_point> m_deaths;
    unsigned m_restarts = 0;
    // Pourquoi il n'y a pas d'image (lu par le minuteur et get_image).
    std::mutex m_reason_mutex;
    std::string m_fail_reason;
    void set_reason(const std::string& r) { std::lock_guard<std::mutex> l(m_reason_mutex); m_fail_reason = r; }
    std::string reason() { std::lock_guard<std::mutex> l(m_reason_mutex); return m_fail_reason; }
    std::string m_started_python;
    bool m_exported = false;              // export complet fait sur ce serveur
    std::map<std::string, Matrix16> m_mesh_matrix;
    std::map<std::string, uint64_t> m_mesh_sig;
    std::map<std::string, int> m_light_groups;      // id lumiere -> groupe de radiance (1, 2, ...)
    int light_group(const std::string& id) {
        auto it = m_light_groups.find(id);
        if (it != m_light_groups.end()) return it->second;
        const int g = (int)m_light_groups.size() + 1;
        m_light_groups[id] = g;
        return g;
    }
    std::map<std::string, uint64_t> m_shape_sig;   // shape:<prototype> -> empreinte
    std::map<std::string, uint64_t> m_set_sig;     // <arbre>|<prototype> -> empreinte des matrices
    std::map<std::string, std::string> m_light_sig;
    std::string m_camera_sig;
    std::string m_render_sig;
    std::map<std::string, bool> m_warned;  // avertissements deja donnes, par objet

    // Salissure accumulee depuis la derniere synchronisation (fil principal
    // -> fil d'evaluation).
    std::atomic<int> m_pending_dirt{0};   // __geometries__
    std::atomic<int> m_light_dirt{0};     // __lights__
    std::atomic<int> m_camera_dirt{0};    // active_camera
    bool any_dirt() const { return m_pending_dirt.load() || m_light_dirt.load() || m_camera_dirt.load(); }
    std::atomic<bool> m_settings_dirty{true};
    std::atomic<bool> m_armed{false};
    std::atomic<bool> m_no_camera{false};
    std::atomic<bool> m_final_mode{false};   // dernier get_image plein : rendu final bloquant

    std::mutex m_canvas_mutex;
    ImageCanvas *m_canvases[ModuleImageQuality::QUALITY_COUNT] = {};

    // Minuteur (fil principal seulement).
    bool m_timer_on = false;
    bool m_self_change = false;
    unsigned long long m_shown_frame = 0;
    unsigned m_ticks = 0, m_redirties = 0;
    std::string m_shown_state;
    std::chrono::steady_clock::time_point m_state_time;
    std::chrono::steady_clock::time_point m_nudge_time;

    // --- compteurs pour le banc ---------------------------------------------
    unsigned m_sent_shape = 0, m_sent_instances = 0;
    unsigned m_sent_mesh = 0, m_sent_xform = 0, m_sent_delete = 0, m_sent_light = 0, m_sent_camera = 0;

    long attr_long(const char *name, long fallback) const {
        const OfAttr *a = get_object()->get_attribute(name);
        return a ? a->get_long() : fallback;
    }
    bool attr_bool(const char *name, bool fallback) const {
        const OfAttr *a = get_object()->get_attribute(name);
        return a ? a->get_bool() : fallback;
    }
    std::string attr_string(const char *name) const {
        const OfAttr *a = get_object()->get_attribute(name);
        return a ? str(a->get_string()) : std::string();
    }

    void send(const std::string& header, std::vector<char> payload, const std::string& what) {
        const size_t bytes = payload.size();
        m_link.send(header, std::move(payload));
        if (attr_bool("log_messages", false)) {
            LLOG(m_name << " : -> " << what << " (" << header.size() << " + " << bytes << " octets)");
        }
    }

    // Le minuteur : fil principal, libre de toucher au graphe d'objets.
    // add_timer est A UN COUP, d'ou repeat_timer dans le callback
    // (rendu-interactif.md §2, mesure).
    static void on_timer(void *data) {
        LayerLuxModule *self = (LayerLuxModule *)data;
        ++self->m_ticks;
        self->get_object()->get_application().repeat_timer(TIMER_MS, &LayerLuxModule::on_timer, self);

        for (const std::string& line : self->m_link.drain_messages()) LLOG(self->m_name << " : " << line);

        // Image plus recente dans la memoire partagee -> resalir le layer pour
        // que l'Image View la redemande (voie 1). Memes deux gestes que la
        // sonde, mesures necessaires tous les deux.
        //
        // Deuxieme raison de resalir : une edition de la scene attend d'etre
        // envoyee. Les messages ne partent que depuis get_image (fil
        // d'evaluation, la ou la geometrie se lit sans risque) ; si personne
        // ne redemande l'image apres un changement, l'edition resterait en
        // attente. Mesure le 2026-12-02 (banc --real) : xform parti 4 s apres
        // le deplacement, juste avant l'arret du serveur. Au plus toutes les
        // 200 ms tant qu'une edition attend.
        // Troisieme raison : le serveur est mort -- resalir (au plus 1 fois par
        // seconde) pour que get_image le relance et que l'image montre l'etat.
        const unsigned long long frame = self->m_link.peek_frame();
        const auto now0 = std::chrono::steady_clock::now();
        // Rendu final bloquant (batch, mode Final) : le minuteur ne resalit
        // RIEN. Chaque resalissure relancerait un rendu final et
        // interromprait l'evaluation en cours (mesure : cnode <projet> rebouclait,
        // 512 rendus en 300 s, aucun fichier ecrit). Clarisse resalit l'image
        // elle-meme quand la scene change.
        if (self->m_final_mode.load()) {
            // ... et n'ecrit pas non plus server_state : modifier un attribut du
            // layer resalit son image (meme en output none), ce qui relancerait
            // un rendu final complet a chaque mise a jour de l'etat (mesure :
            // 254 rendus en 120 s). En final, l'etat est dans le Log.
            self->m_shown_frame = frame;
            return;
        }
        const bool broken = self->m_armed && self->m_link.broken()
            && now0 - self->m_nudge_time > std::chrono::seconds(1);
        const bool edit_waiting = broken || (self->m_armed
            && (self->any_dirt() || self->m_settings_dirty.load())
            && now0 - self->m_nudge_time > std::chrono::milliseconds(200));
        if (edit_waiting || (frame != 0 && frame != self->m_shown_frame)) {
            if (edit_waiting) self->m_nudge_time = now0;
            self->m_shown_frame = frame;
            ++self->m_redirties;
            self->m_self_change = true;
            self->ModuleLayer::dirty_layer(true);
            OfAttr *carrier = self->get_object()->get_attribute("render_mode");
            self->get_object()->propagate_dirtiness(OfAttr::DIRTINESS_IMAGE, OfAttr::DIRTINESS_FLAG_NONE, carrier);
            self->m_self_change = false;
        }

        self->update_state_attr();
    }

    // Etat lisible, au plus 4 fois par seconde et seulement s'il change.
    void update_state_attr() {
        const auto now = std::chrono::steady_clock::now();
        if (now - m_state_time <= std::chrono::milliseconds(250)) return;
        m_state_time = now;
        const std::string state = state_text();
        if (state == m_shown_state) return;
        m_shown_state = state;
        OfAttr *a = get_object()->get_attribute("server_state");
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

    // Ce que l'image montre tant qu'il n'y a pas d'image LuxCore.
    std::vector<std::string> message_lines() {
        std::vector<std::string> lines;
        lines.push_back("LuxCore (LayerLux)");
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
        ModuleLayerScene::module_constructor(object);
        m_name = str(object.get_full_name());
        object.get_application().add_timer(TIMER_MS, &LayerLuxModule::on_timer, this);
        m_timer_on = true;
        LLOG(m_name << " : module construit, minuteur pose (" << TIMER_MS << " ms)");
    }

    void on_attribute_change(const OfAttr& attr, int& dirtiness, const int& dirtiness_flags) override {
        if (m_self_change) {
            ModuleLayerScene::on_attribute_change(attr, dirtiness, dirtiness_flags);
            return;
        }
        const std::string name = str(attr.get_name());
        if (name == "server_state" || name == "log_messages") {
            ModuleLayerScene::on_attribute_change(attr, dirtiness, dirtiness_flags);
            return;
        }
        if (dirtiness != OfAttr::DIRTINESS_NONE) {
            // Trois categories, pour ne relire que ce qui a pu changer : une
            // lumiere touchee ne doit pas faire relire 1 M de triangles.
            if (name == "__geometries__") {
                m_pending_dirt |= dirtiness;
            } else if (name == "geometries") {
                // Le groupe lui-meme change : la liste des objets peut changer.
                m_pending_dirt |= OfAttr::DIRTINESS_GEOMETRY;
            } else if (name == "__lights__" || name == "lights") {
                m_light_dirt |= (dirtiness | OfAttr::DIRTINESS_SHADING_LIGHT);
            } else if (name == "active_camera") {
                m_camera_dirt |= dirtiness;
            } else if (name == "render_mode" || name == "caustics" || name == "halt_spp" || name == "server_python") {
                m_settings_dirty = true;
                // Un reglage touche par l'utilisateur reautorise le lancement
                // apres un echec ou un abandon.
                std::lock_guard<std::mutex> lock(m_sync_mutex);
                m_start_failed = false;
                m_deaths.clear();
            }
            // ModuleLayer ne salit pas sa source pour ce qu'il ne connait pas
            // (sonde, piege 2) : on le fait nous-memes.
            if (m_armed) ModuleLayer::dirty_layer(true);
        }
        ModuleLayerScene::on_attribute_change(attr, dirtiness, dirtiness_flags);
    }

public:
    // ------------------------------------------------------------------------
    // Serveur : lancer, et tout reexporter apres un lancement.
    // Appele sous m_sync_mutex, dans le fil d'evaluation.
    // ------------------------------------------------------------------------
    bool ensure_server(int w, int h) {
        const std::string python = attr_string("server_python");
        const bool python_changed = m_started && python != m_started_python;
        const bool dead = m_started && m_link.broken();
        if (dead) {
            // Le serveur est mort (tue, plante, GPU perdu) ou le lien est
            // tombe : relance automatique, bornee.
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
            if (w != m_link.shm_width() || h != m_link.shm_height()) {
                // Contrat §3 : changement de resolution -> nouveau mapping sous
                // un nouveau nom, et `hello` le dit au serveur.
                std::string err;
                if (!m_link.create_shm(w, h, err)) { LWARN(m_name << " : " << err); return false; }
                m_shown_frame = 0;
                send(hello(w, h), std::vector<char>(), "hello (nouvelle resolution)");
                m_render_sig.clear();   // relancer le rendu
                LLOG(m_name << " : resolution " << w << "x" << h << ", memoire partagee " << m_link.shm_name());
            }
            return true;
        }
        if (m_start_failed && !python_changed) return false;
        if (python_changed) LLOG(m_name << " : interpreteur change, relance du serveur");
        m_link.stop_server();
        m_started = false;
        m_exported = false;

        std::string err;
        if (!m_link.create_shm(w, h, err)) {
            set_reason("memoire partagee impossible : " + err);
            LWARN(m_name << " : " << reason());
            m_start_failed = true;
            return false;
        }
        const std::string script = server_script();
        const std::string log_path = appdata_file("luxcore_server.log");
        if (!m_link.start_server(python, script, log_path, err)) {
            set_reason("lancement du serveur impossible : " + err
                       + ". Verifier l'attribut Server Python du layer.");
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
                 << python << " " << script << " ; sorties dans " << log_path);
        send(hello(w, h), std::vector<char>(), "hello");
        return true;
    }

    std::string hello(int w, int h) {
        return "{\"op\":\"hello\",\"version\":1,\"width\":" + std::to_string(w) + ",\"height\":" + std::to_string(h)
             + ",\"shm\":" + json_escape(m_link.shm_name()) + "}";
    }

    // <depot>\luxcore\server\lux_server.py, le depot etant deduit de la DLL
    // (<depot>\native\build\luxcore_layer.dll). La variable
    // CLARISSE_LUX_SERVER_SCRIPT le remplace : c'est la prise du banc, qui y
    // branche son faux serveur.
    static std::string server_script() {
        const char *over = getenv("CLARISSE_LUX_SERVER_SCRIPT");
        if (over && *over) return over;
        std::string p = LuxLink::module_path();
        for (int i = 0; i < 3; ++i) {
            const size_t cut = p.find_last_of("\\/");
            if (cut == std::string::npos) break;
            p.resize(cut);
        }
        return p + "\\luxcore\\server\\lux_server.py";
    }

    // ------------------------------------------------------------------------
    // Synchronisation de la scene. Sous m_sync_mutex, fil d'evaluation.
    // ------------------------------------------------------------------------
    struct Edits {
        std::vector<std::pair<std::string, std::vector<char>>> msgs;
        std::vector<std::string> what;
        void add(const std::string& h, std::vector<char> p, const std::string& w) { msgs.emplace_back(h, std::move(p)); what.push_back(w); }
    };

    static ModuleGroup *group_of(OfObject *layer, const char *attr_name) {
        const OfAttr *a = layer->get_attribute(attr_name);
        OfObject *g = a ? a->get_object() : 0;
        return g ? g->get_module<ModuleGroup>() : 0;
    }

    void warn_once(const std::string& key, const std::string& text) {
        if (m_warned[key]) return;
        m_warned[key] = true;
        LWARN(m_name << " : " << text);
    }

    // Sonde (LUX_LAYER_DIAG=1) : ce que Clarisse rend pour un objet de scene,
    // par toutes les voies candidates. Sert a choisir la voie de lecture des
    // primitives, subdivisions et instances (docs/luxcore-layer.md §10).
    void diagnose(OfObject *obj) {
        std::ostringstream s;
        s << "DIAG " << str(obj->get_full_name()) << " (" << str(obj->get_class_name()) << ")";
        ModuleSceneObject *so = obj->get_module<ModuleSceneObject>();
        ModuleGeometry *geo = obj->get_module<ModuleGeometry>();
        s << " so=" << (so ? 1 : 0) << " geo=" << (geo ? 1 : 0);
        if (geo) {
            const GeometryObject *g = geo->get_geometry(true);
            const GeometryObject *t = geo->get_tessellation(true);                // module_geometry.h:213
            s << " geometry=" << (g ? str(g->get_class_info_name()) : std::string("-"))
              << " tessellation=" << (t ? str(t->get_class_info_name()) : std::string("-"));
            const PolyMesh *tp = t ? CoreBaseObject::cast<PolyMesh>(t) : 0;
            if (tp) s << " (tess polymesh " << tp->get_polygon_count() << " polygones)";
        }
        if (so) {
            CoreArray<ModuleSceneObjectGeometry> gs;
            so->get_geometries(gs);                                              // module_scene_object.h:665
            s << " get_geometries=" << gs.get_count();
            std::map<const void *, int> distinct;
            for (unsigned k = 0; k < gs.get_count(); ++k) distinct[gs[k].get_base_geometry()]++;
            s << " (bases distinctes " << distinct.size() << ")";
            for (unsigned k = 0; k < gs.get_count() && k < 3; ++k) {
                const GeometryObject *b = gs[k].get_base_geometry();
                const GMathMatrix4x4d& m = gs[k].get_global_matrix();
                s << " [" << k << ": " << (b ? str(b->get_class_info_name()) : std::string("-"))
                  << " so=" << (gs[k].get_scene_object() ? str(gs[k].get_scene_object()->get_object_name()) : std::string("-"))
                  << " t=(" << m.get_item(0, 3) << "," << m.get_item(1, 3) << "," << m.get_item(2, 3) << ")"
                  << " sg+" << gs[k].get_shading_group_offset() << "]";
            }
            s << " shading_groups=" << so->get_shading_group_count();
        }
        if (ModuleSceneObjectTree *tree = obj->get_module<ModuleSceneObjectTree>()) {
            s << " AVANT instances=" << tree->get_instance_count();
            // Les ressources de l'arbre se construisent a la demande : on les
            // reclame, comme le ferait un moteur de rendu. Appel qualifie (sans
            // vtable), module_object.h:422.
            const int ids[4] = { ModuleSceneObjectTree::RESOURCE_ID_BASE_OBJECTS, ModuleSceneObjectTree::RESOURCE_ID_TOPOLOGY,
                                 ModuleSceneObjectTree::RESOURCE_ID_MATRICES, ModuleSceneObjectTree::RESOURCE_ID_TREE };
            for (int r = 0; r < 4; ++r) {
                const ResourceData *rd = tree->ModuleObject::get_resource(ids[r]);
                s << " res" << r << "=" << (rd ? 1 : 0);
            }
            const GMathBbox3d bb = tree->get_bbox(true, 0);
            s << " bbox_x=(" << bb[0][0] << ".." << bb[1][0] << ")";
            s << " objets=" << tree->get_object_count() << " APRES instances=" << tree->get_instance_count();
            CoreArray<GMathMatrix4x4d> mats;
            tree->get_instance_matrices(mats);
            s << " get_instance_matrices=" << mats.get_count();
            CoreArray<ModuleSceneObjectGeometry> gs2;
            tree->get_geometries(gs2, 0);
            s << " get_geometries(2e)=" << gs2.get_count();
            const CoreBasicArray<ModuleSceneObject *>& bases = tree->get_base_objects();   // module_scene_object_tree.h
            const CoreBasicArray<unsigned int>& inst = tree->get_instances();
            const unsigned n = tree->get_instance_count();
            s << " ARBRE bases=" << bases.get_count() << " instances=" << n << " (tableau " << inst.get_count() << ")";
            for (unsigned k = 0; k < bases.get_count() && k < 3; ++k)
                s << " base" << k << "=" << (bases[k] ? str(bases[k]->get_object_name()) : std::string("-"));
            for (unsigned k = 0; k < n && k < 3; ++k) {
                const GMathMatrix4x4d m = tree->get_instance_final_matrix(k, 0);
                s << " inst" << k << "(base " << (k < inst.get_count() ? (int)inst[k] : -1) << ") t=("
                  << m.get_item(0, 3) << "," << m.get_item(1, 3) << "," << m.get_item(2, 3) << ")";
            }
            if (ModuleGeometry *sup = tree->get_support()) {
                const GeometryObject *sg = sup->get_geometry(true);
                s << " support=" << str(sup->get_object_name()) << " ("
                  << (sg && sg->get_point_cloud() ? (int)sg->get_point_cloud()->get_point_count() : -1) << " points)";
            }
        }
        LLOG(m_name << " : " << s.str());
    }

    // La geometrie d'un objet, prete a partir. Polymesh (et sa subdivision,
    // laissee au serveur : la cage + le niveau) ou primitive analytique
    // tessellee ici (lux_prims.h). Rend faux, avec la raison, sinon.
    static bool object_mesh(OfObject *obj, ModuleGeometry *geo, MeshData& md, int& subdiv, std::string& why) {
        subdiv = 0;
        const GeometryObject *g = geo->get_geometry(true);                     // module_geometry.h:189
        if (const PolyMesh *mesh = g ? CoreBaseObject::cast<PolyMesh>(g) : 0) {
            if (!read_polymesh(*mesh, md)) { why = "maillage vide ou illisible"; return false; }
            const OfAttr *sd = obj->get_attribute("enable_subdivision_surface");
            if (sd && sd->get_bool()) {
                // GeometryPolymesh.html : `raytrace_tessellation_level` est le
                // niveau de rendu quand `subdivision_level_mode` vaut Fixed.
                const OfAttr *lvl = obj->get_attribute("raytrace_tessellation_level");
                subdiv = lvl ? (int)lvl->get_long() : 2;
                if (subdiv < 1) subdiv = 1;
                if (subdiv > 6) subdiv = 6;
                md.note += ", subdivision niveau " + std::to_string(subdiv) + " (au serveur)";
            }
            return true;
        }
        auto num = [&](const char *n, int i, double fb) {
            const OfAttr *a = obj->get_attribute(n);
            return a ? a->get_double(i) : fb;
        };
        luxprims::Mesh pm;
        if (obj->is_kindof("GeometrySphere")) {
            luxprims::sphere(pm, num("radius", 0, 0.5));
        } else if (obj->is_kindof("GeometryBox")) {
            luxprims::box(pm, num("size", 0, 1.0), num("size", 1, 1.0), num("size", 2, 1.0));
        } else if (obj->is_kindof("GeometryCylinder")) {
            const OfAttr *caps = obj->get_attribute("show_caps");
            luxprims::cylinder(pm, num("radius", 0, 0.5), num("height", 0, 1.0), caps && caps->get_bool());
        } else {
            why = "type de geometrie non pris en charge (" + std::string(g ? str(g->get_class_info_name()) : "aucune geometrie") + ")";
            return false;
        }
        md.points.swap(pm.points);
        md.normals.swap(pm.normals);
        md.uvs.swap(pm.uvs);
        md.triangles.swap(pm.triangles);
        md.note = "primitive " + str(obj->get_class_name()) + " tessellee par le layer";
        return true;
    }

    // Visibilites par objet (v2.6) : seulement ce qui differe du defaut.
    // Clarisse : unseen_by_camera/reflections/refractions/gi, cast_shadows.
    static std::string visibility_json(OfObject *o) {
        auto on = [&](const char *n) { const OfAttr *a = o->get_attribute(n); return a && a->get_bool(); };
        const bool cam = !on("unseen_by_camera"), refl = !on("unseen_by_reflections"),
                   refr = !on("unseen_by_refractions"), gi = !on("unseen_by_gi");
        const OfAttr *cs = o->get_attribute("cast_shadows");
        const bool sh = !cs || cs->get_bool();
        if (cam && refl && refr && gi && sh) return std::string();
        return std::string(",\"visibility\":{\"camera\":") + (cam ? "true" : "false")
             + ",\"reflections\":" + (refl ? "true" : "false") + ",\"refractions\":" + (refr ? "true" : "false")
             + ",\"gi\":" + (gi ? "true" : "false") + ",\"shadows\":" + (sh ? "true" : "false") + "}";
    }

    static uint64_t str_hash(const std::string& t) { return fnv1a(std::vector<char>(t.begin(), t.end())); }

    static Arrays mesh_arrays(const MeshData& md) {
        Arrays arr;
        arr.add("points", "f32", md.points.data(), md.points.size());
        arr.add("triangles", "u32", md.triangles.data(), md.triangles.size());
        if (!md.normals.empty()) arr.add("normals", "f32", md.normals.data(), md.normals.size());
        if (!md.uvs.empty()) arr.add("uvs", "f32", md.uvs.data(), md.uvs.size());
        return arr;
    }

    // Un arbre d'instances. ModuleSceneObject::get_geometries rend une entree
    // par instance -- objet prototype, geometrie, matrice monde (mesure :
    // 50 entrees pour un scatterer de 50 points, 1 seule base). On en tire
    // une forme par prototype (`shape`, envoyee une fois) et un ensemble
    // `instances` par (arbre, prototype) portant les matrices.
    void sync_tree(OfObject *obj, ModuleSceneObjectTree *tree, bool geometry_maybe_changed, Edits& ed,
                   std::map<std::string, bool>& shapes_present, std::map<std::string, bool>& sets_present) {
        const std::string tid = str(obj->get_full_name());
        CoreArray<ModuleSceneObjectGeometry> gs;
        tree->get_geometries(gs, 0);                                            // module_scene_object.h:665
        std::map<ModuleSceneObject *, std::vector<float>> matrices;
        std::vector<ModuleSceneObject *> order;
        for (unsigned k = 0; k < gs.get_count(); ++k) {
            ModuleSceneObject *so = gs[k].get_scene_object();
            if (!so || !so->get_object()) continue;
            std::vector<float>& m = matrices[so];
            if (m.empty()) order.push_back(so);
            const GMathMatrix4x4d& g = gs[k].get_global_matrix();
            for (unsigned r = 0; r < 4; ++r)
                for (unsigned c = 0; c < 4; ++c) m.push_back((float)g.get_item(r, c));
        }
        for (ModuleSceneObject *so : order) {
            OfObject *po = so->get_object();
            const std::string pid = str(po->get_full_name());
            const std::string shape_id = "shape:" + pid, set_id = tid + "|" + pid;
            // La forme : relue seulement si la geometrie a pu changer.
            if (!m_shape_sig.count(shape_id) || geometry_maybe_changed) {
                ModuleGeometry *pgeo = po->get_module<ModuleGeometry>();
                MeshData md;
                int subdiv = 0;
                std::string why = "pas une geometrie";
                if (!pgeo || !object_mesh(po, pgeo, md, subdiv, why)) {
                    warn_once("geo:" + shape_id, tid + " : prototype " + pid + " : " + why + ", instances ignorees");
                    continue;
                }
                Arrays arr = mesh_arrays(md);
                const uint64_t sig = fnv1a(arr.payload) ^ (uint64_t)subdiv;
                if (!m_shape_sig.count(shape_id) || m_shape_sig[shape_id] != sig) {
                    m_shape_sig[shape_id] = sig;
                    m_set_sig.erase(set_id);    // la forme a change : renvoyer l'ensemble
                    ed.add("{\"op\":\"shape\",\"id\":" + json_escape(shape_id)
                           + (subdiv ? ",\"subdiv\":" + std::to_string(subdiv) : std::string())
                           + ",\"arrays\":" + arr.json() + "}", std::move(arr.payload),
                           "shape " + shape_id + " : " + std::to_string(md.triangles.size() / 3) + " triangles, " + md.note);
                    ++m_sent_shape;
                }
            }
            shapes_present[shape_id] = true;
            const std::vector<float>& m = matrices[so];
            std::vector<char> bytes((const char *)m.data(), (const char *)(m.data() + m.size()));
            const std::string vis = visibility_json(obj);
            const uint64_t sig = fnv1a(bytes) ^ m_shape_sig[shape_id] ^ str_hash(vis);
            sets_present[set_id] = true;
            if (m_set_sig.count(set_id) && m_set_sig[set_id] == sig) continue;
            m_set_sig[set_id] = sig;
            Arrays arr;
            arr.add("matrices", "f32", m.data(), m.size());
            ed.add("{\"op\":\"instances\",\"id\":" + json_escape(set_id) + ",\"shape\":" + json_escape(shape_id)
                   + ",\"material\":null" + vis + ",\"arrays\":" + arr.json() + "}", std::move(arr.payload),
                   "instances " + set_id + " : " + std::to_string(m.size() / 16) + " instances de " + shape_id);
            ++m_sent_instances;
        }
    }

    void sync_scene(bool full, int dirt, Edits& ed) {
        OfObject *layer = get_object();
        // On n'empreinte les geometries que si la salissure n'est pas QUE du
        // mouvement (ou a l'export complet).
        const bool geometry_maybe_changed = full || (dirt & ~OfAttr::DIRTINESS_MOTION) != 0;

        // --- geometries ----------------------------------------------------
        // Seulement si __geometries__ a ete sali (ou export complet). Les
        // lumieres et la camera, elles, sont toujours recomparees : quelques
        // octets chacune.
        std::map<std::string, bool> present, shapes_present, sets_present;
        const bool geometry_dirty = full || dirt != 0;
        if (!geometry_dirty) {
            for (auto& kv : m_mesh_sig) present[kv.first] = true;
            for (auto& kv : m_shape_sig) shapes_present[kv.first] = true;
            for (auto& kv : m_set_sig) sets_present[kv.first] = true;
        } else if (ModuleGroup *group = group_of(layer, "__geometries__")) {
            CoreArray<OfObject *> objects;
            group->get_objects(objects);              // module_group.h:84
            for (unsigned i = 0; i < objects.get_count(); ++i) {
                OfObject *obj = objects[i];
                if (!obj) continue;
                if (full && getenv("LUX_LAYER_DIAG")) diagnose(obj);
                const OfAttr *hidden = obj->get_attribute("unseen_by_renderer");
                if (hidden && hidden->get_bool()) continue;
                // Arbres d'instances (scatterer, combiner, instanceurs USD...) :
                // une forme par prototype, des matrices par instance.
                if (ModuleSceneObjectTree *tree = obj->get_module<ModuleSceneObjectTree>()) {
                    sync_tree(obj, tree, geometry_maybe_changed, ed, shapes_present, sets_present);
                    continue;
                }
                ModuleGeometry *geo = obj->get_module<ModuleGeometry>();   // of_object.h:209
                if (!geo) continue;
                if (obj->is_kindof("GeometryParticle")) {
                    // Nuages de points : supports d'instances, pas des surfaces.
                    continue;
                }
                const std::string id = str(obj->get_full_name());
                const Matrix16 matrix = to16(geo->get_global_matrix());   // module_scene_item.h:194
                const bool known = m_mesh_sig.count(id) != 0;
                if (known) present[id] = true;
                if (known && !geometry_maybe_changed) {
                    if (m_mesh_matrix[id] != matrix) {
                        m_mesh_matrix[id] = matrix;
                        ed.add("{\"op\":\"xform\",\"id\":" + json_escape(id) + ",\"matrix\":" + json_matrix(matrix) + "}",
                               std::vector<char>(), "xform " + id);
                        ++m_sent_xform;
                    }
                    continue;
                }
                MeshData md;
                int subdiv = 0;
                std::string why;
                if (!object_mesh(obj, geo, md, subdiv, why)) {
                    warn_once("geo:" + id, id + " (" + str(obj->get_class_name()) + ") : " + why + ", ignore");
                    continue;
                }
                Arrays arr = mesh_arrays(md);
                const std::string vis = visibility_json(obj);
                const uint64_t sig = fnv1a(arr.payload) ^ (uint64_t)subdiv ^ str_hash(vis);
                present[id] = true;
                if (known && m_mesh_sig[id] == sig) {
                    // Geometrie identique : peut-etre seulement deplacee.
                    if (m_mesh_matrix[id] != matrix) {
                        m_mesh_matrix[id] = matrix;
                        ed.add("{\"op\":\"xform\",\"id\":" + json_escape(id) + ",\"matrix\":" + json_matrix(matrix) + "}",
                               std::vector<char>(), "xform " + id);
                        ++m_sent_xform;
                    }
                    continue;
                }
                m_mesh_sig[id] = sig;
                m_mesh_matrix[id] = matrix;
                std::string what = "mesh " + id + " : " + std::to_string(md.points.size() / 3) + " sommets, "
                                 + std::to_string(md.triangles.size() / 3) + " triangles, " + md.note;
                ed.add("{\"op\":\"mesh\",\"id\":" + json_escape(id) + ",\"matrix\":" + json_matrix(matrix)
                       + ",\"material\":null" + (subdiv ? ",\"subdiv\":" + std::to_string(subdiv) : std::string())
                       + vis + ",\"arrays\":" + arr.json() + "}", std::move(arr.payload), what);
                ++m_sent_mesh;
            }
        }
        for (auto it = m_mesh_sig.begin(); it != m_mesh_sig.end();) {
            if (present.count(it->first)) { ++it; continue; }
            ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
            ++m_sent_delete;
            m_mesh_matrix.erase(it->first);
            it = m_mesh_sig.erase(it);
        }
        // Ensembles d'instances d'abord, formes ensuite (une forme ne se
        // retire qu'une fois plus rien ne l'utilise).
        for (auto it = m_set_sig.begin(); it != m_set_sig.end();) {
            if (sets_present.count(it->first)) { ++it; continue; }
            ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
            ++m_sent_delete;
            it = m_set_sig.erase(it);
        }
        for (auto it = m_shape_sig.begin(); it != m_shape_sig.end();) {
            if (shapes_present.count(it->first)) { ++it; continue; }
            ed.add("{\"op\":\"delete\",\"id\":" + json_escape(it->first) + "}", std::vector<char>(), "delete " + it->first);
            ++m_sent_delete;
            it = m_shape_sig.erase(it);
        }

        // --- camera --------------------------------------------------------
        sync_camera(ed);

        // --- lumieres ------------------------------------------------------
        std::map<std::string, bool> lights_present;
        if (ModuleGroup *group = group_of(layer, "__lights__")) {
            CoreArray<OfObject *> objects;
            group->get_objects(objects);
            for (unsigned i = 0; i < objects.get_count(); ++i) {
                OfObject *obj = objects[i];
                // Le groupe par defaut est celui des objets du contexte
                // (mesure : camera et geometries y sont aussi). Lumieres seules.
                if (!obj || !obj->is_kindof("Light")) continue;
                std::string header;
                std::vector<char> payload;
                const std::string id = str(obj->get_full_name());
                if (!light_message(obj, id, header, payload)) continue;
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

    void sync_camera(Edits& ed) {
        const OfAttr *a = get_object()->get_attribute("active_camera");
        OfObject *cam = a ? a->get_object() : 0;
        ModuleSceneItem *item = cam ? cam->get_module<ModuleSceneItem>() : 0;
        m_no_camera = (item == 0);
        if (!item) {
            warn_once("nocam", "aucune camera active : rien ne sera rendu (attribut Active Camera du layer)");
            return;
        }
        m_warned.erase("nocam");
        const double w = (double)get_width(), h = (double)get_height();
        const double aspect = (h > 0.0) ? w / h : 1.0;
        const std::string cname = str(cam->get_full_name());
        auto num = [&](const char *n, double fb) { const OfAttr *x = cam->get_attribute(n); return x ? x->get_double() : fb; };
        const GMathMatrix4x4d& cm = item->get_global_matrix();
        std::string kind = "perspective", extra;
        double hfov = 45.0;
        double focal = 0.0;   // en unites de scene (metres : focal_length vaut 0.05 par defaut)
        if (cam->is_kindof("CameraOrthographic")) {
            // `size` = etendue VERTICALE (docs/clarisse-render-aov.md §4.1) :
            // largeur = size x rapport de l'image.
            kind = "orthographic";
            const double sz = num("size", 1.0);
            extra += ",\"ortho_width\":" + json_number(sz * aspect)
                   + ",\"screen_window\":[" + json_number(-sz * aspect / 2) + "," + json_number(sz * aspect / 2)
                   + "," + json_number(-sz / 2) + "," + json_number(sz / 2) + "]";
        } else if (cam->is_kindof("CameraPanoramic")) {
            // Latitude-longitude 360 x 180 : la camera `environment` de LuxCore.
            kind = "spherical";
            const double hf = num("horizontal_field_of_view", 360.0), vf = num("vertical_field_of_view", 180.0);
            if (hf < 359.9 || vf < 179.9)
                warn_once("campano:" + cname, "camera " + cname + " : panoramique partielle (" + std::to_string((int)hf)
                          + " x " + std::to_string((int)vf) + ") rendue en 360 x 180");
            if (const OfAttr *st = cam->get_attribute("stereoscopic_mode"))
                if (st->get_long() != 0) warn_once("camstereo:" + cname, "camera " + cname + " : stereoscopie non traduite (oeil central)");
        } else {
            if (cam->is_kindof("CameraFisheye"))
                warn_once("camfish:" + cname, "camera " + cname + " : fisheye non disponible dans LuxCore, rendue en perspective");
            // CameraPerspective : `field_of_view` est VERTICAL (doc de reference,
            // CameraPerspective.html : « Horizontal fov is computed accordingly
            // using the image aspect ratio »). CameraPerspectiveAdvanced (et
            // CameraBokeh) portent `horizontal_field_of_view` et la focale.
            if (cam->is_kindof("CameraFisheye")) {
                // Angle du fisheye pris comme champ horizontal, plafonne : une
                // perspective ne depasse pas 180 degres.
                hfov = num("field_of_view", 180.0);
            } else if (cam->get_attribute("focal_length") && cam->get_attribute("horizontal_aperture")) {
                // Camera avancee (et CameraBokeh) : cadrage par focale, film,
                // fit_mode et film_offset, formules du generateur de rayons de
                // Clarisse (ray_generator_camera_perspective_impl.h:149-232,
                // docs/clarisse-render-aov.md §4.3). Etendue de l'image en
                // TANGENTES (plan a distance 1) : x dans [-Sx/2+Ox, Sx/2+Ox].
                focal = num("focal_length", 0.05);
                const double hap = num("horizontal_aperture", 0.036), vap = num("vertical_aperture", 0.024);
                const OfAttr *fm = cam->get_attribute("fit_mode");
                long fit = fm ? fm->get_long() : 0;
                if (fit == 3) fit = (aspect >= hap / vap) ? 0 : 1;          // Fill
                double sx, sy;
                if (fit == 1) { sy = vap / focal; sx = sy * aspect; }      // Vertical
                else if (fit == 2) { sx = hap / focal; sy = vap / focal; } // Remap
                else { sx = hap / focal; sy = sx / aspect; }               // Horizontal
                const OfAttr *fo = cam->get_attribute("film_offset");
                const double ox = fo ? fo->get_double(0) / focal : 0.0, oy = fo ? fo->get_double(1) / focal : 0.0;
                hfov = 2.0 * atan(sx * 0.5) * 180.0 / LUX_PI;
                // screen_window normalise par tan(fov/2) (contract-changes,
                // etude Render/AOV §8.3) : [-1, 1] en x sans decalage.
                const double t = sx * 0.5;
                if (ox != 0.0 || oy != 0.0 || fit == 2 || fabs(sy - sx / aspect) > 1e-9) {
                    extra += ",\"screen_window\":[" + json_number((-sx / 2 + ox) / t) + "," + json_number((sx / 2 + ox) / t)
                           + "," + json_number((-sy / 2 + oy) / t) + "," + json_number((sy / 2 + oy) / t) + "]";
                }
            } else if (const OfAttr *hf = cam->get_attribute("horizontal_field_of_view")) {
                hfov = hf->get_double();
                focal = num("focal_length", 0.05);
            } else if (const OfAttr *vf = cam->get_attribute("field_of_view")) {
                const double v = vf->get_double() * LUX_PI / 180.0;
                hfov = 2.0 * atan(tan(v * 0.5) * aspect) * 180.0 / LUX_PI;
                // CameraPerspective n'a pas de focale : Clarisse prend 0,05 pour
                // la profondeur de champ (doc de f_stop « pour une focale de
                // 5 cm », impl:379 -- docs/clarisse-render-aov.md §4.3).
                focal = 0.05;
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
            // Profondeur de champ (v2.5) : lens_radius = focale / (2 f-stop),
            // en unites de scene ; mise au point par distance ou par objet.
            const OfAttr *dof = cam->get_attribute("enable_dof");
            if (dof && dof->get_bool() && focal > 0.0) {
                const double fstop = num("f_stop", 5.6);
                double focus = num("focus_distance", 5.0);
                const OfAttr *fo = cam->get_attribute("focus_object");
                OfObject *fobj = fo ? fo->get_object() : 0;
                ModuleSceneItem *fitem = fobj ? fobj->get_module<ModuleSceneItem>() : 0;
                if (fitem) {
                    // distance le long de l'axe de visee (-Z local de la camera)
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
                if (const OfAttr *bl = cam->get_attribute("blades")) {
                    if (bl->get_long() >= 3) extra += ",\"blades\":" + std::to_string(bl->get_long());
                }
            }
        }
        const std::string header = "{\"op\":\"camera\",\"kind\":" + json_escape(kind)
                                 + ",\"matrix\":" + json_matrix(to16(cm)) + extra + "}";
        if (header == m_camera_sig) return;
        m_camera_sig = header;
        ed.add(header, std::vector<char>(), "camera " + str(cam->get_full_name()));
        ++m_sent_camera;
    }

    // Lumieres physiques de Clarisse 5 (classes et attributs lus dans cnode,
    // docs/luxcore-layer.md §2). Intensite envoyee = intensity * 2^exposure.
    bool light_message(OfObject *obj, const std::string& id, std::string& header, std::vector<char>& payload) {
        ModuleSceneItem *item = obj->get_module<ModuleSceneItem>();
        if (!item) return false;
        if (const OfAttr *en = obj->get_attribute("enable")) if (!en->get_bool()) return false;
        std::string kind, extra;
        Arrays arr;
        auto num = [&](const char *n, double fb) { const OfAttr *x = obj->get_attribute(n); return x ? x->get_double() : fb; };
        if (obj->is_kindof("LightPhysicalSphere") || obj->is_kindof("LightPhysicalPoint")) {
            kind = "point";
            extra = ",\"size\":" + json_number(num("radius", 0.0));
        } else if (obj->is_kindof("LightPhysicalSpot")) {
            kind = "spot";
            // cone_angle de Clarisse = angle TOTAL (doc : « field angle of the outgoing
            // beam ») ; LuxCore coneangle = demi-angle.
            extra = ",\"cone_deg\":" + json_number(0.5 * num("cone_angle", 30.0)) + ",\"size\":" + json_number(num("radius", 0.0));
        } else if (obj->is_kindof("LightPhysicalDistant")) {
            kind = "distant";
            extra = ",\"cone_deg\":" + json_number(num("angle", 0.0));
        } else if (obj->is_kindof("LightPhysicalPlane")) {
            // Carre de cote 2*radius (ou disque de rayon radius) dans le plan
            // XY local, face emettrice vers -Z local (comme une camera
            // Clarisse) : a verifier contre un rendu Clarisse.
            kind = "area";
            const double r = num("radius", 1.0);
            const OfAttr *shape = obj->get_attribute("shape");
            std::vector<float> pts;
            std::vector<uint32_t> tri;
            if (shape && shape->get_long() == 1) {
                const int seg = 32;
                pts.push_back(0.f); pts.push_back(0.f); pts.push_back(0.f);
                for (int s = 0; s < seg; ++s) {
                    const double t = 2.0 * LUX_PI * s / seg;
                    pts.push_back((float)(r * cos(t))); pts.push_back((float)(r * sin(t))); pts.push_back(0.f);
                }
                for (int s = 0; s < seg; ++s) {   // normale -Z : sens horaire vu de +Z
                    tri.push_back(0); tri.push_back(1 + (s + 1) % seg); tri.push_back(1 + s);
                }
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
        } else if (obj->is_kindof("LightPhysicalEnvironment")) {
            kind = "env";
            const OfAttr *c = obj->get_attribute("color");
            OfObject *tex = c ? c->get_texture() : 0;                    // of_attr.h:1924
            const OfAttr *file = tex ? tex->get_attribute("filename") : 0;
            if (file && !str(file->get_string()).empty()) extra = ",\"file\":" + json_escape(str(file->get_string()));
        } else {
            warn_once("light:" + id, id + " (" + str(obj->get_class_name()) + ") : type de lumiere non traduit en v1, ignore");
            return false;
        }
        const OfAttr *c = obj->get_attribute("color");
        const double r = c ? c->get_double(0) : 1.0, g = c ? c->get_double(1) : 1.0, b = c ? c->get_double(2) : 1.0;
        const double intensity = num("intensity", 1.0) * pow(2.0, num("exposure", 0.0));
        header = "{\"op\":\"light\",\"id\":" + json_escape(id) + ",\"kind\":" + json_escape(kind)
               + ",\"matrix\":" + json_matrix(to16(item->get_global_matrix()))
               + ",\"color\":[" + json_number(r) + "," + json_number(g) + "," + json_number(b) + "]"
               + ",\"intensity\":" + json_number(intensity)
               // v2.6 : un groupe de radiance par lumiere, numero stable pour la
               // vie du layer (AOV RADIANCE_GROUP <n>).
               + ",\"group\":" + std::to_string(light_group(id))
               // unseen_by_camera vaut `yes` par defaut sur toutes les lumieres
               // physiques (LightPhysical.html) : Clarisse ne les montre pas a la
               // camera -- un environnement ne fait pas le fond.
               + ",\"camera_visible\":" + (obj->get_attribute("unseen_by_camera")
                                           && obj->get_attribute("unseen_by_camera")->get_bool() ? "false" : "true")
               + extra + "}";
        payload = std::move(arr.payload);
        return true;
    }

    std::string render_header(bool force_final = false) {
        const bool final_mode = force_final || attr_long("render_mode", 0) == 1;
        double halt_time = 0.0;
        if (const OfAttr *ht = get_object()->get_attribute("halt_time")) halt_time = ht->get_double();
        return std::string("{\"op\":\"render\",\"mode\":") + (final_mode ? "\"final\"" : "\"interactive\"")
             + ",\"caustics\":" + (attr_bool("caustics", false) ? "true" : "false")
             + (final_mode ? ",\"halt_spp\":" + std::to_string(attr_long("halt_spp", 256)) : std::string())
             + (final_mode && halt_time > 0.0 ? ",\"halt_time\":" + json_number(halt_time) : std::string()) + "}";
    }

    // Tout ce qu'il faut envoyer avant de rendre l'image. Fil d'evaluation.
    // Attente de la fin d'un rendu final, dans le fil d'evaluation : jusqu'a
    // status.state = done ET une image publiee apres la demande. Rend la main
    // si Clarisse interrompt l'evaluation (stop envoye au serveur, on garde
    // ce qui est rendu), si le serveur meurt, ou au-dela du garde-fou.
    void wait_final(AppBase& app, unsigned long long frame_before, bool gui) {
        double halt_time = 0.0;
        if (const OfAttr *ht = get_object()->get_attribute("halt_time")) halt_time = ht->get_double();
        const double limit = halt_time > 0.0 ? halt_time + 120.0 : 6.0 * 3600.0;
        const auto t0 = std::chrono::steady_clock::now();
        LLOG(m_name << " : rendu final bloquant (halt_spp " << attr_long("halt_spp", 256)
                 << (halt_time > 0.0 ? ", halt_time " + std::to_string(halt_time) + " s" : std::string()) << ")");
        std::string end_reason = "termine";
        const unsigned long long done_before = m_link.status().done_count;
        for (;;) {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
            for (const std::string& line : m_link.drain_messages()) LLOG(m_name << " : " << line);
            const double elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
            if (m_link.broken()) { end_reason = "serveur perdu pendant le rendu final"; break; }
            const LuxStatus s = m_link.status();
            if (s.done_count > done_before && m_link.peek_frame() > frame_before) break;
            // Interruption par l'utilisateur : en interface seulement. Dans
            // cnode <projet>, must_stop_evaluation() repond vrai des le premier
            // rendu (mesure : 1000 rendus avortes en 300 s, aucun fichier) ;
            // le batch n'a de toute facon personne pour interrompre.
            if (gui && (app.must_stop_evaluation() || app.is_evaluation_interrupted())) {   // app_base.h:200-201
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
        const LuxStatus s = m_link.status();
        const double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        if (end_reason == "termine") LLOG(m_name << " : rendu final " << end_reason << " en " << secs << " s, " << s.spp << " spp");
        else LWARN(m_name << " : rendu final " << end_reason << " apres " << secs << " s, " << s.spp << " spp");
    }

    // blocking : rendu final attendu par l'evaluation (batch ou mode Final) ;
    // le message render part alors a chaque fois, c'est une demande d'image.
    void update_server(int w, int h, bool blocking = false, bool full_quality = true) {
        std::lock_guard<std::mutex> lock(m_sync_mutex);
        if (!ensure_server(w, h)) { m_settings_dirty = false; m_pending_dirt = 0; m_light_dirt = 0; m_camera_dirt = 0; return; }
        const bool full = !m_exported;
        if (full) {
            m_mesh_sig.clear(); m_mesh_matrix.clear(); m_light_sig.clear(); m_shape_sig.clear(); m_set_sig.clear();
            m_camera_sig.clear(); m_render_sig.clear();
        }
        const int dirt = m_pending_dirt.exchange(0);
        const int light_dirt = m_light_dirt.exchange(0), camera_dirt = m_camera_dirt.exchange(0);
        Edits ed;
        if (full || dirt != 0 || light_dirt != 0 || camera_dirt != 0) {
            const auto t0 = std::chrono::steady_clock::now();
            sync_scene(full, dirt, ed);
            const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
            if (full || !ed.msgs.empty()) {
                char hex[32];
                snprintf(hex, sizeof(hex), "0x%x/0x%x/0x%x", dirt, light_dirt, camera_dirt);
                LLOG(m_name << " : " << (full ? "export complet" : "mise a jour") << " (salissure " << hex << ") : "
                         << ed.msgs.size() << " message(s) en " << ms << " ms");
            }
        }
        if (!ed.msgs.empty()) {
            send("{\"op\":\"begin\"}", std::vector<char>(), "begin");
            for (size_t i = 0; i < ed.msgs.size(); ++i) {
                if (full || attr_bool("log_messages", false)) LLOG(m_name << " :   " << ed.what[i]);
                send(ed.msgs[i].first, std::move(ed.msgs[i].second), ed.what[i]);
            }
            send("{\"op\":\"end\"}", std::vector<char>(), "end");
        }
        m_exported = true;
        m_settings_dirty = false;
        // Seuls les appels en pleine qualite decident du mode de rendu : un
        // apercu reduit pendant un rendu final renverrait sinon le serveur en
        // interactif (mesure, banc --batch).
        if (!full_quality) return;
        const std::string rh = render_header(blocking);
        if (rh != m_render_sig || blocking) {
            m_render_sig = rh;
            send(rh, std::vector<char>(), "render");
            LLOG(m_name << " : " << rh);
        }
    }
};

// ---------------------------------------------------------------------------
// Callbacks
// ---------------------------------------------------------------------------

IX_BEGIN_DECLARE_MODULE_CALLBACKS(LayerLux, ModuleLayerCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
    static const ImageCanvas *get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                                        const GMathVec4f *region);
IX_END_DECLARE_MODULE_CALLBACKS(LayerLux)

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
IX_MODULE_CLBK::get_image(OfObject& object, const ModuleImageQuality::Level& quality,
                          const GMathVec4f *region)
{
    LayerLuxModule *m = (LayerLuxModule *)object.get_module();
    if (!m) return &ImageCanvas::get_no_image();
    m->m_armed = true;
    const int w = (int)m->get_width(), h = (int)m->get_height();   // module_layer.h:65-67
    if (w <= 0 || h <= 0) return &ImageCanvas::get_no_image();

    // Rendu final BLOQUANT (docs/clarisse-render-aov.md §1.3) : en mode Final,
    // et hors interface (cnode, Render Manager en batch -- un seul get_image
    // par frame, ecrit tel quel), l'evaluation attend la fin du rendu. Les
    // bancs cnode qui veulent l'interactif le demandent par
    // CLARISSE_LUX_CNODE_INTERACTIVE.
    const bool gui = app_type(object.get_application()) == AppBase::TYPE_GUI;
    const bool blocking = quality == ModuleImageQuality::QUALITY_FULL
        && (m->attr_long("render_mode", 0) == 1 || (!gui && !getenv("CLARISSE_LUX_CNODE_INTERACTIVE")));
    if (quality == ModuleImageQuality::QUALITY_FULL) m->m_final_mode = blocking;
    m->update_server(w, h, blocking, quality == ModuleImageQuality::QUALITY_FULL);
    // Releve APRES la synchronisation : un changement de resolution recree la
    // memoire partagee, dont les numeros d'image repartent de 1 (mesure : un
    // releve fait avant faisait attendre indefiniment). Le render vient d'etre
    // mis en file, aucune image du rendu final n'a encore pu etre publiee.
    const unsigned long long frame_before = m->m_link.peek_frame();
    if (blocking && m->m_link.server_started() && !m->m_no_camera) m->wait_final(object.get_application(), frame_before, gui);

    // Voie 1 : la derniere image publiee, tout de suite, quelle que soit la
    // qualite demandee (prepare_source_image recopie et redimensionne le
    // canvas rendu ; il reste a nous -- rendu-interactif.md §2).
    std::lock_guard<std::mutex> lock(m->m_canvas_mutex);
    ImageCanvas *& canvas = m->m_canvases[quality];
    if (!canvas || (int)canvas->get_width() != w || (int)canvas->get_height() != h) {
        delete canvas;
        canvas = new ImageCanvas((unsigned)w, (unsigned)h, 4u);   // image_canvas.h:37
        if (!canvas->get_image()) {
            const GMathVec4i full(0, 0, w, h);
            canvas->create_image(&full);
        }
    }
    ImageMap *map = canvas->get_image();                           // image_canvas.h:169
    const GMathVec4i window = canvas->get_visible_window();
    if (!map || window[2] <= 0 || window[3] <= 0) return &ImageCanvas::get_no_image();
    std::vector<float> buffer;
    unsigned long long frame = 0;
    unsigned spp = 0, flags = 0;
    if (m->m_no_camera) {
        static const float bg[3] = { 0.02f, 0.02f, 0.025f }, fg[3] = { 0.85f, 0.85f, 0.85f };
        std::vector<std::string> lines;
        lines.push_back("LuxCore (LayerLux)");
        lines.push_back("");
        lines.push_back("Aucune camera active : choisir l'attribut Active Camera du layer.");
        luxfont::draw(buffer, window[2], window[3], lines, bg, fg);
    } else if (!m->m_link.read_image(buffer, window[2], window[3], FLIP_ROWS, frame, spp, flags)) {
        // Pas encore d'image LuxCore (demarrage, relance, echec) : l'etat est
        // ecrit dans l'image elle-meme -- production ready, critere 1.
        static const float bg[3] = { 0.02f, 0.02f, 0.025f }, fg[3] = { 0.85f, 0.85f, 0.85f };
        luxfont::draw(buffer, window[2], window[3], m->message_lines(), bg, fg);
    }
    map->fill_from_buffer_rgba(window, buffer.data());              // image_map.h:256
    if (quality == ModuleImageQuality::QUALITY_FULL && (frame <= 1 || frame % 50 == 0)) {
        LLOG(m->m_name << " : get_image " << w << "x" << h << ", image " << frame
                 << ", " << spp << " spp, drapeaux " << flags);
    }
    return canvas;
}
