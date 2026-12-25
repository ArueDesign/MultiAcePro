"""The Bambu read and the sticker read against the simulated RC522."""
import collections
import json
import logging
import statistics
import unittest
from unittest import mock

import load
from load import make_ace, new, old, reader
from sim import AUTH, HALT, Mifare, Ntag, Unit, bambu_keys, dump_blocks

logging.disable(logging.CRITICAL)
UID = '899334FC'                 # the UID of the published dump
SIDE_B = '1EF5E298'
TRAY = '5C3AA424EC4B439C8C199CCA89027249'   # block 9 of the dump
NT = '043EA551C32A81'
NT2 = '04112233445566'


def say(log):
    return lambda m: log.append(m)


def read(unit, slot=0, uid=UID, load_=new, **kw):
    """_read_bambu on a card the firmware has just identified."""
    ace = make_ace(load_, unit)
    log = []
    r = reader(load_, ace, **kw)
    unit.request('filament_identify', {'index': slot})
    unit.ops.clear()
    unit.moves.clear()
    rec, moved = r._read_bambu(0, slot, uid, say(log))
    return rec, moved, log


def openspool(**kw):
    j = dict({'protocol': 'openspool', 'version': '1.0', 'type': 'PETG',
              'color_hex': '7A4A1E', 'brand': 'Overture'}, **kw)
    p = json.dumps(j, separators=(',', ':')).encode()
    rec = bytes([0xD2, 16, len(p)]) + b'application/json' + p
    return bytes([3, len(rec)]) + rec + b'\xfe'


class Keys(unittest.TestCase):
    def test_published_keys(self):
        B = new('ace_protocol_ace2k')._Bambu
        for uid, s, key in ((UID, 0, 'A62EB420CE32'), (UID, 1, 'EB22C585C318'),
                            (SIDE_B, 0, '2C4E3DBA1935')):
            self.assertEqual(B.key_for(bytes.fromhex(uid), s).hex().upper(),
                             key)
            self.assertEqual(bambu_keys(bytes.fromhex(uid))[s].hex().upper(),
                             key)


