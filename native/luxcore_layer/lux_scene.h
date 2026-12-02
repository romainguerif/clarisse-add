// lux_scene.h -- lecture de la scene Clarisse pour le pont LuxCore : journal,
// matrices, maillages (et leurs shading groups), materiaux.
//
// Partage par les deux classes du module (LayerLux et LayerLuxSimple, voir
// lux_layer_impl.h). Tout est `static` ou `inline` : chaque unite de
// compilation en a sa copie.
//
// Appels du SDK : tous trouves dans un en-tete de J:\Clarisse-SDK\include,
// liste avec fichier:ligne dans docs/luxcore-layer.md §2 et §14.

#ifndef LUX_SCENE_H
#define LUX_SCENE_H

#include <of_app.h>
#include <of_object.h>
#include <of_attr.h>
#include <module_geometry.h>
#include <poly_mesh.h>
#include <geometry_object.h>
#include <geometry_point_cloud.h>
#include <core_log.h>

#include "lux_link.h"
#include "lux_prims.h"

#include <cstdint>
#include <map>
#include <math.h>
#include <mutex>
#include <set>
#include <sstream>
#include <stdio.h>
#include <stdlib.h>
#include <string>
#include <string.h>
#include <time.h>
#include <unordered_map>
#include <vector>

#define LUX "[LayerLux] "
static const double LUX_PI = 3.14159265358979323846;

// ---------------------------------------------------------------------------
// Journal : fenetre Log + fichier %APPDATA%\Isotropix\Clarisse\luxcore_layer.log
// vide ligne a ligne (au plantage, la derniere ligne dit ou l'on en etait).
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
#define LERR(msg)  do { std::ostringstream _s; _s << msg; const std::string _l = _s.str(); \
                        LOG_ERROR(LUX << _l.c_str()); lux_file("ERREUR", _l); } while (0)
#define LWARN(msg) do { std::ostringstream _s; _s << msg; const std::string _l = _s.str(); \
                        LOG_WARNING(LUX << _l.c_str()); lux_file("WARN", _l); } while (0)

static inline std::string str(const CoreString& s) { return s.get_data() ? std::string(s.get_data()) : std::string(); }

// Lecture d'attributs sans risque (attribut absent -> valeur de repli).
static inline const OfAttr *attr_of(const OfObject *o, const char *n) { return o ? o->get_attribute(n) : 0; }
static inline double attr_d(const OfObject *o, const char *n, double fb, unsigned i = 0)
{
    const OfAttr *a = attr_of(o, n);
    return (a && a->get_value_count() > i) ? a->get_double(i) : fb;
}
static inline long attr_l(const OfObject *o, const char *n, long fb)
{
    const OfAttr *a = attr_of(o, n);
    return a ? a->get_long() : fb;
}
static inline bool attr_b(const OfObject *o, const char *n, bool fb)
{
    const OfAttr *a = attr_of(o, n);
    return a ? a->get_bool() : fb;
}
static inline std::string attr_s(const OfObject *o, const char *n)
{
    const OfAttr *a = attr_of(o, n);
    return a ? str(a->get_string()) : std::string();
}
static inline OfObject *attr_o(const OfObject *o, const char *n, unsigned i = 0)
{
    const OfAttr *a = attr_of(o, n);
    return (a && a->get_value_count() > i) ? a->get_object(i) : 0;
}
static inline std::string full_name(const OfObject *o) { return o ? str(o->get_full_name()) : std::string(); }
static inline std::string class_name(const OfObject *o) { return o ? str(o->get_class_name()) : std::string(); }
static inline bool starts_with(const std::string& s, const char *p) { return s.compare(0, strlen(p), p) == 0; }

// ---------------------------------------------------------------------------
// Matrices, tableaux, empreintes
// ---------------------------------------------------------------------------

// Matrice 4x4 de Clarisse, ligne par ligne : get_item(ligne, colonne)
// (gmath_matrix4x4.h:929-930). Convention p' = M p, translation dans la 4e
// COLONNE (valeurs 3, 7, 11 du tableau envoye).
struct Matrix16 {
    double v[16];
    bool operator==(const Matrix16& o) const { for (int i = 0; i < 16; ++i) if (v[i] != o.v[i]) return false; return true; }
    bool operator!=(const Matrix16& o) const { return !(*this == o); }
};

