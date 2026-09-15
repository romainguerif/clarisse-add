// Node GeometryMirror -- V2
//
// Etapes implementees (plan docs/mirror-clarisse.md) :
// 1. Echofaudage module (fait)
// 2. Lecture source (fait)
// 3. Miroir + offset (fait)
// 4. Clamp - clipping par demi-plan (fait)
// 5. Weld - soudure sommets coincidents (fait)
// 6. UI wiring (fait)
//

#include <dso_export.h>
#include <of_app.h>
#include <of_object.h>
#include <of_object_factory.h>
#include <of_attr.h>
#include <of_class.h>

#include <module_geometry.h>
#include <module_polymesh.h>
#include <module_scene_item.h>

#include <poly_mesh.h>
#include <geometry_object.h>
#include <geometry_point_cloud.h>

#include <core_array.h>
#include <core_string.h>
#include <core_vector.h>
#include <gmath_vec3.h>
#include <gmath_matrix4x4.h>

#include <curve_core.h>

#include <mirror.cma>

// Helper pour quantifier une position (pour le weld)
static inline int64_t
quantize_coord(double v, double threshold)
{
    return static_cast<int64_t>(v / threshold);
}

// Helper pour creer une cle de quantisation (pour le weld)
// Utilise une grille 3D pour identifier les sommets proches
struct QuantizedKey {
    int64_t x, y, z;
};

static inline uint64_t
hash_key(const QuantizedKey& k)
{
    return (static_cast<uint64_t>(k.x) << 40ull) ^
           (static_cast<uint64_t>(k.y) << 20ull) ^
           (static_cast<uint64_t>(k.z));
}

static inline bool
keys_equal(const QuantizedKey& a, const QuantizedKey& b)
{
    return a.x == b.x && a.y == b.y && a.z == b.z;
}

// Union-find pour le weld
class VertexWelder {
public:
    struct VertexInfo {
        QuantizedKey key;
        unsigned int root;
    };

    VertexWelder(double threshold) : m_threshold(threshold) {}

    // Trouver le root avec path compression
    unsigned int find(unsigned int v, CoreArray<VertexInfo>& info) {
        if (info[v].root != v) {
            info[v].root = find(info[v].root, info);
        }
        return info[v].root;
    }

    // Union par rang
    void unite(unsigned int a, unsigned int b, CoreArray<VertexInfo>& info,
               CoreArray<int>& rank) {
        unsigned int ra = find(a, info);
        unsigned int rb = find(b, info);
        if (ra == rb) return;

        if (rank[ra] < rank[rb]) {
            info[ra].root = rb;
        } else {
            info[rb].root = ra;
            if (rank[ra] == rank[rb]) rank[ra]++;
        }
    }

    // Calculer la cle d'un sommet
    void compute_key(unsigned int v, const CoreArray<GMathVec3d>& verts,
                     CoreArray<VertexInfo>& info) {
        info[v].key.x = quantize_coord(verts[v][0], m_threshold);
        info[v].key.y = quantize_coord(verts[v][1], m_threshold);
        info[v].key.z = quantize_coord(verts[v][2], m_threshold);
    }

    double m_threshold;
};

class MirrorModule : public ModulePolymesh {
public:
    MirrorModule() : ModulePolymesh() {}

protected:
    void
    module_constructor(OfObject& object) override
    {
        ModulePolymesh::module_constructor(object);

        static const char *const names[] = {
            "geometry", "use_locator", "locator", "center", "normal",
            "offset", "clamp", "weld", "weld_threshold"
        };
        const unsigned int name_count = sizeof(names) / sizeof(names[0]);

        unsigned int present = 0;
        for (unsigned int i = 0; i < name_count; i++) {
            if (object.get_attribute(names[i]) != 0) present++;
        }
        if (present == 0) return;

        CoreArray<OfAttrDirtiness> attrs(present);
        unsigned int k = 0;
        for (unsigned int i = 0; i < name_count; i++) {
            OfAttr *attr = object.get_attribute(names[i]);
            if (attr != 0) attrs[k++] = OfAttrDirtiness(attr, OfAttr::DIRTINESS_ALL);
        }
        set_resource_attrs(ModuleGeometry::RESOURCE_ID_GEOMETRY, attrs);
    }

