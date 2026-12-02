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
// Modele de fils (revue docs/revue-luxcore.md, M-1 a M-4)
//
// Les fils de rendu ne lisent QUE des instantanes immuables. Chaque contexte
// d'evaluation (CtxEval) recoit, par cb_create_eval_data, un instantane
// (MatSnap / TexSnap) construit a sa creation : evaluateurs d'attributs
// texturables fraichement lies, constantes lues (preset, fichier, mapping,
// gain d'emission), references de materiaux resolues. Les fils de rendu le
// relisent par CtxEval::get_eval_data() et n'ecrivent jamais dans le module.
// Plus de cache dans le module, plus de drapeau `stale`, plus de const_cast.
//
// Mesure : pour Material, Texture et TextureSpatial, cb_create_eval_data
// herite pointe vers le meme talon generique que cb_create_class_eval_data
// (repli de code identique, pas de donnees) : le callback est libre.
//
// Seul etat de module encore ecrit : le drapeau de transparence, et
// uniquement depuis le fil principal (construction, callback de changement).
// ---------------------------------------------------------------------------

// Evaluateur d'attribut texturable : constante ou texture branchee.
struct Input {
    OfAttrDynEvaluator ev;
    const OfAttr *attr;
    Input() : attr(0) {}
    void bind(const OfObject& object, const char *name) {
        attr = name ? object.get_attribute(name) : 0;
        if (attr) ev.set_attribute(attr);
    }
    bool linked() const { return attr && ev.is_textured(); }
    V3 col(const CtxEval& e, CtxShader& c, const V3& def) const {
        if (!attr) return def;
        GMathVec4f v;
        if (!ev.eval(e, c, v)) return def;          // M-10 : un echec rend le defaut, pas 0
        return V3(v[0], v[1], v[2]);
    }
    float flt(const CtxEval& e, CtxShader& c, float def) const {
        if (!attr) return def;
        double d = def;
        if (!ev.eval(e, c, d)) return def;
        return (float)d;
    }
};

// Cosinus entre la normale d'ombrage et la direction du rayon : tout
// l'eclairage de l'apercu en decoule (lumiere frontale, "facing ratio").
// get_eye_direction() n'eclaire correctement qu'un objet centre (mesure).
float facing(const CtxEval& eval, CtxShader& ctx) {
    if (!ctx.fragment || !ctx.fragment->get_intersection()) return 1.0f;
    const GMathRay<> *ray = ctx.fragment->get_ray();
    if (!ray) return 1.0f;
    CtxSample& s = ctx.fragment->get_shading_sample(eval);
    const GMathVec3d& n = s.get_normal();
    const GMathVec3d& e = ray->get_direction();
    const double l = sqrt(n.dot(n) * e.dot(e));
    if (!(l > 0)) return 1.0f;
    return clamp01((float)fabs(n.dot(e) / l));
}

thread_local int t_depth = 0;            // materiaux imbriques (mix -> mix ...)
thread_local int t_tex_depth = 0;        // textures imbriquees
thread_local unsigned t_tex_budget = 0;  // evaluations de textures pour l'echantillon en cours
const int kMaxMatDepth = 8;
const int kMaxTexDepth = 32;
// M-5 : la profondeur ne borne pas le nombre d'evaluations (25 `add` dont les
// deux entrees sont la precedente = 2^25 evaluations). On plafonne le total
// par evaluation de premier niveau ; au-dela, gris neutre.
const unsigned kTexBudget = 4096;

// Sortie toujours finie et bornee : NaN/inf -> 0.
inline float sane(float v, float hi) {
    if (!(v == v) || v > 1e30f || v < -1e30f) return 0.0f;
    return v < -hi ? -hi : (v > hi ? hi : v);
}
inline V3 sane(const V3& c, float hi) { return V3(sane(c.x, hi), sane(c.y, hi), sane(c.z, hi)); }

// M-9 : conversions flottant -> entier sans comportement indefini.
inline double wrapc(double v) {
    if (!(v == v)) return 0.0;
    if (v > 1e6 || v < -1e6) v = fmod(v, 1e6);       // garde la periodicite, borne l'entier
    return v;
}
inline int ifloor(double v) { return (int)floor(wrapc(v)); }
inline int iclampf(float v, int lo, int hi) {
    if (!(v == v) || v < lo) return lo;
    if (v > hi) return hi;
    return (int)v;
}

