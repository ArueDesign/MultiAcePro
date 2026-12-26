# Add your own tag format

Most people do not need this page. To use a tag that MultiAce Pro does not know, insert the spool and press **Set up spool** when the page finds the new tag. The tag is then linked to that spool.

A tag format is useful when a brand writes the material, the colour and other data on its tags. With a format, every spool of this brand fills itself in, also a spool that you have never used before.

![How a tag becomes a spool](img/tags.webp)

## What you need

- An ACE 2 Pro with the [ACE2-Open firmware](ACE-FIRMWARE.md). The ace2k firmware uses the same formats; there it was tested in simulation only. An ACE Pro of the first generation [reads tags by itself](ACE-FIRMWARE.md#ace-pro-first-generation) and knows only the formats in its firmware. The **Read tag** button uses the formats of MultiAce Pro there too; we tested that in simulation only. It takes from about one to several minutes (calculated, not measured).
- A spool with a tag of the type NTAG213, 215 or 216. QIDI tags (MIFARE Classic with the public default key) work as well.
- What is printed on the spool, to compare: material, colour, temperatures, weight

Not possible: Prusament and other OpenPrintTag (ISO 15693, the antenna cannot reach them), and tags that need a secret key, such as Creality. You can link such a tag to a spool if its number can be read.

## 1. Read the tag

1. Insert the spool and wait until the unit is still, or press **Read tag** in the slot window.
2. Open **Spools** and go to **Tag formats**. At the bottom, choose the slot under **Tag of a brand that is not supported**.
3. Press **Download tag data** to get the raw data as a file. The unique number of the tag is left out unless you tick **Include the card number**.

## 2. Describe the format

A format is a JSON file with three parts: who it is, how to recognise a tag of this kind, and where the values are. It contains no program code.

This is the complete format for the tags of an invented brand:

```json
{
  "schema": "tagformat/1",
  "id": "example-brand",
  "name": "Example Brand",
  "match": { "raw": [ { "at": 0, "any": ["45584D50"] } ] },
  "base": "user",
  "endian": "big",
  "fields": {
    "brand": { "const": "Example Brand" },
    "material": { "at": 4, "len": 8, "type": "text" },
    "color": { "at": 12, "type": "rgb" },
    "min_temp": { "at": 16, "type": "u16" },
    "max_temp": { "at": 18, "type": "u16" },
    "weight_g": { "at": 20, "type": "u16" }
  }
}
```

It says: a tag belongs to this brand when its memory starts with the bytes `45 58 4D 50`. The material is text of 8 bytes from position 4, the colour is three bytes from position 12, and so on. Position 0 is the first byte that a user can write, which is page 4 of the tag.

### Recognise the tag

Choose one of these. Be as strict as you can, so that no other tag matches.

| `match` | The tag matches when |
|---|---|
| `{"raw": [{"at": 0, "any": ["45584D50"]}]}` | these bytes are at this position; with several entries, all of them must fit |
| `{"ndef": {"mime": "application/example"}}` | it has an NDEF record of this type |
| `{"ndef": {"uri": "(?i)^https?://example\\.com/s/(?P<spool_id>\\d+)$"}}` | it has a link that fits this pattern; named groups become values |
| `{"ndef": {"text": "^SPOOL:(?P<spool_id>\\d+)"}}` | it has a text that fits this pattern |
| `{"mifare": {"key": "FFFFFFFFFFFF", "block": 4}, "when": [{"at": 0, "type": "u8", "min": 1, "max": 50}]}` | it is a MIFARE Classic tag that opens with this public key, and the values in this block fit; positions count from the start of the block |

For JSON data inside a record, use `json` instead of `fields` and name the keys: `"json": {"material": ["type", "material"], "color": ["color_hex"]}`. For values in a link, use `query`: `"query": {"material": "M", "brand": "B"}`.

### Find the values

| Setting | Meaning |
|---|---|
| `at`, `len` | position and length in bytes |
| `type` | `u8`, `u16`, `u24`, `u32` for numbers, `text` for text, `rgb`, `rgba`, `abgr` for colours |
| `scale` | multiplies the number, for example `0.01` for 175 to 1.75 |
| `empty` | the value that means "not set" |
| `map` | translates a number, for example `{"1": "PLA", "2": "PETG"}` |
| `const` | a fixed value, such as the brand |

Values that are understood: `material`, `subtype`, `brand`, `color`, `color2` to `color4`, `color_name`, `min_temp`, `max_temp`, `bed_min_temp`, `bed_max_temp`, `dry_temp`, `dry_hours`, `diameter_mm`, `density`, `weight_g`, `spool_id` (the number of a spool in Spoolman). Use `temp` and `bed_temp` when the tag has one temperature instead of a range. A value outside the plausible range is left out, for example a nozzle temperature of 20 °C.

The [included formats](../multiace/tag_formats) are good examples. They use a few more settings that are not listed here, such as `lookup` and `split`. In the page, press **View** beside one of them and then **Use as template** to start with a copy.

## 3. Test and save

1. In **Tag formats**, press **Add format** and paste your text or choose the file.
2. Under **Test**, choose **Last tag in MMU 1, slot 2** (or your slot) and press **Run test**. The page shows every value that it found. Compare them with the label on the spool.
3. Press **Save format**. Every later tag of this kind is read with your format. The tag that is in the slot now is read with it at once if no print is running or paused; otherwise, insert the spool again after the print. A slot that already has a spool keeps it.

![A tag format under test: the values that were found on the tag](img/format-test.webp)

A format with a mistake is never saved. The page says what is wrong and where. If a file on the printer is damaged later, it is skipped and listed with its error; everything else keeps working.

## Good to know

- Your formats are in `/home/lava/printer_data/config/extended/multiace/tag_formats/`. Updates keep them, and the installer's backup contains them.
- A format with the same `id` as an included one replaces it. Every format can be switched off.
- If you already have a format with the same `id`, the page asks before it replaces it.
- A file can have up to 32 KB, and up to 64 own formats are used. A search pattern that could keep the printer busy for too long is refused.
- Temperatures and weights are shown and stored. They never change how the printer heats.
- Reading is all that a format can do. Writing is possible for OpenSpool and Anycubic, see [Write a sticker](INSTALL.md#write-a-sticker).

## Share it

Send your file with the [tag format form](https://github.com/ArueDesign/MultiAcePro/issues/new?template=tag_format.yml). Include tag data without the unique number and what is printed on the spool. We add it to the next release for everyone, with your name in the credits if you like.
