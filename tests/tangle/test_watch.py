"""The judgement of the tangle watch and its Klipper side, with fakes.
    python3 -I tests/tangle/test_watch.py"""
import logging
import os
import random
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
pkg = types.ModuleType('extras')
pkg.__path__ = [os.path.join(HERE, '..', '..', 'multiace', 'klipper',
                             'extras')]
sys.modules['extras'] = pkg
from extras import ace_tangle as T      # noqa: E402

logging.disable(logging.CRITICAL)


class Unit:
    """The assist loop of the firmware, 10 ms steps: a refill starts below
    `low` mm of buffer and ends when it is full. The timer runs while the motor
    pulls, from the start or from the last 13 mm, and holds while it rests."""

    def __init__(self, cap=30., low=5., speed=50., level=None):
        self.cap, self.low, self.speed = cap, low, speed
        self.level = cap if level is None else level
        self.t = self.ext = 0.
        self.timer = self.count = 0
        self.running = self.stuck = self.clogged = False
        self.assisting = True
        self.began = self.wheel = self.turn = 0.

    def step(self, rate, dt=.01):
        self.t += dt
        self.ext += rate * dt
        taken = 0. if self.clogged else rate * dt
        self.level = max(0., self.level - taken)
        if not self.assisting:
            self.level = self.cap
            return
        if not self.running and self.level < self.low:
            self.running, self.began = True, self.t
            self.wheel = self.turn = 0.
            self.count += 1
        if self.running:
            self.turn += self.speed * dt
            if self.turn >= 13.:
                self.turn = 0.
                self.count += 1
            if not self.stuck:
                self.level += self.speed * dt
                self.wheel += self.speed * dt
                if self.wheel >= 13.:
                    self.wheel, self.began = 0., self.t
            self.timer = int((self.t - self.began) * 1000)
            if self.level >= self.cap:
                self.running = False


def run(watch, unit, seconds, rate=5., poll=1.):
    """Print; returns (verdict, seconds, mm) of the first verdict."""
    t0, e0, due = unit.t, unit.ext, unit.t
    while unit.t - t0 < seconds:
        unit.step(rate(unit.t) if callable(rate) else rate)
        if unit.t >= due:
            due += poll() if callable(poll) else poll
            v = watch.sample(unit.t, unit.ext, unit.timer, unit.count,
                             unit.assisting)
            if v:
                return v, unit.t - t0, unit.ext - e0
    return None