// Recettes : figees apres l'enregistrement des classes (fil principal), lues
// ensuite par find() seulement (M-6 : operator[] inserait).
std::map<std::string, const LuxMatRecipe *>& mat_recipes() {
    static std::map<std::string, const LuxMatRecipe *> m;
    return m;
}
std::map<std::string, const LuxTexRecipe *>& tex_recipes() {
    static std::map<std::string, const LuxTexRecipe *> m;
    return m;
}
template <class R>
const R *find_recipe(std::map<std::string, const R *>& table, const OfObject& object) {
    typename std::map<std::string, const R *>::const_iterator it = table.find(object.get_class_name().get_data());
    return it == table.end() ? 0 : it->second;
}

const LuxMatRecipe kMatFallback = { "", LUX_MAT_DIFFUSE, "kd", 0, 0, 0, 0, 0, 0, 0 };
const LuxTexRecipe kTexFallback = { "", LUX_TEX_NEUTRAL, 0, 0, 0, 0, 0, 0 };

// ---------------------------------------------------------------------------
// Materiau
// ---------------------------------------------------------------------------

const unsigned kMatMagic = 0x4C55584Du;   // "LUXM" : l'eval data est bien un MatSnap
const unsigned kTexMagic = 0x4C555854u;   // "LUXT"

// Materiau reference (mix, twosided, glossycoating), resolu a l'instantane.
// M-13 : un materiau tiers sans cb_shade_basic (OSL...) est ignore.
const ModuleMaterial *resolve_material(const OfObject& o, const char *name) {
    if (!name) return 0;
    const OfAttr *a = o.get_attribute(name);
    if (!a) return 0;
    OfObject *ref = a->get_object();
    if (!ref || !ref->get_class().is_kindof("Material")) return 0;
    const ModuleMaterialCallbacks& cb = (const ModuleMaterialCallbacks&)ref->get_class().get_callbacks();
    if (!cb.cb_shade_basic) return 0;
    return (const ModuleMaterial *)ref->get_module();
}

struct MatSnap {
    unsigned magic;
    const LuxMatRecipe *recipe;
    Input color, spec, rough, metal, amount, transp, emission, n, k, fresnel, specular;
    const ModuleMaterial *ref_a, *ref_b;
    bool has_preset;
    V3 preset_col, emission_gain;

    MatSnap(const OfObject& o, const LuxMatRecipe *r)
        : magic(kMatMagic), recipe(r), ref_a(0), ref_b(0), has_preset(false),
          preset_col(0.5f), emission_gain(1.0f) {
        color.bind(o, r->color);
        spec.bind(o, r->spec);
        rough.bind(o, r->rough);
        metal.bind(o, r->metal);
        amount.bind(o, r->amount);
        transp.bind(o, "transparency__front");
        emission.bind(o, "emission");
        if (r->kind == LUX_MAT_METAL) {
            n.bind(o, "n");
            k.bind(o, "k");
            fresnel.bind(o, "fresnel");
        }
        if (r->kind == LUX_MAT_DISNEY) specular.bind(o, "specular");
        ref_a = resolve_material(o, r->a);
        ref_b = resolve_material(o, r->b);
        if (r->preset) {
            const OfAttr *p = o.get_attribute(r->preset);
            if (p) {
                const CoreString s = p->get_string();
                V3 c;
                if (s.get_length() > 0 && preset_color(s.get_data(), c)) {
                    has_preset = true;
                    preset_col = c;
                }
            }
        }
        const OfAttr *g = o.get_attribute("emission__gain");
        if (g) {
            const GMathVec3d v = g->get_vec3d();
            emission_gain = V3((float)v[0], (float)v[1], (float)v[2]);
        }
    }
};

const V3 kDefaultGrey(0.5f);

void shade_reference(const ModuleMaterial *m, const CtxEval& eval, CtxShader& ctx, V3& c, V3& o) {
    c = kDefaultGrey * (0.2f + 0.8f * facing(eval, ctx));
    o = V3(1.0f);
    if (!m || t_depth >= kMaxMatDepth) return;
    GMathVec3f gc(0.0f), go(1.0f);
    t_depth++;
    m->shade_basic(eval, ctx, &gc, &go);
    t_depth--;
    c = V3(gc[0], gc[1], gc[2]);
    o = V3(go[0], go[1], go[2]);
}