static inline Matrix16 to16(const GMathMatrix4x4d& m)
{
    Matrix16 r;
    for (unsigned i = 0; i < 4; ++i)
        for (unsigned j = 0; j < 4; ++j)
            r.v[i * 4 + j] = m.get_item(i, j);
    return r;
}

static inline std::string json_matrix(const Matrix16& m)
{
    std::string s = "[";
    for (int i = 0; i < 16; ++i) { if (i) s += ","; s += json_number(m.v[i]); }
    return s + "]";
}

// Tableaux binaires d'un message (contrat §2) : poses bout a bout dans la
// charge, decrits dans l'en-tete. `count` = nombre de SCALAIRES.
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

// Empreinte par mots de 64 bits (un maillage d'1 M de triangles fait ~20 Mo).
static inline uint64_t fnv1a(const char *p, size_t size, uint64_t h = 1469598103934665603ull)
{
    const size_t words = size / 8;
    for (size_t i = 0; i < words; ++i) {
        uint64_t w;
        memcpy(&w, p + i * 8, 8);
        h ^= w;
        h *= 1099511628211ull;
        h ^= h >> 29;
    }
    for (size_t i = words * 8; i < size; ++i) { h ^= (unsigned char)p[i]; h *= 1099511628211ull; }
    return h;
}
static inline uint64_t fnv1a(const std::vector<char>& d, uint64_t h = 1469598103934665603ull) { return fnv1a(d.data(), d.size(), h); }
static inline uint64_t str_hash(const std::string& t) { return fnv1a(t.data(), t.size()); }

// ---------------------------------------------------------------------------
// Maillages
// ---------------------------------------------------------------------------

