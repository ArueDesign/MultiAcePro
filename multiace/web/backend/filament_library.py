"""Search in the filament library shipped with the page.

The data comes from SpoolmanDB (MIT, Copyright (c) 2024 Donkie,
https://github.com/Donkie/SpoolmanDB). scripts/build-filament-library.py
builds the file and describes its format. Everything is read when the first
search arrives and kept as one block of text (about 1.6 MB); only the rows of
an answer become Python objects.

The values are for display and for the spool record. Nothing here is ever sent
to a heater.
"""
import gzip
import heapq
import json
import re
import threading
import unicodedata
from pathlib import Path

FILE = Path(__file__).resolve().parent / "filament_library.txt.gz"
MAX_QUERY = 100
MAX_TERMS = 8
MAX_ROWS = 100
_lock = threading.Lock()
_cache: dict = {}


def _load() -> dict:
    """{head, text, start}; raises OSError/ValueError when the file is
    missing or damaged."""
    with _lock:
        if not _cache:
            with gzip.open(FILE, "rb") as f:
                text = f.read()
            head, _, _ = text.partition(b"\n")
            info = json.loads(head)
            if info.get("schema") != 1:
                raise ValueError("unknown filament library format")
            _cache.update(head=info, text=text, start=len(head) + 1)
        return _cache


def _terms(query: str) -> list[bytes]:
    text = unicodedata.normalize("NFKD", query[:MAX_QUERY]).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    out: list[bytes] = []
    for term in text.split():
        term = term.strip(",;\"'()")
        if re.fullmatch(r"#?[0-9a-f]{6}", term) and re.search(r"\d", term):
            term = "#" + term.lstrip("#")
        if term and term.encode() not in out:
            out.append(term.encode())
    return out[:MAX_TERMS]


def _row(line: bytes, fields: list) -> dict:
    row = dict(zip(fields, json.loads(line[line.index(b"\t") + 1:])))
    row["color"] = (row["colors"] or [""])[0]
    return row


def _public(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "direction"}


def search(query: str = "", limit: int = 30) -> dict:
    """Rows in which every word of the query occurs in the brand, material,
    sub-type, name or colour. Rows with the words as whole words come first,
    a colour that was only derived from the colour code comes later."""
    lib = _load()
    text, fields = lib["text"], lib["head"]["fields"]
    limit = max(1, min(int(limit), MAX_ROWS))
    terms = sorted(_terms(query or ""), key=len, reverse=True)
    if not terms:
        end, out = lib["start"], []
        while len(out) < limit and end < len(text):
            pos, end = end, text.index(b"\n", end) + 1
            out.append(_public(_row(text[pos:end], fields)))
        return {"total": lib["head"]["count"], "rows": out}
    first, rest = terms[0], terms[1:]
    whole = [b" " + t + b" " for t in terms]
    hits = []
    pos = lib["start"]
    while True:
        at = text.find(first, pos)
        if at < 0:
            break
        begin = text.rfind(b"\n", 0, at) + 1
        tab = text.index(b"\t", begin)
        pos = text.index(b"\n", max(at, tab)) + 1
        if at > tab:
            continue            # found in the data behind the search words
        words = text[begin:tab]
        if all(t in words for t in rest):
            hits.append((sum(w not in words for w in whole), begin, pos))
    return {"total": len(hits),
            "rows": [_public(_row(text[b:e], fields))
                     for _, b, e in heapq.nsmallest(limit, hits)]}


def get(library_id: str) -> dict | None:
    """The row with this id, with the extra field `direction`."""
    if not library_id or len(library_id) > 200 or "\n" in library_id:
        return None
    lib = _load()
    text = lib["text"]
    key = b"\t[" + json.dumps(library_id, ensure_ascii=False).encode() + b","
    at = text.find(key, lib["start"])
    if at < 0:
        return None
    return _row(text[at:text.index(b"\n", at + 1)], lib["head"]["fields"])


# Heavy fillers: the base material says nothing about these.
_METAL = re.compile(r"TUNGSTEN|WOLFRAM|COPPER|BRONZE|BRASS|STEEL|IRON|METAL|"
                    r"ALUMIN|TITAN|MAGNET")


def density_of(material: str) -> float | None:
    """The usual density of a material in g/cm3 (median of the database). A
    variant without its own value has the one of its family: "PLA+" and
    "PLA-AERO" of PLA, "PA6-GF30" of PA6-GF, "PAHT" and "Nylon" of PA."""
    known = _load()["head"]["density"]
    name = str(material or "").strip().upper()
    if name in known or not name or _METAL.search(name):
        return known.get(name)
    parts = [p for p in re.split(r"[^A-Z0-9]+", name) if p]
    fibre = next((p[:2] for p in parts[1:]
                  if re.fullmatch(r"(?:CF|GF)\d*", p)), "")
    for part in parts:
        bases = [part, re.sub(r"\d+[A-Z]?$", "", part)]
        if part.startswith("R"):            # recycled
            bases.append(part[1:])
        if re.match(r"PAHT|NYLON|PA\d", part):
            bases.append("PA")
        for tail in ("-" + fibre, "") if fibre else ("",):
            for base in bases:
                if base + tail in known:
                    return known[base + tail]
    return None
