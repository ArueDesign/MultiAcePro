// SPDX-License-Identifier: GPL-3.0-or-later
// MultiAce Pro look: draws the ACE, the U1 and its toolheads in the colours that are loaded.
#pragma once
#include "lvgl/lvgl.h"

#include <array>
#include <cstdint>

namespace helix::mp {

enum class Art { Home, Unit, UnitTile, Printing, Loading, Dry, Spool, Head, HeadTall, Fault, Wall };

constexpr int32_t kNoSpool = -1;

struct ArtState {
    std::array<int32_t, 4> col{kNoSpool, kNoSpool, kNoSpool, kNoSpool};  ///< ACE bays
    std::array<int32_t, 4> head{kNoSpool, kNoSpool, kNoSpool, kNoSpool}; ///< filament in each head
    int slot = 0;       ///< bay drawn by Spool and Wall, fed by Loading
    int go = -1;        ///< bay whose light is amber
    int active = -1;    ///< head on the carriage
    int carriage = -1;  ///< live X in 1/1000 of the travel, -1 = at the dock
    int fill = 1000;    ///< filament in the tube, 0..1000 (Loading, Fault)
    int phase = 0;      ///< motion step, 0..99
    bool heat = false;  ///< dryer or nozzle glow
    bool moving = false;
    bool operator==(const ArtState& o) const {
        return col == o.col && head == o.head && slot == o.slot && go == o.go &&
               active == o.active && carriage == o.carriage && fill == o.fill &&
               phase == o.phase && heat == o.heat && moving == o.moving;
    }
};

/// A picture of w x h pixels at x, y of @p parent. It redraws only when its state changes.
lv_obj_t* art_create(lv_obj_t* parent, Art kind, int x, int y, int w, int h);
void art_set(lv_obj_t* art, const ArtState& s);
ArtState art_get(lv_obj_t* art);

/// Centre x of bay @p i in a picture of the ACE that is @p w wide.
int bay_x(int i, int w);

} // namespace helix::mp
