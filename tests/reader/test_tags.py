"""Every tag format through the readers into the slot status: ACE2-Open
(RC522 tunnel), ace2k (host tag session) and the ACE Pro tunnel, the raw
captures, the spool commands and the reload command."""
import json
import logging
import os
import time
import unittest
from unittest import mock

import load
from load import make_ace, new, reader
from sim import Mifare, Ntag, Unit, bambu_keys, dump_blocks
from test_formats import DUMPS, GOOD, MINE, js, ndef, user

logging.disable(logging.CRITICAL)
UID, UID2, NT = '899334FC', '1EF5E298', '043EA551C32A81'
TRAY = '5C3AA424EC4B439C8C199CCA89027249'
T = new('ace_tag_formats')


class Refused(Exception):
    pass


class Gcmd:
    def __init__(self, **kw):
        self.p = {k: str(v) for k, v in kw.items()}
        self.said = []

    def get(self, k, default=KeyError):
        if k in self.p or default is not KeyError:
            return self.p.get(k, default)
        raise Refused(k)

    def _num(self, conv, k, default, minval, maxval):
        if k not in self.p:
            if default is KeyError:
                raise Refused(k)
            return default
        try:
            v = conv(self.p[k])
        except ValueError:
            raise Refused(k)
        if (minval is not None and v < minval
                or maxval is not None and v > maxval):
            raise Refused(k)
        return v

    def get_int(self, k, default=KeyError, minval=None, maxval=None):
        return self._num(int, k, default, minval, maxval)

    def get_float(self, k, default=KeyError, minval=None, maxval=None):
        return self._num(float, k, default, minval, maxval)

    def respond_info(self, m):
        self.said.append(m)


def build(unit, spools=None, mode='local'):
    ace = make_ace(new, unit)
    ace._ace_error = lambda gcmd, msg, code=0: Refused(msg)
    ace.spool_mode = mode
    ace._spools = {k: dict(v, id=k) for k, v in (spools or {}).items()}
    ace._spool_next_id = 50
    return ace


def slot_status(ace, slot=0):
    """The slot as get_status reports it, from a heartbeat of the unit; also
    checks that the whole status can be encoded."""
    beat = {'slots': [{'index': i, 'status': 'ready', 'rfid': 0, 'type': ''}
                      for i in range(4)]}
    ace._merge_v2_filament_info(0, beat)
    ace._fill_identity_from_bound_spool(0, beat)     # as the heartbeat does
    ace._info_per_ace = {0: beat}
    cls = type(ace)

    class Loose(cls):
        def __getattr__(self, name):        # what this test does not build
            if name.startswith('__'):
                raise AttributeError(name)
            return mock.MagicMock(name=name)
    ace.__class__ = Loose
    try:
        st = ace.get_status(0)
    finally:
        ace.__class__ = cls
    out = st['aces'][0]['slots'][slot]
    json.dumps([out, st['tag_formats'], st['tag_capture_seq']])
    return out


def captures(ace):
    for _ in range(200):
        if not getattr(ace, '_tag_capture_thread', False):
            break
        time.sleep(0.01)
    try:
        with open(ace.paths['tag_captures']) as f:
            return json.load(f)
    except OSError:
        return {}


