// lux_link.cpp -- processus, socket et memoire partagee du pont LuxCore.
// Voir lux_link.h. Seul fichier du module qui inclut <windows.h>.

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include "lux_link.h"

#include <chrono>
#include <cstdio>
#include <cstring>

// build.py ne lie pas ws2_32 : on le demande ici, sans toucher a build.py.
#pragma comment(lib, "ws2_32.lib")

// ---------------------------------------------------------------------------
// Utilitaires
// ---------------------------------------------------------------------------

static std::wstring widen(const std::string& s)
{
    if (s.empty()) return std::wstring();
    const int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0);
    std::wstring w(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), &w[0], n);
    return w;
}

static std::string narrow(const std::wstring& w)
{
    if (w.empty()) return std::string();
    const int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(), nullptr, 0, nullptr, nullptr);
    std::string s(n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(), &s[0], n, nullptr, nullptr);
    return s;
}

static std::string last_error_text(const char *what)
{
    const DWORD code = GetLastError();
    char buf[512];
    char msg[400] = "";
    FormatMessageA(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, code, 0,
                   msg, sizeof(msg), nullptr);
    for (char *p = msg; *p; ++p) if (*p == '\r' || *p == '\n') *p = ' ';
    snprintf(buf, sizeof(buf), "%s : erreur %lu %s", what, (unsigned long)code, msg);
    return buf;
}

static bool winsock_ready()
{
    static bool ok = [] {
        WSADATA data;
        return WSAStartup(MAKEWORD(2, 2), &data) == 0;
    }();
    return ok;
}

static void put_u32(std::vector<char>& out, uint32_t v)
{
    for (int i = 0; i < 4; ++i) out.push_back((char)((v >> (8 * i)) & 0xFF));
}

static uint32_t get_u32(const char *p)
{
    const unsigned char *u = (const unsigned char *)p;
    return (uint32_t)u[0] | ((uint32_t)u[1] << 8) | ((uint32_t)u[2] << 16) | ((uint32_t)u[3] << 24);
}

// ---------------------------------------------------------------------------
// JSON minimal
// ---------------------------------------------------------------------------

std::string json_escape(const std::string& s)
{
    std::string o;
    o.reserve(s.size() + 2);
    o += '"';
    for (unsigned char c : s) {
        switch (c) {
        case '"': o += "\\\""; break;
        case '\\': o += "\\\\"; break;
        case '\n': o += "\\n"; break;
        case '\r': o += "\\r"; break;
        case '\t': o += "\\t"; break;
        default:
            if (c < 0x20) { char b[8]; snprintf(b, sizeof(b), "\\u%04x", c); o += b; }
            else o += (char)c;
        }
    }
    o += '"';
    return o;
}

std::string json_number(double v)
{
    if (v != v || v > 1e300 || v < -1e300) return "0";   // NaN / infini : pas du JSON
    char b[40];
    snprintf(b, sizeof(b), "%.17g", v);
    return b;
}

static void skip_ws(const std::string& j, size_t& i)
{
    while (i < j.size() && (j[i] == ' ' || j[i] == '\t' || j[i] == '\n' || j[i] == '\r')) ++i;
}

static bool parse_string(const std::string& j, size_t& i, std::string& out)
{
    if (i >= j.size() || j[i] != '"') return false;
    ++i;
    out.clear();
    while (i < j.size()) {
        const char c = j[i++];
        if (c == '"') return true;
        if (c != '\\') { out += c; continue; }
        if (i >= j.size()) return false;
        const char e = j[i++];
        switch (e) {
        case 'n': out += '\n'; break;
        case 't': out += '\t'; break;
        case 'r': out += '\r'; break;
        case 'b': out += '\b'; break;
        case 'f': out += '\f'; break;
        case 'u': {
            if (i + 4 > j.size()) return false;
            unsigned cp = (unsigned)strtoul(j.substr(i, 4).c_str(), nullptr, 16);
            i += 4;
            // Revue L-22 : paire de substitution UTF-16 -> un seul point de code
            if (cp >= 0xD800 && cp <= 0xDBFF && i + 6 <= j.size() && j[i] == '\\' && j[i + 1] == 'u') {
                const unsigned lo = (unsigned)strtoul(j.substr(i + 2, 4).c_str(), nullptr, 16);
                if (lo >= 0xDC00 && lo <= 0xDFFF) {
                    cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                    i += 6;
                }
            }
            if (cp >= 0x10000) {
                out += (char)(0xF0 | (cp >> 18)); out += (char)(0x80 | ((cp >> 12) & 0x3F));
                out += (char)(0x80 | ((cp >> 6) & 0x3F)); out += (char)(0x80 | (cp & 0x3F));
                break;
            }
            if (cp < 0x80) out += (char)cp;
            else if (cp < 0x800) { out += (char)(0xC0 | (cp >> 6)); out += (char)(0x80 | (cp & 0x3F)); }
            else { out += (char)(0xE0 | (cp >> 12)); out += (char)(0x80 | ((cp >> 6) & 0x3F)); out += (char)(0x80 | (cp & 0x3F)); }
            break;
        }
        default: out += e;
        }
    }
    return false;
}

