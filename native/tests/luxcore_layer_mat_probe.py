# -*- coding: utf-8 -*-
# Sonde (cnode -script) : attributs utiles des materiaux natifs a traduire
# (docs/luxcore-layer.md, traduction v2.4). Sortie : lignes PROBE| courtes.
import ix

def p(*a):
    ix.log_info("PROBE| " + " ".join(str(x) for x in a))

ctx = "project:/"
for cls in ("MaterialPhysicalDiffuse", "MaterialPhysicalStandard", "MaterialPhysicalDielectric",
            "MaterialPhysicalDisneyPrincipled", "MaterialPhysicalEmitter", "MaterialPhysicalShadowCatcher",
            "MaterialPhysicalReflection", "TextureConstantColor", "TextureMapFile"):
    o = ix.cmds.CreateObject("m_" + cls, cls, "Global", ctx)
    names = []
    for i in range(o.get_attribute_count()):
        a = o.get_attribute(i)
        n = str(a.get_name())
        if any(k in n for k in ("depth", "sampling", "aov", "russian", "optimiz", "sample_count", "label",
                                "normal", "shadow_", "caustic", "lpe", "_mode", "display", "projection",
                                "uv_", "mipmap", "camera", "axis", "space", "frame", "_slot", "reference")):
            continue
        if a.get_type() == ix.api.OfAttr.TYPE_DOUBLE:
            v = [round(a.get_double(j), 3) for j in range(a.get_value_count())]
            names.append("%s=%s%s" % (n, v if len(v) > 1 else v[0], "T" if a.is_texturable() else ""))
        elif a.get_type() in (ix.api.OfAttr.TYPE_FILE, ix.api.OfAttr.TYPE_STRING) and "file" in n:
            names.append(n + "(file)")
    p("==", cls)
    line = ""
    for n in names:
        if len(line) + len(n) > 60:
            p("  ", line)
            line = ""
        line += n + " "
    p("  ", line)
p("FIN")
