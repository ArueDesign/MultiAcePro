"""Patch 0009: a Bambu Lab tag that already sits at the antenna when the read
starts, with the shared-antenna neighbour occupied. Seen on the real unit."""
import logging
import unittest

from load import make_ace, new, old, reader
from sim import Mifare, Unit, dump_blocks

logging.disable(logging.CRITICAL)
OURS, THEIRS = '899334FC', '1EF5E298'


def other(uid=THEIRS, **kw):
    return Mifare(uid, blocks={**dump_blocks(), 4: b'PLA Matte'.ljust(16, b'\0')}, **kw)


def run(load_, how, slot, ours_at, theirs_at, known, in_head):
    u = Unit()
    n = slot ^ 1
    if ours_at is not None:
        u.cards[slot] = Mifare(OURS, at=ours_at)
    u.cards[n] = other(at=theirs_at)
    a = make_ace(load_, u)
    a._get_heads_for_ace_slot = lambda i, s: [s] if in_head and s == n else []
    a._disp = lambda v: v + 1
    a._tag_read_blocked_by_neighbour = lambda *x, **k: None
    if known:
        a._rc_last_uid[(0, n)] = THEIRS
    log = []
    t = u.now
    r = reader(load_, a)
    if how == 'button':
        r.read_slot(0, slot, log.append, max_mm=700)
    else:
        r.read_slot_transport(0, slot, log.append, start_depth=20)
    info = a._v2_filament_info_per_ace.get(0, {}).get(slot) or {}
    return u, info, log, u.now - t


class Parked(unittest.TestCase):
    def every(self):
        for how in ('button', 'insert'):
            for slot in range(4):
                for known in (True, False):
                    for in_head in (True, False):
                        yield how, slot, known, in_head

    def test_own_tag_at_the_antenna(self):
        for how, slot, known, in_head in self.every():
            u, info, log, dt = run(new, how, slot, 0, 330, known, in_head)
            what = (how, slot, known, in_head, log)
            self.assertEqual((info.get('type'), info.get('uid')), ('PETG Basic', OURS), what)
            self.assertTrue(u.clean(slot >> 1), what)
            if known and how == 'button':
                self.assertFalse([m for m in u.moves if m[0] == slot ^ 1], what)
            if in_head:
                self.assertFalse([m for m in u.moves if m[0] == slot ^ 1], what)
            if how == 'button':
                self.assertAlmostEqual(u.pos(slot), 0, msg=what)
            else:
                self.assertLessEqual(abs(u.pos(slot) + 20 - 390), 41, what)

    def test_neighbours_tag_at_the_antenna(self):
        """Never stored as ours; ours is found further on. Limit: a loaded
        neighbour cannot be turned away, so with its tag right at the antenna
        ours may stay unread - then the user is told, nothing is stored."""
        worst, unread, held = 0, 0, 0
        for how, slot, known, in_head in self.every():
            for ours in (330, None):
                u, info, log, dt = run(new, how, slot, ours, 0, known, in_head)
                what = (how, slot, known, in_head, ours, log)
                worst = max(worst, dt)
                self.assertNotEqual(info.get('uid'), THEIRS, what)
                if ours is None:
                    self.assertFalse(info.get('type'), what)
                else:
                    held += in_head
                    if in_head and not info.get('type'):
                        unread += 1
                        self.assertTrue(any('told apart' in m or 'neighbour' in m for m in log), what)
                    else:
                        self.assertEqual((info.get('type'), info.get('uid')), ('PETG Basic', OURS), what)
                self.assertTrue(u.clean(slot >> 1), what)
                if in_head:
                    self.assertFalse([m for m in u.moves if m[0] == slot ^ 1], what)
        print('\n  neighbour\'s tag at the antenna: longest run %.0f s, '
              'neighbour loaded: %d of %d unread' % (worst, unread, held))

    def test_v200_gave_up(self):
        u, info, log, dt = run(old, 'button', 3, 0, 330, True, False)
        self.assertFalse(info.get('type'))
        self.assertTrue(any('unreadable' in m for m in log), log)


if __name__ == '__main__':
    unittest.main()