class BambuRead(unittest.TestCase):
    def check_dump(self, rec):
        self.assertEqual((rec['type'], rec['color'], rec['brand'],
                          rec['weight_g'], rec['article']),
                         ('PETG Basic', [0, 0, 0], 'Bambu Lab', 1000, 'GFG00'))

    def test_real_dump_on_every_slot(self):
        for slot in range(4):
            u = Unit()
            u.cards[slot] = Mifare(UID)
            rec, moved, _ = read(u, slot)
            self.check_dump(rec)
            self.assertEqual((moved, u.moves), (0, []))
            self.assertTrue(u.clean(slot >> 1))

    def test_cost(self):
        for op_s in (0.010, 0.050, 0.120):
            u = Unit(op_s)
            u.cards[0] = Mifare(UID)
            t = u.now
            ident = 0.25
            rec, _, _ = read(u)
            self.check_dump(rec)
            ops, took = len(u.ops), u.now - t - ident
            mod = new('ace_rc522')
            with mock.patch.object(mod, 'BAMBU_EXTRA_BLOCKS', ()):
                u = Unit(op_s)
                u.cards[0] = Mifare(UID)
                t = u.now
                rec, _, _ = read(u)
                self.assertNotIn('tray_uid', rec)
            print('\n  one Bambu read: %d ops, %.1f s at %d ms per op; '
                  'without temperatures and tray UID %d ops, %.1f s'
                  % (ops, took, op_s * 1000, len(u.ops),
                     u.now - t - ident), end='')
            self.assertLess(ops, 190)

    def test_temperatures_and_tray(self):
        u = Unit()
        u.cards[0] = Mifare(UID)
        rec = read(u)[0]
        self.assertEqual(rec['tray_uid'], TRAY)
        self.assertEqual(
            {k: rec['info'][k] for k in ('dry_temp', 'dry_hours', 'max_temp',
                                         'min_temp', 'bed_temp')},
            {'dry_temp': 65, 'dry_hours': 8, 'max_temp': 260,
             'min_temp': 230, 'bed_temp': 0})

    def test_extra_blocks_may_fail(self):
        """Sector 2 refuses its key, or the link is slow: the record stays."""
        keys = bambu_keys(bytes.fromhex(UID))
        keys[2] = b'\xff' * 6
        u = Unit()
        u.cards[0] = Mifare(UID, keys=keys)
        rec, moved, _ = read(u)
        self.check_dump(rec)
        self.assertEqual((moved, rec['info']['max_temp']), (0, 260))
        self.assertNotIn('tray_uid', rec)
        self.assertTrue(u.clean(0))
        u = Unit(0.125)
        u.cards[0] = Mifare(UID)
        rec, _, _ = read(u)
        self.check_dump(rec)
        self.assertTrue(u.clean(0))

    def test_halted_card_needs_the_field_restart(self):
        u = Unit()
        u.cards[0] = c = Mifare(UID)
        u.request('filament_identify', {'index': 0})
        self.assertEqual(c.state, HALT)
        ace = make_ace(new, u)
        self.assertFalse(reader(new, ace)._rc_select(0, 0))
        self.check_dump(read(u)[0])

    def test_reader_asleep(self):
        """The unit switches the reader off some seconds after a scan; its
        field is then off already."""
        u = Unit()
        u.cards[0] = Mifare(UID)
        orig = u._select

        def power(r, wake=False):            # op 6 powers the reader first
            u.readers[r].reg[0x14] = 0x83
            return orig(r, wake)
        u._select = power
        ace = make_ace(new, u)
        u.readers[0].reg[0x14] = 0x80
        rec, _ = reader(new, ace)._read_bambu(0, 0, UID, say([]))
        self.check_dump(rec)

    def test_wrong_key(self):
        u = Unit()
        u.cards[0] = Mifare(UID, keys=[b'\xff' * 6] * 16)
        t = u.now
        rec, moved, _ = read(u)
        self.assertIsNone(rec)
        self.assertEqual(moved, 40)
        self.assertLess(u.now - t, 6)
        self.assertTrue(u.clean(0))

    def test_neighbours_cards(self):
        for other in (Mifare(SIDE_B, blocks={**dump_blocks(),
                                            4: b'PLA Matte'.ljust(16, b'\0')}),
                      Ntag(NT)):
            # The neighbour wins every SELECT, ours is there or not.
            for ours in (True, False):
                u = Unit()
                if ours:
                    u.cards[0] = Mifare(UID)
                u.cards[1] = other
                u.prefer[0] = 1
                rec, moved, _ = read(u)
                self.assertIsNone(rec)
                self.assertTrue(u.clean(0))
                self.assertTrue(all(m[0] == 0 and m[1] > 0 for m in u.moves))

    def test_both_flanges(self):
        """Each side has its own chip: own UID, own keys, same content."""
        got = []
        for uid in (UID, SIDE_B):
            u = Unit()
            u.cards[2] = Mifare(uid)
            got.append(read(u, 2, uid)[0])
        self.assertEqual(got[0], got[1])
        self.check_dump(got[1])

    def test_weak_field_goes_deeper(self):
        u = Unit()
        u.cards[0] = Mifare(UID, at=45, sel=50, rd=10)
        rec, moved, _ = read(u)
        self.check_dump(rec)
        self.assertEqual((moved, u.pos(0)), (40, 40))

    def test_card_leaves_at_every_step(self):
        u = Unit()
        u.cards[0] = Mifare(UID)
        read(u)
        steps = len(u.ops)
        full = 0
        for k in range(steps):
            u = Unit()
            u.cards[0] = c = Mifare(UID)
            ace = make_ace(new, u)
            u.request('filament_identify', {'index': 0})
            u.on_op = lambda n, op, k=k, c=c: n >= k and setattr(
                c, 'present', False)
            t = u.now
            rec, moved = reader(new, ace)._read_bambu(0, 0, UID, say([]))
            if rec:
                self.check_dump(rec)
                full += 1
            self.assertTrue(u.clean(0), k)
            self.assertLessEqual(moved, 40)
            self.assertLess(u.now - t, 11, k)
        print('\n  card removed at each of %d steps: %d UID-only, %d full, '
              '0 wrong' % (steps, steps - full, full), end='')
        self.assertLess(full, 80)      # only once the record was in the buffer

    def test_one_lost_reply_at_every_step(self):
        u = Unit()
        u.cards[0] = Mifare(UID)
        read(u)
        steps = len(u.ops)
        res = collections.Counter()
        for kind in ('lost', 'lost_ran'):
            for k in range(steps):
                u = Unit()
                u.cards[0] = Mifare(UID)
                ace = make_ace(new, u)
                u.request('filament_identify', {'index': 0})
                u.fault = lambda n, op, k=k: kind if n == k else None
                rec, moved = reader(new, ace)._read_bambu(0, 0, UID, say([]))
                if rec:
                    self.check_dump(rec)
                res[bool(rec)] += 1
                self.assertEqual(moved, 0, (kind, k))
                self.assertTrue(u.clean(0), (kind, k))
        print('\n  one lost reply at each of %d steps, two ways: %d full, '
              '%d UID-only' % (steps, res[True], res[False]), end='')
        self.assertEqual(res[False], 0)

    def test_unit_goes_silent_at_every_step(self):
        u = Unit()
        u.cards[0] = Mifare(UID)
        read(u)
        worst = 0
        for k in range(len(u.ops)):
            u = Unit()
            u.cards[0] = Mifare(UID)
            ace = make_ace(new, u)
            u.request('filament_identify', {'index': 0})
            u.fault = lambda n, op, k=k: 'lost' if n >= k else None
            t = u.now
            reader(new, ace)._read_bambu(0, 0, UID, say([]))
            self.assertEqual(u.moves, [])
            worst = max(worst, u.now - t)
            # Back again: the firmware's own select puts the reader right.
            u.fault = None
            u.readers[0].reg[0x14] = 0x83
            ace.said.clear()
            self.check_dump(read(u)[0])
        print('\n  unit silent from any step on: given up after %.1f s at '
              'most' % worst, end='')
        self.assertLess(worst, 15)

    def test_slow_link_stops_at_the_budget(self):
        u = Unit(op_s=0.4)
        u.cards[0] = Mifare(UID)
        t = u.now
        self.assertIsNone(read(u)[0])
        self.assertLess(u.now - t, 25)
        self.assertTrue(u.clean(0))

    def test_random_faults_never_give_a_wrong_record(self):
        import random
        rng = random.Random(7)
        n = full = 0
        for _ in range(400):
            u = Unit()
            u.cards[0] = c = Mifare(UID, at=rng.randint(-30, 60),
                                    sel=50, rd=rng.randint(5, 50))
            u.cards[1] = Mifare(SIDE_B, blocks={
                **dump_blocks(), 4: b'PLA Matte'.ljust(16, b'\0')})
            u.prefer[0] = rng.randint(0, 1)
            p = rng.choice((0, 0.01, 0.05))
            u.fault = lambda n, op: (rng.choice(('lost', 'lost_ran'))
                                     if rng.random() < p else None)
            u.on_op = lambda n, op: setattr(
                c, 'present', c.present and rng.random() > 0.001)
            ace = make_ace(new, u)
            t = u.now
            rec, moved = reader(new, ace)._read_bambu(0, 0, UID, say([]))
            n += 1
            if rec:
                self.check_dump(rec)
                full += 1
            self.assertLess(u.now - t, 15)
            self.assertLessEqual(moved, 40)
        print('\n  %d random fault runs: %d full, %d UID-only, 0 wrong'
              % (n, full, n - full), end='')

    def test_key_fits_but_not_a_bambu_record(self):
        u = Unit()
        u.cards[0] = Mifare(UID, blocks={
            **dump_blocks(), 2: b'\x01' * 16, 5: b'\xff' * 16})
        rec, moved, _ = read(u)
        self.assertIsNone(rec)
        self.assertEqual(moved, 0)
        self.assertTrue(u.clean(0))

    def test_stock_firmware_and_other_cards_send_nothing(self):
        u = Unit()
        u.cards[0] = Mifare(UID)
        ace = make_ace(new, u, caps=('v2_command_set',))
        self.assertEqual(reader(new, ace)._read_bambu(0, 0, UID, say([])),
                         (None, 0))
        ace = make_ace(new, u)
        for uid in ('', NT, '88043EA5'):
            self.assertEqual(reader(new, ace)._read_bambu(0, 0, uid, say([])),
                             (None, 0))
        self.assertEqual((u.ops, u.moves), ([], []))

    def test_ace2k_module_missing(self):
        import sys
        u = Unit()
        u.cards[0] = Mifare(UID)
        ace = make_ace(new, u)
        r = reader(new, ace)
        name = 'mace_new.ace_protocol_ace2k'
        keep = sys.modules.get(name)
        sys.modules[name] = None
        try:
            self.assertEqual(r._read_bambu(0, 0, UID, say([])), (None, 0))
        finally:
            sys.modules[name] = keep


