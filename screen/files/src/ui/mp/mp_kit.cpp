// SPDX-License-Identifier: GPL-3.0-or-later
#include "mp_kit.h"

#include "mp_icons.h"

#include <algorithm>
#include <cstring>

namespace helix::mp {

namespace {
uint32_t back_of(Kind k) {
    return k == Kind::Go ? c::amber : k == Kind::Stop ? c::stop : k == Kind::Card ? c::card : c::raise;
}
uint32_t fore_of(Kind k) {
    return k == Kind::Go ? c::on_amber : k == Kind::Stop ? c::on_stop : c::fg;
}
void tint(lv_obj_t* img, uint32_t col) {
    lv_obj_set_style_image_recolor(img, lv_color_hex(col), 0);
    lv_obj_set_style_image_recolor_opa(img, LV_OPA_COVER, 0);
}
Btn plate(lv_obj_t* p, int x, int y, int w, int h, Kind k, Fn fn) {
    Btn b;
    b.kind = k;
    b.o = box(p, x, y, w, h, static_cast<int32_t>(back_of(k)), k == Kind::Card ? 12 : 9);
    lv_obj_set_style_bg_color(b.o, lv_color_mix(lv_color_white(), lv_color_hex(back_of(k)), 46),
                              LV_STATE_PRESSED);
    on_click(b.o, std::move(fn));
    return b;
}
} // namespace

lv_obj_t* box(lv_obj_t* p, int x, int y, int w, int h, int32_t col, int r) {
    lv_obj_t* o = lv_obj_create(p);
    lv_obj_remove_style_all(o);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    if (col >= 0) {
        lv_obj_set_style_bg_color(o, lv_color_hex(static_cast<uint32_t>(col)), 0);
        lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
        lv_obj_set_style_radius(o, r, 0);
    }
    return o;
}

lv_obj_t* text(lv_obj_t* p, int x, int y, int w, const lv_font_t* f, uint32_t col,
               const std::string& s, lv_text_align_t a, int lines) {
    lv_obj_t* l = lv_label_create(p);
    lv_obj_remove_style_all(l);
    lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_pos(l, x, y);
    lv_obj_set_size(l, w, lines * lv_font_get_line_height(f));
    lv_obj_set_style_text_font(l, f, 0);
    lv_obj_set_style_text_color(l, lv_color_hex(col), 0);
    lv_obj_set_style_text_align(l, a, 0);
    lv_label_set_text(l, s.c_str());
    return l;
}

lv_obj_t* glyph(lv_obj_t* p, int x, int y, const char* name, uint32_t col, int size) {
    lv_obj_t* i = lv_image_create(p);
    lv_image_set_src(i, icon(name, size));
    lv_obj_set_pos(i, x, y);
    lv_obj_remove_flag(i, LV_OBJ_FLAG_CLICKABLE);
    tint(i, col);
    return i;
}

void on_click(lv_obj_t* o, Fn fn) {
    if (!fn)
        return;
    lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE);
    auto* held = new Fn(std::move(fn));
    lv_obj_add_event_cb(
        o, [](lv_event_t* e) { (*static_cast<Fn*>(lv_event_get_user_data(e)))(); },
        LV_EVENT_CLICKED, held);
    lv_obj_add_event_cb(
        o, [](lv_event_t* e) { delete static_cast<Fn*>(lv_event_get_user_data(e)); },
        LV_EVENT_DELETE, held);
}