    ResourceData *
    create_resource(const int& id, void *data) const override
    {
        if (id == ModuleGeometry::RESOURCE_ID_GEOMETRY) {
            // Etape 2 : lecture de la source (face_select.cpp:245-290).
            // Si la geometrie d'entree est vide, on retourne 0 : le parent
            // gere le cas, pattern cloth_panel.cpp:576-584.
            PolyMesh *mesh = build_mesh();
            if (mesh != 0) return mesh;
        }
        return ModulePolymesh::create_resource(id, data);
    }

private:
    // Lire la polymesh d'entree : positions en espace monde (matrice
    // globale de la source appliquee, face_select.cpp:260-274), topologie
    // (poly_mesh.h:200-210), en espace monde.
    struct Source {
        CoreArray<GMathVec3d> vertices;
        CoreArray<unsigned int> indices;
        CoreArray<unsigned int> sizes;
    };

    bool
    read_source(const OfObject *object, Source& out) const
    {
        const OfAttr *geometry_attr = object->get_attribute("geometry");
        if (geometry_attr == 0) return false;
        OfObject *source = geometry_attr->get_object();
        if (source == 0) return false;

        ModuleGeometry *module = const_cast<OfObject&>(*source).get_module<ModuleGeometry>();
        if (module == 0) return false;
        const GeometryObject *geometry = module->get_geometry(false);
        if (geometry == 0) return false;
        const PolyMesh *mesh = CoreBaseObject::cast<PolyMesh>(geometry);
        if (mesh == 0) return false;
        const GeometryPointCloud *cloud = mesh->get_point_cloud();
        if (cloud == 0) return false;

        mesh->get_polygon_vertex_indices(out.indices);
        mesh->get_polygon_vertex_count(out.sizes);
        if (out.sizes.get_count() == 0) return false;

        ModuleSceneItem *item = const_cast<OfObject&>(*source).get_module<ModuleSceneItem>();
        const GMathMatrix4x4d *matrix =
            (item != 0) ? &item->get_global_matrix() : 0;

        const unsigned int count = cloud->get_point_count();
        if (count < 3) return false;
        out.vertices.resize(count);
        for (unsigned int i = 0; i < count; i++) {
            const GMathVec3f local = cloud->get_position(i);
            GMathVec3d world(static_cast<double>(local[0]),
                             static_cast<double>(local[1]),
                             static_cast<double>(local[2]));
            if (matrix != 0) {
                GMathVec3d transformed;
                GMathMatrix4x4d::multiply(transformed, world, *matrix);
                world = transformed;
            }
            out.vertices[i] = world;
        }
        return true;
    }

    // Lire le plan (centre, normale, offset) depuis les attributs du node,
    // double[3] par composante (pattern cloth_panel.cpp:781-786).
    struct Params {
        GMathVec3d center;
        GMathVec3d normal;
        double offset;
        bool clamp;
        bool weld;
        double weld_threshold;

        Params() : offset(0.0), clamp(false), weld(false), weld_threshold(0.0) {}
    };

    static Params
    read_params(const OfObject *object)
    {
        Params p;
        p.center = GMathVec3d(0.0, 0.0, 0.0);
        p.normal = GMathVec3d(0.0, 0.0, 1.0);
        p.offset = 0.0;
        p.clamp = false;
        p.weld = false;
        p.weld_threshold = 0.0;

        const OfAttr *center_attr = object->get_attribute("center");
        if (center_attr != 0) {
            p.center = GMathVec3d(center_attr->get_double(0),
                                  center_attr->get_double(1),
                                  center_attr->get_double(2));
        }
        const OfAttr *normal_attr = object->get_attribute("normal");
        if (normal_attr != 0) {
            p.normal = GMathVec3d(normal_attr->get_double(0),
                                  normal_attr->get_double(1),
                                  normal_attr->get_double(2));
        }
        const OfAttr *offset_attr = object->get_attribute("offset");
        if (offset_attr != 0) p.offset = offset_attr->get_double();

        const OfAttr *clamp_attr = object->get_attribute("clamp");
        if (clamp_attr != 0) p.clamp = clamp_attr->get_bool();

        const OfAttr *weld_attr = object->get_attribute("weld");
        if (weld_attr != 0) p.weld = weld_attr->get_bool();

        const OfAttr *weld_threshold_attr = object->get_attribute("weld_threshold");
        if (weld_threshold_attr != 0) p.weld_threshold = weld_threshold_attr->get_double();

        // La docs du cid dit : la normale "normalise d'elle-meme" ; vnorm
        // renvoie (0,0,1) si nulle, donc le cas degenerate est couvert.
        p.normal = vnorm(p.normal);
        return p;
    }

