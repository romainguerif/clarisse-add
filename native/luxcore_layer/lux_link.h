// lux_link.h -- le cote systeme du pont Clarisse -> LuxCore.
//
// Aucun en-tete de Clarisse ici, et aucun <windows.h> dans cet en-tete : ses
// macros (min, max, ERROR...) se battent avec ceux de Clarisse. Tout ce qui
// touche a Windows (processus, socket, memoire partagee) vit dans
// lux_link.cpp ; luxcore_layer.cpp ne voit que cette interface.
//
// Contrat : docs/contrat-pont-luxcore.md v1, §1 (processus), §2 (messages
// encadres), §3 (memoire partagee).

#ifndef LUX_LINK_H
#define LUX_LINK_H

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

// Etat lu dans les messages du serveur (`hello_ok`, `status`, `log`, `error`).
struct LuxStatus {
    bool process_alive = false;
    bool connected = false;
    bool hello_ok = false;
    std::string state;            // idle / rendering / caustics / done
    unsigned long long spp = 0;
    double samples_per_sec = 0.0;
    double elapsed = 0.0;
    unsigned long long frame = 0;
    unsigned long long status_count = 0;   // nombre de messages status recus
    unsigned long long done_count = 0;     // nombre de status state=done recus (verrou : un done
                                           // ne se perd pas si un autre status le suit vite)
    std::string luxcore_version;
    std::string devices;          // tel que recu (JSON brut)
    std::string last_error;
    std::string last_failed_op;   // `failed_op` de la derniere error
    unsigned long long error_count = 0;   // nombre d'`error` recues (wait_final : L-6)
    std::string failure;          // pourquoi le lien est tombe, si c'est le cas
};

class LuxLink {
public:
    LuxLink();
    ~LuxLink();

    // --- memoire partagee (§3). Creee par le client, nom neuf a chaque fois.
    // `bytes` : taille totale ; 0 = juste l'en-tete et les deux tampons beauty
    // (v1). Avec des AOV (contrat v2.7), c'est le CLIENT qui dimensionne :
    // voir shm_required.
    bool create_shm(int width, int height, std::string& error, size_t bytes = 0);
    const std::string& shm_name() const { return m_shm_name; }
    int shm_width() const { return m_shm_w; }
    int shm_height() const { return m_shm_h; }
    size_t shm_size() const { return m_shm_size; }
    // Taille exigee par le serveur (lux_server.py layout/shm_size) pour
    // n_aov sorties totalisant aov_channels canaux float32 : en-tete 64, table
    // de 48 octets par AOV arrondie a 64, deux tampons RGBA, puis les AOV en
    // simple tampon.
    static size_t shm_required(int width, int height, unsigned n_aov, unsigned aov_channels);
    // Un AOV publie : copie du plan `label` (table v2.7) reechantillonne a
    // dw x dh, en plans separes (channels plans de dw*dh). Rend faux si
    // l'AOV n'est pas dans la table ou si la table est incoherente.
    bool read_aov(const std::string& label, int dw, int dh, std::vector<float>& planar,
                  unsigned& channels) const;
    // Libelles de la table d'AOV actuellement publiee (diagnostic).
    std::vector<std::string> aov_labels() const;
    // Numero de la derniere image publiee (0 : aucune).
    unsigned long long peek_frame() const;
    // Copie la derniere image publiee, reechantillonnee au plus proche a
    // dw x dh, en plans separes R, G, B, A (format de
    // ImageMap::fill_from_buffer_rgba). Ligne 0 du tampon = ligne 0 de la
    // memoire partagee = haut de l'image ; `flip` retourne verticalement.
    // Rend faux si aucune image n'a encore ete publiee.
    bool read_image(std::vector<float>& planar, int dw, int dh, bool flip,
                    unsigned long long& frame, unsigned& spp, unsigned& flags) const;

    // --- serveur (§1). Choisit un port libre, lance
    //     "<python>" "<script>" --port <p> --shm <nom>
    // et ouvre le fil d'entrees-sorties, qui se connecte des que le serveur
    // ecoute. Les messages envoyes avant la connexion attendent dans la file.
    bool start_server(const std::string& python, const std::string& script,
                      const std::string& log_path, std::string& error);
    // `quit`, une seconde de grace, puis TerminateProcess sur NOTRE handle.
    void stop_server();
    // Revue L-2 : le handle n'est lu, ecrit et ferme que sous m_mutex ; les
    // autres fils ne voient que ce drapeau.
    bool server_started() const { return m_started.load(); }
    int port() const { return m_port; }
    unsigned long process_id() const { return m_pid; }

    // --- messages (§2). `header` est un objet JSON complet, avec "op".
    void send(const std::string& header, std::vector<char> payload = std::vector<char>());

    LuxStatus status() const;
    // Vrai si le serveur a ete lance et que son processus est mort ou que le
    // lien TCP est tombe (il faut le relancer).
    bool broken() const {
        if (!server_started()) return false;
        const LuxStatus s = status();
        return !s.process_alive || !s.failure.empty();
    }
    // Lignes a journaliser cote Clarisse (log/error du serveur, incidents du lien).
    std::vector<std::string> drain_messages();

    // Chemin de la DLL qui contient ce code (UTF-8).
    static std::string module_path();

private:
    void io_loop();
    void push_message(const std::string& line);
    void handle_incoming(const std::string& header);
    void close_shm();

    // memoire partagee. Revue L-1 : la vue est demappee par le fil d'evaluation
    // (changement de resolution) pendant que le minuteur (fil principal) la
    // lit : toute lecture et tout (de)mappage passent sous m_shm_mutex.
    mutable std::mutex m_shm_mutex;
    void close_shm_locked();
    void *m_mapping = nullptr;
    unsigned char *m_view = nullptr;
    size_t m_shm_size = 0;
    std::string m_shm_name;
    int m_shm_w = 0, m_shm_h = 0;
    unsigned m_shm_counter = 0;

    // processus
    void *m_process = nullptr;    // sous m_mutex (revue L-2)
    std::atomic<bool> m_started{false};
    void *m_log_file = nullptr;
    unsigned long m_pid = 0;
    int m_port = 0;

    // entrees-sorties
    std::thread m_thread;
    std::atomic<bool> m_quit{false};
    mutable std::mutex m_mutex;
    std::condition_variable m_cv;
    std::deque<std::vector<char>> m_outbox;
    LuxStatus m_status;
    std::vector<std::string> m_messages;
};

// --- petit JSON, juste ce qu'il faut au contrat ------------------------------

std::string json_escape(const std::string& s);
std::string json_number(double v);
// Valeur brute d'une cle de premier niveau d'un objet JSON ("" si absente).
// Les chaines sont rendues sans guillemets, echappements resolus.
std::string json_get(const std::string& json, const std::string& key, bool *found = nullptr);

#endif