// Une polymesh triangulee, prete a partir. Les UV et normales de Clarisse
// sont par coin de polygone (indexees) ; le contrat les veut par sommet. Les
// sommets sont dedoubles la ou un meme point porte des UV ou des normales
// differentes (couture), et seulement la.
struct MeshData {
    std::vector<float> points, normals, uvs;
    std::vector<uint32_t> triangles;
    std::vector<uint32_t> tri_sg;   // shading group de chaque triangle (vide : un seul groupe)
    std::string note;               // ce qui a ete lu ou ignore, pour le journal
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

static bool read_polymesh(const PolyMesh& mesh, MeshData& md, bool want_sg)
{
    const GeometryPointCloud *cloud = mesh.PolyMesh::get_point_cloud();
    if (!cloud) return false;
    const unsigned npts = cloud->get_point_count();
    CoreArray<unsigned int> vidx, vcount;
    mesh.get_polygon_vertex_indices(vidx);    // poly_mesh.h:200
    mesh.get_polygon_vertex_count(vcount);    // poly_mesh.h:205
    const unsigned ncorner = vidx.get_count();
    if (npts == 0 || ncorner == 0) return false;

    std::vector<uint32_t> uv_corner;
    CoreArray<GMathVec3f> uv_values;
    if (mesh.PolyMesh::get_uv_map_count() > 0) {
        CoreArray<unsigned int> uv_idx;
        std::string how;
        if (mesh.PolyMesh::get_polygon_uv_map_data(0, uv_values, uv_idx, true)
            && corner_indices(uv_idx, uv_values.get_count(), ncorner, npts, vidx, uv_corner, how)) {
            md.note += "UV " + how + " (" + std::to_string(uv_values.get_count()) + ")";
        } else {
            md.note += "UV ignorees";
            uv_corner.clear();
        }
    } else {
        md.note += "pas d'UV";
    }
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

    // Chemin rapide : chaque point n'a qu'UNE UV et UNE normale (grille,
    // maillage sans couture) -> attributs ranges par point, sans table de
    // hachage (docs/luxcore-layer.md §9).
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
        for (unsigned c = 0; c < ncorner; ++c) {
            if (vidx[c] >= npts) return false;
            corner_vertex[c] = vidx[c];
        }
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
            if (k.p >= npts) return false;
            const uint32_t v = (uint32_t)(md.points.size() / 3);
            seen.emplace(k, v);
            corner_vertex[c] = v;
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
    // Revue L-17 : positions non finies (NaN, infini) -> 0, sur tous les chemins.
    unsigned bad = 0;
    for (float& v : md.points) if (!(v == v && v < 3.0e38f && v > -3.0e38f)) { v = 0.0f; ++bad; }
    if (bad) md.note += ", " + std::to_string(bad) + " coordonnees non finies remplacees par 0";
    // Shading group de chaque polygone (poly_mesh.h:210) : un `mesh` par
    // groupe (contrat v2.3).
    CoreArray<unsigned int> poly_sg;
    if (want_sg) mesh.get_polygon_shading_groups(poly_sg);
    const bool has_sg = want_sg && poly_sg.get_count() == vcount.get_count();
    // Triangulation en eventail (un n-gone concave serait mal decoupe).
    unsigned cursor = 0;
    for (unsigned f = 0; f < vcount.get_count(); ++f) {
        const unsigned n = vcount[f];
        if (cursor + n > ncorner) break;
        for (unsigned k = 1; k + 1 < n; ++k) {
            md.triangles.push_back(corner_vertex[cursor]);
            md.triangles.push_back(corner_vertex[cursor + k]);
            md.triangles.push_back(corner_vertex[cursor + k + 1]);
            if (has_sg) md.tri_sg.push_back(poly_sg[f]);
        }
        cursor += n;
    }
    return !md.triangles.empty();
}

// Decoupe un maillage par shading group, en compactant les sommets de chaque
// morceau. Rend les numeros de groupe presents, dans l'ordre croissant.
static std::vector<uint32_t> split_by_sg(const MeshData& md, std::map<uint32_t, MeshData>& parts)
{
    std::vector<uint32_t> used;
    if (md.tri_sg.size() * 3 != md.triangles.size()) return used;
    const size_t nv = md.points.size() / 3;
    std::map<uint32_t, std::vector<uint32_t>> remap;
    for (size_t t = 0; t < md.tri_sg.size(); ++t) {
        const uint32_t g = md.tri_sg[t];
        MeshData& p = parts[g];
        std::vector<uint32_t>& rm = remap[g];
        if (rm.empty()) rm.assign(nv, 0xFFFFFFFFu);
        for (int c = 0; c < 3; ++c) {
            const uint32_t v = md.triangles[t * 3 + c];
            if (v >= nv) continue;
            if (rm[v] == 0xFFFFFFFFu) {
                rm[v] = (uint32_t)(p.points.size() / 3);
                p.points.insert(p.points.end(), md.points.begin() + v * 3, md.points.begin() + v * 3 + 3);
                if (!md.normals.empty()) p.normals.insert(p.normals.end(), md.normals.begin() + v * 3, md.normals.begin() + v * 3 + 3);
                if (!md.uvs.empty()) p.uvs.insert(p.uvs.end(), md.uvs.begin() + v * 2, md.uvs.begin() + v * 2 + 2);
            }
            p.triangles.push_back(rm[v]);
        }
    }
    for (auto& kv : parts) { used.push_back(kv.first); kv.second.note = md.note; }
    return used;
}

static Arrays mesh_arrays(const MeshData& md)
{
    Arrays arr;
    arr.add("points", "f32", md.points.data(), md.points.size());
    arr.add("triangles", "u32", md.triangles.data(), md.triangles.size());
    if (!md.normals.empty()) arr.add("normals", "f32", md.normals.data(), md.normals.size());
    if (!md.uvs.empty()) arr.add("uvs", "f32", md.uvs.data(), md.uvs.size());
    return arr;
}

// La geometrie d'un objet. Polymesh (et sa subdivision, laissee au serveur :
// la cage + le niveau) ou primitive analytique tessellee ici (lux_prims.h).
static bool object_mesh(OfObject *obj, ModuleGeometry *geo, MeshData& md, int& subdiv, std::string& why, bool want_sg)
{
    subdiv = 0;
    const GeometryObject *g = geo->get_geometry(true);                     // module_geometry.h:189
    if (const PolyMesh *mesh = g ? CoreBaseObject::cast<PolyMesh>(g) : 0) {
        if (!read_polymesh(*mesh, md, want_sg)) { why = "maillage vide ou illisible"; return false; }
        if (attr_b(obj, "enable_subdivision_surface", false)) {
            // GeometryPolymesh.html : `raytrace_tessellation_level` = niveau de rendu.
            subdiv = (int)attr_l(obj, "raytrace_tessellation_level", 2);
            if (subdiv < 1) subdiv = 1;
            if (subdiv > 6) subdiv = 6;
            md.note += ", subdivision niveau " + std::to_string(subdiv) + " (au serveur)";
        }
        return true;
    }
    luxprims::Mesh pm;
    if (obj->is_kindof("GeometrySphere")) {
        luxprims::sphere(pm, attr_d(obj, "radius", 0.5));
    } else if (obj->is_kindof("GeometryBox")) {
        luxprims::box(pm, attr_d(obj, "size", 1.0, 0), attr_d(obj, "size", 1.0, 1), attr_d(obj, "size", 1.0, 2));
    } else if (obj->is_kindof("GeometryCylinder")) {
        luxprims::cylinder(pm, attr_d(obj, "radius", 0.5), attr_d(obj, "height", 1.0), attr_b(obj, "show_caps", false));
    } else {
        why = "type de geometrie non pris en charge (" + std::string(g ? str(g->get_class_info_name()) : "aucune geometrie") + ")";
        return false;
    }
    md.points.swap(pm.points);
    md.normals.swap(pm.normals);
    md.uvs.swap(pm.uvs);
    md.triangles.swap(pm.triangles);
    md.note = "primitive " + class_name(obj) + " tessellee par le layer";
    return true;
}

// Visibilites par objet (v2.6) : seulement ce qui differe du defaut.
static std::string visibility_json(const OfObject *o)
{
    const bool cam = !attr_b(o, "unseen_by_camera", false), refl = !attr_b(o, "unseen_by_reflections", false),
               refr = !attr_b(o, "unseen_by_refractions", false), gi = !attr_b(o, "unseen_by_gi", false);
    const bool sh = attr_b(o, "cast_shadows", true);
    if (cam && refl && refr && gi && sh) return std::string();
    return std::string(",\"visibility\":{\"camera\":") + (cam ? "true" : "false")
         + ",\"reflections\":" + (refl ? "true" : "false") + ",\"refractions\":" + (refr ? "true" : "false")
         + ",\"gi\":" + (gi ? "true" : "false") + ",\"shadows\":" + (sh ? "true" : "false") + "}";
}

// ---------------------------------------------------------------------------
// Materiaux (contrat v2.2 a v2.4, docs/luxcore-materials.md « Lire un node »)
//
// Un export par synchronisation : on part des materiaux affectes, on parcourt
// le graphe en profondeur, chaque node n'est lu qu'une fois. Sortie : la liste
// ordonnee des messages `texture` puis `material` (post-fixe : un materiau
// reference par un mix part avant le mix). Les ids sont les noms complets
// Clarisse (assainis par le serveur). Un materiau illisible -> id vide (le
// serveur met son gris) et un avertissement.
// ---------------------------------------------------------------------------

static const char *HOLDOUT_ID = "lux:holdout";

struct MatExport {
    typedef std::vector<std::pair<std::string, std::string>> Props;   // nom -> JSON brut
    std::vector<std::pair<std::string, std::string>> textures, materials;   // (id, en-tete)
    std::map<std::string, std::string> resolved;   // node -> id envoye ("" = gris)
    std::set<std::string> busy;                    // garde contre les boucles
    std::vector<std::string> warnings;             // a journaliser (une fois par cle)
    int depth = 0;

