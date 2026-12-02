// Runtime commun des nodes LuxCore. Voir lux_runtime.h et
// docs/luxcore-materials.md.

#include <math.h>
#include <string.h>
#include <map>
#include <string>
#include <atomic>

#include <dso_export.h>
#include <of_app.h>
#include <of_object_factory.h>
#include <of_object.h>
#include <of_attr.h>
#include <module_material.h>
#include <module_texture.h>
#include <module_texture_spatial.h>
#include <attr_dynamic_evaluator.h>
#include <ctx_eval.h>
#include <ctx_shader.h>
#include <ctx_fragment.h>
#include <ctx_sample.h>
#include <image_map_context.h>
#include <image_io_stream.h>
#include <unique_string.h>

#include "lux_runtime.h"

// Deux bibliotheques que build.py ne lie pas (encore) : UniqueString vit dans
// ix_shading_variable, le flux de textures OIIO de Clarisse dans ix_image_io.
#pragma comment(lib, "J:/Clarisse-SDK/lib/ix_shading_variable.lib")
#pragma comment(lib, "J:/Clarisse-SDK/lib/ix_image_io.lib")

namespace {

// ---------------------------------------------------------------------------
// Petite algebre locale (on evite de dependre des operateurs de GMathVec3).
// ---------------------------------------------------------------------------

struct V3 {
    float x, y, z;
    V3() : x(0), y(0), z(0) {}
    V3(float v) : x(v), y(v), z(v) {}
    V3(float a, float b, float c) : x(a), y(b), z(c) {}
    V3 operator+(const V3& o) const { return V3(x + o.x, y + o.y, z + o.z); }
    V3 operator-(const V3& o) const { return V3(x - o.x, y - o.y, z - o.z); }
    V3 operator*(const V3& o) const { return V3(x * o.x, y * o.y, z * o.z); }
    V3 operator*(float s) const { return V3(x * s, y * s, z * s); }
    float avg() const { return (x + y + z) / 3.0f; }
};

inline float clamp01(float v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }
inline V3 clamp01(const V3& v) { return V3(clamp01(v.x), clamp01(v.y), clamp01(v.z)); }
inline V3 lerp(const V3& a, const V3& b, float t) { return a * (1 - t) + b * t; }

// Reflectance a incidence normale d'un conducteur d'indice complexe n + ik.
inline float f0_nk(float n, float k) {
    const float a = (n - 1) * (n - 1) + k * k, b = (n + 1) * (n + 1) + k * k;
    return b > 0 ? a / b : 0;
}

// Couleurs d'apercu des presets LuxCore (approximations de F0 / de la teinte
// de la peinture, pas les donnees spectrales de LuxCore).
bool preset_color(const char *name, V3& c) {
    static const struct { const char *n; float r, g, b; } table[] = {
        {"aluminium", 0.91f, 0.92f, 0.92f}, {"amorphous carbon", 0.08f, 0.08f, 0.08f},
        {"silver", 0.97f, 0.96f, 0.91f}, {"gold", 1.00f, 0.78f, 0.34f},
        {"copper", 0.95f, 0.64f, 0.54f},
        {"ford f8", 0.03f, 0.03f, 0.04f}, {"polaris silber", 0.55f, 0.55f, 0.56f},
        {"opel titan", 0.42f, 0.42f, 0.40f}, {"bmw339", 0.18f, 0.22f, 0.32f},
        {"2k acrylack", 0.55f, 0.04f, 0.04f}, {"white", 0.85f, 0.85f, 0.85f},
        {"blue", 0.04f, 0.08f, 0.45f}, {"blue matte", 0.05f, 0.09f, 0.35f},
    };
    for (unsigned int i = 0; i < sizeof(table) / sizeof(table[0]); i++) {
        if (strcmp(table[i].n, name) == 0) { c = V3(table[i].r, table[i].g, table[i].b); return true; }
    }
    return false;
}

// ---------------------------------------------------------------------------
// Evaluateur d'attribut texturable : constante ou texture branchee.
// ---------------------------------------------------------------------------

struct Input {
    OfAttrDynEvaluator ev;
    const OfAttr *attr;
    Input() : attr(0) {}
    void bind(OfObject& object, const char *name) {
        attr = name ? object.get_attribute(name) : 0;
        if (attr) ev.set_attribute(attr);
    }
    void resync() { if (attr) ev.resync_attribute(); }
    bool linked() const { return attr && ev.is_textured(); }
    V3 col(const CtxEval& e, CtxShader& c, const V3& def) const {
        if (!attr) return def;
        GMathVec4f v;
        ev.eval(e, c, v);
        return V3(v[0], v[1], v[2]);
    }
    float flt(const CtxEval& e, CtxShader& c, float def) const {
        if (!attr) return def;
        double d = def;
        ev.eval(e, c, d);
        return (float)d;
    }
};

// Cosinus entre la normale d'ombrage et la direction de l'oeil : tout
// l'eclairage de l'apercu en decoule (lumiere frontale, "facing ratio").
float facing(const CtxEval& eval, CtxShader& ctx) {
    if (!ctx.fragment || !ctx.fragment->get_intersection()) return 1.0f;
    // Direction du rayon et non get_eye_direction() : mesure faite, cette
    // derniere ne donne un eclairage correct que pour un objet centre a
    // l'origine (les spheres decalees sortaient noires).
    const GMathRay<> *ray = ctx.fragment->get_ray();
    if (!ray) return 1.0f;
    CtxSample& s = ctx.fragment->get_shading_sample(eval);
    const GMathVec3d& n = s.get_normal();
    const GMathVec3d& e = ray->get_direction();
    const double l = sqrt(n.dot(n) * e.dot(e));
    if (l <= 0) return 1.0f;
    return clamp01((float)fabs(n.dot(e) / l));
}

thread_local int t_depth = 0;   // garde contre les cycles mix -> mix
thread_local int t_tex_depth = 0;   // garde contre les chaines de textures qui bouclent

// Sortie toujours finie et bornee : une division ou une puissance degenerees
// dans un graphe d'utilisateur ne doivent jamais injecter de NaN/inf dans le
// rendu natif.
inline float sane(float v, float hi) {
    if (!(v == v) || v > 1e30f || v < -1e30f) return 0.0f;   // NaN ou inf
    return v < -hi ? -hi : (v > hi ? hi : v);
}
inline V3 sane(const V3& c, float hi) { return V3(sane(c.x, hi), sane(c.y, hi), sane(c.z, hi)); }

// ---------------------------------------------------------------------------
// Materiau
// ---------------------------------------------------------------------------

std::map<std::string, const LuxMatRecipe *>& mat_recipes() {
    static std::map<std::string, const LuxMatRecipe *> m;
    return m;
}
std::map<std::string, const LuxTexRecipe *>& tex_recipes() {
    static std::map<std::string, const LuxTexRecipe *> m;
    return m;
}

class LuxMaterialModule : public ModuleMaterial {
public:
    LuxMaterialModule(const LuxMatRecipe *r) : recipe(r), attr_a(0), attr_b(0),
        has_preset(false), preset_col(0.5f), emission_gain(1.0f), ref_lin(false) {}