class BambuReadStrict(BambuRead):
    """The same with a card that skips one REQA while it is selected."""

    def setUp(self):
        Unit.strict_reqa = True
        self.addCleanup(setattr, Unit, 'strict_reqa', False)


class WholeRead(unittest.TestCase):
    """_read_card and the two callers, with the real store of ace.py."""

    def test_insert_read_all_slots(self):
        for slot in range(4):
            u = Unit()
            u.cards[slot] = Mifare(UID, at=330)
            ace = make_ace(new, u)
            log = []
            out = reader(new, ace).read_slot_transport(0, slot, say(log))
            self.assertIsNone(out)
            info = ace._v2_filament_info_per_ace[0][slot]
            self.assertEqual(
                (info['type'], info['brand'], info['uid'], info['sku'],
                 info['fmt'], info['weight_g']),
                ('PETG Basic', 'Bambu Lab', UID, UID, 'bambu', 1000), log)
            self.assertLessEqual(abs(u.pos(slot) - 0), 25 + 390)
            self.assertTrue(u.clean(slot >> 1))

    def test_insert_parks_at_the_same_depth_as_before(self):
        for at in (100, 330, 500, 690):
            depth = {}
            for name, lo in (('old', old), ('new', new)):
                u = Unit()
                u.cards[0] = Mifare(UID, at=at, sel=40, rd=15)
                ace = make_ace(lo, u)
                reader(lo, ace).read_slot_transport(0, 0, say([]),
                                                    start_depth=0)
                depth[name] = u.pos(0)
            self.assertLessEqual(abs(depth['new'] - depth['old']), 41, at)
            self.assertLessEqual(abs(depth['new'] - 390), 41, at)

    def test_button_read_restores_the_lane(self):
        u = Unit()
        u.cards[1] = Mifare(UID, at=100, sel=30, rd=5)
        ace = make_ace(new, u)
        log = []
        reader(new, ace).read_slot(0, 1, say(log))
        self.assertEqual(ace._v2_filament_info_per_ace[0][1]['type'],
                         'PETG Basic')
        self.assertAlmostEqual(u.pos(1), 0)
        self.assertTrue(any('card UID ' in m for m in log))

    def test_failed_read_is_what_v200_does(self):
        """Unknown keys: the registry, the binding and the messages are
        those of the unmodified reader."""
        state = {}
        for name, lo in (('old', old), ('new', new)):
            u = Unit()
            u.cards[0] = Mifare(UID, keys=[b'\0' * 6] * 16)
            ace = make_ace(lo, u)
            ace._spools = {'1': {'id': '1', 'sku': UID, 'material': 'PLA',
                                 'color': '112233', 'vendor': 'X'}}
            log = []
            reader(lo, ace)._read_card(0, 0, say(log))
            state[name] = (log, ace._rc_last_uid, ace._rc_last_fmt,
                           ace._v2_filament_info_per_ace, ace._spool_binding)
        self.assertEqual(state['old'], state['new'])
        self.assertEqual(state['new'][2], {(0, 0): 'mifare'})

    def test_two_sided_spool_binds_by_either_chip(self):
        for uid in (UID, SIDE_B):
            u = Unit()
            u.cards[0] = Mifare(uid)
            ace = make_ace(new, u)
            ace._spools = {'7': {'id': '7', 'sku': UID + ',' + SIDE_B,
                                 'material': 'PETG', 'color': '000000',
                                 'subtype': 'Basic', 'vendor': 'Bambu Lab'}}
            reader(new, ace)._read_card(0, 0, say([]))
            self.assertEqual(ace._spool_binding, {'0_0': '7'})

    def test_anycubic_and_blank_tags_unchanged(self):
        """Same stored result; the operations of the Anycubic tag too. A
        blank tag is read twice instead of three times with moves."""
        with open(load.HERE + '/anycubic_ntag_dump.json') as f:
            d = json.load(f)
        user = b''.join(bytes(d.get(str(p), [0] * 4)) for p in range(4, 40))
        for data in (user, b''):
            seen = {}
            for name, lo in (('old', old), ('new', new)):
                u = Unit()
                u.cards[0] = Ntag(NT, data)
                ace = make_ace(lo, u)
                log = []
                reader(lo, ace)._read_card(0, 0, say(log))
                seen[name] = (u.ops, log, ace._v2_filament_info_per_ace,
                              ace._rc_last_uid)
            if data:
                self.assertEqual(seen['old'], seen['new'])
            else:
                self.assertEqual(seen['old'][2:], seen['new'][2:])
                self.assertEqual(seen['old'][1][-1:], seen['new'][1])
        self.assertTrue(seen['new'][3])

    def test_tag_after_a_bambu_read(self):
        """The reader is usable for the other slot's sticker right away."""
        u = Unit()
        u.cards[0] = Mifare(UID)
        ace = make_ace(new, u)
        r = reader(new, ace)
        r._read_card(0, 0, say([]))
        u.cards = {1: Ntag(NT, openspool())}
        self.assertEqual(r._rc_stable_uid(0, 1)[0], NT)


