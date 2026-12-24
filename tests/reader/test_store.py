"""ace.py's tag store, the names, the labels of the web backend, the write
command and the apply script."""
import contextlib
import io
import json
import logging
import os
import pathlib
import shutil
import types
import unittest

import load
from load import make_ace, new, old
from sim import Mifare, Ntag, Unit

os.environ.update(
    MULTIACE_OVERRIDE_FILE=os.path.join(load.TMP, 'cfg',
                                        'slot_overrides.json'),
    MULTIACE_CONFIG_DIR=os.path.join(load.TMP, 'cfg'),
    MULTIACE_PRINTER_DATA=load.TMP, MULTIACE_DATA_DIR=load.TMP,
    MULTIACE_SNAPSHOT_DIR=load.TMP, MULTIACE_MOCK_MODE='1')
os.makedirs(os.path.join(load.TMP, 'cfg'), exist_ok=True)
logging.disable(logging.CRITICAL)
UID, UID2, NT = '899334FC', '1EF5E298', '043EA551C32A81'


def heartbeat(ace, slot, rfid=2, status='ready', n=1):
    out = None
    for _ in range(n):
        out = {'slots': [{'index': i, 'status': status, 'rfid':
                          rfid if i == slot else 0, 'type': ''}
                         for i in range(4)]}
        ace._merge_v2_filament_info(0, out)
    return out['slots'][slot]


class FirmwareBambu(unittest.TestCase):
    """The unit's own status read (cmd 13) of a Bambu card."""

    def run_it(self, lo, spools=None, slot=0, uid=UID, before=None):
        u = Unit()
        u.cards[slot] = Mifare(uid)
        ace = make_ace(lo, u)
        ace._spools = spools or {}
        if before:
            before(ace)
        asked = []

        def send(idx, req, cb):
            asked.append(req['method'])
            cb(self=ace, response={'code': 0, 'result': u._identify(slot)})
        ace.send_request_to = send
        s = heartbeat(ace, slot, n=5)
        return ace, s, asked

    def test_v200_shows_the_wrong_colour(self):
        ace, s, _ = self.run_it(old)
        self.assertEqual((s['type'], s['color']), ('PETG Basic', [0, 255, 232]))

    def test_only_the_uid_is_taken(self):
        ace, s, asked = self.run_it(new)
        self.assertEqual((s['type'], s['rfid'], s['uid'], s['tag_format']),
                         ('', 1, UID, 'mifare'))
        self.assertEqual(asked, ['get_filament_info'])      # not every second

    def test_binds_the_known_spool(self):
        sp = {'3': {'id': '3', 'sku': UID, 'material': 'PETG',
                    'color': '000000', 'vendor': 'Bambu Lab'}}
        ace, s, _ = self.run_it(new, sp)
        self.assertEqual(ace._spool_binding, {'0_0': '3'})

    def test_neighbours_parked_card_is_ignored(self):
        def before(ace):
            ace._rc_last_uid[(0, 1)] = UID
        ace, s, _ = self.run_it(new, before=before)
        self.assertNotIn((0, 0), ace._rc_last_uid)

    def test_host_read_wins_and_is_not_asked_again(self):
        def before(ace):
            ace._v2_store_filament_read(
                0, 0, {'type': 'PETG Basic', 'color': [1, 2, 3],
                       'brand': 'Bambu Lab', 'sku': UID, 'weight_g': 1000},
                uid=UID, fmt='bambu')
        ace, s, asked = self.run_it(new, before=before)
        self.assertEqual(asked, [])
        self.assertEqual((s['type'], s['color'], s['brand'],
                          s['tag_weight_g']),
                         ('PETG Basic', [1, 2, 3], 'Bambu Lab', 1000))

    def test_rescan_on_connect_finishes(self):
        u = Unit()
        ace = make_ace(new, u)
        ace._rescan_bind_pending = {0: {0, 1}}
        ace._rescan_bind_targets = {0: [0, 1]}
        for s, uid in ((0, UID), (1, UID2)):
            ace._v2_store_filament_read(
                0, s, {'type': 'PLA Basic', 'color': [0, 0, 0],
                       'sku': 'SM' + uid, 'tag': {'field2': 0x0102}},
                host=False)
        self.assertEqual((ace._rescan_bind_pending, ace._rc_last_uid),
                         ({}, {(0, 0): UID, (0, 1): UID2}))

    def test_anycubic_status_read_unchanged(self):
        got = []
        for lo in (old, new):
            ace = make_ace(lo, Unit())
            ace._v2_store_filament_read(
                0, 0, {'type': 'PLA Matte', 'color': [9, 8, 7],
                       'sku': 'AHPLBK-101', 'tag': {'field2': 101}},
                host=False)
            got.append(ace._v2_filament_info_per_ace)
        self.assertEqual(*got)

    def test_restart_keeps_the_read(self):
        ace = make_ace(new, Unit())
        ace._v2_store_filament_read(
            0, 2, {'type': 'PLA Matte', 'color': [1, 2, 3], 'sku': UID,
                   'brand': 'Bambu Lab', 'weight_g': 250}, uid=UID,
            fmt='bambu')
        b = make_ace(new, Unit())
        b.save_variables = ace.save_variables
        b._restore_tag_reads()
        s = heartbeat(b, 2, rfid=0)
        self.assertEqual((s['type'], s['tag_weight_g'], s['tag_format'],
                          s['uid'], s['rfid']),
                         ('PLA Matte', 250, 'bambu', UID, 2))
        s = heartbeat(b, 2, rfid=0, status='empty')
        self.assertEqual(b._v2_filament_info_per_ace[0], {})


