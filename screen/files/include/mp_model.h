// SPDX-License-Identifier: GPL-3.0-or-later
// MultiAce Pro look: one plain picture of the printer, read again a few times a second.
#pragma once
#include "ams_types.h"
#include "print_lifecycle_state.h"

#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace helix::mp {

struct SlotView {
    int global = -1;
    int32_t col = -1; ///< -1 = no spool
    std::string material, brand, product, colour;
    int head = -1;       ///< the toolhead this slot feeds
    bool in_head = false; ///< its filament is in that toolhead now
};

struct UnitView {
    int index = 0;
    std::string name, model;
    bool connected = true, has_env = false, has_humidity = false;
    float temp = 0, humidity = 0;
    bool can_dry = false, drying = false;
    float dry_goal = 0;
    int dry_left = 0;
    std::array<SlotView, 4> slots;
};

struct HeadView {
    bool present = false;
    int now = 0, goal = 0;
    SlotView slot; ///< what is in it, or what feeds it
};

struct Model {
    bool online = false, holds = false, paused = false;
    PrintState state = PrintState::Idle;
    std::string status; ///< "Ready", "Printing", ...
    std::string clock;
    std::array<HeadView, 4> heads;
    int active = -1; ///< head on the carriage
    int bed = 0, bed_goal = 0, chamber = 0;
    bool has_chamber = false;
    int carriage = -1; ///< 0..1000 along X
    std::vector<UnitView> units;
    bool ace = false; ///< units are ACE units, not the four feeders of the printer
    std::string job, thumb;
    int pct = 0, layer = 0, layers = 0, left_s = 0;
    AmsAction action = AmsAction::IDLE;
    int work_slot = -1;
    int fed_mm = 0, tube_mm = 0;
    std::string step;
    bool fault = false;
    std::string fault_text;
    bool lit = false;

    const SlotView* slot(int global) const;
    const UnitView* unit_of(int global) const;
};

Model read_model();
std::string hours(int seconds); ///< "4 h 27 min"
std::string deg(int v);         ///< "35°"
std::string ready_at(int seconds); ///< the clock time that many seconds from now

} // namespace helix::mp
