// stockshim.so : lets the printer's own screen program run behind ours.
// It gets a picture in shared memory in place of /dev/fb0 and touches from a pipe in place of the touch panel.
// Preloaded only into that one program; nothing of the maker's file is changed or copied.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <linux/input.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>

enum { W = 480, H = 320, STRIDE = W * 4 };
static int (*r_open)(const char*, int, ...), (*r_ioctl)(int, unsigned long, ...), (*r_close)(int);
static FILE* (*r_fopen)(const char*, const char*);
static int fb_fd = -1, touch_fd = -1;
static char p_fb[128], p_touch[128], p_bl[128], p_drm[128];

static void init(void) {
    if (r_open) return;
    r_ioctl = dlsym(RTLD_NEXT, "ioctl"); r_close = dlsym(RTLD_NEXT, "close");
    r_fopen = dlsym(RTLD_NEXT, "fopen"); r_open = dlsym(RTLD_NEXT, "open");
    const char* d = getenv("STOCK_DIR"); if (!d) d = "/tmp/stock";
    snprintf(p_fb, sizeof p_fb, "%s/fb", d); snprintf(p_touch, sizeof p_touch, "%s/touch", d);
    snprintf(p_bl, sizeof p_bl, "%s/bl_power", d); snprintf(p_drm, sizeof p_drm, "%s/panel", d);
}
__attribute__((constructor)) static void start(void) {
    init(); unsetenv("LD_PRELOAD");                 // programs it starts run normally
    prctl(PR_SET_PDEATHSIG, SIGTERM);               // never outlives our screen
}
static const char* map(const char* p, int* kind) {
    *kind = 0; if (!p) return p;
    if (!strcmp(p, "/dev/fb0")) { *kind = 1; return p_fb; }
    if (!strcmp(p, "/dev/input/event0")) { *kind = 2; return p_touch; }
    if (!strcmp(p, "/sys/class/backlight/backlight/bl_power")) { *kind = 3; return p_bl; } // our screen owns the light
    if (!strcmp(p, "/sys/class/drm/card0-DPI-1/status")) { *kind = 3; return p_drm; }        // and the panel
    return p;
}
int open(const char* p, int fl, ...) {
    init(); mode_t m = 0; if (fl & (O_CREAT | O_TMPFILE)) { va_list a; va_start(a, fl); m = va_arg(a, int); va_end(a); }
    int k; const char* q = map(p, &k);
    if (k == 1) { int fd = r_open(q, O_RDWR | O_CREAT | O_CLOEXEC, 0600); if (fd >= 0 && ftruncate(fd, STRIDE * H)) {} return fb_fd = fd; }
    if (k == 2) { mkfifo(q, 0600); return touch_fd = r_open(q, O_RDWR | O_NONBLOCK | O_CLOEXEC); }
    if (k == 3) return r_open(q, fl | O_CREAT, 0600);
    return r_open(q, fl, m);
}
int open64(const char* p, int fl, ...) __attribute__((alias("open")));
FILE* fopen(const char* p, const char* mode) { init(); int k; return r_fopen(map(p, &k), mode); }
FILE* fopen64(const char* p, const char* mode) __attribute__((alias("fopen")));
int close(int fd) { init(); if (fd >= 0 && fd == fb_fd) fb_fd = -1; if (fd >= 0 && fd == touch_fd) touch_fd = -1; return r_close(fd); }

static int touch_ioctl(unsigned long rq, void* arg) {
    const unsigned n = _IOC_NR(rq), sz = _IOC_SIZE(rq);
    if (_IOC_TYPE(rq) != 'E') { errno = ENOTTY; return -1; }
    if (_IOC_DIR(rq) == _IOC_READ) memset(arg, 0, sz);
    unsigned char* b = arg;
#define SET(x) do { if ((x) / 8u < sz) b[(x) / 8] |= 1 << ((x) % 8); } while (0)
    if (n == _IOC_NR(EVIOCGNAME(0))) { snprintf(arg, sz, "tlsc6x_touch"); return 13; }
    if (n == _IOC_NR(EVIOCGID)) { ((struct input_id*)arg)->bustype = BUS_I2C; return 0; }
    if (n == _IOC_NR(EVIOCGPROP(0))) { SET(INPUT_PROP_DIRECT); return sz; }
    if (n == 0x20) { SET(EV_SYN); SET(EV_KEY); SET(EV_ABS); return sz; }
    if (n == 0x20 + EV_KEY) { SET(BTN_TOUCH); return sz; }
    if (n == 0x20 + EV_ABS) { SET(ABS_MT_SLOT); SET(ABS_MT_POSITION_X); SET(ABS_MT_POSITION_Y); SET(ABS_MT_TRACKING_ID); return sz; }
    if (n >= 0x40 && n < 0x40 + ABS_CNT && _IOC_DIR(rq) == _IOC_READ) {
        struct input_absinfo* a = arg; const unsigned c = n - 0x40;
        a->maximum = c == ABS_MT_POSITION_X ? W : c == ABS_MT_POSITION_Y ? H : c == ABS_MT_SLOT ? 1 : c == ABS_MT_TRACKING_ID ? 65535 : 0;
        return 0;
    }
    return 0;
}
int ioctl(int fd, unsigned long rq, ...) {
    init(); va_list a; va_start(a, rq); void* arg = va_arg(a, void*); va_end(a);
    if (fd >= 0 && fd == fb_fd) {
        if (rq == FBIOGET_VSCREENINFO) {
            struct fb_var_screeninfo* v = arg; memset(v, 0, sizeof *v);
            v->xres = v->xres_virtual = W; v->yres = v->yres_virtual = H; v->bits_per_pixel = 32;
            v->red.offset = 16; v->green.offset = 8; v->red.length = v->green.length = v->blue.length = 8;
            v->height = 217; v->width = 136; v->accel_flags = 1;
        } else if (rq == FBIOGET_FSCREENINFO) {
            struct fb_fix_screeninfo* f = arg; memset(f, 0, sizeof *f); strcpy(f->id, "rockchipdrmfb");
            f->smem_len = STRIDE * H; f->line_length = STRIDE; f->visual = FB_VISUAL_TRUECOLOR; f->xpanstep = f->ypanstep = 1;
        }
        return 0; // pan, blank and put are not needed
    }
    if (fd >= 0 && fd == touch_fd) return touch_ioctl(rq, arg);
    return r_ioctl(fd, rq, arg);
}
