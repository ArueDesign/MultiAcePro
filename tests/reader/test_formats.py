"""ace_tag_formats.py and the supplied formats, on real published dumps."""
import copy
import json
import os
import shutil
import struct
import tempfile
import time
import unittest

import load

T = load.new('ace_tag_formats')
SHIPPED = os.path.join(load.CODE, 'tag_formats')
with open(os.path.join(load.HERE, 'tag_dumps.json')) as _f:
    DUMPS = json.load(_f)
GOOD = {'schema': 'tagformat/1', 'id': 'mine', 'name': 'Mine',
        'match': {'raw': [{'at': 0, 'any': ['AABB']}]},
        'fields': {'material': {'at': 2, 'len': 8, 'type': 'text'},
                   'color': {'at': 10, 'type': 'rgb'}}}
MINE = b'\xaa\xbbPLA\0\0\0\0\0\x11\x22\x33' + bytes(131)


def user(name):
    data = bytes.fromhex(DUMPS[name]['user'])
    return data.ljust(bytes.fromhex(DUMPS[name]['cc'])[2] * 8, b'\0')


def ndef(tnf, rtype, payload, uid=b'', short=True):
    head = 0xC0 | tnf | (0x10 if short else 0) | (0x08 if uid else 0)
    size = (bytes([len(payload)]) if short
            else struct.pack('>I', len(payload)))
    msg = (bytes([head, len(rtype)]) + size
           + (bytes([len(uid)]) if uid else b'') + rtype + uid + payload)
    size = (bytes([len(msg)]) if len(msg) < 255
            else b'\xff' + struct.pack('>H', len(msg)))
    return b'\x03' + size + msg + b'\xfe'


def js(**kw):
    return ndef(2, b'application/json', json.dumps(kw).encode())


class Dir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=load.TMP)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def put(self, name, obj):
        with open(os.path.join(self.dir, name), 'w') as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def load(self, **kw):
        return T.load([SHIPPED, self.dir], **kw)


