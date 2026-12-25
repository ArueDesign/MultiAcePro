// SPDX-License-Identifier: GPL-3.0-or-later
#include "stock_host.h"

#ifdef __linux__

#include "display_settings_manager.h"
#include "lvgl/lvgl.h"
#include "system/sha256_util.h"
#include "ui_modal.h"

#include <spdlog/spdlog.h>

#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fcntl.h>
#include <fstream>
#include <linux/input.h>
#include <string>
#include <string_view>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

namespace helix::mp::stock {
namespace {

constexpr int W = 480, H = 320, kBytes = W * H * 4;
/// The two switches of the screen, the name its writes land under, and what "off" and "on" are.
constexpr struct {
    const char *path, *file, *off, *on;
} kSwitch[] = {{"/sys/class/drm/card0-DPI-1/status", "/panel", "off", "on"},
               {"/sys/class/backlight/backlight/bl_power", "/bl_power", "4", "0"}};
constexpr int kRestX = 479, kRestY = 319; ///< the black corner: a touch there does nothing

/// What its picture shows, told from the gaps between its cards.
enum class Seen { Blank, Home, Print, Other };

struct Step {
    uint32_t wait; ///< ms after the step before
    int x, y;
    bool down;
};

/// One tap on the way to a page, and the point of the picture that tells it worked.
struct Goal {
    int x, y;
    int px, py;
    uint32_t col; ///< that point's colour then; 0 = any page but Home will do
};

struct State {
    std::string dir, exe, shim;
    pid_t pid = -1;
    int touch = -1;
    const uint32_t* fb = nullptr;
    std::vector<uint32_t> pic;
    lv_obj_t *view = nullptr, *sleep = nullptr;
    Seen seen = Seen::Blank, last = Seen::Blank;
    int same = 0, starts = 0, wake = 0, off[2] = {-1, -1}; ///< what its two switches were set to
    uint32_t started = 0, ended = 0, step_at = 0, awake_at = 0, opened = 0, tried = 0;
    bool was_home = false; ///< it has come up
    bool ours = false;     ///< our Home is wanted while it stands on the print page
    bool on = false, pressed = false, dark = false, opening = false;
    std::deque<Step> steps;
    std::deque<Goal> way; ///< taps still to be made for the page asked for
} s;

// ---- picture ----

Seen look() {
    const auto at = [](int x, int y) { return s.fb[y * W + x] & 0xffffff; };
    const uint32_t c = at(130, 60); // the grey of its cards, both on Home and on the print page
    const auto card = [&](int x, int y) { return at(x, y) == c; };
    const auto gap = [&](int x, int y) { return at(x, y) == 0; };
    // A window on top darkens the cards and covers some of these points; then it is neither page.
    // Before it sleeps it darkens the whole page and covers nothing: that is still the same page.
    const uint32_t blue = c & 0xff;
    if (blue >= 0x28 ? blue <= 0x40 : blue >= 0x08 && card(200, 230) && card(300, 200)) {
        if (gap(4, 180) && gap(60, 138) && gap(60, 228) && gap(116, 180) && gap(300, 138) &&
            gap(4, 40) && card(14, 93) && card(100, 93) && card(14, 183) && card(100, 183) &&
            card(14, 272) && card(100, 272) && card(460, 60))
            return Seen::Home;
        if (gap(60, 226) && gap(122, 270) && gap(240, 270) && gap(358, 270) && card(240, 12) &&
            card(14, 200) && card(120, 200) && card(14, 270) && card(132, 270) && card(250, 270) && card(368, 270))
            return Seen::Print;
    }
    for (int i = 0; i < W * H; i += 7)
        if (s.fb[i] & 0xffffff)
            return Seen::Other;
    return Seen::Blank;
}

// ---- touch ----

void send(int x, int y, bool down, bool first) {
    input_event e[6]{};
    int n = 0;
    const auto put = [&](int type, int code, int v) {
        e[n].type = type;
        e[n].code = code;
        e[n++].value = v;
    };
    if (down) {
        if (first)
            put(EV_ABS, ABS_MT_TRACKING_ID, 1);
        put(EV_ABS, ABS_MT_POSITION_X, LV_CLAMP(0, x, W - 1));
        put(EV_ABS, ABS_MT_POSITION_Y, LV_CLAMP(0, y, H - 1));
        if (first)
            put(EV_KEY, BTN_TOUCH, 1);
    } else {
        put(EV_ABS, ABS_MT_TRACKING_ID, -1);
        put(EV_KEY, BTN_TOUCH, 0);
    }
    put(EV_SYN, SYN_REPORT, 0);
    if (s.touch >= 0 && write(s.touch, e, n * sizeof(e[0])) < 0 && errno != EAGAIN)
        spdlog::warn("[StockHost] touch not sent: {}", std::strerror(errno));
}
void tap(uint32_t wait, int x, int y) {
    if (s.steps.empty())
        s.step_at = lv_tick_get();
    s.steps.push_back({wait, x, y, true});
    s.steps.push_back({90, x, y, false}); // longer than one read of its touch panel
}
void run_steps() {
    while (!s.steps.empty() && lv_tick_elaps(s.step_at) >= s.steps.front().wait) {
        const Step t = s.steps.front();
        s.steps.pop_front();
        s.step_at = lv_tick_get();
        send(t.x, t.y, t.down, true);
    }
}

void on_touch(lv_event_t* e) {
    lv_indev_t* in = lv_indev_active();
    if (!in)
        return;
    lv_point_t p;
    lv_indev_get_point(in, &p);
    const lv_event_code_t c = lv_event_get_code(e);
    if (c == LV_EVENT_PRESSED && s.seen == Seen::Print && p.x < 100 && p.y < 48) {
        s.ours = true; // its "Home" is ours
        return;
    }
    if (c == LV_EVENT_PRESSED || (c == LV_EVENT_PRESSING && s.pressed)) {
        send(p.x, p.y, true, !s.pressed);
        s.pressed = true;
    } else if ((c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) && s.pressed) {
        send(p.x, p.y, false, false);
        s.pressed = false;
    }
}

// ---- light: its own "screen off" time counts, for both ----

void follow_light() {
    bool dark = false;
    for (const auto& k : kSwitch) {
        char v[8] = "";
        if (FILE* f = std::fopen((s.dir + k.file).c_str(), "r")) {
            if (!std::fgets(v, sizeof v, f))
                v[0] = 0;
            std::fclose(f);
        }
        const std::string_view now(v, std::strcspn(v, "\n"));
        const bool off = s.pid > 0 && !now.empty() && now != k.on;
        dark |= off;
        const int i = int(&k - kSwitch);
        if (s.off[i] != int(off)) { // also once at the start: an earlier run may have ended in the dark
            if (FILE* f = std::fopen(k.path, "w")) {
                std::fputs(off ? k.off : k.on, f);
                std::fclose(f);
            }
            s.off[i] = off;
        }
    }
    if (dark != s.dark) {
        s.dark = dark;
        // The touch that wakes the screen must not press anything.
        lv_obj_set_flag(s.sleep, LV_OBJ_FLAG_HIDDEN, !dark);
        spdlog::info("[StockHost] screen {}", dark ? "off" : "on");
    }
    // It may miss a touch while it changes its page, so the waking one is made until it worked.
    if (!s.dark)
        s.wake = 0;
    else if (s.wake > 0 && s.steps.empty() && lv_tick_elaps(s.step_at) > 300) {
        --s.wake;
        tap(0, kRestX, kRestY);
    }
    // Touches on our pages keep it awake as well.
    if (!s.on && !s.dark && s.steps.empty() && lv_display_get_inactive_time(nullptr) < 1000 &&
        lv_tick_elaps(s.awake_at) > 20000) {
        s.awake_at = lv_tick_get();
        tap(0, kRestX, kRestY);
    }
}

// ---- the program ----

void spawn() {
    ++s.starts;
    s.started = lv_tick_get();
    s.was_home = false;
    s.seen = s.last = Seen::Blank;
    for (const auto& k : kSwitch)
        std::remove((s.dir + k.file).c_str());
    const std::string pre = "LD_PRELOAD=" + s.shim, dir = "STOCK_DIR=" + s.dir;
    s.pid = fork();
    if (s.pid == 0) {
        sigset_t none;
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, nullptr);
        for (int i = 1; i < 32; ++i)
            signal(i, SIG_DFL);
        const int nul = ::open("/dev/null", O_RDWR);
        for (int i = 0; i < 3; ++i)
            dup2(nul, i);
        for (int i = 3; i < 1024; ++i)
            close(i);
        putenv(const_cast<char*>(pre.c_str()));
        putenv(const_cast<char*>(dir.c_str()));
        if (const char* ld = std::getenv("HELIX_STOCK_LD")) { // the test box brings its own libraries
            const std::string lib = std::string(ld).substr(0, std::string(ld).rfind('/'));
            unsetenv("LD_PRELOAD");
            execl(ld, ld, "--library-path", lib.c_str(), "--preload", s.shim.c_str(), s.exe.c_str(),
                  nullptr);
        }
        execl(s.exe.c_str(), s.exe.c_str(), nullptr);
        _exit(127);
    }
    spdlog::info("[StockHost] started {} as {}", s.exe, s.pid);
}
void watch() {
    int st = 0;
    if (s.pid > 0 && waitpid(s.pid, &st, WNOHANG) != 0) {
        spdlog::warn("[StockHost] the original program ended ({:#x})", st);
        s.pid = -1;
        s.ended = lv_tick_get();
        s.steps.clear();
    }
    if (s.pid < 0 && lv_tick_elaps(s.ended) > 3000) {
        if (s.starts > 1 && lv_tick_elaps(s.started) > 600000)
            s.starts = 1; // it ran well for ten minutes
        if (s.starts < 6)
            spawn();
    }
}

void set_on(bool on) {
    if (s.on == on)
        return;
    s.on = on;
    if (!on && s.pressed) {
        send(0, 0, false, false);
        s.pressed = false;
    }
    if (on)
        while (lv_obj_t* m = Modal::get_top()) { // it tells the same thing on its own page
            Modal::hide(m);
            if (Modal::get_top() == m)
                break;
        }
    lv_obj_set_flag(s.view, LV_OBJ_FLAG_HIDDEN, !on);
}

void copy_picture() {
    for (int y = 0; y < H; ++y) {
        const uint32_t* a = s.fb + y * W;
        uint32_t* b = s.pic.data() + y * W;
        if (std::memcmp(a, b, W * 4) == 0)
            continue;
        const int from = y;
        while (y < H && std::memcmp(s.fb + y * W, s.pic.data() + y * W, W * 4) != 0) {
            std::memcpy(s.pic.data() + y * W, s.fb + y * W, W * 4);
            ++y;
        }
        const lv_area_t area{0, from, W - 1, y - 1};
        lv_obj_invalidate_area(s.view, &area);
    }
}

/// Makes the next tap. The program ignores a tap for up to a second after a change of page,
/// so each one is made again until its picture shows that it worked.
void walk() {
    if (s.way.empty() || !s.steps.empty())
        return;
    const Goal& g = s.way.front();
    const bool there = g.col ? (s.fb[g.py * W + g.px] & 0xffffff) == g.col
                             : s.seen == Seen::Other && s.same >= 3;
    if (there) {
        s.way.pop_front();
        s.tried = 0;
        return walk();
    }
    if (s.tried && lv_tick_elaps(s.tried) < 300)
        return;
    s.tried = lv_tick_get() | 1;
    tap(0, g.x, g.y);
}

void on_timer(lv_timer_t*) {
    static int n = 0;
    if (++n % 8 == 0) {
        watch();
        follow_light();
    }
    run_steps();
    const Seen now = look();
    s.same = now == s.last ? s.same + 1 : 0;
    s.last = now;
    // Going home is taken at once; anything else must stand for a moment, so a half-drawn
    // picture never flashes up.
    if (now != s.seen && s.same >= (now == Seen::Home ? 1 : 3)) {
        if (now == Seen::Home)
            s.was_home = true;
        if (now == Seen::Print && s.seen == Seen::Home)
            s.ours = false; // a print began
        if (now == Seen::Home || now == Seen::Blank)
            s.ours = false;
        s.seen = now;
    }
    const bool up = s.was_home || lv_tick_elaps(s.started) > 20000;
    bool on = s.pid > 0 && up && (s.seen == Seen::Other || (s.seen == Seen::Print && !s.ours));
    if (s.opening) { // ours stays until the page asked for is there
        walk();
        if ((s.way.empty() && on) || lv_tick_elaps(s.opened) > 4000) {
            s.opening = false;
            s.way.clear();
        } else {
            on = false;
        }
    }
    if (on)
        copy_picture();
    set_on(on);
}

/// The untouched program: the firmware puts ours over /usr/bin/gui.
const char* original() {
    const char* over = std::getenv("HELIX_STOCK_GUI");
    return over ? over : "/overlay/usr/bin/gui";
}

} // namespace

