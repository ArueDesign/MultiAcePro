// SPDX-License-Identifier: GPL-3.0-or-later
#include "stock_screen.h"

#include "app_globals.h"
#include "i_moonraker_api.h"

#include <spdlog/spdlog.h>

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <sys/stat.h>
#include <unistd.h>

namespace helix::mp {

std::string with_gui(const std::string& cfg, const std::string& gui) {
    std::istringstream in(cfg);
    std::string out, line;
    bool here = false, done = false;
    while (std::getline(in, line)) {
        const auto first = line.find_first_not_of(" \t");
        if (first != std::string::npos && line[first] == '[')
            here = line.compare(first, 12, "[components]") == 0;
        else if (here && !done && first != std::string::npos && line.compare(first, 4, "gui:") == 0) {
            const bool cr = !line.empty() && line.back() == '\r';
            line = line.substr(0, first) + "gui: " + gui + (cr ? "\r" : "");
            done = true;
        }
        out += line + "\n";
    }
    if (!done)
        return {};
    if (!cfg.empty() && cfg.back() != '\n')
        out.pop_back();
    return out;
}

bool back_to_stock_screen(std::string* why) {
    const char* over = std::getenv("HELIX_EXTENDED_CFG");
    const std::string path = over ? over : "/oem/printer_data/config/extended/extended2.cfg";
    std::ifstream f(path, std::ios::binary);
    std::stringstream had;
    had << f.rdbuf();
    const std::string next = f ? with_gui(had.str(), "snapmaker") : "";
    if (next.empty()) {
        *why = "The screen setting was not found. Nothing was changed.";
        spdlog::error("[StockScreen] No gui: line in {}", path);
        return false;
    }
    const std::string tmp = path + ".new";
    {
        std::ofstream keep(path + ".before-stock-screen", std::ios::binary);
        keep << had.str();
        std::ofstream o(tmp, std::ios::binary);
        o << next;
        o.flush();
        keep.flush();
        if (!o || !keep) {
            *why = "The screen setting could not be saved. Nothing was changed.";
            std::remove(tmp.c_str());
            return false;
        }
    }
    // The web page edits this file too, as its own user: owner and rights stay as they were.
    struct stat st{};
    if (stat(path.c_str(), &st) != 0 || chmod(tmp.c_str(), st.st_mode & 07777) != 0 ||
        (geteuid() == 0 && chown(tmp.c_str(), st.st_uid, st.st_gid) != 0)) {
        *why = "The screen setting could not be saved. Nothing was changed.";
        std::remove(tmp.c_str());
        return false;
    }
    if (std::rename(tmp.c_str(), path.c_str()) != 0) {
        *why = "The screen setting could not be saved. Nothing was changed.";
        std::remove(tmp.c_str());
        return false;
    }
    spdlog::info("[StockScreen] gui: snapmaker saved; restarting the printer");
    if (IMoonrakerAPI* api = get_moonraker_api())
        api->machine_reboot([]() {}, [](const MoonrakerError& e) {
            spdlog::error("[StockScreen] Restart refused: {}", e.message);
        });
    return true;
}

} // namespace helix::mp
