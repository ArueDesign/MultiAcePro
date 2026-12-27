# MultiAce Pro

[![Join the Facebook group](https://img.shields.io/badge/Facebook-Join_the_group-1877F2?style=for-the-badge&logo=facebook&logoColor=white)](https://www.facebook.com/groups/multiacepro)
[![Join the Telegram group](https://img.shields.io/badge/Telegram-Join_the_group-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/multiacepro)
[![Donate](https://img.shields.io/badge/Donate-Support_the_project-E39A12?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://aruedesign.ca/donate/?for=multiace-pro)

**Your Anycubic ACE 2 Pro reads the RFID tag straight from the spool, on the Snapmaker U1.** Put a spool in, wait about half a minute, and the slot shows its material, type, colour and brand. No scanning with a phone, no account, no typing.

It reads Bambu Lab, Anycubic, OpenSpool, TigerTag, Elegoo, OpenTag3D, SpoolEase and QIDI tags, and you can [add your own format](docs/ADD-A-TAG.md). [How each one was tested](#supported-filament-tags).

MultiAce Pro runs one to four ACE units with up to 16 spools and has a live page for computer and phone. It is free.

**Built by Mehran HPR** ([ARUÉ Design](https://aruedesign.ca)) as an independent project, based on [multiACE](https://github.com/decay71/multiACE) by decay71.

[![Release](https://img.shields.io/github/v/release/ArueDesign/MultiAcePro?label=release&color=e39a12)](https://github.com/ArueDesign/MultiAcePro/releases)
[![Tests](https://github.com/ArueDesign/MultiAcePro/actions/workflows/tests.yml/badge.svg)](https://github.com/ArueDesign/MultiAcePro/actions/workflows/tests.yml)
[![Based on multiACE 2.01.1](https://img.shields.io/badge/based_on-multiACE_2.01.1-3c3e3f)](https://github.com/decay71/multiACE)
[![Licence GPL-3.0](https://img.shields.io/badge/licence-GPL--3.0-3c3e3f)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/dashboard-dark.webp">
  <img src="docs/img/dashboard.webp" alt="The dashboard: a live picture of the printer with one ACE unit, four coloured spools and the four toolheads">
</picture>

<sub>All pictures of the page on this site show a simulated printer with example data.</sub>

**[Install](#install)** | **[What we added](#what-was-missing-and-what-we-added)** | **[Supported tags](#supported-filament-tags)** | **[Your own tags](#your-own-tags)** | **[Hardware](#supported-hardware-and-firmware)** | **[Guides](#guides)** | **[Community](#community)** | **[Changelog](CHANGELOG.md)**

> [!NOTE]
> Used on a real Snapmaker U1 with one ACE 2 Pro. Two to four units, other unit types and other firmware versions were tested in simulation only. Every feature below says how it was tested, and [reports from other setups](https://github.com/ArueDesign/MultiAcePro/issues/new?template=hardware_report.yml) are welcome.

## RFID tags, read straight from the spool

<p align="center"><img src="docs/img/bambu-spools.webp" width="560" alt="Four Bambu Lab spools in an ACE 2 Pro. The list below shows the material, type and brand that were read from each tag"></p>

1. Put a spool with a tag into the ACE 2 Pro, for example a genuine Bambu Lab spool. The unit turns it until the tag is in front of the antenna.
2. The slot fills in the material, the type (such as Matte or Glow), the colour, the brand and the weight of a full spool.
3. Print. The tag is only read. Nothing on the spool is changed.

**What you need:** an ACE 2 Pro. The firmware that reads the tags, ACE2-Open 1.1.60O by [Simon-CR](https://github.com/Simon-CR/ace2-pro-firmware-research), is part of the installation. The [install line](#install) puts it on your units.

**How it was tested:** three real Bambu Lab spools (PLA Basic, PLA Matte and PLA Glow) on our own printer. Two timed inserts took 26 and 32 seconds.

**Good to know:** The tag does not know how much filament is left. A refill needs its tag on the spool. During a print, a new spool is read when the print has ended. **The first ACE Pro** needs [community firmware](docs/ACE-FIRMWARE.md#ace-pro-first-generation) to read tags of other brands. The page can install it. This is a **beta that we have not tested** on an ACE Pro ourselves.

## Our pages on the printer's touchscreen

| | |
|---|---|
| ![Home: the ACE unit with four spools, the four toolheads and the last print](docs/img/screen-home-machine.webp) | ![Filament: one ACE unit with four spools, and the buttons Load, Unload, Read tag and Edit](docs/img/screen-filament-spools.webp) |

Two pages are ours: **Home** and **Filament**. You see the spools that are in the ACE units, load and unload them, read a tag, change a label and start the dryer, without a computer. Control, Files, Settings and everything else are Snapmaker's own pages, unchanged.

It is your choice. The install line offers them, and one line brings Snapmaker's Home page back. It needs the [Extended Firmware by paxx12](docs/U1-FIRMWARE.md#our-touchscreen-pages), 2.0.0-paxx12-24 or 2.1.2-paxx12-25. On other firmware the installer leaves the screen alone.

**How it was tested:** This build runs on our printer with 2.1.2-paxx12-25, since December 26, 2026. We have not printed with this firmware yet. On 2.0.0-paxx12-24 an earlier build ran on our printer; this build was tested there only on a computer with a simulated screen.

## What was missing, and what we added

multiACE is the work of decay71 and does most of the job: loading, swaps during a print, runout refill, drying, calibration, the print check, Spoolman and much more. All of that is still here. These are the gaps that we met on our own printer, and what we did about them.

| What was missing in multiACE | What MultiAce Pro does | How it was tested |
|---|---|---|
| **Bambu Lab spools.** On an ACE 2 Pro with ACE2-Open firmware, multiACE did not decode the tag itself. It knew the number of the tag, but the material and colour that the unit reported could be wrong. (On units with ace2k firmware, multiACE already reads the content.) | Insert a genuine Bambu Lab spool, and the slot shows its material, type, colour and brand. | On our printer: two timed inserts, 26 and 32 seconds |
| **Other tag formats.** A tag in a format that the program did not know was only a number. | Reads TigerTag, Elegoo, OpenTag3D, SpoolEase, QIDI and links to Spoolman. New formats are small files, not program code. | Automated tests with published tag data |
| **Your own tags.** There was no way to teach the program a new kind of tag. | [Add a format](docs/ADD-A-TAG.md) in the page, test it with the last tag that was read, share it with others. | Automated tests |
| **Unknown spools.** You could link a new tag by assigning a spool to its slot, but the page did not point out a new tag, and there was no filament library. | The page tells you when it sees a new tag. Pick it from a library of more than 8,000 filaments, or fill in a short form, and the spool is known from then on. | Automated tests, simulated page |
| **Moving a loaded spool.** Looking for a tag could turn a spool whose filament was in a toolhead. | A loaded slot is never turned to look for a tag. | Simulated |
| **Labels after a quick swap.** The new spool could keep the label of the old one. | Another tag means another spool, and the label changes with it. | Simulated |
| **A stuck spool.** An ACE 2 Pro reports no error when a spool is tangled, and the print goes on without filament. | The print pauses, with a message that names the slot. | The unit's own program code in a simulator; not yet with a real stuck spool |
| **Installing.** Several steps over SSH, or a ready-made firmware image. | One line for everything: the program, the page, the touchscreen pages and the ACE firmware. It checks the printer first, verifies the download, makes a backup of the program and the settings, and puts the previous files back if the installation fails. | Containers |
| **ACE firmware.** One unit at a time, and for ACE2-Open 1.1.60O you had to find Anycubic's file yourself. | One button for up to four ACE 2 Pro units, one after another, with the way back to Anycubic's version. | Simulated; the firmware itself was installed on one real unit with an earlier script |
| **Seeing what happens.** Cards for the units and toolheads, with small spools and connecting lines. | A live picture of the printer: every unit, spool, tube and toolhead, and the carriage during a print. | Simulated |

<details>
<summary>Smaller changes</summary>

- OpenSpool tags also carry the sub-type, when reading and when writing.
- An update is refused during a print and while the firmware of an ACE unit is being written, and it is undone when it fails.
- An `ace.cfg` that cannot be merged is kept. The new defaults are put beside it as `ace.cfg.new`.
- The page's server refuses changes that another website sends through your browser.
- More brands in the slot menu, such as Overture, Polymaker, SUNLU and eSUN.
- The page has a new layout for computers and phones. The Classic theme of multiACE was replaced.

The full list is in the [changelog](CHANGELOG.md).
</details>

**Which one should you use?** Take the [original](https://github.com/decay71/multiACE) if you want a ready-made firmware image, or the version that decay71 supports. Take MultiAce Pro if you want to read Bambu Lab and other tags with ACE2-Open, add your own, or install with one line. You can switch in both directions and keep your settings.

## The page

<p align="center"><img src="docs/img/four-units.webp" width="640" alt="Four ACE units during a print: the carriage puts one toolhead back and takes the next"></p>

| New tag found | Set up a spool from the library |
|---|---|
| ![A notice on the dashboard offers to set up the new tag](docs/img/new-tag.webp) | ![The window with the filament library and a short form](docs/img/set-up-spool.webp) |
| **Spools and tag formats** | **Try your own format on a real tag** |
| ![The spool list and the list of tag formats](docs/img/tag-formats.webp) | ![A format under test, with the values that were found on the tag](docs/img/format-test.webp) |

<p align="center"><img src="docs/img/phone.webp" width="720" alt="Dashboard, new tag and spool window on a phone"></p>

The page speaks English, German, Turkish and Chinese, in a light and a dark version.

## Supported filament tags

![How a tag becomes a spool: tag, ACE unit, MultiAce Pro, slot, spool list](docs/img/tags.webp)

This table is for an ACE 2 Pro with ACE2-Open, which the [install line](#install) includes. With Anycubic's own firmware, a unit reads Anycubic tags only.

| Tag | Read | Write | How it was tested |
|---|---|---|---|
| Bambu Lab (genuine spools) | yes | no, the tags are locked | On our printer |
| Anycubic | yes | yes | Simulated |
| OpenSpool | yes | yes | Simulated |
| TigerTag | yes | no | Published tag data |
| Elegoo | yes | no | Published tag data |
| OpenTag3D | yes | no | Published tag data |
| SpoolEase | yes | no | Published tag data |
| QIDI Box | yes | no | Published tag data |
| Links to Spoolman, nfc2klipper, simple JSON tags | yes | no | Example data |
| Any other tag with a readable number, such as Creality | as a number that you link to a spool; for some Creality tags the unit may also report a material (not tested) | no | Simulated |
| Prusament and other OpenPrintTag | no, the antenna of the ACE cannot reach this kind of tag (ISO 15693) | no | |

Temperatures and weights from a tag are shown for your information. They never change how the printer heats; that stays with your slicer.

### Your own tags

There are three ways, from the easiest to the most flexible:

1. **Link any tag to a spool.** Insert the spool and press **Set up spool** when the page finds a new tag. This also works with a blank sticker.
2. **Write a sticker** in the open OpenSpool format from the slot window. Use NTAG215 or NTAG216.
3. **Add a format** when a brand uses its own layout. A format is a small text file that says where the material, the colour and the brand are. The page checks it and tries it on the last tag that was read, before you save it.

The guide [Add your own tag format](docs/ADD-A-TAG.md) shows how, with an example. If your format would help others, please [send it to us](https://github.com/ArueDesign/MultiAcePro/issues/new?template=tag_format.yml), and it will be included for everyone.

### Spoolman

MultiAce Pro works with its own spool list or with [Spoolman](https://github.com/Donkie/Spoolman). With Spoolman, it finds a spool by its tag, books the used filament, and can create a new spool there after you confirm it. The tags of Spoolman 0.27 and later are supported. A tag that belongs to another spool in Spoolman, also an archived one, is moved only after you confirm it.

## Supported hardware and firmware

| Part | Supported |
|---|---|
| Printer | Snapmaker U1 only |
| U1 firmware | Stock 1.4 to 2.2, or a [paxx12 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware) based on one of these. We use 2.1.2-paxx12-25 and used 2.0.0-paxx12-24 before; the others rely on the work of multiACE. See [U1 firmware](docs/U1-FIRMWARE.md). |
| Number of units | 1 to 4, mixed types possible |

| Unit | Works | Reads tags | One-step ACE firmware update |
|---|---|---|---|
| Anycubic ACE 2 Pro, ACE2-Open 1.1.60O | yes | all tags in the table above | yes, back to stock |
| Anycubic ACE 2 Pro, stock firmware 1.1.31 | yes | Anycubic | yes, to ACE2-Open |
| Anycubic ACE 2 Pro, [ace2k](https://github.com/tobecwb/ace2k) firmware | yes, driver is off by default | Anycubic, OpenSpool, Bambu Lab and Snapmaker, as in multiACE; the other formats in simulation only | no, install stock 1.1.31 first |
| Anycubic ACE Pro (first generation), [community firmware](docs/ACE-FIRMWARE.md#ace-pro-first-generation) CV1.3.871 | yes | Anycubic, Bambu Lab, TigerTag and OpenSpool, as reported by other users; **beta, not tested by us** | no, back to stock only with your own file |
| Anycubic ACE Pro (first generation), stock firmware 1.3.856 or 1.3.863 | yes | Anycubic | yes, to CV1.3.871 |
| Creality CFS Nano | yes, driver is off by default | no | no |

![How four ACE 2 Pro units are connected: USB hub, four 4-to-1 splitters, one tube per toolhead](docs/img/connection.webp)

An ACE unit does not use a normal USB cable. The [installation guide](docs/INSTALL.md#7-connect-the-ace-units) explains the adapter, the tubes, and the other ways to connect one to four units.

## Install

Before you start:

- **Root Access** is on, and the printer has internet access.
- The printer is idle, and all toolheads are unloaded.
- Your ACE units are connected and switched on, if you have them already.

Open a root SSH session on the printer and run this line:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh
```

**This one line installs everything, also the firmware of your ACE 2 Pro units.** It asks once. Type `y`, and it does the rest by itself:

1. MultiAce Pro and its page
2. our Home and Filament pages on the printer's touchscreen, [if they fit its firmware](docs/U1-FIRMWARE.md#our-touchscreen-pages)
3. the firmware for every connected ACE 2 Pro (ACE2-Open 1.1.60O), which reads Bambu Lab and other tags
4. one restart of the printer, when it is needed

![The firmware update of four units, one after another](docs/img/ace-firmware.webp)

The ACE units are updated one after another. If one fails, the others are left alone.

Type `c` instead to choose the parts. ACE2-Open is community firmware by [Simon-CR](https://github.com/Simon-CR/ace2-pro-firmware-research), not from Anycubic. It may end the warranty of the unit, and in rare cases a unit can stay unusable. Do not cut the power until the installer is done. The [ACE firmware guide](docs/ACE-FIRMWARE.md) explains the risk and the way back to Anycubic's firmware.

The same line installs, updates and repairs, and it adds what is missing, for example after you have connected another unit. It also changes the original multiACE to MultiAce Pro and keeps your settings. When it is finished, open `http://PRINTER-IP/multiacepro/`.

To see first what would happen, without changing anything:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --check
```

New to SSH? The [step-by-step guide](docs/INSTALL.md) covers Windows, Mac and Linux, and lists all options of the installer.

### Update

Run the install line again, or open **Settings**, **MultiAce Pro updates** in the page. Your settings, spool list, tag formats and slot labels are kept. The install line is the more careful way: it keeps a full backup and checks the firmware of the printer.

Read [U1 firmware](docs/U1-FIRMWARE.md) before you update the printer itself.

### Go back or uninstall

Back to Snapmaker's own touchscreen, everything else stays:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --no-screen
```

Back to the original multiACE by decay71, with your settings:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --original
```

On U1 firmware 2.2, name the version: `--original --version v2.01.1`. The latest final release, 2.00, does not support 2.2.

Remove everything and restore the printer's own files:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --uninstall
```

Unload the toolheads first. Neither command changes the firmware inside the ACE units. What stays on the printer is described in the [installation guide](docs/INSTALL.md#remove-multiace-pro).

## Guides

| Guide | Content |
|---|---|
| [Installation](docs/INSTALL.md) | Step by step, cables and tubes for 1 to 4 units, slicer, installer options |
| [Add your own tag format](docs/ADD-A-TAG.md) | Link, write and describe tags, with an example |
| [ACE firmware](docs/ACE-FIRMWARE.md) | Update, way back, what to do when it fails |
| [U1 firmware](docs/U1-FIRMWARE.md) | Which versions work, how to update the printer |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Problems by symptom, log files |
| [multiACE wiki](https://github.com/decay71/multiACE/wiki) | Everyday use, by the original project |

Please report problems with MultiAce Pro [here](https://github.com/ArueDesign/MultiAcePro/issues), not to decay71, who does not support this version.

## Community

For discussion, questions and showing your setup, join a group:

- **[Facebook group](https://www.facebook.com/groups/multiacepro)**
- **[Telegram group](https://t.me/multiacepro)**

Please report a problem as an [issue](https://github.com/ArueDesign/MultiAcePro/issues) as well, so that it is not lost in the chat.

## Take part

You do not have to write code to help. The most useful things right now:

- **A hardware report** from a setup that we could not test, such as two to four units, an ACE Pro, or stock firmware
- **A tag format** for a brand that is missing
- **A correction** of the German, Turkish or Chinese text

[CONTRIBUTING.md](CONTRIBUTING.md) explains how.

## Safety and privacy

- This software replaces system files of the printer and can write firmware to the ACE units. You use it at your own risk and without any warranty. It may affect the warranty of your devices. In rare cases an ACE unit can stay unusable for good after a firmware update.
- Never cut the power of the printer or of an ACE unit during an installation or a firmware update, and leave the USB cables plugged in.
- Root Access gives full control over the printer. Use it only in a network that you trust, and never open the printer to the internet.
- MultiAce Pro sends no usage data. It contacts GitHub when you install, look for updates or prepare the ACE firmware, and PyPI when the page is installed. When you open a file in the print check, your browser may load the Python runtime Pyodide from cdn.jsdelivr.net; the file itself stays between your browser and the printer.

## Credits, support and licence

**Mehran HPR** ([ARUÉ Design](https://aruedesign.ca)) built MultiAce Pro, at first only for personal use. Everything was already running on one printer before any of it was on GitHub. Then it grew into something bigger, and now it is shared with everyone. That is why it is an independent project and not a part of multiACE.

MultiAce Pro is multiACE by **[decay71](https://github.com/decay71)** with changes. It also stands on the work of **[paxx12](https://github.com/paxx12)** (Extended Firmware), **[BlackFrogKok](https://github.com/BlackFrogKok)** (SnapAce), **[Simon-CR](https://github.com/Simon-CR)** (ACE2-Open), **[hakimio](https://github.com/hakimio)** (ACE 2 Pro protocol), **[tobecwb](https://github.com/tobecwb)** (ace2k), the [Bambu Research Group](https://github.com/Bambu-Research-Group/RFID-Tag-Guide), [Spoolman](https://github.com/Donkie/Spoolman) and many others. They are all named in [CREDITS.md](CREDITS.md).

The software is free. If you want to support the work, please think of [decay71, the author of multiACE](https://ko-fi.com/K3K610R4F9), first. You can also [support MultiAce Pro](https://aruedesign.ca/donate/?for=multiace-pro).

Licence: [GPL-3.0](LICENSE). Notices for the included parts are in [NOTICE.md](NOTICE.md).

Independent project. Not affiliated with or endorsed by Snapmaker, Anycubic, Bambu Lab, Creality or any other company named here.