class Open2(unittest.TestCase):
    """ACE2-Open."""

    def read(self, card, spools=None, mode='local', ace=None):
        u = Unit()
        u.cards[0] = card
        ace = ace or build(u, spools, mode)
        ace.reactor.u = u               # an ace from an earlier read, too

        def send(idx, req, cb):
            r = u.request(req['method'], req['params'])
            if r is not None:
                cb(self=ace, response=r)
        ace.send_request_to = send
        log = []
        t = u.now
        reader(new, ace)._read_card(0, 0, log.append)
        self.took, self.unit, self.log = u.now - t, u, log
        return ace

    def test_every_sticker(self):
        for name, want in (
                ('elegoo', ('elegoo', 'PLA', '', 'Elegoo', 'FF0000')),
                ('tigertag', ('tigertag', 'PETG-CF', 'Carbon', 'R3D',
                              '141618')),
                ('opentag3d', ('opentag3d-v2', 'PLA', 'Pure',
                               'Polar Filament', '14ADDB')),
                ('spoolease', ('spoolease', 'PLA', 'Plus', 'eSUN',
                               'B87333'))):
            card = Ntag(NT, user(name), size=0x3E)
            ace = self.read(card)
            s = slot_status(ace)
            info = s['tag_info']
            self.assertEqual(s['tag_format'], want[0])
            self.assertEqual((info['format'], info['material'],
                              info.get('subtype', ''), info['brand'],
                              info['color']), want)
            self.assertEqual((s['uid'], s['rfid'], s['brand']),
                             (NT, 2, want[3]))
            self.assertTrue(s['material'].startswith(want[1]), s)
            self.assertEqual(s['color'],
                             list(bytes.fromhex(want[4])))
            self.assertTrue(any(' tag: ' in m for m in self.log), self.log)
            self.assertTrue(self.unit.clean(0))
            row = captures(ace)['0:0']
            self.assertEqual((row['uid'], row['kind'], row['first_page'],
                              row['format']), (NT, 'ntag', 4, want[0]))
            self.assertEqual(T.decode_capture(row, T.current())['format'],
                             want[0])

    def test_openspool_has_the_temperatures(self):
        ace = self.read(Ntag(NT, js(protocol='openspool', version='1.0',
                                    type='PETG', color_hex='#7A4A1E',
                                    brand='Overture', min_temp='230',
                                    max_temp='250', bed_min_temp='70',
                                    bed_max_temp='80'), size=0x3E))
        s = slot_status(ace)
        self.assertEqual((s['tag_format'], s['brand']),
                         ('openspool', 'Overture'))
        self.assertEqual({k: s['tag_info'][k] for k in (
            'min_temp', 'max_temp', 'bed_min_temp', 'bed_max_temp',
            'format_name')}, {'min_temp': 230, 'max_temp': 250,
                              'bed_min_temp': 70, 'bed_max_temp': 80,
                              'format_name': 'OpenSpool'})

    def test_openspool_record_with_an_id(self):
        """The ID flag moved the payload: such a tag was not read."""
        body = json.dumps({'protocol': 'openspool', 'type': 'PLA',
                           'color_hex': 'FF0000', 'brand': 'X'}).encode()
        got = new('ace_rc522').AceTagReader._openspool_decode(
            ndef(2, b'application/json', body, uid=b'1'))
        self.assertEqual((got['material'], got['vendor']), ('PLA', 'X'))

    def test_qidi(self):
        d = DUMPS['qidi']
        card = Mifare(d['uid'], keys=[b'\xff' * 6] * 16, blocks={
            4: bytes.fromhex(d['blocks']['4'])})
        s = slot_status(self.read(card))
        self.assertEqual((s['tag_format'], s['material'], s['color'],
                          s['tag_info']['format_name']),
                         ('qidi', 'PETG Rapido', [0x17, 0x14, 0xB0],
                          'QIDI Box'))
        self.assertTrue(self.unit.clean(0))
        known = self.took
        self.read(Mifare(d['uid'], keys=[b'\1' * 6] * 16))
        print('\n  QIDI card: %.1f s, MIFARE card with unknown keys: %.1f s'
              % (known, self.took), end='')

    def test_default_key_but_not_qidi(self):
        ace = self.read(Mifare(UID, keys=[b'\xff' * 6] * 16, blocks={
            4: b'\xfe' * 16}))
        s = slot_status(ace)
        self.assertEqual((s['tag_format'], s['tag_info'], s['rfid']),
                         ('mifare', None, 0))
        self.assertEqual(captures(ace)['0:0']['kind'], 'mifare')
        self.assertEqual(captures(ace)['0:0']['format'], 'unknown')

    def test_unknown_tag_ends_early(self):
        """The same complete content twice: no third try, no movement."""
        for data in (b'', b'\x55' * 144):
            ace = self.read(Ntag(NT, data))
            self.assertEqual(self.unit.moves, [])
            self.assertLess(self.took, 6)
            s = slot_status(ace)
            self.assertEqual((s['uid'], s['tag_format'], s['tag_info']),
                             (NT, 'unknown', None))
            self.assertEqual(captures(ace)['0:0']['hex'],
                             data.ljust(144, b'\0').hex().upper())
        print('\n  unknown tag: %.1f s' % self.took, end='')

    def test_weak_tag_still_retries_deeper(self):
        ace = self.read(Ntag(NT, user('elegoo'), size=0x12, at=20, sel=30,
                             rd=10))
        self.assertEqual(slot_status(ace)['tag_format'], 'elegoo')
        self.assertEqual(self.unit.moves, [(0, 20)])

    def test_lost_replies_never_give_a_wrong_record(self):
        u = Unit()
        u.cards[0] = Ntag(NT, user('elegoo'))
        reader(new, build(u))._read_card(0, 0, [].append)
        steps, full = len(u.ops), 0
        for k in range(0, steps, 3):
            u = Unit()
            u.cards[0] = Ntag(NT, user('elegoo'))
            ace = build(u)
            u.fault = lambda n, op, k=k: 'lost_ran' if n == k else None
            reader(new, ace)._read_card(0, 0, [].append)
            s = slot_status(ace)
            if s['tag_info']:
                full += 1
                self.assertEqual((s['material'], s['color'],
                                  s['tag_info']['weight_g']),
                                 ('PLA', [255, 0, 0], 1000), k)
        self.assertGreater(full, steps // 3 * 0.9)

    def test_card_swap_clears_the_info(self):
        ace = self.read(Ntag(NT, user('elegoo')))
        self.assertTrue(slot_status(ace)['tag_info'])
        ace = self.read(Ntag('04112233445566'), ace=ace)
        s = slot_status(ace)
        self.assertEqual((s['uid'], s['tag_info'], s['material']),
                         ('04112233445566', None, ''))

    def test_restart_keeps_the_info(self):
        for card, link in ((Ntag(NT, user('elegoo')), False),
                           (Mifare(UID), False),
                           (Ntag(NT, ndef(1, b'T', b'\x02enSPOOL:12\n')),
                            True)):
            ace = self.read(card)
            before = slot_status(ace)
            again = build(Unit())
            again.save_variables.allVariables = json.loads(json.dumps(
                ace.save_variables.allVariables))
            again._restore_tag_reads()
            after = slot_status(again)
            self.assertTrue(before['tag_info'])
            self.assertEqual(before['tag_info'], after['tag_info'])
            self.assertEqual(before['tag_format'], after['tag_format'])

    def test_spoolman_link(self):
        """A tag with only a Spoolman number binds that spool in the Spoolman
        world and nothing in the local one."""
        spools = {'3': {'spoolman_id': '12', 'sku': 'SM12', 'material': 'PLA',
                        'color': '112233', 'vendor': 'V'}}
        card = Ntag(NT, ndef(1, b'T', b'\x02enSPOOL:12\nFILAMENT:3'))
        ace = self.read(card, spools, 'spoolman')
        self.assertEqual(ace._spool_binding, {'0_0': '3'})
        self.assertEqual(ace._spools['3']['sku'], 'SM12')
        s = slot_status(ace)
        self.assertEqual((s['sku'], s['tag_format'], s['tag_info']),
                         ('SM12', 'nfc2klipper',
                          {'spool_id': 12, 'format': 'nfc2klipper',
                           'format_name': s['tag_info']['format_name']}))
        # The tag has no material: the slot shows the spool it names.
        self.assertEqual((s['material'], s['color'], s['brand'], s['rfid'],
                          s.get('ident_src')),
                         ('PLA', [0x11, 0x22, 0x33], 'V', 2, 'spool'))
        ace = self.read(card, {}, 'local')
        self.assertEqual((ace._spool_binding, slot_status(ace)['sku']),
                         ({}, ''))

    def test_broken_registry_does_not_stop_a_read(self):
        with mock.patch.object(T, 'decode', side_effect=RuntimeError):
            ace = self.read(Ntag(NT, user('elegoo')))
        self.assertEqual(slot_status(ace)['uid'], NT)

    def test_own_format_after_reload(self):
        u = Unit()
        ace = build(u)
        seq = ace._tag_formats_state['seq']
        os.makedirs(ace.paths['tag_formats'])
        with open(os.path.join(ace.paths['tag_formats'], 'mine.json'),
                  'w') as f:
            json.dump(GOOD, f)
        g = Gcmd()
        ace.reactor.pause = lambda t: time.sleep(0.005)
        ace.cmd_ACE_TAG_FORMATS_RELOAD(g)
        self.assertEqual(ace._tag_formats_state, {
            'count': 12, 'user': 1, 'errors': 0, 'seq': seq + 1})
        self.assertIn('12 tag formats', g.said[0])
        ace = self.read(Ntag(NT, MINE), ace=ace)
        s = slot_status(ace)
        self.assertEqual((s['tag_format'], s['material'],
                          s['tag_info']['format_name']),
                         ('mine', 'PLA', 'Mine'))

    def add_mine(self, ace):
        os.makedirs(ace.paths['tag_formats'], exist_ok=True)
        with open(os.path.join(ace.paths['tag_formats'], 'mine.json'),
                  'w') as f:
            json.dump(GOOD, f)
        ace.reactor.pause = lambda t: time.sleep(0.005)
        ace.cmd_ACE_TAG_FORMATS_RELOAD(Gcmd())

    def test_new_format_reads_the_tag_that_is_in_the_slot(self):
        ace = self.read(Ntag(NT, MINE))
        self.assertEqual(captures(ace)['0:0']['format'], 'unknown')
        self.addCleanup(ace._tag_formats_load)
        for change in ('printing', 'empty', 'other card', ''):
            with mock.patch.multiple(
                    ace, create=True,
                    _is_actively_printing=lambda: change == 'printing',
                    _gate_status_per_ace={0: [0 if change == 'empty' else 1,
                                              1, 1, 1]},
                    _rc_last_uid={(0, 0): 'AB' if change == 'other card'
                                  else NT}):
                self.add_mine(ace)
                if change:
                    self.assertNotIn((0, 0), ace._rc_last_info or {}, change)
                    continue
                s = slot_status(ace)
        self.assertEqual((s['tag_format'], s['material'],
                          s['tag_info']['format_name']),
                         ('mine', 'PLA', 'Mine'))
        self.assertEqual(captures(ace)['0:0']['format'], 'mine')

    def printer_state(self, ace, state):
        ps = type('PrintStats', (), {'state': state})
        ace.printer = mock.Mock(lookup_object=lambda n, d=None: (
            ps if n == 'print_stats' else d))
        ace._is_actively_printing = lambda: state == 'printing'

    def test_new_format_leaves_an_assigned_spool_alone(self):
        """The user gave the slot a spool and did not want the tag learned.
        A format that can read this tag changes nothing about that."""
        for sku in ('ABC', ''):
            for state in ('standby', 'paused', 'printing'):
                ace = self.read(Ntag(NT, MINE), {'5': {
                    'sku': sku, 'material': 'PETG', 'color': 'FF0000'}})
                self.addCleanup(ace._tag_formats_load)
                captures(ace)
                ace.cmd_ACE_SPOOL_ASSIGN(Gcmd(ID=5, ACE=0, SLOT=0,
                                              LEARN_UID=0))
                before = slot_status(ace)
                self.printer_state(ace, state)
                with mock.patch.object(
                        ace, '_tag_captures_decode', create=True,
                        side_effect=ace._tag_captures_decode) as decode:
                    self.add_mine(ace)
                self.assertEqual(decode.called, state == 'standby')
                self.assertEqual((ace._spool_binding, ace._spools['5']['sku']),
                                 ({'0_0': '5'}, sku), state)
                s = slot_status(ace)
                if state == 'standby':
                    self.assertEqual((s['tag_format'], s['material'],
                                      s['tag_info']['format_name']),
                                     ('mine', 'PLA', 'Mine'))
                else:
                    self.assertEqual(s, before)
                ace._tag_formats_load()

    def test_new_format_binds_a_slot_without_a_spool(self):
        ace = self.read(Ntag(NT, MINE))
        self.addCleanup(ace._tag_formats_load)
        captures(ace)
        ace._spools['5'] = {'id': '5', 'sku': NT}
        self.add_mine(ace)
        self.assertEqual(ace._spool_binding, {'0_0': '5'})


class Tray(unittest.TestCase):
    """Both sides of a Bambu Lab roll are one spool."""

    def go(self, uid, spools, ace=None, slot=0):
        u = Unit()
        u.cards[slot] = Mifare(uid)
        ace = build(u, spools)
        reader(new, ace)._read_card(0, slot, [].append)
        return ace

    def test_other_side(self):
        ace = self.go(UID, {'7': {'sku': UID, 'material': 'PETG',
                                  'color': '000000', 'vendor': 'Bambu Lab'}})
        self.assertEqual(ace._spools['7']['sku'], '%s,TRAY-%s' % (UID, TRAY))
        info = slot_status(ace)['tag_info']
        self.assertEqual((info['tray_uid'], info['format_name'],
                          info['min_temp'], info['max_temp'],
                          info['dry_temp'], info['dry_hours']),
                         (TRAY, 'Bambu Lab', 230, 260, 65, 8))
        ace = self.go(UID2, ace._spools)
        self.assertEqual(ace._spool_binding, {'0_0': '7'})
        self.assertEqual(ace._spools['7']['sku'],
                         '%s,TRAY-%s,%s' % (UID, TRAY, UID2))
        self.assertIn('[multiACE] spool #7: learned card UID ' + UID2,
                      ace.said)

    def test_a_uid_of_another_spool_wins(self):
        ace = self.go(UID2, {'7': {'sku': UID + ',TRAY-' + TRAY},
                             '8': {'sku': UID2}})
        self.assertEqual(ace._spool_binding, {'0_0': '8'})
        self.assertEqual(ace._spools['8']['sku'], UID2)

    def test_another_roll(self):
        other = dict(dump_blocks())
        other[9] = b'\x22' * 16
        u = Unit()
        u.cards[0] = Mifare(UID2, blocks=other)
        ace = build(u, {'7': {'sku': UID + ',TRAY-' + TRAY}})
        reader(new, ace)._read_card(0, 0, [].append)
        self.assertEqual(ace._spool_binding, {})

    def test_added_and_assigned_by_hand(self):
        ace = self.go(UID, {})
        ace.head_uses_ace = lambda h: True
        ace._spool_drop_if_unbound_sm = lambda *a: None
        ace.cmd_ACE_SPOOL_ADD(Gcmd(MATERIAL='PETG', ACE=0, SLOT=0))
        self.assertEqual(ace._spools['50']['sku'],
                         '%s,TRAY-%s' % (UID, TRAY))
        ace = self.go(UID, {'7': {'sku': 'X'}})
        ace._spool_drop_if_unbound_sm = lambda *a: None
        ace.cmd_ACE_SPOOL_ASSIGN(Gcmd(ID=7, ACE=0, SLOT=0))
        self.assertEqual(ace._spools['7']['sku'],
                         'X,%s,TRAY-%s' % (UID, TRAY))


class Untag(unittest.TestCase):
    """A tag taken off a spool, or moved to another one, stays there when it
    is read again."""

    def read(self, ace, card, slot=0):
        u = Unit()
        u.cards[slot] = card
        ace.reactor.u = u

        def send(idx, req, cb):
            r = u.request(req['method'], req['params'])
            if r is not None:
                cb(self=ace, response=r)
        ace.send_request_to = send
        # taken out and put in again
        ace._rc_last_uid.pop((0, slot), None)
        reader(new, ace)._read_card(0, slot, [].append)

    def codes(self, ace):
        return {k: v['sku'] for k, v in ace._spools.items()}

    def test_remove_ntag(self):
        ace = build(Unit(), {'3': {'sku': '', 'material': 'PLA'}})
        ace._spool_binding = {'0_0': '3'}
        self.read(ace, Ntag(NT))
        self.assertEqual(self.codes(ace), {'3': NT})
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=3, REMOVE=NT))
        self.assertEqual((self.codes(ace), ace._spool_binding),
                         ({'3': ''}, {}))
        self.read(ace, Ntag(NT))
        self.assertEqual((self.codes(ace), ace._spool_binding),
                         ({'3': ''}, {}))

    def test_remove_keeps_a_binding_by_another_code(self):
        ace = build(Unit(), {'3': {'sku': NT + ',ABC-1'}, '4': {'sku': 'X'}})
        self.read(ace, Ntag(NT))
        ace._spool_binding['0_1'] = '4'
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=3, REMOVE='ABC-1'))
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=4, REMOVE='X'))
        self.assertEqual(ace._spool_binding, {'0_0': '3', '0_1': '4'})

    def test_remove_at_a_toolhead(self):
        ace = build(Unit(), {'3': {'sku': NT}})
        ace._spool_binding = {'h1': '3'}
        ace._head_tag_uid, ace._head_tag_seen = {1: NT}, {1: NT}
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=3, REMOVE=NT))
        self.assertEqual(ace._spool_binding, {})

    def test_move_at_a_toolhead(self):
        both = {'sku': '%s,TRAY-%s,%s' % (UID, TRAY, UID2),
                'rolls': {'TRAY-' + TRAY: [UID, UID2]}}
        for card, code, old in ((NT, NT, {'sku': NT}), (UID2, UID, both)):
            ace = build(Unit(), {'3': old, '4': {'sku': ''}})
            ace._ace_mode = 'normal'            # feeders at every head
            ace._spool_head_reader_capture(1, {'CARD_UID': list(
                bytes.fromhex(card))}, False)
            self.assertEqual(ace._spool_binding, {'h1': '3'})
            ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=4, ADD=code, MOVE=1))
            self.assertEqual((ace._spool_binding, self.codes(ace)['3']),
                             ({'h1': '4'}, ''))

    def test_move_the_card_of_the_other_side(self):
        """The slot shows side B, the user moves side A: the roll goes."""
        ace = build(Unit(), {'7': {'sku': UID}, '8': {'sku': ''}})
        self.read(ace, Mifare(UID))
        self.read(ace, Mifare(UID2))
        self.assertEqual(ace._spool_binding, {'0_0': '7'})
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=8, ADD=UID, MOVE=1))
        self.assertEqual(ace._spool_binding, {'0_0': '8'})
        self.assertEqual(self.codes(ace), {
            '7': '', '8': '%s,TRAY-%s,%s' % (UID, TRAY, UID2)})

    def test_remove_bambu(self):
        for code in (UID, UID2, 'TRAY-' + TRAY):
            ace = build(Unit(), {'7': {'sku': UID}})
            self.read(ace, Mifare(UID))
            self.read(ace, Mifare(UID2))
            self.assertEqual(self.codes(ace)['7'],
                             '%s,TRAY-%s,%s' % (UID, TRAY, UID2))
            self.assertEqual(ace._spools['7']['rolls'],
                             {'TRAY-' + TRAY: [UID, UID2]})
            ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=7, REMOVE=code))
            for card in (UID, UID2):
                self.read(ace, Mifare(card))
                self.assertEqual((self.codes(ace), ace._spool_binding),
                                 ({'7': ''}, {}), code)
            self.assertNotIn('rolls', ace._spools['7'])

    def test_move_bambu(self):
        """Also after a restart and with the roll not in the printer."""
        for keep_notes in (True, False):
            ace = build(Unit(), {'7': {'sku': UID}, '8': {'sku': ''}})
            self.read(ace, Mifare(UID))
            if not keep_notes:
                ace._rc_last_info.clear()
                ace._rc_last_uid.clear()
                ace._spools = json.loads(json.dumps(ace._spools))
            with self.assertRaises(Refused):
                ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=8, ADD=UID))
            ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=8, ADD=UID, MOVE=1))
            self.assertEqual(self.codes(ace), {
                '7': '', '8': '%s,TRAY-%s' % (UID, TRAY)})
            for card in (UID2, UID):
                self.read(ace, Mifare(card))
                self.assertEqual(ace._spool_binding, {'0_0': '8'})
                self.assertEqual(self.codes(ace), {
                    '7': '', '8': '%s,TRAY-%s,%s' % (UID, TRAY, UID2)})
            self.assertNotIn('rolls', ace._spools['7'])

    def test_both_cards_are_known_after_the_roll_was_out(self):
        """The Spoolman spool left the table with its roll. Back again, the
        row knows both cards although only one side was read, also after a
        restart: the web service unlinks or moves both in Spoolman."""
        row = {'spoolman_id': '3', 'sku': UID}
        both = {'TRAY-' + TRAY: [UID, UID2]}
        ace = build(Unit(), {'7': row}, 'spoolman')
        self.read(ace, Mifare(UID))
        self.read(ace, Mifare(UID2))
        ace._spool_release_slot(0, 0, 'empty')
        self.assertEqual(ace._spools, {})
        ace._save_spool_db()
        ace._tray_cards = {}
        ace._load_spool_db()
        self.assertEqual(ace._tray_cards, both)
        ace._spools['8'] = dict(row, id='8')
        self.read(ace, Mifare(UID))
        self.assertEqual(ace._spools['8']['rolls'], both)
        self.assertEqual(self.codes(ace), {'8': '%s,TRAY-%s' % (UID, TRAY)})
        ace._spools['9'] = {'id': '9', 'spoolman_id': '4', 'sku': 'SM4'}
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=9, ADD=UID, MOVE=1))
        self.assertEqual(ace._spools['9']['rolls'], both)

    def test_number_of_noted_trays(self):
        ace = build(Unit())
        for i in range(ace.MAX_TRAY_NOTES + 5):
            ace._note_tray_cards('TRAY-%d' % i, [UID])
        self.assertEqual(len(ace._tray_cards), ace.MAX_TRAY_NOTES)
        self.assertNotIn('TRAY-4', ace._tray_cards)

    def test_damaged_table(self):
        """A file edited by hand, loaded or imported: no error that is not
        a command error, that would stop Klipper."""
        tray = 'TRAY-' + TRAY
        path = os.path.join(load.TMP, 'damaged.json')
        for rolls in ([], ['x'], 'x', 5, None, {tray: None}, {tray: UID},
                      {tray: [UID, None, 7]}, {tray: [UID]}):
            for how in ('load', 'replace', 'merge', 'update'):
                ace = build(Unit(), {}, 'spoolman')
                old = {'sku': '%s,%s' % (UID, tray), 'rolls': rolls,
                       'spoolman_id': '7'}
                with open(path, 'w') as f:
                    json.dump({'spools': {'7': old, '8': {
                        'sku': 5, 'spoolman_id': '8'}, '9': 'x'},
                        'binding': {}, 'next_id': 9}, f)
                if how == 'load':
                    ace.spool_db_path = path
                    ace._load_spool_db()
                else:
                    if how == 'update':
                        ace._spools = {'50': {'id': '50', 'sku': UID,
                                              'spoolman_id': '7'}}
                        ace._spool_next_id = 51
                    ace.cmd_ACE_SPOOL_IMPORT(Gcmd(PATH=path, MODE=(
                        'replace' if how == 'replace' else 'merge')))
                a, b = sorted(ace._spools, key=lambda k: (
                    ace._spools[k]['spoolman_id']))
                self.assertEqual(ace._spools[b]['sku'], '5')
                ace.spool_mode = 'local'
                for sp in ace._spools.values():
                    sp['spoolman_id'] = ''
                self.read(ace, Mifare(UID))
                self.assertEqual(ace._spool_binding, {'0_0': a})
                ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=b, ADD=UID, MOVE=1))
                self.assertEqual(ace._spool_binding, {'0_0': b})
                ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=b, REMOVE=UID))
                self.assertEqual(self.codes(ace), {a: '', b: '5'})
        for text in ('[]', '{"spools": []}', '5', '{"spools": {}, '
                     '"binding": 5, "next_id": "x"}'):
            with open(path, 'w') as f:
                f.write(text)
            try:
                ace.cmd_ACE_SPOOL_IMPORT(Gcmd(PATH=path, MODE='replace'))
            except Refused:
                self.assertNotIn('binding', text)

    def test_other_side_is_not_added_to_a_second_spool(self):
        ace = build(Unit(), {'7': {'sku': UID}, '8': {'sku': ''}})
        self.read(ace, Mifare(UID))
        ace._spool_binding.clear()
        with mock.patch.object(type(ace), '_spool_bind_tag_codes',
                               lambda *a, **k: None):
            self.read(ace, Mifare(UID2))
        with self.assertRaises(Refused):
            ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=8, ADD=UID2))
        self.assertEqual(self.codes(ace)['8'], '')


    def test_a_spool_of_the_other_list_does_not_hold_a_tag(self):
        """With Spoolman, the old local spools are not shown and not bound;
        a tag they once had can go to a spool that is in use."""
        old = {'sku': '%s,TRAY-%s,%s' % (UID, TRAY, UID2)}
        ace = build(Unit(), {'7': old, '8': {
            'sku': 'SM5', 'spoolman_id': '5'}}, 'spoolman')
        ace._spool_binding = {'0_0': '8'}
        self.read(ace, Mifare(UID))
        self.assertEqual(ace._spool_binding, {})    # another card than SM5
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=8, ADD=UID))
        self.assertEqual(ace._spool_binding, {'0_0': '8'})
        self.read(ace, Mifare(UID2))
        self.assertEqual(ace._spool_binding, {'0_0': '8'})
        self.assertEqual(self.codes(ace), {
            '7': old['sku'], '8': 'SM5,%s,TRAY-%s,%s' % (UID, TRAY, UID2)})
        ace = build(Unit(), {'8': {'sku': NT, 'spoolman_id': '5'},
                             '9': {'sku': 'A'}})
        ace.cmd_ACE_SPOOL_ADD(Gcmd(MATERIAL='PLA', SKU=NT))
        ace.cmd_ACE_SPOOL_ADD(Gcmd(MATERIAL='PLA', SKU='A'))
        self.assertEqual([ace._spools[k]['sku'] for k in ('50', '51')],
                         [NT, 'A_2'])


