// SPDX-License-Identifier: GPL-3.0-or-later
// MultiAce Pro look: the pages. Each <mp_page/> covers the stock panel it sits in; the
// panel underneath keeps its own logic, and the pages call the same functions it does.
#include "ui_overlay_network_settings.h"
#include "mp_ui.h"

#include "ams_backend.h"
#include "ams_dryer.h"
#include "ams_state.h"
#include "app_globals.h"
#include "config.h"
#include "display_settings_manager.h"
#include "error_event.h"
#include "filament_op_execute.h"
#include "helix-xml/src/xml/lv_xml.h"
#include "helix-xml/src/xml/lv_xml_parser.h"
#include "helix-xml/src/xml/lv_xml_utils.h"
#include "helix-xml/src/xml/lv_xml_widget.h"
#include "helix-xml/src/xml/parsers/lv_xml_obj_parser.h"
#include "light_button_config.h"
#include "lvgl/src/misc/lv_event_private.h"
#include "mp_art.h"
#include "mp_icons.h"
#include "mp_kit.h"
#include "mp_model.h"
#include "print_history_manager.h"
#include "printer_state.h"
#include "stock_host.h"
#include "stock_screen.h"
#include "temperature_controller.h"
#include "thumbnail_cache.h"
#include "thumbnail_load_context.h"
#include "async_lifetime_guard.h"
#include "ui_ams_edit_overlay.h"
#include "ui_fan_control_overlay.h"
#include "ui_modal.h"
#include "ui_nav_manager.h"
#include "ui_panel_motion.h"
#include "ui_panel_print_select.h"
#include "ui_print_tune_overlay.h"
#include "ui_toast_manager.h"
#include "wizard_config_paths.h"

#include <spdlog/spdlog.h>

#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <memory>
#include <vector>

