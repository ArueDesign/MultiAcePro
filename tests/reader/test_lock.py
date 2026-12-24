"""Patch 0008: a lane whose filament is in a toolhead is never moved."""
import logging
import types
import unittest
from unittest import mock

import load
from load import make_ace, new, old, reader
from sim import Mifare, Unit

logging.disable(logging.CRITICAL)
UID = '899334FC'


class Refused(Exception):
    pass


def loaded(load_, sensor=True, heads=(0,), staged=None, uid=UID):
    u = Unit()
    u.cards[0] = Mifare(uid, at=100)
    a = make_ace(load_, u)
    a._get_heads_for_ace_slot = lambda i, s: list(heads) if s == 0 else []
    a._bg_staged = {0: staged} if staged else {}
    obj = (types.SimpleNamespace(get_status=lambda t: {'filament_detected': sensor})
           if sensor is not None else None)
    a.printer = types.SimpleNamespace(
        lookup_object=lambda n, d=None: obj if 'motion_sensor' in n else d)
    a._disp = lambda n: n + 1
    a._ace_error = lambda g, m, code=0: Refused(m)
    a._connected_per_ace = {0: True}
    a._v2_any_slot_active = lambda i: False
    a._active_device_index = 0
    a.aborts, a.preloads, a.reads = [], [], []
    a._insert_verified_abort = lambda i, s: a.aborts.append(s) or 20
    a._pre_load = a.preloads.append
    a._insert_uid_read = lambda i, s, d='auto': a.reads.append((s, d))
    u.moves.clear()
    return a, u


class Gcmd:
    def __init__(self, **p):
        self.p = p

    def get_int(self, n, d=None, **kw):
        return self.p.get(n, d)

    def get(self, n, d=None, **kw):
        return self.p.get(n, d)

    def respond_info(self, *a, **k):
        pass


class Commands(unittest.TestCase):
    def test_read_and_write_refuse_a_loaded_lane(self):
        for kw in ({}, {'heads': (), 'staged': (0, 0)}, {'sensor': None},
                   {'sensor': False}):
            for name in ('cmd_ACE_TAG_READ', 'cmd_ACE_TAG_WRITE'):
                a, u = loaded(new, **kw)
                a.tag_write_format, a.tag_write_uid_sku = 'openspool', 1
                with self.assertRaisesRegex(Refused, 'unload it first'):
                    getattr(a, name)(Gcmd(ACE=0, SLOT=0, MATERIAL='PLA', COLOR='FFFFFF'))
                self.assertEqual(u.moves, [])

    def test_a_free_lane_passes(self):
        a, u = loaded(new, heads=())
        a._refuse_loaded_lane(Gcmd(), 0, 0)
        a._tag_read_guards(Gcmd(), 0, 0)
        a._gate_status_per_ace[0][0] = 0
        self.assertIsNone(a._lane_in_use(0, 0))


class Insert(unittest.TestCase):
    PATHS = ('_insert_read_then_preload', '_insert_tag_read_safe')

    def test_blip_on_a_loaded_lane_moves_nothing(self):
        for path in self.PATHS:
            for kw in ({}, {'sensor': None}, {'heads': (), 'staged': (0, 0)}):
                a, u = loaded(new, **kw)
                getattr(a, path)(0, 0)
                self.assertEqual((a.reads, a.preloads, a.aborts), ([], [], [0]))
                self.assertEqual(a._insert_read_running, set())

    def test_v200_did_move_it(self):
        a, u = loaded(old)
        a._insert_read_then_preload(0, 0)
        self.assertEqual((a.reads, a.preloads), ([(0, 'auto')], [0]))

    def test_new_spool_still_reads(self):
        for kw in ({'heads': ()}, {'sensor': False}):
            a, u = loaded(new, **kw)
            a._insert_read_then_preload(0, 0)
            self.assertEqual((a.reads, a.preloads, a.aborts),
                             ([(0, 'auto')], [0], []))
            a, u = loaded(new, **kw)
            a._insert_tag_read_safe(0, 0, 30)
            self.assertEqual((a.reads, a.preloads), ([(0, 30)], []))


