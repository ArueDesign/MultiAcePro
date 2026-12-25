// SPDX-License-Identifier: GPL-3.0-or-later
#include "mp_art.h"

#include "core/data_root_resolver.h"
#include "lvgl/src/misc/cache/instance/lv_image_cache.h"

#include <spdlog/spdlog.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <tuple>
#include <vector>

namespace helix::mp {
namespace {

// Every canvas is BGRA, straight alpha: LVGL's ARGB8888 byte order.
struct Img {
    int w = 0, h = 0;
    std::vector<uint8_t> px;
    Img() = default;
    Img(int w_, int h_) : w(w_), h(h_), px(static_cast<size_t>(w_) * h_ * 4, 0) {}
    uint8_t* at(int x, int y) {
        return &px[(static_cast<size_t>(y) * w + x) * 4];
    }
    const uint8_t* at(int x, int y) const {
        return &px[(static_cast<size_t>(y) * w + x) * 4];
    }
};

struct Rgb {
    float r, g, b;
};
Rgb rgb(int32_t c) {
    return {float((c >> 16) & 255), float((c >> 8) & 255), float(c & 255)};
}
/// Black filament still shines a little, or its spool would look like an empty bay.
Rgb spool_rgb(int32_t col) {
    Rgb c = rgb(col);
    const float lift = std::max(0.f, 62.f - std::max({float(c.r), float(c.g), float(c.b)}));
    c.r = static_cast<decltype(c.r)>(c.r + lift);
    c.g = static_cast<decltype(c.g)>(c.g + lift);
    c.b = static_cast<decltype(c.b)>(c.b + lift);
    return c;
}

const Img& source(const std::string& name) {
    static std::map<std::string, Img> cache;
    auto it = cache.find(name);
    if (it != cache.end())
        return it->second;
    Img img;
    const std::string path = helix::asset_path("assets/images/multiace/" + name + ".mpi");
    if (FILE* f = std::fopen(path.c_str(), "rb")) {
        uint8_t head[8];
        if (std::fread(head, 1, 8, f) == 8 && std::memcmp(head, "MPI1", 4) == 0) {
            const int w = head[4] | head[5] << 8, h = head[6] | head[7] << 8;
            if (w > 0 && h > 0 && w <= 2048 && h <= 2048) {
                img = Img(w, h);
                if (std::fread(img.px.data(), 1, img.px.size(), f) != img.px.size())
                    img = Img();
            }
        }
        std::fclose(f);
    }
    if (!img.w)
        spdlog::error("[MultiAce Art] Cannot read {}", path);
    return cache.emplace(name, std::move(img)).first->second;
}

/// Area-averaged resize of the source rectangle, weighted by alpha.
Img resize(const Img& s, float sx, float sy, float sw, float sh, int w, int h) {
    Img d(std::max(1, w), std::max(1, h));
    if (!s.w)
        return d;
    const float kx = sw / d.w, ky = sh / d.h;
    for (int y = 0; y < d.h; ++y) {
        const float y0 = sy + y * ky, y1 = std::max(y0 + 1.0f, y0 + ky);
        for (int x = 0; x < d.w; ++x) {
            const float x0 = sx + x * kx, x1 = std::max(x0 + 1.0f, x0 + kx);
            float b = 0, g = 0, r = 0, a = 0, n = 0;
            for (int j = int(y0); j < std::ceil(y1); ++j) {
                const float wy = std::min<float>(y1, j + 1) - std::max<float>(y0, j);
                const int jj = std::clamp(j, 0, s.h - 1);
                for (int i = int(x0); i < std::ceil(x1); ++i) {
                    const float q = wy * (std::min<float>(x1, i + 1) - std::max<float>(x0, i));
                    const uint8_t* p = s.at(std::clamp(i, 0, s.w - 1), jj);
                    const float qa = q * p[3];
                    b += p[0] * qa, g += p[1] * qa, r += p[2] * qa, a += qa, n += q;
                }
            }
            uint8_t* o = d.at(x, y);
            if (a > 0) {
                o[0] = uint8_t(b / a + .5f), o[1] = uint8_t(g / a + .5f);
                o[2] = uint8_t(r / a + .5f), o[3] = uint8_t(a / n + .5f);
            }
        }
    }
    return d;
}

const Img& sprite(const std::string& name, int w, int h) {
    static std::map<std::tuple<std::string, int, int>, Img> cache;
    const auto key = std::make_tuple(name, w, h);
    auto it = cache.find(key);
    if (it != cache.end())
        return it->second;
    const Img& s = source(name);
    return cache.emplace(key, resize(s, 0, 0, s.w, s.h, w, h)).first->second;
}

void mix(uint8_t* d, float r, float g, float b, float a) {
    d[0] = uint8_t(d[0] + (b - d[0]) * a + .5f);
    d[1] = uint8_t(d[1] + (g - d[1]) * a + .5f);
    d[2] = uint8_t(d[2] + (r - d[2]) * a + .5f);
}

/// @p from_y keeps only the rows below it: the front of the printer over its heads.
void over(Img& d, const Img& s, int x, int y, float bright = 1.0f, int from_y = 0) {
    for (int j = std::max({0, -y, from_y}); j < s.h && y + j < d.h; ++j)
        for (int i = std::max(0, -x); i < s.w && x + i < d.w; ++i) {
            const uint8_t* p = s.at(i, j);
            if (!p[3])
                continue;
            mix(d.at(x + i, y + j), std::min(255.f, p[2] * bright), std::min(255.f, p[1] * bright),
                std::min(255.f, p[0] * bright), p[3] / 255.0f);
        }
}

/// A soft shadow of the sprite's outline.
void shadow(Img& d, const Img& s, int x, int y, int blur, float strength) {
    const int pad = blur * 2, w = s.w + pad * 2, h = s.h + pad * 2;
    std::vector<float> a(size_t(w) * h, 0.f), t(a.size());
    for (int j = 0; j < s.h; ++j)
        for (int i = 0; i < s.w; ++i)
            a[size_t(j + pad) * w + i + pad] = s.at(i, j)[3];
    for (int pass = 0; pass < 2; ++pass) {
        for (int j = 0; j < h; ++j) {
            float sum = 0;
            for (int i = -blur; i < w; ++i) {
                if (i + blur < w)
                    sum += a[size_t(j) * w + i + blur];
                if (i - blur - 1 >= 0)
                    sum -= a[size_t(j) * w + i - blur - 1];
                if (i >= 0)
                    t[size_t(j) * w + i] = sum / (2 * blur + 1);
            }
        }
        for (int i = 0; i < w; ++i) {
            float sum = 0;
            for (int j = -blur; j < h; ++j) {
                if (j + blur < h)
                    sum += t[size_t(j + blur) * w + i];
                if (j - blur - 1 >= 0)
                    sum -= t[size_t(j - blur - 1) * w + i];
                if (j >= 0)
                    a[size_t(j) * w + i] = sum / (2 * blur + 1);
            }
        }
    }
    for (int j = 0; j < h; ++j)
        for (int i = 0; i < w; ++i) {
            const int X = x - pad + i, Y = y - pad + j;
            if (X >= 0 && Y >= 0 && X < d.w && Y < d.h && a[size_t(j) * w + i] > .5f)
                mix(d.at(X, Y), 0, 0, 0, a[size_t(j) * w + i] / 255.f * strength);
        }
}

void rounded(Img& d, float x, float y, float w, float h, float r, Rgb c, float a) {
    for (int j = std::max(0, int(y) - 1); j < std::min<float>(d.h, y + h + 1); ++j)
        for (int i = std::max(0, int(x) - 1); i < std::min<float>(d.w, x + w + 1); ++i) {
            const float qx = std::fabs(i + .5f - x - w / 2) - w / 2 + r,
                        qy = std::fabs(j + .5f - y - h / 2) - h / 2 + r;
            const float dist = std::hypot(std::max(qx, 0.f), std::max(qy, 0.f)) +
                               std::min(std::max(qx, qy), 0.f) - r;
            const float cov = std::clamp(.5f - dist, 0.f, 1.f);
            if (cov > 0)
                mix(d.at(i, j), c.r, c.g, c.b, cov * a);
        }
}

void glow(Img& d, float cx, float cy, float rx, float ry, Rgb c, float a) {
    for (int j = std::max(0, int(cy - ry)); j < std::min<float>(d.h, cy + ry); ++j)
        for (int i = std::max(0, int(cx - rx)); i < std::min<float>(d.w, cx + rx); ++i) {
            const float q = std::hypot((i + .5f - cx) / rx, (j + .5f - cy) / ry);
            if (q < 1)
                mix(d.at(i, j), c.r, c.g, c.b, a * (1 - q) * (1 - q));
        }
}

struct Curve {
    float x0, y0, x1, y1, x2, y2, x3, y3;
    void at(float t, float& x, float& y) const {
        const float u = 1 - t, a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, e = t * t * t;
        x = a * x0 + b * x1 + c * x2 + e * x3;
        y = a * y0 + b * y1 + c * y2 + e * y3;
    }
};

/// A round-ended stroke along the part t0..t1 of the curve.
void stroke(Img& d, const Curve& c, float width, Rgb col, float a, float t0 = 0, float t1 = 1) {
    constexpr int N = 28;
    if (t1 <= t0)
        return;
    float px[N + 1], py[N + 1], lx = 1e9f, hx = -1e9f, ly = 1e9f, hy = -1e9f;
    for (int i = 0; i <= N; ++i) {
        c.at(t0 + (t1 - t0) * i / N, px[i], py[i]);
        lx = std::min(lx, px[i]), hx = std::max(hx, px[i]);
        ly = std::min(ly, py[i]), hy = std::max(hy, py[i]);
    }
    const float r = width / 2;
    for (int j = std::max(0, int(ly - r - 1)); j < std::min<float>(d.h, hy + r + 2); ++j)
        for (int i = std::max(0, int(lx - r - 1)); i < std::min<float>(d.w, hx + r + 2); ++i) {
            float best = 1e9f;
            for (int k = 0; k < N; ++k) {
                const float vx = px[k + 1] - px[k], vy = py[k + 1] - py[k];
                const float wx = i + .5f - px[k], wy = j + .5f - py[k], l = vx * vx + vy * vy;
                const float t = l > 0 ? std::clamp((wx * vx + wy * vy) / l, 0.f, 1.f) : 0.f;
                const float ex = wx - t * vx, ey = wy - t * vy;
                best = std::min(best, ex * ex + ey * ey);
            }
            const float cov = std::clamp(r + .5f - std::sqrt(best), 0.f, 1.f);
            if (cov > 0)
                mix(d.at(i, j), col.r, col.g, col.b, cov * a);
        }
}

void tube(Img& d, const Curve& c, float k, int32_t col, float fill = 1, int phase = -1) {
    stroke(d, c, std::max(3.f, 13 * k), {0, 0, 0}, .5f);
    stroke(d, c, std::max(2.4f, 10 * k), {222, 226, 226}, .5f);
    if (col == kNoSpool || fill <= 0)
        return;
    const Rgb f = rgb(col);
    const float w = std::max(1.6f, 6 * k);
    stroke(d, c, w, f, 1, 0, fill);
    if (phase >= 0) { // a light patch travels with the filament
        for (int i = 0; i < 3; ++i) {
            const float t = std::fmod(phase / 100.f + i / 3.f, 1.f) * fill;
            stroke(d, c, w * .55f, {f.r + (255 - f.r) * .65f, f.g + (255 - f.g) * .65f,
                                    f.b + (255 - f.b) * .65f},
                   .85f, t, std::min(fill, t + .10f));
        }
    }
}

// Places in the ACE picture, which is 1090 x 688 at full size.
constexpr float kAceW = 1090, kAceH = 688;
constexpr float kSpool[4][4] = {
    {95, 107, 216, 296}, {328, 107, 213, 296}, {557, 107, 215, 296}, {784, 107, 224, 296}};
constexpr float kLed[4] = {193, 428, 662, 896};

void ace(Img& d, int x, int y, int w, const ArtState& s) {
    const int h = int(w * kAceH / kAceW + .5f);
    const float k = w / kAceW;
    const Img& body = sprite("ace", w, h);
    shadow(d, body, x, y + 5, 4, .38f);
    over(d, body, x, y);
    if (s.heat)
        glow(d, x + w * .5f, y + h * .66f, w * .46f, h * .55f, {255, 140, 40},
             .5f + .12f * std::sin(s.phase * .0628f));
    for (int i = 0; i < 4; ++i) {
        const float* q = kSpool[i];
        if (s.col[i] == kNoSpool)
            continue;
        const int sw = int(q[2] * k + .5f), sh = int(q[3] * k + .5f);
        const Img& lit = sprite("spool" + std::to_string(i + 1), sw, sh);
        const Rgb c = spool_rgb(s.col[i]);
        const int X = x + int(q[0] * k + .5f), Y = y + int(q[1] * k + .5f);
        for (int j = 0; j < sh && Y + j < d.h; ++j)
            for (int n = 0; n < sw && X + n < d.w; ++n) {
                if (X + n < 0 || Y + j < 0)
                    continue;
                const uint8_t* p = lit.at(n, j);
                uint8_t* o = d.at(X + n, Y + j);
                o[0] = uint8_t(std::min(255.f, o[0] + p[0] * c.b / 255));
                o[1] = uint8_t(std::min(255.f, o[1] + p[1] * c.g / 255));
                o[2] = uint8_t(std::min(255.f, o[2] + p[2] * c.r / 255));
            }
        const bool go = s.go == i;
        const float lx = x + kLed[i] * k, ly = y + 419.5f * k;
        const Rgb led = go ? Rgb{255, 179, 38} : Rgb{243, 255, 244};
        glow(d, lx, ly, 40 * k + 4, 14 * k + 4, go ? led : Rgb{170, 255, 190}, .7f);
        rounded(d, lx - 20 * k, ly - std::max(.8f, 4.5f * k), 40 * k, std::max(1.6f, 9 * k),
                std::max(.8f, 4.5f * k), led, 1);
    }
}

/// The U1 with its toolheads. Its picture is 680 x 869 at full size.
void machine(Img& d, int x, int y, int w, const ArtState& s, const float (*from)[2]) {
    const float k = w / 680.f;
    const int h = int(869 * k + .5f);
    static constexpr float dock[4] = {148, 245, 342, 439};
    const auto X = [&](float v) { return x + v * k; };
    const auto Y = [&](float v) { return y + v * k; };
    const Img& body = sprite("body", w, h);
    over(d, body, x, y);
    float hx[4], hy[4];
    for (int i = 0; i < 4; ++i) {
        const bool on = i == s.active;
        hx[i] = on && s.carriage >= 0 ? 110 + s.carriage * .43f : dock[i];
        hy[i] = on ? 48 : 20;
    }
    const auto draw_tube = [&](int i) {
        const float bx = X(hx[i]), by = Y(hy[i]), ax = from[i][0], ay = from[i][1],
                    m = (ay + by) / 2;
        tube(d, {ax, ay, ax, m + 3, bx, m - 5, bx, by}, k, s.head[i], 1,
             i == s.active && s.moving ? s.phase : -1);
    };
    const Img& head = sprite("head", int(90 * k + .5f), int(177 * k + .5f));
    for (int i = 0; i < 4; ++i)
        if (i != s.active) {
            draw_tube(i);
            over(d, head, int(X(hx[i] - 45) + .5f), int(Y(16) + .5f), 1.15f);
        }
    for (float v : {118.f, 166.f}) {
        const float t = std::max(2.f, 8 * k);
        rounded(d, X(60), Y(v), 560 * k, t, t / 2, {143, 146, 145}, 1);
        rounded(d, X(60), Y(v), 560 * k, t * .45f, t * .2f, {236, 237, 236}, 1);
    }
    if (s.active >= 0) {
        const int a = s.active;
        draw_tube(a);
        const Img& car = sprite("carriage", int(88 * k + .5f), int(170 * k + .5f));
        over(d, head, int(X(hx[a] - 45) + .5f), int(Y(48) + .5f), 1.15f);
        over(d, car, int(X(hx[a] - 44) + .5f), int(Y(104) + .5f));
    }
    over(d, body, x, y, 1, int(h * .3125f));
    for (int i = 0; i < 4; ++i)
        if (s.head[i] != kNoSpool)
            rounded(d, X(494 + 18 * i), Y(345), std::max(2.6f, 10 * k), std::max(2.6f, 10 * k),
                    std::max(1.3f, 5 * k), rgb(s.head[i]), 1);
}

void head_at(Img& d, int x, int y, int w, float bright = 1.15f) {
    const Img& h = sprite("head", w, int(w * 589 / 300.f + .5f));
    shadow(d, h, x, y + 4, 3, .45f);
    over(d, h, x, y, bright);
}

void stage(Img& d, bool dark) {
    const Rgb a{0x6a, 0x6c, 0x6d}, b{0x2b, 0x2d, 0x2f};
    for (int y = 0; y < d.h; ++y)
        for (int x = 0; x < d.w; ++x) {
            uint8_t* o = d.at(x, y);
            o[3] = 255;
            if (dark) {
                o[0] = 0x0e, o[1] = 0x0d, o[2] = 0x0c;
                continue;
            }
            const float q = std::min(1.f, std::hypot((x + .5f - d.w * .5f) / (d.w * .8f),
                                                     (y + .5f - d.h * .25f) / (d.h * .9f)));
            o[0] = uint8_t(a.b + (b.b - a.b) * q), o[1] = uint8_t(a.g + (b.g - a.g) * q);
            o[2] = uint8_t(a.r + (b.r - a.r) * q);
        }
}

/// One spool close up: the picture times the colour.
void spool_close(Img& d, const ArtState& s, bool crop, int y, int h) {
    const int i = std::clamp(s.slot, 0, 3);
    if (s.col[i] == kNoSpool)
        return;
    const Img& src = source("spool" + std::to_string(i + 1));
    if (!src.w)
        return;
    const Img big = crop ? resize(src, 26, 40, src.w - 52, 190, d.w, h)
                         : resize(src, 0, 0, src.w, src.h, d.w, h);
    const Rgb c = spool_rgb(s.col[i]);
    for (int j = std::max(0, -y); j < h && y + j < d.h; ++j)
        for (int x = 0; x < d.w; ++x) {
            const uint8_t* p = big.at(x, j);
            uint8_t* o = d.at(x, y + j);
            o[0] = uint8_t(std::max<float>(o[0], p[0] * c.b / 255));
            o[1] = uint8_t(std::max<float>(o[1], p[1] * c.g / 255));
            o[2] = uint8_t(std::max<float>(o[2], p[2] * c.r / 255));
        }
}

struct Data {
    Art kind;
    ArtState s;
    int w, h;
    bool dirty = true;
    lv_draw_buf_t* buf = nullptr;
    // Everything but the moving parts, kept between frames.
    Img still;
    ArtState still_of;
    bool has_still = false;
};

void render(Data& a) {
    Img d(a.w, a.h);
    const ArtState& s = a.s;
    stage(d, a.kind == Art::Spool || a.kind == Art::Wall);
    const auto ace_centred = [&](int w, int y) { ace(d, (a.w - w) / 2, y, w, s); };
    switch (a.kind) {
    case Art::Home:
        ace(d, 134, 5, 256, s);
        break;
    case Art::Unit:
        ace(d, 122, 13, 274, s);
        break;
    case Art::UnitTile:
        ace_centred(a.h > 200 ? 186 : 163, a.h > 200 ? 60 : 2);
        break;
    case Art::Printing: {
        constexpr int w = 152, x = 20, y = 6;
        // The unit above does not move, so only the printer is drawn on each step.
        ArtState key;
        key.col = s.col, key.go = s.go;
        if (!a.has_still || !(a.still_of == key)) {
            ace(d, x, y, w, s);
            a.still = d, a.still_of = key, a.has_still = true;
        } else {
            d = a.still;
        }
        float from[4][2];
        for (int i = 0; i < 4; ++i)
            from[i][0] = x + kLed[i] * w / kAceW, from[i][1] = y + w * .6f;
        machine(d, 11, 126, 170, s, from);
        break;
    }
    case Art::Loading: {
        constexpr int w = 250;
        // The unit slides so that the bay in use stands over the head.
        const int x = std::clamp(a.w / 2 - bay_x(s.slot, w), a.w - w - 8, 8);
        const float sx = x + kLed[std::clamp(s.slot, 0, 3)] * w / kAceW, cx = a.w / 2.f;
        ace(d, x, 8, w, s);
        tube(d, {sx, 158, sx, 184, cx, 164, cx, 196}, .85f, s.col[std::clamp(s.slot, 0, 3)],
             s.fill / 1000.f, s.moving ? s.phase : -1);
        head_at(d, a.w / 2 - 33, 186, 66);
        if (s.heat)
            glow(d, cx, 186 + 66 * 1.86f, 17, 12, {255, 150, 40}, 1);
        break;
    }
    case Art::Dry:
        ace_centred(186, 3);
        break;
    case Art::Spool:
        spool_close(d, s, false, -4, a.h + 8);
        break;
    case Art::Wall:
        spool_close(d, s, true, a.h < 100 ? -40 : -14, a.h < 100 ? 150 : a.h + 36);
        for (int y = 0; y < a.h; ++y) { // a dark foot for the text
            const float t = std::clamp((y - (a.h - 74)) / 38.f, 0.f, 1.f);
            if (t > 0)
                for (int x = 0; x < a.w; ++x)
                    mix(d.at(x, y), 8, 8, 9, t * .86f);
        }
        break;
    case Art::Head:
    case Art::HeadTall: {
        const int w = a.kind == Art::Head ? 65 : 76, y = 10;
        head_at(d, (a.w - w) / 2, y, w);
        if (s.heat)
            glow(d, a.w / 2.f, y + w * 1.93f, 18, 13, {255, 160, 50}, 1);
        break;
    }
    case Art::Fault: {
        const float cx = a.w / 2.f;
        tube(d, {cx, -6, cx, 40, cx, 80, cx, 122}, 1, s.col[std::clamp(s.slot, 0, 3)],
             s.fill / 1000.f);
        glow(d, cx, 200, 66, 100, {255, 90, 72}, .55f + .2f * std::sin(s.phase * .0628f));
        head_at(d, a.w / 2 - 45, 112, 90, 1.12f);
        break;
    }
    }
    // Rounded corners
    constexpr float r = 12;
    for (int y = 0; y < int(r); ++y)
        for (int x = 0; x < int(r); ++x) {
            const float cov = std::clamp(r + .5f - std::hypot(r - x - .5f, r - y - .5f), 0.f, 1.f);
            const auto al = uint8_t(255 * cov);
            d.at(x, y)[3] = d.at(a.w - 1 - x, y)[3] = al;
            d.at(x, a.h - 1 - y)[3] = d.at(a.w - 1 - x, a.h - 1 - y)[3] = al;
        }
    if (!a.buf)
        a.buf = lv_draw_buf_create(a.w, a.h, LV_COLOR_FORMAT_ARGB8888, 0);
    if (!a.buf)
        return;
    for (int y = 0; y < a.h; ++y)
        std::memcpy(a.buf->data + size_t(y) * a.buf->header.stride, d.at(0, y), size_t(a.w) * 4);
    lv_image_cache_drop(a.buf);
}

Data* data_of(lv_obj_t* o) {
    return o ? static_cast<Data*>(lv_obj_get_user_data(o)) : nullptr;
}

void on_draw(lv_event_t* e) {
    lv_obj_t* o = lv_event_get_target_obj(e);
    Data* a = data_of(o);
    lv_layer_t* layer = lv_event_get_layer(e);
    if (!a || !layer)
        return;
    if (a->dirty) {
        render(*a);
        a->dirty = false;
    }
    if (!a->buf)
        return;
    lv_draw_image_dsc_t dsc;
    lv_draw_image_dsc_init(&dsc);
    dsc.src = a->buf;
    lv_area_t c;
    lv_obj_get_coords(o, &c);
    lv_draw_image(layer, &dsc, &c);
}

void on_delete(lv_event_t* e) {
    lv_obj_t* o = lv_event_get_target_obj(e);
    if (Data* a = data_of(o)) {
        if (a->buf) {
            lv_image_cache_drop(a->buf);
            lv_draw_buf_destroy(a->buf);
        }
        delete a;
        lv_obj_set_user_data(o, nullptr);
    }
}

} // namespace

int bay_x(int i, int w) {
    return int(kLed[std::clamp(i, 0, 3)] * w / kAceW + .5f);
}

lv_obj_t* art_create(lv_obj_t* parent, Art kind, int x, int y, int w, int h) {
    lv_obj_t* o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    auto a = std::make_unique<Data>();
    a->kind = kind, a->w = w, a->h = h;
    lv_obj_set_user_data(o, a.release());
    lv_obj_add_event_cb(o, on_draw, LV_EVENT_DRAW_MAIN, nullptr);
    lv_obj_add_event_cb(o, on_delete, LV_EVENT_DELETE, nullptr);
    return o;
}

void art_set(lv_obj_t* o, const ArtState& s) {
    Data* a = data_of(o);
    if (!a || a->s == s)
        return;
    a->s = s;
    a->dirty = true;
    lv_obj_invalidate(o);
}

ArtState art_get(lv_obj_t* o) {
    Data* a = data_of(o);
    return a ? a->s : ArtState{};
}

} // namespace helix::mp