class Names(unittest.TestCase):
    CASES = (  # material, name on the tag -> base, sub-type
        ('PLA', 'PLA Basic', 'PLA', 'Basic'),
        ('PLA', 'PLA Matte', 'PLA', 'Matte'),
        ('PLA', 'PLA Silk+', 'PLA', 'Silk+'),
        ('PLA-CF', 'PLA-CF', 'PLA-CF', ''),
        ('PETG', 'PETG HF', 'PETG', 'HF'),
        ('PETG', 'PETG Translucent', 'PETG', 'Translucent'),
        ('ABS', 'ABS', 'ABS', ''),
        ('PC', 'PC FR', 'PC', 'FR'),
        ('PA-GF', 'PA6-GF', 'PA6-GF', ''),
        ('PA-CF', 'PAHT-CF', 'PA-CF', 'PAHT'),
        ('PA6-CF', 'PA6-CF', 'PA6-CF', ''),
        ('ASA-AERO', 'ASA Aero', 'ASA', 'Aero'),
        ('TPU-AMS', 'TPU for AMS', 'TPU', 'AMS'),
        ('PLA-S', 'Support for PLA', 'PLA', 'Support'),
        ('PA-S', 'Support for PA/PET', 'PA', 'Support'),
        ('PVA', 'PVA', 'PVA', ''),
        ('PET-CF', 'PET-CF', 'PET-CF', ''),
        ('PPA-CF', 'PPA-CF', 'PPA-CF', ''))

    def test_split(self):
        ace = make_ace(new, Unit())
        f = new('ace_protocol_ace2k')._bambu_type
        for mat, name, base, sub in self.CASES:
            self.assertEqual(ace._split_type_subtype(f(mat, name))[:2],
                             (base, sub), name)

    def test_clear_is_not_black(self):
        B = new('ace_protocol_ace2k')._Bambu
        b = {i: bytes(16) for i in range(16)}
        b[2] = b'PETG'.ljust(16, b'\0')
        self.assertEqual(B.decode(b)['color'], [240] * 3)
        b[5] = b'\0\0\0\xff'.ljust(16, b'\0')
        self.assertEqual(B.decode(b)['color'], [0, 0, 0])


class WriteCommand(unittest.TestCase):
    def ident(self, lo=new, spool=None, **args):
        ace = make_ace(lo, Unit())
        ace.tag_write_format, ace.tag_write_uid_sku = 'openspool', 1
        ace._active_device_index = 0
        ace._tag_read_guards = lambda *a: None
        ace._disp = lambda n: n
        ace.reactor.register_async_callback = lambda cb: cb(0)
        ace.spool_for_slot = lambda a, s: spool
        got = []
        R = lo('ace_rc522').AceTagReader
        keep = R.write_slot
        R.write_slot = lambda self, i, s, ident, *a, **k: got.append(ident)
        try:
            ace.cmd_ACE_TAG_WRITE(types.SimpleNamespace(
                get=lambda k, d=None: args.get(k, d),
                get_int=lambda k, d=None, **kw: int(args.get(k, d or 0)),
                respond_info=lambda m: None))
        finally:
            R.write_slot = keep
        return got[0]['subtype']

    def test_subtype_source(self):
        sp = {'material': 'PLA', 'subtype': 'Matte'}
        self.assertEqual(self.ident(spool=sp), 'Matte')
        self.assertEqual(self.ident(spool=sp, MATERIAL='pla'), 'Matte')
        self.assertEqual(self.ident(spool=sp, MATERIAL='PETG'), '')
        self.assertEqual(self.ident(spool=sp, MATERIAL='PETG', SUBTYPE='HF'),
                         'HF')