    void warn(const std::string& w) { warnings.push_back(w); }

    static std::string props_json(const Props& p) {
        std::string s = "{";
        for (size_t i = 0; i < p.size(); ++i) { if (i) s += ","; s += json_escape(p[i].first) + ":" + p[i].second; }
        return s + "}";
    }
    static std::string rgb(double r, double g, double b) {
        return "[" + json_number(r) + "," + json_number(g) + "," + json_number(b) + "]";
    }
    static std::string tex_ref(const std::string& id) { return "{\"tex\":" + json_escape(id) + "}"; }
    void add_texture(const std::string& id, const Props& p) {
        textures.push_back(std::make_pair(id, "{\"op\":\"texture\",\"id\":" + json_escape(id) + ",\"props\":" + props_json(p) + "}"));
    }
    void add_material(const std::string& id, const Props& p) {
        materials.push_back(std::make_pair(id, "{\"op\":\"material\",\"id\":" + json_escape(id) + ",\"props\":" + props_json(p) + "}"));
    }

    // Le materiau de detourage (mattes, etape 7) : holdout LuxCore.
    std::string holdout() {
        if (!resolved.count(HOLDOUT_ID)) {
            Props p;
            p.push_back(std::make_pair("type", json_escape("matte")));
            p.push_back(std::make_pair("kd", rgb(0, 0, 0)));
            p.push_back(std::make_pair("holdout.enable", "true"));
            add_material(HOLDOUT_ID, p);
            resolved[HOLDOUT_ID] = HOLDOUT_ID;
        }
        return HOLDOUT_ID;
    }

