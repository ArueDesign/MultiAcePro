// SPDX-License-Identifier: GPL-3.0-or-later
// MultiAce Pro look: the few building blocks every page uses.
#pragma once
#include "lvgl/lvgl.h"
#include "mp_fonts.h"

#include <cstdint>
#include <functional>
#include <string>

namespace helix::mp {

namespace c {
constexpr uint32_t bg = 0x141516, rail = 0x0e0f10, card = 0x242628, raise = 0x33363a,
                   line = 0x393b3e, fg = 0xf1f1ee, fg2 = 0xcfcfcb, mu = 0xa9aaa6, amber = 0xffb326,
                   on_amber = 0x1b1300, sel = 0x3a3222, ok = 0x7ccf8e, bad = 0xff9185,
                   stop = 0x5a2621, on_stop = 0xffd9d4, off = 0x85877f, stage_mu = 0xd3d4d0;
}

using Fn = std::function<void()>;
enum class Kind { Plain, Go, Stop, Card };

struct Btn {
    lv_obj_t* o = nullptr;
    lv_obj_t* icon = nullptr;
    lv_obj_t* label = nullptr;
    Kind kind = Kind::Plain;
};

lv_obj_t* box(lv_obj_t* p, int x, int y, int w, int h, int32_t col = -1, int r = 0);
/// One line that ends in dots when it is too long; @p lines > 1 wraps.
lv_obj_t* text(lv_obj_t* p, int x, int y, int w, const lv_font_t* f, uint32_t col,
               const std::string& s, lv_text_align_t a = LV_TEXT_ALIGN_LEFT, int lines = 1);
lv_obj_t* glyph(lv_obj_t* p, int x, int y, const char* name, uint32_t col, int size = 24);
Btn button(lv_obj_t* p, int x, int y, int w, int h, Kind k, const char* icon, const std::string& s,
           Fn fn);
/// Icon above the label.
Btn tile(lv_obj_t* p, int x, int y, int w, int h, Kind k, const char* icon, const std::string& s,
         Fn fn);
void enable(const Btn& b, bool on);
void paint(const Btn& b, Kind k);
void on_click(lv_obj_t* o, Fn fn);
void set(lv_obj_t* label, const std::string& s);
void set_col(lv_obj_t* label, uint32_t col);
void show(lv_obj_t* o, bool on);
void outline(lv_obj_t* o, bool on, int w = 2);
/// A filament colour; -1 draws the empty mark.
void swatch(lv_obj_t* o, int32_t rgb);

struct Bar {
    lv_obj_t* fill = nullptr;
    int w = 0;
    void set(float part) const;
};
Bar bar(lv_obj_t* p, int x, int y, int w, int h = 10);

} // namespace helix::mp
