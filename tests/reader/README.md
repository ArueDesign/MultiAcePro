# Tag reader tests

Run a file directly, for example `python3 tests/reader/test_formats.py`. The
code under test is `multiace/`; a few tests compare with the unmodified
multiACE v2.00, the first commit of this repository, and are skipped when the
history is not there.

Real tag contents used here:

| File | Source | Licence |
|---|---|---|
| `tag_dumps.json` | dumps in `test/tags/` of [suchmememanyskill/OpenRFID](https://github.com/suchmememanyskill/OpenRFID), commit 302f63e, as hex: the user memory from page 4 on, trailing zeros removed, and block 4 of the QIDI card | GPL-3.0 |
| `bambu_tag_dump.json`, `anycubic_ntag_dump.json` | [Simon-CR/ace2-pro-firmware-research](https://github.com/Simon-CR/ace2-pro-firmware-research) | MIT |