static bool skip_value(const std::string& j, size_t& i)
{
    skip_ws(j, i);
    if (i >= j.size()) return false;
    const char c = j[i];
    if (c == '"') { std::string s; return parse_string(j, i, s); }
    if (c == '{' || c == '[') {
        int depth = 0;
        while (i < j.size()) {
            const char d = j[i];
            if (d == '"') { std::string s; if (!parse_string(j, i, s)) return false; continue; }
            if (d == '{' || d == '[') ++depth;
            else if (d == '}' || d == ']') { --depth; if (depth == 0) { ++i; return true; } }
            ++i;
        }
        return false;
    }
    while (i < j.size() && j[i] != ',' && j[i] != '}' && j[i] != ']') ++i;
    return true;
}

std::string json_get(const std::string& j, const std::string& key, bool *found)
{
    if (found) *found = false;
    size_t i = 0;
    skip_ws(j, i);
    if (i >= j.size() || j[i] != '{') return std::string();
    ++i;
    for (;;) {
        skip_ws(j, i);
        if (i >= j.size() || j[i] == '}') return std::string();
        std::string k;
        if (!parse_string(j, i, k)) return std::string();
        skip_ws(j, i);
        if (i >= j.size() || j[i] != ':') return std::string();
        ++i;
        skip_ws(j, i);
        const size_t start = i;
        if (k == key) {
            if (found) *found = true;
            if (i < j.size() && j[i] == '"') { std::string s; parse_string(j, i, s); return s; }
            if (!skip_value(j, i)) return std::string();
            std::string raw = j.substr(start, i - start);
            while (!raw.empty() && (raw.back() == ' ' || raw.back() == '\n' || raw.back() == '\r')) raw.pop_back();
            return raw;
        }
        if (!skip_value(j, i)) return std::string();
        skip_ws(j, i);
        if (i < j.size() && j[i] == ',') ++i;
    }
}

// ---------------------------------------------------------------------------
// LuxLink
// ---------------------------------------------------------------------------

LuxLink::LuxLink() {}

LuxLink::~LuxLink()
{
    stop_server();
    close_shm();
}

std::string LuxLink::module_path()
{
    HMODULE self = nullptr;
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                       (LPCWSTR)&LuxLink::module_path, &self);
    wchar_t buf[MAX_PATH * 2];
    const DWORD n = GetModuleFileNameW(self, buf, (DWORD)(sizeof(buf) / sizeof(buf[0])));
    return narrow(std::wstring(buf, n));
}

// --- memoire partagee ------------------------------------------------------

// Disposition du §3 du contrat.
namespace shm {
    const size_t HEADER = 64;
    const size_t OFF_MAGIC = 0, OFF_W = 8, OFF_H = 12, OFF_CH = 16, OFF_FRONT = 20,
                 OFF_FRAME = 24, OFF_SPP = 32, OFF_FLAGS = 36, OFF_NAOV = 40;
    // Table des AOV (contrat v2.7, disposition gravee par la session serveur) :
    // a l'offset 64, n_aov entrees de 48 octets {char nom[32]; uint32 canaux;
    // uint32 reserve; uint64 offset}. Les tampons beauty commencent a
    // arrondi_64(64 + 48 n_aov), 64 sans AOV.
    const size_t AOV_ENTRY = 48;
    const unsigned MAX_AOV = 64;
    inline size_t data0(unsigned n_aov) { return n_aov == 0 ? HEADER : (HEADER + AOV_ENTRY * n_aov + 63) / 64 * 64; }
}

