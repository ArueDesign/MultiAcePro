// SPDX-License-Identifier: GPL-3.0-or-later
#include "mp_model.h"

#include "ams_backend.h"
#include "ams_dryer.h"
#include "ams_state.h"
#include "app_globals.h"
#include "connection_state.h"
#include "display_settings_manager.h"
#include "format_utils.h"
#include "klippy_state.h"
#include "light_button_config.h"
#include "printer_motion_state.h"
#include "printer_network_state.h"
#include "printer_print_state.h"
#include "printer_state.h"
#include "printer_temperature_state.h"
#include "tool_state.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <ctime>

namespace helix::mp {
namespace {

int ival(lv_subject_t* s, int fallback = 0) {
    return s ? lv_subject_get_int(s) : fallback;
}
int whole(lv_subject_t* s) {
    return static_cast<int>(std::lround(ival(s) / 10.0));
}
std::string str(lv_subject_t* s) {
    const char* p = s ? lv_subject_get_string(s) : nullptr;
    return p ? p : "";
}

SlotView view_of(const SlotInfo& s, int global, AmsBackend& b) {
    SlotView v;
    v.global = global;
    v.material = s.material;
    v.brand = s.brand;
    v.product = s.product_name;
    v.colour = s.color_name;
    if (s.status != SlotStatus::EMPTY && (s.status != SlotStatus::UNKNOWN || !s.material.empty()))
        v.col = static_cast<int32_t>(s.color_rgb & 0xffffff);
    if (const auto h = b.head_for_slot(global))
        v.head = *h;
    v.in_head = s.status == SlotStatus::LOADED || b.slot_is_actively_loaded(global);
    return v;
}

const char* status_word(const Model& m) {
    if (!m.online)
        return "Connecting";
    switch (m.state) {
    case PrintState::Preparing:
        return "Preparing";
    case PrintState::Printing:
        return "Printing";
    case PrintState::Paused:
        return "Paused";
    case PrintState::Complete:
        return "Finished";
    case PrintState::Cancelled:
        return "Stopped";
    case PrintState::Error:
        return "Error";
    default:
        return "Ready";
    }
}

} // namespace

const SlotView* Model::slot(int global) const {
    for (const UnitView& u : units)
        for (const SlotView& s : u.slots)
            if (s.global == global)
                return &s;
    return nullptr;
}

const UnitView* Model::unit_of(int global) const {
    for (const UnitView& u : units)
        for (const SlotView& s : u.slots)
            if (s.global == global)
                return &u;
    return nullptr;
}

std::string deg(int v) {
    return std::to_string(v) + "\xC2\xB0";
}

std::string hours(int s) {
    const int m = std::max(0, s + 30) / 60;
    if (m < 60)
        return std::to_string(m) + " min";
    return std::to_string(m / 60) + " h" + (m % 60 ? " " + std::to_string(m % 60) + " min" : "");
}

std::string ready_at(int s) {
    std::string t = helix::format::eta_clock_time(
        s, 0, DisplaySettingsManager::instance().get_time_format() == TimeFormat::HOUR_24);
    for (const char* cut : {"(~", ")"}) // "(~2:45 PM)"
        if (const auto at = t.find(cut); at != std::string::npos)
            t.erase(at, std::strlen(cut));
    return t;
}

Model read_model() {
    Model m;
    PrinterState& ps = get_printer_state();
    auto& t = ps.temperature_state();
    auto& pr = ps.print_state();

    m.online = ival(ps.network_state().get_klippy_state_subject()) ==
                   static_cast<int>(KlippyState::READY) &&
               ival(ps.network_state().get_printer_connection_state_subject()) ==
                   static_cast<int>(ConnectionState::CONNECTED);
    m.holds = ival(pr.get_job_holds_machine_subject()) != 0;
    m.state = static_cast<PrintState>(ival(pr.get_print_lifecycle_subject()));
    m.paused = m.state == PrintState::Paused;
    m.status = status_word(m);

    const std::time_t now = std::time(nullptr);
    std::tm tm{};
    localtime_r(&now, &tm);
    const bool h24 = DisplaySettingsManager::instance().get_time_format() == TimeFormat::HOUR_24;
    char buf[16];
    std::strftime(buf, sizeof buf, h24 ? "%H:%M" : "%I:%M %p", &tm);
    m.clock = buf[0] == '0' && !h24 ? buf + 1 : buf;

    m.bed = whole(t.get_bed_temp_subject());
    m.bed_goal = whole(t.get_bed_target_subject());
    m.chamber = whole(t.get_chamber_temp_subject());
    m.has_chamber = m.chamber > 0;
    for (int i = 0; i < 4; ++i) {
        const std::string name = i ? "extruder" + std::to_string(i) : "extruder";
        lv_subject_t* temp = t.get_extruder_temp_subject(name);
        HeadView& h = m.heads[static_cast<size_t>(i)];
        h.present = temp != nullptr;
        h.now = whole(temp);
        h.goal = whole(t.get_extruder_target_subject(name));
    }
    m.active = ToolState::instance().active_tool_index();
    const int x = ival(ps.motion_state().get_live_position_x_subject()) / 100;
    m.carriage = std::clamp(x * 1000 / 270, 0, 1000);

    m.job = str(pr.get_print_display_filename_subject());
    m.thumb = str(pr.get_print_thumbnail_path_subject());
    m.pct = ival(pr.get_print_progress_subject());
    m.layer = ival(pr.get_print_layer_current_subject());
    m.layers = ival(pr.get_print_layer_total_subject());
    m.left_s = ival(pr.get_print_time_left_subject());
    m.lit = home_light_buttons_lit();

    AmsBackend* b = AmsState::instance().get_backend();
    if (!b)
        return m;
    const AmsSystemInfo info = b->get_system_info();
    m.ace = info.units.size() > 1;
    m.action = info.action;
    m.work_slot = info.operation_working_slot >= 0 ? info.operation_working_slot : info.current_slot;
    m.step = info.operation_detail;
    if (info.bowden_travel) {
        m.fed_mm = info.bowden_travel->filled_mm;
        m.tube_mm = info.bowden_travel->length_mm;
    }
    IDryer* dryer = b->as<IDryer>();
    for (const AmsUnit& u : info.units) {
        if (m.ace && u.unit_index == 0)
            continue; // the toolheads themselves
        UnitView v;
        v.index = u.unit_index;
        v.name = u.display_name.empty() ? u.name : u.display_name;
        v.model = u.model;
        // The engine numbers places ("MMU 1"); an ACE Pro is called by its own name.
        if (v.name.rfind("MMU ", 0) == 0 && v.model.rfind("ACE", 0) == 0)
            v.name = "ACE " + v.name.substr(4);
        v.connected = u.connected && !u.absent;
        if (u.environment) {
            v.has_env = true;
            v.temp = u.environment->temperature_c;
            v.humidity = u.environment->humidity_pct;
            v.has_humidity = u.environment->has_humidity;
        }
        if (dryer) {
            const DryerInfo d = dryer->get_dryer_info(u.unit_index);
            v.can_dry = d.supported;
            v.drying = d.active;
            v.dry_goal = d.target_temp_c;
            v.dry_left = d.remaining_min;
        }
        for (size_t s = 0; s < 4 && s < u.slots.size(); ++s)
            v.slots[s] = view_of(u.slots[s], u.first_slot_global_index + static_cast<int>(s), *b);
        m.units.push_back(std::move(v));
    }
    for (int i = 0; i < 4; ++i) {
        int src = b->head_source_slot(i, info).value_or(i);
        const SlotInfo own = b->get_slot_info(i);
        if (src == i && m.ace && own.status != SlotStatus::LOADED)
            // Several units can feed this head and none does now: the first with a spool for it.
            for (const UnitView& u : m.units)
                for (const SlotView& s : u.slots)
                    if (src == i && s.head == i && s.col >= 0)
                        src = s.global;
        HeadView& h = m.heads[static_cast<size_t>(i)];
        if (const SlotView* s = m.slot(src))
            h.slot = *s;
        else
            h.slot = view_of(own, i, *b);
        if (!h.slot.in_head && h.slot.material.empty())
            h.slot.col = -1;
        h.slot.in_head = h.slot.in_head || b->slot_is_actively_loaded(i);
    }
    if (m.ace && m.work_slot >= 0 && m.work_slot < 4) // named by its head: show the slot behind it
        m.work_slot = m.heads[static_cast<size_t>(m.work_slot)].slot.global;
    if (const auto ev = AmsState::instance().standing_fault()) {
        m.fault = true;
        m.fault_text = ev->detail.empty() ? ev->title : ev->detail;
    } else if (m.action == AmsAction::ERROR) {
        m.fault = true;
        m.fault_text = m.step;
    }
    return m;
}

} // namespace helix::mp