    // Matte opaque de Clarisse (matte_alpha 1, defaut d'un objet) : noir, alpha 1.
    std::string black_matte() {
        static const char *ID = "lux:matte_noir";
        if (!resolved.count(ID)) {
            Props p;
            p.push_back(std::make_pair("type", json_escape("matte")));
            p.push_back(std::make_pair("kd", rgb(0, 0, 0)));
            add_material(ID, p);
            resolved[ID] = ID;
        }
        return ID;
    }

    // --- textures natives (v2.4) --------------------------------------------
    // TextureMapFile -> imagemap ; TextureConstantColor -> constfloat3. Rend
    // l'id, ou "" si la texture n'est pas traduisible.
    std::string native_texture(OfObject *t) {
        const std::string id = full_name(t);
        auto it = resolved.find(id);
        if (it != resolved.end()) return it->second;
        resolved[id] = "";
        Props p;
        if (t->is_kindof("TextureMapFile")) {
            const std::string file = attr_s(t, "filename");
            if (file.empty()) { warn("texture " + id + " : fichier vide, couleur constante a la place"); return ""; }
            std::string ext = file.substr(file.find_last_of('.') == std::string::npos ? file.size() : file.find_last_of('.'));
            for (char& c : ext) c = (char)tolower((unsigned char)c);
            // LuxCore lit un gamma par image : 1 pour les formats lineaires
            // (EXR, HDR), 2,2 pour les images 8/16 bits sRGB.
            const bool linear = ext == ".exr" || ext == ".hdr" || ext == ".tx";
            p.push_back(std::make_pair("type", json_escape("imagemap")));
            p.push_back(std::make_pair("file", json_escape(file)));
            p.push_back(std::make_pair("gamma", json_number(linear ? 1.0 : 2.2)));
            p.push_back(std::make_pair("gain", json_number(1.0)));
            const double su = attr_d(t, "uv_scale", 1.0, 0), sv = attr_d(t, "uv_scale", 1.0, 1);
            p.push_back(std::make_pair("mapping.type", json_escape("uvmapping2d")));
            p.push_back(std::make_pair("mapping.uvscale", "[" + json_number(su) + "," + json_number(sv) + "]"));
        } else if (t->is_kindof("TextureConstantColor")) {
            p.push_back(std::make_pair("type", json_escape("constfloat3")));
            p.push_back(std::make_pair("value", rgb(attr_d(t, "color", 1, 0), attr_d(t, "color", 1, 1), attr_d(t, "color", 1, 2))));
        } else {
            warn("texture " + id + " (" + class_name(t) + ") : non traduite, valeur constante de l'attribut");
            return "";
        }
        add_texture(id, p);
        resolved[id] = id;
        return id;
    }