size_t LuxLink::shm_required(int width, int height, unsigned n_aov, unsigned aov_channels)
{
    const size_t px = (size_t)(width > 0 ? width : 0) * (size_t)(height > 0 ? height : 0);
    return shm::data0(n_aov) + 2 * px * 16 + px * aov_channels * 4;
}

void LuxLink::close_shm()
{
    std::lock_guard<std::mutex> lock(m_shm_mutex);
    close_shm_locked();
}

void LuxLink::close_shm_locked()
{
    if (m_view) UnmapViewOfFile(m_view);
    if (m_mapping) CloseHandle((HANDLE)m_mapping);
    m_view = nullptr;
    m_mapping = nullptr;
    m_shm_size = 0;
    m_shm_w = m_shm_h = 0;
}

bool LuxLink::create_shm(int width, int height, std::string& error, size_t bytes)
{
    if (width <= 0 || height <= 0) { error = "taille d'image nulle"; return false; }
    std::lock_guard<std::mutex> lock(m_shm_mutex);
    close_shm_locked();
    const size_t plane = (size_t)width * height * 4 * sizeof(float);
    const size_t size = bytes > shm::HEADER + 2 * plane ? bytes : shm::HEADER + 2 * plane;
    char name[96];
    snprintf(name, sizeof(name), "ClarisseLux_%lu_%u_%llu", (unsigned long)GetCurrentProcessId(),
             ++m_shm_counter, (unsigned long long)GetTickCount64());
    // Le contrat nomme le mapping Local\<shm> ; Python l'ouvre par
    // mmap.mmap(-1, taille, tagname=<shm>), qui tombe dans le meme espace de
    // noms de session.
    const std::wstring wname = widen(std::string("Local\\") + name);
    HANDLE h = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE,
                                  (DWORD)((unsigned long long)size >> 32), (DWORD)(size & 0xFFFFFFFFu),
                                  wname.c_str());
    if (!h) { error = last_error_text("CreateFileMapping"); return false; }
    void *view = MapViewOfFile(h, FILE_MAP_ALL_ACCESS, 0, 0, size);
    if (!view) { error = last_error_text("MapViewOfFile"); CloseHandle(h); return false; }
    m_mapping = h;
    m_view = (unsigned char *)view;
    m_shm_size = size;
    m_shm_name = name;
    m_shm_w = width;
    m_shm_h = height;
    memset(m_view, 0, shm::HEADER);
    memcpy(m_view + shm::OFF_MAGIC, "LUXSHM01", 8);
    const uint32_t w = (uint32_t)width, hh = (uint32_t)height, ch = 4;
    memcpy(m_view + shm::OFF_W, &w, 4);
    memcpy(m_view + shm::OFF_H, &hh, 4);
    memcpy(m_view + shm::OFF_CH, &ch, 4);
    return true;
}

unsigned long long LuxLink::peek_frame() const
{
    std::lock_guard<std::mutex> lock(m_shm_mutex);
    if (!m_view) return 0;
    MemoryBarrier();
    return *(volatile unsigned long long *)(m_view + shm::OFF_FRAME);
}