Btn button(lv_obj_t* p, int x, int y, int w, int h, Kind k, const char* ic, const std::string& s,
           Fn fn) {
    Btn b = plate(p, x, y, w, h, k, std::move(fn));
    const lv_font_t* f = &archivo_b_15;
    lv_point_t sz{0, 0};
    if (!s.empty())
        lv_text_get_size(&sz, s.c_str(), f, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
    const int gap = ic && !s.empty() ? 7 : 0, iw = ic ? 24 : 0;
    const int tw = std::min<int>(sz.x + 2, w - iw - gap - 8), at = (w - iw - gap - tw) / 2;
    if (ic)
        b.icon = glyph(b.o, at, (h - 24) / 2, ic, fore_of(k));
    if (!s.empty())
        // Room on both sides, so a caller may put a longer word in later.
        b.label = ic ? text(b.o, at + iw + gap, (h - lv_font_get_line_height(f)) / 2,
                            w - at - iw - gap - 3, f, fore_of(k), s)
                     : text(b.o, 4, (h - lv_font_get_line_height(f)) / 2, w - 8, f, fore_of(k), s,
                            LV_TEXT_ALIGN_CENTER);
    return b;
}

Btn tile(lv_obj_t* p, int x, int y, int w, int h, Kind k, const char* ic, const std::string& s,
         Fn fn) {
    Btn b = plate(p, x, y, w, h, k, std::move(fn));
    lv_obj_set_style_radius(b.o, 12, 0);
    b.icon = glyph(b.o, 13, 13, ic, k == Kind::Card ? c::amber : fore_of(k), 28);
    b.label = text(b.o, 13, h - 30, w - 18, &archivo_b_15, fore_of(k), s);
    return b;
}

void paint(const Btn& b, Kind k) {
    lv_obj_set_style_bg_color(b.o, lv_color_hex(back_of(k)), 0);
    if (b.icon)
        tint(b.icon, fore_of(k));
    if (b.label)
        lv_obj_set_style_text_color(b.label, lv_color_hex(fore_of(k)), 0);
}

void enable(const Btn& b, bool on) {
    if (lv_obj_has_state(b.o, LV_STATE_DISABLED) != on)
        return;
    if (on) {
        lv_obj_remove_state(b.o, LV_STATE_DISABLED);
        paint(b, b.kind);
        return;
    }
    lv_obj_add_state(b.o, LV_STATE_DISABLED);
    lv_obj_set_style_bg_color(b.o, lv_color_hex(0x26282a), 0);
    if (b.icon)
        tint(b.icon, c::off);
    if (b.label)
        lv_obj_set_style_text_color(b.label, lv_color_hex(c::off), 0);
}

void set(lv_obj_t* l, const std::string& s) {
    // A label cut with dots returns its cut text, so the wanted text is kept beside it.
    auto* had = static_cast<std::string*>(lv_obj_get_user_data(l));
    if (!had) {
        had = new std::string("\x01");
        lv_obj_set_user_data(l, had);
        lv_obj_add_event_cb(
            l,
            [](lv_event_t* e) {
                delete static_cast<std::string*>(lv_obj_get_user_data(lv_event_get_target_obj(e)));
            },
            LV_EVENT_DELETE, nullptr);
    }
    if (*had == s)
        return;
    *had = s;
    lv_label_set_text(l, s.c_str());
}

void set_col(lv_obj_t* l, uint32_t col) {
    if (!lv_color_eq(lv_obj_get_style_text_color(l, LV_PART_MAIN), lv_color_hex(col)))
        lv_obj_set_style_text_color(l, lv_color_hex(col), 0);
}

void show(lv_obj_t* o, bool on) {
    if (lv_obj_has_flag(o, LV_OBJ_FLAG_HIDDEN) == on)
        lv_obj_set_flag(o, LV_OBJ_FLAG_HIDDEN, !on);
}

void outline(lv_obj_t* o, bool on, int w) {
    if ((lv_obj_get_style_outline_width(o, LV_PART_MAIN) > 0) == on)
        return;
    // Drawn inside the edge; a border would push the text in the box.
    lv_obj_set_style_outline_color(o, lv_color_hex(c::amber), 0);
    lv_obj_set_style_outline_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_outline_pad(o, -w, 0);
    lv_obj_set_style_outline_width(o, on ? w : 0, 0);
}

void swatch(lv_obj_t* o, int32_t rgb) {
    const uint32_t col = rgb < 0 ? c::card : static_cast<uint32_t>(rgb);
    if (lv_color_eq(lv_obj_get_style_bg_color(o, LV_PART_MAIN), lv_color_hex(col)) &&
        lv_obj_get_style_border_width(o, LV_PART_MAIN) > 0)
        return;
    lv_obj_set_style_bg_color(o, lv_color_hex(col), 0);
    lv_obj_set_style_border_width(o, 1, 0);
    lv_obj_set_style_border_color(o, lv_color_white(), 0);
    lv_obj_set_style_border_opa(o, 56, 0);
}

void Bar::set(float part) const {
    const int px = std::max(10, static_cast<int>(static_cast<float>(w) *
                                                      std::clamp(part, 0.f, 1.f)));
    if (lv_obj_get_style_width(fill, LV_PART_MAIN) != px)
        lv_obj_set_width(fill, px);
}

Bar bar(lv_obj_t* p, int x, int y, int w, int h) {
    lv_obj_t* back = box(p, x, y, w, h, 0x0c0d0e, h / 2);
    Bar b;
    b.fill = box(back, 0, 0, h, h, c::amber, h / 2);
    b.w = w;
    return b;
}

} // namespace helix::mp