class Saved(unittest.TestCase):
    """What a tag says reaches save_variables, which cannot take a '%'. With
    the real command and with the stock one, both through configparser."""

    def printer(self, ace, stock):
        import ast
        import configparser
        cls = new('ace').MultiAce
        path = os.path.join(os.path.dirname(ace.paths['tag_captures']),
                            'vars.cfg')

        class Vars:
            filename, allVariables = path, {}

            def loadVariables(self):
                f = configparser.ConfigParser()
                f.read(path)
                self.allVariables = {
                    k: ast.literal_eval(v) for k, v in f.items('Variables')}

        def stock_command(gcmd):
            sv = ace.save_variables
            values = dict(sv.allVariables)
            values[gcmd.get('VARIABLE')] = ast.literal_eval(gcmd.get('VALUE'))
            f = configparser.ConfigParser()
            f.add_section('Variables')
            for k, v in sorted(values.items()):
                f.set('Variables', k, repr(v))
            with open(path, 'w') as out:
                f.write(out)
            sv.loadVariables()

        def script(line):
            words = dict(w.split('=', 1) for w in line.split()[1:])
            cmd = stock_command if stock else ace._cmd_save_variable_atomic
            try:
                cmd(Gcmd(**words))
            except Exception as e:      # the dispatcher: invoke_shutdown
                ace.shutdown.append(repr(e))
                raise
        ace.save_variables, ace.shutdown = Vars(), []
        ace.gcode = mock.Mock(run_script_from_command=script)
        ace.save_variable = cls.save_variable.__get__(ace)
        ace.next = lambda: script('SAVE_VARIABLE VARIABLE=x VALUE=1')
        return path

    def test_percent(self):
        for stock in (False, True):
            for data in (
                    js(type='PLA', color_name='50% Grey', brand='A%(x)s'),
                    js(protocol='openspool', type='PLA 20% CF', brand='100%',
                       color_hex='112233'),
                    ndef(1, b'U', b'\x04tag.spoolease.io/S1/?M=PLA&B=x%25y&'
                         b'CN=50%25%20Grey')):
                u = Unit()
                u.cards[0] = Ntag(NT, data)
                ace = build(u)
                path = self.printer(ace, stock)
                reader(new, ace)._read_card(0, 0, [].append)
                before = slot_status(ace)
                self.assertIn('%', json.dumps(before['tag_info']))
                ace._head_source = {0: {'ace_index': 0, 'slot': 0,
                                        'brand': '5%'}}
                ace._head_source.update({1: None, 2: None, 3: None})
                ace._save_head_source()
                ace._gen1_tunnel_reads = {1: {2: {'uid': NT, 'brand': '9%'}}}
                ace._persist_gen1_tag_reads()
                ace.save_variable('ace__unit_parked', {'k': {'tag_reads': {
                    '0': {'uid': NT, 'brand': '%'}}}}, write=True)
                ace.next()
                self.assertEqual(ace.shutdown, [])
                # The stock module reads the same file after an uninstall
                self.assertNotIn('%', repr(ace.save_variables.allVariables))
                again = build(Unit())
                self.printer(again, stock)
                again.save_variables.filename = path
                again.save_variables.allVariables = dict(
                    ace.save_variables.allVariables)
                again._restore_tag_reads()
                again._restore_head_source()
                again._restore_gen1_tag_reads()
                self.assertEqual(slot_status(again)['tag_info'],
                                 before['tag_info'])
                self.assertEqual(again._head_source[0]['brand'], '5%')
                self.assertEqual(again._gen1_tunnel_reads[1][2]['brand'],
                                 '9%')

    def test_percent_from_somewhere_else(self):
        """A value that is there already, from a macro of the user."""
        ace = build(Unit())
        path = self.printer(ace, False)
        ace.save_variables.allVariables['mine'] = '30%'
        ace.next()
        ace.next()
        self.assertEqual(ace.shutdown, [])
        self.assertEqual(ace.save_variables.allVariables,
                         {'mine': '30%', 'x': 1})
        self.assertEqual(ace._sv_read_variables(path)['mine'], '30%')

    def test_percent_from_a_macro(self):
        """Refused with a command error: once in the file, it would stop
        Klipper under the stock command and under the original multiACE."""
        ace = build(Unit())
        path = self.printer(ace, False)
        with mock.patch.object(Gcmd, 'error', Refused, create=True):
            for value in ("'50%'", "{'a':['%']}"):
                with self.assertRaises(Refused):
                    ace._cmd_save_variable_atomic(Gcmd(VARIABLE='note',
                                                       VALUE=value))
        self.assertFalse(os.path.exists(path))
        ace.next()
        self.assertEqual(ace.save_variables.allVariables, {'x': 1})

    def test_text(self):
        f = new('ace_settings').sv_text
        for v in ({'a': ['x%', ('%%', 1)], 2: None}, [], {}, 'a', 1.5, True):
            self.assertEqual(f(f(v), back=True), v)
            self.assertNotIn('%', repr(f(v)))
        live = {'a': {'b': [1, 'c']}}
        self.assertIs(f(live), live)