class Shipped(unittest.TestCase):
    reg = T.load([SHIPPED])

    def got(self, name):
        out = T.decode(user(name), DUMPS[name]['uid'], self.reg)
        return {k: v for k, v in (out or {}).items() if k != 'colors'}

    def test_all_load(self):
        self.assertEqual(self.reg.errors, [])
        self.assertEqual(len(self.reg.active), 11)
        self.assertEqual(self.reg.active[-1]['id'], 'json-generic')

    def test_elegoo(self):
        self.assertEqual(self.got('elegoo'), {
            'material': 'PLA', 'brand': 'Elegoo', 'color': 'FF0000',
            'min_temp': 190, 'max_temp': 230, 'diameter_mm': 1.75,
            'weight_g': 1000, 'format': 'elegoo', 'format_name': 'Elegoo'})

    def test_tigertag(self):
        self.assertEqual(self.got('tigertag'), {
            'material': 'PETG-CF', 'subtype': 'Carbon', 'brand': 'R3D',
            'color': '141618', 'min_temp': 230, 'max_temp': 260,
            'bed_min_temp': 70, 'bed_max_temp': 90, 'dry_temp': 60,
            'dry_hours': 8, 'diameter_mm': 1.75, 'weight_g': 1000,
            'format': 'tigertag', 'format_name': 'TigerTag'})

    def test_opentag3d(self):
        got = self.got('opentag3d')
        self.assertEqual(
            (got['material'], got['subtype'], got['brand'], got['color'],
             got['min_temp'], got['max_temp'], got['weight_g'],
             got['density'], got['format']),
            ('PLA', 'Pure', 'Polar Filament', '14ADDB', 205, 245, 1000, 1.24,
             'opentag3d-v2'))

    def test_spoolease(self):
        got = T.decode(user('spoolease'), '', self.reg)
        self.assertEqual((got['material'], got['brand'], got['colors']),
                         ('PLA', 'eSUN', ['B87333', '50C878', 'D4AF37']))

    def test_qidi(self):
        d = DUMPS['qidi']
        blocks = {int(k): bytes.fromhex(v) for k, v in d['blocks'].items()}
        self.assertEqual(T.mifare_plan(self.reg), [(b'\xff' * 6, 4)])
        got = T.decode_mifare(blocks, d['uid'], self.reg)
        self.assertEqual((got['material'], got['subtype'], got['brand'],
                          got['color'], got['format']),
                         ('PETG', 'Rapido', 'QIDI', '1714B0', 'qidi'))
        self.assertIsNone(T.decode_mifare({4: bytes(16)}, '', self.reg))
        self.assertIsNone(T.decode_mifare({4: b'\xff' * 16}, '', self.reg))

    def test_plain_json_and_openspool_with_an_id(self):
        got = self.got('openspool')
        self.assertEqual((got['material'], got['color'], got['min_temp']),
                         ('PLA', 'F330F9', 180))

    def test_links(self):
        for data, want in (
                (ndef(1, b'T', b'\x02enSPOOL:12\nFILAMENT:3'),
                 ('nfc2klipper', 12)),
                (ndef(1, b'U', b'\0web+spoolman:s-7'), ('spoolman-link', 7)),
                (ndef(1, b'U', b'\x03my.host:7912/spool/show/33'),
                 ('spoolman-url', 33))):
            got = T.decode(data, '', self.reg)
            self.assertEqual((got['format'], got['spool_id']), want)
            self.assertNotIn('material', got)

    def test_not_ours(self):
        for data in (b'', bytes(144), b'\xff' * 144, b'\x7b\x00' + bytes(142),
                     ndef(1, b'U', b'\x04example.com/spool'),
                     ndef(1, b'T', b'\x02enhello'),
                     js(url='x'), js(protocol='openspool')):
            self.assertIsNone(T.decode(data, '', self.reg), data[:20])

    def test_cut_short(self):
        """A prefix of a tag gives nothing or the whole truth."""
        for name in ('elegoo', 'tigertag', 'opentag3d', 'spoolease',
                     'openspool'):
            data = user(name)
            full = T.decode(data, '', self.reg)
            for n in range(0, len(data), 4):
                got = T.decode(data[:n], '', self.reg, partial=True)
                self.assertIn(got, (None, full), (name, n))
            self.assertIsNone(T.decode(data[:8], '', self.reg, partial=True))

    def test_random_bytes(self):
        import random
        rng = random.Random(3)
        heads = [user(n)[:k] for n in ('elegoo', 'tigertag', 'opentag3d',
                                       'spoolease', 'openspool')
                 for k in (4, 16, 40)]
        t = time.monotonic()
        for i in range(3000):
            data = rng.choice(heads) + bytes(
                rng.randrange(256) for _ in range(rng.randrange(140)))
            out = T.decode(data, '', self.reg)
            if out:
                json.dumps(out)
                self.assertFalse(set(''.join(str(v) for v in out.values()))
                                 & set('"\\<>;\n'))
        self.assertLess(time.monotonic() - t, 20)

    def test_never_a_reserved_name(self):
        self.assertFalse(T.RESERVED_IDS & {e['id'] for e in self.reg.formats})


class Records(unittest.TestCase):
    def test_id_and_long_records(self):
        body = b'{"a":1}'
        for kw in ({}, {'uid': b'x'}, {'short': False},
                   {'uid': b'abc', 'short': False}):
            self.assertEqual(
                T.ndef_records(ndef(2, b'application/json', body, **kw)),
                [(2, 'application/json', body)], kw)

    def test_long_message(self):
        data = ndef(2, b'application/json', b'x' * 400, short=False)
        self.assertEqual(len(T.ndef_records(data)[0][2]), 400)
        self.assertEqual(T.ndef_records(data[:300]), [])

    def test_garbage(self):
        for data in (b'\x03', b'\x03\xff', b'\x03\xff\xff', b'\x03\x05\xd2',
                     b'\x01' * 200, b'\x03\x03\xd2\xff\xff', bytes(5000)):
            self.assertEqual(T.ndef_records(data), [], data[:8])