class Judge(unittest.TestCase):
    def test_healthy_at_every_speed(self):
        for rate in (.05, .3, 1, 3, 5, 10, 15, 25):
            for poll in (.5, 1., 2.3):
                w = T.TangleWatch()
                self.assertIsNone(run(w, Unit(), 900, rate, poll),
                                  (rate, poll))

    def test_healthy_uneven(self):
        for seed in range(12):
            r = random.Random(seed)
            speed = {}
            w = T.TangleWatch()
            u = Unit(cap=r.uniform(15, 80))
            self.assertIsNone(run(
                w, u, 1500,
                lambda t: speed.setdefault(int(t / 4), r.choice(
                    (-1., 0., 0., 2., 8., 20.))),
                lambda: r.uniform(.8, 3.)))

    def test_tangle_is_found_quickly(self):
        for rate in (2, 5, 12, 20):
            w, u = T.TangleWatch(), Unit()
            self.assertIsNone(run(w, u, 200, rate))
            u.stuck = True
            v, secs, mm = run(w, u, 120, rate)
            self.assertEqual(v, 'stuck')
            # what is left in the buffer, the limit, one report
            self.assertLess(secs, 30. / rate + 6 + 2.1)

    def test_tangle_at_the_start_of_a_print(self):
        w, u = T.TangleWatch(), Unit(level=0.)
        u.stuck = True
        self.assertEqual(run(w, u, 30)[0], 'stuck')

    def test_slow_print_needs_filament_used(self):
        w, u = T.TangleWatch(), Unit(level=0.)
        u.stuck = True
        v, secs, mm = run(w, u, 200, .5)
        self.assertEqual(v, 'stuck')
        self.assertGreaterEqual(mm, T.TANGLE_USED)

    def test_standing_extruder_never_counts(self):
        w, u = T.TangleWatch(), Unit(level=0.)
        u.stuck = True
        self.assertIsNone(run(w, u, 600, 0.))

    def test_dragging_spool_that_still_feeds(self):
        # The motor slips and never rests, the wheel follows the extruder.
        for rate in (.3, .5, 1, 1.5, 2, 2.1, 2.5, 4, 8):
            w, t, began, moved, count = T.TangleWatch(), 0., 0., 0., 0
            for i in range(1, 60000):
                t += .01
                moved += rate * .01
                if moved >= 13.6:
                    moved, began = 0., t
                if i % 26 == 0:
                    count += 1
                if i % 100 == 0:
                    self.assertIsNone(w.sample(
                        t, t * rate, (t - began) * 1000, count), rate)

    def visits(self, seconds, rate, stuck, layers=40, seed=0):
        # Two lanes of one unit in turn; the second one can be stuck.
        w, r = T.TangleWatch(), random.Random(seed)
        lanes = [Unit(level=20.), Unit(level=20.)]
        shown = 0
        for layer in range(layers):
            for n, u in enumerate(lanes):
                u.stuck = stuck and n == 1 and layer > 4
                u.running = False       # the host arms the lane again
                w.switch(n)
                first = u.count
                due = r.random()
                for i in range(int(seconds * 100)):
                    u.step(rate)
                    if u.running or u.count != first:
                        shown = u.timer
                    if i * .01 >= due:
                        due += 1.
                        if w.sample(1000 * layer + 500 * n + i * .01,
                                    1e5 * n + u.ext, shown,
                                    lanes[0].count + lanes[1].count):
                            return layer, n
        return None

    def test_short_visits(self):
        for seconds in (4, 5, 6, 8, 20):
            for seed in range(5):
                got = self.visits(seconds, 6., True, seed=seed)
                self.assertIsNotNone(got, seconds)
                self.assertEqual(got[1], 1)
                self.assertLessEqual(got[0], 20)

    def test_short_visits_healthy(self):
        for seconds in (2, 3, 5, 9, 25):
            for rate in (.3, 2, 6, 15, 20):
                for seed in range(3):
                    self.assertIsNone(self.visits(seconds, rate, False,
                                                  seed=seed))

    def test_two_hangs_with_filament_between(self):
        w, u = T.TangleWatch(), Unit(level=0.)
        for _ in range(4):
            w.switch(1)
            u.stuck, u.running, u.level = True, False, 0.
            self.assertIsNone(run(w, u, 4.5))   # leaves in a hang
            w.switch(0)
            w.switch(1)
            u.stuck = False
            self.assertIsNone(run(w, u, 120))   # and all is well again
        self.assertEqual(w.carry, {})

    def test_visits_of_changing_length(self):
        for a, b in (((4, 6), (3, 2)), ((4.5, 6), (3, 3)), ((5, 5), (3, 3))):
            w, u = T.TangleWatch(), Unit(level=0.)
            u.stuck, got = True, None
            for layer in range(30):
                w.switch(0)
                w.switch(1)
                u.running = False
                got = got or run(w, u, *(b if layer % 2 else a))
            self.assertEqual(got and got[0], 'stuck', (a, b))

    def test_short_hang_is_harmless(self):
        w, u = T.TangleWatch(), Unit()
        run(w, u, 100)
        for _ in range(20):
            u.stuck = True
            self.assertIsNone(run(w, u, 5, 5.))
            u.stuck = False
            self.assertIsNone(run(w, u, 20))

    def test_held_timer_never_counts(self):
        # A timer that stays high while the motor rests is old news.
        w = T.TangleWatch()
        for i in range(500):
            self.assertIsNone(w.sample(i, i * .2, 9000, i // 5))

    def test_clog(self):
        w, u = T.TangleWatch(), Unit()
        run(w, u, 200)
        u.clogged = True
        v, secs, mm = run(w, u, 300)
        self.assertEqual(v, 'no_draw')
        self.assertLessEqual(mm, T.NO_DRAW_GAPS * 75 + 10)

    def test_clog_needs_a_healthy_past(self):
        w, u = T.TangleWatch(), Unit()
        u.clogged = True
        self.assertIsNone(run(w, u, 600))

    def test_resting_unit_is_no_clog(self):
        w, u = T.TangleWatch(), Unit()
        run(w, u, 200)
        u.assisting = False
        self.assertIsNone(run(w, u, 600))
        u.assisting = True
        self.assertIsNone(run(w, u, 200))

    def test_restart_keeps_the_learned(self):
        w, u = T.TangleWatch(), Unit()
        run(w, u, 200)
        n = w.refills
        w.restart()
        self.assertEqual(w.refills, n)
        self.assertIsNone(run(w, u, 200))


class Reactor:
    NOW, NEVER = 0., 9e99

    def __init__(self):
        self.now, self.timers = 0., []

    def monotonic(self):
        return self.now

    def register_timer(self, cb, when):
        self.timers.append(cb)

    def flush(self):
        todo, self.timers = self.timers, []
        for cb in todo:
            assert cb(self.now) == self.NEVER


class Fake(T.TangleMixin):
    def __init__(self, enabled=True):
        self.reactor, self.unit = Reactor(), Unit()
        self.state, self.scripts, self.popups = 'printing', [], []
        self.warned, self.stopped = [], []
        self.pause_works, self.during_wait = True, None
        self.ex = types.SimpleNamespace(
            extruder_index=1, find_past_position=lambda t: self.unit.ext)
        self.toolhead = types.SimpleNamespace(get_extruder=lambda: self.ex)
        self.gcode = types.SimpleNamespace(run_script=self._script)
        em = types.SimpleNamespace(
            list=types.SimpleNamespace(MODULE_ID_FEEDING=525),
            raise_exception_async=lambda **k: self.popups.append(k))
        objs = {'exception_manager': em, 'mcu': types.SimpleNamespace(
            estimated_print_time=lambda t: t)}
        self.printer = types.SimpleNamespace(
            lookup_object=lambda n, d=None: objs.get(n, d))
        self._ace_devices, self._connected_per_ace = ['a'], {0: True}
        self._reconnecting_per_ace, self._swap_in_progress = {}, False
        self._auto_feed_enabled, self._fa_context = True, 'print'
        self._pickcheck_active = self.loading = self.calib = False
        self.timer_cap = True
        self._head_source = {1: {'ace_index': 0, 'slot': 1}}
        self._gate_status_per_ace = {0: [1, 1, 1, 1]}
        self._tangle_init(types.SimpleNamespace(
            getboolean=lambda n, d: enabled,
            getfloat=lambda n, d, **k: d))

    def _script(self, s):
        self.scripts.append(s)
        if s == '' and self.during_wait:
            self.during_wait()
        if s == 'PAUSE' and self.pause_works:
            self.state = 'paused'

    _cap = lambda s, i, n: s.timer_cap
    _head_loading = lambda s, h: s.loading
    _is_actively_printing = lambda s: s.state == 'printing'
    _is_flow_calibrating = lambda s: s.calib
    head_uses_ace = lambda s, h: True
    _disp = _raw = lambda s, n: n + 1
    _t = lambda s, k, **a: k + ' ' + repr(sorted(a))
    log_warn = lambda s, m: s.warned.append(m)
    _stop_fa_for_head = lambda s, h, why='': s.stopped.append(h)

    def go(self, seconds, rate=5.):
        for _ in range(int(seconds)):
            for _ in range(100):
                if self.state == 'printing':
                    self.unit.step(rate)
            self.reactor.now += 1.
            slots = [{'slot_status': 'ready'} for _ in range(4)]
            slots[1]['slot_status'] = ('assisting' if self.unit.assisting
                                       else 'ready')
            self._tangle_status(0, {'cont_assist_time': self.unit.timer,
                                    'feed_assist_count': self.unit.count,
                                    'slots': slots})
            self.reactor.flush()

    pauses = property(lambda s: s.scripts.count('PAUSE'))


class Glue(unittest.TestCase):
    def test_pause_once_with_message(self):
        f = Fake()
        f.go(200)
        self.assertEqual(f.scripts, [])
        f.unit.stuck = True
        f.go(60)
        self.assertEqual(f.state, 'paused')
        self.assertEqual((f.pauses, len(f.popups), f.stopped), (1, 1, [1]))
        self.assertEqual(f.popups[0]['index'], 1)
        self.assertIn('tangle_stuck', f.popups[0]['message'])

    def test_resume_still_stuck_and_freed(self):
        f = Fake()
        f.unit.stuck = True
        f.go(60)
        for stuck, want in ((True, 2), (False, 2)):
            f.unit.stuck, f.unit.running = stuck, False
            f._tangle_reset(False)
            f.state = 'printing'
            f.go(60)
            self.assertEqual(f.pauses, want)

    def test_refused_pause_is_tried_again_told_once(self):
        f = Fake()
        f.unit.stuck, f.pause_works = True, False
        f.go(100)
        self.assertGreater(f.pauses, 3)
        self.assertEqual((len(f.popups), f.stopped), (1, []))
        f.pause_works = True
        f.go(20)
        self.assertEqual(f.state, 'paused')

    def test_over_while_waiting(self):
        f = Fake()
        f.unit.stuck = True
        f.during_wait = lambda: setattr(f, 'state', 'cancelled')
        f.go(60)
        self.assertEqual((f.pauses, f.popups), (0, []))

    def test_off_only_tells_once(self):
        f = Fake(enabled=False)
        f.unit.stuck = True
        f.go(200)
        self.assertEqual((f.pauses, len(f.warned)), (0, 1))

    def test_never_outside_a_plain_print(self):
        for name, value in (
                ('state', 'paused'), ('state', 'standby'),
                ('_fa_context', 'load'), ('_auto_feed_enabled', False),
                ('_swap_in_progress', True), ('loading', True),
                ('calib', True), ('_pickcheck_active', True),
                ('_v2_active_rev_assist', True), ('timer_cap', False),
                ('_reconnecting_per_ace', {0: True}), ('_head_source', {}),
                ('_head_source', {1: {'ace_index': 1, 'slot': 1}}),
                ('_head_source', {1: {'ace_index': 0, 'slot': 1,
                                      'load_failed': True}}),
                ('toolhead', None)):
            f = Fake()
            f.unit.stuck = True
            setattr(f, name, value)
            if name == 'state':     # the unit goes on, the print does not
                f.go = lambda s, g=f: [
                    g.unit.step(5) or g._tangle_status(0, {
                        'cont_assist_time': g.unit.timer, 'slots': []})
                    for _ in range(3000)]
            f.go(60)
            self.assertEqual((f.pauses, f.warned), (0, []), name)

    def test_end_of_the_spool(self):
        f = Fake()
        f.go(100)
        f._gate_status_per_ace[0][1] = 0
        f.unit.stuck = True
        f.go(5)
        f._gate_status_per_ace[0][1] = 1    # new spool in the slot
        f.go(60)
        self.assertEqual(f.pauses, 0)
        f._swap_in_progress = True          # a swap of another head
        f.go(2)
        f._swap_in_progress = False
        f.go(60)
        self.assertEqual(f.pauses, 0)
        f._head_source[1] = {'ace_index': 0, 'slot': 1}     # loaded again
        f.go(60)
        self.assertEqual(f.pauses, 1)

    def test_next_print_on_the_same_end(self):
        f = Fake()
        f.go(100)
        f._gate_status_per_ace[0][1] = 0
        f.go(5)
        f._gate_status_per_ace[0][1] = 1
        f._tangle_reset(True)
        f.unit.stuck = True
        f.go(60)
        self.assertEqual(f.pauses, 0)

    def test_reload_from_the_screen(self):
        f = Fake()
        f.go(100)
        f._gate_status_per_ace[0][1] = 0
        f.go(20)
        f.state = 'paused'
        f.go(5)
        f._gate_status_per_ace[0][1] = 1
        f._head_source[1] = {'ace_index': 0, 'slot': 1}
        f._tangle_reset(False)
        f.state = 'printing'
        f.go(100)
        self.assertEqual(f.pauses, 0)
        f.unit.stuck = True
        f.go(60)
        self.assertEqual(f.pauses, 1)

    def test_pause_macro_fails_after_the_stop(self):
        f = Fake()
        f.unit.stuck = True

        def script(s):
            f.scripts.append(s)
            if s == 'PAUSE':
                f.state = 'paused'
                raise ValueError('macro')
        f.gcode.run_script = script
        f.go(60)
        self.assertEqual((f.state, f.pauses, f.stopped), ('paused', 1, [1]))

    def test_bad_reports_never_raise(self):
        f = Fake()
        for bad in ({}, {'slots': None}, {'cont_assist_time': 'x'},
                    {'slots': [None] * 4}, {'feed_assist_count': []}):
            f._tangle_status(0, bad)
        f._gate_status_per_ace = None
        f._tangle_status(0, {})
        self.assertEqual(f.pauses, 0)


if __name__ == '__main__':
    unittest.main()