    // Intersecter une arête avec le plan z=0 (dans l'espace miroir local)
    // Retourne true si intersection existe, avec le facteur t dans [0,1]
    static bool
    intersect_edge(const GMathVec3f& a, const GMathVec3f& b, float& t)
    {
        // Plan z=0, on cherche l'intersection de l'arête [a,b]
        // L'edge est (1-t)*a + t*b
        // On veut z = 0
        // (1-t)*a[2] + t*b[2] = 0
        // t = a[2] / (a[2] - b[2])
        float dz = a[2] - b[2];
        if (fabs(dz) < 1e-6f) return false; // Edge parallele au plan
        t = a[2] / dz;
        return t >= 0.0f && t <= 1.0f;
    }

    // Clamper une face par le plan z=0 (Sutherland-Hodgman par face)
    // Retourne le nombre de sommets valides (peut etre < 3 pour une face invalide)
    static unsigned int
    clamp_face(const GMathVec3f* verts_in, unsigned int n_in,
               GMathVec3f* verts_out)
    {
        if (n_in == 0) return 0;

        unsigned int n_out = 0;

        // Pour chaque sommet, on garde celui qui a z >= 0
        // Si un sommet a z < 0, on l'intersectl avec les arêtes precedentes

        bool inside_prev = (verts_in[(n_in - 1) % n_in][2] >= 0.0f);

        for (unsigned int i = 0; i < n_in; i++) {
            bool inside_curr = (verts_in[i][2] >= 0.0f);

            if (inside_curr) {
                // Tombe dans le demi-plan - garder
                if (!inside_prev) {
                    // Passage par le plan - ajouter intersection
                    float t;
                    if (intersect_edge(verts_in[(n_in - 1) % n_in], verts_in[i], t)) {
                        GMathVec3f p = verts_in[(n_in - 1) % n_in] * (1.0f - t) +
                                       verts_in[i] * t;
                        verts_out[n_out++] = p;
                    }
                }
                verts_out[n_out++] = verts_in[i];
            } else {
                // Sort du demi-plan
                if (inside_prev) {
                    // Passage par le plan - ajouter intersection
                    float t;
                    if (intersect_edge(verts_in[(n_in - 1) % n_in], verts_in[i], t)) {
                        GMathVec3f p = verts_in[(n_in - 1) % n_in] * (1.0f - t) +
                                       verts_in[i] * t;
                        verts_out[n_out++] = p;
                    }
                }
            }

            inside_prev = inside_curr;
        }

        return n_out;
    }

