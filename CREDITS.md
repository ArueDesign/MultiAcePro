# Credits

MultiAce Pro is built on the work of many people. Thank you.

If you want to support the person who wrote most of this program, support decay71: <https://ko-fi.com/K3K610R4F9>

## The base

- **[decay71](https://github.com/decay71)** wrote [multiACE](https://github.com/decay71/multiACE) (GPL-3.0). MultiAce Pro started from its version 2.00 and contains the changes of 2.01.1. The drivers, the swap logic, the calibration, the preflight, the updater, the web backend and nearly all functions of the page are the work of decay71 and the contributors below.
- **[BlackFrogKok](https://github.com/BlackFrogKok)** wrote [SnapAce](https://github.com/BlackFrogKok/SnapAce) (GPL-3.0), the first integration of the ACE Pro with the Snapmaker U1. multiACE started from it.
- **[paxx12](https://github.com/paxx12)** and contributors make the [Snapmaker U1 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware) (GPL-3.0). Our tests ran on it, and its guides explain SSH, updates and recovery on the U1.

## ACE firmware and protocol

- **[hakimio](https://github.com/hakimio)** worked out the protocol of the ACE 2 Pro and wrote the [firmware updater](https://gist.github.com/hakimio/39c71fa7174e699c6470b7c79323b189) that multiACE uses with permission. The [firmware analysis](https://gist.github.com/hakimio/4916ff69add458fdc51aeea76f21efb9) by hakimio is the base of the ACE2-Open research.
- **[Simon-CR](https://github.com/Simon-CR)** did the [ACE 2 Pro firmware research](https://github.com/Simon-CR/ace2-pro-firmware-research) (MIT) and wrote ACE2-Open. Without it, an ACE 2 Pro could not read Bambu Lab tags. The two sample tags in our tests come from this published data.
- **[tobecwb](https://github.com/tobecwb)** wrote [ace2k](https://github.com/tobecwb/ace2k) (GPL-3.0), another firmware for the ACE 2 Pro. The ace2k flasher is included with permission.
- **[Jupsi](https://github.com/Jupsi)** wrote [OpenCubic](https://github.com/Jupsi/OpenCubic), the community firmware that lets the first ACE Pro read the tags of other brands.
- **[Godless50](https://github.com/Godless50)** extended it with [direct access to the tag reader](https://github.com/Godless50/ACE-PRO-v1.-NFC-UID) (GPL-3.0). Our page installs this version. multiACE's updater for that unit follows these findings.
- **[Kobra-S1/ACEPRO](https://github.com/Kobra-S1/ACEPRO)** (GPL-3.0) is a Klipper driver for the ACE, made for the Anycubic Kobra S1. The ACE2-Open research ran alongside it.
- **[utkabobr/DuckACE](https://github.com/utkabobr/DuckACE)** (GPL-3.0) and **[ACE Research](https://github.com/printers-for-people/ACEResearch)** by Printers for People documented the protocol of the first ACE Pro.

## Tags

- **[Bambu-Research-Group/RFID-Tag-Guide](https://github.com/Bambu-Research-Group/RFID-Tag-Guide)** explains how Bambu Lab tags are built and read. Our Bambu Lab reader follows this guide.
- **[DnG-Crafts/ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID)** decoded the layout of the Anycubic tags.
- **[OpenSpool](https://github.com/spuder/OpenSpool)** is the open tag format that we read and write. Project page: <https://openspool.io>
- **[TigerTag](https://github.com/TigerTag-Project/TigerTag-RFID-Guide)** publishes its format and its lists of materials and brands (CC0-1.0). Parts of these lists are included.
- **[OpenTag3D](https://opentag3d.info)** publishes an open format for filament tags. We read the versions 0, 1 and 2.
- **[SpoolEase](https://github.com/yanshay/SpoolEase)** and **[nfc2klipper](https://github.com/bofh69/nfc2klipper)** documented how they write their tags.
- **[cjtallman/canvas-rfid-tool](https://github.com/cjtallman/canvas-rfid-tool)** documented the Elegoo tags, and **[DnG-Crafts/QIDI-RFID](https://github.com/DnG-Crafts/QIDI-RFID)** and the [QIDI wiki](https://wiki.qidi3d.com/en/QIDIBOX/RFID) the tags of the QIDI Box.
- **[OpenRFID](https://github.com/suchmememanyskill/OpenRFID)** by suchmememanyskill (GPL-3.0) collects the content of real tags. Our tests use its samples.

## Contributors to multiACE

- **[stefanodangelo](https://github.com/stefanodangelo)**: the Print Hub with control page, history, favorites and queue, the wiki and the test tools
- **[docx-tech](https://github.com/docx-tech)**: background swaps and long test prints
- **[physicsG](https://github.com/physicsG)**: the Bowden calibration
- **[Tareku99](https://github.com/Tareku99)**: the firmware card per unit, macro groups, USB adapters and the package for the Extended Firmware
- **[amgresset](https://github.com/amgresset)**: the ACE 2 Pro daisy chain
- **[rishatgaliulin-stack](https://github.com/rishatgaliulin-stack)**: tests of the daisy chain with four units
- **cuschie.c**: a [filament cutter for the U1](https://forum.snapmaker.com/t/u1-filament-cutter-toolhead-integrated-mechanical-filament-cutter-for-mmus/44592)
- **[jiyang1018](https://github.com/jiyang1018)**: [FOrcaSlicer](https://github.com/jiyang1018/FOrcaSlicer) (AGPL-3.0), an OrcaSlicer version for the U1 that works with multiACE
- **[pechex](https://github.com/pechex)**: the format for pressure advance values per spool
- **[atikturk](https://github.com/atikturk)**: the Turkish translation
- **[hfoi589](https://github.com/hfoi589)**: a check of the real slot state for the feed assist, and the first preflight in the browser
- **Popstar** (forum.snapmaker.com): the default temperature for PLA swaps

## Touchscreen

- **[HelixScreen](https://github.com/prestonbrown/helixscreen)** (GPL-3.0) by [prestonbrown](https://github.com/prestonbrown) and contributors is the program under our touchscreen pages. We added the pages Home and Filament and the way back to Snapmaker's own pages.
- **paxx12's Extended Firmware** (named above) makes it possible to choose another program for the screen.

## Software

- **[Klipper](https://github.com/Klipper3d/klipper)** (GPL-3.0), the printer firmware that the U1 uses and that multiACE extends
- **[Moonraker](https://github.com/Arksine/moonraker)** (GPL-3.0), the service between Klipper and the page
- **[Spoolman](https://github.com/Donkie/Spoolman)** (MIT) by Donkie, the spool manager that MultiAce Pro can work with, not included
- **[SpoolmanDB](https://github.com/Donkie/SpoolmanDB)** (MIT) by Donkie and contributors, the filament library in the page, included
- **[Vue](https://github.com/vuejs/core)** (MIT), included in the page
- **[Archivo](https://github.com/Omnibus-Type/Archivo)** (OFL-1.1) by The Archivo Project Authors, the typeface of the page, included
- **[Pyodide](https://github.com/pyodide/pyodide)** (MPL-2.0), loaded by the browser for the print preflight, not included
- **[FastAPI](https://github.com/fastapi/fastapi)**, **[Uvicorn](https://github.com/encode/uvicorn)**, **[HTTPX](https://github.com/encode/httpx)**, **[Pydantic](https://github.com/pydantic/pydantic)**, **[websockets](https://github.com/python-websockets/websockets)**, **[python-multipart](https://github.com/Kludex/python-multipart)** and **[pySerial](https://github.com/pyserial/pyserial)**, installed from PyPI for the page's server, not included

## MultiAce Pro

**Mehran HPR** ([ARUÉ Design](https://aruedesign.ca)) made the changes in this fork: the Bambu Lab reading on insert, the tag formats, the set-up of new spools, the page design, the installer, the one-step ACE firmware update, the tangle detection and the touchscreen pages.

Did we forget you, or is something here wrong? Please open an [issue](https://github.com/ArueDesign/MultiAcePro/issues).

## Companies

Snapmaker, Anycubic, Bambu Lab, Creality and the filament brands in the menu are named only to say what this software works with. This is an independent project. None of them supports or endorses it.