class Lane:
    """One lane with the real _insert_verified_abort: a decoder that follows
    the unit's own pull-in and the filament that a print takes, the head
    sensor, print_stats, the slot_status the unit answers, and the stops that
    were sent. pull: a real new spool (behind the old tail when the lane is
    in a head, so the print does not move it), else a presence blip. lag: the
    unit is still in feed assist, and drops stops, for this long before the
    pull-in starts. status: a fixed answer; None = no answer."""

    def __init__(self, load_, state='standby', pull=False, start=500,
                 heads=(0,), sensor=True, change=None, lag=0.0, status=''):
        self.a, self.u = a, u = loaded(load_, sensor, heads)
        self.pull, self.pulled, self.fed = pull, start, 0.0
        self.spool, self.lag, self.status = pull, lag, status
        self.feeds = bool(heads) and sensor is not False
        self.asked, self.hit = 0, []
        self.t0 = self.at = u.now
        self.change = change                # (seconds, print state)
        self.ps = types.SimpleNamespace(state=state)
        find = a.printer.lookup_object
        a.printer.lookup_object = lambda n, d=None: (
            self.ps if n == 'print_stats' else find(n, d))
        cap = a._cap
        a._cap = lambda i, n, d=None: (
            n in ('insert_bites_while_busy', 'has_slot_status_truth')
            or cap(i, n, d))
        a.send_request_to = lambda i, req, cb: self.answer(req, cb)
        a._ace_models = {}
        a._read_decoder = lambda i, s: self.decoder()
        a._stop_feeding = lambda s, idx=None: self.stop()
        for n in ('_insert_verified_abort', '_is_actively_printing'):
            setattr(a, n, types.MethodType(
                getattr(load_('ace').MultiAce, n), a))
        a._v2_slot_rfid = lambda i, s: 0
        self.stops = []

    def tick(self):
        now = self.u.now
        if self.change and now - self.t0 >= self.change[0]:
            self.ps.state, self.change = self.change[1], None
        if self.pull and now - self.t0 > self.lag:
            if self.lag and self.at - self.t0 <= self.lag:
                self.pulled = self.fed = 0          # a new command
                self.at = self.t0 + self.lag
            self.pulled += 60 * (now - self.at)
        if self.ps.state == 'printing' and (
                not self.spool or now - self.t0 <= self.lag):
            self.fed += 5 * (now - self.at)
        self.at = now

    def slot_status(self):
        self.tick()
        if self.pull and self.at - self.t0 >= self.lag:
            return 'preloading'
        if self.lag and self.pull:
            return 'assisting'
        return ('assisting' if self.ps.state == 'printing' and self.feeds
                and not self.spool else 'ready')

    def answer(self, req, cb):
        assert req == {'method': 'get_status'}, req
        self.asked += 1
        st = self.slot_status() if self.status == '' else self.status
        if st is not None:
            cb(self=self.a, response={'code': 0, 'result': {'slots': [
                {'index': n, 'slot_status': st if n == 0 else 'ready'}
                for n in range(4)]}})

    def decoder(self):
        self.tick()
        return int(self.pulled + self.fed)

    def stop(self):
        st = self.slot_status()
        self.stops.append((round(self.u.now - self.t0, 1), self.ps.state))
        self.hit.append(st)
        if st == 'preloading':
            self.pull = False

    def run(self, path):
        """The stops and what the abort returned."""
        depth = []
        real = self.a._insert_verified_abort
        self.a._insert_verified_abort = lambda i, s: depth.append(
            real(i, s)) or depth[-1]
        # these paths only log an error; here it must not go unseen
        with mock.patch.object(logging, 'exception',
                               side_effect=AssertionError('exception')):
            getattr(self.a, path)(0, 0)
        return self.stops, depth


