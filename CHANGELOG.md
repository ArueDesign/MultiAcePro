# Changelog

Version numbers follow multiACE: MultiAce Pro 2.00.x is based on multiACE 2.00. For the history before that, see the [multiACE releases](https://github.com/decay71/multiACE/releases).

## 2.00.1

First release of MultiAce Pro, based on multiACE 2.00 by decay71.

### Added

- Bambu Lab tags are read when a spool is inserted: material, type, colour, brand and temperatures. This needs an ACE 2 Pro with ACE2-Open 1.1.60O.
- OpenSpool tags carry the sub-type and the brand, when reading and when writing.
- One-line installer with checks, checksum, backup, and the options `--check`, `--version`, `--ace-firmware`, `--original` and `--uninstall`.
- ACE firmware update for one to four ACE 2 Pro units, one after another, in the page and on the command line, with the way back to Anycubic's version 1.1.31.
- New page design with a live picture of the printer and one to four units, for computers and phones.
- More filament brands in the slot menu: Bambu Lab, Overture, Polymaker, SUNLU, eSUN, Aliz, FDplast, NIT and Valment. Names only, without temperatures.
- A support link in the page. Nothing is sent before you click it.

### Changed

- A new spool with another tag no longer keeps the label of the old one.
- A slot that is loaded into a toolhead is never turned to look for a tag. If such a slot reports a new spool by mistake while a print runs, the feed assist of the print is not stopped, as long as the unit itself reports feed assist for that slot. In every other case the stop is sent as in multiACE 2.00, also for a new spool that is inserted while the end of the old one is still on its way to the toolhead. Tested in simulation only.
- The weight on a tag is taken as the weight of a full spool, not as the remaining weight.
- Updates come from the MultiAce Pro releases. A value for `update_repo` in `ace.cfg` still has priority.
- An update is refused while the firmware of an ACE unit is being written, and no ACE firmware update can start while the page installs an update.
- While ACE firmware is written, the page's server also refuses G-code that restarts Klipper, starts or resumes a print, or takes the unit back.
- If the printer does not answer when a unit is released for a firmware update, the unit is given back and the page is not locked. If the printer refuses the release, the page shows its reason.
- The page's server refuses changes that another website sends through your browser.

### Known limits

- Stock U1 firmware 2.2.0 and later is not supported.
- Tested on real hardware with one printer and one ACE 2 Pro. The [README](README.md#what-was-tested) lists what was only simulated.
- Units on an ACE 2 daisy chain cannot be updated.
- Slots 1 and 2 share an antenna, and so do slots 3 and 4. A tag may stay unread while the neighbour slot is loaded into a toolhead.
- Some error messages of the server are in English only.