bool LuxLink::read_image(std::vector<float>& planar, int dw, int dh, bool flip,
                         unsigned long long& frame, unsigned& spp, unsigned& flags) const
{
    frame = 0; spp = 0; flags = 0;
    const size_t n = (size_t)dw * dh;
    planar.assign(n * 4, 0.0f);
    std::lock_guard<std::mutex> lock(m_shm_mutex);
    if (!m_view || dw <= 0 || dh <= 0) return false;
    const int sw = m_shm_w, sh = m_shm_h;
    const size_t splane = (size_t)sw * sh * 4;
    // Protocole du §3 : lire frame, front, copier, relire frame ; recopier si
    // le serveur a publie pendant la copie. Pas de verrou.
    for (int attempt = 0; attempt < 4; ++attempt) {
        MemoryBarrier();
        const unsigned long long f1 = *(volatile unsigned long long *)(m_view + shm::OFF_FRAME);
        if (f1 == 0) return false;
        MemoryBarrier();
        const uint32_t front = *(volatile uint32_t *)(m_view + shm::OFF_FRONT) & 1u;
        spp = *(volatile uint32_t *)(m_view + shm::OFF_SPP);
        flags = *(volatile uint32_t *)(m_view + shm::OFF_FLAGS);
        // Avec des AOV, les tampons beauty sont decales par la table (v2.7) :
        // le serveur ecrit n_aov dans l'en-tete, on ne suppose rien.
        uint32_t n_aov = *(volatile uint32_t *)(m_view + shm::OFF_NAOV);
        if (n_aov > shm::MAX_AOV) n_aov = 0;
        const size_t base = shm::data0(n_aov);
        if (base + 2 * splane * sizeof(float) > m_shm_size) return false;   // jamais hors du mapping
        const float *src = (const float *)(m_view + base + front * splane * sizeof(float));
        for (int y = 0; y < dh; ++y) {
            int sy = (int)(((long long)y * sh) / dh);
            if (flip) sy = sh - 1 - sy;
            const float *row = src + (size_t)sy * sw * 4;
            for (int x = 0; x < dw; ++x) {
                const int sx = (sw == dw) ? x : (int)(((long long)x * sw) / dw);
                const float *p = row + (size_t)sx * 4;
                const size_t d = (size_t)y * dw + x;
                // NaN et infinis -> 0 : une valeur non finie venue du serveur ne
                // doit pas empoisonner la composition de Clarisse.
                for (int c = 0; c < 4; ++c) {
                    const float v = p[c];
                    planar[c * n + d] = (v == v && v < 3.0e38f && v > -3.0e38f) ? v : 0.0f;
                }
            }
        }
        MemoryBarrier();
        const unsigned long long f2 = *(volatile unsigned long long *)(m_view + shm::OFF_FRAME);
        frame = f1;
        if (f2 == f1) return true;
    }
    return true;   // serveur tres rapide : on garde la derniere copie
}

std::vector<std::string> LuxLink::aov_labels() const
{
    std::vector<std::string> out;
    std::lock_guard<std::mutex> lock(m_shm_mutex);
    if (!m_view) return out;
    MemoryBarrier();
    const uint32_t n = *(volatile uint32_t *)(m_view + shm::OFF_NAOV);
    if (n > shm::MAX_AOV || shm::HEADER + n * shm::AOV_ENTRY > m_shm_size) return out;
    for (uint32_t i = 0; i < n; ++i) {
        const char *e = (const char *)(m_view + shm::HEADER + i * shm::AOV_ENTRY);
        out.push_back(std::string(e, strnlen(e, 32)));
    }
    return out;
}

bool LuxLink::read_aov(const std::string& label, int dw, int dh, std::vector<float>& planar,
                       unsigned& channels) const
{
    channels = 0;
    planar.clear();
    std::lock_guard<std::mutex> lock(m_shm_mutex);
    if (!m_view || dw <= 0 || dh <= 0) return false;
    MemoryBarrier();
    const uint32_t n = *(volatile uint32_t *)(m_view + shm::OFF_NAOV);
    if (n == 0 || n > shm::MAX_AOV || shm::data0(n) > m_shm_size) return false;
    const int sw = m_shm_w, sh = m_shm_h;
    const size_t spx = (size_t)sw * sh;
    for (uint32_t i = 0; i < n; ++i) {
        const unsigned char *e = m_view + shm::HEADER + i * shm::AOV_ENTRY;
        if (std::string((const char *)e, strnlen((const char *)e, 32)) != label) continue;
        uint32_t ch;
        uint64_t off;
        memcpy(&ch, e + 32, 4);
        memcpy(&off, e + 40, 8);
        // Donnees venues d'un autre processus : bornes verifiees avant toute
        // lecture (nombre de canaux, debut apres les beauty, fin dans le mapping).
        if (ch == 0 || ch > 4) return false;
        if (off < shm::data0(n) + 2 * spx * 16 || off > m_shm_size || spx * ch * 4 > m_shm_size - off) return false;
        const float *src = (const float *)(m_view + off);
        const size_t dpx = (size_t)dw * dh;
        planar.assign(dpx * ch, 0.0f);
        for (int y = 0; y < dh; ++y) {
            const int sy = (int)(((long long)y * sh) / dh);   // ligne 0 = haut, comme le beauty
            const float *row = src + (size_t)sy * sw * ch;
            for (int x = 0; x < dw; ++x) {
                const int sx = (sw == dw) ? x : (int)(((long long)x * sw) / dw);
                const float *p = row + (size_t)sx * ch;
                const size_t d = (size_t)y * dw + x;
                for (unsigned c = 0; c < ch; ++c) {
                    const float v = p[c];
                    planar[c * dpx + d] = (v == v && v < 3.0e38f && v > -3.0e38f) ? v : 0.0f;
                }
            }
        }
        channels = ch;
        return true;
    }
    return false;
}