class Sticker(unittest.TestCase):
    def stored(self, card, lo=new):
        u = Unit()
        u.cards[0] = card
        ace = make_ace(lo, u)
        reader(lo, ace)._read_card(0, 0, say([]))
        self.assertTrue(u.clean(0))
        return ace._v2_filament_info_per_ace[0][0]

    def test_overture_sticker(self):
        user = openspool(subtype='Matte', min_temp='230', max_temp='250')
        i = self.stored(Ntag(NT, user, size=0x3E))
        self.assertEqual((i['type'], i['brand'], i['color'], i['fmt'],
                          i['uid']),
                         ('PETG Matte', 'Overture', [0x7A, 0x4A, 0x1E],
                          'openspool', NT))
        o = self.stored(Ntag(NT, user, size=0x3E), old)
        self.assertEqual((o['type'], o['brand']), ('PETG', ''))
        print('\n  the same sticker on unmodified v2.00: type %r, brand %r'
              % (o['type'], o['brand']), end='')

    def test_neighbours_sticker_is_not_mixed_in(self):
        u = Unit()
        u.cards[0] = Ntag(NT, openspool(subtype='Matte'))
        u.cards[1] = Ntag(NT2, openspool(type='ABS', brand='Other'))
        ace = make_ace(new, u)
        res = {'type': 'PETG', 'brand': '', 'sku': 'OPENSPOOL'}
        for prefer, want in ((1, ('PETG', '')), (0, ('PETG Matte',
                                                     'Overture'))):
            u.prefer[0] = prefer
            r = reader(new, ace)._openspool_full(0, 0, NT, dict(res),
                                                 say([]))
            self.assertEqual((r['type'], r['brand']), want)

    def test_sizes(self):
        R = new('ace_rc522').AceTagReader
        a = R._openspool_encode('PETG', '7A4A1E', 'Overture', subtype='Matte')
        b = R._openspool_encode('PETG', '7A4A1E', 'Overture', '230', '250',
                                subtype='Matte')
        print('\n  Overture PETG Matte: %d bytes, with temperatures %d '
              '(NTAG213 holds 144, NTAG215 496)' % (len(a), len(b)), end='')
        self.assertLessEqual(len(a), 144)
        for d in (a, b):
            self.assertEqual(R._openspool_decode(d)['material'], 'PETG Matte')

    def test_subtype_rules(self):
        J = new('ace_rc522').AceTagReader._join_subtype
        for m, s, w in (('PLA', 'Matte', 'PLA Matte'), ('PLA', '', 'PLA'),
                        ('PLA Matte', 'matte', 'PLA Matte'),
                        ('PLA', None, 'PLA'), ('', 'Matte', ''),
                        ('PLA+', 'Pro', 'PLA+ Pro')):
            self.assertEqual(J(m, s), w)

    def test_without_subtype_byte_identical(self):
        for args in (('PLA', '#FFFFFF', 'Overture'),
                     ('PETG', '010101', '', '220', '240')):
            self.assertEqual(
                *(lo('ace_rc522').AceTagReader._openspool_encode(*args)
                  for lo in (old, new)))

    def test_write_verify_and_read_back(self):
        for size in (0x12, 0x3E):
            u = Unit()
            u.cards[0] = c = Ntag(NT, size=size, at=60)
            ace = make_ace(new, u)
            log = []
            reader(new, ace).write_slot(
                0, 0, {'material': 'PETG', 'subtype': 'Matte',
                       'color': '7A4A1E', 'vendor': 'Overture'}, say(log))
            self.assertTrue(any('write VERIFIED - PETG Matte' in m
                                for m in log), log)
            self.assertIn(b'"subtype":"Matte"', bytes(c.mem))
            i = ace._v2_filament_info_per_ace[0][0]
            self.assertEqual((i['type'], i['brand']),
                             ('PETG Matte', 'Overture'))
            self.assertEqual(self.stored(c)['type'], 'PETG Matte')

    def test_write_refuses_bambu(self):
        u = Unit()
        u.cards[0] = c = Mifare(UID)
        before = dict(c.blocks)
        ace = make_ace(new, u)
        log = []
        reader(new, ace).write_slot(0, 0, {'material': 'PLA',
                                           'color': 'FFFFFF'}, say(log))
        self.assertFalse(any('VERIFIED' in m for m in log))
        self.assertEqual(c.blocks, before)


if __name__ == '__main__':
    unittest.main()
