# MultiAce Pro

MultiAce Pro connects one to four Anycubic ACE filament units to the Snapmaker U1, for up to 16 spools. It is a free fork of [multiACE](https://github.com/decay71/multiACE) by decay71 (version 2.00) with Bambu Lab tag reading, a new web page, a one-line installer and a firmware updater for the ACE 2 Pro.

Install it in a root SSH session on the printer:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh
```

The same line installs, updates and repairs. New to SSH? Follow the [step-by-step guide](docs/INSTALL.md) for Windows, Mac and Linux.

![The MultiAce Pro page with one ACE unit, example data](docs/img/dashboard.webp)

[Buy me a spool](https://aruedesign.ca/donate/?for=multiace-pro) if it helps your printing. The software is free; support is recommended, never required. You can also [support decay71, the author of multiACE](https://ko-fi.com/K3K610R4F9), whose work this is built on.

## Contents

- [Before you install](#before-you-install)
- [What it adds to multiACE](#what-it-adds-to-multiace)
- [Supported hardware and firmware](#supported-hardware-and-firmware)
- [What was tested](#what-was-tested)
- [What the installer does](#what-the-installer-does)
- [Update](#update)
- [ACE firmware](#ace-firmware)
- [Go back or uninstall](#go-back-or-uninstall)
- [Help](#help)
- [Safety](#safety)
- [Credits and licence](#credits-and-licence)

## Before you install

- The printer must run U1 firmware **1.4 up to, but not including, 2.2**. Stock firmware 2.2.0 is **not** supported by this version. See [U1 firmware](docs/U1-FIRMWARE.md).
- **Root Access** must be on, and the printer needs internet access.
- Unload all toolheads on the printer's screen.
- An ACE unit does not use a normal USB cable. See [Connect the ACE units](docs/INSTALL.md#7-connect-the-ace-units).

## What it adds to multiACE

Everything multiACE 2.00 does is still there: loading and unloading, filament swaps during a print, runout refill, drying, calibration, the print preflight, Spoolman and more. On top of that:

- **Bambu Lab tags.** A genuine Bambu Lab spool is read when you insert it: material, type, colour, brand and temperatures. This needs an ACE 2 Pro with the ACE2-Open firmware.
- **Safer tag reading.** A slot that is loaded into a toolhead is never turned to look for a tag. A new spool with another tag does not keep the label of the old one. OpenSpool tags also carry the sub-type and the brand.
- **More filament brands** in the slot menu, such as Bambu Lab, Overture, Polymaker, SUNLU and eSUN.
- **A new web page** with a live picture of the printer and one to four units, for computers and phones, in English, German and Turkish, and partly in Chinese (the rest is shown in English).
- **A one-line installer** that checks the printer first, verifies the download and makes a backup.
- **An ACE firmware updater** that updates several ACE 2 Pro units, one after another.

![The page with four ACE units (simulated)](docs/img/four-units.webp)

Both pictures show a simulated printer with example data. Internal names, file paths and macros are the same as in multiACE, so existing settings and macros keep working.

## Supported hardware and firmware

| Part | Supported |
|---|---|
| Printer | Snapmaker U1 only |
| U1 firmware | Stock 1.4 to 2.1, or a [paxx12 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware) based on one of these. Support comes from multiACE 2.00; we tested only 2.1.2-paxx12-25. |
| Number of units | 1 to 4, mixed types possible |

| Unit | Works with multiACE | Reads tags | ACE firmware updater |
|---|---|---|---|
| Anycubic ACE 2 Pro, stock firmware 1.1.31 | yes | Anycubic | yes, to ACE2-Open |
| Anycubic ACE 2 Pro, ACE2-Open 1.1.60O | yes | Anycubic, Bambu Lab, OpenSpool | yes, back to stock |
| Anycubic ACE 2 Pro, ace2k firmware | yes, driver is off by default | see [ace2k](https://github.com/tobecwb/ace2k) | no, install stock 1.1.31 first |
| Anycubic ACE Pro (first generation) | yes | Anycubic; others only with [community firmware](multiace/docs/GEN1_TAG_TUNNEL.md) | no |
| Creality CFS Nano | yes, driver is off by default | no | no |

Unit support comes from multiACE 2.00. MultiAce Pro itself was tried on one ACE 2 Pro only, as the next section explains.

## What was tested

**On real hardware:** one Snapmaker U1 with paxx12 Extended Firmware 2.1.2-paxx12-25 and one ACE 2 Pro.

- Installing ACE2-Open 1.1.60O on the unit. This was done with an earlier script that uses the same files and the same flasher, not with the new one-step update.
- Reading genuine Bambu Lab spools when they are inserted. Two timed inserts took 26 and 32 seconds.
- Loading filament.

**Only in simulation or automated tests:**

- Two, three and four units.
- The one-line installer `install.sh`, and the one-step ACE firmware update in the page and on the command line.
- OpenSpool and Anycubic tags, and writing tags.
- The way back to the stock ACE firmware.

**Not tested by this project:** the stock U1 firmware and other Extended Firmware versions (support comes from multiACE 2.00), ACE Pro (first generation), CFS Nano, ace2k and the ACE 2 daisy chain.

If you use one of these, please [report how it went](https://github.com/ArueDesign/MultiAcePro/issues).

## What the installer does

1. Checks that it runs as root on a Snapmaker U1, that the firmware is supported, that there is enough free space (80 MB) and that the printer is idle.
2. Downloads the latest release from GitHub and compares its SHA-256 checksum.
3. Saves a backup of the current program and settings on the printer, and prints where it is.
4. Installs the program and the page, and restarts Klipper. If the installation fails, the previous files are put back.
5. Waits until Klipper and the page answer, then prints the address of the page.
6. Restarts the printer after a first installation.

It stops without changing anything while a print is running or paused, or when the state of the printer is unknown.

Options go after `sh -s --`, for example:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --check
```

| Option | What it does |
|---|---|
| `--check` | Shows what is installed and what would happen. Changes nothing. |
| `--version TAG` | Installs this release instead of the latest, for example `--version v2.00.1`. |
| `--yes` | Answers yes to every question. Needed when there is no terminal to answer on. |
| `--no-reboot` | Does not restart the printer at the end. |
| `--ace-firmware` | Afterwards, updates the firmware of the ACE 2 Pro units. |
| `--original` | Goes back to the original multiACE by decay71 and keeps the settings. |
| `--uninstall` | Removes multiACE and restores the printer's own files. |
| `--help` | Shows this list. |

Is multiACE already part of your firmware image? Then the installer stops, because two installers for the same files would break both. See [multiACE belongs to the firmware](docs/TROUBLESHOOTING.md#multiace-belongs-to-the-paxx-extended-firmware).

## Update

Either run the install line again, or open the page and go to **Settings**, **MultiAce Pro updates**. Press **Check for updates**, then **Install update**.

The install line is the more careful way: it makes a full backup and checks the U1 firmware version. The button in the page does neither. It only keeps a copy of `ace.cfg`.

Your values, spool list and slot labels are kept. Sections that you added to `ace.cfg` yourself are not carried over. The installer names them, and they stay in the backup.

Read [U1 firmware](docs/U1-FIRMWARE.md) before you update the firmware of the printer itself.

## ACE firmware

An ACE 2 Pro with Anycubic's own firmware reads Anycubic tags only. For Bambu Lab and OpenSpool tags it needs ACE2-Open 1.1.60O, community firmware by Simon-CR.

In the page: **Devices** (on a phone: **Config**, then **Devices**), **ACE 2 Pro firmware**, **Update ACE firmware**.

On the command line:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --ace-firmware
```

Units are updated one after another. If one fails, the others are left alone. Read [ACE firmware](docs/ACE-FIRMWARE.md) first; it also explains the way back.

## Go back or uninstall

**Back to the original multiACE by decay71**, with your settings:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --original
```

**Remove everything** and restore the printer's own files:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --uninstall
```

Unload the toolheads first. `--uninstall` also removes your settings and spool list; a backup stays on the printer. Neither command changes the firmware inside the ACE units.

The file `/oem/.debug` stays on the printer after `--uninstall`. It makes the printer keep changed system files after a restart, and other changes to your printer may need it. If nothing else needs it, remove it in a root SSH session. The printer then restarts:

```sh
rm /oem/.debug && reboot
```

**Undo the last run:** the installer prints a line such as this one. Use the file name that it printed.

```sh
tar -xzf /userdata/multiace-backups/multiace-20260101-120000.tar.gz -C / && reboot
```

Only do this while the printer still runs the firmware that it had when the backup was made.

## Help

| Guide | Content |
|---|---|
| [Installation](docs/INSTALL.md) | Step by step, cables and tubes for 1 to 4 units, slicer, tags |
| [ACE firmware](docs/ACE-FIRMWARE.md) | Update, way back, what to do when it fails |
| [U1 firmware](docs/U1-FIRMWARE.md) | Which versions work, how to update the printer |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Problems by symptom, log files |
| [multiACE wiki](https://github.com/decay71/multiACE/wiki) | Everything about daily use, by the original project |

Please report problems with MultiAce Pro [here](https://github.com/ArueDesign/MultiAcePro/issues), not to decay71, who does not support this version.

## Safety

- This software replaces system files of the printer and can write firmware to the ACE units. You use it at your own risk and without any warranty. It may affect the warranty of your devices. In rare cases an ACE unit can stay unusable for good after a firmware update.
- Never cut the power of the printer or of an ACE unit during an installation or a firmware update, and leave the USB cables plugged in.
- Never update during a print.
- Root Access gives full control over the printer. Use it only in a network that you trust, and never open the printer to the internet.

## Privacy

MultiAce Pro sends no usage data. It contacts GitHub when you install, look for updates or prepare the ACE firmware, and PyPI when the page is installed. When you open a file in the print preflight, your browser may load the Python runtime Pyodide from cdn.jsdelivr.net; the file itself stays between your browser and the printer. The support links open only when you click them.

## Credits and licence

MultiAce Pro is multiACE by **decay71** with changes. Many other people did the research and wrote the code that make this possible. They are all named in [CREDITS.md](CREDITS.md).

Licence: [GPL-3.0](LICENSE). Notices for the included parts are in [NOTICE.md](NOTICE.md), changes in [CHANGELOG.md](CHANGELOG.md).

Independent project. Not affiliated with or endorsed by Snapmaker, Anycubic, Bambu Lab, Creality or any other company named here.
