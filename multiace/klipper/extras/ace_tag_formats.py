"""Tag formats described as data: read filament tags by JSON format files.

A format file says how to recognise a tag (raw bytes, an NDEF record or a
MIFARE block) and where the filament data is. MultiAce Pro ships files for
the open formats, a user can add his own. No code runs from a format file.

This module has no Klipper import. Klipper (ace.py, ace_rc522.py) and the web
backend load the same file. Standard library only.

  validate(obj) -> [problem, ...]           an empty list means: usable
  load(dirs, disabled) -> Registry          reads the folders, never raises
  decode(user_bytes, uid, registry) -> dict or None
      user_bytes is the user memory of an NTAG, from page 4 on
  decode_mifare(blocks, uid, registry) -> dict or None
      blocks is {absolute block number: 16 bytes}
  decode_capture(capture, registry) -> dict or None
      capture is one entry of multiace_tag_captures.json
  try_format(obj, data, uid) -> (dict or None, [problem, ...])

The schema is described in docs/ADD-A-TAG.md. In short:
  {"schema": "tagformat/1", "id": ..., "name": ..., "spec": url,
   "match": one of {"raw": [{"at": n, "any": [hex]}]},
                   {"ndef": {"mime" | "uri" | "text": ...}},
                   {"mifare": {"key": 12 hex digits, "block": n}}
            and optional "when", "json_has", "json_is",
   and the data as "fields", "json", "query" or named groups of the regex}
"""
import json
import math
import os
import re
import time
from urllib.parse import parse_qs, urlsplit

SCHEMA = 'tagformat/1'
MAX_FILE = 32 * 1024
MAX_USER_FILES = 64
MAX_REGEX = 200
MAX_SUBJECT = 512
MAX_DATA = 1024             # bytes of user memory looked at (NTAG216: 888)
MAX_TABLE_FILE = 256 * 1024
GENERIC_ID = 'json-generic'     # always asked last
DISABLED_FILE = 'disabled.json'
# Steps a regex may need in the worst case, see _regex_cost: a few hundredths
# of a second. Everything above is refused when the file is checked, because a
# running match cannot be stopped and holds up all of Klipper.
REGEX_COST = 3000000
# All regexes of one tag together. Formats behind this limit are not asked.
DECODE_BUDGET_S = 0.3

ID_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,39}\Z')
_TABLE_RE = re.compile(r'([a-z0-9][a-z0-9_-]{0,39})(?:\.json)?\Z')
_HEX_RE = re.compile(r'(?:[0-9A-Fa-f]{2})+\Z')
_NUM_TYPES = {'u8': 1, 'u16': 2, 'u24': 3, 'u32': 4}
_COLOR_TYPES = {'rgb': 3, 'rgba': 4, 'abgr': 4}
_TEXT_TYPES = ('text', 'bcd_ascii')

# name -> (lowest, highest plausible value, digits after the point)
_NUMBERS = {
    'min_temp': (100, 500, 0), 'max_temp': (100, 500, 0),
    'bed_min_temp': (20, 200, 0), 'bed_max_temp': (20, 200, 0),
    'dry_temp': (30, 200, 0), 'dry_hours': (1, 96, 1),
    'diameter_mm': (1.0, 3.5, 3), 'density': (0.3, 12, 3),
    'weight_g': (1, 20000, 1),
}
_TEXTS = {'material': 24, 'subtype': 32, 'brand': 48, 'color_name': 48}
_COLORS = ('color', 'color2', 'color3', 'color4', 'colors')
# One value instead of a range: used for both ends when they are missing.
_SINGLE = {'temp': ('min_temp', 'max_temp'),
           'bed_temp': ('bed_min_temp', 'bed_max_temp')}
OUTPUT_NAMES = (tuple(_TEXTS) + _COLORS + tuple(_NUMBERS) + tuple(_SINGLE)
                + ('spool_id',))
_TOP_KEYS = ('schema', 'id', 'name', 'spec', 'match', 'base', 'endian',
             'fields', 'json', 'query', 'split', 'note')
_FIELD_KEYS = ('at', 'len', 'type', 'scale', 'empty', 'map', 'lookup',
               'scale_by', 'const')


# ---------------------------------------------------------------- NDEF

_URI_PREFIX = (
    '', 'http://www.', 'https://www.', 'http://', 'https://', 'tel:',
    'mailto:', 'ftp://anonymous:anonymous@', 'ftp://ftp.', 'ftps://',
    'sftp://', 'smb://', 'nfs://', 'ftp://', 'dav://', 'news:', 'telnet://',
    'imap:', 'rtsp://', 'urn:', 'pop:', 'sip:', 'sips:', 'tftp:', 'btspp://',
    'btl2cap://', 'btgoep://', 'tcpobex://', 'irdaobex://', 'file://',
    'urn:epc:id:', 'urn:epc:tag:', 'urn:epc:pat:', 'urn:epc:raw:',
    'urn:epc:', 'urn:nfc:')


def ndef_records(data):
    """[(tnf, type, payload)] of the NDEF messages in the user memory of an
    NTAG. A record that is not completely there is left out, and so is
    everything behind it: half a record is never decoded."""
    data = bytes(data or b'')[:MAX_DATA]
    out = []
    pos = 0
    while pos < len(data):
        tag = data[pos]
        pos += 1
        if tag == 0x00:
            continue
        if tag == 0xFE or pos >= len(data):
            break
        size = data[pos]
        pos += 1
        if size == 0xFF:
            if pos + 2 > len(data):
                break
            size = int.from_bytes(data[pos:pos + 2], 'big')
            pos += 2
        if tag == 0x03:
            if not _message(data[pos:pos + size], out) \
                    or pos + size > len(data):
                break
        elif tag not in (0x01, 0x02, 0xFD):
            break       # not a TLV area: raw data, nothing to find here
        pos += size
    return out