// Lobe brillant de l'apercu : un reflet frontal d'autant plus serre que la
// surface est lisse, plus un lisere de Fresnel.
inline float highlight(float f, float r) {
    const float s = 1.0f - clamp01(r);
    return 0.55f * s * powf(f, 2.0f + 80.0f * s * s) + 0.12f * powf(1.0f - f, 4.0f) * s;
}

void shade(const MatSnap& s, const CtxEval& eval, CtxShader& ctx, V3& c, V3& o)
{
    const float f = facing(eval, ctx);
    const float lambert = 0.2f + 0.8f * f;
    o = V3(1.0f);
    switch (s.recipe->kind) {
    case LUX_MAT_DIFFUSE:
        c = s.color.col(eval, ctx, kDefaultGrey) * lambert;
        break;
    case LUX_MAT_TRANSLUCENT: {
        const V3 kr = s.color.col(eval, ctx, kDefaultGrey), kt = s.spec.col(eval, ctx, kDefaultGrey);
        c = clamp01(kr + kt * 0.35f) * lambert;
        break;
    }
    case LUX_MAT_GLOSSY: {
        const V3 kd = s.has_preset ? s.preset_col : s.color.col(eval, ctx, kDefaultGrey);
        const V3 ks = s.spec.col(eval, ctx, V3(0.04f));
        const float r = s.rough.flt(eval, ctx, 0.1f);
        c = kd * lambert + clamp01(ks * 4.0f) * highlight(f, r);
        break;
    }
    case LUX_MAT_GLASS: {
        const V3 kt = s.color.col(eval, ctx, V3(1.0f)), kr = s.spec.col(eval, ctx, V3(1.0f));
        const float r = s.rough.flt(eval, ctx, 0.0f);
        const float fres = 0.04f + 0.96f * powf(1.0f - f, 5.0f);
        c = kt * 0.06f + kr * (0.8f * fres + highlight(f, r));
        // Transparent au centre, referme sur les bords ; plus opaque si depoli.
        o = V3(clamp01(0.2f + 0.8f * powf(1.0f - f, 2.0f) + 0.4f * clamp01(r)));
        break;
    }
    case LUX_MAT_MIRROR:
        c = s.color.col(eval, ctx, V3(1.0f)) * (0.45f + 0.4f * (1.0f - f)) + V3(highlight(f, 0.0f));
        break;
    case LUX_MAT_METAL: {
        V3 base(0.8f);
        if (s.has_preset) base = s.preset_col;
        else if (s.fresnel.linked()) base = s.fresnel.col(eval, ctx, base);
        else {
            const V3 nn = s.n.col(eval, ctx, V3(0.5f)), kk = s.k.col(eval, ctx, V3(0.5f));
            base = V3(f0_nk(nn.x, kk.x), f0_nk(nn.y, kk.y), f0_nk(nn.z, kk.z));
        }
        const float r = s.rough.flt(eval, ctx, 0.1f);
        c = base * (0.25f + 0.75f * powf(f, 0.5f + 2.0f * (1.0f - clamp01(r)))) + base * highlight(f, r);
        break;
    }
    case LUX_MAT_DISNEY: {
        const V3 base = s.color.col(eval, ctx, kDefaultGrey);
        const float m = clamp01(s.metal.flt(eval, ctx, 0.0f));
        const float r = s.rough.flt(eval, ctx, 0.5f);
        const float sp = clamp01(s.specular.flt(eval, ctx, 0.5f));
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
        shade_reference(s.ref_a, eval, ctx, c1, o1);
        shade_reference(s.ref_b, eval, ctx, c2, o2);
        const float t = clamp01(s.amount.flt(eval, ctx, 0.5f));
        c = lerp(c1, c2, t);
        o = lerp(o1, o2, t);
        break;
    }
    case LUX_MAT_TWOSIDED:
        shade_reference(s.ref_a, eval, ctx, c, o);
        break;
    case LUX_MAT_COATING: {
        shade_reference(s.ref_a, eval, ctx, c, o);
        const V3 ks = s.spec.col(eval, ctx, V3(0.04f));
        c = c + clamp01(ks * 4.0f) * highlight(f, s.rough.flt(eval, ctx, 0.1f));
        break;
    }
    default:
        c = kDefaultGrey * lambert;
    }
    // Communs : transparency.front est une opacite (convention LuxCore), emission.
    if (s.transp.attr) o = o * clamp01(s.transp.col(eval, ctx, V3(1.0f)).avg());
    if (s.emission.attr) c = c + s.emission.col(eval, ctx, V3(0.0f)) * s.emission_gain;
}