// --- serveur ---------------------------------------------------------------

static int pick_free_port()
{
    if (!winsock_ready()) return 0;
    SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (s == INVALID_SOCKET) return 0;
    sockaddr_in a = {};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    a.sin_port = 0;
    int port = 0;
    if (bind(s, (sockaddr *)&a, sizeof(a)) == 0) {
        int len = sizeof(a);
        if (getsockname(s, (sockaddr *)&a, &len) == 0) port = ntohs(a.sin_port);
    }
    closesocket(s);
    return port;
}

// Un Job Object par processus Clarisse, jamais ferme explicitement :
// KILL_ON_JOB_CLOSE tue tous les serveurs quand son dernier handle se ferme,
// c'est-a-dire quand clarisse.exe (ou cnode.exe) se termine, de quelque facon
// que ce soit -- fermeture, plantage, taskkill. Aucun serveur orphelin.
static HANDLE server_job()
{
    static HANDLE job = [] {
        HANDLE j = CreateJobObjectW(nullptr, nullptr);
        if (!j) return (HANDLE)nullptr;
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION info = {};
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if (!SetInformationJobObject(j, JobObjectExtendedLimitInformation, &info, sizeof(info))) {
            CloseHandle(j);
            return (HANDLE)nullptr;
        }
        return j;
    }();
    return job;
}

// Environnement du serveur : celui de Clarisse, MOINS toutes les variables
// PYTHON* -- Clarisse y pose son Python 3.7 embarque (PYTHONHOME,
// PYTHONPATH), qui empecheraient le Python 3.13 du serveur de demarrer.
static std::wstring server_environment()
{
    std::wstring block;
    wchar_t *env = GetEnvironmentStringsW();
    if (env) {
        for (const wchar_t *p = env; *p; p += wcslen(p) + 1) {
            if (_wcsnicmp(p, L"PYTHON", 6) == 0) continue;
            block.append(p);
            block.push_back(L'\0');
        }
        FreeEnvironmentStringsW(env);
    }
    block.append(L"PYTHONUNBUFFERED=1"); block.push_back(L'\0');
    block.append(L"PYTHONIOENCODING=utf-8"); block.push_back(L'\0');
    block.push_back(L'\0');
    return block;
}