def _message(msg, out):
    """Adds the complete records of one message, False on a broken one."""
    pos = 0
    while pos < len(msg):
        if pos + 2 > len(msg):
            return False
        head, type_len = msg[pos], msg[pos + 1]
        pos += 2
        size_len = 1 if head & 0x10 else 4
        if head & 0x20 or pos + size_len > len(msg):
            return False        # chunked records are not used on such tags
        size = int.from_bytes(msg[pos:pos + size_len], 'big')
        pos += size_len
        id_len = 0
        if head & 0x08:
            if pos >= len(msg):
                return False
            id_len = msg[pos]
            pos += 1
        end = pos + type_len + id_len + size
        if end > len(msg):
            return False
        rtype = msg[pos:pos + type_len].decode('latin-1')
        out.append((head & 0x07, rtype, msg[pos + type_len + id_len:end]))
        pos = end
        if head & 0x40:
            break
    return True


def ndef_last_byte(data):
    """Bytes of user memory needed for all NDEF messages that start in
    `data`, 0 when there is none."""
    data = bytes(data or b'')
    pos = need = 0
    while pos < len(data):
        tag = data[pos]
        pos += 1
        if tag == 0x00:
            continue
        if tag not in (0x01, 0x02, 0x03, 0xFD) or pos >= len(data):
            break
        size = data[pos]
        pos += 1
        if size == 0xFF:
            if pos + 2 > len(data):
                break
            size = int.from_bytes(data[pos:pos + 2], 'big')
            pos += 2
        pos += size
        if tag == 0x03:
            need = pos
    return need


def _uri_of(record):
    tnf, rtype, payload = record
    if tnf == 1 and rtype == 'U' and payload:
        prefix = _URI_PREFIX[payload[0]] if payload[0] < len(_URI_PREFIX) \
            else ''
        return prefix + payload[1:].decode('utf-8', 'replace')
    if tnf == 3:
        return rtype
    return None


def _text_of(record):
    tnf, rtype, payload = record
    if tnf != 1 or rtype != 'T' or not payload:
        return None
    body = payload[1 + (payload[0] & 0x3F):]
    return body.decode('utf-16' if payload[0] & 0x80 else 'utf-8', 'replace')


# ---------------------------------------------------------------- regex

def _sre():
    try:
        from re import _parser as parser
    except ImportError:         # before Python 3.11
        import sre_parse as parser
    return parser


_ONE_CHAR = ('LITERAL', 'NOT_LITERAL', 'ANY', 'IN')


def _never(node, char, plain):
    """True when this one-character node certainly does not match `char`."""
    if not 32 <= char < 127 or not plain and chr(char).isalpha():
        return False
    op, arg = str(node[0]), node[1]
    if op == 'LITERAL':
        return arg != char
    if op == 'NOT_LITERAL':
        return arg == char
    if op != 'IN':
        return False
    negate = str(arg[0][0]) == 'NEGATE'
    inside = False
    for sub_op, sub in arg[1:] if negate else arg:
        name = str(sub_op)
        if name == 'LITERAL':
            inside = inside or sub == char
        elif name == 'RANGE':
            inside = inside or sub[0] <= char <= sub[1]
        elif str(sub) == 'CATEGORY_DIGIT':
            inside = inside or chr(char).isdecimal()
        elif str(sub) == 'CATEGORY_SPACE':
            inside = inside or chr(char).isspace()
        elif str(sub) == 'CATEGORY_WORD':
            inside = inside or chr(char).isalnum() or char == 95
        else:
            return False
    return inside == negate


def _one_char_cost(node):
    r"""Steps to compare one character with this node. Python turns a class
    into a table, but not its characters above U+FFFF and its categories
    such as \w: these it goes through one by one, for every character."""
    if str(node[0]) != 'IN':
        return 1
    one_by_one = 0
    for op, arg in node[1]:
        name = str(op)
        top = (arg if name == 'LITERAL' else arg[1] if name == 'RANGE'
               else 0)
        if name == 'CATEGORY' or top > 0xFFFF:
            one_by_one += 1
    return max(1, one_by_one)


def _flat(nodes):
    """The nodes with the content of plain groups in place of the groups."""
    for op, arg in nodes:
        if str(op) == 'SUBPATTERN' and not arg[1] and not arg[2]:
            yield from _flat(arg[-1])
        else:
            yield op, arg


