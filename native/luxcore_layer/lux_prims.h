// lux_prims.h -- tessellation des primitives analytiques de Clarisse
// (GeometrySphere, GeometryBox, GeometryCylinder), qui n'ont de maillage
// nulle part dans Clarisse : get_geometry et get_tessellation rendent l'objet
// analytique lui-meme (mesure, docs/luxcore-layer.md §10).
//
// Formes mesurees dans cnode (boites englobantes) : toutes centrees a
// l'origine ; sphere de rayon `radius` ; boite de dimensions totales `size` ;
// cylindre d'axe Y, de rayon `radius` et de hauteur totale `height`, ferme
// seulement si `show_caps`.

#ifndef LUX_PRIMS_H
#define LUX_PRIMS_H

#include <cmath>
#include <cstdint>
#include <vector>

namespace luxprims {

struct Mesh {
    std::vector<float> points, normals, uvs;
    std::vector<uint32_t> triangles;
    uint32_t add(float x, float y, float z, float nx, float ny, float nz, float u, float v) {
        const uint32_t i = (uint32_t)(points.size() / 3);
        points.push_back(x); points.push_back(y); points.push_back(z);
        normals.push_back(nx); normals.push_back(ny); normals.push_back(nz);
        uvs.push_back(u); uvs.push_back(v);
        return i;
    }
    void tri(uint32_t a, uint32_t b, uint32_t c) { triangles.push_back(a); triangles.push_back(b); triangles.push_back(c); }
};

static const double PI = 3.14159265358979323846;

// Sphere UV : `seg` meridiens, `rings` paralleles. Triangles orientes vers
// l'exterieur (sens trigonometrique vu de dehors).
inline void sphere(Mesh& m, double r, int seg = 64, int rings = 32)
{
    for (int j = 0; j <= rings; ++j) {
        const double v = (double)j / rings, th = v * PI;          // 0 = pole nord (+Y)
        for (int i = 0; i <= seg; ++i) {
            const double u = (double)i / seg, ph = u * 2.0 * PI;
            const double x = sin(th) * cos(ph), y = cos(th), z = -sin(th) * sin(ph);
            m.add((float)(r * x), (float)(r * y), (float)(r * z), (float)x, (float)y, (float)z, (float)u, (float)(1.0 - v));
        }
    }
    for (int j = 0; j < rings; ++j)
        for (int i = 0; i < seg; ++i) {
            const uint32_t a = j * (seg + 1) + i, b = a + 1, c = a + (seg + 1), d = c + 1;
            if (j > 0) m.tri(a, c, b);
            if (j < rings - 1) m.tri(b, c, d);
        }
}

// Boite centree : 6 faces de 4 sommets (normales franches, UV par face).
inline void box(Mesh& m, double sx, double sy, double sz)
{
    const float hx = (float)(sx * 0.5), hy = (float)(sy * 0.5), hz = (float)(sz * 0.5);
    struct Face { float n[3], u[3], v[3]; };
    const Face faces[6] = {
        { { 1, 0, 0 }, { 0, 0, -1 }, { 0, 1, 0 } }, { { -1, 0, 0 }, { 0, 0, 1 }, { 0, 1, 0 } },
        { { 0, 1, 0 }, { 1, 0, 0 }, { 0, 0, -1 } }, { { 0, -1, 0 }, { 1, 0, 0 }, { 0, 0, 1 } },
        { { 0, 0, 1 }, { 1, 0, 0 }, { 0, 1, 0 } },  { { 0, 0, -1 }, { -1, 0, 0 }, { 0, 1, 0 } },
    };
    const float h[3] = { hx, hy, hz };
    for (const Face& f : faces) {
        uint32_t idx[4];
        const float su[4] = { -1, 1, 1, -1 }, sv[4] = { -1, -1, 1, 1 };
        for (int k = 0; k < 4; ++k) {
            float p[3];
            for (int c = 0; c < 3; ++c) p[c] = (f.n[c] + su[k] * f.u[c] + sv[k] * f.v[c]) * h[c];
            idx[k] = m.add(p[0], p[1], p[2], f.n[0], f.n[1], f.n[2], (su[k] + 1) * 0.5f, (sv[k] + 1) * 0.5f);
        }
        m.tri(idx[0], idx[1], idx[2]);
        m.tri(idx[0], idx[2], idx[3]);
    }
}

// Cylindre d'axe Y centre, flanc + couvercles optionnels.
inline void cylinder(Mesh& m, double r, double height, bool caps, int seg = 64)
{
    const float hy = (float)(height * 0.5);
    const uint32_t base = (uint32_t)(m.points.size() / 3);
    for (int i = 0; i <= seg; ++i) {
        const double u = (double)i / seg, ph = u * 2.0 * PI;
        const float x = (float)cos(ph), z = (float)-sin(ph);
        m.add((float)(r * x), -hy, (float)(r * z), x, 0, z, (float)u, 0.f);
        m.add((float)(r * x), hy, (float)(r * z), x, 0, z, (float)u, 1.f);
    }
    for (int i = 0; i < seg; ++i) {
        const uint32_t a = base + 2 * i, b = a + 1, c = a + 2, d = a + 3;   // a bas, b haut
        m.tri(a, c, b);
        m.tri(b, c, d);
    }
    if (!caps) return;
    for (int s = 0; s < 2; ++s) {
        const float y = s ? hy : -hy, ny = s ? 1.f : -1.f;
        const uint32_t center = m.add(0, y, 0, 0, ny, 0, 0.5f, 0.5f);
        const uint32_t ring = (uint32_t)(m.points.size() / 3);
        for (int i = 0; i <= seg; ++i) {
            const double ph = 2.0 * PI * i / seg;
            const float x = (float)cos(ph), z = (float)-sin(ph);
            m.add((float)(r * x), y, (float)(r * z), 0, ny, 0, 0.5f + 0.5f * x, 0.5f - 0.5f * z);
        }
        for (int i = 0; i < seg; ++i) {
            if (s) m.tri(center, ring + i, ring + i + 1);
            else m.tri(center, ring + i + 1, ring + i);
        }
    }
}

}  // namespace luxprims

#endif
