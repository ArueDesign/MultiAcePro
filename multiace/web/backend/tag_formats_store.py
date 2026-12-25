"""Tag format files for the page: list, save, switch, delete, test.

The decoder is not here. It is klipper/extras/ace_tag_formats.py, the same
file Klipper uses, loaded by path; it also finds the shipped formats and says
which file counts when two have the same id. Without it nothing can be listed,
saved or tested (DecoderMissing, the page gets a 503).

Shipped formats are read only. The user's own are JSON files in
<config>/extended/multiace/tag_formats, switched off ids are in disabled.json
there. An id becomes a file name only when it matches ID_RE; everything else
is looked up in the list of files that exist.
"""
import json
import os
import re
import sys
import threading
import types
from pathlib import Path

ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
MAX_FILE = 32 * 1024
MAX_USER_FILES = 64
MAX_TAG_BYTES = 1024            # NTAG216 has 888 bytes of user memory
MAX_CAPTURE_FILE = 256 * 1024
DISABLED = "disabled.json"


class DecoderMissing(Exception):
    pass


class Refused(Exception):
    """The request cannot be carried out; `problems` is for the user."""

    def __init__(self, problems, status=400):
        self.problems, self.status = list(problems), status
        super().__init__("; ".join(self.problems))

    def detail(self) -> dict:
        return {"problems": self.problems,
                "problem_codes": codes_of(self.problems)}


class Coded(str):
    """A problem in English with its code, as Problem of the decoder."""

    def __new__(cls, code, text, **values):
        self = super().__new__(cls, text.format(**values))
        self.code = code
        self.values = {k: str(v) for k, v in values.items()}
        return self


def codes_of(problems) -> list:
    """For each problem {"code", "values"}, or None when it has only its
    English text. The page translates the ones it knows."""
    return [{"code": p.code, "values": p.values}
            if isinstance(getattr(p, "code", None), str) else None
            for p in problems]


def give_to_klipper(path, mode=0o644) -> None:
    """Readable by all and owned like its folder: this service can run as
    root with a strict umask, Klipper never does."""
    try:
        os.chmod(path, mode)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            up = os.stat(os.path.dirname(os.path.abspath(path)))
            os.chown(path, up.st_uid, up.st_gid)
    except OSError:
        pass