class Spools(unittest.TestCase):
    def setUp(self):
        self.ace = build(Unit(), {'1': {'sku': 'AA11BB22,ABC-1'},
                                  '2': {'sku': '04A1B2C3D4E5F6'},
                                  '3': {'sku': ''}})
        self.ace._gate_status_per_ace = {0: [0] * 4}

    def tag(self, **kw):
        self.ace.cmd_ACE_SPOOL_TAG(Gcmd(**kw))
        return {k: v['sku'] for k, v in self.ace._spools.items()}

    def test_add_and_remove(self):
        self.assertEqual(self.tag(ID=3, ADD='04:11:22:33:44:55:66')['3'],
                         '04112233445566')
        self.assertEqual(self.tag(ID=3, ADD='XYZ-9')['3'],
                         '04112233445566,XYZ-9')
        self.assertEqual(self.tag(ID=3, ADD='xyz-9')['3'],
                         '04112233445566,XYZ-9')
        self.assertEqual(self.tag(ID=3, REMOVE='04112233445566')['3'],
                         'XYZ-9')
        self.assertEqual(self.tag(ID=1, REMOVE='aa11bb22')['1'], 'ABC-1')

    def test_code_of_another_spool(self):
        with self.assertRaises(Refused):
            self.tag(ID=3, ADD='aa11bb22')
        self.assertEqual(self.ace._spools['3']['sku'], '')
        got = self.tag(ID=3, ADD='AA11BB22', MOVE=1)
        self.assertEqual((got['1'], got['3']), ('ABC-1', 'AA11BB22'))

    def test_another_roll_since_the_window_was_opened(self):
        ace = self.ace
        ace._gate_status_per_ace = {0: [1] * 4}
        ace._rc_last_uid = {(0, 0): 'AABBCCDD'}
        ace._head_tag_uid = {2: NT}
        ace.head_uses_ace = lambda h: False
        ace._apply_spool_pa = lambda *a, **k: None
        before = json.dumps(ace._spools)
        for uid in ('11223344', 'NONE'):
            for cmd, place in ((ace.cmd_ACE_SPOOL_ADD, dict(ACE=0, SLOT=0)),
                               (ace.cmd_ACE_SPOOL_ADD, dict(HEAD=2)),
                               (ace.cmd_ACE_SPOOL_ASSIGN,
                                dict(ACE=0, SLOT=0, ID=3)),
                               (ace.cmd_ACE_SPOOL_ASSIGN,
                                dict(HEAD=2, ID=3))):
                with self.assertRaises(Refused) as e:
                    cmd(Gcmd(UID=uid, MATERIAL='PLA', **place))
                self.assertIn('spool_roll_changed', str(e.exception))
        with self.assertRaises(Refused):        # a card where none was
            ace._rc_last_uid[(0, 1)] = UID
            ace.cmd_ACE_SPOOL_ASSIGN(Gcmd(ACE=0, SLOT=1, ID=3, UID='NONE'))
        self.assertEqual(json.dumps(ace._spools), before)
        self.assertEqual(ace._spool_binding, {})
        ace.cmd_ACE_SPOOL_ASSIGN(Gcmd(ACE=0, SLOT=0, ID=3, UID='AA:BB:CC:DD'))
        ace.cmd_ACE_SPOOL_ASSIGN(Gcmd(HEAD=2, ID=1, UID=NT))
        ace.cmd_ACE_SPOOL_ASSIGN(Gcmd(ACE=0, SLOT=2, ID=2, UID='NONE'))
        self.assertEqual(ace._spool_binding,
                         {'0_0': '3', 'h2': '1', '0_2': '2'})

    def test_refused(self):
        for kw in (dict(ID=9, ADD='X'), dict(ID=1), dict(ID=1, ADD=''),
                   dict(ID=1, ADD='a,b'), dict(ID=1, ADD='a b'),
                   dict(ID=1, ADD='x' * 65), dict(ID=1, REMOVE='nope'),
                   dict(ID=1, ADD='X', REMOVE='Y')):
            with self.assertRaises(Refused):
                self.tag(**kw)

    def test_binds_the_card_that_sits_there(self):
        u = Unit()
        u.cards[0] = Ntag(NT)
        ace = build(u, {'3': {'sku': ''}})
        reader(new, ace)._read_card(0, 0, [].append)
        ace.cmd_ACE_SPOOL_TAG(Gcmd(ID=3, ADD=NT))
        self.assertEqual(ace._spool_binding, {'0_0': '3'})

    def test_numbers(self):
        a = self.ace
        a.cmd_ACE_SPOOL_ADD(Gcmd(MATERIAL='PLA', LABEL='Shelf 2', MINTEMP=190,
                                 MAXTEMP=230, BEDMIN=50, BEDMAX=60,
                                 DIAMETER='1.75'))
        s = a._spools['50']
        self.assertEqual((s['label'], s['min_temp'], s['max_temp'],
                          s['bed_min_temp'], s['bed_max_temp'],
                          s['diameter_mm']),
                         ('Shelf 2', 190, 230, 50, 60, 1.75))
        a.cmd_ACE_SPOOL_SET(Gcmd(ID=50, MINTEMP='', BEDMAX=0, MAXTEMP=240,
                                 LABEL='B'))
        self.assertEqual((s.get('min_temp'), s.get('bed_max_temp'),
                          s['max_temp'], s['label']), (None, None, 240, 'B'))
        for kw in (dict(MINTEMP=250), dict(MAXTEMP=900), dict(BEDMIN='x')):
            with self.assertRaises(Refused):
                a.cmd_ACE_SPOOL_SET(Gcmd(ID=50, **kw))
        self.assertNotIn('min_temp', s)
        a.cmd_ACE_SPOOL_ADD(Gcmd(MATERIAL='PLA'))
        self.assertNotIn('max_temp', a._spools['51'])

    def test_density_of_metal_filled_filament(self):
        a = self.ace
        a.cmd_ACE_SPOOL_ADD(Gcmd(MATERIAL='PETG', DENSITY='4'))
        a.cmd_ACE_SPOOL_SET(Gcmd(ID=50, DENSITY='7.5'))
        self.assertEqual(a._spools['50']['density'], 7.5)
        for bad in ('0.1', '13'):
            with self.assertRaises(Refused):
                a.cmd_ACE_SPOOL_SET(Gcmd(ID=50, DENSITY=bad))