void yield_if_unknown(char** argv) {
    const char* data = std::getenv("HELIX_DATA_DIR");
    if (!data || !std::getenv("HELIX_SUPERVISED")) // only as the screen of the printer
        return;
    const std::string sum = compute_file_sha256(original());
    if (sum.empty())
        return;
    std::ifstream known(std::string(data) + "/known-programs.txt");
    for (std::string line; std::getline(known, line);)
        if (line.compare(0, sum.size(), sum) == 0)
            return;
    // The firmware's service wants its screen to be /usr/bin/gui. Taking our file off that name
    // leaves Snapmaker's there, and this process becomes it.
    constexpr const char* kGui = "/usr/bin/gui";
    std::fprintf(stderr, "[StockHost] unknown screen program %s: starting it instead of ours\n", sum.c_str());
    while (umount2(kGui, MNT_DETACH) == 0) {
    }
    const char* exe = compute_file_sha256(kGui) == sum ? kGui : original();
    execv(exe, argv);
    std::fprintf(stderr, "[StockHost] %s did not start: %s\n", exe, std::strerror(errno));
}

void start() {
    if (s.view)
        return;
    const char* data = std::getenv("HELIX_DATA_DIR");
    s.exe = original();
    s.shim = std::string(data ? data : ".") + "/bin/stockshim.so";
    if (access(s.exe.c_str(), X_OK) != 0 || access(s.shim.c_str(), R_OK) != 0) {
        spdlog::info("[StockHost] no original program here");
        return;
    }
    s.dir = "/tmp/mp-stock";
    mkdir(s.dir.c_str(), 0700);
    const std::string fb = s.dir + "/fb", touch = s.dir + "/touch";
    std::remove(touch.c_str());
    const int f = ::open(fb.c_str(), O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    void* m = MAP_FAILED;
    if (f >= 0 && ftruncate(f, kBytes) == 0)
        m = mmap(nullptr, kBytes, PROT_READ, MAP_SHARED, f, 0);
    if (f >= 0)
        close(f);
    if (m == MAP_FAILED || mkfifo(touch.c_str(), 0600) != 0 ||
        (s.touch = ::open(touch.c_str(), O_RDWR | O_NONBLOCK | O_CLOEXEC)) < 0) {
        spdlog::error("[StockHost] cannot prepare {}: {}", s.dir, std::strerror(errno));
        return;
    }
    s.fb = static_cast<const uint32_t*>(m);
    s.pic.assign(W * H, 0);

    s.view = lv_canvas_create(lv_layer_sys());
    lv_canvas_set_buffer(s.view, s.pic.data(), W, H, LV_COLOR_FORMAT_XRGB8888);
    lv_obj_set_pos(s.view, 0, 0);
    lv_obj_add_flag(s.view, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(s.view, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_flag(s.view, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(s.view, on_touch, LV_EVENT_ALL, nullptr);
    s.sleep = lv_obj_create(lv_layer_sys());
    lv_obj_remove_style_all(s.sleep);
    lv_obj_set_size(s.sleep, W, H);
    lv_obj_add_flag(s.sleep, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(s.sleep, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_event_cb(
        s.sleep, [](lv_event_t*) { s.wake = 10; }, LV_EVENT_PRESSED, nullptr);

    auto& d = DisplaySettingsManager::instance(); // its time counts, not ours
    d.set_display_sleep_sec(0);
    d.set_display_dim_sec(0);
    spawn();
    lv_timer_create(on_timer, 33, nullptr);
}

bool ready() {
    return s.pid > 0 && s.was_home;
}
bool prints() {
    return ready() && s.seen == Seen::Print;
}
bool on_top() {
    return s.on;
}
void show_print() {
    s.ours = false;
}

void open(Page p) {
    if (!ready() || s.opening || (s.seen != Seen::Home && s.seen != Seen::Print))
        return;
    s.opening = true;
    s.tried = 0;
    s.opened = s.awake_at = lv_tick_get();
    const auto to = [](int x, int y) { s.way.push_back({x, y, 0, 0, 0}); };
    const bool prints = s.seen == Seen::Print; // only Control is there then
    switch (prints && p < Page::Head1 ? Page::Control : p) {
    case Page::Files: return to(385, 272);
    case Page::Settings: return to(60, 183);
    case Page::Messages: return to(60, 272);
    default: break;
    }
    prints ? to(180, 270) : to(60, 93);
    if (p >= Page::Head1) { // its Toolheads tab, with that head picked: it opens with the one picked last
        const int y = 90 + 64 * (int(p) - int(Page::Head1));
        s.way.push_back({240, 24, 240, 46, 0xffffff});
        s.way.push_back({66, y, 20, y, 0x1b50ff});
    }
}

} // namespace helix::mp::stock

#else // the Mac has neither the program nor its touch panel

namespace helix::mp::stock {
void yield_if_unknown(char**) {}
void start() {}
bool ready() {
    return false;
}
void open(Page) {}
bool prints() {
    return false;
}
void show_print() {}
bool on_top() {
    return false;
}
} // namespace helix::mp::stock

#endif