    // Entree couleur d'un materiau natif : constante (x gain) ou texture.
    std::string color_input(OfObject *mat, const char *attr, double gain) {
        const OfAttr *a = attr_of(mat, attr);
        if (!a) return rgb(0.5 * gain, 0.5 * gain, 0.5 * gain);
        if (OfObject *t = a->is_texturable() ? a->get_texture() : 0) {
            const std::string tid = starts_with(class_name(t), "LuxTexture") ? lux_node(t) : native_texture(t);
            if (!tid.empty()) {
                if (fabs(gain - 1.0) < 1e-9) return tex_ref(tid);
                // gain != 1 : texture d'echelle intermediaire
                const std::string sid = full_name(mat) + ":" + attr + ":gain";
                if (!resolved.count(sid)) {
                    Props p;
                    p.push_back(std::make_pair("type", json_escape("scale")));
                    p.push_back(std::make_pair("texture1", tex_ref(tid)));
                    p.push_back(std::make_pair("texture2", json_number(gain)));
                    add_texture(sid, p);
                    resolved[sid] = sid;
                }
                return tex_ref(sid);
            }
        }
        return rgb(a->get_double(0) * gain, a->get_double(1) * gain, a->get_double(2) * gain);
    }
    std::string scalar_input(OfObject *mat, const char *attr, double fb) {
        const OfAttr *a = attr_of(mat, attr);
        if (!a) return json_number(fb);
        if (OfObject *t = a->is_texturable() ? a->get_texture() : 0) {
            if (starts_with(class_name(t), "LuxTexture")) { const std::string tid = lux_node(t); if (!tid.empty()) return tex_ref(tid); }
        }
        return json_number(a->get_double(0));
    }