class Labels(unittest.TestCase):
    """_parse_state of the web backend."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        import sys
        p = os.path.join(load.PATCHED, 'web', 'backend')
        sys.path.insert(0, p)
        spec = importlib.util.spec_from_file_location(
            'mace_main', os.path.join(p, 'main.py'))
        cls.m = importlib.util.module_from_spec(spec)
        sys.modules['mace_main'] = cls.m
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(cls.m)

    def setUp(self):
        for f in (self.m.OVERRIDE_FILE, self.m.LABEL_CARDS_FILE):
            with contextlib.suppress(OSError):
                os.remove(f)
        self.m._slot_overrides.clear()
        self.m._label_cards = None

    def label(self, slot=0, **kw):
        import asyncio
        asyncio.run(self.m.set_slot_override(self.m.SlotOverride(
            ace=0, slot=slot, **dict({'material': 'PETG', 'brand': 'Overture',
                                      'color': '#112233'}, **kw))))

    def state(self, uid='', slot=0, other='', gate=1, typ='PLA'):
        slots = [{'index': i, 'status': 'ready'} for i in range(4)]
        slots[slot].update(uid=uid, tag_format='bambu', tag_weight_g=1000,
                           rfid=2 if uid else 0, material=typ,
                           brand='Bambu Lab', color=[255, 0, 0])
        slots[slot ^ 1]['uid'] = other
        r = self.m._parse_state({'ace': {'device_count': 1, 'aces': [{
            'idx': 0, 'connected': True, 'protocol': 'v2', 'slots': slots,
            'gate_status': [gate] * 4}]}})
        return r['aces'][0]['slots'][slot]

    def test_other_card_drops_the_label(self):
        self.label()
        self.assertEqual(self.state(UID)['source'], 'override')
        s = self.state(UID2)
        self.assertEqual((s['source'], s['material'], s['brand']),
                         ('rfid', 'PLA', 'Bambu Lab'))
        with open(self.m.OVERRIDE_FILE) as f:
            self.assertEqual(json.load(f), {})

    def test_label_that_corrects_its_own_tag_stays(self):
        self.label()
        for _ in range(5):
            self.assertEqual(self.state(UID)['source'], 'override')
        self.label(color='#445566')
        self.assertEqual(self.state(UID)['source'], 'override')

    def test_new_label_on_the_new_card(self):
        self.label()
        self.state(UID)
        self.label(material='ABS')
        self.assertEqual(self.state(UID2)['source'], 'override')
        self.assertEqual(self.state(UID)['source'], 'rfid')

    def test_survives_a_backend_restart(self):
        self.label()
        self.state(UID)
        self.m._label_cards = None
        self.assertEqual(self.state(UID)['source'], 'override')
        self.assertEqual(self.state(UID2)['source'], 'rfid')

    def test_not_judged(self):
        self.label()
        self.state(UID)
        for uid, other in (('', ''), ('88043EA5', ''), (UID2, UID2),
                           ('XYZ', '')):
            self.assertEqual(self.state(uid, other=other)['source'],
                             'override', uid)

    def test_no_label_no_file(self):
        self.assertEqual(self.state(UID)['source'], 'rfid')
        self.assertFalse(os.path.exists(self.m.LABEL_CARDS_FILE))

    def test_label_file_stays_as_v200_writes_it(self):
        self.label()
        self.state(UID)
        with open(self.m.OVERRIDE_FILE) as f:
            self.assertEqual(sorted(json.load(f)['0_0']),
                             ['ace', 'brand', 'color', 'material', 'slot',
                              'subtype'])

    def test_weight_reaches_the_page(self):
        self.assertEqual(self.state(UID)['tag_weight_g'], 1000)


@unittest.skipUnless(load.SRC, 'multiACE v2.00 is not here (MULTIACE_SRC)')
class Apply(unittest.TestCase):
    def tree(self, src=load.SRC):
        d = os.path.join(load.TMP, 'tree')
        shutil.rmtree(d, True)
        with open(load.rfid_apply.SUMS) as f:
            for p in json.load(f):
                os.makedirs(os.path.dirname(os.path.join(d, p)),
                            exist_ok=True)
                shutil.copy(os.path.join(src, p), os.path.join(d, p))
        return d

    def go(self, d, **kw):
        out = []
        return load.rfid_apply.run(d, out=out.append, **kw), '\n'.join(out)

    def bytes(self, d):
        return {p: pathlib.Path(d, p).read_bytes() for p in (
            'klipper/extras/ace.py', 'klipper/extras/ace_rc522.py',
            'web/backend/main.py', 'web/frontend/app.js')}

    def test_check_apply_revert(self):
        d = self.tree()
        a = self.bytes(d)
        self.assertEqual(self.go(d, check=True, web=True)[0], 0)
        self.assertEqual(self.bytes(d), a)
        self.assertEqual(self.go(d)[0], 0)
        b = self.bytes(d)
        self.assertNotEqual(b, a)
        self.assertEqual(b['web/frontend/app.js'], a['web/frontend/app.js'])
        self.assertIn('already patched', self.go(d)[1])
        self.assertEqual(self.go(d, revert=True)[0], 0)
        self.assertEqual(self.bytes(d), a)

    def test_other_source_stops_and_writes_nothing(self):
        d = self.tree()
        with open(os.path.join(d, 'web/backend/main.py'), 'a') as f:
            f.write('#\n')
        a = self.bytes(d)
        for kw in ({'check': True}, {}, {'web': True}, {'revert': True}):
            code, out = self.go(d, **kw)
            self.assertEqual(code, 1)
            self.assertIn('DIFFERS', out)
        self.assertEqual(self.bytes(d), a)
        os.remove(os.path.join(d, 'klipper/extras/ace.py'))
        self.assertEqual(self.go(d, check=True)[0], 1)


if __name__ == '__main__':
    unittest.main()
