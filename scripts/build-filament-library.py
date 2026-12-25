#!/usr/bin/env python3
"""Build multiace/web/backend/filament_library.txt.gz from SpoolmanDB.

SpoolmanDB (https://github.com/Donkie/SpoolmanDB) is MIT licensed, Copyright
(c) 2024 Donkie. The licence text is stored in the first line of the result.

    scripts/build-filament-library.py                      download and build
    scripts/build-filament-library.py --input FILE         use a saved copy
    scripts/build-filament-library.py --date 2026-12-24    retrieval date

Only 1.75 mm filament is kept. Nothing is made up: a value SpoolmanDB does not
have stays empty. The temperatures are its range, or the single value twice.

File format (gzip, UTF-8 lines), read by filament_library.py:
  line 1   JSON: schema, source, licence, retrieval date, checksum, count,
           density (typical value per material, median of the database)
  others   search words, a tab, a JSON array with the values of FIELDS
"""
import argparse
import colorsys
import datetime
import gzip
import hashlib
import json
import os
import re
import statistics
import sys
import unicodedata
import urllib.request

URL = "https://donkie.github.io/SpoolmanDB/filaments.json"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "multiace", "web", "backend")
OUT = os.path.join(BACKEND, "filament_library.txt.gz")
FIELDS = ["id", "brand", "material", "subtype", "name", "colors", "min_temp",
          "max_temp", "bed_min_temp", "bed_max_temp", "density",
          "diameter_mm", "weight_g", "spool_g", "direction"]