    const LuxMatRecipe *recipe;
    Input color, spec, rough, metal, amount, transp, emission, n, k, fresnel, specular;
    OfAttr *attr_a, *attr_b;
    bool has_preset;
    V3 preset_col;
    V3 emission_gain;
    bool ref_lin;
    // Le callback de changement passe AVANT que Clarisse n enregistre la
    // nouvelle valeur (mesure : preset relu a l ancienne valeur). Les
    // constantes lues dans les attributs sont donc recalculees au premier
    // ombrage qui suit un changement.
    mutable std::atomic<bool> stale{true};

    void shade(const CtxEval& eval, CtxShader& ctx, V3& out_col, V3& out_op) const;

protected:
    void module_constructor(OfObject& object) override {
        ModuleMaterial::module_constructor(object);
        color.bind(object, recipe->color);
        spec.bind(object, recipe->spec);
        rough.bind(object, recipe->rough);
        metal.bind(object, recipe->metal);
        amount.bind(object, recipe->amount);
        transp.bind(object, "transparency__front");
        emission.bind(object, "emission");
        if (recipe->kind == LUX_MAT_METAL) {
            n.bind(object, "n");
            k.bind(object, "k");
            fresnel.bind(object, "fresnel");
        }
        if (recipe->kind == LUX_MAT_DISNEY) specular.bind(object, "specular");
        attr_a = recipe->a ? object.get_attribute(recipe->a) : 0;
        attr_b = recipe->b ? object.get_attribute(recipe->b) : 0;
        refresh_constants(object);
    }

public:
    // Appele par le callback de classe cb_on_attribute_change (et non par
    // l'override virtuel on_attribute_change : dans un SDK reconstruit, rien
    // ne garantit la place de ce virtuel dans la vtable ; le callback de
    // classe est la voie deja eprouvee par bokeh_camera).
    void changed() {
        color.resync(); spec.resync(); rough.resync(); metal.resync(); amount.resync();
        transp.resync(); emission.resync(); n.resync(); k.resync(); fresnel.resync();
        specular.resync();
        refresh_constants(*get_object());
        stale = true;
    }

private:
    void refresh_constants(OfObject& object) {
        // Le moteur natif n'interroge l'opacite d'un materiau que s'il se
        // declare transparent. Verre, null et composes le sont toujours ; les
        // autres des que transparency.front (une OPACITE dans LuxCore) est < 1 ou texturee.
        bool transparent = recipe->kind == LUX_MAT_GLASS || recipe->kind == LUX_MAT_NULL ||
                           recipe->kind == LUX_MAT_MIX || recipe->kind == LUX_MAT_TWOSIDED ||
                           recipe->kind == LUX_MAT_COATING;
        OfAttr *tf = object.get_attribute("transparency__front");
        if (tf && (tf->is_textured() || tf->get_vec3d()[0] + tf->get_vec3d()[1] + tf->get_vec3d()[2] < 3.0 - 1e-6))
            transparent = true;
        set_is_transparent(transparent ? 0xFFFFFFFFu : 0u);
        set_max_transparency(transparent ? 1.0f : 0.0f);

        has_preset = false;
        if (recipe->preset) {
            OfAttr *p = object.get_attribute(recipe->preset);
            if (p) {
                const CoreString s = p->get_string();
                V3 c;
                if (s.get_length() > 0 && preset_color(s.get_data(), c)) {
                    has_preset = true;
                    preset_col = c;
                }
            }
        }
        OfAttr *g = object.get_attribute("emission__gain");
        if (g) {
            const GMathVec3d v = g->get_vec3d();
            emission_gain = V3((float)v[0], (float)v[1], (float)v[2]);
        }
    }
};

const V3 kDefaultGrey(0.5f);

void shade_reference(const OfAttr *attr, const CtxEval& eval, CtxShader& ctx, V3& c, V3& o) {
    c = kDefaultGrey * (0.2f + 0.8f * facing(eval, ctx));
    o = V3(1.0f);
    if (!attr || t_depth > 8) return;
    OfObject *obj = attr->get_object();
    if (!obj) return;
    ModuleMaterial *m = (ModuleMaterial *)obj->get_module();
    if (!m) return;
    GMathVec3f gc(0.0f), go(1.0f);
    t_depth++;
    m->shade_basic(eval, ctx, &gc, &go);
    t_depth--;
    c = V3(gc[0], gc[1], gc[2]);
    o = V3(go[0], go[1], go[2]);
}

// Lobe brillant de l'apercu : un reflet frontal d'autant plus serre que la
// surface est lisse, plus un liseré de Fresnel.
inline float highlight(float f, float r) {
    const float s = 1.0f - clamp01(r);
    return 0.55f * s * powf(f, 2.0f + 80.0f * s * s) + 0.12f * powf(1.0f - f, 4.0f) * s;
}

void LuxMaterialModule::shade(const CtxEval& eval, CtxShader& ctx, V3& c, V3& o) const
{
    if (stale.load() && stale.exchange(false))
        const_cast<LuxMaterialModule *>(this)->refresh_constants(*get_object());
    const float f = facing(eval, ctx);
    const float lambert = 0.2f + 0.8f * f;
    o = V3(1.0f);
    switch (recipe->kind) {
    case LUX_MAT_DIFFUSE:
        c = color.col(eval, ctx, kDefaultGrey) * lambert;
        break;
    case LUX_MAT_TRANSLUCENT: {
        const V3 kr = color.col(eval, ctx, kDefaultGrey), kt = spec.col(eval, ctx, kDefaultGrey);
        c = clamp01(kr + kt * 0.35f) * lambert;
        break;
    }
    case LUX_MAT_GLOSSY: {
        const V3 kd = has_preset ? preset_col : color.col(eval, ctx, kDefaultGrey);
        const V3 ks = spec.col(eval, ctx, V3(0.04f));
        const float r = rough.flt(eval, ctx, 0.1f);
        c = kd * lambert + clamp01(ks * 4.0f) * highlight(f, r);
        break;
    }
    case LUX_MAT_GLASS: {
        const V3 kt = color.col(eval, ctx, V3(1.0f)), kr = spec.col(eval, ctx, V3(1.0f));
        const float r = rough.flt(eval, ctx, 0.0f);
        const float fres = 0.04f + 0.96f * powf(1.0f - f, 5.0f);
        c = kt * 0.06f + kr * (0.8f * fres + highlight(f, r));
        // Le verre laisse voir le fond au centre et se referme sur les bords ;
        // un verre depoli est plus opaque.
        const float op = clamp01(0.2f + 0.8f * powf(1.0f - f, 2.0f) + 0.4f * clamp01(r));
        o = V3(op);
        break;
    }
    case LUX_MAT_MIRROR:
        c = color.col(eval, ctx, V3(1.0f)) * (0.45f + 0.4f * (1.0f - f)) + V3(highlight(f, 0.0f));
        break;
    case LUX_MAT_METAL: {
        V3 base(0.8f);
        if (has_preset) base = preset_col;
        else if (fresnel.linked()) base = fresnel.col(eval, ctx, base);
        else {
            const V3 nn = n.col(eval, ctx, V3(0.5f)), kk = k.col(eval, ctx, V3(0.5f));
            base = V3(f0_nk(nn.x, kk.x), f0_nk(nn.y, kk.y), f0_nk(nn.z, kk.z));
        }
        const float r = rough.flt(eval, ctx, 0.1f);
        c = base * (0.25f + 0.75f * powf(f, 0.5f + 2.0f * (1.0f - clamp01(r)))) + base * highlight(f, r);
        break;
    }
    case LUX_MAT_DISNEY: {
        const V3 base = color.col(eval, ctx, kDefaultGrey);
        const float m = clamp01(metal.flt(eval, ctx, 0.0f));
        const float r = rough.flt(eval, ctx, 0.5f);
        const float sp = clamp01(specular.flt(eval, ctx, 0.5f));
        const V3 ks = lerp(V3(0.08f * sp), base, m);
        c = base * (1.0f - m) * lambert + base * m * (0.25f + 0.75f * f) + clamp01(ks * 4.0f) * highlight(f, r);
        break;
    }
    case LUX_MAT_NULL:
        c = V3(0.0f);
        o = V3(0.0f);
        break;
    case LUX_MAT_MIX: {
        V3 c1, o1, c2, o2;
        shade_reference(attr_a, eval, ctx, c1, o1);
        shade_reference(attr_b, eval, ctx, c2, o2);
        const float t = clamp01(amount.flt(eval, ctx, 0.5f));
        c = lerp(c1, c2, t);
        o = lerp(o1, o2, t);
        break;
    }
    case LUX_MAT_TWOSIDED:
        shade_reference(attr_a, eval, ctx, c, o);
        break;
    case LUX_MAT_COATING: {
        shade_reference(attr_a, eval, ctx, c, o);
        const V3 ks = spec.col(eval, ctx, V3(0.04f));
        c = c + clamp01(ks * 4.0f) * highlight(f, rough.flt(eval, ctx, 0.1f));
        break;
    }
    default:
        c = kDefaultGrey * lambert;
    }

    // Communs : transparency.front est une opacite (convention LuxCore), emission.
    if (transp.attr) o = o * clamp01(transp.col(eval, ctx, V3(1.0f)).avg());




    if (emission.attr) c = c + emission.col(eval, ctx, V3(0.0f)) * emission_gain;
}

class LuxMaterialCallbacks : public ModuleMaterialCallbacks {
public:
    static OfModule *declare_module(OfObject& object, OfObjectFactory&) {
        static const LuxMatRecipe fallback = { "", LUX_MAT_DIFFUSE, "kd", 0, 0, 0, 0, 0, 0, 0 };
        const LuxMatRecipe *r = mat_recipes()[object.get_class_name().get_data()];
        if (!r) r = &fallback;   // classe derivee inconnue : apercu gris, jamais de pointeur nul
        LuxMaterialModule *m = new LuxMaterialModule(r);
        m->set_object(object);
        return m;
    }
    static bool destroy_module(OfObject&, OfObjectFactory&, OfModule *impl) {
        delete impl;
        return true;
    }
    static void shade_basic(OfObject& object, const CtxEval& eval, CtxShader& ctx,
                            GMathVec3f *color, GMathVec3f *opacity, CoreBasicArray<float>) {
        const LuxMaterialModule *m = (const LuxMaterialModule *)object.get_module();
        V3 c(0.5f), o(1.0f);
        if (m && m->recipe) m->shade(eval, ctx, c, o);
        c = sane(c, 1e4f);
        o = clamp01(sane(o, 1.0f));
        if (color) *color = GMathVec3f(c.x, c.y, c.z);
        if (opacity) *opacity = GMathVec3f(o.x, o.y, o.z);
    }
    static void get_aovs(OfObject&, CoreVector<short>&) {}
};

// ---------------------------------------------------------------------------
// Bruit d'apercu (bruit de valeur 3D, sans pretention de fidelite a LuxCore)
// ---------------------------------------------------------------------------

inline float hash3(int x, int y, int z) {
    unsigned int h = (unsigned int)x * 73856093u ^ (unsigned int)y * 19349663u ^ (unsigned int)z * 83492791u;
    h ^= h >> 13; h *= 0x5bd1e995u; h ^= h >> 15;
    return (h & 0xFFFFFFu) / float(0x1000000u);
}

float vnoise(float x, float y, float z) {
    const int ix = (int)floorf(x), iy = (int)floorf(y), iz = (int)floorf(z);
    float fx = x - ix, fy = y - iy, fz = z - iz;
    fx = fx * fx * (3 - 2 * fx); fy = fy * fy * (3 - 2 * fy); fz = fz * fz * (3 - 2 * fz);
    float v[2][2][2];
    for (int a = 0; a < 2; a++) for (int b = 0; b < 2; b++) for (int c = 0; c < 2; c++)
        v[a][b][c] = hash3(ix + a, iy + b, iz + c);
    const float x00 = v[0][0][0] + (v[1][0][0] - v[0][0][0]) * fx;
    const float x10 = v[0][1][0] + (v[1][1][0] - v[0][1][0]) * fx;
    const float x01 = v[0][0][1] + (v[1][0][1] - v[0][0][1]) * fx;
    const float x11 = v[0][1][1] + (v[1][1][1] - v[0][1][1]) * fx;
    const float y0 = x00 + (x10 - x00) * fy, y1 = x01 + (x11 - x01) * fy;
    return y0 + (y1 - y0) * fz;     // [0, 1]
}

float fbm(const V3& p, int octaves, float rough) {
    float sum = 0, amp = 0.5f, norm = 0, freq = 1;
    if (octaves < 1) octaves = 1;
    if (octaves > 10) octaves = 10;
    for (int i = 0; i < octaves; i++) {
        sum += amp * vnoise(p.x * freq, p.y * freq, p.z * freq);
        norm += amp; amp *= rough; freq *= 2.0f;
    }
    return norm > 0 ? sum / norm : 0.5f;
}

V3 blackbody(float t) {
    // Approximation de Tanner Helland, normalisee sur le maximum.
    t = t / 100.0f;
    float r, g, b;
    if (t <= 66) { r = 255; g = 99.4708f * logf(t > 1 ? t : 1) - 161.1196f; }
    else { r = 329.6987f * powf(t - 60, -0.1332f); g = 288.1222f * powf(t - 60, -0.0755f); }
    if (t >= 66) b = 255; else if (t <= 19) b = 0; else b = 138.5177f * logf(t - 10) - 305.0448f;
    V3 c = clamp01(V3(r, g, b) * (1.0f / 255.0f));
    return V3(powf(c.x, 2.2f), powf(c.y, 2.2f), powf(c.z, 2.2f));
}

V3 hsv_adjust(const V3& c, float hue, float sat, float val) {
    const float mx = fmaxf(c.x, fmaxf(c.y, c.z)), mn = fminf(c.x, fminf(c.y, c.z));
    float h = 0, s = mx > 0 ? (mx - mn) / mx : 0, v = mx;
    const float d = mx - mn;
    if (d > 0) {
        if (mx == c.x) h = fmodf((c.y - c.z) / d, 6.0f);
        else if (mx == c.y) h = (c.z - c.x) / d + 2;
        else h = (c.x - c.y) / d + 4;
        h /= 6.0f; if (h < 0) h += 1;
    }
    h = fmodf(h + hue - 0.5f + 1.0f, 1.0f);
    s = clamp01(s * sat); v = v * val;
    const float hh = h * 6, cc = v * s, x = cc * (1 - fabsf(fmodf(hh, 2) - 1)), m = v - cc;
    V3 r;
    if (hh < 1) r = V3(cc, x, 0); else if (hh < 2) r = V3(x, cc, 0); else if (hh < 3) r = V3(0, cc, x);
    else if (hh < 4) r = V3(0, x, cc); else if (hh < 5) r = V3(x, 0, cc); else r = V3(cc, 0, x);
    return r + V3(m);
}

// ---------------------------------------------------------------------------
// Texture
// ---------------------------------------------------------------------------

struct TexState {
    const LuxTexRecipe *recipe;
    Input a, b, c, d, e;
    UniqueString file;      // imagemap
    bool has_file;
    OfObject *object = nullptr;
    mutable std::atomic<bool> stale{true};   // voir LuxMaterialModule::stale
    mutable std::atomic<bool> file_bad{false};   // imagemap : fichier introuvable ou illisible
    double uvscale[2], uvdelta[2], rotation;
    TexState(const LuxTexRecipe *r) : recipe(r), has_file(false), rotation(0) {
        uvscale[0] = uvscale[1] = 1; uvdelta[0] = uvdelta[1] = 0;
    }
    void bind(OfObject& o) {
        object = &o;
        a.bind(o, recipe->a); b.bind(o, recipe->b); c.bind(o, recipe->c);
        d.bind(o, recipe->d); e.bind(o, recipe->e);
        refresh(o);
    }
    void resync(OfObject& o) {
        a.resync(); b.resync(); c.resync(); d.resync(); e.resync();
        refresh(o);
        stale = true;
    }
    void refresh(OfObject& o) {
        if (recipe->kind == LUX_TEX_IMAGEMAP) {
            OfAttr *f = o.get_attribute("file");
            const CoreString s = f ? f->get_string() : CoreString();
            has_file = s.get_length() > 0;
            file_bad = false;
            if (has_file) file = UniqueString(s.get_data());
        }
        if (recipe->mapping != 2) return;   // seul le mapping 2D a uvscale/uvdelta/rotation
        OfAttr *sc = o.get_attribute("mapping__uvscale");
        if (sc) { uvscale[0] = sc->get_double(0); uvscale[1] = sc->get_double(1); }
        OfAttr *de = o.get_attribute("mapping__uvdelta");
        if (de) { uvdelta[0] = de->get_double(0); uvdelta[1] = de->get_double(1); }
        OfAttr *ro = o.get_attribute("mapping__rotation");
        if (ro) rotation = ro->get_double();
    }
    // Mapping 2D LuxCore (uvmapping2d) applique aux UV de Clarisse.
    void map_uv(double& u, double& v) const {
        if (rotation != 0) {
            const double a = rotation * 3.14159265358979 / 180.0, cs = cos(a), sn = sin(a);
            const double uu = u * cs - v * sn, vv = u * sn + v * cs;
            u = uu; v = vv;
        }
        u = u * uvscale[0] + uvdelta[0];
        v = v * uvscale[1] + uvdelta[1];
    }
    V3 eval(const CtxEval& ev, CtxShader& ctx, const TextureOutput& out) const;
};

V3 TexState::eval(const CtxEval& ev, CtxShader& ctx, const TextureOutput& out) const
{
    if (object && stale.load() && stale.exchange(false))
        const_cast<TexState *>(this)->refresh(*object);
    const V3 one(1.0f), zero(0.0f);
    double u = out.uvw[0], v = out.uvw[1];
    const V3 p((float)out.uvw[0], (float)out.uvw[1], (float)out.uvw[2]);
    if (recipe->mapping == 2) map_uv(u, v);

    switch (recipe->kind) {
    case LUX_TEX_NEUTRAL: return V3(0.5f);
    case LUX_TEX_PASS: return a.col(ev, ctx, V3(0.5f));
    case LUX_TEX_CONST1: return V3(a.flt(ev, ctx, 1.0f));
    case LUX_TEX_CONST3: return a.col(ev, ctx, one);
    case LUX_TEX_IMAGEMAP: {
        if (!has_file) return V3(0.5f);
        float rgba[4] = {0.5f, 0.5f, 0.5f, 1.0f};
        unsigned int channels[4] = {0, 1, 2, 3};
        MapEvalCtx mc;
        mc.u = u - floor(u);
        mc.v = 1.0 - (v - floor(v));       // OIIO : origine en haut
        mc.channel_count = 3;
        mc.channels = channels;
        ImageIOTextureStream *stream = ImageIOTextureStream::get_texture_stream();
        if (file_bad.load()) return V3(1.0f, 0.0f, 1.0f);
        if (!stream || !stream->evaluate(file, mc, 1, 1, 1, 0, rgba)) {
            file_bad = true;            // introuvable ou illisible : magenta, sans reessayer
            return V3(1.0f, 0.0f, 1.0f);
        }
        const float gain = b.flt(ev, ctx, 1.0f), gamma = c.flt(ev, ctx, 1.0f);
        V3 col(rgba[0], rgba[1], rgba[2]);
        if (gamma != 1.0f && gamma > 0)
            col = V3(powf(fmaxf(col.x, 0), gamma), powf(fmaxf(col.y, 0), gamma), powf(fmaxf(col.z, 0), gamma));
        return col * gain;
    }
    case LUX_TEX_CHECKER2D: {
        const int par = ((int)floor(u) + (int)floor(v)) & 1;
        return par ? b.col(ev, ctx, zero) : a.col(ev, ctx, one);
    }
    case LUX_TEX_CHECKER3D: {
        const int par = ((int)floorf(p.x) + (int)floorf(p.y) + (int)floorf(p.z)) & 1;
        return par ? b.col(ev, ctx, zero) : a.col(ev, ctx, one);
    }
    case LUX_TEX_DOTS: {
        const double fu = u - floor(u) - 0.5, fv = v - floor(v) - 0.5;
        return (fu * fu + fv * fv < 0.0625) ? a.col(ev, ctx, one) : b.col(ev, ctx, zero);
    }
    case LUX_TEX_UV: return V3((float)(u - floor(u)), (float)(v - floor(v)), 0.0f);
    case LUX_TEX_FBM: return V3(fbm(p, (int)a.flt(ev, ctx, 8), b.flt(ev, ctx, 0.5f)));
    case LUX_TEX_WRINKLED: return V3(fabsf(fbm(p, (int)a.flt(ev, ctx, 8), b.flt(ev, ctx, 0.5f)) * 2 - 1));
    case LUX_TEX_WINDY: return V3(fbm(p * 0.1f, 3, 0.5f) * fbm(p, 6, 0.5f) * 2.0f);
    case LUX_TEX_MARBLE: {
        const float sc = c.flt(ev, ctx, 1.0f), var = d.flt(ev, ctx, 0.2f);
        const float t = 0.5f + 0.5f * sinf(p.y * sc * 3.0f + 8.0f * (var + 0.3f) * fbm(p * sc, 6, 0.5f));
        return lerp(V3(0.58f, 0.58f, 0.6f), V3(0.92f, 0.9f, 0.86f), t);
    }
    case LUX_TEX_BNOISE: {
        const float sz = a.flt(ev, ctx, 0.25f);
        return V3(fbm(p * (1.0f / (sz > 1e-4f ? sz : 1e-4f)), 4, 0.5f));
    }
    case LUX_TEX_WOOD: {
        const float sz = a.flt(ev, ctx, 0.25f);
        const float r = sqrtf(p.x * p.x + p.z * p.z) * 10.0f + 4.0f * fbm(p * (1.0f / (sz > 1e-4f ? sz : 1e-4f)), 3, 0.5f);
        return V3(0.5f + 0.5f * sinf(r));
    }
    case LUX_TEX_BLEND: return V3(clamp01(p.x * 0.5f + 0.5f));
    case LUX_TEX_BRICK: {
        const float w = fmaxf(c.flt(ev, ctx, 0.3f), 1e-4f), h = fmaxf(d.flt(ev, ctx, 0.1f), 1e-4f);
        const float m = e.flt(ev, ctx, 0.01f);
        const float row = floorf(p.y / h);
        const float x = p.x / w + (fmodf(fabsf(row), 2.0f) > 0.5f ? 0.5f : 0.0f);
        const float fx = (x - floorf(x)) * w, fy = (p.y / h - row) * h;
        const bool mortar = fx < m || fx > w - m || fy < m || fy > h - m;
        return mortar ? b.col(ev, ctx, V3(0.2f)) : a.col(ev, ctx, one);
    }
    case LUX_TEX_AVG3: return (a.col(ev, ctx, one) + b.col(ev, ctx, one) + c.col(ev, ctx, one)) * (1.0f / 3.0f);
    case LUX_TEX_AVG4: return (a.col(ev, ctx, zero) + b.col(ev, ctx, one) + c.col(ev, ctx, zero) + d.col(ev, ctx, one)) * 0.25f;
    case LUX_TEX_MUL: return a.col(ev, ctx, one) * b.col(ev, ctx, one);
    case LUX_TEX_ADD: return a.col(ev, ctx, one) + b.col(ev, ctx, one);
    case LUX_TEX_SUB: return a.col(ev, ctx, one) - b.col(ev, ctx, one);
    case LUX_TEX_DIV: {
        const V3 x = a.col(ev, ctx, one), y = b.col(ev, ctx, one);
        return V3(y.x != 0 ? x.x / y.x : 0, y.y != 0 ? x.y / y.y : 0, y.z != 0 ? x.z / y.z : 0);
    }
    case LUX_TEX_MIX: return lerp(b.col(ev, ctx, zero), c.col(ev, ctx, one), a.flt(ev, ctx, 0.5f));
    case LUX_TEX_POW: {
        const V3 x = a.col(ev, ctx, one); const float y = b.flt(ev, ctx, 1.0f);
        return V3(powf(fmaxf(x.x, 0), y), powf(fmaxf(x.y, 0), y), powf(fmaxf(x.z, 0), y));
    }
    case LUX_TEX_ABS: { const V3 x = a.col(ev, ctx, one); return V3(fabsf(x.x), fabsf(x.y), fabsf(x.z)); }
    case LUX_TEX_CLAMP: {
        const V3 x = a.col(ev, ctx, one); const float lo = b.flt(ev, ctx, 0), hi = c.flt(ev, ctx, 1);
        return V3(fminf(fmaxf(x.x, lo), hi), fminf(fmaxf(x.y, lo), hi), fminf(fmaxf(x.z, lo), hi));
    }
    case LUX_TEX_REMAP: {
        const float x = a.flt(ev, ctx, 0.5f), s0 = b.flt(ev, ctx, 0), s1 = c.flt(ev, ctx, 1);
        const float t0 = d.flt(ev, ctx, 0), t1 = e.flt(ev, ctx, 1);
        const float t = s1 != s0 ? clamp01((x - s0) / (s1 - s0)) : 0.0f;
        return V3(t0 + (t1 - t0) * t);
    }
    case LUX_TEX_DOT: { const V3 x = a.col(ev, ctx, one), y = b.col(ev, ctx, one); return V3(x.x * y.x + x.y * y.y + x.z * y.z); }
    case LUX_TEX_LESS: return V3(a.flt(ev, ctx, 1) < b.flt(ev, ctx, 1) ? 1.0f : 0.0f);
    case LUX_TEX_GREATER: return V3(a.flt(ev, ctx, 1) > b.flt(ev, ctx, 1) ? 1.0f : 0.0f);
    case LUX_TEX_ROUND: {
        const V3 x = a.col(ev, ctx, one); const float inc = b.flt(ev, ctx, 0.5f);
        if (inc == 0) return x;
        return V3(roundf(x.x / inc) * inc, roundf(x.y / inc) * inc, roundf(x.z / inc) * inc);
    }
    case LUX_TEX_MOD: {
        const V3 x = a.col(ev, ctx, one); const float m = b.flt(ev, ctx, 0.5f);
        if (m == 0) return x;
        return V3(fmodf(x.x, m), fmodf(x.y, m), fmodf(x.z, m));
    }
    case LUX_TEX_MAKE3: return V3(a.flt(ev, ctx, 1), b.flt(ev, ctx, 1), c.flt(ev, ctx, 1));
    case LUX_TEX_SPLIT: {
        const V3 x = a.col(ev, ctx, one); const int ch = (int)b.flt(ev, ctx, 0);
        return V3(ch == 0 ? x.x : (ch == 1 ? x.y : x.z));
    }
    case LUX_TEX_BAND: {
        const float t = a.flt(ev, ctx, 0.5f), o0 = b.flt(ev, ctx, 0), o1 = d.flt(ev, ctx, 1);
        const float s = o1 != o0 ? clamp01((t - o0) / (o1 - o0)) : 0.0f;
        return lerp(c.col(ev, ctx, zero), e.col(ev, ctx, one), s);
    }
    case LUX_TEX_HSV: return hsv_adjust(a.col(ev, ctx, one), b.flt(ev, ctx, 0.5f), c.flt(ev, ctx, 1), d.flt(ev, ctx, 1));
    case LUX_TEX_BRIGHTCONTRAST: {
        const V3 x = a.col(ev, ctx, one); const float br = b.flt(ev, ctx, 0), co = c.flt(ev, ctx, 0);
        return (x - V3(0.5f)) * (1.0f + co) + V3(0.5f + br);
    }
    case LUX_TEX_BLACKBODY: return blackbody(a.flt(ev, ctx, 6500));
    case LUX_TEX_FRESNELNK: {
        const V3 nn = a.col(ev, ctx, one), kk = b.col(ev, ctx, one);
        return V3(f0_nk(nn.x, kk.x), f0_nk(nn.y, kk.y), f0_nk(nn.z, kk.z));
    }
    }
    return V3(0.5f);
}

template <class BASE>
class LuxTextureModuleT : public BASE {
public:
    LuxTextureModuleT(const LuxTexRecipe *r) : state(r) {}
    TexState state;
protected:
    void module_constructor(OfObject& object) override {
        BASE::module_constructor(object);
        state.bind(object);
    }
public:
    void changed() { state.resync(*BASE::get_object()); }
};

typedef LuxTextureModuleT<ModuleTexture> LuxTextureModule;
typedef LuxTextureModuleT<ModuleTextureSpatial> LuxTextureSpatialModule;

template <class MODULE>
class LuxTextureCallbacks : public ModuleTextureCallbacks {
public:
    static OfModule *declare_module(OfObject& object, OfObjectFactory&) {
        static const LuxTexRecipe fallback = { "", LUX_TEX_NEUTRAL, 0, 0, 0, 0, 0, 0 };
        const LuxTexRecipe *r = tex_recipes()[object.get_class_name().get_data()];
        if (!r) r = &fallback;
        MODULE *m = new MODULE(r);
        m->set_object(object);
        return m;
    }
    static bool destroy_module(OfObject&, OfObjectFactory&, OfModule *impl) {
        delete impl;
        return true;
    }
    static bool evaluate(OfObject& object, const CtxEval& eval, CtxShader& ctx, TextureOutput& out) {
        const MODULE *m = (const MODULE *)object.get_module();
        V3 c(0.5f);
        // Une chaine de textures qui se reference elle-meme (si Clarisse la
        // laissait passer) finirait en debordement de pile : on coupe.
        if (m && m->state.recipe && t_tex_depth < 32) {
            t_tex_depth++;
            c = m->state.eval(eval, ctx, out);
            t_tex_depth--;
        }
        c = sane(c, 1e6f);
        out.color = GMathVec4f(c.x, c.y, c.z, 1.0f);
        return true;
    }
};

typedef OfClassCallbacks::OnAttributeChangeCallback AttrChangeCb;

// Callback herite de la classe de base, par classe : on le rappelle avant le
// notre pour ne rien retirer au traitement de Material / TextureSpatial.
std::map<std::string, AttrChangeCb>& inherited_attr_cbs() {
    static std::map<std::string, AttrChangeCb> m;
    return m;
}

template <class MODULE>
void on_attribute_change(OfObject& object, const OfAttr& attr, int& dirtiness, const int& flags)
{
    AttrChangeCb inherited = inherited_attr_cbs()[object.get_class_name().get_data()];
    if (inherited) inherited(object, attr, dirtiness, flags);
    MODULE *m = (MODULE *)object.get_module();
    if (m) m->changed();
}

template <class MODULE, class CB>
void finish_registration(OfClass *cls, CB *cb, LuxCreateCma create_cma, const char *name)
{
    cls->set_callbacks(*cb);
    cb->init_parent_callbacks(*cls);
    cb->cb_create_cma = (ModuleObjectCallbacks::CreateCmaCallback)create_cma;
    inherited_attr_cbs()[name] = cb->cb_on_attribute_change;
    cb->cb_on_attribute_change = on_attribute_change<MODULE>;
}

} // namespace