namespace helix::mp {
namespace {

constexpr int kRail = 62, H = 320;
constexpr const char* kLookKey = "/display/multiace_look";

enum class Fil { Auto, Unit, Dry, Tag };

struct Nav {
    Fil fil = Fil::Auto;
    int unit = -1;     ///< AmsUnit::unit_index on show
    int slot = -1;     ///< global slot picked
    int temp = -1;     ///< 0..3 heads, 4 bed; -1 = the overview
    int temp_goal = 0;
    int dry_c = 50, dry_h = 6;
    bool tag_asked = false;
    uint32_t tag_at = 0;
    std::string fault_title, fault_text; ///< a fault the printer announced; empty = none
    int fault_head = -1;
    bool fault_closed = false; ///< the one the printer still reports was closed here
} nav;

Model M;
bool look_b = false;

struct Host {
    lv_obj_t* root = nullptr;
    std::string id, key;
    Fn refresh, tick;
};
std::vector<Host*> hosts;
lv_timer_t* timer = nullptr;
int phase = 0;

void kick();

// ---- small actions ----

void go(PanelId p) {
    helix::nav::set_active(p);
    kick();
}
/// The printer's own page @p p; @p other is ours where the original program is not there.
void original(stock::Page p, PanelId other) {
    if (stock::ready())
        stock::open(p);
    else
        go(other);
}
void files() {
    original(stock::Page::Files, PanelId::PrintSelect);
}
void head_temp(int i, int goal) {
    nav.temp = i;
    nav.temp_goal = goal;
    original(static_cast<stock::Page>(int(stock::Page::Head1) + i), PanelId::Controls);
}
lv_obj_t* screen() {
    return lv_screen_active();
}
void toast(const std::string& s) {
    ToastManager::instance().show(ToastSeverity::WARNING, s.c_str());
}
void call_stock(const char* cb) {
    if (lv_event_cb_t f = lv_xml_get_event_cb(nullptr, cb)) {
        lv_event_t e{};
        f(&e);
    } else {
        spdlog::warn("[MultiAce UI] No callback {}", cb);
    }
}
AmsBackend* backend() {
    return AmsState::instance().get_backend();
}
void check(const AmsError& e) {
    if (!e.success())
        toast(e.user_msg.empty() ? e.technical_msg : e.user_msg);
    kick();
}
void open_slot(int global) {
    if (const UnitView* u = M.unit_of(global))
        nav.unit = u->index;
    nav.slot = global;
    nav.fil = Fil::Unit;
}
void load(int slot) {
    nav.fault_closed = false;
    nav.fault_text.clear();
    if (AmsBackend* b = backend())
        helix::ui::execute_filament_load(b, slot, "[MultiAce UI]");
    kick();
}
void unload(int slot) {
    nav.fault_text.clear();
    if (AmsBackend* b = backend())
        helix::ui::execute_filament_unload(
            b, slot, helix::ui::read_unload_target_loaded(b, b->get_system_info(), slot),
            "[MultiAce UI]");
    kick();
}
void read_tag(int slot) {
    const UnitView* u = M.unit_of(slot);
    IMoonrakerAPI* api = get_moonraker_api();
    if (!u || !api)
        return;
    nav.slot = slot;
    nav.fil = Fil::Tag;
    nav.tag_asked = true;
    nav.tag_at = lv_tick_get();
    const std::string g = "ACE_TAG_READ ACE=" + std::to_string(u->index - 1) +
                          " SLOT=" + std::to_string(slot - u->slots[0].global);
    api->execute_gcode(g, []() {}, [](const MoonrakerError& e) {
        helix::ui::queue_update([msg = e.message]() { toast(msg); });
    });
    kick();
}
void edit_slot(int slot) {
    if (AmsBackend* b = backend())
        helix::ui::get_ams_edit_overlay().show_for_slot(screen(), slot, b->get_slot_info(slot),
                                                        get_moonraker_api());
}
void stop_print() {
    call_stock("on_print_control_stop");
}
void again(const std::string& file) {
    helix::nav::set_active(PanelId::PrintSelect);
    if (auto* p = get_print_select_panel(get_printer_state(), get_moonraker_api())) {
        p->set_return_to_home_on_close();
        if (!p->select_file_by_name(file))
            p->set_pending_file_selection(file);
    }
}

bool filament_moves() {
    return M.action == AmsAction::LOADING || M.action == AmsAction::UNLOADING ||
           M.action == AmsAction::HEATING || M.action == AmsAction::PURGING ||
           M.action == AmsAction::CUTTING || M.action == AmsAction::FORMING_TIP;
}
bool busy() {
    return M.holds || filament_moves();
}


// ---- pieces ----

ArtState art_of(const UnitView* u) {
    ArtState a;
    if (u)
        for (int i = 0; i < 4; ++i) {
            a.col[i] = u->slots[i].col;
            if (M.holds && u->slots[i].in_head && u->slots[i].head == M.active)
                a.go = i;
        }
    return a;
}
const UnitView* unit_by(int index) {
    for (const UnitView& u : M.units)
        if (u.index == index)
            return &u;
    return nullptr;
}
/// The unit that feeds the head in use, else the first.
const UnitView* main_unit() {
    if (M.active >= 0 && M.active < 4)
        if (const UnitView* u = M.unit_of(M.heads[M.active].slot.global))
            return u;
    return M.units.empty() ? nullptr : &M.units.front();
}
std::string material_of(const SlotView& s) {
    return s.col < 0 ? "Empty" : s.material.empty() ? "Not set" : s.material;
}
std::string head_name(const HeadView& h, int i) {
    return "T" + std::to_string(i + 1) + (h.slot.in_head ? " " + material_of(h.slot) : "");
}
std::string climate(const UnitView& u) {
    if (!u.connected)
        return "Offline";
    if (u.drying)
        return deg(int(u.dry_goal + .5f)) + " drying";
    return (u.has_env ? deg(int(u.temp + .5f)) : "") +
           (u.has_humidity ? "  " + std::to_string(int(u.humidity + .5f)) + "%" : "");
}

/// Where a line in @p small starts to stand on the same baseline as one in @p big at @p y.
int same_line(int y, const lv_font_t& big, const lv_font_t& small) {
    return y + (big.line_height - big.base_line) - (small.line_height - small.base_line);
}

/// The four slot numbers with their material, under the bays of an ACE picture.
struct SlotNames {
    std::array<lv_obj_t*, 4> name{};
    void build(lv_obj_t* p, int x, int y, int w) {
        for (int i = 0; i < 4; ++i) {
            const int cx = x + bay_x(i, w);
            text(p, cx - 32, y, 64, &archivo_b_14, c::fg, std::to_string(i + 1),
                 LV_TEXT_ALIGN_CENTER);
            name[i] = text(p, cx - 32, y + 16, 64, &archivo_m_12, 0xdcddd9, "",
                           LV_TEXT_ALIGN_CENTER);
        }
    }
    void refresh(const UnitView* u) const {
        for (int i = 0; i < 4; ++i)
            set(name[i], u ? material_of(u->slots[i]) : "");
    }
};

/// A toolhead card: colour, name, temperature.
struct HeadCard {
    lv_obj_t *o = nullptr, *sw = nullptr, *name = nullptr, *temp = nullptr;
    int i = 0;
    void build(lv_obj_t* p, int idx, int x, int y, int w, int h) {
        i = idx;
        o = box(p, x, y, w, h, c::card, 9);
        lv_obj_set_style_bg_color(o, lv_color_hex(c::raise), LV_STATE_PRESSED);
        const int sh = h > 55 ? 44 : 32;
        sw = box(o, 7, (h - sh) / 2, 10, sh, c::raise, 5);
        name = text(o, 23, h / 2 - 17, w - 26, &archivo_b_14, c::fg, "");
        temp = text(o, 23, h / 2 + 1, w - 26, &archivo_m_13, c::mu, "");
        on_click(o, [idx]() { head_temp(idx, M.heads[idx].goal); });
    }
    void refresh() const {
        const HeadView& h = M.heads[i];
        swatch(sw, h.slot.in_head ? h.slot.col : -1);
        set(name, head_name(h, i));
        set(temp, deg(h.now));
        const bool on = M.holds && i == M.active;
        outline(o, on);
        set_col(temp, h.goal > 0 ? c::amber : c::mu);
    }
};

/// A picture of the job, in @p img, from the print or the last one.
void set_thumb(lv_obj_t* img, const std::string& path) {
    auto* had = static_cast<std::string*>(lv_obj_get_user_data(img));
    if (!had) {
        had = new std::string();
        lv_obj_set_user_data(img, had);
        lv_obj_add_event_cb(
            img,
            [](lv_event_t* e) {
                delete static_cast<std::string*>(lv_obj_get_user_data(lv_event_get_target_obj(e)));
            },
            LV_EVENT_DELETE, nullptr);
    }
    if (*had == path)
        return;
    *had = path;
    show(img, !path.empty());
    if (!path.empty())
        lv_image_set_src(img, path.c_str());
}
lv_obj_t* thumb(lv_obj_t* p, int x, int y, int s) {
    lv_obj_t* i = lv_image_create(p);
    lv_obj_set_pos(i, x, y);
    lv_obj_set_size(i, s, s);
    lv_image_set_inner_align(i, LV_IMAGE_ALIGN_CONTAIN);
    lv_obj_remove_flag(i, LV_OBJ_FLAG_CLICKABLE);
    show(i, false);
    return i;
}

const PrintHistoryJob* last_job() {
    auto* h = get_print_history_manager();
    if (!h)
        return nullptr;
    h->ensure_loaded(HistoryScope::RECENT);
    return h->is_loaded(HistoryScope::RECENT) ? h->get_newest_existing_job() : nullptr;
}
/// The picture of @p j at @p px, once it is here; asks for it on the first call.
std::string last_picture(const PrintHistoryJob* j, int px) {
    static AsyncLifetimeGuard guard;
    static std::string asked, path;
    const std::string rel =
        j ? select_and_resolve_thumbnail(j->thumbnails, gcode_dir_of(j->filename), px, px) : "";
    if (rel == asked)
        return path;
    asked = rel;
    path.clear();
    if (rel.empty())
        return path;
    ThumbnailRequest req;
    req.key = rel;
    req.target.width = req.target.height = px;
    req.source_modified = static_cast<time_t>(j->modified);
    req.api = get_moonraker_api();
    auto tok = guard.token();
    get_thumbnail_cache().fetch(req, ThumbnailLoadContext::create(guard),
                                [tok, rel](const std::string& p, bool) {
                                    tok.defer("mp::last_picture", [rel, p]() {
                                        if (rel == asked)
                                            path = p;
                                    });
                                });
    return path;
}
std::string title_of(std::string f) {
    if (const auto s = f.rfind('/'); s != std::string::npos)
        f.erase(0, s + 1);
    if (const auto d = f.rfind('.'); d != std::string::npos)
        f.erase(d);
    std::replace(f.begin(), f.end(), '_', ' ');
    return f;
}

lv_obj_t* back(lv_obj_t* p, int x, int y, Fn fn) {
    return button(p, x, y, 48, 44, Kind::Card, "back", "", std::move(fn)).o;
}

struct Stepper {
    lv_obj_t* value = nullptr;
    void build(lv_obj_t* p, int x, int y, int w, int h, const lv_font_t* f, const char* name,
               Fn less, Fn more) {
        lv_obj_t* o = box(p, x, y, w, h, c::card, 9);
        const int bw = h > 70 ? 72 : 54, s = h > 70 ? 30 : 24;
        for (int side = 0; side < 2; ++side) {
            lv_obj_t* b = box(o, side ? w - bw : 0, 0, bw, h, c::card, 9);
            lv_obj_set_style_bg_color(b, lv_color_hex(c::raise), LV_STATE_PRESSED);
            glyph(b, (bw - s) / 2, (h - s) / 2, side ? "plus" : "minus", c::amber, s);
            Fn fn = side ? std::move(more) : std::move(less);
            auto* held = new Fn(fn);
            lv_obj_add_flag(b, LV_OBJ_FLAG_CLICKABLE);
            const auto run = [](lv_event_t* e) { (*static_cast<Fn*>(lv_event_get_user_data(e)))(); };
            lv_obj_add_event_cb(b, run, LV_EVENT_SHORT_CLICKED, held);
            lv_obj_add_event_cb(b, run, LV_EVENT_LONG_PRESSED_REPEAT, held);
            lv_obj_add_event_cb(
                b, [](lv_event_t* e) { delete static_cast<Fn*>(lv_event_get_user_data(e)); },
                LV_EVENT_DELETE, held);
        }
        const int fh = lv_font_get_line_height(f), top = (h - fh - 14) / 2;
        value = text(o, bw, top, w - 2 * bw, f, c::fg, "", LV_TEXT_ALIGN_CENTER);
        text(o, bw, top + fh - 1, w - 2 * bw, &archivo_m_12, c::mu, name, LV_TEXT_ALIGN_CENTER);
    }
};

// ---- Look A: menu ----

struct Item {
    const char *icon, *label;
    PanelId panel;
};
constexpr int kItems = 5, kControl = 2, kFiles = 3;
constexpr Item kMenu[kItems] = {
    {"home", "Home", PanelId::Home},          {"spool", "Filament", PanelId::Filament},
    {"adj", "Control", PanelId::Controls},    {"files", "Files", PanelId::PrintSelect},
    {"more", "More", PanelId::Advanced}};

PanelId active_panel() {
    return static_cast<PanelId>(
        lv_subject_get_int(NavigationManager::instance().get_active_panel_subject()));
}

void build_rail(Host& h) {
    struct Cell {
        lv_obj_t *o, *icon, *label;
    };
    auto cells = std::make_shared<std::array<Cell, kItems>>();
    for (int i = 0; i < kItems; ++i) {
        lv_obj_t* o = box(h.root, 0, i * 64, kRail, 64, c::rail);
        lv_obj_set_style_bg_color(o, lv_color_hex(c::sel), LV_STATE_CHECKED);
        lv_obj_set_style_bg_color(o, lv_color_hex(c::card), LV_STATE_PRESSED);
        (*cells)[i] = {o, glyph(o, 19, 11, kMenu[i].icon, c::mu),
                       text(o, 0, 39, kRail, &archivo_m_12, c::mu, kMenu[i].label,
                            LV_TEXT_ALIGN_CENTER)};
        on_click(o, [i]() {
            if (i == kFiles && busy()) {
                call_stock("emergency_stop_clicked");
                return;
            }
            nav.temp = -1;
            nav.fil = Fil::Auto;
            nav.slot = -1;
            if (i == kControl)
                original(stock::Page::Control, kMenu[i].panel);
            else if (i == kFiles)
                files();
            else
                go(kMenu[i].panel);
        });
    }
    h.refresh = [cells]() {
        // No other file can be started while the machine is busy, so its place in the
        // menu is the emergency stop's then.
        const Cell& f = (*cells)[kFiles];
        const bool stop = busy();
        const lv_image_dsc_t* img = icon(stop ? "warn" : "files", 24);
        if (lv_image_get_src(f.icon) != img) {
            lv_image_set_src(f.icon, img);
            set(f.label, stop ? "E-stop" : "Files");
            lv_obj_set_style_bg_color(f.o, lv_color_hex(stop ? c::stop : c::rail), 0);
            lv_obj_set_style_image_recolor(f.icon, lv_color_hex(stop ? c::on_stop : c::mu), 0);
            set_col(f.label, stop ? c::on_stop : c::mu);
        }
        PanelId a = active_panel();
        if (a == PanelId::Settings)
            a = PanelId::Advanced;
        for (int i = 0; i < kItems; ++i) {
            const bool on = kMenu[i].panel == a;
            Cell& cell = (*cells)[i];
            if (lv_obj_has_state(cell.o, LV_STATE_CHECKED) != on) {
                lv_obj_set_state(cell.o, LV_STATE_CHECKED, on);
                lv_obj_set_style_image_recolor(cell.icon, lv_color_hex(on ? c::amber : c::mu), 0);
                set_col(cell.label, on ? c::fg : c::mu);
            }
        }
    };
}

// ---- Look A: Home and Printing ----

void open_unit_of_home() {
    nav.fil = Fil::Auto;
    nav.slot = -1;
    go(PanelId::Filament);
}

void build_home(Host& h) {
    lv_obj_t* p = h.root;
    lv_obj_t* art = art_create(p, Art::Home, 8, 8, 402, 172);
    lv_obj_add_flag(art, LV_OBJ_FLAG_CLICKABLE);
    on_click(art, open_unit_of_home);
    lv_obj_t* word = text(p, 22, 20, 118, &archivo_b_22, c::fg, "");
    lv_obj_t* clock = text(p, 22, 48, 110, &archivo_m_13, c::stage_mu, "");
    std::array<lv_obj_t*, 3> kn{}, kv{};
    for (int i = 0; i < 3; ++i) {
        kn[i] = text(p, 22, 116 + i * 18, 64, &archivo_m_13, c::stage_mu, "");
        kv[i] = text(p, 84, 116 + i * 18, 42, &archivo_b_13, c::fg, "", LV_TEXT_ALIGN_RIGHT);
    }
    auto names = std::make_shared<SlotNames>();
    names->build(p, 142, 13 + 119, 256);
    auto heads = std::make_shared<std::array<HeadCard, 4>>();
    for (int i = 0; i < 4; ++i)
        (*heads)[i].build(p, i, 8 + i * 102, 188, 96, 62);

    auto file = std::make_shared<std::string>();
    lv_obj_t* print = box(p, 8, 258, 200, 54, c::amber, 9);
    lv_obj_t* glyph_files = glyph(print, 15, 15, "files", c::on_amber);
    lv_obj_t* shade = box(print, 6, 6, 42, 42, 0xd3901a, 7);
    lv_obj_t* pic = thumb(print, 8, 8, 38);
    lv_obj_t* l1 = text(print, 54, 10, 140, &archivo_b_15, c::on_amber, "");
    lv_obj_t* l2 = text(print, 54, 28, 140, &archivo_m_13, c::on_amber, "");
    on_click(print, [file]() {
        if (file->empty() || stock::ready())
            files();
        else
            again(*file);
    });
    const Btn light = button(p, 216, 258, 93, 54, Kind::Plain, "light", "Light", []() {
        helix::toggle_lights(helix::home_light_button_targets(), "MultiAce UI");
        kick();
    });
    const Btn dry = button(p, 317, 258, 93, 54, Kind::Plain, "dry", "Dry", []() {
        if (const UnitView* u = main_unit())
            nav.unit = u->index;
        nav.fil = Fil::Dry;
        go(PanelId::Filament);
    });
    h.refresh = [=]() {
        const UnitView* u = main_unit();
        set(word, M.status);
        set(clock, M.clock);
        const std::string rows[3][2] = {
            {"Bed", deg(M.bed)},
            {M.has_chamber ? "Chamber" : "", M.has_chamber ? deg(M.chamber) : ""},
            {u && u->has_humidity ? "Humidity" : "",
             u && u->has_humidity ? std::to_string(int(u->humidity + .5f)) + "%" : ""}};
        for (int i = 0; i < 3; ++i) {
            set(kn[i], rows[i][0]);
            set(kv[i], rows[i][1]);
        }
        art_set(art, art_of(u));
        names->refresh(u);
        for (const HeadCard& c1 : *heads)
            c1.refresh();
        const PrintHistoryJob* j = last_job();
        *file = j ? j->filename : "";
        const bool own = !stock::ready();
        set(l1, j && own ? "Print again" : "Print a file");
        set(l2, j ? (own ? "" : "Last: ") + title_of(j->filename) : "Choose from the printer");
        const std::string img = last_picture(j, 38);
        set_thumb(pic, img);
        show(shade, !img.empty());
        show(glyph_files, img.empty());
        paint(light, M.lit ? Kind::Go : Kind::Plain);
        enable(dry, u && u->can_dry);
    };
}

void build_printing(Host& h) {
    lv_obj_t* p = h.root;
    lv_obj_t* art = art_create(p, Art::Printing, 8, 8, 192, 304);
    lv_obj_t* pic = thumb(p, 8 + 66, 8 + 252, 50);
    constexpr int x = 208, w = 202;
    lv_obj_t* title = text(p, x, 8, w, &archivo_m_14, c::fg2, "");
    lv_obj_t* pct = text(p, x - 2, 27, 92, &archivo_b_44, c::fg, "");
    lv_obj_t* sign = text(p, x, same_line(27, archivo_b_44, archivo_b_24), 30, &archivo_b_24, c::fg,
                         "%");
    lv_obj_t* left = text(p, x + 88, 32, w - 88, &archivo_b_17, c::fg, "", LV_TEXT_ALIGN_RIGHT);
    lv_obj_t* when = text(p, x + 80, 53, w - 80, &archivo_m_13, c::mu, "", LV_TEXT_ALIGN_RIGHT);
    const Bar b = bar(p, x, 80, w);
    lv_obj_t* layer = text(p, x, 97, 134, &archivo_m_13, c::mu, "");
    lv_obj_t* bed = text(p, x + 134, 97, w - 134, &archivo_m_13, c::mu, "", LV_TEXT_ALIGN_RIGHT);
    auto heads = std::make_shared<std::array<HeadCard, 4>>();
    for (int i = 0; i < 4; ++i)
        (*heads)[i].build(p, i, x + (i % 2) * 104, 122 + (i / 2) * 56, 98, 50);
    const Btn pause = button(p, x, 258, 98, 54, Kind::Go, "pause", "Pause",
                             []() { call_stock("on_print_control_primary"); });
    const Btn play = button(p, x, 258, 98, 54, Kind::Go, "play", "Resume",
                            []() { call_stock("on_print_control_primary"); });
    lv_obj_add_flag(art, LV_OBJ_FLAG_CLICKABLE);
    on_click(art, stock::show_print);
    button(p, x + 106, 258, 44, 54, Kind::Plain, "adj", "", []() {
        if (stock::ready())
            return stock::open(stock::Page::Control);
        get_print_tune_overlay().show(screen(), get_moonraker_api(), get_printer_state());
    });
    button(p, x + 158, 258, 44, 54, Kind::Stop, "stop", "", stop_print);
    h.refresh = [=]() {
        const UnitView* u = main_unit();
        ArtState a = art_of(u);
        for (int i = 0; i < 4; ++i)
            a.head[i] = M.heads[i].slot.in_head ? M.heads[i].slot.col : kNoSpool;
        a.active = M.active;
        a.carriage = M.carriage;
        a.moving = M.state == PrintState::Printing;
        a.phase = art_get(art).phase;
        art_set(art, a);
        set_thumb(pic, M.thumb);
        set(title, title_of(M.job));
        const std::string n = std::to_string(M.pct);
        set(pct, n);
        lv_point_t sz;
        lv_text_get_size(&sz, n.c_str(), &archivo_b_44, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
        if (lv_obj_get_style_x(sign, LV_PART_MAIN) != x + sz.x + 1)
            lv_obj_set_x(sign, x + sz.x + 1);
        const bool prep = M.state == PrintState::Preparing;
        set(left, prep ? "Preparing" : M.paused ? "Paused" : M.left_s > 0 ? hours(M.left_s) : "");
        set(when, prep || M.left_s <= 0 ? ""
                                        : (M.paused ? hours(M.left_s) + " left"
                                                    : "left, ready " + ready_at(M.left_s)));
        b.set(M.pct / 100.f);
        set(layer, M.layers > 0 ? "Layer " + std::to_string(M.layer) + " of " +
                                      std::to_string(M.layers)
                                : "");
        set(bed, "Bed " + deg(M.bed));
        for (const HeadCard& c1 : *heads)
            c1.refresh();
        show(pause.o, !M.paused);
        show(play.o, M.paused);
    };
    h.tick = [art]() {
        ArtState a = art_get(art);
        if (!a.moving)
            return;
        a.phase = phase;
        a.carriage = M.carriage;
        art_set(art, a);
    };
}

// ---- Filament ----

void build_units(Host& h) {
    lv_obj_t* p = h.root;
    const int n = std::min<int>(4, static_cast<int>(M.units.size()));
    text(p, 12, 13, 200, &archivo_b_17, c::fg, "Filament");
    text(p, 210, 15, 198, &archivo_m_13, c::mu,
         std::to_string(n) + " units, " + std::to_string(n * 4) + " slots", LV_TEXT_ALIGN_RIGHT);
    struct Tile {
        int index;
        lv_obj_t *art, *name, *env;
    };
    auto tiles = std::make_shared<std::vector<Tile>>();
    const int top = 46, th = n < 3 ? 266 : 129;
    for (int i = 0; i < n; ++i) {
        const bool wide = n == 3 && i == 2;
        const int x = 8 + (i % 2) * 205, y = top + (i / 2) * 137, w = wide ? 402 : 197;
        const int id = M.units[i].index;
        lv_obj_t* a = art_create(p, Art::UnitTile, x, y, w, th);
        lv_obj_add_flag(a, LV_OBJ_FLAG_CLICKABLE);
        on_click(a, [id]() {
            nav.unit = id;
            nav.slot = -1;
            nav.fil = Fil::Unit;
            kick();
        });
        const int ty = y + th - (n < 3 ? 34 : 23);
        tiles->push_back({id, a, text(p, x + 12, ty, 80, &archivo_b_14, c::fg, ""),
                          text(p, x + w - 112, ty + 1, 100, &archivo_m_13, c::stage_mu, "",
                               LV_TEXT_ALIGN_RIGHT)});
    }
    h.refresh = [tiles]() {
        for (const Tile& t : *tiles)
            if (const UnitView* u = unit_by(t.index)) {
                ArtState a = art_of(u);
                a.heat = u->drying;
                art_set(t.art, a);
                set(t.name, u->name);
                set(t.env, climate(*u));
            }
    };
}

void pick_default_slot(const UnitView& u) {
    if (M.unit_of(nav.slot) == &u)
        return;
    nav.slot = u.slots[0].global;
    for (const SlotView& s : u.slots)
        if (s.in_head) {
            nav.slot = s.global;
            break;
        }
}

/// Load / Unload / Read tag / Edit under a unit; shared by both looks.
struct SlotActions {
    Btn load_b, unload_b, tag_b, edit_b;
    void build(lv_obj_t* p, int x, int y, int w, int h, bool words) {
        const int ew = words ? (w - 24) / 4 : 46, bw = (w - 24 - ew) / 3;
        load_b = button(p, x, y, bw, h, Kind::Plain, "down", "Load", []() { load(nav.slot); });
        unload_b = button(p, x + bw + 8, y, bw, h, Kind::Plain, "up", "Unload",
                          []() { unload(nav.slot); });
        tag_b = button(p, x + 2 * (bw + 8), y, bw, h, Kind::Plain, "tag", "Read tag",
                       []() { read_tag(nav.slot); });
        edit_b = button(p, x + 3 * (bw + 8), y, ew, h, Kind::Plain, "edit", words ? "Edit" : "",
                        []() { edit_slot(nav.slot); });
    }
    void refresh(const SlotView& s) const {
        const bool idle = !ams_action_holds_system(M.action) && (!M.holds || M.paused);
        paint(load_b, s.in_head ? Kind::Plain : Kind::Go);
        paint(unload_b, s.in_head ? Kind::Go : Kind::Plain);
        // enable() repaints with the stored kind, so it is told the kind in use.
        Btn l = load_b, u = unload_b;
        l.kind = s.in_head ? Kind::Plain : Kind::Go;
        u.kind = s.in_head ? Kind::Go : Kind::Plain;
        off(l, idle && s.col >= 0 && !s.in_head);
        off(u, idle && s.in_head);
        off(tag_b, idle && M.ace);
    }
    static void off(const Btn& b, bool on) {
        lv_obj_set_state(b.o, LV_STATE_DISABLED, on); // force enable() to paint
        enable(b, on);
    }
};

void build_unit(Host& h) {
    lv_obj_t* p = h.root;
    const bool many = M.units.size() > 1;
    lv_obj_t* art = art_create(p, Art::Unit, 8, 8, 402, 200);
    const int nx = many ? 48 : 22;
    lv_obj_t* name = text(p, nx, 18, 130 - nx, &archivo_b_17, c::fg, "");
    lv_obj_t* model = text(p, nx, 38, 130 - nx, &archivo_m_13, c::stage_mu, "");
    if (many) {
        glyph(p, 18, 25, "back", c::fg);
        lv_obj_t* hit = box(p, 8, 8, 122, 52);
        on_click(hit, []() {
            nav.fil = Fil::Auto;
            nav.unit = -1;
            kick();
        });
    }
    lv_obj_t* kn[2] = {text(p, 22, 74, 60, &archivo_m_13, c::stage_mu, "Inside"),
                       text(p, 22, 92, 60, &archivo_m_13, c::stage_mu, "Humidity")};
    lv_obj_t* kv[2] = {text(p, 78, 74, 40, &archivo_b_13, c::fg, "", LV_TEXT_ALIGN_RIGHT),
                       text(p, 78, 92, 40, &archivo_b_13, c::fg, "", LV_TEXT_ALIGN_RIGHT)};
    const Btn dry = button(p, 18, 150, 100, 48, Kind::Plain, "dry", "Dry", []() {
        nav.fil = Fil::Dry;
        kick();
    });
    auto names = std::make_shared<SlotNames>();
    names->build(p, 130, 21 + 127, 274);
    std::array<lv_obj_t*, 4> frames{};
    for (int i = 0; i < 4; ++i) {
        frames[i] = box(p, 130 + bay_x(i, 274) - 31, 45, 62, 142);
        lv_obj_set_style_radius(frames[i], 10, 0);
        on_click(frames[i], [i]() {
            if (const UnitView* u = unit_by(nav.unit))
                nav.slot = u->slots[i].global;
            kick();
        });
    }
    lv_obj_t* card = box(p, 8, 216, 402, 96, c::card, 12);
    lv_obj_t* sw = box(card, 12, 7, 10, 28, c::raise, 5);
    lv_obj_t* what = text(card, 30, 10, 168, &archivo_b_17, c::fg, "");
    lv_obj_t* brand = text(card, 200, 13, 84, &archivo_m_13, c::mu, "");
    lv_obj_t* where = text(card, 276, 12, 116, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_RIGHT);
    auto acts = std::make_shared<SlotActions>();
    acts->build(card, 8, 40, 386, 48, false);
    h.refresh = [=]() {
        const UnitView* u = unit_by(nav.unit);
        if (!u)
            return;
        pick_default_slot(*u);
        ArtState a = art_of(u);
        a.heat = u->drying;
        a.phase = art_get(art).phase;
        art_set(art, a);
        set(name, u->name);
        set(model, u->connected ? u->model : "Offline");
        for (int i = 0; i < 2; ++i)
            show(kn[i], i ? u->has_humidity : u->has_env);
        set(kv[0], u->has_env ? deg(int(u->temp + .5f)) : "");
        set(kv[1], u->has_humidity ? std::to_string(int(u->humidity + .5f)) + "%" : "");
        show(dry.o, u->can_dry);
        paint(dry, u->drying ? Kind::Go : Kind::Plain);
        names->refresh(u);
        for (int i = 0; i < 4; ++i) {
            const SlotView& s = u->slots[i];
            const bool on = s.global == nav.slot;
            outline(frames[i], on, 3);
            if (!on)
                continue;
            swatch(sw, s.col);
            set(what, material_of(s) + (s.col >= 0 && !s.colour.empty() ? " " + s.colour : ""));
            set(brand, s.brand);
            set(where, s.in_head && s.head >= 0 ? "In toolhead " + std::to_string(s.head + 1)
                       : s.head >= 0            ? "For toolhead " + std::to_string(s.head + 1)
                                                : "");
            acts->refresh(s);
        }
    };
}

void build_moving(Host& h) {
    lv_obj_t* p = h.root;
    lv_obj_t* art = art_create(p, Art::Loading, 8, 8, 176, 304);
    constexpr int x = 194, w = 216;
    lv_obj_t* title = text(p, x, 10, w, &archivo_b_17, c::fg, "");
    lv_obj_t* route = text(p, x, 32, w, &archivo_m_13, c::mu, "");
    struct Step {
        lv_obj_t *dot, *tick, *label;
    };
    auto steps = std::make_shared<std::array<Step, 3>>();
    const int ys[3] = {64, 104, 176};
    for (int i = 0; i < 3; ++i) {
        lv_obj_t* d = box(p, x, ys[i], 22, 22, c::bg, 11);
        lv_obj_set_style_border_opa(d, LV_OPA_COVER, 0);
        lv_obj_t* t = glyph(d, 0, 0, "ok", 0x0c2413, 16);
        lv_obj_center(t);
        (*steps)[i] = {d, t, text(p, x + 32, ys[i] + 2, w - 32, &archivo_b_15, c::mu, "")};
    }
    const Bar b = bar(p, x + 32, 133, w - 32);
    lv_obj_t* back_bar = lv_obj_get_parent(b.fill);
    lv_obj_t* metres = text(p, x + 32, 148, w - 32, &archivo_m_13, c::mu, "");
    const Btn cancel = button(p, x, 264, w, 48, Kind::Plain, nullptr, "Cancel", []() {
        if (AmsBackend* be = backend())
            check(be->cancel());
    });
    h.refresh = [=]() {
        const bool out = M.action == AmsAction::UNLOADING || M.action == AmsAction::CUTTING ||
                         M.action == AmsAction::FORMING_TIP;
        const SlotView* s = M.slot(M.work_slot);
        const UnitView* u = M.unit_of(M.work_slot);
        const int local = s && u ? s->global - u->slots[0].global : 0;
        const int head = s ? s->head : M.work_slot;
        const HeadView* hv = head >= 0 && head < 4 ? &M.heads[head] : nullptr;
        const std::string mat = s && !s->material.empty() ? s->material : "filament";
        set(title, (out ? "Unloading " : "Loading ") + mat);
        set(route, (u ? u->name + ", slot " + std::to_string(local + 1) : std::string("Feeder")) +
                       (hv ? (out ? " from T" : " to T") + std::to_string(head + 1) : ""));
        const int now = M.action == AmsAction::HEATING ? 0 : M.action == AmsAction::PURGING ? 2 : 1;
        const std::string words[3] = {
            hv ? (now ? "Nozzle hot, " + deg(hv->now)
                      : "Heating, " + deg(hv->now) + (hv->goal ? " of " + deg(hv->goal) : ""))
               : "Heating",
            out ? "Pulling back" : "Feeding", out ? "Done" : "Push into nozzle"};
        for (int i = 0; i < 3; ++i) {
            const Step& st = (*steps)[i];
            const bool done = i < now, on = i == now;
            set(st.label, words[i]);
            set_col(st.label, on ? c::fg : done ? c::fg2 : c::mu);
            lv_obj_set_style_bg_color(st.dot, lv_color_hex(done ? c::ok : c::bg), 0);
            lv_obj_set_style_border_width(st.dot, done ? 0 : on ? 5 : 2, 0);
            lv_obj_set_style_border_color(st.dot, lv_color_hex(on ? c::amber : 0x55585b), 0);
            show(st.tick, done);
        }
        const bool known = M.tube_mm > 0;
        const float part = known ? float(M.fed_mm) / float(M.tube_mm) : now == 2 ? 1.f : .5f;
        show(back_bar, known && now == 1);
        char buf[40];
        std::snprintf(buf, sizeof buf, "%.1f of %.1f m", M.fed_mm / 1000.0, M.tube_mm / 1000.0);
        set(metres, known && now == 1 ? buf : "");
        b.set(part);
        AmsBackend* be = backend();
        show(cancel.o, be && be->can_cancel_operation());
        ArtState a = art_of(u);
        a.slot = local;
        a.go = local;
        a.fill = now == 0 ? 0 : std::clamp(int(part * 1000), 0, 1000);
        a.heat = hv && hv->now > 150;
        a.moving = now == 1;
        a.phase = art_get(art).phase;
        art_set(art, a);
    };
    h.tick = [art]() {
        ArtState a = art_get(art);
        if (a.moving) {
            a.phase = phase;
            art_set(art, a);
        }
    };
}

void build_dry(Host& h) {
    lv_obj_t* p = h.root;
    if (const UnitView* u0 = unit_by(nav.unit); u0 && u0->drying)
        nav.dry_c = int(u0->dry_goal + .5f);
    back(p, 8, 8, []() {
        nav.fil = M.units.size() > 1 ? Fil::Unit : Fil::Auto;
        kick();
    });
    lv_obj_t* title = text(p, 66, 20, 170, &archivo_b_17, c::fg, "");
    lv_obj_t* hum = text(p, 236, 21, 168, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_RIGHT);
    lv_obj_t* art = art_create(p, Art::Dry, 8, 60, 402, 128);
    text(p, 22, 72, 60, &archivo_m_13, c::stage_mu, "Now");
    lv_obj_t* now = text(p, 22, 88, 70, &archivo_b_22, c::fg, "");
    text(p, 330, 72, 66, &archivo_m_13, c::stage_mu, "Goal", LV_TEXT_ALIGN_RIGHT);
    lv_obj_t* goal = text(p, 326, 88, 70, &archivo_b_22, c::amber, "", LV_TEXT_ALIGN_RIGHT);
    auto dryer_info = []() {
        AmsBackend* b = backend();
        IDryer* d = b ? b->as<IDryer>() : nullptr;
        return d ? d->get_dryer_info(nav.unit) : DryerInfo{};
    };
    auto st = std::make_shared<std::array<Stepper, 2>>();
    const auto temp_step = [dryer_info](int by) {
        const DryerInfo d = dryer_info();
        nav.dry_c = std::clamp(nav.dry_c + by, int(d.min_temp_c), int(d.max_temp_c));
        kick();
    };
    const auto time_step = [dryer_info](int by) {
        nav.dry_h = std::clamp(nav.dry_h + by, 1, std::max(1, dryer_info().max_duration_min / 60));
        kick();
    };
    (*st)[0].build(p, 8, 196, 197, 56, &archivo_b_24, "Temperature", [=]() { temp_step(-5); },
                   [=]() { temp_step(5); });
    (*st)[1].build(p, 213, 196, 197, 56, &archivo_b_24, "Time", [=]() { time_step(-1); },
                   [=]() { time_step(1); });
    const auto run = [](bool on) {
        AmsBackend* b = backend();
        if (IDryer* d = b ? b->as<IDryer>() : nullptr)
            check(on ? d->start_drying(float(nav.dry_c), nav.dry_h * 60, -1, nav.unit)
                     : d->stop_drying(nav.unit));
    };
    const Btn start = button(p, 8, 264, 402, 48, Kind::Go, nullptr, "Start drying",
                             [=]() { run(true); });
    const Btn stop = button(p, 8, 264, 402, 48, Kind::Stop, nullptr, "Stop drying",
                            [=]() { run(false); });
    h.refresh = [=]() {
        const UnitView* u = unit_by(nav.unit);
        if (!u)
            return;
        set(title, "Dry " + u->name);
        set(hum, u->drying && u->dry_left > 0 ? hours(u->dry_left * 60) + " left"
                 : u->has_humidity ? "Humidity " + std::to_string(int(u->humidity + .5f)) + "%"
                                   : "");
        set(now, u->has_env ? deg(int(u->temp + .5f)) : "");
        set(goal, deg(u->drying ? int(u->dry_goal + .5f) : nav.dry_c));
        set((*st)[0].value, deg(nav.dry_c));
        set((*st)[1].value, std::to_string(nav.dry_h) + " h");
        show(start.o, !u->drying);
        show(stop.o, u->drying);
        ArtState a = art_of(u);
        a.heat = u->drying;
        a.phase = art_get(art).phase;
        art_set(art, a);
    };
    h.tick = [art]() {
        ArtState a = art_get(art);
        if (a.heat && phase % 4 == 0) {
            a.phase = phase;
            art_set(art, a);
        }
    };
}

void build_tag(Host& h) {
    lv_obj_t* p = h.root;
    const auto leave = []() {
        nav.fil = Fil::Unit;
        kick();
    };
    back(p, 8, 8, leave);
    lv_obj_t* title = text(p, 66, 20, 300, &archivo_b_17, c::fg, "");
    lv_obj_t* art = art_create(p, Art::Spool, 8, 60, 150, 196);
    lv_obj_t* tick = glyph(p, 168, 61, "ok", c::ok);
    lv_obj_t* word = text(p, 198, 65, 210, &archivo_b_14, c::ok, "");
    std::array<lv_obj_t*, 5> kn{}, kv{};
    static constexpr const char* names[5] = {"Material", "Brand", "Colour", "Nozzle", "Spool"};
    for (int i = 0; i < 5; ++i) {
        const int y = 92 + i * 33;
        kn[i] = text(p, 170, y, 80, &archivo_m_15, c::mu, names[i]);
        kv[i] = text(p, 246, y, 160, &archivo_b_15, c::fg, "", LV_TEXT_ALIGN_RIGHT);
        box(p, 168, y + 24, 242, 1, c::line);
    }
    button(p, 8, 264, 130, 48, Kind::Plain, "tag", "Read again", []() { read_tag(nav.slot); });
    button(p, 146, 264, 126, 48, Kind::Plain, "edit", "Edit", []() { edit_slot(nav.slot); });
    button(p, 280, 264, 130, 48, Kind::Go, nullptr, "Done", leave);
    h.refresh = [=]() {
        const SlotView* s = M.slot(nav.slot);
        const UnitView* u = M.unit_of(nav.slot);
        AmsBackend* b = backend();
        if (!s || !u || !b)
            return;
        const int local = s->global - u->slots[0].global;
        set(title, u->name + ", slot " + std::to_string(local + 1));
        const auto t = b->tag_reading(nav.slot);
        const bool waiting = nav.tag_asked && !t && lv_tick_elaps(nav.tag_at) < 20000;
        set(word, t ? "Tag read" : waiting ? "Reading the tag" : "No tag on this spool");
        set_col(word, t ? c::ok : c::fg2);
        show(tick, t.has_value());
        if (lv_obj_get_style_x(word, LV_PART_MAIN) != (t ? 198 : 170))
            lv_obj_set_x(word, t ? 198 : 170);
        std::string v[5] = {material_of(*s), s->brand, s->colour, "", ""};
        if (t) {
            if (t->product_name)
                v[0] = *t->product_name;
            else if (t->material)
                v[0] = *t->material;
            if (t->brand)
                v[1] = *t->brand;
            if (t->nozzle_temp_min && t->nozzle_temp_max)
                v[3] = std::to_string(*t->nozzle_temp_min) + " to " + deg(*t->nozzle_temp_max);
            if (t->total_weight_g)
                v[4] = std::to_string(int(*t->total_weight_g + .5f)) + " g";
        }
        for (int i = 0; i < 5; ++i)
            set(kv[i], v[i].empty() ? "Not known" : v[i]);
        ArtState a = art_of(u);
        a.slot = local;
        art_set(art, a);
    };
}

/// The slot of the fault shown: the head it names, else the one the printer worked on.
int fault_slot() {
    return nav.fault_head >= 0 ? M.heads[nav.fault_head].slot.global : M.work_slot;
}

void build_fault(Host& h) {
    lv_obj_t* p = h.root;
    lv_obj_t* art = art_create(p, Art::Fault, 8, 8, 140, 304);
    constexpr int x = 158, w = 252;
    glyph(p, x, 10, "warn", c::bad);
    lv_obj_t* title = text(p, x + 32, 13, w - 32, &archivo_b_17, c::bad, "");
    lv_obj_t* where = text(p, x, 42, w, &archivo_m_14, c::fg2, "");
    lv_obj_t* card = box(p, x, 68, w, 132, c::card, 12);
    lv_obj_t* why = text(card, 12, 10, w - 24, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_LEFT, 6);
    const Btn again_b = button(p, x, 208, w, 48, Kind::Go, nullptr, "Try again",
                               []() { load(fault_slot()); });
    const Btn un = button(p, x, 264, 122, 48, Kind::Plain, nullptr, "Unload",
                          []() { unload(fault_slot()); });
    const Btn stop = button(p, x + 130, 264, 122, 48, Kind::Stop, nullptr, "Stop print", stop_print);
    const Btn close = button(p, x + 130, 264, 122, 48, Kind::Plain, nullptr, "Close", []() {
        nav.fault_text.clear();
        nav.fault_closed = true;
        if (AmsBackend* b = backend(); b && M.fault)
            b->clear_fault(fault_slot());
        kick();
    });
    h.refresh = [=]() {
        const int slot = fault_slot();
        const SlotView* s = M.slot(slot);
        const UnitView* u = M.unit_of(slot);
        set(title, nav.fault_text.empty() || nav.fault_title.empty() ? "Filament problem"
                                                                     : nav.fault_title);
        std::string at = u && s ? u->name + ", slot " +
                                      std::to_string(s->global - u->slots[0].global + 1) + ". "
                                : "";
        set(where, at + (M.paused ? "The print is paused." : ""));
        set(why, nav.fault_text.empty() ? M.fault_text : nav.fault_text);
        show(stop.o, M.holds);
        show(close.o, !M.holds);
        enable(again_b, s && s->col >= 0);
        enable(un, s != nullptr);
        ArtState a;
        a.col[0] = s ? s->col : kNoSpool;
        a.fill = 520;
        a.phase = art_get(art).phase;
        art_set(art, a);
    };
    h.tick = [art]() {
        if (phase % 3)
            return;
        ArtState a = art_get(art);
        a.phase = phase;
        art_set(art, a);
    };
}

// ---- Heat ----

void heat_to(int which, int v) {
    if (auto* t = get_temperature_controller()) {
        if (which == 4)
            t->set_target(HeaterType::Bed, v);
        else
            t->set_target(which ? "extruder" + std::to_string(which) : "extruder", v);
    }
    kick();
}

void build_heat(Host& h) {
    lv_obj_t* p = h.root;
    struct Col {
        lv_obj_t *art, *now, *goal, *dot, *name;
    };
    auto cols = std::make_shared<std::array<Col, 4>>();
    const auto pick = [](int i) {
        nav.temp = i;
        nav.temp_goal = i == 4 ? M.bed_goal : M.heads[i].goal;
        kick();
    };
    for (int i = 0; i < 4; ++i) {
        const int x = 8 + i * 102;
        lv_obj_t* a = art_create(p, Art::Head, x, 8, 96, 226);
        lv_obj_add_flag(a, LV_OBJ_FLAG_CLICKABLE);
        on_click(a, [=]() { pick(i); });
        (*cols)[i] = {a, text(p, x, 158, 96, &archivo_b_26, c::fg, "", LV_TEXT_ALIGN_CENTER),
                      text(p, x, 187, 96, &archivo_m_13, c::stage_mu, "", LV_TEXT_ALIGN_CENTER),
                      box(p, x + 9, 211, 10, 10, c::raise, 5),
                      text(p, x + 24, 207, 70, &archivo_b_14, c::fg, "")};
    }
    lv_obj_t* bed = box(p, 8, 242, 129, 70, c::raise, 9);
    lv_obj_set_style_bg_color(bed, lv_color_hex(0x4a4e53), LV_STATE_PRESSED);
    on_click(bed, [=]() { pick(4); });
    text(bed, 12, 14, 60, &archivo_m_13, c::mu, "Bed");
    lv_obj_t* bnow = text(bed, 12, 32, 60, &archivo_b_18, c::fg, "");
    lv_obj_t* bgoal = text(bed, 56, 35, 64, &archivo_m_13, c::mu, "", LV_TEXT_ALIGN_RIGHT);
    lv_obj_t* ch = box(p, 145, 242, 128, 70, c::card, 9);
    text(ch, 12, 14, 90, &archivo_m_13, c::mu, "Chamber");
    lv_obj_t* cnow = text(ch, 12, 32, 90, &archivo_b_18, c::fg, "");
    const Btn off = button(p, 281, 242, 129, 70, Kind::Stop, nullptr, "All heat off", []() {
        for (int i = 0; i < 5; ++i)
            heat_to(i, 0);
    });
    h.refresh = [=]() {
        for (int i = 0; i < 4; ++i) {
            const HeadView& hv = M.heads[i];
            const Col& k = (*cols)[i];
            ArtState a;
            a.heat = hv.goal > 0;
            art_set(k.art, a);
            set(k.now, deg(hv.now));
            set_col(k.now, hv.goal > 0 ? c::amber : c::fg);
            set(k.goal, hv.goal > 0 ? "Goal " + deg(hv.goal) : "Off");
            swatch(k.dot, hv.slot.in_head ? hv.slot.col : -1);
            set(k.name, head_name(hv, i));
        }
        set(bnow, deg(M.bed));
        set(bgoal, M.bed_goal > 0 ? "Goal " + deg(M.bed_goal) : "Off");
        set(cnow, M.has_chamber ? deg(M.chamber) : "No sensor");
        enable(off, !M.holds);
    };
}

void build_temp(Host& h) {
    lv_obj_t* p = h.root;
    const int which = nav.temp;
    const bool is_bed = which == 4;
    back(p, 8, 8, []() {
        nav.temp = -1;
        kick();
    });
    text(p, 66, 20, 180, &archivo_b_17, c::fg,
         is_bed ? "Bed" : "Toolhead " + std::to_string(which + 1));
    lv_obj_t* now = text(p, 250, 21, 154, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_RIGHT);
    lv_obj_t* art = is_bed ? nullptr : art_create(p, Art::HeadTall, 8, 60, 112, 196);
    const int x = is_bed ? 8 : 128, w = 410 - x;
    const int max = is_bed ? 110 : 300;
    auto st = std::make_shared<Stepper>();
    st->build(p, x, 60, w, 92, &archivo_b_44, "Goal",
              [=]() {
                  nav.temp_goal = std::clamp(nav.temp_goal - 5, 0, max);
                  kick();
              },
              [=]() {
                  nav.temp_goal = std::clamp(nav.temp_goal + 5, 0, max);
                  kick();
              });
    struct Preset {
        const char* name;
        int nozzle, bed;
    };
    static constexpr Preset presets[3] = {{"PLA", 220, 60}, {"PETG", 245, 75}, {"ABS", 260, 100}};
    auto btns = std::make_shared<std::array<Btn, 3>>();
    const int bw = (w - 16) / 3;
    for (int i = 0; i < 3; ++i) {
        const int v = is_bed ? presets[i].bed : presets[i].nozzle;
        (*btns)[i] = button(p, x + i * (bw + 8), 160, bw, 52, Kind::Plain, nullptr,
                            std::string(presets[i].name) + " " + deg(v), [v]() {
                                nav.temp_goal = v;
                                kick();
                            });
    }
    lv_obj_t* note = text(p, x + 2, 222, w - 4, &archivo_m_13, c::mu, "");
    button(p, 8, 264, 130, 48, Kind::Plain, nullptr, "Heat off", [which]() {
        heat_to(which, 0);
        nav.temp = -1;
    });
    const Btn go_b = button(p, 146, 264, 264, 48, Kind::Go, nullptr, "Heat", [which]() {
        heat_to(which, nav.temp_goal);
        nav.temp = -1;
    });
    h.refresh = [=]() {
        const int t = is_bed ? M.bed : M.heads[which].now;
        set(now, "Now " + deg(t));
        lv_obj_set_style_text_font(st->value, nav.temp_goal ? &archivo_b_44 : &archivo_b_28, 0);
        set(st->value, nav.temp_goal ? deg(nav.temp_goal) : "Off");
        for (int i = 0; i < 3; ++i)
            outline((*btns)[i].o,
                    nav.temp_goal == (is_bed ? presets[i].bed : presets[i].nozzle));
        set(go_b.label, nav.temp_goal ? "Heat to " + deg(nav.temp_goal) : "Choose a temperature");
        enable(go_b, nav.temp_goal > 0);
        const SlotView* s = is_bed ? nullptr : &M.heads[which].slot;
        set(note, s && s->in_head && !s->material.empty()
                      ? s->material + " is loaded in this toolhead."
                      : "");
        if (art) {
            ArtState a;
            a.heat = M.heads[which].goal > 0;
            art_set(art, a);
        }
    };
}

// ---- More ----

void save_look(bool b) {
    look_b = b;
    if (Config* cfg = Config::get_instance()) {
        cfg->set<std::string>(kLookKey, b ? "spools" : "machine");
        cfg->save();
    }
    go(PanelId::Home);
}

/// "Eastern (-5:00)", or what the clock shows when none was picked.
std::string zone_name() {
    auto& d = DisplaySettingsManager::instance();
    if (d.get_timezone().empty())
        return "From the printer. Tap to choose.";
    const std::string all = DisplaySettingsManager::get_timezone_options();
    size_t at = 0;
    for (int i = d.get_timezone_index(); i > 0 && at != std::string::npos; --i)
        at = all.find('\n', at) == std::string::npos ? at : all.find('\n', at) + 1;
    return all.substr(at, all.find('\n', at) - at);
}

/// A wheel with every zone over the whole page.
void pick_zone() {
    lv_obj_t* o = box(lv_layer_top(), 0, 0, 480, H, c::bg);
    lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE);
    text(o, 20, 16, 440, &archivo_b_20, c::fg, "Time zone");
    lv_obj_t* w = lv_roller_create(o);
    std::string all = DisplaySettingsManager::get_timezone_options();
    if (DisplaySettingsManager::kSystemTimezoneAvailable)
        all.replace(0, all.find('\n'), "From the printer");
    lv_roller_set_options(w, all.c_str(), LV_ROLLER_MODE_NORMAL);
    lv_obj_set_style_text_font(w, &archivo_m_18, 0);
    lv_obj_set_style_text_color(w, lv_color_hex(c::mu), 0);
    lv_obj_set_style_text_line_space(w, 14, 0);
    lv_obj_set_style_bg_color(w, lv_color_hex(c::card), 0);
    lv_obj_set_style_bg_opa(w, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(w, 0, 0);
    lv_obj_set_style_radius(w, 12, 0);
    lv_obj_set_style_bg_color(w, lv_color_hex(c::raise), LV_PART_SELECTED);
    lv_obj_set_style_bg_opa(w, LV_OPA_COVER, LV_PART_SELECTED);
    lv_obj_set_style_text_color(w, lv_color_hex(c::fg), LV_PART_SELECTED);
    lv_obj_set_style_text_font(w, &archivo_b_18, LV_PART_SELECTED);
    lv_obj_set_pos(w, 16, 52);
    lv_obj_set_size(w, 448, 188);
    lv_roller_set_selected(w, DisplaySettingsManager::instance().get_timezone_index(),
                           LV_ANIM_OFF);
    button(o, 16, 254, 218, 54, Kind::Plain, nullptr, "Cancel", [o]() { lv_obj_delete_async(o); });
    button(o, 246, 254, 218, 54, Kind::Go, nullptr, "Save", [o, w]() {
        DisplaySettingsManager::instance().set_timezone_by_index(lv_roller_get_selected(w));
        lv_obj_delete_async(o);
    });
}

/// Who made it and under which licence (GPL-3.0, section 5 d).
void show_about() {
    std::string v;
    const char* data = std::getenv("HELIX_DATA_DIR");
    std::ifstream(std::string(data ? data : ".") + "/VERSION") >> v;
    lv_obj_t* o = box(lv_layer_top(), 0, 0, 480, H, c::bg);
    lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE);
    text(o, 20, 16, 440, &archivo_b_20, c::fg, "MultiAce Pro screen " + v);
    text(o, 20, 48, 440, &archivo_m_14, c::fg2,
         "Copyright 2026 ARU\u00C9 Design. Based on HelixScreen, copyright 2025-2026 356C LLC "
         "and contributors, with changes.\n\n"
         "Free software under the GNU General Public License, version 3. You may share and change "
         "it under that licence. There is no warranty.\n\n"
         "Source code and all licences:\ngithub.com/ArueDesign/MultiAcePro\n\n"
         "Not made or supported by Snapmaker or Anycubic.",
         LV_TEXT_ALIGN_LEFT, 12);
    button(o, 16, 254, 448, 54, Kind::Plain, nullptr, "Close", [o]() { lv_obj_delete_async(o); });
}

void ask_stock_screen() {
    helix::ui::ConfirmOptions o;
    helix::ui::modal_confirm(
        "Snapmaker screen",
        "The printer restarts and shows the original screen. You can come back later.",
        ModalSeverity::Warning, "Restart",
        []() {
            M = read_model(); // a print may have started from the computer meanwhile
            std::string why = "Wait until the printer is done.";
            if (busy() || !back_to_stock_screen(&why))
                toast(why);
        },
        o);
}

void build_more(Host& h) {
    lv_obj_t* p = h.root;
    struct Row {
        lv_obj_t *o, *note;
    };
    const auto row = [&](int i, const char* ic, const char* name, const char* note, Fn fn,
                         int x = 8, int w = 402) {
        lv_obj_t* o = box(p, x, 8 + i * 62, w, 55, c::card, 12);
        lv_obj_set_style_bg_color(o, lv_color_hex(c::raise), LV_STATE_PRESSED);
        glyph(o, 18, 14, ic, c::fg2, 28);
        text(o, 64, 8, w - 70, &archivo_b_17, c::fg, name);
        lv_obj_t* n = text(o, 64, 31, w - 70, &archivo_m_13, c::mu, note);
        on_click(o, std::move(fn));
        return Row{o, n};
    };
    const Row look = row(0, "spool", "Look", "", []() { save_look(!look_b); }, 8, 224);
    row(0, "info", "About", "Licence", show_about, 240, 170);
    row(1, "mail", "Messages", "Notes from the printer", []() {
        if (stock::prints())
            toast("Messages open when the print is done.");
        else
            original(stock::Page::Messages, PanelId::Settings);
    });
    row(2, "gear", "Settings", "Network, screen, calibration and updates", []() {
        if (stock::prints())
            toast("Settings open when the print is done.");
        else
            original(stock::Page::Settings, PanelId::Settings);
    });
    const Row zone = row(3, "clock", "Time zone", "", pick_zone);
    row(4, "screen", "Snapmaker screen", "Original Home and Filament too. The printer restarts.", []() {
        if (busy())
            toast("Wait until the printer is done.");
        else
            ask_stock_screen();
    });
    h.refresh = [=]() {
        set(look.note, look_b ? "Spools. Tap to change." : "Machine. Tap to change.");
        set(zone.note, zone_name());
    };
}

// ---- Look B ----

struct Wall {
    lv_obj_t *o = nullptr, *art = nullptr, *frame = nullptr, *a = nullptr, *b = nullptr,
             *no = nullptr;
    void build(lv_obj_t* p, int x, int y, int w, int h, int i, const lv_font_t* f, Fn fn) {
        art = art_create(p, Art::Wall, x, y, w, h);
        lv_obj_t* tag = box(art, 8, 8, 32, 23, 0x0b0b0c, 7);
        no = text(tag, 0, 4, 32, &archivo_b_14, c::fg, "T" + std::to_string(i + 1),
                  LV_TEXT_ALIGN_CENTER);
        const int fh = lv_font_get_line_height(f);
        a = text(art, 10, h - 25 - fh, w - 14, f, c::fg, "");
        b = text(art, 10, h - 24, w - 14, &archivo_m_13, 0xdcddd9, "");
        frame = box(art, 0, 0, w, h);
        lv_obj_set_style_radius(frame, 12, 0);
        lv_obj_add_flag(art, LV_OBJ_FLAG_CLICKABLE);
        on_click(art, std::move(fn));
    }
    void refresh(int slot, int32_t col, const std::string& s1, const std::string& s2,
                 bool on) const {
        ArtState st;
        st.slot = slot;
        st.col[slot] = col;
        art_set(art, st);
        set(a, s1);
        set(b, s2);
        outline(frame, on, 3);
    }
};

void build_b_home(Host& h) {
    lv_obj_t* p = h.root;
    lv_obj_t* word = text(p, 14, 12, 150, &archivo_b_22, c::fg, "");
    lv_obj_t* env = text(p, 160, 16, 180, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_CENTER);
    lv_obj_t* clock = text(p, 366, 16, 100, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_RIGHT);
    auto walls = std::make_shared<std::array<Wall, 4>>();
    for (int i = 0; i < 4; ++i)
        (*walls)[i].build(p, 10 + i * 117, 48, 109, 166, i, &archivo_b_22, [i]() {
            open_slot(M.heads[i].slot.global);
            go(PanelId::Filament);
        });
    const auto big = [&](int i, Kind k, const char* ic, const char* s, Fn fn) {
        Btn b = button(p, 10 + i * 117, 224, 109, 86, k, nullptr, "", std::move(fn));
        lv_obj_set_style_radius(b.o, 12, 0);
        const uint32_t col = k == Kind::Go ? c::on_amber : c::fg;
        glyph(b.o, 40, 16, ic, col, 28);
        text(b.o, 0, 52, 109, &archivo_b_15, col, s, LV_TEXT_ALIGN_CENTER);
    };
    big(0, Kind::Go, "files", "Print", files);
    big(1, Kind::Card, "spool", "Filament", open_unit_of_home);
    big(2, Kind::Card, "adj", "Control", []() {
        nav.temp = -1;
        original(stock::Page::Control, PanelId::Controls);
    });
    big(3, Kind::Card, "more", "More", []() { go(PanelId::Advanced); });
    h.refresh = [=]() {
        const UnitView* u = main_unit();
        set(word, M.status);
        set(env, u ? u->name + "  " + climate(*u) : "");
        set(clock, M.clock);
        for (int i = 0; i < 4; ++i) {
            const HeadView& hv = M.heads[i];
            (*walls)[i].refresh(i, hv.slot.col, material_of(hv.slot), deg(hv.now), false);
        }
    };
}

void build_b_printing(Host& h) {
    lv_obj_t* p = h.root;
    box(p, 10, 10, 148, 148, 0x3b3e40, 12);
    lv_obj_t* pic = thumb(p, 24, 24, 120);
    constexpr int x = 172, w = 296;
    lv_obj_t* title = text(p, x, 12, w, &archivo_m_14, c::fg2, "");
    lv_obj_t* pct = text(p, x - 2, 28, 140, &archivo_b_66, c::fg, "");
    lv_obj_t* sign = text(p, x, same_line(28, archivo_b_66, archivo_b_28), 40, &archivo_b_28, c::fg,
                         "%");
    lv_obj_t* left = text(p, x, 103, 190, &archivo_b_17, c::fg, "");
    lv_obj_t* when = text(p, x, 124, 190, &archivo_m_13, c::mu, "");
    lv_obj_t* layer = text(p, x + 180, 103, w - 180, &archivo_b_17, c::fg, "", LV_TEXT_ALIGN_RIGHT);
    lv_obj_t* lname = text(p, x + 180, 124, w - 180, &archivo_m_13, c::mu, "Layer",
                           LV_TEXT_ALIGN_RIGHT);
    const Bar b = bar(p, x, 148, w);
    auto walls = std::make_shared<std::array<Wall, 4>>();
    for (int i = 0; i < 4; ++i)
        (*walls)[i].build(p, 10 + i * 117, 168, 109, 78, i, &archivo_b_18, [i]() { head_temp(i, M.heads[i].goal); });
    const Btn pause = button(p, 10, 256, 109, 54, Kind::Go, "pause", "Pause",
                             []() { call_stock("on_print_control_primary"); });
    const Btn play = button(p, 10, 256, 109, 54, Kind::Go, "play", "Resume",
                            []() { call_stock("on_print_control_primary"); });
    button(p, 127, 256, 109, 54, Kind::Stop, "stop", "Stop", stop_print);
    lv_obj_add_flag(pic, LV_OBJ_FLAG_CLICKABLE);
    on_click(pic, stock::show_print);
    button(p, 244, 256, 109, 54, Kind::Plain, "adj", "Adjust", []() {
        if (stock::ready())
            return stock::open(stock::Page::Control);
        get_print_tune_overlay().show(screen(), get_moonraker_api(), get_printer_state());
    });
    button(p, 361, 256, 109, 54, Kind::Plain, "more", "More", []() { go(PanelId::Advanced); });
    h.refresh = [=]() {
        set_thumb(pic, M.thumb);
        set(title, title_of(M.job));
        const std::string n = std::to_string(M.pct);
        set(pct, n);
        lv_point_t sz;
        lv_text_get_size(&sz, n.c_str(), &archivo_b_66, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
        if (lv_obj_get_style_x(sign, LV_PART_MAIN) != x + sz.x + 2)
            lv_obj_set_x(sign, x + sz.x + 2);
        set(left, M.state == PrintState::Preparing ? "Preparing"
                  : M.left_s > 0                   ? hours(M.left_s) + " left"
                                                   : "");
        set(when, M.paused ? "Paused" : M.left_s > 0 ? "Ready " + ready_at(M.left_s) : "");
        set(layer, M.layers > 0 ? std::to_string(M.layer) + " / " + std::to_string(M.layers) : "");
        show(lname, M.layers > 0);
        b.set(M.pct / 100.f);
        for (int i = 0; i < 4; ++i) {
            const HeadView& hv = M.heads[i];
            const bool on = i == M.active;
            (*walls)[i].refresh(i, hv.slot.in_head ? hv.slot.col : -1, deg(hv.now),
                                on              ? (M.paused ? "Paused" : "Printing")
                                : hv.goal > 0 ? "Waiting"
                                                : "Not used",
                                on);
        }
        show(pause.o, !M.paused);
        show(play.o, M.paused);
    };
}

void build_b_unit(Host& h) {
    lv_obj_t* p = h.root;
    back(p, 10, 10, []() {
        if (M.units.size() > 1) {
            nav.fil = Fil::Auto;
            nav.unit = -1;
            kick();
        } else {
            go(PanelId::Home);
        }
    });
    lv_obj_t* name = text(p, 68, 22, 150, &archivo_b_17, c::fg, "");
    lv_obj_t* env = text(p, 220, 23, 146, &archivo_m_14, c::fg2, "", LV_TEXT_ALIGN_RIGHT);
    const Btn dry = button(p, 376, 10, 94, 44, Kind::Plain, "dry", "Dry", []() {
        nav.fil = Fil::Dry;
        kick();
    });
    auto walls = std::make_shared<std::array<Wall, 4>>();
    for (int i = 0; i < 4; ++i)
        (*walls)[i].build(p, 10 + i * 117, 64, 109, 180, i, &archivo_b_18, [i]() {
            if (const UnitView* u = unit_by(nav.unit))
                nav.slot = u->slots[i].global;
            kick();
        });
    auto acts = std::make_shared<SlotActions>();
    acts->build(p, 10, 256, 460, 54, true);
    h.refresh = [=]() {
        const UnitView* u = unit_by(nav.unit);
        if (!u)
            return;
        pick_default_slot(*u);
        set(name, u->name);
        set(env, climate(*u));
        show(dry.o, u->can_dry);
        for (int i = 0; i < 4; ++i) {
            const SlotView& s = u->slots[i];
            set((*walls)[i].no, s.head >= 0 ? "T" + std::to_string(s.head + 1)
                                            : std::to_string(i + 1));
            (*walls)[i].refresh(i, s.col, material_of(s), s.brand, s.global == nav.slot);
            if (s.global == nav.slot)
                acts->refresh(s);
        }
    };
}

// ---- hosts ----

/// What the filament page shows now.
std::string filament_key() {
    if (!nav.fault_text.empty() || (M.fault && !nav.fault_closed))
        return "fault";
    if (!M.holds && filament_moves())
        return "moving";
    if (M.units.empty())
        return "none";
    if (nav.fil == Fil::Auto || !unit_by(nav.unit)) {
        if (M.units.size() > 1 && nav.fil == Fil::Auto)
            return "units" + std::to_string(M.units.size());
        nav.unit = M.units.front().index;
    }
    if (nav.fil == Fil::Dry)
        return "dry";
    if (nav.fil == Fil::Tag && M.slot(nav.slot))
        return "tag";
    return std::string("unit") + (M.units.size() > 1 ? "+" : "") + (look_b ? "b" : "");
}

std::string key_of(const Host& h) {
    if (h.id == "home")
        return std::string(M.holds ? "printing" : "home") + (look_b ? "b" : "");
    if (h.id == "filament")
        return filament_key();
    if (h.id == "heat")
        return nav.temp >= 0 ? "temp" + std::to_string(nav.temp) : "heat";
    return h.id;
}

void build_none(Host& h) {
    text(h.root, 20, 150, 378, &archivo_b_17, c::fg2, "Waiting for the printer",
         LV_TEXT_ALIGN_CENTER);
    h.refresh = []() {};
}

void build(Host& h) {
    const std::string& k = h.key;
    h.refresh = h.tick = nullptr;
    lv_obj_clean(h.root);
    if (k == "rail")
        build_rail(h);
    else if (k == "home")
        build_home(h);
    else if (k == "homeb")
        build_b_home(h);
    else if (k == "printing")
        build_printing(h);
    else if (k == "printingb")
        build_b_printing(h);
    else if (k == "fault")
        build_fault(h);
    else if (k == "moving")
        build_moving(h);
    else if (k == "dry")
        build_dry(h);
    else if (k == "tag")
        build_tag(h);
    else if (k.rfind("units", 0) == 0)
        build_units(h);
    else if (k.rfind("unit", 0) == 0)
        k.back() == 'b' ? build_b_unit(h) : build_unit(h);
    else if (k == "heat")
        build_heat(h);
    else if (k.rfind("temp", 0) == 0)
        build_temp(h);
    else if (k == "more")
        build_more(h);
    else
        build_none(h);
}

/// Look B has no menu on its three own pages.
void place_menu() {
    lv_obj_t* bar_o = NavigationManager::instance().navbar();
    if (!bar_o)
        return;
    const PanelId a = active_panel();
    const bool own = a == PanelId::Home ||
                     (a == PanelId::Filament && filament_key().rfind("unit", 0) == 0 &&
                      filament_key().rfind("units", 0) != 0);
    show(bar_o, !(look_b && own));
}

void refresh_all() {
    M = read_model();
    if (!M.fault)
        nav.fault_closed = false;
    if (M.state == PrintState::Printing)
        nav.fault_text.clear(); // the print goes on
    place_menu();
    for (Host* h : hosts) {
        if (!lv_obj_is_visible(h->root))
            continue;
        const std::string k = key_of(*h);
        if (k != h->key) {
            h->key = k;
            build(*h);
        }
        if (h->refresh)
            h->refresh();
    }
}

void on_timer(lv_timer_t*) {
    static int n = 0;
    phase = (phase + 3) % 100;
    if (n++ % 4 == 0)
        refresh_all();
    else
        for (Host* h : hosts)
            if (h->tick && lv_obj_is_visible(h->root))
                h->tick();
}

/// A tap must not delete the button it came from, so the change waits one step.
void kick() {
    lv_async_call([](void*) { refresh_all(); }, nullptr);
}

void* create(lv_xml_parser_state_t* state, const char**) {
    lv_obj_t* parent = static_cast<lv_obj_t*>(lv_xml_state_get_parent(state));
    lv_obj_t* o = box(parent, 0, 0, LV_PCT(100), LV_PCT(100), c::bg);
    lv_obj_add_flag(o, LV_OBJ_FLAG_FLOATING);
    lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE); // nothing underneath gets the touch
    auto* h = new Host;
    h->root = o;
    lv_obj_set_user_data(o, h);
    lv_obj_add_event_cb(
        o,
        [](lv_event_t* e) {
            auto* host = static_cast<Host*>(lv_event_get_user_data(e));
            hosts.erase(std::remove(hosts.begin(), hosts.end(), host), hosts.end());
            delete host;
        },
        LV_EVENT_DELETE, h);
    hosts.push_back(h);
    show(o, enabled());
    if (enabled() && !timer) {
        if (Config* cfg = Config::get_instance())
            look_b = cfg->get<std::string>(kLookKey, "machine") == "spools";
        timer = lv_timer_create(on_timer, 100, nullptr);
        stock::start();
    }
    return o;
}

void apply(lv_xml_parser_state_t* state, const char** attrs) {
    auto* o = static_cast<lv_obj_t*>(lv_xml_state_get_item(state));
    lv_xml_obj_apply(state, attrs);
    auto* h = static_cast<Host*>(lv_obj_get_user_data(o));
    if (const char* id = lv_xml_get_value_of(attrs, "page"))
        h->id = id;
    if (enabled()) // the stock padding would move the page
        lv_obj_set_style_pad_all(lv_obj_get_parent(o), 0, 0);
    lv_obj_move_to_index(o, -1);
}

} // namespace

bool enabled() {
    static const bool off = []() {
        const char* v = std::getenv("HELIX_MP");
        return v && *v == '0';
    }();
    if (off)
        return false;
    lv_display_t* d = lv_is_initialized() ? lv_display_get_default() : nullptr;
    if (!d) { // asked before the display is up: never remember that answer
#ifdef HELIX_PLATFORM_SNAPMAKER_U1
        return true;
#else
        return false;
#endif
    }
    static const bool fits = lv_display_get_horizontal_resolution(d) == 480 &&
                             lv_display_get_vertical_resolution(d) == H;
    return fits;
}

void first_run(Config& cfg) {
    spdlog::info("[MultiAcePro] First start: settings of the Snapmaker U1");
    cfg.set<std::string>(cfg.df() + wizard::PRINTER_TYPE, "Snapmaker U1");
    cfg.apply_preset_file("snapmaker_u1");
    cfg.set<bool>("/telemetry_enabled", false);
    cfg.set<bool>(cfg.df() + "wizard_completed", true);
    cfg.set<bool>("/wizard_completed", true);
    cfg.save();
}

void show_print() {
    go(PanelId::Home);
}

bool print_shown() {
    return active_panel() == PanelId::Home;
}

std::string slot_name(int slot) {
    if (!enabled())
        return "";
    const Model m = read_model();
    const UnitView* u = m.unit_of(slot);
    return u ? u->name + ", slot " + std::to_string(slot - u->slots[0].global + 1) : "";
}

void show_fault(const ErrorEvent& e) {
    nav.fault_closed = false;
    nav.fault_title = e.title;
    nav.fault_text = e.detail.empty() ? e.title : e.detail;
    nav.fault_head = -1;
    // "Toolhead 3: ..." names the head; the page shows it as the slot that feeds it.
    if (const auto at = nav.fault_text.find(": "); at != std::string::npos && at > 0 && at < 16) {
        const char n = nav.fault_text[at - 1];
        if (n >= '1' && n <= '4') {
            nav.fault_head = n - '1';
            nav.fault_text.erase(0, at + 2);
        }
    }
    go(PanelId::Filament);
}

void register_pages() {
    lv_xml_register_widget("mp_page", create, apply);
}

} // namespace helix::mp