class Captures(unittest.TestCase):
    def test_file(self):
        ace = build(Unit())
        with open(ace.paths['tag_captures'], 'w') as f:
            f.write('{broken')
        for i in range(20):
            ace._tag_capture_note(i // 4, i % 4, 'AA%02d' % i, 'ntag', 4,
                                  bytes([i]) * 144, 'unknown')
            rows = captures(ace)
        self.assertEqual(len(rows), 16)
        self.assertIn('4:3', rows)
        self.assertGreaterEqual(ace._tag_capture_seq, 16)
        ace._tag_capture_note(0, 0, '', 'ntag', 4, b'x', '')
        self.assertEqual(captures(ace), rows)

    def test_not_writable(self):
        ace = build(Unit())
        ace.paths['tag_captures'] = '/nowhere/x.json'
        ace._tag_capture_note(0, 0, 'AA', 'ntag', 4, b'xxxx', 'unknown')
        self.assertEqual(captures(ace), {})


class Button(unittest.TestCase):
    """The result the page gets after the Read button."""

    def press(self, card):
        u = Unit()
        if card:
            u.cards[0] = card
        ace = build(u)
        ace._connected_per_ace = {0: True}
        ace._active_device_index = 0
        ace._refuse_loaded_lane = lambda *a: None
        ace._v2_any_slot_active = lambda i: False
        ace._disp = lambda i: i
        ace.reactor.register_async_callback = lambda f: f(0)
        ace.cmd_ACE_TAG_READ(Gcmd(ACE=0, SLOT=0, MAX_MM=50))
        return ace._tag_op_result

    def test_result(self):
        d = DUMPS['qidi']
        for card in (Mifare(UID), Ntag(NT, user('elegoo')), Ntag(NT),
                     Ntag(NT, user('tigertag'), size=0x3E),
                     Ntag(NT, ndef(1, b'T', b'\x02enSPOOL:12\n')),
                     Mifare(d['uid'], keys=[b'\xff' * 6] * 16, blocks={
                         4: bytes.fromhex(d['blocks']['4'])})):
            r = self.press(card)
            self.assertTrue(r['ok'], r)
        self.assertFalse(self.press(None)['ok'])


