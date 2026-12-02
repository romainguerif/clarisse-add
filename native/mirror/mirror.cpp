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

#include <vector>
#include <map>
#include <utility>
#include <cmath>

#include <mirror.cma>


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
        p.normal = curve_core::vnorm(p.normal);
        return p;
    }

    // Une face en cours : indices dans la liste de sommets de travail.
    typedef std::vector<unsigned int> Poly;

    static GMathVec3d
    lerp3(const GMathVec3d& a, const GMathVec3d& b, double t)
    {
        return curve_core::vlerp(a, b, t);
    }

    // Etape 4 : coupe chaque polygone par le demi-plan (p-c).n >= 0
    // (Sutherland-Hodgman). Les sommets gardes sont reindexes, les points
    // d'intersection sont partages par arete (cache sur la paire d'indices).
    static void
    clip_mesh(const std::vector<GMathVec3d>& pv, const std::vector<Poly>& pf,
              const GMathVec3d& c, const GMathVec3d& n,
              std::vector<GMathVec3d>& ov, std::vector<Poly>& of_)
    {
        std::vector<double> dist(pv.size());
        for (size_t i = 0; i < pv.size(); i++)
            dist[i] = curve_core::vdot(curve_core::vsub(pv[i], c), n);

        const unsigned int NONE = 0xFFFFFFFFu;
        std::vector<unsigned int> remap(pv.size(), NONE);
        std::map<std::pair<unsigned int, unsigned int>, unsigned int> cut;

        for (size_t f = 0; f < pf.size(); f++) {
            const Poly& in = pf[f];
            const size_t k = in.size();
            Poly out;
            for (size_t i = 0; i < k; i++) {
                const unsigned int a = in[i];
                const unsigned int b = in[(i + 1) % k];
                const bool ain = dist[a] >= 0.0;
                const bool bin = dist[b] >= 0.0;
                if (ain) {
                    if (remap[a] == NONE) {
                        remap[a] = (unsigned int)ov.size();
                        ov.push_back(pv[a]);
                    }
                    out.push_back(remap[a]);
                }
                if (ain != bin) {
                    const std::pair<unsigned int, unsigned int> key(
                        a < b ? a : b, a < b ? b : a);
                    std::map<std::pair<unsigned int, unsigned int>,
                             unsigned int>::iterator it = cut.find(key);
                    if (it == cut.end()) {
                        // t calcule dans le sens (min -> max) pour que les
                        // deux faces voisines trouvent le meme point.
                        const unsigned int lo = key.first, hi = key.second;
                        const double t = dist[lo] / (dist[lo] - dist[hi]);
                        it = cut.insert(std::make_pair(
                                 key, (unsigned int)ov.size())).first;
                        ov.push_back(lerp3(pv[lo], pv[hi], t));
                    }
                    out.push_back(it->second);
                }
            }
            if (out.size() >= 3) of_.push_back(out);
        }
    }

    struct Key3 {
        long long x, y, z;
        bool operator<(const Key3& o) const {
            if (x != o.x) return x < o.x;
            if (y != o.y) return y < o.y;
            return z < o.z;
        }
    };

    // Etape 5 : soude les sommets dont la position quantisee (grille =
    // threshold) coincide. A zero : egalite exacte sur les floats.
    static void
    weld_mesh(std::vector<GMathVec3d>& v, std::vector<Poly>& f, double threshold)
    {
        std::map<Key3, unsigned int> seen;
        std::vector<unsigned int> map(v.size());
        std::vector<GMathVec3d> nv;
        for (size_t i = 0; i < v.size(); i++) {
            Key3 k;
            if (threshold > 0.0) {
                k.x = (long long)floor(v[i][0] / threshold + 0.5);
                k.y = (long long)floor(v[i][1] / threshold + 0.5);
                k.z = (long long)floor(v[i][2] / threshold + 0.5);
            } else {
                // egalite exacte au float pres (la sortie est en float)
                k.x = (long long)floor(double(float(v[i][0])) * 4294967296.0);
                k.y = (long long)floor(double(float(v[i][1])) * 4294967296.0);
                k.z = (long long)floor(double(float(v[i][2])) * 4294967296.0);
            }
            std::map<Key3, unsigned int>::iterator it = seen.find(k);
            if (it == seen.end()) {
                it = seen.insert(std::make_pair(k, (unsigned int)nv.size())).first;
                nv.push_back(v[i]);
            }
            map[i] = it->second;
        }
        std::vector<Poly> nf;
        for (size_t i = 0; i < f.size(); i++) {
            Poly p;
            for (size_t j = 0; j < f[i].size(); j++) {
                const unsigned int m = map[f[i][j]];
                if (p.empty() || p.back() != m) p.push_back(m);
            }
            while (p.size() > 1 && p.front() == p.back()) p.pop_back();
            if (p.size() >= 3) nf.push_back(p);
        }
        v.swap(nv);
        f.swap(nf);
    }

    // Plan : centre/normale directs, ou portes par le locator (position =
    // centre, axe Y local = normale), en espace monde.
    static void
    resolve_plane(const OfObject *object, Params& p)
    {
        const OfAttr *use = object->get_attribute("use_locator");
        if (use == 0 || !use->get_bool()) return;
        const OfAttr *loc = object->get_attribute("locator");
        if (loc == 0) return;
        OfObject *lo = loc->get_object();
        if (lo == 0) return;
        ModuleSceneItem *item = lo->get_module<ModuleSceneItem>();
        if (item == 0) return;
        const GMathMatrix4x4d& m = item->get_global_matrix();
        GMathVec3d o, y;
        GMathMatrix4x4d::multiply(o, GMathVec3d(0.0, 0.0, 0.0), m);
        GMathMatrix4x4d::multiply(y, GMathVec3d(0.0, 1.0, 0.0), m);
        p.center = o;
        p.normal = curve_core::vnorm(curve_core::vsub(y, o));
    }

    // Etapes 3 a 6 : coupe (option), miroir + offset, weld (option).
    PolyMesh *
    build_mesh() const
    {
        OfObject *object = get_object();
        if (object == 0) return 0;

        Source src;
        if (!read_source(object, src)) return 0;

        Params params = read_params(object);
        resolve_plane(object, params);
        const GMathVec3d n = params.normal;
        const GMathVec3d c = params.center;

        // Topologie source -> listes de travail.
        std::vector<GMathVec3d> verts(src.vertices.get_count());
        for (unsigned int i = 0; i < src.vertices.get_count(); i++)
            verts[i] = src.vertices[i];
        std::vector<Poly> faces;
        unsigned int cursor = 0u;
        for (unsigned int f = 0; f < src.sizes.get_count(); f++) {
            Poly p;
            for (unsigned int i = 0; i < src.sizes[f]; i++) {
                const unsigned int idx = src.indices[cursor + i];
                if (idx < verts.size()) p.push_back(idx);
            }
            cursor += src.sizes[f];
            if (p.size() >= 3) faces.push_back(p);
        }

        if (params.clamp) {
            std::vector<GMathVec3d> cv;
            std::vector<Poly> cf;
            clip_mesh(verts, faces, c, n, cv, cf);
            verts.swap(cv);
            faces.swap(cf);
        }
        if (faces.empty()) return 0;

        // Copie miroir : reflexion, puis decalage de la copie le long de -n
        // (2*offset : l'ecart entre les deux moities vaut 2*offset, critere du
        // plan docs/mirror-clarisse.md). Faces retournees pour garder les
        // normales vers l'exterieur.
        const size_t vcount = verts.size();
        const size_t fcount = faces.size();
        verts.resize(2 * vcount);
        for (size_t i = 0; i < vcount; i++) {
            const double d = curve_core::vdot(curve_core::vsub(verts[i], c), n);
            verts[vcount + i] = curve_core::vsub(
                verts[i], curve_core::vscale(n, 2.0 * d + 2.0 * params.offset));
        }
        for (size_t f = 0; f < fcount; f++) {
            Poly r;
            for (size_t i = faces[f].size(); i-- > 0;)
                r.push_back((unsigned int)vcount + faces[f][i]);
            faces.push_back(r);
        }

        if (params.weld) weld_mesh(verts, faces, params.weld_threshold);

        // Sortie.
        CoreArray<GMathVec3f> vertices((unsigned int)verts.size());
        for (size_t i = 0; i < verts.size(); i++)
            vertices[(unsigned int)i] = GMathVec3f(float(verts[i][0]),
                                                   float(verts[i][1]),
                                                   float(verts[i][2]));
        unsigned int total = 0u;
        for (size_t f = 0; f < faces.size(); f++) total += (unsigned int)faces[f].size();
        CoreArray<unsigned int> indices(total);
        CoreArray<unsigned int> sizes((unsigned int)faces.size());
        CoreArray<unsigned int> groups((unsigned int)faces.size());
        unsigned int w = 0u;
        for (size_t f = 0; f < faces.size(); f++) {
            sizes[(unsigned int)f] = (unsigned int)faces[f].size();
            groups[(unsigned int)f] = 0u;
            for (size_t i = 0; i < faces[f].size(); i++) indices[w++] = faces[f][i];
        }

        CoreArray<CoreString> shading_group_names(1);
        shading_group_names[0] = "default";
        CoreArray<GeometryUvMap> uv_maps;
        CoreArray<GeometryNormalMap> normal_maps;
        CoreArray<GeometryColorMap> color_maps;
        CoreArray<GMathVec3f> velocities;

        PolyMesh *result = new PolyMesh;
        result->set(vertices, velocities, indices, sizes, groups,
                    shading_group_names, uv_maps, normal_maps, color_maps,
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