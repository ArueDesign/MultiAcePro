"""Patch 0008: a lane whose filament is in a toolhead is never moved."""
import logging
import types
import unittest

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