class Ace2k(unittest.TestCase):
    """TagPlan, answered from a card's memory."""
    A = new('ace_protocol_ace2k')

    @classmethod
    def setUpClass(cls):
        T.use(T.load([os.path.join(load.CODE, 'tag_formats')]))

    def run_plan(self, card, refuse_from=None):
        plan = self.A.TagPlan(card.uid, 0x08 if card.kind == 'mifare'
                              else 0x00)
        self.steps = 0
        while True:
            step = plan.next_step()
            if step is None:
                break
            self.steps += 1
            self.assertLess(self.steps, self.A.TAG_SESSION_MAX_STEPS)
            op, arg, blocks, key = step
            if op == 0:
                frames = [(arg + 4 * g, 0,
                           bytes(card.mem[(arg + 4 * g) * 4:][:16]))
                          for g in range(blocks)]
                if refuse_from is not None and arg >= refuse_from:
                    frames = [(arg, 2, b'')]
            elif key != card.keys[arg]:
                frames = [(arg * 4, 1, b'')]
            else:
                frames = [(arg * 4 + i, 0,
                           card.blocks.get(arg * 4 + i, bytes(16)))
                          for i in range(3) if blocks >> i & 1]
            res = plan.feed(step, frames)
            if res != 'ok':
                return res, plan
        return plan.result(), plan

    def test_stickers(self):
        for name, fmt in (('elegoo', 'elegoo'), ('tigertag', 'tigertag'),
                          ('opentag3d', 'opentag3d-v2'),
                          ('spoolease', 'spoolease'),
                          ('anycubic', 'anycubic')):
            size = bytes.fromhex(DUMPS[name]['cc'])[2]
            rec, plan = self.run_plan(Ntag(NT, user(name)[:size * 8],
                                           size=size))
            self.assertEqual(rec['fmt'], fmt)
            self.assertTrue(rec['type'])
            self.assertTrue(rec['info']['min_temp'], name)
            self.assertEqual(plan.raw()[:2], ('ntag', 4))

    def test_anycubic_values(self):
        rec, _ = self.run_plan(Ntag(NT, user('anycubic')[:144]))
        i = rec['info']
        self.assertEqual((i['min_temp'], i['max_temp'], i['bed_min_temp'],
                          i['bed_max_temp'], i['diameter_mm'],
                          i['weight_g'], i['color']),
                         (190, 230, 55, 65, 1.75, 1000, 'C8102E'))

    def test_blank_and_small(self):
        rec, plan = self.run_plan(Ntag(NT))
        self.assertIsNone(rec)
        self.assertEqual(len(plan.raw()[2]), 144)
        small = Ntag(NT)
        small.mem[12:16] = b'\xe1\x10\x06\0'
        rec, plan = self.run_plan(small)
        self.assertEqual((rec, len(plan.raw()[2])), (None, 48))

    def test_refused_pages_cost_only_the_rest(self):
        rec, plan = self.run_plan(Ntag(NT, ndef(1, b'T', b'\x02enSPOOL:5\n')),
                                  refuse_from=12)
        self.assertEqual((rec['fmt'], rec['type'], rec['info']['spool_id']),
                         ('nfc2klipper', '', 5))
        self.assertIsNone(plan.raw())
        self.assertEqual(self.run_plan(Ntag(NT, user('elegoo')),
                                       refuse_from=12)[0], None)

    def test_bambu(self):
        rec, _ = self.run_plan(Mifare(UID))
        self.assertEqual((rec['fmt'], rec['type'], rec['tray_uid'],
                          rec['info']['max_temp']),
                         ('bambu', 'PETG Basic', TRAY, 260))
        keys = bambu_keys(bytes.fromhex(UID))
        keys[2] = b'\0' * 6
        rec, _ = self.run_plan(Mifare(UID, keys=keys))
        self.assertEqual((rec['type'], rec.get('tray_uid')),
                         ('PETG Basic', None))

    def test_qidi_and_others(self):
        d = DUMPS['qidi']
        rec, plan = self.run_plan(Mifare(
            d['uid'], keys=[b'\xff' * 6] * 16,
            blocks={4: bytes.fromhex(d['blocks']['4'])}))
        self.assertEqual((rec['fmt'], rec['type']), ('qidi', 'PETG Rapido'))
        self.assertEqual(plan.raw()[:2], ('mifare', 4))
        rec, plan = self.run_plan(Mifare(d['uid'], keys=[b'\xff' * 6] * 16,
                                         blocks={4: b'\xfe' * 16}))
        self.assertIsNone(rec)
        self.assertEqual(plan.raw(), ('mifare', 4, b'\xfe' * 16))
        self.assertIsNone(self.run_plan(Mifare(
            UID, keys=[b'\1' * 6] * 16))[0])

    def test_into_the_slot(self):
        """The record as _run_session hands it on, through _host_tag_take."""
        d = DUMPS['qidi']
        for card, fmt in ((Ntag(NT, user('elegoo')), 'elegoo'),
                          (Mifare(UID), 'bambu'),
                          (Mifare(d['uid'], keys=[b'\xff' * 6] * 16, blocks={
                              4: bytes.fromhex(d['blocks']['4'])}), 'qidi'),
                          (Ntag(NT), 'ntag')):
            rec, plan = self.run_plan(card)
            rec = dict(rec or {'fmt': plan.kind}, uid=card.uid.hex().upper())
            if plan.raw():
                k, first, data = plan.raw()
                rec['raw'] = [k, first, data.hex()]
            json.dumps(rec)
            ace = build(Unit())
            ace._cap = lambda i, n, d=None: n == 'host_tag_session' or d
            ace._host_tag_take(0, 0, rec)
            s = slot_status(ace)
            self.assertEqual((s['uid'], s['tag_format']), (rec['uid'], fmt))
            if fmt == 'ntag':
                self.assertIsNone(s['tag_info'])
            else:
                self.assertEqual(s['tag_info']['format'], fmt)
                self.assertTrue(s['tag_info']['format_name'])
            self.assertEqual('0:0' in captures(ace), fmt != 'bambu')