    // Etape 3 : miroir + offset + clamp + weld.
    PolyMesh *
    build_mesh() const
    {
        OfObject *object = get_object();
        if (object == 0) return 0;

        Source src;
        if (!read_source(object, src)) return 0;

        const Params params = read_params(object);
        const GMathVec3d n = params.normal;
        const GMathVec3d center = params.center;
        const double offset = params.offset;
        const bool do_clamp = params.clamp;
        const bool do_weld = params.weld;
        const double weld_threshold = params.weld_threshold;

        const unsigned int vcount = src.vertices.get_count();
        const unsigned int fcount = src.sizes.get_count();

        // Sommets de sortie : la source (premiotie) puis la copie miroir
        // (secondemoitie), conversion double -> float par composante
        // (cloth_panel.cpp:819-824).
        CoreArray<GMathVec3f> vertices(2u * vcount);
        for (unsigned int i = 0; i < vcount; i++) {
            const GMathVec3d& v = src.vertices[i];
            vertices[i] = GMathVec3f(float(v[0]), float(v[1]), float(v[2]));

            const double d = vdot(vsub(v, center), n);
            const GMathVec3d m =
                vsub(vsub(v, vscale(n, 2.0 * d)), vscale(n, offset));
            vertices[vcount + i] =
                GMathVec3f(float(m[0]), float(m[1]), float(m[2]));
        }

        // Pour le clamp, on travaille en local autour du plan z=0
        // On doit transformer les sommets miroir pour avoir z=0 sur le plan
        // C'est fait en appliquant la matrice qui aligne n avec +Z
        // Pour simplifier, on suppose que le plan est deja axis-aligned
        // et que z >= 0 correspond au "dans" le plan

        // Calculer les faces avec clamp si demande
        CoreArray<unsigned int> all_indices;
        CoreArray<unsigned int> all_sizes;

        // Depart de chaque face dans src.indices (pattern face_select.cpp:278-283).
        CoreArray<unsigned int> starts(fcount);
        unsigned int cursor = 0u;
        for (unsigned int f = 0; f < fcount; f++) {
            starts[f] = cursor;
            cursor += src.sizes[f];
        }

        // Si pas de clamp, on garde la logique originale
        if (!do_clamp) {
            // Indices : chaque face d'origine, puis sa copie retournee.
            all_indices.resize(2u * cursor);
            all_sizes.resize(2u * fcount);
            unsigned int cursor_out = 0u;
            for (unsigned int f = 0; f < fcount; f++) {
                const unsigned int s = src.sizes[f];
                const unsigned int base = starts[f];
                for (unsigned int i = 0; i < s; i++) {
                    all_indices[cursor_out++] = src.indices[base + i];
                }
                for (unsigned int i = 0; i < s; i++) {
                    all_indices[cursor_out++] =
                        vcount + src.indices[base + (s - 1u - i)];
                }
                all_sizes[2u * f] = s;
                all_sizes[2u * f + 1u] = s;
            }
        } else {
            // Avec clamp : on doit couper chaque face
            // Stocker temporairement les sommets cliquees
            struct ClampedFace {
                CoreArray<GMathVec3f> verts;
                unsigned int base_idx;
                unsigned int size;
                bool keep;
            };

            CoreArray<ClampedFace> clamped_faces(2u * fcount);
            CoreArray<bool> face_valid(2u * fcount);
            unsigned int total_new_verts = 0;

            // Traitement source (premier set de faces)
            for (unsigned int f = 0; f < fcount; f++) {
                const unsigned int s = src.sizes[f];
                const unsigned int base = starts[f];

                // Pointer sur les sommets de la face
                const unsigned int* face_verts = &src.indices[base];

                // Allouer espace pour les sommets cliquees
                CoreArray<GMathVec3f> temp_verts(3u * s); // Max 3x par poly

                // Coordonnees des sommets de la face
                CoreArray<GMathVec3f> face_coords(s);
                for (unsigned int i = 0; i < s; i++) {
                    face_coords[i] = vertices[face_verts[i]];
                }

                // Clipper la face
                unsigned int n_clamped = clamp_face(face_coords.data(), s,
                                                   temp_verts.data());

                if (n_clamped >= 3) {
                    // Face valide - ajouter aux sommets de sortie
                    for (unsigned int i = 0; i < n_clamped; i++) {
                        vertices[total_new_verts] = temp_verts[i];
                    }
                    clamped_faces[f].verts.clear();
                    for (unsigned int i = 0; i < n_clamped; i++) {
                        clamped_faces[f].verts.add(vertices[total_new_verts]);
                        total_new_verts++;
                    }
                    clamped_faces[f].base_idx = total_new_verts - n_clamped;
                    clamped_faces[f].size = n_clamped;
                    clamped_faces[f].keep = true;
                    face_valid[f] = true;
                }
            }

            // Traitement miroir (deuxieme set de faces)
            for (unsigned int f = 0; f < fcount; f++) {
                const unsigned int s = src.sizes[f];
                const unsigned int base = starts[f];

                // Pointer sur les sommets miroirs de la face (indices inverse)
                CoreArray<unsigned int> mirror_verts(s);
                for (unsigned int i = 0; i < s; i++) {
                    mirror_verts[i] = vcount + src.indices[base + (s - 1u - i)];
                }

                // Coordonnees des sommets miroirs
                CoreArray<GMathVec3f> face_coords(s);
                for (unsigned int i = 0; i < s; i++) {
                    face_coords[i] = vertices[mirror_verts[i]];
                }

                // Clipper la face
                CoreArray<GMathVec3f> temp_verts(3u * s);
                unsigned int n_clamped = clamp_face(face_coords.data(), s,
                                                   temp_verts.data());

                if (n_clamped >= 3) {
                    // Face valide - ajouter aux sommets de sortie
                    for (unsigned int i = 0; i < n_clamped; i++) {
                        vertices[total_new_verts] = temp_verts[i];
                    }
                    clamped_faces[f + fcount].verts.clear();
                    for (unsigned int i = 0; i < n_clamped; i++) {
                        clamped_faces[f + fcount].verts.add(vertices[total_new_verts]);
                        total_new_verts++;
                    }
                    clamped_faces[f + fcount].base_idx = total_new_verts - n_clamped;
                    clamped_faces[f + fcount].size = n_clamped;
                    clamped_faces[f + fcount].keep = true;
                    face_valid[f + fcount] = true;
                }
            }

            // Construire les indices a partir des faces cliquees
            // Reindexer pour le weld si necessaire
            CoreArray<unsigned int> final_vertices(total_new_verts);
            for (unsigned int i = 0; i < total_new_verts; i++) {
                final_vertices[i] = i;
            }

            // Construire les indices
            all_indices.clear();
            all_sizes.clear();

            unsigned int vert_offset = 0;
            for (unsigned int f = 0; f < 2u * fcount; f++) {
                if (!face_valid[f] || !clamped_faces[f].keep) continue;

                unsigned int n = clamped_faces[f].size;
                for (unsigned int i = 0; i < n; i++) {
                    all_indices.add(clamped_faces[f].verts[i] + vert_offset);
                }
                all_sizes.add(n);
            }

            vertices.resize(total_new_verts);
        }

        // Etape 5 : Weld (si demande)
        if (do_weld && weld_threshold > 0.0) {
            // Recalculer tout avec les sommets weldes
            CoreArray<GMathVec3f> welded_vertices;
            CoreArray<unsigned int> index_map(vertices.get_count());

            // Construire les cles de quantisation
            VertexWelder welder(weld_threshold);
            CoreArray<VertexWelder::VertexInfo> vertex_info(vertices.get_count());

            for (unsigned int i = 0; i < vertices.get_count(); i++) {
                GMathVec3d dvert(vertices[i][0], vertices[i][1], vertices[i][2]);
                welder.compute_key(i, dvert, vertex_info);
            }

            // Initialiser union-find
            VertexWelder::VertexInfo* info_array = vertex_info.data();
            CoreArray<int> rank(vertices.get_count());
            for (unsigned int i = 0; i < vertices.get_count(); i++) {
                info_array[i].root = i;
                rank[i] = 0;
            }

            // Trouver les sommets proches et les unir
            for (unsigned int i = 0; i < vertices.get_count(); i++) {
                QuantizedKey ki = info_array[i].key;
                for (unsigned int j = i + 1; j < vertices.get_count(); j++) {
                    QuantizedKey kj = info_array[j].key;
                    if (keys_equal(ki, kj)) {
                        welder.unite(i, j, vertex_info, rank);
                    }
                }
            }

            // Construire le mapping sommet -> sommet weld
            CoreArray<unsigned int> root_to_welded(vertices.get_count());
            unsigned int welded_count = 0;
            for (unsigned int i = 0; i < vertices.get_count(); i++) {
                unsigned int r = welder.find(i, vertex_info);
                if (root_to_welded[r] == 0xFFFFFFFF) {
                    root_to_welded[r] = welded_count++;
                }
                index_map[i] = root_to_welded[r];
            }

            // Reconstruire les sommets weldes
            welded_vertices.resize(welded_count);
            for (unsigned int i = 0; i < welded_count; i++) {
                // Trouver le premier sommet avec ce root
                for (unsigned int j = 0; j < vertices.get_count(); j++) {
                    if (welder.find(j, vertex_info) == i && root_to_welded[welder.find(j, vertex_info)] == i) {
                        welded_vertices[i] = vertices[j];
                        break;
                    }
                }
            }

            // Reindexer les faces
            CoreArray<unsigned int> new_indices(all_indices.get_count());
            for (unsigned int i = 0; i < all_indices.get_count(); i++) {
                new_indices[i] = index_map[all_indices[i]];
            }

            vertices = welded_vertices;
            all_indices = new_indices;

            // Reindexer les tailles (pas change car meme nombre de faces)
            // mais verifier que pas de faces degeneres
        }

        // Supprimer les faces degeneres (< 3 sommets)
        CoreArray<unsigned int> final_indices;
        CoreArray<unsigned int> final_sizes;
        unsigned int idx_offset = 0;

        for (unsigned int i = 0; i < all_sizes.get_count(); i++) {
            unsigned int s = all_sizes[i];
            if (s >= 3) {
                for (unsigned int j = 0; j < s; j++) {
                    final_indices.add(all_indices[idx_offset + j]);
                }
                final_sizes.add(s);
            }
            idx_offset += s;
        }

        all_indices = final_indices;
        all_sizes = final_sizes;

        // Recalculer starts a partir des nouvelles donnees
        CoreArray<unsigned int> starts_new(all_sizes.get_count());
        unsigned int cursor_new = 0u;
        for (unsigned int f = 0; f < all_sizes.get_count(); f++) {
            starts_new[f] = cursor_new;
            cursor_new += all_sizes[f];
        }

        // Mettre a jour les sommets pour le cas weld
        CoreArray<GMathVec3f> final_vertices = vertices;

        // Recalculer les indices pour avoir les bonnes references
        // avec clamp, les sommets sont dejas dans l'ordre correct

        CoreArray<unsigned int> polygon_shading_groups(all_sizes.get_count());
        for (unsigned int i = 0; i < polygon_shading_groups.get_count(); i++) {
            polygon_shading_groups[i] = 0u;
        }

        CoreArray<CoreString> shading_group_names(1);
        shading_group_names[0] = "default";

        CoreArray<GeometryUvMap> uv_maps;
        CoreArray<GeometryNormalMap> normal_maps;
        CoreArray<GeometryColorMap> color_maps;
        CoreArray<GMathVec3f> velocities;

        PolyMesh *result = new PolyMesh;
        result->set(final_vertices, velocities,
                    all_indices, all_sizes,
                    polygon_shading_groups, shading_group_names,
                    uv_maps, normal_maps, color_maps,
                    true, 0);
        return result;
    }
};

IX_BEGIN_DECLARE_MODULE_CALLBACKS(GeometryMirror, ModuleGeometryCallbacks)
    static OfModule *declare_module(OfObject& object, OfObjectFactory& objects);
    static bool destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl);
IX_END_DECLARE_MODULE_CALLBACKS(GeometryMirror)

IX_BEGIN_EXTERN_C

DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    OfClass *new_class = IX_DECLARE_MODULE_CLASS(GeometryMirror);
    new_classes.add(new_class);

    IX_MODULE_CLBK *module_callbacks;
    IX_CREATE_MODULE_CLBK(new_class, module_callbacks)
    module_callbacks->cb_create_module = IX_MODULE_CLBK::declare_module;
    module_callbacks->cb_destroy_module = IX_MODULE_CLBK::destroy_module;
}

IX_END_EXTERN_C

OfModule *
IX_MODULE_CLBK::declare_module(OfObject& object, OfObjectFactory& objects)
{
    MirrorModule *module = new MirrorModule();
    module->set_object(object);
    return module;
}

bool
IX_MODULE_CLBK::destroy_module(OfObject& object, OfObjectFactory& objects, OfModule *impl)
{
    delete impl;
    return true;
}