    // --- materiaux natifs (v2.4, best effort) ------------------------------
    std::string native_material(OfObject *m) {
        const std::string id = full_name(m);
        Props p;
        auto put = [&](const char *k, const std::string& v) { p.push_back(std::make_pair(k, v)); };
        const double opacity = (attr_d(m, "opacity", 1, 0) + attr_d(m, "opacity", 1, 1) + attr_d(m, "opacity", 1, 2)) / 3.0;
        if (m->is_kindof("MaterialPhysicalDiffuse")) {
            put("type", json_escape("matte"));
            put("kd", color_input(m, "front_color", attr_d(m, "front_gain", 1.0)));
        } else if (m->is_kindof("MaterialPhysicalStandard")) {
            const double ts = attr_d(m, "transmission_strength", 0.0);
            if (ts >= 0.5) {
                const double r = attr_d(m, "transmission_roughness", 0.0);
                put("type", json_escape(r > 0.0 ? "roughglass" : "glass"));
                put("kr", color_input(m, "specular_1_color", attr_d(m, "specular_1_strength", 1.0)));
                put("kt", color_input(m, "transmission_color", ts));
                put("interiorior", json_number(attr_d(m, "transmission_index_of_refraction", 1.5)));
                if (r > 0.0) { put("uroughness", json_number(r)); put("vroughness", json_number(r)); }
            } else {
                put("type", json_escape("disney"));
                put("basecolor", color_input(m, "diffuse_front_color", attr_d(m, "diffuse_front_strength", 1.0)));
                put("roughness", scalar_input(m, "specular_1_roughness", 0.3));
                double sp = 0.5 * attr_d(m, "specular_1_strength", 1.0);
                put("specular", json_number(sp < 0 ? 0 : (sp > 1 ? 1 : sp)));
                put("metallic", json_number(0.0));
            }
            const double ew = attr_d(m, "emission_weight", 0.0);
            if (ew > 0.0) put("emission", color_input(m, "emission_color", ew));
        } else if (m->is_kindof("MaterialPhysicalDielectric")) {
            const double r = attr_d(m, "roughness", 0.0);
            put("type", json_escape(r > 0.0 ? "roughglass" : "glass"));
            put("kr", color_input(m, "reflection_color", attr_d(m, "reflection_gain", 1.0)));
            put("kt", color_input(m, "refraction_color", attr_d(m, "refraction_gain", 1.0)));
            put("interiorior", json_number(attr_d(m, "index_of_refraction", 1.5)));
            if (r > 0.0) { put("uroughness", json_number(r)); put("vroughness", json_number(r)); }
        } else if (m->is_kindof("MaterialPhysicalDisneyPrincipled")) {
            put("type", json_escape("disney"));
            put("basecolor", color_input(m, "base_color", 1.0));
            put("roughness", scalar_input(m, "roughness", 0.0));
            put("metallic", scalar_input(m, "metallic", 0.0));
            put("specular", scalar_input(m, "specular", 0.5));
            put("speculartint", scalar_input(m, "specular_tint", 0.0));
            put("anisotropic", scalar_input(m, "anisotropic", 0.0));
            put("clearcoat", scalar_input(m, "clear_coat", 0.0));
            put("clearcoatgloss", scalar_input(m, "clear_coat_glossiness", 1.0));
            put("sheen", scalar_input(m, "sheen", 0.0));
            put("sheentint", scalar_input(m, "sheen_tint", 0.5));
            put("subsurface", scalar_input(m, "subsurface", 0.0));
            const double ew = attr_d(m, "emission_weight", 0.0);
            if (ew > 0.0) put("emission", color_input(m, "emission_color", ew));
        } else if (m->is_kindof("MaterialPhysicalEmitter")) {
            put("type", json_escape("matte"));
            put("kd", rgb(0, 0, 0));
            put("emission", color_input(m, "emission_color", attr_d(m, "emission_weight", 1.0) * pow(2.0, attr_d(m, "exposure", 0.0))));
        } else if (m->is_kindof("MaterialPhysicalShadowCatcher")) {
            put("type", json_escape("matte"));
            put("kd", rgb(1, 1, 1));
            put("shadowcatcher.enable", "true");
        } else if (m->is_kindof("MaterialPhysicalReflection")) {
            const double r = attr_d(m, "roughness", 0.0);
            const std::string kr = color_input(m, "color", attr_d(m, "gain", 1.0));
            if (r <= 0.0) {
                put("type", json_escape("mirror"));
                put("kr", kr);
            } else {
                // metal2 veut une texture Fresnel (docs/luxcore-materials.md)
                const std::string fid = id + ":fresnel";
                Props f;
                f.push_back(std::make_pair("type", json_escape("fresnelcolor")));
                f.push_back(std::make_pair("kr", kr));
                add_texture(fid, f);
                put("type", json_escape("metal2"));
                put("fresnel", tex_ref(fid));
                put("uroughness", json_number(r));
                put("vroughness", json_number(r));
            }
        } else {
            warn("materiau " + id + " (" + class_name(m) + ") : non traduit, gris du serveur");
            return "";
        }
        // `transparency` LuxCore est une OPACITE (mesure, contract-changes) :
        // l'opacity de Clarisse passe sans inversion.
        if (opacity < 0.999) put("transparency.front", json_number(opacity < 0 ? 0 : opacity));
        add_material(id, p);
        return id;
    }

