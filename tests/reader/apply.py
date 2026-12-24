#!/usr/bin/env python3
"""Apply the RFID patches to a multiACE v2.00 source tree.

  apply.py [--check | --revert] [--web] <multiace folder>

The folder is the one that holds klipper/ and web/ (rel/2.00/multiace).
--check   only test, write nothing (exit 1 when the source is not v2.00)
--revert  put the original v2.00 files back
--web     also patch web/frontend/app.js (0007); leave it out when the page
          is built elsewhere

Every file must match its v2.00 checksum before, and the tested checksum
after. If anything differs nothing at all is written."""
import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATCHES = os.path.join(HERE, '..', '..', 'patches')
SUMS = os.path.join(HERE, 'checksums.json')
WEB = '0007-'
HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


class PatchError(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def patch_names(web):
    return [n for n in sorted(os.listdir(PATCHES)) if n.endswith('.patch')
            and (web or not n.startswith(WEB))]


def parse(text):
    """[(path, [(old_start, [line, ...])])] of a unified diff."""
    files, lines, i = [], text.split('\n'), 0
    while i < len(lines):
        if lines[i].startswith('--- a/'):
            files.append((lines[i][6:], []))
            i += 2
            continue
        m = HUNK.match(lines[i])
        if not m:
            i += 1
            continue
        old, new = int(m[2] or 1), int(m[4] or 1)
        body = []
        i += 1
        while old or new:
            ln = lines[i]
            i += 1
            if ln[:1] == '\\':
                continue
            body.append(ln)
            old -= ln[:1] in (' ', '-')
            new -= ln[:1] in (' ', '+')
        files[-1][1].append((int(m[1]), body))
    return files


def apply_text(text, hunks, reverse, what):
    """No fuzz and no offset: a hunk fits exactly where it says, or fails."""
    lines, out, pos, shift = text.split('\n'), [], 0, 0
    for start, body in hunks:
        old = [b[1:] for b in body if b[:1] in ' -']
        new = [b[1:] for b in body if b[:1] in ' +']
        at = start - 1
        if reverse:
            at += shift
            shift += len(new) - len(old)
            old, new = new, old
        if lines[at:at + len(old)] != old:
            raise PatchError('%s: does not fit at line %d' % (what, at + 1))
        out += lines[pos:at] + new
        pos = at + len(old)
    return '\n'.join(out + lines[pos:])


def run(root, check=False, revert=False, web=False, out=print):
    with open(SUMS, encoding='utf-8') as f:
        sums = json.load(f)
    paths = [p for p in sums if web or not p.startswith('web/frontend/')]
    want_from, want_to = (('patched', 'v2.00') if revert
                          else ('v2.00', 'patched'))
    data, done, bad = {}, [], []
    for p in paths:
        try:
            with open(os.path.join(root, p), 'rb') as f:
                data[p] = f.read()
        except OSError as e:
            bad.append('%s: %s' % (p, e.strerror))
            continue
        h = sha(data[p])
        if h == sums[p][want_to]:
            done.append(p)
        elif h != sums[p][want_from]:
            bad.append('%s: not the %s file (sha256 %s...)'
                       % (p, want_from, h[:12]))
    if not bad and len(done) == len(paths):
        out('OK: already %s, nothing to do' % want_to)
        return 0
    if done:
        bad += ['%s: already %s, the others are not' % (p, want_to)
                for p in done]
    if bad:
        for b in bad:
            out('DIFFERS  ' + b)
        out('STOPPED: nothing was written.')
        return 1
    text = {p: d.decode('utf-8') for p, d in data.items()}
    names = patch_names(web)
    try:
        for name in reversed(names) if revert else names:
            with open(os.path.join(PATCHES, name), encoding='utf-8') as f:
                for p, hunks in parse(f.read()):
                    text[p] = apply_text(text[p], hunks, revert,
                                         '%s, %s' % (name, p))
            out('fits     ' + name)
        for p in paths:
            if sha(text[p].encode('utf-8')) != sums[p][want_to]:
                raise PatchError('%s: result is not the tested file' % p)
    except PatchError as e:
        out('FAILED   %s\nSTOPPED: nothing was written.' % e)
        return 1
    if check:
        out('OK: %d patches fit, %d files. Nothing written (--check).'
            % (len(names), len(paths)))
        return 0
    tmp = {p: os.path.join(root, p) + '.rfid-new' for p in paths}
    for p in paths:
        with open(tmp[p], 'wb') as f:
            f.write(text[p].encode('utf-8'))
        os.chmod(tmp[p], os.stat(os.path.join(root, p)).st_mode & 0o777)
    for p in paths:
        os.replace(tmp[p], os.path.join(root, p))
        out('written  ' + p)
    out('OK: %d files are now %s' % (len(paths), want_to))
    return 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('root')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--revert', action='store_true')
    ap.add_argument('--web', action='store_true')
    a = ap.parse_args()
    sys.exit(run(a.root, a.check, a.revert, a.web))