bool LuxLink::start_server(const std::string& python, const std::string& script,
                           const std::string& log_path, std::string& error)
{
    stop_server();
    if (!winsock_ready()) { error = "WSAStartup a echoue"; return false; }
    if (m_shm_name.empty()) { error = "memoire partagee absente"; return false; }
    if (GetFileAttributesW(widen(python).c_str()) == INVALID_FILE_ATTRIBUTES) {
        error = "interpreteur introuvable : " + python;
        return false;
    }
    if (GetFileAttributesW(widen(script).c_str()) == INVALID_FILE_ATTRIBUTES) {
        error = "script serveur introuvable : " + script;
        return false;
    }
    m_port = pick_free_port();
    if (m_port <= 0) { error = "aucun port TCP libre"; return false; }

    // Sorties du serveur dans un fichier : seul temoin si Python meurt avant
    // d'avoir pu parler sur la socket.
    // Revue L-13 : en AJOUT (plusieurs layers et les relances gardent leur
    // trace) ; remis a zero au-dela de 20 Mo. L-14 : handle NON heritable par
    // defaut, heritable seulement le temps du CreateProcess ci-dessous.
    HANDLE logf = CreateFileW(widen(log_path).c_str(), FILE_APPEND_DATA | SYNCHRONIZE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                              nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (logf == INVALID_HANDLE_VALUE) logf = nullptr;
    if (logf) {
        LARGE_INTEGER sz;
        if (GetFileSizeEx(logf, &sz) && sz.QuadPart > (20ll << 20)) {
            CloseHandle(logf);
            logf = CreateFileW(widen(log_path).c_str(), FILE_APPEND_DATA | SYNCHRONIZE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                               nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
            if (logf == INVALID_HANDLE_VALUE) logf = nullptr;
        }
    }
    if (logf) {
        char line[160];
        SYSTEMTIME st;
        GetLocalTime(&st);
        const int n = snprintf(line, sizeof(line), "\r\n===== %04d-%02d-%02d %02d:%02d:%02d serveur lance par le pid %lu, shm %s =====\r\n",
                               st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond,
                               (unsigned long)GetCurrentProcessId(), m_shm_name.c_str());
        DWORD written = 0;
        if (n > 0) WriteFile(logf, line, (DWORD)n, &written, nullptr);
        SetHandleInformation(logf, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
    }

    char args[64];
    // --parent-pid : le serveur s'arrete seul si Clarisse disparait (en plus
    // du Job Object). Option ajoutee par la session serveur.
    snprintf(args, sizeof(args), " --port %d --parent-pid %lu --shm ", m_port, (unsigned long)GetCurrentProcessId());
    std::wstring cmd = L"\"" + widen(python) + L"\" \"" + widen(script) + L"\"" + widen(args) + widen(m_shm_name);
    std::wstring env = server_environment();

    // N'heriter QUE du fichier de journal, pas de tous les handles
    // heritables de clarisse.exe.
    STARTUPINFOEXW si = {};
    si.StartupInfo.cb = sizeof(si);
    SIZE_T attr_size = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &attr_size);
    std::vector<char> attr_buf(attr_size);
    LPPROC_THREAD_ATTRIBUTE_LIST attrs = (LPPROC_THREAD_ATTRIBUTE_LIST)attr_buf.data();
    bool have_attrs = false;
    if (logf && InitializeProcThreadAttributeList(attrs, 1, 0, &attr_size)) {
        have_attrs = UpdateProcThreadAttribute(attrs, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                               &logf, sizeof(HANDLE), nullptr, nullptr) != 0;
        if (have_attrs) si.lpAttributeList = attrs;
    }
    if (logf) {
        si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
        si.StartupInfo.hStdOutput = logf;
        si.StartupInfo.hStdError = logf;
        si.StartupInfo.hStdInput = nullptr;
    }
    PROCESS_INFORMATION pi = {};
    std::vector<wchar_t> cmdline(cmd.begin(), cmd.end());
    cmdline.push_back(L'\0');
    // Suspendu, le temps de le mettre dans le Job Object : il ne peut rien
    // lancer lui-meme avant d'y etre.
    const DWORD flags = CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED
                      | (have_attrs ? EXTENDED_STARTUPINFO_PRESENT : 0);
    const BOOL ok = CreateProcessW(nullptr, cmdline.data(), nullptr, nullptr,
                                   logf ? TRUE : FALSE, flags,   // L-14 : sans liste, repli : heritage classique
                                   (LPVOID)env.c_str(), nullptr, &si.StartupInfo, &pi);
    if (have_attrs) DeleteProcThreadAttributeList(attrs);
    if (logf) SetHandleInformation(logf, HANDLE_FLAG_INHERIT, 0);   // L-14
    if (!ok) {
        error = last_error_text("CreateProcess");
        if (logf) CloseHandle(logf);
        return false;
    }
    if (HANDLE job = server_job()) {
        if (!AssignProcessToJobObject(job, pi.hProcess)) {
            push_message(last_error_text("AssignProcessToJobObject (le serveur survivrait a un plantage de Clarisse)"));
        }
    } else {
        push_message("Job Object indisponible : le serveur survivrait a un plantage de Clarisse");
    }
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    m_pid = pi.dwProcessId;
    m_log_file = logf;
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_process = pi.hProcess;
        m_started = true;
        m_status = LuxStatus();
        m_status.process_alive = true;
        m_outbox.clear();
    }
    m_quit = false;
    m_thread = std::thread(&LuxLink::io_loop, this);
    return true;
}

void LuxLink::stop_server()
{
    HANDLE proc;
    bool connected;
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        proc = (HANDLE)m_process;
        connected = m_status.connected;
    }
    if (proc && connected) {
        send("{\"op\":\"quit\"}");
        // Un Start() LuxCore en cours ne s'interrompt pas (~0,7 s mesure par
        // la session serveur) : 3 s de grace.
        WaitForSingleObject(proc, 3000);
    }
    // Revue L-3 : le fil d'entrees-sorties peut etre bloque dans un ::send
    // (serveur fige, gros maillage en file). On tue le serveur AVANT de le
    // joindre : la socket se ferme, send echoue, le fil sort. Par handle,
    // jamais par nom : c'est NOTRE processus.
    if (proc && WaitForSingleObject(proc, 0) == WAIT_TIMEOUT) {
        TerminateProcess(proc, 1);
        WaitForSingleObject(proc, 2000);
    }
    m_quit = true;
    m_cv.notify_all();
    if (m_thread.joinable()) m_thread.join();
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        if (m_process) CloseHandle((HANDLE)m_process);
        m_process = nullptr;
        m_started = false;
        m_status.process_alive = false;
        m_status.connected = false;
    }
    if (m_log_file) { CloseHandle((HANDLE)m_log_file); m_log_file = nullptr; }
    m_pid = 0;
}