def _regex_cost(nodes, rest, plain):
    """Upper limit of the steps `nodes` can cost when everything behind them
    costs `rest`: a repeat tries what follows once for every length it can
    have. `plain` = upper and lower case are different."""
    nodes = list(_flat(nodes))
    for i in range(len(nodes) - 1, -1, -1):
        op, arg = nodes[i]
        name = str(op)
        if name in _ONE_CHAR:
            rest += _one_char_cost(nodes[i])
        elif name == 'AT':
            rest += 1
        elif name == 'SUBPATTERN':
            rest = _regex_cost(arg[-1], rest, False) + 2
        elif name == 'BRANCH':
            rest = sum(_regex_cost(b, rest, plain) for b in arg[1]) + 1
        elif name in ('MAX_REPEAT', 'MIN_REPEAT'):
            low, high, item = arg
            item = list(_flat(item))
            if arg[2].getwidth()[0] < 1:
                raise ValueError('a repeated part must not be empty')
            if low > MAX_SUBJECT:
                raise ValueError('a repeat of more than %d is not allowed'
                                 % MAX_SUBJECT)
            high = min(int(high), MAX_SUBJECT)
            if high <= 1:
                rest = _regex_cost(item, rest, plain) + (rest if low < high
                                                         else 0)
            else:
                names = [str(n[0]) for n in item]
                if 'MAX_REPEAT' in names or 'MIN_REPEAT' in names:
                    raise ValueError('a repeat inside a repeat is not '
                                     'allowed')
                if 'BRANCH' in names:
                    raise ValueError('alternatives inside a repeat are not '
                                     'allowed')
                one = len(names) == 1 and names[0] in _ONE_CHAR
                # A group is kept for every turn: about three times the work.
                work = (_one_char_cost(item[0])
                        if one and str(arg[2][0][0]) != 'SUBPATTERN'
                        else 4 * _regex_cost(item, 0, plain))
                after = nodes[i + 1] if i + 1 < len(nodes) else None
                tries = high - low + 1
                if (tries > 1 and one and after is not None
                        and str(after[0]) == 'LITERAL'
                        and _never(item[0], after[1], plain)):
                    # "[^;]+;": only the full length can go on.
                    rest += high * (work + 1)
                else:
                    rest = high * work + tries * rest
        else:
            raise ValueError('%s is not allowed' % name.lower())
        if rest > REGEX_COST:
            raise ValueError(_TOO_SLOW)
    return rest


_TOO_SLOW = ('too many open repeats. Use fewer of them, limit them such as '
             '{1,20}, or put a character between two that the first one '
             'cannot match, such as [^;]+;')


def check_regex(pattern):
    """(compiled, None) or (None, problem). Refuses everything that could
    keep Klipper busy: Python's re has no time limit."""
    if not isinstance(pattern, str) or not pattern:
        return None, 'the regular expression is empty'
    if len(pattern) > MAX_REGEX:
        return None, 'the regular expression is longer than %d characters' \
            % MAX_REGEX
    try:
        tree = _sre().parse(pattern)
        cost = _regex_cost(tree, 0, not tree.state.flags & re.IGNORECASE)
        first = tree[0] if len(tree) else None
        anchored = (first is not None and str(first[0]) == 'AT'
                    and str(first[1]) in ('AT_BEGINNING',
                                          'AT_BEGINNING_STRING')
                    and not (tree.state.flags & re.MULTILINE))
        if not anchored and cost * MAX_SUBJECT > REGEX_COST:
            raise ValueError(_TOO_SLOW + '. It also helps to start with ^')
        return re.compile(pattern), None
    except (re.error, ValueError) as e:
        return None, 'regular expression: %s' % e
    except Exception as e:
        return None, 'regular expression: %s' % (type(e).__name__,)


def _search(rx, text):
    if text is None or len(text) > MAX_SUBJECT:
        return None
    return rx.search(text)


# ---------------------------------------------------------------- check

class Problem(str):
    """One problem in English words, with a `code` and the `values` in it, so
    that the page can say it in another language."""

    def __new__(cls, code, text, **values):
        self = super().__new__(cls, text.format(**values))
        self.code = code
        self.values = {k: str(v) for k, v in values.items()}
        return self