LICENSE = """MIT License

Copyright (c) 2024 Donkie

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""

# SpoolmanDB writes some families as a material of their own. The printer and
# the menus of the page know the base material, the rest is the sub-type.
ALIAS = {"PC+ABS": ("PC-ABS", ""), "PC+PBT": ("PC-PBT", ""),
         "PCPBT": ("PC-PBT", ""), "PCPBT-CF": ("PC-PBT-CF", ""),
         "PC+FR": ("PC", "FR"), "HTPLA+": ("PLA", "HTPLA+"),
         "EASYASA": ("ASA", "EasyASA"), "ASA-X": ("ASA", "ASA-X"),
         "PLA+WOOD": ("PLA", "Wood"), "ABS+MATTE": ("ABS", "Matte ABS+"),
         "ABS+GLOSS": ("ABS", "Gloss ABS+"), "ABS+GF20": ("ABS-GF", "GF20"),
         "HTPET+": ("PET", "HTPET+")}
# Sub-type words looked for in the name, in this order; the brand's own words
# from filament_extra.json come before them.
WORDS = ["Glow in the Dark", "SnapSpeed", "Silk+", "Silk", "Matte", "Satin",
         "Starlight", "Marble", "Galaxy", "Wood", "Glow", "Sparkle", "Glitter",
         "Metallic", "Metal", "Translucent", "Transparent", "High Speed",
         "Rapid", "HF", "Tough", "Support", "Basic"]
WORD_NAME = {"glow in the dark": "Glow", "transparent": "Translucent",
             "metallic": "Metal", "glitter": "Sparkle"}
SYNONYMS = {"grey": "gray", "gray": "grey", "cf": "carbon fiber fibre",
            "gf": "glass fiber fibre", "translucent": "transparent clear",
            "transparent": "translucent clear", "+": "plus"}


MARKS = re.compile("[\u2122\u00ae\u00a9]")


def fold(text):
    text = unicodedata.normalize("NFKD", MARKS.sub("", str(text))).casefold()
    return "".join(c for c in text if not unicodedata.combining(c))


def num(v):
    if v is None or isinstance(v, bool):
        return None
    v = round(float(v), 3)
    return int(v) if v == int(v) else v


def material_of(raw):
    """SpoolmanDB material -> (material, sub-type part)."""
    m = raw.strip().upper()
    if m in ALIAS:
        return ALIAS[m]
    hit = re.fullmatch(r"(TPU|PEBA|TPE)-(\d+[AD])", m)
    if hit:
        return hit.groups()
    hit = re.fullmatch(r"(.+-(CF|GF))(\d+)", m)
    if hit:
        return hit.group(1), hit.group(2) + hit.group(3)
    hit = re.fullmatch(r"([A-Z0-9]+)\+", m)
    if hit:
        return hit.group(1), m
    return m, ""


def phrase(words, text):
    for w in words:
        if w and re.search(r"(?<![\w+])%s(?![\w+])" % re.escape(w), text, re.I):
            return w
    return ""


def subtype_of(row, part, own_words):
    name = MARKS.sub("", row["name"])
    own = phrase(sorted(own_words, key=len, reverse=True), name)
    more = "%s %s" % (own, phrase(WORDS, name))
    if own and more in own_words:
        own = more              # "Panchroma Dual Silk" -> Panchroma Silk
    if own and (not part or part.lower() in own.lower()):
        return own
    word = own or phrase(WORDS, name)
    word = WORD_NAME.get(word.lower(), word)
    if not word:
        word = ("Glow" if row.get("glow") else
                (row.get("pattern") or "").title() or
                ("Matte" if row.get("finish") == "matte" else "") or
                ("Translucent" if row.get("translucent") else ""))
    if not part or part.lower() == word.lower():
        return word
    if not word or word.lower() in part.lower():
        return part
    if part.endswith("+"):
        return "%s %s" % (word, part)
    return "%s %s" % (part, word)


def temps(row, key):
    rng = row.get(key + "_range")
    if isinstance(rng, list) and len(rng) == 2 and None not in rng:
        lo, hi = sorted((num(rng[0]), num(rng[1])))
        return lo, hi
    one = num(row.get(key))
    return one, one


def color_word(hexa):
    """A plain colour name for the search, so 'red' also finds 'Crimson'."""
    r, g, b = (int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    h *= 360
    if v < 0.16:
        return "black"
    if s < 0.12:
        return "white" if v > 0.9 else "gray grey"
    if 15 <= h < 45 and v < 0.65:
        return "brown"
    if 20 <= h < 60 and s < 0.35 and v > 0.7:
        return "beige"
    for limit, word in ((15, "red"), (40, "orange"), (68, "yellow"),
                        (165, "green"), (195, "cyan"), (255, "blue"),
                        (290, "purple"), (345, "pink"), (361, "red")):
        if h < limit:
            return word if word != "red" or s > 0.45 else "pink"


def search_words(row, raw_material):
    out = []
    for text in (row["brand"], row["material"], raw_material, row["subtype"],
                 row["name"]):
        text = fold(text)
        for w in text.split() + re.split(r"[^\w+]+", text):
            for x in (w, *SYNONYMS.get(w, "").split()):
                if x and x not in out:
                    out.append(x)
        if "+" in text and "plus" not in out:
            out.append("plus")
    for c in row["colors"]:
        # Marked, so that a word of the name counts more than this guess.
        out += ["~" + w for w in color_word(c).split() if "~" + w not in out]
        out.append("#" + c.lower())
    return " " + " ".join(out) + " "


def build(raw, date):
    data = json.loads(raw)
    with open(os.path.join(BACKEND, "filament_extra.json"),
              encoding="utf-8") as f:
        menu = json.load(f)["brands"]
    spelling = {b.casefold(): b for b in menu}
    rows, density = [], {}
    for src in data:
        if num(src.get("diameter")) != 1.75:
            continue
        brand = " ".join(src["manufacturer"].split())
        brand = spelling.get(brand.casefold(), brand)
        material, part = material_of(src["material"])
        colors = [c.lstrip("#").upper()[:6] for c in
                  (src.get("color_hexes") or [src.get("color_hex") or ""])]
        colors = [c for c in colors if re.fullmatch(r"[0-9A-F]{6}", c)]
        lo, hi = temps(src, "extruder_temp")
        blo, bhi = temps(src, "bed_temp")
        row = {"id": src["id"], "brand": brand, "material": material,
               "subtype": subtype_of(src, part,
                                     menu.get(brand, {}).get(material, [])),
               "name": " ".join(src["name"].split()), "colors": colors,
               "min_temp": lo, "max_temp": hi, "bed_min_temp": blo,
               "bed_max_temp": bhi, "density": num(src.get("density")),
               "diameter_mm": 1.75, "weight_g": num(src.get("weight")),
               "spool_g": num(src.get("spool_weight")),
               "direction": src.get("multi_color_direction") or ""}
        if row["density"]:
            density.setdefault(material, []).append(row["density"])
        rows.append((row, search_words(row, src["material"])))
    rows.sort(key=lambda r: (fold(r[0]["brand"]), r[0]["material"],
                             fold(r[0]["name"]),
                             abs((r[0]["weight_g"] or 0) - 1000), r[0]["id"]))
    head = {"schema": 1, "source": "SpoolmanDB", "url": URL,
            "project": "https://github.com/Donkie/SpoolmanDB",
            "license": "MIT", "license_text": LICENSE, "retrieved": date,
            "sha256": hashlib.sha256(raw).hexdigest(), "count": len(rows),
            "fields": FIELDS,
            "density": {m: num(statistics.median(v))
                        for m, v in sorted(density.items())}}

    def dump(v):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    lines = [dump(head)] + ["%s\t%s" % (words, dump([r[f] for f in FIELDS]))
                            for r, words in rows]
    return ("\n".join(lines) + "\n").encode("utf-8"), head


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", help="a saved filaments.json")
    ap.add_argument("--output", default=OUT)
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    a = ap.parse_args()
    if a.input:
        with open(a.input, "rb") as f:
            raw = f.read()
    else:
        with urllib.request.urlopen(URL, timeout=60) as r:
            raw = r.read()
    text, head = build(raw, a.date)
    with open(a.output, "wb") as f:
        # mtime 0 and no name: the same input gives the same file
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0,
                           compresslevel=9) as z:
            z.write(text)
    print("%d filaments, %d bytes, %d bytes packed: %s" % (
        head["count"], len(text), os.path.getsize(a.output), a.output))


if __name__ == "__main__":
    sys.exit(main())
