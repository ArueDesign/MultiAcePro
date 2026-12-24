# Tag reading patches

These nine patches contain the changes to the tag reading, as differences to the unchanged multiACE 2.00. They are **already part of** the source in `multiace/`. If you install MultiAce Pro, you do not need them.

They are here so that the changes can be reviewed one by one, and so that the original project can use them. Licence: GPL-3.0, like multiACE.

| Patch | What it changes |
|---|---|
| `0001-bambu-host-read` | Reads Bambu Lab tags through the reader of the ACE 2 Pro. The key is derived from the card number, following the [RFID-Tag-Guide](https://github.com/Bambu-Research-Group/RFID-Tag-Guide). Only the parts with material, type, colour, weight and temperatures are read. |
| `0002-ignore-firmware-bambu-data` | Uses only the card number from the unit's own reading of a Bambu Lab tag, not its other data. |
| `0003-openspool-subtype-brand` | Reads and writes the sub-type and the brand of OpenSpool tags. |
| `0004-new-card-drops-old-label` | Removes the label of a slot when a spool with another tag is inserted. |
| `0005-bambu-names` | Turns the material names on Bambu Lab tags into names that multiACE knows, on ace2k units too. |
| `0006-full-spool-weight` | Treats the weight on the tag as the weight of a full spool, not as what is left. |
| `0007-web-write-openspool-subtype` | The page also writes the sub-type. Changes only `web/frontend/app.js`. |
| `0008-loaded-lane-lock` | Never turns a slot that is loaded into a toolhead to look for a tag, and does not stop the feed assist of a running print when such a slot reports a new spool by mistake. The stop is left out only while the unit reports feed assist for that slot; otherwise it is sent as in v2.00. |
| `0009-bambu-tag-at-antenna` | Reads a tag that already sits at the antenna when the spool is inserted, and keeps it apart from the neighbour's tag. |

## Apply them to multiACE 2.00

You need Python 3 and the source of multiACE v2.00. The folder at the end is the one that contains `klipper/` and `web/`. Run this from the root of this repository:

```sh
python3 tests/reader/apply.py --check --web /path/to/multiACE/multiace
python3 tests/reader/apply.py --web /path/to/multiACE/multiace
```

`--check` writes nothing. Leave out `--web` if you do not want patch 0007. `--revert` puts the original files back.

The script compares checksums before and after. If a file is not exactly the one from v2.00, it stops and writes nothing. The patches do not fit other versions of multiACE without changes.

## Tests

```sh
for t in tests/reader/test_*.py; do python3 "$t"; done
```

The tests run on a computer with a simulated reader. They need the packages in `multiace/web/backend/requirements.txt`. The sample tags are from the published data of [Simon-CR](https://github.com/Simon-CR/ace2-pro-firmware-research).

**Tested on a real ACE 2 Pro** with ACE2-Open 1.1.60O: genuine Bambu Lab spools. PLA Basic and PLA Matte were read when inserted; PLA Glow was also read completely, but not in a recorded insert test. **Tested only in simulation:** OpenSpool and Anycubic tags, writing, and units on ace2k.
