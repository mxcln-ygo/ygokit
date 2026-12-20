#include <cstdint>
#include <cstring>
#include <fstream>
#include <string>
#include <unordered_map>
#include <vector>
#include <sqlite3.h>
#include "ocgapi.h"
#include "card_data.h"

namespace {

std::unordered_map<uint32_t, card_data> g_cards;
std::vector<std::string> g_script_dirs;
std::string g_virtual_script;
std::vector<byte> g_script_buf;
std::vector<std::string> g_errors;
bool g_initialized = false;

constexpr const char* VIRTUAL_SCRIPT_NAME = "__ygokit_setup__.lua";

byte* bridge_script_reader(const char* script_name, int* len) {
    if (script_name && std::strcmp(script_name, VIRTUAL_SCRIPT_NAME) == 0) {
        g_script_buf.assign(g_virtual_script.begin(), g_virtual_script.end());
        *len = static_cast<int>(g_script_buf.size());
        return g_script_buf.data();
    }
    std::string sname = script_name ? script_name : "";
    std::string base = sname;
    auto pos = base.rfind('/');
    if (pos != std::string::npos) {
        base = base.substr(pos + 1);
    }
    for (const auto& dir : g_script_dirs) {
        std::string full = dir + "/" + base;
        std::ifstream ifs(full, std::ios::binary | std::ios::ate);
        if (ifs.is_open()) {
            auto sz = ifs.tellg();
            ifs.seekg(0, std::ios::beg);
            g_script_buf.resize(static_cast<size_t>(sz));
            ifs.read(reinterpret_cast<char*>(g_script_buf.data()), sz);
            *len = static_cast<int>(sz);
            return g_script_buf.data();
        }
    }
    if (!sname.empty()) {
        std::ifstream ifs(sname, std::ios::binary | std::ios::ate);
        if (ifs.is_open()) {
            auto sz = ifs.tellg();
            ifs.seekg(0, std::ios::beg);
            g_script_buf.resize(static_cast<size_t>(sz));
            ifs.read(reinterpret_cast<char*>(g_script_buf.data()), sz);
            *len = static_cast<int>(sz);
            return g_script_buf.data();
        }
    }
    *len = 0;
    return nullptr;
}

uint32_t bridge_card_reader(uint32_t code, card_data* data) {
    auto it = g_cards.find(code);
    if (it != g_cards.end()) {
        *data = it->second;
        return 0;
    }
    data->clear();
    return 0;
}

uint32_t bridge_msg_handler(intptr_t pduel, uint32_t msg_type) {
    char buf[1024] = {0};
    get_log_message(pduel, buf);
    g_errors.emplace_back("[type=" + std::to_string(msg_type) + "] " + buf);
    return 0;
}

void ensure_callbacks() {
    if (!g_initialized) {
        set_script_reader(bridge_script_reader);
        set_card_reader(bridge_card_reader);
        set_message_handler(bridge_msg_handler);
        g_initialized = true;
    }
}

} // namespace