class Gen1(unittest.TestCase):
    """The ACE Pro tunnel: its page reads are answered from memory."""

    def read(self, data, broken=False):
        G = new('ace_gen1_tunnel')
        card = Ntag(NT, data, size=0x12)
        cli = G.Gen1TagTunnel.__new__(G.Gen1TagTunnel)
        cli.idx = 0
        cli.acquire = lambda: (0,)
        cli.release = lambda saved: None
        cli.select = lambda ch: True
        cli.read_page = lambda p, reader=0, timeout=None: (
            None if broken and p > 20 else bytes(card.mem[p * 4:p * 4 + 16]))
        res = cli.read_slot(0)
        ace = build(Unit())
        ace._gen1_tunnel_store(0, 0, res, why='manual')
        return ace, res

    def status(self, ace):
        beat = {'slots': [{'index': 0, 'status': 'ready', 'rfid': 0}]}
        ace._merge_v2_filament_info = lambda i, r: r.update(beat)
        return slot_status(ace)

    def test_read(self):
        ace, res = self.read(user('elegoo')[:144])
        self.assertEqual(res['format'], 'elegoo')
        s = self.status(ace)
        self.assertEqual((s['uid'], s['tag_format'],
                          s['tag_info']['material']), (NT, 'elegoo', 'PLA'))
        self.assertEqual(ace._gen1_tunnel_reads[0][0]['brand'], 'Elegoo')
        self.assertEqual(captures(ace)['0:0']['format'], 'elegoo')

    def test_new_format_reads_the_tag_that_is_in_the_slot(self):
        ace, res = self.read((MINE + bytes(144))[:144])
        self.assertIsNone(self.status(ace)['tag_info'])
        captures(ace)
        self.addCleanup(ace._tag_formats_load)
        Open2.add_mine(self, ace)
        s = self.status(ace)
        self.assertEqual((s['uid'], s['tag_format'],
                          s['tag_info']['material']), (NT, 'mine', 'PLA'))

    def test_openspool_unknown_and_broken(self):
        ace, res = self.read(js(protocol='openspool', type='PLA',
                                color_hex='112233', brand='B', min_temp=200))
        self.assertEqual(res['format'], 'openspool')
        self.assertEqual(self.status(ace)['tag_info']['min_temp'], 200)
        ace, res = self.read(b'\x55' * 144)
        self.assertIsNone(self.status(ace)['tag_info'])
        self.assertIn('0:0', captures(ace))
        ace, res = self.read(user('elegoo')[:144], broken=True)
        self.assertIsNone(self.status(ace)['tag_info'])
        self.assertEqual(captures(ace), {})


if __name__ == '__main__':
    unittest.main()