void
lux_register_material(CoreVector<OfClass *>& new_classes, OfClass *cls,
                      LuxCreateCma create_cma, const LuxMatRecipe *recipe)
{
    if (!cls) return;
    mat_recipes()[recipe->cls] = recipe;
    new_classes.add(cls);
    LuxMaterialCallbacks *cb = new LuxMaterialCallbacks();
    finish_registration<LuxMaterialModule>(cls, cb, create_cma, recipe->cls);
    cb->cb_create_module = LuxMaterialCallbacks::declare_module;
    cb->cb_destroy_module = LuxMaterialCallbacks::destroy_module;
    cb->cb_shade_basic = LuxMaterialCallbacks::shade_basic;
    cb->cb_get_aovs = LuxMaterialCallbacks::get_aovs;
}

void
lux_register_texture(CoreVector<OfClass *>& new_classes, OfClass *cls,
                     LuxCreateCma create_cma, const LuxTexRecipe *recipe, bool spatial)
{
    if (!cls) return;
    tex_recipes()[recipe->cls] = recipe;
    new_classes.add(cls);
    if (spatial) {
        typedef LuxTextureCallbacks<LuxTextureSpatialModule> CB;
        CB *cb = new CB();
        finish_registration<LuxTextureSpatialModule>(cls, cb, create_cma, recipe->cls);
        cb->cb_create_module = CB::declare_module;
        cb->cb_destroy_module = CB::destroy_module;
        cb->cb_evaluate = CB::evaluate;
    } else {
        typedef LuxTextureCallbacks<LuxTextureModule> CB;
        CB *cb = new CB();
        finish_registration<LuxTextureModule>(cls, cb, create_cma, recipe->cls);
        cb->cb_create_module = CB::declare_module;
        cb->cb_destroy_module = CB::destroy_module;
        cb->cb_evaluate = CB::evaluate;
    }
}

IX_BEGIN_EXTERN_C

DSO_EXPORT void
on_register_module(OfApp& app, CoreVector<OfClass *>& new_classes)
{
    lux_register_all(app, new_classes);
}

IX_END_EXTERN_C
