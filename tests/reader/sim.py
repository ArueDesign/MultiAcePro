"""An ACE 2 Pro on ACE2-Open as multiACE sees it: two RC522 readers behind the
one-byte tunnel, cards that ride on turning spools, and a clock. Register
level: what a card answers depends on the field, on its own ISO 14443 state
and on the reader's Crypto1 bit, as on the chip.

bambu_tag_dump.json and anycubic_ntag_dump.json are the tag dumps published
in github.com/Simon-CR/ace2-pro-firmware-research (MIT)."""
import hashlib
import hmac
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
IDLE, ACTIVE, AUTH, HALT = 'idle', 'active', 'auth', 'halt'


def bambu_keys(uid):
    """Key A of all sectors, written from RFC 5869 and the published salt -
    on purpose not the code under test."""
    prk = hmac.new(bytes.fromhex('9a759cf2c4f7caff222cb9769b41bc96'), uid,
                   hashlib.sha256).digest()
    okm = b''
    t = b''
    for i in range(1, 4):
        t = hmac.new(prk, t + b'RFID-A\0' + bytes([i]),
                     hashlib.sha256).digest()
        okm += t
    return [okm[6 * s:6 * s + 6] for s in range(16)]


def dump_blocks():
    with open(os.path.join(HERE, 'bambu_tag_dump.json')) as f:
        return {int(k): bytes(v) for k, v in json.load(f).items()}


class Card:
    """`at`: lane position (mm) of the best coupling. It answers SELECT
    within `sel` mm of it, frames that need power (auth, READ) within
    `rd` mm."""

    def __init__(self, uid, at=0, sel=40, rd=40):
        self.uid, self.at, self.sel, self.rd = bytes.fromhex(uid), at, sel, rd
        self.state = IDLE
        self.present = True


class Mifare(Card):
    kind = 'mifare'

    def __init__(self, uid, blocks=None, keys=None, **kw):
        super().__init__(uid, **kw)
        self.blocks = dict(dump_blocks() if blocks is None else blocks)
        self.keys = keys or bambu_keys(self.uid)
        self.sector = None


class Ntag(Card):
    kind = 'ntag'

    def __init__(self, uid, user=b'', size=0x12, **kw):
        super().__init__(uid, **kw)
        u = self.uid
        self.mem = bytearray(4 * (4 + size * 2 + 5))
        self.mem[0:9] = bytes([u[0], u[1], u[2], 0x88 ^ u[0] ^ u[1] ^ u[2],
                               u[3], u[4], u[5], u[6],
                               u[3] ^ u[4] ^ u[5] ^ u[6]])
        self.mem[12:16] = bytes([0xE1, 0x10, size, 0])
        self.mem[16:16 + len(user)] = user


class Reader:
    def __init__(self):
        self.reg = {0x01: 0, 0x08: 0, 0x0D: 0, 0x12: 0, 0x13: 0, 0x14: 0x83}
        self.tx = bytearray(64)
        self.rx = bytearray(64)
        self.bits = 0
        self.field = None