class Abort(unittest.TestCase):
    """The stop on the wire is also the stop of the feed assist."""

    def test_blip_while_paused_then_resume(self):
        for path in Insert.PATHS:
            for start in (0, 500, 5000, -300):
                for after in (0.1, 0.5, 2, 5, 9):
                    lane = Lane(new, 'paused', start=start,
                                change=(after, 'printing'))
                    self.assertEqual(lane.run(path), ([], []))
                    self.assertEqual((lane.a.reads, lane.a.preloads),
                                     ([], []))

    def test_print_starts_during_an_idle_abort(self):
        for path in Insert.PATHS:
            for start in (0, 500):
                for after in (0.1, 0.5, 1, 1.6, 3, 7.9):
                    for pull in (False, True):
                        lane = Lane(new, start=start, pull=pull,
                                    change=(after, 'printing'))
                        stops, _ = lane.run(path)
                        if not pull:
                            self.assertNotIn('printing',
                                             [s for _, s in stops])
                            continue
                        # the unit's own pull-in: stopped once, never the
                        # feed assist
                        self.assertEqual(lane.hit, ['preloading'])

    @unittest.skipUnless(load.SRC, 'multiACE v2.00 is not here')
    def test_new_spool_behind_the_old_tail_as_in_v200(self):
        """The lane is still in a head and a real spool is pulled in during
        a print: the same stop at the same time and the same depth."""
        for start in (0, 300):
            for state, change in (('printing', None),
                                  ('printing', (1.0, 'paused')),
                                  ('standby', (0.3, 'printing')),
                                  ('paused', (0.3, 'printing'))):
                for path in ('_insert_abort_and_queue',
                             '_insert_verified_abort'):
                    got = [Lane(v, state, True, start, change=change)
                           for v in (old, new)]
                    ran = [lane.run(path) for lane in got]
                    self.assertEqual(ran[0], ran[1])
                    self.assertEqual(got[1].hit, ['preloading'])
        lane = Lane(new, 'printing', True, 0)
        stops, depth = lane.run('_insert_abort_and_queue')
        self.assertEqual(stops, [(0.4, 'printing')])
        self.assertEqual(depth, [24])

    def test_pull_in_that_starts_out_of_the_feed_assist(self):
        """The first look can come before the unit has started its pull-in
        and still show the feed assist of the old spool."""
        for lag in (0.1, 0.25, 0.7, 1.2, 1.7, 3.2, 8.1, 12.3):
            lane = Lane(new, 'printing', True, 500, lag=lag)
            stops, depth = lane.run('_insert_abort_and_queue')
            self.assertEqual(lane.hit, ['preloading'])
            self.assertLess(stops[0][0], lag + 0.9)
            self.assertLess(depth[0], 60)

    def test_feed_assist_is_watched_no_longer_than_an_abort(self):
        lane = Lane(new, 'printing')
        self.assertEqual(lane.run('_insert_abort_and_queue'), ([], [None]))
        self.assertLess(lane.u.now - lane.t0,
                        new('ace').INSERT_ABORT_VERIFY_S + 2)

    def test_paused_print_that_is_cancelled_reads_nothing(self):
        """The unit gives no clear answer and the print ends while it is
        asked: the lane in the head is still not read."""
        for path, preloads in zip(Insert.PATHS, ([0], [])):
            for status in (None, 'unknown', 'preloading'):
                for after in (0.0, 0.5, 1.0, 1.9):
                    lane = Lane(new, 'paused', True, 0, status=status,
                                change=(after, 'cancelled'))
                    self.assertEqual(lane.run(path)[0], [])
                    self.assertEqual((lane.a.reads, lane.a.preloads),
                                     ([], preloads))

    @unittest.skipUnless(load.SRC, 'multiACE v2.00 is not here')
    def test_unclear_is_as_in_v200(self):
        """Only 'assisting' leaves a stop out. Without an answer the stop
        comes at most 0.4 s later."""
        for status in ('ready', 'preloading', 'feeding', 'rollback',
                       'rollback_assisting', 'assist_error', 'unknown'):
            for pull in (False, True):
                got = [Lane(v, 'printing', pull, status=status).run(
                    '_insert_abort_and_queue') for v in (old, new)]
                self.assertEqual(got[0], got[1])
                self.assertTrue(got[1][0], (status, pull))
        for pull in (False, True):
            got = [Lane(v, 'printing', pull, status=None).run(
                '_insert_abort_and_queue')[0] for v in (old, new)]
            self.assertLessEqual(got[1][0][0] - got[0][0][0], 0.4)

    def test_new_spool_in_a_paused_print_as_in_v200(self):
        """v2.00 does not stop the pull-in here: the unit finishes its pull-in and the
        pre-load of the active unit follows. A blip moves nothing."""
        for load_ in (new, old) if load.SRC else (new,):
            for path, preloads in zip(Insert.PATHS, ([0], [])):
                for status in ('', 'preloading', 'feeding', None):
                    for lag in (0.0, 0.25):
                        lane = Lane(load_, 'paused', True, 0, lag=lag,
                                    status=status)
                        lane.a._insert_uid_read = types.MethodType(
                            load_('ace').MultiAce._insert_uid_read, lane.a)
                        self.assertEqual(lane.run(path), ([], []))
                        self.assertEqual(lane.a.preloads, preloads)
        for status in ('ready', 'assisting'):
            lane = Lane(new, 'paused', status=status)
            self.assertEqual(lane.run(Insert.PATHS[0]), ([], []))
            self.assertEqual((lane.a.reads, lane.a.preloads), ([], []))

    def test_other_lanes_are_not_asked(self):
        for kw in ({'heads': ()}, {'sensor': False}):
            for state in ('standby', 'printing'):
                lane = Lane(new, state, True, 0, **kw)
                lane.run('_insert_verified_abort')
                self.assertEqual(lane.asked, 0)

    def test_blip_while_printing(self):
        lane = Lane(new, 'printing')
        self.assertEqual(lane.run('_insert_abort_and_queue'), ([], [None]))
        if load.SRC:
            lane = Lane(old, 'printing')
            self.assertGreater(len(lane.run('_insert_abort_and_queue')[0]),
                               10)

    def test_idle_blip_is_still_stopped(self):
        for path in Insert.PATHS:
            stops, depth = Lane(new, start=0, pull=True).run(path)
            self.assertEqual([s for _, s in stops], ['standby'])
            self.assertGreaterEqual(depth[0], 20)

    @unittest.skipUnless(load.SRC, 'multiACE v2.00 is not here')
    def test_everything_else_as_in_v200(self):
        """A new spool on a free lane, on a lane whose head has run out, and
        one that does not move: the same stops at the same times, the same
        depth."""
        seen = 0
        for state in ('standby', 'paused', 'printing', 'complete'):
            for kw in ({'heads': ()}, {'sensor': False}):
                for start, pull in ((0, True), (300, True), (-801, False),
                                    (0, False), (5000, False)):
                    for change in (None, (1.0, 'printing'),
                                   (0.3, 'paused')):
                        for path in ('_insert_abort_and_queue',
                                     '_insert_verified_abort'):
                            got = [Lane(v, state, pull, start, change=change,
                                        **kw).run(path) for v in (old, new)]
                            self.assertEqual(got[0], got[1])
                            seen += len(got[1][0])
        self.assertGreater(seen, 50)


class Move(unittest.TestCase):
    def sent(self, load_, length, mode):
        u = Unit()
        a = make_ace(load_, u)
        out = []
        r = reader(load_, a)
        r._req = lambda i, m, p, **k: out.append((p['length'], p['mode'])) or {'code': 0}
        self.assertTrue(r._move(0, 0, length, mode, lambda m: None))
        return out[0]

    def test_negative_is_the_other_way(self):
        self.assertEqual(self.sent(new, -40, 1), (40, 0))
        self.assertEqual(self.sent(new, -20, 0), (20, 1))
        self.assertEqual(self.sent(new, 40, 1), (40, 1))
        self.assertEqual(self.sent(old, -40, 1), (-40, 1))


if __name__ == '__main__':
    unittest.main()