    // --- nodes Lux* (lecture generique, docs/luxcore-materials.md) ----------
    // Rend l'id du node, ou "" si illisible (et l'appelant envoie un gris).
    std::string lux_node(OfObject *o) {
        const std::string id = full_name(o);
        auto it = resolved.find(id);
        if (it != resolved.end()) return it->second;
        if (busy.count(id) || depth > 40) { warn(id + " : boucle ou graphe trop profond, ignore"); return ""; }
        busy.insert(id);
        ++depth;
        const bool is_tex = starts_with(class_name(o), "LuxTexture");
        std::string err;
        Props p;
        const std::string type = attr_s(o, "lux_type");
        if (type.empty()) err = "attribut lux_type absent";
        p.push_back(std::make_pair("type", json_escape(type)));
        std::map<std::string, std::string> rules;
        {
            std::istringstream in(attr_s(o, "lux_optional"));
            std::string tok;
            while (in >> tok) {
                const size_t eq = tok.find('=');
                if (eq != std::string::npos) rules[tok.substr(0, eq)] = tok.substr(eq + 1);
            }
        }
        const unsigned count = o->get_attribute_count();
        for (unsigned i = 0; i < count && err.empty(); ++i) {
            const OfAttr *a = o->get_attribute(i);
            if (!a) continue;
            const std::string group = str(a->get_group_name());
            if (group != "lux" && group != "lux_common") continue;
            const std::string name = str(a->get_name());
            if (name == "lux_type" || name == "lux_optional") continue;
            std::string prop = name;
            for (size_t k = prop.find("__"); k != std::string::npos; k = prop.find("__", k + 1)) prop.replace(k, 2, ".");
            const auto rule = rules.find(name);
            if (a->is_texturable()) {
                if (OfObject *t = a->get_texture()) {
                    std::string tid;
                    if (starts_with(class_name(t), "LuxTexture")) tid = lux_node(t);
                    else tid = native_texture(t);   // texture native branchee : v2.4, sinon constante
                    if (!tid.empty()) { p.push_back(std::make_pair(prop, tex_ref(tid))); continue; }
                }
            }
            if (rule != rules.end() && rule->second == "@unlinked") continue;
            std::string value;
            const int type_ = (int)a->get_type();
            if (type_ == OfAttr::TYPE_BOOL) {
                value = a->get_bool() ? "true" : "false";
            } else if (type_ == OfAttr::TYPE_LONG) {
                value = std::to_string(a->get_long());
            } else if (type_ == OfAttr::TYPE_DOUBLE) {
                const unsigned n = a->get_value_count();
                if (n == 1) value = json_number(a->get_double(0));
                else {
                    value = "[";
                    for (unsigned j = 0; j < n; ++j) { if (j) value += ","; value += json_number(a->get_double(j)); }
                    value += "]";
                }
            } else if (type_ == OfAttr::TYPE_STRING || type_ == OfAttr::TYPE_FILE) {
                const std::string s = str(a->get_string());
                if (s.empty()) continue;
                value = json_escape(s);
            } else if (type_ == OfAttr::TYPE_REFERENCE) {
                OfObject *ref = a->get_object();
                if (!ref) {
                    // mix / twosided / glossycoating sans materiau : LuxCore refuse
                    if (!is_tex) err = "reference " + name + " vide";
                    continue;
                }
                std::string rid = starts_with(class_name(ref), "LuxMaterial") ? lux_node(ref) : native_material_cached(ref);
                if (rid.empty()) { err = "reference " + name + " (" + full_name(ref) + ") illisible"; continue; }
                value = "{\"mat\":" + json_escape(rid) + "}";
            } else {
                continue;
            }
            if (rule != rules.end()) {
                // regle `nom=valeur` : omis s'il vaut cette valeur (ex. id=-1)
                std::string plain = value;
                if (plain.size() >= 2 && plain.front() == '"') plain = plain.substr(1, plain.size() - 2);
                if (plain == rule->second) continue;
            }
            p.push_back(std::make_pair(prop, value));
        }
        --depth;
        busy.erase(id);
        if (!err.empty()) {
            warn((is_tex ? "texture " : "materiau ") + id + " : " + err + " -- gris du serveur a la place");
            resolved[id] = "";
            return "";
        }
        if (is_tex) add_texture(id, p);
        else add_material(id, p);
        resolved[id] = id;
        return id;
    }

    std::string native_material_cached(OfObject *m) {
        const std::string id = full_name(m);
        auto it = resolved.find(id);
        if (it != resolved.end()) return it->second;
        resolved[id] = "";
        const std::string r = native_material(m);
        resolved[id] = r;
        return r;
    }

    // Point d'entree : l'id a mettre dans `mesh.material` ("" -> null).
    std::string material(OfObject *m) {
        if (!m) return "";
        const std::string cls = class_name(m);
        const std::string id = full_name(m);
        // Le materiau par defaut de Clarisse (default://material) : le gris
        // mat du serveur en tient lieu.
        if (starts_with(id, "default://")) return "";
        if (starts_with(cls, "LuxMaterial")) return lux_node(m);
        return native_material_cached(m);
    }
};

#endif