class Unit:
    """The device end of send_request_to."""
    strict_reqa = False

    def __init__(self, op_s=0.010):
        self.now = 100.0
        self.op_s = op_s
        self.readers = [Reader(), Reader()]
        self.cards = {}                       # slot -> Card
        self.lane = {s: [0.0, 0.0, 0.0, 0.0] for s in range(4)}
        self.ops = []                         # every tunnel op
        self.moves = []
        self.fault = None                     # fn(n, op) -> None|'lost'|'lost_ran'
        self.on_op = None
        self.prefer = {}                      # reader -> slot that wins op 6

    # clock and lanes ------------------------------------------------------
    def pos(self, slot):
        base, dist, speed, t0 = self.lane[slot]
        if not dist:
            return base
        d = min(abs(dist), speed * (self.now - t0))
        return base + (d if dist > 0 else -d)

    def move(self, slot, dist, speed):
        self.lane[slot] = [self.pos(slot), dist, speed, self.now]
        self.moves.append((slot, dist))

    def stop(self, slot):
        p = self.pos(slot)
        start = self.lane[slot][0]
        self.lane[slot] = [p, 0.0, 0.0, 0.0]
        return p - start

    # field ----------------------------------------------------------------
    def _near(self, slot, rng):
        c = self.cards.get(slot)
        return (c is not None and c.present
                and abs(self.pos(slot) - c.at) <= getattr(c, rng))

    def _refresh(self, r):
        """A card outside the field, or without a field, forgets its state."""
        rd = self.readers[r]
        for s in (2 * r, 2 * r + 1):
            c = self.cards.get(s)
            if c and (rd.reg[0x14] & 3 != 3 or not self._near(s, 'sel')):
                c.state = IDLE

    def _active(self, r):
        for s in (2 * r, 2 * r + 1):
            c = self.cards.get(s)
            if c and c.state in (ACTIVE, AUTH):
                return s, c
        return None, None

    def _select(self, r, wake=False):
        rd = self.readers[r]
        rd.reg[0x08] &= ~0x08
        self._refresh(r)
        found = []
        for s in (2 * r, 2 * r + 1):
            c = self.cards.get(s)
            if not self._near(s, 'sel') or rd.reg[0x14] & 3 != 3:
                continue
            # A selected card meets the REQA of op 6: v2.00's own double
            # SELECT (_rc_stable_uid) gets an answer from it, the standard
            # says it stays silent once (strict_reqa).
            if c.state == AUTH or (self.strict_reqa and c.state == ACTIVE):
                c.state = IDLE
                continue
            if c.state == HALT and not wake:
                continue
            found.append((s, c))
        if not found:
            return None
        found.sort(key=lambda x: x[0] != self.prefer.get(r, x[0]))
        found[0][1].state = ACTIVE
        return found[0]

    def _transceive(self, r, n, cmd):
        rd = self.readers[r]
        self._refresh(r)
        s, c = self._active(r)
        rd.bits = 0
        frame = bytes(rd.tx[:n])
        crypto = bool(rd.reg[0x08] & 0x08)
        if cmd == 0x0E:                       # MFAuthent
            assert n == 12 and frame[0] == 0x60
            rd.reg[0x08] &= ~0x08
            if c is None:
                return 1
            sector = frame[1] // 4
            ok = (c.kind == 'mifare' and self._near(s, 'rd')
                  and frame[8:12] == c.uid and frame[2:8] == c.keys[sector]
                  and (c.state == AUTH) == crypto)
            if ok:
                c.state, c.sector = AUTH, sector
                rd.reg[0x08] |= 0x08
            else:
                c.state = IDLE if c.kind == 'mifare' else c.state
            return 0 if ok else 1
        if c is None or not self._near(s, 'rd'):
            return 1
        if (c.state == AUTH) != crypto:       # one side encrypts alone
            c.state = IDLE
            return 1
        if not rd.reg[0x12] & 0x80:           # no CRC_A on the frame
            return 1
        out = None
        if frame[0] == 0x30 and c.kind == 'ntag':
            p = frame[1] * 4
            out = bytes((c.mem + c.mem[:16])[p:p + 16])
        elif frame[0] == 0x30:
            if c.state == AUTH and frame[1] // 4 == c.sector:
                out = c.blocks.get(frame[1], bytes(16))
            else:
                rd.rx[0] = 0x04               # NAK
                rd.bits = 4
                c.state = IDLE
                return 0
        elif frame[0] == 0xA2 and c.kind == 'ntag' and n == 6:
            c.mem[frame[1] * 4:frame[1] * 4 + 4] = frame[2:6]
            rd.rx[0], rd.bits = 0x0A, 4
            return 0
        if out is None:
            return 1
        rd.rx[:16] = out
        rd.bits = 0x80
        return 0

    def _op(self, packed):
        r = packed >> 24 & 1
        op, a1, a2 = packed >> 16 & 0x7F, packed >> 8 & 0x3F, packed & 0xFF
        rd = self.readers[r]
        if op == 0:
            return rd.reg.get(a1, 0)
        if op == 1:
            rd.reg[a1] = a2
            self._refresh(r)
            return 0
        if op == 2:
            rd.tx[a1] = a2
            return 0
        if op == 3:
            return self._transceive(r, a1, a2)
        if op == 4:
            return rd.rx[a1]
        if op == 5:
            return rd.bits
        if op == 6:
            return 0 if self._select(r) else 1
        raise AssertionError('op %d' % op)

    # the firmware's own identify (V1.1.60O) -------------------------------
    def _identify(self, slot):
        r = slot >> 1
        hit = self._select(r, wake=True)
        none = {'index': slot, 'sku': '', 'type': '', 'brand': '',
                'color': [0, 0, 0], 'rfid': 0, 'code': 3}
        if not hit:
            return none
        s, c = hit
        res = dict(none, code=0, rfid=2)
        if c.kind == 'mifare':
            # decode_bambu_classic: presets, and the colour from bytes 2-4
            res.update(sku='SM' + c.uid.hex().upper(), type='PLA Basic',
                       tag={'field2': 0x0102})
            if self._near(s, 'rd') and c.keys == bambu_keys(c.uid):
                res['type'] = c.blocks[4].split(b'\0')[0].decode(
                    'latin1')
                res['color'] = list(c.blocks[5][2:5])
        else:
            user = bytes(c.mem[16:])
            if not self._near(s, 'rd'):
                res = none
            elif user[:2] == b'\x7b\x00':
                res.update(sku=user[4:24].split(b'\0')[0].decode(),
                           type=user[44:64].split(b'\0')[0].decode(),
                           color=list(user[65:68])[::-1])
            elif b'openspool' in user:
                j = json.loads(user[user.index(b'{'):user.index(b'}') + 1])
                h = j['color_hex']
                res.update(sku='OPENSPOOL', type=j['type'],
                           color=[int(h[i:i + 2], 16) for i in (0, 2, 4)],
                           tag={'field2': 0x0101})
            else:
                res = none
        if res['type']:                       # halted after a good read
            c.state = HALT
        return res

    def request(self, method, params):
        """Returns the reply dict, or None when it is lost."""
        n = len(self.ops)
        if method == 'filament_identify':
            idx = params['index']
            if idx & 0x80000000:
                op = (idx >> 16 & 0x7F, idx >> 8 & 0x3F, idx & 0xFF)
                self.ops.append(op)
                if self.on_op:
                    self.on_op(n, op)
                bad = self.fault(n, op) if self.fault else None
                if bad == 'lost':
                    return None
                self.now += self.op_s
                code = self._op(idx)
                return None if bad else {'code': 0, 'result': {'code': code}}
            self.now += 0.25
            return {'code': 0, 'result': self._identify(idx)}
        if method == 'feed_or_rollback_raw':
            self.now += 0.01
            d = params['length'] * (-1 if params['mode'] else 1)
            self.move(params['index'], d, params['speed'])
            return {'code': 0, 'msg': 'success'}
        raise AssertionError(method)

    def clean(self, r):
        rd = self.readers[r]
        return not rd.reg[0x08] & 0x08 and rd.reg[0x14] == 0x83


class Reactor:
    NEVER = 9e9

    def __init__(self, unit):
        self.u = unit

    def monotonic(self):
        return self.u.now

    def pause(self, until):
        self.u.now = max(self.u.now, until)