extern "C" {

void ygok_clear_config() {
    g_cards.clear();
    g_script_dirs.clear();
    g_virtual_script.clear();
    g_errors.clear();
}

int32_t ygok_add_cdb(const char* path) {
    if (!path) return -1;
    sqlite3* db = nullptr;
    if (sqlite3_open_v2(path, &db, SQLITE_OPEN_READONLY, nullptr) != SQLITE_OK) {
        if (db) sqlite3_close(db);
        return -1;
    }
    sqlite3_stmt* stmt = nullptr;
    const char* sql = "SELECT id, alias, setcode, type, atk, def, level, race, attribute FROM datas";
    int32_t count = 0;
    if (sqlite3_prepare_v2(db, sql, -1, &stmt, nullptr) == SQLITE_OK) {
        while (sqlite3_step(stmt) == SQLITE_ROW) {
            card_data cd;
            cd.clear();
            cd.code = static_cast<uint32_t>(sqlite3_column_int(stmt, 0));
            cd.alias = static_cast<uint32_t>(sqlite3_column_int(stmt, 1));
            write_setcode(cd.setcode, static_cast<uint64_t>(sqlite3_column_int64(stmt, 2)));
            cd.type = static_cast<uint32_t>(sqlite3_column_int(stmt, 3));
            cd.attack = sqlite3_column_int(stmt, 4);
            cd.defense = sqlite3_column_int(stmt, 5);
            uint32_t lv = static_cast<uint32_t>(sqlite3_column_int(stmt, 6));
            cd.level = lv & 0xffU;
            cd.lscale = (lv >> 24) & 0xffU;
            cd.rscale = (lv >> 16) & 0xffU;
            cd.race = static_cast<uint32_t>(sqlite3_column_int(stmt, 7));
            cd.attribute = static_cast<uint32_t>(sqlite3_column_int(stmt, 8));
            if (cd.type & 0x4000000U) { // TYPE_LINK
                cd.link_marker = static_cast<uint32_t>(cd.defense);
                cd.defense = 0;
            }
            g_cards[cd.code] = cd;
            ++count;
        }
        sqlite3_finalize(stmt);
    }
    sqlite3_close(db);
    return count;
}

void ygok_add_script_dir(const char* dir) {
    if (dir && dir[0] != '\0') {
        g_script_dirs.emplace_back(dir);
    }
}

intptr_t ygok_create_duel(uint32_t seed) {
    ensure_callbacks();
    g_errors.clear();
    uint32_t seq[8] = {seed, 1, 2, 3, 4, 5, 6, 7};
    return create_duel_v2(seq);
}

void ygok_end_duel(intptr_t pduel) {
    if (pduel) end_duel(pduel);
}

void ygok_set_player_info(intptr_t pduel, int32_t player, int32_t lp, int32_t startcount, int32_t drawcount) {
    set_player_info(pduel, player, lp, startcount, drawcount);
}

void ygok_new_card(intptr_t pduel, uint32_t code, uint8_t owner, uint8_t player, uint8_t loc, uint8_t seq, uint8_t pos) {
    new_card(pduel, code, owner, player, loc, seq, pos);
}

int32_t ygok_preload_script_str(intptr_t pduel, const char* lua_code) {
    g_virtual_script = lua_code ? lua_code : "";
    return preload_script(pduel, VIRTUAL_SCRIPT_NAME);
}

void ygok_start_duel(intptr_t pduel, uint32_t options) {
    start_duel(pduel, options);
}

uint32_t ygok_process(intptr_t pduel) {
    return process(pduel);
}

int32_t ygok_get_message(intptr_t pduel, byte* buf, int32_t cap) {
    std::vector<byte> tmp(static_cast<size_t>(cap > 0 ? cap : 65536));
    int32_t len = get_message(pduel, tmp.data());
    if (len > cap) len = cap;
    if (len > 0 && buf) {
        std::memcpy(buf, tmp.data(), static_cast<size_t>(len));
    }
    return len;
}

void ygok_set_responsei(intptr_t pduel, int32_t val) {
    set_responsei(pduel, val);
}

void ygok_set_responseb(intptr_t pduel, const byte* buf, int32_t len) {
    byte tmp[256] = {0};
    if (len > 256) len = 256;
    if (len > 0 && buf) std::memcpy(tmp, buf, static_cast<size_t>(len));
    set_responseb(pduel, tmp);
}

int32_t ygok_query_field_count(intptr_t pduel, uint8_t player, uint8_t location) {
    return query_field_count(pduel, player, location);
}

int32_t ygok_query_field_card(intptr_t pduel, uint8_t player, uint8_t location, uint32_t flag, byte* buf, int32_t cap) {
    std::vector<byte> tmp(static_cast<size_t>(cap > 0 ? cap : 65536));
    int32_t len = query_field_card(pduel, player, location, flag, tmp.data(), 0);
    if (len > cap) len = cap;
    if (len > 0 && buf) {
        std::memcpy(buf, tmp.data(), static_cast<size_t>(len));
    }
    return len;
}

int32_t ygok_get_error_count() {
    return static_cast<int32_t>(g_errors.size());
}

const char* ygok_get_error(int32_t idx) {
    if (idx < 0 || idx >= static_cast<int32_t>(g_errors.size())) return "";
    return g_errors[static_cast<size_t>(idx)].c_str();
}

void ygok_clear_errors() {
    g_errors.clear();
}

} // extern "C"
