# Changelog

MultiAce Pro has its own version numbers, starting with 1.1. The releases before it were numbered 2.10.0 to 2.12.0, close to the numbers of multiACE. Those are older than 1.1. Each entry names the version of multiACE that it is based on. For the history of multiACE, see its [releases](https://github.com/decay71/multiACE/releases).

## 1.2

Based on multiACE 2.01.1 by decay71.

- **Beta, not tested: tag reading for the first ACE Pro.** The page and the command line tool can install the community firmware CV1.3.871 (OpenCubic by Jupsi with additions by Godless50). The unit then reads Bambu Lab, TigerTag and OpenSpool tags by itself. It is never installed unasked. We have no first ACE Pro, so we tested it in simulation only. If you try it, please [tell us how it went](https://github.com/ArueDesign/MultiAcePro/issues/new?template=hardware_report.yml). See [ACE Pro (first generation)](docs/ACE-FIRMWARE.md#ace-pro-first-generation).
- The dry run on the card of a single ACE Pro now says why a file cannot be used.

## 1.1

Based on multiACE 2.01.1 by decay71.

- **New version number.** This release comes after 2.12.0. If 2.12.0 is installed, run the install line again: the update button of 2.12.0 reads 1.1 as an older version and says that it is up to date. From 1.1 on the button works as usual.
- The icon with the four bars is back in the browser tab and on the home screen of a phone.

## 2.12.0

Based on multiACE 2.01.1 by decay71.

- **Our own pages on the printer's touchscreen.** Home and Filament show the printer with the ACE units and their spools. All other pages stay Snapmaker's own. The installer offers them, and `--no-screen` goes back to Snapmaker's screen.
- **One line installs everything.** The install line asks once, then installs the program, the page, the touchscreen pages and the ACE firmware, and restarts the printer once. `c` lets you choose the parts, `--all` asks nothing.
- One package: the program, the page and the touchscreen pages are in one release file, `multiace-pro-v2.12.0.tar.gz`.
- **The page has its own address: `http://PRINTER-IP/multiacepro/`.** The old one, `/multiace/`, leads there. Slicers and other programs that use `/multiace/api` go on working.
- New options of the installer: `--all`, `--screen` and `--no-screen`.
- There is a [Facebook group](https://www.facebook.com/groups/multiacepro) and a [Telegram group](https://t.me/multiacepro) for discussion. The links are also in the **About** part of the page.
- New icon in the browser tab and on the home screen of a phone.
- The guides named the wrong U1 firmware as the one we tested. It is 2.0.0-paxx12-24, not 2.1.2-paxx12-25.

## 2.11.0

This version was not published on its own.

Based on multiACE 2.01.1 by decay71.

- **Tangle detection for the ACE 2 and ACE 2 Pro.** When a spool is stuck, the unit goes on pulling and reports no error, so the print went on without filament. MultiAce Pro now reads how long the unit has pulled without filament coming, together with the filament that the toolhead should have used, and pauses the print. The message names the slot. Free the spool, then press **Resume**.
- The same check pauses when the toolhead prints but takes no filament, for example with a clogged nozzle. This part needs about 150 to 300 mm of filament without a tool change, so it helps less in multi-colour prints.
- On by default. Switch it off on the Settings page, then you only get a message. `tangle_time` in `ace.cfg` sets how long the unit may pull (6 seconds).
- Not covered: tool visits that use less than about 15 mm of filament, and the last filament in the tube after a spool has ended. The runout sensor takes care of the second.
- Tested with the original program code of ACE2-Open 1.1.60O in a simulator. Not yet tested with a real stuck spool.

## 2.10.0

First release of MultiAce Pro, based on multiACE 2.01.1 by decay71.

### Tags

- Bambu Lab tags are read when a spool is inserted: material, type, colour, brand, temperatures and weight. This needs an ACE 2 Pro with ACE2-Open 1.1.60O.
- More tags are read: TigerTag, Elegoo, OpenTag3D, SpoolEase, QIDI Box, nfc2klipper, links to Spoolman and simple JSON tags.
- Tag formats are small JSON files. You can add your own in the page, test them with the last tag that was read, switch each one off, and share them. See [Add your own tag format](docs/ADD-A-TAG.md).
- OpenSpool tags also carry the sub-type, when reading and when writing.
- The data of a tag that nobody knows can be downloaded, without its unique number, to help with a new format.
- After an own format was saved, the tag that is already in a slot is read with it, unless a print is running or paused. A slot that already has a spool keeps it.

### Spools

- The page shows a notice when it finds a new tag. You set up the spool there or assign the tag to a spool that you have.
- Library with more than 8,000 filaments from SpoolmanDB to fill the form. It is on the printer and needs no internet.
- A spool can have several tags. The two tags of a Bambu Lab spool count as one spool.
- Tags can be added, moved and removed in the spool list. Spools can be edited, with temperatures, density and diameter.
- Spoolman: the tags of Spoolman 0.27 and later are used, and a new spool can be created there after you confirm it. A tag that belongs to another spool there, also an archived one, is moved only after you confirm it. The Spools page lists tags that are on a different spool in Spoolman.

### Page, installer and firmware

- New page design with a live picture of the printer and one to four units, for computers and phones.
- In the picture, the filament moves through the tube to the toolhead while it loads and back while it unloads. The printer does not report the exact position, so the way there is an estimate.
- One-line installer with checks, checksum, backup, and the options `--check`, `--version`, `--ace-firmware`, `--original` and `--uninstall`.
- ACE firmware update for one to four ACE 2 Pro units, one after another, in the page and on the command line, with the way back to Anycubic's version 1.1.31.
- More filament brands in the slot menu: Bambu Lab, Overture, Polymaker, SUNLU, eSUN, Aliz, FDplast, NIT and Valment.
- A support link in the page. Nothing is sent before you click it.

### Changed behaviour

- A new spool with another tag no longer keeps the label of the old one.
- A slot that is loaded into a toolhead is never turned to look for a tag. If such a slot reports a new spool by mistake while a print runs, the feed assist of the print is not stopped, as long as the unit itself reports feed assist for that slot. In every other case the stop is sent as in multiACE, also for a new spool that is inserted while the end of the old one is still on its way to the toolhead. Tested in simulation only.
- The slot window starts empty for an unknown spool. Before, it suggested white PLA.
- The weight on a tag is taken as the weight of a full spool, not as the remaining weight.
- Uninstalling keeps the spool list and your own tag formats.
- Updates come from the MultiAce Pro releases. A value for `update_repo` in `ace.cfg` still has priority.
- An update is refused while the firmware of an ACE unit is being written, and no ACE firmware update can start while the page installs an update.
- While ACE firmware is written, the page's server also refuses G-code that restarts Klipper, starts or resumes a print, or takes the unit back.
- If the printer does not answer when a unit is released for a firmware update, the unit is given back and the page is not locked. If the printer refuses the release, the page shows its reason.
- The page's server refuses changes that another website sends through your browser.
- A `%` in a tag or spool name can no longer stop Klipper when the value is saved. A macro that saves a value with `%` gets an error message instead of a stopped printer.

### Known limits

- Support for U1 firmware 2.2.0 comes from multiACE 2.01.1, which is marked as a pre-release. We have not tested it. Firmware 2.3 and later is not supported.
- Tested on real hardware with one printer and one ACE 2 Pro. The [README](README.md#what-was-missing-and-what-we-added) says for every feature how it was tested.
- Units on an ACE 2 daisy chain cannot be updated.
- Slots 1 and 2 share an antenna, and so do slots 3 and 4. A tag may stay unread while the neighbour slot is loaded into a toolhead.
- Tags of the type ISO 15693, such as Prusament and OpenPrintTag, cannot be read by the antenna of the ACE. Creality tags are linked by their number; a material that the unit may report was not tested.
- A spool in the page's own list stores one colour. Spoolman stores all of them.
- Some error messages of the server are in English only. The Turkish and Chinese texts were not checked by a native speaker.