class LuxMaterialModule : public ModuleMaterial {
public:
    LuxMaterialModule(const LuxMatRecipe *r) : recipe(r) {}
    const LuxMatRecipe *recipe;

    // Fil principal (callback de classe). Ce callback passe AVANT que la
    // nouvelle valeur soit enregistree (mesure) : on ne peut pas la lire. M-4 :
    // des que l'opacite change, on se declare transparent par prudence (cout :
    // un peu de temps de rendu, jamais un objet opaque a tort).
    void attribute_changed(const OfAttr& attr) {
        if (strcmp(attr.get_name().get_data(), "transparency__front") == 0) declare_transparency(true);
    }

protected:
    void module_constructor(OfObject& object) override {
        ModuleMaterial::module_constructor(object);
        bool t = recipe->kind == LUX_MAT_GLASS || recipe->kind == LUX_MAT_NULL ||
                 recipe->kind == LUX_MAT_MIX || recipe->kind == LUX_MAT_TWOSIDED ||
                 recipe->kind == LUX_MAT_COATING;
        const OfAttr *tf = object.get_attribute("transparency__front");
        if (tf && (tf->is_textured() || tf->get_vec3d()[0] + tf->get_vec3d()[1] + tf->get_vec3d()[2] < 3.0 - 1e-6))
            t = true;
        declare_transparency(t);
    }

private:
    void declare_transparency(bool t) {
        set_is_transparent(t ? 0xFFFFFFFFu : 0u);
        set_max_transparency(t ? 1.0f : 0.0f);
    }
};