class Validate(unittest.TestCase):
    def bad(self, change, word=''):
        obj = copy.deepcopy(GOOD)
        change(obj)
        out = T.validate(obj)
        self.assertTrue(out)
        self.assertIn(word, ' '.join(out))

    def test_good(self):
        self.assertEqual(T.validate(GOOD), [])

    def test_refused(self):
        self.bad(lambda o: o.update(schema='x'), 'schema')
        self.bad(lambda o: o.update(id='../x'), 'id')
        self.bad(lambda o: o.update(id='openspool'))
        self.bad(lambda o: o.update(fields={}))
        self.bad(lambda o: o.update(extra=1), 'extra')
        self.bad(lambda o: o['match'].update(ndef={'mime': 'a/b'}))
        self.bad(lambda o: o['match'].update(raw=[]))
        self.bad(lambda o: o['match']['raw'][0].update(any=['XY']))
        self.bad(lambda o: o['fields'].update(nozzle={'at': 1, 'type': 'u8'}),
                 'min_temp')
        self.bad(lambda o: o['fields']['color'].update(type='float'))
        self.bad(lambda o: o['fields']['color'].update(at=-1))
        self.bad(lambda o: o['fields']['color'].update(at=10 ** 9))
        self.bad(lambda o: o['fields']['material'].update(
            lookup='../../etc/passwd'))

    def test_anything(self):
        for obj in (None, [], 'x', 5, {}, {'match': 1}, {'fields': []},
                    {'schema': [], 'id': {}, 'name': 3, 'match': {'raw': 7},
                     'fields': {'material': None}}):
            self.assertTrue(T.validate(obj), obj)

    def test_regex(self):
        for ok in (r'^SPOOL:(?P<spool_id>\d+)', r'id=(?P<spool_id>\d{1,9})$'):
            self.assertIsNone(T.check_regex(ok)[1], ok)
        for bad in (r'(a+)+$', r'(a|a)*b', r'(?=a)b', r'(a)\1', '(', 'x' * 201,
                    r'.*.*.*.*.*x', r'(?:a*)*',
                    r'^\w*\w*\w*x', r'a?' * 60, r'.*a.*b.*c',
                    # refused for the work of each try, not their number
                    r'^(\w)+(\w)+(\w)+(\w){150}(?P<material>!)',
                    r'^[^\W\s]+[^\W\s]+[^\W\s]+[^\W\s]{150}!',
                    r'^\w+\w+\w+\w{150}!'):
            self.assertIsNotNone(T.check_regex(bad)[1], bad)

    def test_useful_regex(self):
        """Several texts with a separator are no slow pattern."""
        for flag in ('', '(?i)'):
            rx, problem = T.check_regex(
                flag + r'^(?P<brand>[^;]+);(?P<material>[^;]+);'
                r'(?P<subtype>[^;]*);(?P<color>[0-9A-F]{6})(?:;(\d+)g)?$')
            self.assertIsNone(problem)
            self.assertEqual(rx.search('eSun;PLA;Silk;11AA22;1000g')[
                'subtype'], 'Silk')
        self.assertIsNone(T.check_regex(
            r'^(?P<material>\w{2,8}) (?P<brand>.{1,30}) (?P<weight_g>\d+)g')[1])

    def test_separator_shortcut(self):
        """_never() may only say so when it is true."""
        import re
        for flag in (0, re.I, re.A, re.S):
            for item in ('a', '[^;]', '[^a]', '[a-z]', '[^a-z]', r'\w', r'\W',
                         r'\d', r'\D', r'\s', r'[^\s;]', '.', r'[^\W\d]',
                         '[;-]', '[K]', '[^k]'):
                tree = T._sre().parse(item, flag)
                rx = re.compile(item, flag)
                for c in range(256):
                    if T._never(tree[0], c, not flag & re.I):
                        self.assertIsNone(rx.match(chr(c)),
                                          (item, flag, chr(c)))

    def test_slowest_allowed_regex(self):
        """The dearest patterns that pass, on the worst text they can get."""
        worst = 0
        for p in (r'^.*.*x$', r'^a*a*b$', r'\w+x!', r'^(\w)+(\w)+!',
                  r'^\w+\w+\w{5}!', r'a{0,40}a{0,40}b', r'\w{200}!',
                  r'^(\w){5,200}(?:a|b)\w{1,60}(?:a|b)\w{1,60}(\w)?!',
                  r'^\w{1,60}(\w){1,60}(a){1,60}(?:a|ab|\w)?!'):
            rx, problem = T.check_regex(p)
            self.assertIsNone(problem, p)
            for text in ('a' * T.MAX_SUBJECT,
                         'ab' * (T.MAX_SUBJECT // 2 - 1) + 'xc'):
                t = time.monotonic()
                self.assertIsNone(rx.search(text) if 'a{' not in p else None)
                worst = max(worst, time.monotonic() - t)
        # Characters above U+FFFF in a class are compared one after the other.
        # The first two took 135 ms and passed as if the class were one step.
        def big(n):
            return ''.join(chr(0x1F000 + 3 * i) for i in range(n))
        for p in ('^.*.*[^%s]{9}!' % big(170), '.{0,60}[^%s]{40}!' % big(160),
                  '^(?:[^%s])*[^%s]*!!' % (big(60), big(60)),
                  '(?i)^.*.*[%s-%s]!' % (big(150), chr(0x1FFFF))):
            self.assertIn('too many open', T.check_regex(p)[1] or '', p[:9])
        for p in ('^[^%s]*!!' % big(170), '^[^%s]*[^%s]*!!' % (
                big(3), big(3)), r'^[^\W\s\d]*\w*!!'):
            rx, problem = T.check_regex(p)
            self.assertIsNone(problem, p[:9])
            for text in ('a' * T.MAX_SUBJECT, chr(0x1F001) * T.MAX_SUBJECT):
                t = time.monotonic()
                self.assertIsNone(rx.search(text))
                worst = max(worst, time.monotonic() - t)
        print('\n  slowest allowed pattern: %.0f ms' % (worst * 1000), end='')
        self.assertLess(worst, 0.15)        # about 20 ms on a desktop

    def test_random_regex(self):
        """Whatever passes the check is quick on text made to be slow."""
        import random
        rng = random.Random(7)
        worst, passed = (0, ''), 0
        end = time.monotonic() + 3
        while time.monotonic() < end:
            p = rng.choice(('^', '^', '', '(?i)^'))
            for _ in range(rng.randint(1, 6)):
                p += rng.choice((r'\w', 'a', '.', '[^;]', r'(\w)', '(?:ab)',
                                 r'(?:\wa)', r'[^\W\s]', '[^%s]' % ''.join(
                                     chr(0x1F000 + 3 * i) for i in range(
                                         rng.randint(1, 60)))
                                 )) + rng.choice((
                                     '+', '*', '{1,60}', '{100}', '?', '+?',
                                     '{5,200}', ''))
                p += rng.choice(('', '', ';', 'a', '(?:a|b)',
                                 r'(?:a|ab|\w)?'))
            rx = T.check_regex(p + rng.choice(('!', '$', '')))[0]
            for text in ('a' * 512, 'ab' * 256, 'a;' * 256) if rx else ():
                passed += 1
                t = time.monotonic()
                rx.search(text)
                worst = max(worst, (time.monotonic() - t, p))
        self.assertGreater(passed, 1000)
        self.assertLess(worst[0], 0.15, worst[1])

    def test_time_is_limited_for_all_formats_together(self):
        obj = dict(GOOD, match={'ndef': {
            'text': r'^\w+\w+\w{5}(?P<material>!)'}})
        del obj['fields']
        reg = T.single(obj)
        self.assertEqual(reg.errors, [])
        reg.active *= T.MAX_USER_FILES
        data = ndef(1, b'T', b'\x02en' + b'a' * 500, short=False)
        t = time.monotonic()
        self.assertIsNone(T.decode(data, '', reg))
        self.assertLess(time.monotonic() - t, T.DECODE_BUDGET_S + 0.15)


class Load(Dir):
    def test_own_format(self):
        self.put('mine.json', GOOD)
        reg = self.load()
        self.assertEqual(reg.status(), {'count': 12, 'user': 1, 'errors': 0})
        got = T.decode(MINE, '', reg)
        self.assertEqual((got['material'], got['color'], got['format_name']),
                         ('PLA', '112233', 'Mine'))

    def test_own_replaces_shipped(self):
        self.put('elegoo.json', dict(GOOD, id='elegoo', name='New'))
        reg = self.load()
        self.assertEqual(reg.get('elegoo')['name'], 'New')
        self.assertIsNone(T.decode(user('elegoo'), '', reg))
        self.assertEqual(reg.status()['count'], 11)

    def test_own_wins_over_shipped(self):
        obj = copy.deepcopy(GOOD)
        obj['match'] = {'raw': [{'at': 0, 'any': [
            user('elegoo')[:2].hex()]}]}
        obj['fields'] = {'material': {'const': 'ABS'}}
        self.put('mine.json', obj)
        got = T.decode(user('elegoo'), '', self.load())
        self.assertEqual((got['format'], got['material']), ('mine', 'ABS'))

    def test_switched_off(self):
        self.put('disabled.json', ['elegoo', 7, None])
        self.assertIsNone(T.decode(user('elegoo'), '', self.load()))
        self.put('disabled.json', '{broken')
        self.assertIsNotNone(T.decode(user('elegoo'), '', self.load()))

    def test_broken_files(self):
        self.put('a.json', '{')
        self.put('b.json', '[' * 30000)
        self.put('c.json', 'x' * (T.MAX_FILE + 1))
        self.put('d.json', dict(GOOD, schema='tagformat/9'))
        self.put('e.json', GOOD)
        self.put('f.json', GOOD)                        # same id again
        os.mkdir(os.path.join(self.dir, 'g.json'))
        with open(os.path.join(self.dir, 'h.json'), 'wb') as f:
            f.write(b'\xff\xfe\x00')
        reg = self.load()
        self.assertEqual(reg.status(), {'count': 12, 'user': 1, 'errors': 7})
        self.assertIsNotNone(T.decode(MINE, '', reg))

    def test_too_many(self):
        for i in range(70):
            self.put('u%02d.json' % i, dict(GOOD, id='u%02d' % i))
        t = time.monotonic()
        reg = self.load()
        print('\n  64 own formats load in %.0f ms'
              % ((time.monotonic() - t) * 1000), end='')
        self.assertEqual(reg.status()['user'], 64)
        self.assertEqual(len(reg.errors), 1)

    def test_no_folders(self):
        reg = T.load(['/nowhere', '/nowhere/else'])
        self.assertEqual(reg.active, [])
        self.assertIsNone(T.decode(MINE, '', reg))
        self.assertIsNone(T.decode(MINE, '', None))

    def test_captures(self):
        reg = self.load()
        got = T.decode_capture({'uid': 'AA', 'kind': 'ntag', 'first_page': 4,
                                'hex': user('elegoo').hex()}, reg)
        self.assertEqual(got['format'], 'elegoo')
        got = T.decode_capture({'uid': 'AA', 'kind': 'mifare',
                                'first_page': 4, 'hex':
                                DUMPS['qidi']['blocks']['4']}, reg)
        self.assertEqual(got['format'], 'qidi')
        self.assertIsNone(T.decode_capture({'hex': 'zz'}, reg))

    def test_try_format(self):
        self.assertEqual(T.try_format(GOOD, MINE)[0]['material'], 'PLA')
        self.assertTrue(T.try_format({'id': 1}, MINE)[1])

    def test_supplied_dir(self):
        self.assertEqual(os.path.realpath(T.supplied_dir()),
                         os.path.realpath(SHIPPED))


if __name__ == '__main__':
    unittest.main()