def _is_int(v, low, high):
    return isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def _is_num(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _regex_problem(where, text):
    if _TOO_SLOW in text:
        return Problem('regex_slow', '{where}: regular expression: '
                       + _TOO_SLOW.replace('{', '{{').replace('}', '}}')
                       + ('. It also helps to start with ^'
                          if text.endswith('^') else ''), where=where)
    return Problem('regex', '{where}: {why}', where=where, why=text)


def _unknown_keys(obj, known, where, out):
    extra = sorted(str(k) for k in obj if k not in known)
    if extra:
        out.append(Problem('entry', '{where}: unknown entry {name}',
                           where=where, name=', '.join(extra[:5])))


def _check_map(value, where, out, numbers=False):
    if not isinstance(value, dict) or not value:
        out.append('%s must be an object with at least one entry' % where)
        return
    for k, v in value.items():
        if _map_key(k) is None:
            out.append('%s: "%s" is not a number' % (where, str(k)[:20]))
            return
        if not _is_num(v) and (numbers or not isinstance(v, str)):
            out.append('%s: the value of "%s" must be %s'
                       % (where, k, 'a number' if numbers
                          else 'a text or a number'))
            return


def _map_key(k):
    try:
        return int(k, 16) if k.lower().startswith('0x') else int(k)
    except (ValueError, AttributeError):
        return None


def _check_field(name, spec, tables, out):
    where = 'fields.%s' % name
    if not isinstance(spec, dict):
        out.append(Problem('object', '{where} must be an object',
                           where=where))
        return
    _unknown_keys(spec, _FIELD_KEYS, where, out)
    if 'const' in spec:
        if not isinstance(spec['const'], str) and not _is_num(spec['const']):
            out.append('%s.const must be a text or a number' % where)
        return
    kind = spec.get('type')
    if kind not in _NUM_TYPES and kind not in _COLOR_TYPES \
            and kind not in _TEXT_TYPES:
        out.append(Problem(
            'type', '{where}.type must be one of {list}', where=where,
            list=', '.join(list(_NUM_TYPES) + list(_COLOR_TYPES)
                           + list(_TEXT_TYPES))))
        return
    if not _is_int(spec.get('at'), 0, MAX_DATA):
        out.append(Problem('at', '{where}.at must be a byte offset from 0 to '
                           '{max}', where=where, max=MAX_DATA))
    if kind in _TEXT_TYPES:
        if not _is_int(spec.get('len'), 1, 64):
            out.append(Problem('len', '{where}.len must be a number from 1 '
                               'to 64', where=where))
    if (name in _COLORS) != (kind in _COLOR_TYPES) and 'map' not in spec:
        out.append(Problem('fit', '{where}: type {type} does not fit this '
                           'value', where=where, type=kind))
    for key in ('scale', 'map', 'lookup', 'scale_by'):
        if key in spec and kind not in _NUM_TYPES:
            out.append('%s.%s needs a number type (u8 to u32)' % (where, key))
            return
    if 'scale' in spec and not (_is_num(spec['scale']) and spec['scale'] > 0):
        out.append('%s.scale must be a number above 0' % where)
    if 'map' in spec:
        _check_map(spec['map'], where + '.map', out)
    if 'lookup' in spec:
        m = _TABLE_RE.match(str(spec['lookup']))
        if not m:
            out.append('%s.lookup must be the name of a supplied table'
                       % where)
        elif tables is not None and m.group(1) not in tables:
            out.append('%s.lookup: there is no table "%s"%s'
                       % (where, m.group(1), (', known are ' + ', '.join(
                           sorted(tables))) if tables else ''))
    if 'scale_by' in spec:
        by = spec['scale_by']
        if (not isinstance(by, dict) or by.get('type') not in _NUM_TYPES
                or not _is_int(by.get('at'), 0, MAX_DATA)):
            out.append('%s.scale_by needs at, type and map' % where)
        else:
            _check_map(by.get('map'), where + '.scale_by.map', out, True)
    if 'empty' in spec:
        empty = spec['empty']
        for v in empty if isinstance(empty, list) else [empty]:
            if not isinstance(v, str) and not _is_num(v):
                out.append('%s.empty must be a value or a list' % where)
                break


def _check_match(obj, out):
    match = obj.get('match')
    if not isinstance(match, dict):
        out.append(Problem('match', 'match is missing'))
        return None
    _unknown_keys(match, ('raw', 'ndef', 'mifare', 'when', 'json_has',
                          'json_is'), 'match', out)
    kinds = [k for k in ('raw', 'ndef', 'mifare') if k in match]
    if len(kinds) != 1:
        out.append(Problem('match_kind', 'match needs exactly one of raw, '
                           'ndef or mifare'))
        return None
    kind = kinds[0]
    if kind == 'raw':
        raw = match['raw']
        if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
            out.append('match.raw must be a list of 1 to 8 entries')
            return None
        fixed = 0
        for i, item in enumerate(raw):
            where = 'match.raw[%d]' % i
            if (not isinstance(item, dict)
                    or not _is_int(item.get('at'), 0, MAX_DATA)
                    or not isinstance(item.get('any'), list)
                    or not 1 <= len(item['any']) <= 16):
                out.append('%s needs at and a list any' % where)
                return None
            _unknown_keys(item, ('at', 'any'), where, out)
            for h in item['any']:
                if not isinstance(h, str) or not _HEX_RE.match(h) \
                        or len(h) > 64:
                    out.append('%s.any: "%s" is not hex data of 1 to 32 '
                               'bytes' % (where, str(h)[:20]))
                    return None
            if not any(set(h.upper()) <= {'0'} or set(h.upper()) <= {'F'}
                       for h in item['any']):
                fixed += min(len(h) // 2 for h in item['any'])
        if fixed < 2:
            out.append(Problem(
                'raw_weak', 'match.raw is not specific enough: at least 2 '
                'bytes other than 00 or FF are needed'))
    elif kind == 'ndef':
        ndef = match['ndef']
        if not isinstance(ndef, dict) or len(ndef) != 1 \
                or next(iter(ndef)) not in ('mime', 'uri', 'text'):
            out.append('match.ndef needs exactly one of mime, uri or text')
            return None
        kind, value = next(iter(ndef.items()))
        if kind == 'mime':
            if not isinstance(value, str) or not re.match(
                    r'[A-Za-z0-9.+-]{1,60}/[A-Za-z0-9.+_-]{1,80}\Z', value):
                out.append('match.ndef.mime is not a MIME type')
        else:
            problem = check_regex(value)[1]
            if problem:
                out.append(_regex_problem('match.ndef.%s' % kind, problem))
    else:
        mifare = match['mifare']
        if (not isinstance(mifare, dict)
                or not re.match(r'[0-9A-Fa-f]{12}\Z',
                                str(mifare.get('key', '')))
                or not _is_int(mifare.get('block'), 1, 62)
                or mifare['block'] % 4 == 3):
            out.append('match.mifare needs key (12 hex digits) and block '
                       '(1 to 62, not a sector trailer)')
            return None
        _unknown_keys(mifare, ('key', 'block'), 'match.mifare', out)
        when = match.get('when')
        if not when:
            out.append('a mifare format needs match.when, an empty tag '
                       'would match too')
    when = match.get('when', [])
    if not isinstance(when, list) or len(when) > 8:
        out.append('match.when must be a list of at most 8 entries')
    else:
        for i, w in enumerate(when):
            if (not isinstance(w, dict) or w.get('type') not in _NUM_TYPES
                    or not _is_int(w.get('at'), 0, MAX_DATA)
                    or not _is_num(w.get('min', 0))
                    or not _is_num(w.get('max', 0))
                    or not ('min' in w or 'max' in w)):
                out.append('match.when[%d] needs at, type and min or max' % i)
    for key in ('json_has', 'json_is'):
        if key not in match:
            continue
        if kind != 'mime':
            out.append('match.%s needs match.ndef.mime' % key)
        elif key == 'json_has' and not (
                isinstance(match[key], list) and match[key]
                and all(isinstance(k, str) and k for k in match[key])):
            out.append('match.json_has must be a list of names')
        elif key == 'json_is' and not (
                isinstance(match[key], dict) and match[key] and all(
                    isinstance(v, (str, int, float))
                    for v in match[key].values())):
            out.append('match.json_is must be an object of name and value')
    return kind


def _check_names(value, where, out):
    if not isinstance(value, dict) or not value:
        out.append('%s must be an object with at least one entry' % where)
        return False
    bad = sorted(str(k) for k in value if k not in OUTPUT_NAMES)
    if bad:
        out.append(Problem(
            'value', '{where}: unknown value name {name}. Known are {list}',
            where=where, name=', '.join(b[:30] for b in bad[:5]),
            list=', '.join(OUTPUT_NAMES)))
        return False
    return True


def validate(obj, tables=None):
    """The problems of a format object, an empty list when it can be used.
    `tables` are the known lookup tables, the supplied ones when left out."""
    out = []
    try:
        if not isinstance(obj, dict):
            return [Problem('json', 'a format file must be a JSON object')]
        if tables is None:
            tables = supplied_tables()
        size = len(json.dumps(obj))
        if size > MAX_FILE:
            return [Problem('size', 'the format is larger than {max} KB',
                            max=MAX_FILE // 1024)]
        _unknown_keys(obj, _TOP_KEYS, 'format', out)
        if obj.get('schema') != SCHEMA:
            out.append(Problem('schema', 'schema must be "{name}"',
                               name=SCHEMA))
        if not isinstance(obj.get('id'), str) or not ID_RE.match(obj['id']):
            out.append(Problem('id', 'id must have 1 to 40 characters: a-z, '
                               '0-9 and -'))
        elif obj['id'] in RESERVED_IDS:
            out.append(Problem('id_used', 'id "{name}" is used by a built-in '
                               'reader', name=obj['id']))
        name = obj.get('name')
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            out.append(Problem('name', 'name must have 1 to 60 '
                               'characters'))
        spec = obj.get('spec', '')
        if not isinstance(spec, str) or len(spec) > 300 or (
                spec and not re.match(r'https?://[^\s"<>]+\Z', spec)):
            out.append(Problem('spec', 'spec must be a web address'))
        kind = _check_match(obj, out)
        if obj.get('endian', 'big') not in ('big', 'little'):
            out.append('endian must be big or little')
        if obj.get('base', 'user') not in ('user', 'payload'):
            out.append('base must be user or payload')
        elif kind in ('uri', 'text') and 'fields' in obj:
            out.append('fields cannot be used with a %s record' % kind)
        bodies = [k for k in ('fields', 'json', 'query') if k in obj]
        if len(bodies) > 1:
            out.append(Problem('one_body', 'only one of fields, json or '
                               'query can be used'))
        elif not bodies:
            if kind not in ('uri', 'text'):
                out.append(Problem('no_body', 'fields, json or query is '
                                   'missing'))
            else:
                rx = check_regex(next(iter(obj['match']['ndef'].values())))[0]
                if rx is not None:
                    if not rx.groupindex:
                        out.append(Problem(
                            'groups', 'the regular expression needs named '
                            'groups, for example (?P<spool_id>\\d+)'))
                    else:
                        _check_names(dict(rx.groupindex), 'named groups',
                                     out)
        elif bodies[0] == 'fields':
            if _check_names(obj['fields'], 'fields', out):
                for fname, fspec in obj['fields'].items():
                    _check_field(fname, fspec, tables, out)
        elif bodies[0] == 'json':
            if kind is not None and kind != 'mime':
                out.append('json needs match.ndef.mime')
            if _check_names(obj['json'], 'json', out):
                for k, v in obj['json'].items():
                    if not (isinstance(v, list) and 1 <= len(v) <= 16
                            and all(isinstance(x, str) and 0 < len(x) <= 80
                                    for x in v)):
                        out.append('json.%s must be a list of names' % k)
        else:
            if kind is not None and kind != 'uri':
                out.append('query needs match.ndef.uri')
            if _check_names(obj['query'], 'query', out):
                for k, v in obj['query'].items():
                    if not isinstance(v, str) or not 0 < len(v) <= 80:
                        out.append('query.%s must be the name of a '
                                   'parameter' % k)
        if 'split' in obj:
            if 'fields' in obj:
                out.append('split cannot be used with fields')
            elif not isinstance(obj['split'], dict) or any(
                    k not in ('color', 'colors') or not isinstance(v, str)
                    or not 1 <= len(v) <= 4
                    for k, v in obj['split'].items()):
                out.append('split must be an object of color and a separator')
    except Exception as e:
        out.append('the format could not be checked (%s)' % type(e).__name__)
    return out[:20]


# Names the readers in the code report as tag_format. A format file with one
# of these ids would make the status ambiguous.
RESERVED_IDS = frozenset((
    'openspool', 'anycubic', 'bambu', 'snapmaker', 'prusament', 'creality',
    'ntag', 'mifare', 'unknown', 'none', 'disabled'))


# ---------------------------------------------------------------- load

class Registry:
    """The result of load(). `formats` lists every file, also the switched
    off and the broken ones, `active` the entries that decode, in order."""

    def __init__(self):
        self.formats = []
        self.active = []
        self.tables = {}
        self.errors = []

    def status(self):
        return {'count': len(self.active),
                'user': sum(1 for e in self.active if e['source'] == 'user'),
                'errors': len(self.errors)}

    def get(self, format_id):
        for entry in self.formats:
            if entry['id'] == format_id and not entry['hidden']:
                return entry
        return None

    def name_of(self, format_id):
        entry = self.get(format_id)
        return entry['name'] if entry else None


def supplied_dir(module_file=None):
    """The folder with the supplied formats, for every way this file gets
    installed, or None."""
    here = os.path.dirname(os.path.abspath(module_file or __file__))
    candidates = [
        os.environ.get('MULTIACE_TAG_FORMATS_DIR', '').strip(),
        os.path.join(here, 'ace_tag_formats_data'),     # klippy/extras
        os.path.join(os.path.dirname(here), 'tag_formats'),     # web/backend
    ]
    app = os.environ.get('MULTIACE_APP_DIR', '').strip()
    if app:
        candidates.append(os.path.join(app, 'tag_formats'))
    candidates.append(os.path.join(     # the source tree, managed package
        os.path.dirname(os.path.dirname(here)), 'tag_formats'))
    for path in candidates:
        if path and os.path.isdir(os.path.join(path, 'data')):
            return path
    return None


_supplied = {}


def supplied_tables(path=None):
    path = path or supplied_dir()
    if path is None:
        return {}
    if path not in _supplied:
        _supplied[path] = _read_tables(os.path.join(path, 'data'))
    return _supplied[path]


def _read_json(path, limit):
    # A pipe or a device in the folder must not block Klipper.
    if not os.path.isfile(path):
        raise ValueError('not a file')
    with open(path, 'rb') as fh:
        raw = fh.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('larger than %d KB' % (limit // 1024))
    return json.loads(raw.decode('utf-8-sig'))


def _read_tables(path):
    tables = {}
    try:
        names = sorted(os.listdir(path))[:32]
    except OSError:
        return tables
    for name in names:
        m = _TABLE_RE.match(name)
        if not m or not name.endswith('.json'):
            continue
        try:
            table = _read_json(os.path.join(path, name), MAX_TABLE_FILE)
            tables[m.group(1)] = {int(k): str(v) for k, v in table.items()}
        except Exception:
            continue
    return tables


def read_disabled(path):
    """The switched off ids of disabled.json in this folder."""
    try:
        ids = _read_json(os.path.join(path, DISABLED_FILE), MAX_FILE)
    except Exception:
        return []
    return [i for i in ids if isinstance(i, str)] \
        if isinstance(ids, list) else []


def _why(e):
    if isinstance(e, UnicodeDecodeError):
        return 'the file is not UTF-8 text'
    if isinstance(e, json.JSONDecodeError):
        return 'not valid JSON: %s, line %d' % (e.msg, e.lineno)
    if isinstance(e, OSError):
        return 'the file could not be read (%s)' % (e.strerror
                                                    or type(e).__name__)
    if isinstance(e, ValueError):
        return str(e)[:120]
    return 'the file could not be read (%s)' % type(e).__name__


def _compile(obj):
    ndef = obj['match'].get('ndef') or {}
    pattern = ndef.get('uri') or ndef.get('text')
    return check_regex(pattern)[0] if pattern else None


def _rank(entry):
    match = entry['format']['match']
    return (entry['id'] == GENERIC_ID, entry['source'] != 'user',
            'raw' not in match, entry['id'])


def load(dirs, disabled=None):
    """Reads the format folders. `dirs` is a list: the first folder holds the
    supplied formats, the others are user folders; an entry can also be a
    pair (folder, "builtin" or "user"). Without `disabled` the ids are read
    from disabled.json of the user folders. Never raises."""
    reg = Registry()
    pairs = []
    if isinstance(dirs, (str, os.PathLike)):
        dirs = [dirs]
    for i, item in enumerate(dirs or ()):
        path, source = item if isinstance(item, (tuple, list)) \
            else (item, 'user' if i else 'builtin')
        if path:
            pairs.append((os.fspath(path), source))
    for path, source in pairs:
        if source == 'builtin':
            reg.tables.update(supplied_tables(path))
    if disabled is None:
        disabled = [i for path, source in pairs if source == 'user'
                    for i in read_disabled(path)]
    disabled = set(x for x in disabled if isinstance(x, str))
    user_files = 0
    owner = {}
    for path, source in pairs:
        try:
            names = sorted(n for n in os.listdir(path)
                           if n.endswith('.json') and not n.startswith('.')
                           and n != DISABLED_FILE)
        except OSError:
            continue
        for name in names:
            entry = {'id': name[:-5], 'name': name[:-5], 'spec': '',
                     'source': source, 'enabled': False, 'file': name,
                     'replaces': False, 'problems': [], 'format': None,
                     'hidden': False, 'regex': None}
            if source == 'user':
                user_files += 1
                if user_files > MAX_USER_FILES:
                    reg.errors.append('more than %d own formats, the rest is '
                                      'not used' % MAX_USER_FILES)
                    break
            try:
                obj = _read_json(os.path.join(path, name), MAX_FILE)
                entry['problems'] = validate(obj, reg.tables)
                if isinstance(obj, dict):
                    for key, size in (('id', 40), ('name', 60),
                                      ('spec', 300)):
                        if isinstance(obj.get(key), str) and obj[key].strip():
                            entry[key] = obj[key][:size]
                    entry['format'] = obj
            except Exception as e:
                entry['problems'] = [_why(e)]
            if not entry['problems']:
                other = owner.get(entry['id'])
                if other is not None and other['source'] == source:
                    entry['problems'] = ['id "%s" is already used by %s'
                                         % (entry['id'], other['file'])]
                else:
                    if other is not None:
                        other['hidden'] = True
                        entry['replaces'] = True
                    owner[entry['id']] = entry
                    entry['enabled'] = entry['id'] not in disabled
                    entry['regex'] = _compile(entry['format'])
            if entry['problems']:
                reg.errors.append('%s: %s' % (name, entry['problems'][0]))
            reg.formats.append(entry)
    reg.active = sorted((e for e in reg.formats
                         if e['enabled'] and not e['hidden']), key=_rank)
    return reg


_current = None


def use(registry):
    """Makes this the registry of every tag reader in this process."""
    global _current
    _current = registry


def current():
    return _current


def single(obj, tables=None):
    """A registry with one format that is not saved anywhere."""
    reg = Registry()
    reg.tables = supplied_tables() if tables is None else tables
    problems = validate(obj, reg.tables)
    entry = {'id': '', 'name': '', 'spec': '', 'source': 'user',
             'enabled': not problems, 'file': '', 'replaces': False,
             'problems': problems, 'format': obj, 'hidden': False,
             'regex': None}
    if problems:
        reg.errors = list(problems)
    else:
        entry.update(id=obj['id'], name=obj['name'], regex=_compile(obj))
        reg.active = [entry]
    reg.formats = [entry]
    return reg


# ---------------------------------------------------------------- decode

def _number(data, at, kind, endian):
    size = _NUM_TYPES[kind]
    if at + size > len(data):
        return None
    return int.from_bytes(data[at:at + size], endian)


def _read_field(spec, data, endian, tables):
    if 'const' in spec:
        return spec['const']
    kind, at = spec['type'], spec['at']
    empty = spec.get('empty', [])
    empty = empty if isinstance(empty, list) else [empty]
    if kind in _NUM_TYPES:
        value = _number(data, at, kind, endian)
        if value is None or value in empty:
            return None
        if 'map' in spec:
            for k, v in spec['map'].items():
                if _map_key(k) == value:
                    return v
            return None
        if 'lookup' in spec:
            table = tables.get(_TABLE_RE.match(spec['lookup']).group(1), {})
            return table.get(value)
        if 'scale_by' in spec:
            by = spec['scale_by']
            unit = _number(data, by['at'], by['type'], endian)
            factor = next((v for k, v in by['map'].items()
                           if _map_key(k) == unit), None)
            if factor is None:
                return None
            value *= factor
        return value * spec.get('scale', 1)
    size = _COLOR_TYPES.get(kind) or spec['len']
    part = data[at:at + size]
    if len(part) < size and kind in _COLOR_TYPES:
        return None
    if kind in _COLOR_TYPES:
        if kind == 'abgr':
            part = part[::-1]
        value = part.hex().upper()
        # RGBA with everything 0 is "not set", black has an alpha of FF
        if size == 4 and not any(part):
            return None
        if value in empty:
            return None
        return value[:6]
    if kind == 'bcd_ascii':
        value = ''.join(chr(int('%02X' % b)) for b in part
                        if b and b >> 4 < 10 and b & 15 < 10)
    else:
        value = part.split(b'\0')[0].decode('utf-8', 'ignore')
    value = value.strip()
    return None if value in empty else value


def _clean_text(value, size):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    # Quotes, semicolons and the like end a G-code word or an HTML attribute.
    text = ''.join(c if c.isprintable() and c not in '"\\<>;`{}' else ' '
                   for c in str(value)[:4 * size])
    return ' '.join(text.split())[:size].strip() or None


def _clean_number(name, value):
    low, high, digits = _NUMBERS[name]
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        m = re.match(r'\s*(\d{1,9}(?:\.\d{1,9})?)', value)
        if not m:
            return None
        value = m.group(1)
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not low <= value <= high:
        return None
    value = round(value, digits)
    return int(value) if value == int(value) else value


def _clean_color(value):
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip('#').strip()
    if text[:2].lower() == '0x':
        text = text[2:]
    if len(text) not in (6, 8) or not _HEX_RE.match(text):
        return None
    if len(text) == 8 and text == '00000000':
        return None
    return text[:6].upper()


def tidy(raw):
    """Cleaned values of the contract from raw ones, None when nothing useful
    is left. Implausible numbers are dropped, never guessed."""
    out = {}
    for name, size in _TEXTS.items():
        value = _clean_text(raw.get(name), size)
        if value and value.lower() not in ('none', '-', 'n/a', 'null'):
            out[name] = value
    material = out.pop('material', None)
    if material:
        base, _, rest = material.partition(' ')
        # "PLA Silk" is PLA with the sub-type Silk
        if rest and re.match(r'[A-Z0-9+-]{2,12}\Z', base):
            material = base
            old = out.get('subtype', '')
            if rest.lower() not in old.lower():
                out['subtype'] = ' '.join((rest, old)).strip()[
                    :_TEXTS['subtype']]
        out['material'] = material.upper()
    colors = []
    for name in _COLORS:
        value = raw.get(name)
        for item in value if isinstance(value, (list, tuple)) else (value,):
            item = _clean_color(item)
            if item and item not in colors:
                colors.append(item)
    if colors:
        out['color'] = colors[0]
        out['colors'] = colors[:8]
    for name in _NUMBERS:
        value = _clean_number(name, raw.get(name))
        if value is not None:
            out[name] = value
    for name, ends in _SINGLE.items():
        if raw.get(name) is not None and not any(e in out for e in ends):
            value = _clean_number(ends[0], raw[name])
            if value is not None:
                out[ends[0]] = out[ends[1]] = value
    for low, high in _SINGLE.values():
        if low in out and high in out and out[low] > out[high]:
            del out[low], out[high]
    spool = raw.get('spool_id')
    if isinstance(spool, (str, int)) and not isinstance(spool, bool) \
            and re.match(r'\s*\d{1,9}\s*\Z', str(spool)) and int(spool) > 0:
        out['spool_id'] = int(spool)
    if not any(k in out for k in ('material', 'spool_id', 'color', 'brand')):
        return None
    return out


def _when(match, data, endian):
    for w in match.get('when', ()):
        value = _number(data, w['at'], w['type'], endian)
        if value is None or value < w.get('min', value) \
                or value > w.get('max', value):
            return False
    return True


def _json_get(obj, name):
    if name in obj:
        return obj[name]
    for part in name.split('.'):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


def _split(fmt, raw):
    for name, sep in (fmt.get('split') or {}).items():
        if isinstance(raw.get(name), str):
            raw[name] = raw[name].split(sep)[:8]
    return raw


def _from_fields(fmt, user, payload, tables):
    data = payload if payload is not None and fmt.get(
        'base', 'payload') == 'payload' else user
    endian = fmt.get('endian', 'big')
    return {name: _read_field(spec, data, endian, tables)
            for name, spec in fmt['fields'].items()}


def _raw_match(match, user):
    for item in match['raw']:
        if not any(user[item['at']:item['at'] + len(h) // 2]
                   == bytes.fromhex(h) for h in item['any']):
            return False
    return True


def _decode_ndef(entry, user, records, tables):
    fmt = entry['format']
    match = fmt['match']
    kind, value = next(iter(match['ndef'].items()))
    for record in records:
        if kind == 'mime':
            if record[0] != 2 or record[1].lower() != value.lower() \
                    or not _when(match, record[2], fmt.get('endian', 'big')):
                continue
            if 'fields' in fmt:
                return _from_fields(fmt, user, record[2], tables)
            try:
                obj = json.loads(record[2].decode('utf-8-sig').strip('\0 '))
            except Exception:       # also RecursionError
                continue
            if not isinstance(obj, dict) or any(
                    _json_get(obj, k) is None
                    for k in match.get('json_has', ())) or any(
                    str(_json_get(obj, k)).lower() != str(v).lower()
                    for k, v in match.get('json_is', {}).items()):
                continue
            raw = {}
            for name, aliases in fmt['json'].items():
                for alias in aliases:
                    got = _json_get(obj, alias)
                    if got not in (None, '', []):
                        raw[name] = got
                        break
            return _split(fmt, raw)
        text = _uri_of(record) if kind == 'uri' else _text_of(record)
        hit = _search(entry['regex'], text)
        if hit is None:
            continue
        if 'query' not in fmt:
            return _split(fmt, dict(hit.groupdict()))
        try:
            params = parse_qs(urlsplit(text).query, max_num_fields=64)
        except ValueError:
            continue
        return _split(fmt, {name: params[key][0]
                            for name, key in fmt['query'].items()
                            if key in params})
    return None


def _done(entry, raw):
    out = tidy(raw) if raw is not None else None
    if out is not None:
        out['format'] = entry['id']
        out['format_name'] = entry['name']
    return out


def decode(user_bytes, uid, registry, partial=False):
    """The filament data on an NTAG, or None. `user_bytes` is the memory from
    page 4 on, as far as it was read; `partial` = pages are missing behind
    it, then only complete NDEF records count. Never raises."""
    if registry is None or not user_bytes:
        return None
    user = bytes(user_bytes)[:MAX_DATA]
    records = None
    end = time.monotonic() + DECODE_BUDGET_S
    for entry in registry.active:
        fmt = entry['format']
        match = fmt['match']
        try:
            if 'raw' in match:
                if partial or not _raw_match(match, user) \
                        or not _when(match, user, fmt.get('endian', 'big')):
                    continue
                out = _done(entry, _from_fields(fmt, user, None,
                                                registry.tables))
            elif 'ndef' in match:
                if records is None:
                    records = ndef_records(user)
                if not records:
                    continue
                if entry['regex'] is not None and time.monotonic() > end:
                    continue
                out = _done(entry, _decode_ndef(entry, user, records,
                                                registry.tables))
            else:
                continue
        except Exception:
            continue
        if out is not None:
            return out
    return None


def mifare_plan(registry):
    """[(key as 6 bytes, block)] the active formats ask for, each once."""
    plan = []
    for entry in registry.active if registry is not None else ():
        spec = entry['format']['match'].get('mifare')
        if spec:
            item = (bytes.fromhex(spec['key']), spec['block'])
            if item not in plan:
                plan.append(item)
    return plan


def decode_mifare(blocks, uid, registry):
    """The filament data in MIFARE blocks {absolute number: 16 bytes}."""
    for entry in registry.active if registry is not None else ():
        fmt = entry['format']
        spec = fmt['match'].get('mifare')
        data = (blocks or {}).get(spec['block']) if spec else None
        if not data:
            continue
        try:
            if _when(fmt['match'], bytes(data), fmt.get('endian', 'big')):
                out = _done(entry, _from_fields(fmt, bytes(data), None,
                                                registry.tables))
                if out is not None:
                    return out
        except Exception:
            continue
    return None


def decode_capture(capture, registry):
    """Decodes one entry of multiace_tag_captures.json."""
    try:
        data = bytes.fromhex(capture['hex'])
        first = int(capture.get('first_page', 4))
        uid = capture.get('uid') or ''
        if capture.get('kind') == 'mifare':
            return decode_mifare({first + i // 16: data[i:i + 16]
                                  for i in range(0, len(data), 16)},
                                 uid, registry)
        return decode(data, uid, registry) if first == 4 else None
    except Exception:
        return None


def try_format(obj, data, uid=''):
    """Tests one format that is not saved: (decoded or None, problems).
    `data` is the memory from page 4 on, or the 16 bytes of the block when
    the format has match.mifare."""
    registry = single(obj)
    if registry.errors:
        return None, registry.errors
    mifare = obj['match'].get('mifare')
    if mifare:
        return decode_mifare({mifare['block']: bytes(data)[:16]}, uid,
                             registry), []
    return decode(data, uid, registry), []