class LuxMaterialCallbacks : public ModuleMaterialCallbacks {
public:
    static OfModule *declare_module(OfObject& object, OfObjectFactory&) {
        const LuxMatRecipe *r = find_recipe(mat_recipes(), object);
        LuxMaterialModule *m = new LuxMaterialModule(r ? r : &kMatFallback);
        m->set_object(object);
        return m;
    }
    static bool destroy_module(OfObject&, OfObjectFactory&, OfModule *impl) {
        delete impl;
        return true;
    }
    static void *create_eval_data(const OfObject& object, const CtxEval&) {
        const LuxMaterialModule *m = (const LuxMaterialModule *)object.get_module();
        return new MatSnap(object, m && m->recipe ? m->recipe : &kMatFallback);
    }
    static void destroy_eval_data(const OfObject&, const CtxEval&, void *data) {
        delete (MatSnap *)data;
    }
    static void shade_basic(OfObject& object, const CtxEval& eval, CtxShader& ctx,
                            GMathVec3f *color, GMathVec3f *opacity, CoreBasicArray<float>) {
        const LuxMaterialModule *m = (const LuxMaterialModule *)object.get_module();
        V3 c(0.5f), o(1.0f);
        const MatSnap *s = (const MatSnap *)eval.get_eval_data();
        if (s && s->magic == kMatMagic) {
            shade(*s, eval, ctx, c, o);
        } else if (m && m->recipe) {
            // Contexte sans eval data (apercu d'interface...) : instantane local,
            // prive a ce fil -- correct, seulement plus lent.
            const MatSnap local(object, m->recipe);
            shade(local, eval, ctx, c, o);
        }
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

float vnoise(float xin, float yin, float zin) {
    const double x = wrapc(xin), y = wrapc(yin), z = wrapc(zin);
    const int ix = (int)floor(x), iy = (int)floor(y), iz = (int)floor(z);
    float fx = (float)(x - ix), fy = (float)(y - iy), fz = (float)(z - iz);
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
    rough = sane(rough, 1.0f);
    for (int i = 0; i < octaves; i++) {
        sum += amp * vnoise(p.x * freq, p.y * freq, p.z * freq);
        norm += fabsf(amp); amp *= rough; freq *= 2.0f;
    }
    return norm > 0 ? sum / norm : 0.5f;
}

inline float inv_size(float sz) {       // taille de bruit -> frequence, bornee
    sz = fabsf(sane(sz, 1e6f));
    return 1.0f / (sz > 1e-4f ? sz : 1e-4f);
}

V3 blackbody(float t) {
    // Approximation de Tanner Helland, normalisee sur le maximum.
    t = fmaxf(sane(t, 1e6f), 0.0f) / 100.0f;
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
    h = fmodf(h + sane(hue, 1e3f) - 0.5f + 1000.0f, 1.0f);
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

struct TexSnap {
    unsigned magic;
    const LuxTexRecipe *recipe;
    Input a, b, c, d, e;
    UniqueString file;                  // imagemap
    bool has_file;
    // M-7 : un echec de lecture vaut pour CE contexte d'evaluation seulement ;
    // le rendu suivant (nouvel instantane) reessaie.
    mutable std::atomic<bool> file_bad;
    double uvscale[2], uvdelta[2], rotation;

    TexSnap(const OfObject& o, const LuxTexRecipe *r)
        : magic(kTexMagic), recipe(r), has_file(false), file_bad(false), rotation(0) {
        uvscale[0] = uvscale[1] = 1; uvdelta[0] = uvdelta[1] = 0;
        a.bind(o, r->a); b.bind(o, r->b); c.bind(o, r->c); d.bind(o, r->d); e.bind(o, r->e);
        if (r->kind == LUX_TEX_IMAGEMAP) {
            const OfAttr *f = o.get_attribute("file");
            const CoreString s = f ? f->get_string() : CoreString();
            has_file = s.get_length() > 0;
            if (has_file) file = UniqueString(s.get_data());
        }
        if (r->mapping == 2) {
            const OfAttr *sc = o.get_attribute("mapping__uvscale");
            if (sc) { uvscale[0] = sc->get_double(0); uvscale[1] = sc->get_double(1); }
            const OfAttr *de = o.get_attribute("mapping__uvdelta");
            if (de) { uvdelta[0] = de->get_double(0); uvdelta[1] = de->get_double(1); }
            const OfAttr *ro = o.get_attribute("mapping__rotation");
            if (ro) rotation = ro->get_double();
        }
    }
    // Mapping 2D LuxCore (uvmapping2d) applique aux UV de Clarisse.
    void map_uv(double& u, double& v) const {
        if (rotation != 0) {
            const double an = rotation * 3.14159265358979 / 180.0, cs = cos(an), sn = sin(an);
            const double uu = u * cs - v * sn, vv = u * sn + v * cs;
            u = uu; v = vv;
        }
        u = wrapc(u * uvscale[0] + uvdelta[0]);
        v = wrapc(v * uvscale[1] + uvdelta[1]);
    }
    V3 eval(const CtxEval& ev, CtxShader& ctx, const TextureOutput& out) const;
};

V3 TexSnap::eval(const CtxEval& ev, CtxShader& ctx, const TextureOutput& out) const
{
    const V3 one(1.0f), zero(0.0f);
    double u = wrapc(out.uvw[0]), v = wrapc(out.uvw[1]);
    const V3 p((float)wrapc(out.uvw[0]), (float)wrapc(out.uvw[1]), (float)wrapc(out.uvw[2]));
    if (recipe->mapping == 2) map_uv(u, v);

    switch (recipe->kind) {
    case LUX_TEX_NEUTRAL: return V3(0.5f);
    case LUX_TEX_PASS: return a.col(ev, ctx, V3(0.5f));
    case LUX_TEX_CONST1: return V3(a.flt(ev, ctx, 1.0f));
    case LUX_TEX_CONST3: return a.col(ev, ctx, one);
    case LUX_TEX_IMAGEMAP: {
        if (!has_file) return V3(0.5f);
        if (file_bad.load()) return V3(1.0f, 0.0f, 1.0f);
        float rgba[4] = {0.5f, 0.5f, 0.5f, 1.0f};
        unsigned int channels[4] = {0, 1, 2, 3};
        MapEvalCtx mc;
        mc.u = u - floor(u);
        mc.v = 1.0 - (v - floor(v));       // OIIO : origine en haut
        mc.channel_count = 3;
        mc.channels = channels;
        ImageIOTextureStream *stream = ImageIOTextureStream::get_texture_stream();
        if (!stream || !stream->evaluate(file, mc, 1, 1, 1, 0, rgba)) {
            file_bad = true;            // magenta pour ce rendu, sans spammer le flux
            return V3(1.0f, 0.0f, 1.0f);
        }
        const float gain = b.flt(ev, ctx, 1.0f), gamma = c.flt(ev, ctx, 1.0f);
        V3 col(rgba[0], rgba[1], rgba[2]);
        if (gamma != 1.0f && gamma > 0)
            col = V3(powf(fmaxf(col.x, 0), gamma), powf(fmaxf(col.y, 0), gamma), powf(fmaxf(col.z, 0), gamma));
        return col * gain;
    }
    case LUX_TEX_CHECKER2D:
        return ((ifloor(u) + ifloor(v)) & 1) ? b.col(ev, ctx, zero) : a.col(ev, ctx, one);
    case LUX_TEX_CHECKER3D:
        return ((ifloor(p.x) + ifloor(p.y) + ifloor(p.z)) & 1) ? b.col(ev, ctx, zero) : a.col(ev, ctx, one);
    case LUX_TEX_DOTS: {
        const double fu = u - floor(u) - 0.5, fv = v - floor(v) - 0.5;
        return (fu * fu + fv * fv < 0.0625) ? a.col(ev, ctx, one) : b.col(ev, ctx, zero);
    }
    case LUX_TEX_UV: return V3((float)(u - floor(u)), (float)(v - floor(v)), 0.0f);
    case LUX_TEX_FBM: return V3(fbm(p, iclampf(a.flt(ev, ctx, 8), 1, 29), b.flt(ev, ctx, 0.5f)));
    case LUX_TEX_WRINKLED: return V3(fabsf(fbm(p, iclampf(a.flt(ev, ctx, 8), 1, 29), b.flt(ev, ctx, 0.5f)) * 2 - 1));
    case LUX_TEX_WINDY: return V3(fbm(p * 0.1f, 3, 0.5f) * fbm(p, 6, 0.5f) * 2.0f);
    case LUX_TEX_MARBLE: {
        const float sc = sane(c.flt(ev, ctx, 1.0f), 1e4f), var = sane(d.flt(ev, ctx, 0.2f), 1e3f);
        const float t = 0.5f + 0.5f * sinf((float)wrapc(p.y * sc * 3.0f) + 8.0f * (var + 0.3f) * fbm(p * sc, 6, 0.5f));
        return lerp(V3(0.58f, 0.58f, 0.6f), V3(0.92f, 0.9f, 0.86f), t);
    }
    case LUX_TEX_BMARBLE: {
        // M-11 : pour les textures Blender, noisesize est une TAILLE.
        const float fr = inv_size(c.flt(ev, ctx, 0.25f));
        const float t = 0.5f + 0.5f * sinf((float)wrapc(p.y * fr * 3.0f) + 5.0f * fbm(p * fr, 4, 0.5f));
        return lerp(V3(0.58f, 0.58f, 0.6f), V3(0.92f, 0.9f, 0.86f), t);
    }
    case LUX_TEX_BNOISE: return V3(fbm(p * inv_size(a.flt(ev, ctx, 0.25f)), 4, 0.5f));
    case LUX_TEX_WOOD: {
        const float r = sqrtf(p.x * p.x + p.z * p.z) * 10.0f + 4.0f * fbm(p * inv_size(a.flt(ev, ctx, 0.25f)), 3, 0.5f);
        return V3(0.5f + 0.5f * sinf((float)wrapc(r)));
    }
    case LUX_TEX_BLEND: return V3(clamp01(p.x * 0.5f + 0.5f));
    case LUX_TEX_BRICK: {
        const float w = fmaxf(sane(c.flt(ev, ctx, 0.3f), 1e6f), 1e-4f), h = fmaxf(sane(d.flt(ev, ctx, 0.1f), 1e6f), 1e-4f);
        const float m = e.flt(ev, ctx, 0.01f);
        const int row = ifloor(p.y / h);
        const double x = wrapc(p.x / w + ((row & 1) ? 0.5 : 0.0));
        const float fx = (float)(x - floor(x)) * w, fy = (float)(wrapc(p.y / h) - floor(wrapc(p.y / h))) * h;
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
        const V3 x = a.col(ev, ctx, one); const int ch = iclampf(b.flt(ev, ctx, 0), 0, 2);
        return V3(ch == 0 ? x.x : (ch == 1 ? x.y : x.z));
    }
    case LUX_TEX_BAND: {
        const float t = a.flt(ev, ctx, 0.5f), o0 = b.flt(ev, ctx, 0), o1 = d.flt(ev, ctx, 1);
        const float sv = o1 != o0 ? clamp01((t - o0) / (o1 - o0)) : 0.0f;
        return lerp(c.col(ev, ctx, zero), e.col(ev, ctx, one), sv);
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

// Le module texture ne garde que sa recette : aucun etat mutable.
template <class BASE>
class LuxTextureModuleT : public BASE {
public:
    LuxTextureModuleT(const LuxTexRecipe *r) : recipe(r) {}
    const LuxTexRecipe *recipe;
    void attribute_changed(const OfAttr&) {}
};

typedef LuxTextureModuleT<ModuleTexture> LuxTextureModule;
typedef LuxTextureModuleT<ModuleTextureSpatial> LuxTextureSpatialModule;

template <class MODULE>
class LuxTextureCallbacks : public ModuleTextureCallbacks {
public:
    static OfModule *declare_module(OfObject& object, OfObjectFactory&) {
        const LuxTexRecipe *r = find_recipe(tex_recipes(), object);
        MODULE *m = new MODULE(r ? r : &kTexFallback);
        m->set_object(object);
        return m;
    }
    static bool destroy_module(OfObject&, OfObjectFactory&, OfModule *impl) {
        delete impl;
        return true;
    }
    static void *create_eval_data(const OfObject& object, const CtxEval&) {
        const MODULE *m = (const MODULE *)object.get_module();
        return new TexSnap(object, m && m->recipe ? m->recipe : &kTexFallback);
    }
    static void destroy_eval_data(const OfObject&, const CtxEval&, void *data) {
        delete (TexSnap *)data;
    }
    static bool evaluate(OfObject& object, const CtxEval& eval, CtxShader& ctx, TextureOutput& out) {
        const MODULE *m = (const MODULE *)object.get_module();
        if (t_tex_depth == 0) t_tex_budget = 0;          // evaluation de premier niveau
        V3 c(0.5f);
        // Profondeur (chaine qui boucle, si Clarisse la laissait passer) et
        // budget (graphe en losange qui explose) : au-dela, gris neutre.
        if (m && m->recipe && t_tex_depth < kMaxTexDepth && ++t_tex_budget <= kTexBudget) {
            t_tex_depth++;
            const TexSnap *s = (const TexSnap *)eval.get_eval_data();
            if (s && s->magic == kTexMagic) {
                c = s->eval(eval, ctx, out);
            } else {
                const TexSnap local(object, m->recipe);   // instantane prive a ce fil
                c = local.eval(eval, ctx, out);
            }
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
    std::map<std::string, AttrChangeCb>::const_iterator it = inherited_attr_cbs().find(object.get_class_name().get_data());
    if (it != inherited_attr_cbs().end() && it->second) it->second(object, attr, dirtiness, flags);
    MODULE *m = (MODULE *)object.get_module();
    if (m) m->attribute_changed(attr);
}

template <class MODULE, class CB>
void finish_registration(OfClass *cls, CB *cb, LuxCreateCma create_cma, const char *name)
{
    cls->set_callbacks(*cb);
    cb->init_parent_callbacks(*cls);
    cb->cb_create_cma = (ModuleObjectCallbacks::CreateCmaCallback)create_cma;
    inherited_attr_cbs()[name] = cb->cb_on_attribute_change;
    cb->cb_on_attribute_change = on_attribute_change<MODULE>;
    cb->cb_create_module = CB::declare_module;
    cb->cb_destroy_module = CB::destroy_module;
    cb->cb_create_eval_data = CB::create_eval_data;
    cb->cb_destroy_eval_data = CB::destroy_eval_data;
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
        cb->cb_evaluate = CB::evaluate;
    } else {
        typedef LuxTextureCallbacks<LuxTextureModule> CB;
        CB *cb = new CB();
        finish_registration<LuxTextureModule>(cls, cb, create_cma, recipe->cls);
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