void LuxLink::send(const std::string& header, std::vector<char> payload)
{
    // En-tete et charge en deux morceaux de la file, envoyes l'un apres
    // l'autre : la charge (des dizaines de Mo pour un gros maillage) est
    // DEPLACEE jusqu'a la socket, jamais recopiee.
    if (payload.size() > 0xFFFFFFFFull || header.size() > 0xFFFFFFFFull) {
        // Revue L-9 : la longueur du contrat est un uint32.
        push_message("message refuse : charge de " + std::to_string((unsigned long long)payload.size())
                     + " octets, au-dela de 4 Gio (limite du protocole) -- objet trop gros, a decouper");
        return;
    }
    std::vector<char> head;
    head.reserve(8 + header.size());
    put_u32(head, (uint32_t)header.size());
    put_u32(head, (uint32_t)payload.size());
    head.insert(head.end(), header.begin(), header.end());
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_outbox.push_back(std::move(head));
        if (!payload.empty()) m_outbox.push_back(std::move(payload));
    }
    m_cv.notify_all();
}

LuxStatus LuxLink::status() const
{
    std::lock_guard<std::mutex> lock(m_mutex);
    LuxStatus s = m_status;
    if (m_process) s.process_alive = WaitForSingleObject((HANDLE)m_process, 0) == WAIT_TIMEOUT;
    return s;
}

std::vector<std::string> LuxLink::drain_messages()
{
    std::lock_guard<std::mutex> lock(m_mutex);
    std::vector<std::string> out;
    out.swap(m_messages);
    return out;
}

void LuxLink::push_message(const std::string& line)
{
    std::lock_guard<std::mutex> lock(m_mutex);
    if (m_messages.size() < 1000) m_messages.push_back(line);
}

void LuxLink::handle_incoming(const std::string& h)
{
    const std::string op = json_get(h, "op");
    if (op == "hello_ok") {
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            m_status.hello_ok = true;
            m_status.luxcore_version = json_get(h, "luxcore");
            m_status.devices = json_get(h, "devices");
        }
        push_message("serveur pret : luxcore " + json_get(h, "luxcore") + ", devices " + json_get(h, "devices"));
    } else if (op == "status") {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_status.state = json_get(h, "state");
        m_status.spp = strtoull(json_get(h, "spp").c_str(), nullptr, 10);
        m_status.samples_per_sec = atof(json_get(h, "samples_per_sec").c_str());
        m_status.elapsed = atof(json_get(h, "elapsed").c_str());
        m_status.frame = strtoull(json_get(h, "frame").c_str(), nullptr, 10);
        ++m_status.status_count;
        if (m_status.state == "done") ++m_status.done_count;
    } else if (op == "log") {
        push_message("serveur [" + json_get(h, "level") + "] " + json_get(h, "msg"));
    } else if (op == "error") {
        bool has_failed = false;
        std::string bad = json_get(h, "failed_op", &has_failed);
        const std::string text = json_get(h, "msg") + " (op " + (has_failed ? bad : std::string("?")) + ")";
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            m_status.last_error = text;
            m_status.last_failed_op = has_failed ? bad : std::string();
            ++m_status.error_count;
        }
        push_message("serveur ERREUR : " + text);
    } else {
        push_message("message inconnu du serveur : " + h.substr(0, 200));
    }
}