class Store:
    def __init__(self, decoder_paths, user_dir, capture_file):
        self.decoder_paths = [Path(p) for p in decoder_paths if p]
        self.user_dir = Path(user_dir)
        self.capture_file = Path(capture_file)
        self._lock = threading.RLock()
        self._decoder = (None, None)

    # -- decoder ------------------------------------------------------------

    def decoder(self):
        path = next((p for p in self.decoder_paths if p.is_file()), None)
        if path is None:
            raise DecoderMissing("The tag decoder (ace_tag_formats.py) is "
                                 "not installed. Run the installer again.")
        key = (str(path), path.stat().st_mtime_ns)
        if self._decoder[0] != key:
            # Not through the import system: that would leave a __pycache__
            # of this user in Klipper's folder.
            mod = types.ModuleType("multiace_tag_decoder")
            mod.__file__ = str(path)
            sys.modules[mod.__name__] = mod
            try:
                exec(compile(path.read_text(encoding="utf-8"), str(path),
                             "exec"), mod.__dict__)
                for name in ("validate", "load", "decode", "single",
                             "decode_capture", "decode_mifare", "mifare_plan",
                             "read_disabled", "supplied_dir"):
                    if not callable(getattr(mod, name, None)):
                        raise ValueError("%s() is missing" % name)
            except Exception as e:
                raise DecoderMissing("The tag decoder does not load: %s" % e)
            self._decoder = (key, mod)
        return self._decoder[1]

    def _registry(self):
        """All formats as Klipper sees them."""
        dec = self.decoder()
        return dec.load([(dec.supplied_dir(), "builtin"),
                         (str(self.user_dir), "user")])

    # -- list ---------------------------------------------------------------

    def _entries(self) -> list:
        return [e for e in self._registry().formats if not e["hidden"]]

    def list(self) -> list:
        with self._lock:
            return [dict({k: e[k] for k in ("id", "name", "spec", "source",
                                            "enabled", "file", "replaces",
                                            "problems")},
                         problem_codes=codes_of(e["problems"]))
                    for e in self._entries()]

    def _entry(self, fid):
        """The user's file with this id, else the shipped one."""
        rows = [e for e in self._entries() if e["id"] == fid]
        if not rows:
            raise Refused(["There is no tag format with this id."], 404)
        return max(rows, key=lambda e: e["source"] == "user")

    def get(self, fid):
        obj = self._entry(fid)["format"]
        if not isinstance(obj, dict):
            raise Refused(["This file is damaged and cannot be shown."], 422)
        return obj

    # -- change -------------------------------------------------------------

    def _write(self, name, data) -> None:
        if not self.user_dir.is_dir():
            self.user_dir.mkdir(parents=True, exist_ok=True)
            give_to_klipper(self.user_dir, 0o755)
        tmp = self.user_dir / ("." + name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        give_to_klipper(tmp)
        os.replace(tmp, self.user_dir / name)

    def check(self, obj) -> list:
        """Everything that is wrong with a format, in words for the user."""
        problems = list(self.decoder().validate(obj))
        if not problems:
            size = len(json.dumps(obj, indent=2, ensure_ascii=False)
                       .encode("utf-8", "replace")) + 1
            if size > MAX_FILE:
                problems.append(Coded("size", "the format is larger than "
                                      "{max} KB", max=MAX_FILE // 1024))
            if not ID_RE.fullmatch(obj["id"]):
                problems.append(Coded("id", "id must have 1 to 40 characters: "
                                      "a-z, 0-9 and -"))
        return problems

    def save(self, obj, replace=True) -> str:
        """Store a format of the user. `replace` False refuses (409) an id
        another format of the user has."""
        with self._lock:
            problems = self.check(obj)
            if problems:
                raise Refused(problems)
            fid = obj["id"]
            mine = [e for e in self._entries() if e["source"] == "user"]
            # The user's file with this id, under whatever name it has
            same = [e["file"] for e in mine if e["id"] == fid]
            if same and not replace:
                raise Refused([Coded("exists", "You already have a format "
                                     "with the id {id}.", id=fid)], 409)
            if not same and len(mine) >= MAX_USER_FILES:
                raise Refused([Coded(
                    "too_many", "There are already {max} formats of your own. "
                    "Delete one first.", max=MAX_USER_FILES)])
            name = fid + ".json"
            if name not in same and (self.user_dir / name).exists():
                raise Refused(["The file %s holds a format with another id. "
                               "Delete that one first." % name])
            self._write(name, obj)
            for other in same:
                if other != name:
                    (self.user_dir / other).unlink(missing_ok=True)
            return fid

    def _disabled(self) -> list:
        return self.decoder().read_disabled(str(self.user_dir))

    def switch(self, fid, enabled: bool) -> None:
        with self._lock:
            self._entry(fid)
            ids = [i for i in self._disabled() if i != fid]
            self._write(DISABLED, ids if enabled else ids + [fid])

    def delete(self, fid) -> None:
        with self._lock:
            row = self._entry(fid)
            if row["source"] != "user":
                raise Refused(["This format is part of MultiAce Pro. Switch "
                               "it off instead."])
            # `file` is a name from the listing of this folder
            (self.user_dir / row["file"]).unlink(missing_ok=True)
            ids = self._disabled()
            if fid in ids and all(e["id"] != fid for e in self._entries()):
                self._write(DISABLED, [i for i in ids if i != fid])

    # -- test ---------------------------------------------------------------

    def captures(self) -> dict:
        """{"ace:slot": {...}} of the last read tags, {} without the file."""
        try:
            if self.capture_file.stat().st_size > MAX_CAPTURE_FILE:
                return {}
            data = json.loads(self.capture_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items()
                if re.fullmatch(r"\d{1,2}:\d{1,2}", k) and isinstance(v, dict)
                and isinstance(v.get("hex"), str)}

    def capture_order(self) -> list:
        """The slots with saved tag data, the one somebody most likely
        wants to work on first: a tag no format reads, then the newest."""
        def rank(item):
            key, cap = item
            ts = cap.get("ts")
            return (cap.get("format") not in (None, "", "unknown", "none",
                                              "ntag", "mifare"),
                    -(ts if isinstance(ts, (int, float)) else 0),
                    [int(x) for x in key.split(":")])
        return [k for k, _ in sorted(self.captures().items(), key=rank)]

    @staticmethod
    def tag_bytes(text) -> tuple:
        """(user memory, uid) from hex text. A dump of a whole NTAG (from
        page 0) is recognised by the two check bytes of its UID."""
        raw = re.sub(r"0x|[\s,;:\-]", "", str(text or ""), flags=re.I)
        if not raw or len(raw) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", raw):
            raise Refused(["The tag data is not hexadecimal text with two "
                           "characters per byte."])
        if len(raw) > 2 * MAX_TAG_BYTES:
            raise Refused(["The tag data is longer than a tag."])
        b = bytes.fromhex(raw)
        if len(b) > 16 and b[0] and b[3] == 0x88 ^ b[0] ^ b[1] ^ b[2] \
                and b[8] == b[4] ^ b[5] ^ b[6] ^ b[7]:
            return b[16:], (b[:3] + b[4:8]).hex().upper()
        return b, ""

    def test(self, fmt=None, hex_text=None, capture=None) -> dict:
        out = {"matched": False, "format": "", "format_name": "",
               "fields": {}, "problems": [], "problem_codes": []}
        dec = self.decoder()
        if fmt is not None:
            out["problems"] = self.check(fmt)
            if out["problems"]:
                out["problem_codes"] = codes_of(out["problems"])
                return out
        registry = self._registry() if fmt is None else dec.single(fmt)
        if hex_text is None:
            cap = self.captures().get(str(capture or ""))
            if cap is None:
                raise Refused(["There is no saved tag data for this slot. "
                               "Read the tag first."], 404)
            hit = dec.decode_capture(cap, registry)
        else:
            data, uid = self.tag_bytes(hex_text)
            hit = dec.decode(data, uid, registry)
            if hit is None and len(data) == 16:
                # One MIFARE block: tried as the block each format asks for
                hit = dec.decode_mifare(
                    {block: data for _, block in dec.mifare_plan(registry)},
                    uid, registry)
        if isinstance(hit, dict):
            out.update(matched=True, format=hit.get("format", ""),
                       format_name=hit.get("format_name", ""),
                       fields={k: v for k, v in hit.items()
                               if k not in ("format", "format_name")})
        return out