void LuxLink::io_loop()
{
    SOCKET s = INVALID_SOCKET;
    const auto start = std::chrono::steady_clock::now();
    std::string inbuf;
    std::string failure;
    while (!m_quit) {
        if (s == INVALID_SOCKET) {
            DWORD code = 0;
            if (m_process && WaitForSingleObject((HANDLE)m_process, 0) != WAIT_TIMEOUT) {
                GetExitCodeProcess((HANDLE)m_process, &code);
                char b[160];
                snprintf(b, sizeof(b), "le serveur s'est termine (code %lu) avant d'accepter la connexion", (unsigned long)code);
                failure = b;
                break;
            }
            if (std::chrono::steady_clock::now() - start > std::chrono::seconds(90)) {
                failure = "le serveur n'a pas ouvert son port en 90 s";
                break;
            }
            SOCKET c = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
            sockaddr_in a = {};
            a.sin_family = AF_INET;
            a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
            a.sin_port = htons((u_short)m_port);
            if (c != INVALID_SOCKET && connect(c, (sockaddr *)&a, sizeof(a)) == 0) {
                BOOL nodelay = TRUE;
                setsockopt(c, IPPROTO_TCP, TCP_NODELAY, (const char *)&nodelay, sizeof(nodelay));
                s = c;
                {
                    std::lock_guard<std::mutex> lock(m_mutex);
                    m_status.connected = true;
                }
                char b[96];
                snprintf(b, sizeof(b), "connecte au serveur sur 127.0.0.1:%d", m_port);
                push_message(b);
                continue;
            }
            if (c != INVALID_SOCKET) closesocket(c);
            std::unique_lock<std::mutex> lock(m_mutex);
            m_cv.wait_for(lock, std::chrono::milliseconds(100), [&] { return m_quit.load(); });
            continue;
        }

        // Envoyer ce qui attend.
        std::deque<std::vector<char>> out;
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            out.swap(m_outbox);
        }
        bool broken = false;
        for (const std::vector<char>& f : out) {
            size_t sent = 0;
            while (sent < f.size()) {
                const int chunk = (int)std::min<size_t>(f.size() - sent, 1 << 20);
                const int r = ::send(s, f.data() + sent, chunk, 0);
                if (r <= 0) { broken = true; break; }
                sent += (size_t)r;
            }
            if (broken) break;
        }
        if (broken) { failure = "envoi impossible : connexion rompue"; break; }

        // Lire ce qui arrive (10 ms au plus, pour revenir vite a la file).
        fd_set rd;
        FD_ZERO(&rd);
        FD_SET(s, &rd);
        timeval tv = { 0, 10000 };
        const int ready = select(0, &rd, nullptr, nullptr, &tv);
        if (ready > 0) {
            char buf[65536];
            const int r = recv(s, buf, sizeof(buf), 0);
            if (r <= 0) { failure = "le serveur a ferme la connexion"; break; }
            inbuf.append(buf, (size_t)r);
            bool bad_frame = false;
            while (inbuf.size() >= 8) {
                const uint32_t hl = get_u32(inbuf.data()), pl = get_u32(inbuf.data() + 4);
                // Le serveur n'envoie que de petits en-tetes JSON sans charge :
                // une taille aberrante = flux corrompu, on coupe (et le layer
                // relance) plutot que d'accumuler sans fin.
                if (hl > (16u << 20) || pl > (16u << 20)) { bad_frame = true; break; }
                if (inbuf.size() < 8ull + hl + pl) break;
                handle_incoming(inbuf.substr(8, hl));
                inbuf.erase(0, 8ull + hl + pl);
            }
            if (bad_frame) { failure = "trame invalide recue du serveur (flux corrompu)"; break; }
        } else if (ready < 0) {
            failure = "select a echoue";
            break;
        }
    }
    if (s != INVALID_SOCKET) {
        // Laisser partir ce qui reste (le `quit` de stop_server).
        std::deque<std::vector<char>> out;
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            out.swap(m_outbox);
        }
        for (const std::vector<char>& f : out) ::send(s, f.data(), (int)f.size(), 0);
        shutdown(s, SD_SEND);
        closesocket(s);
    }
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_status.connected = false;
        if (!failure.empty()) m_status.failure = failure;
    }
    if (!failure.empty() && !m_quit) push_message("lien coupe : " + failure);
}
