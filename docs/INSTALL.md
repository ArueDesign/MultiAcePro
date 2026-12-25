# Installation, step by step

This guide starts with a Snapmaker U1 that has never been changed and ends with a first print from an ACE unit. You need no experience with Linux. In all examples, replace `192.168.1.50` with the address of your own printer.

Allow about an hour for one unit, plus the time for building or buying the USB cable.

1. [Check what you need](#1-check-what-you-need)
2. [Switch on Root Access](#2-switch-on-root-access)
3. [Find the address of the printer](#3-find-the-address-of-the-printer)
4. [Connect from your computer](#4-connect-from-your-computer)
5. [Install MultiAce Pro](#5-install-multiace-pro)
6. [Open the page](#6-open-the-page)
7. [Connect the ACE units](#7-connect-the-ace-units)
8. [First setup in the page](#8-first-setup-in-the-page)
9. [ACE firmware and tags](#9-ace-firmware-and-tags)
10. [Print from the slicer](#10-print-from-the-slicer)

## 1. Check what you need

- A Snapmaker U1 with firmware 1.4 up to, but not including, 2.3. The version is shown on the printer under **Settings**, **About**, **Firmware Version**. If yours is older or newer, read [U1 firmware](U1-FIRMWARE.md) first.
- A Wi-Fi or cable network with internet access for the printer.
- A computer with Windows, macOS or Linux in the same network.
- The Wi-Fi password. The printer may ask for it once after the installation.
- One to four ACE units with their USB adapter cables, PTFE tubes (4 mm outside) and splitters. See [step 7](#7-connect-the-ace-units).

**Unload the filament from all four toolheads on the printer's screen before you install.** multiACE knows nothing about filament that was loaded before.

This software replaces system files of the printer. It may affect your warranty, and Snapmaker does not support a changed printer.

## 2. Switch on Root Access

Root Access lets you log in to the printer from your computer. It is a function of the Snapmaker firmware, added in version 1.2.0.

1. On the printer's screen, open **Settings**.
2. Scroll to **Maintenance** and open it.
3. Tap **Root Access**.
4. Read the text, scroll down to the end and tap **Agree**, then **Open**.

These menu names come from the guides and screenshots of the [paxx12 Extended Firmware](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware). Snapmaker announced the function in its [notes for version 1.2.0](https://wiki.snapmaker.com/en/snapmaker_u1/firmware/release_notes/v120) but does not describe the menu there. If your firmware shows other words, look for "Root Access" under Settings.

**With the paxx12 Extended Firmware**, do this as well:

1. On the printer's screen, open **Settings**, **Maintenance**, **Advanced Mode**, tap **Agree** and **Open**.
2. Open `http://192.168.1.50/firmware-config/` in a browser and switch **SSH** on.
3. Restart the printer.

Root Access gives full control over the printer. Use it only in a network that you trust.

## 3. Find the address of the printer

Open the Wi-Fi or network page in the settings on the printer's screen. It shows the address after **IP**, four numbers with dots such as `192.168.1.50`.

The list of connected devices in your router shows it too. If the router can reserve a fixed address for the printer, do that, so that the address does not change later.

## 4. Connect from your computer

You type the commands in a terminal window. The program `ssh` that makes the connection is already part of the system.

**Windows 10 and 11:** open the Start menu, type `PowerShell` and open **Windows PowerShell**. If `ssh` is not found, install **OpenSSH Client** under **Settings**, **Optional features**.

**Mac:** press Command and Space, type `Terminal` and press Return.

**Linux:** open your terminal program.

Now type this line with the address of your printer and press Enter:

```sh
ssh root@192.168.1.50
```

- The first time, it asks whether you want to continue connecting. Type `yes` and press Enter.
- Then it asks for the password. The default password documented by the Extended Firmware project is `snapmaker`. Nothing appears on the screen while you type; that is normal.

You are connected when a new line appears that waits for a command. To leave later, type `exit`.

If the connection fails, see [SSH does not connect](TROUBLESHOOTING.md#ssh-does-not-connect).

## 5. Install MultiAce Pro

To see first what would happen, run the check. It changes nothing:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --check
```

It should show your printer and firmware, and the line `State:     idle, ready to install`.

Then install. Copy the whole line, paste it into the terminal and press Enter:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh
```

The installer lists what it can install and asks once:

| Answer | What happens |
|---|---|
| `y` | Everything: the program, the page, our touchscreen pages if they fit the printer's firmware, and [ACE2-Open](ACE-FIRMWARE.md) on every ACE 2 Pro that is connected. |
| `c` | You choose: it asks about the ACE firmware and the touchscreen pages one by one. |
| `n` | It stops and changes nothing. |

Read [ACE firmware](ACE-FIRMWARE.md#do-you-need-it) before you answer `y`: ACE2-Open does not come from Anycubic, and you install it at your own risk. If your ACE units are not connected yet, that is fine. Run the same line again after [step 7](#7-connect-the-ace-units), or update them in the page.

You will then see lines like these. The versions and file names differ:

```text
MultiAce Pro installer
Printer:   Snapmaker U1, firmware 2.0.0
Installed: no multiACE
Release:   MultiAce Pro 2.12.0
Checksum is correct
Backup:    /userdata/multiace-backups/multiace-20260101-120000.tar.gz
Installing. This takes about a minute. Do not switch the printer off.
Klipper is ready
The page answers
The touchscreen pages are installed

ACE firmware
Waiting for the ACE units
Firmware 1.1.60O:
  Unit 1: now 1.1.31
...
All units are done.

Page:      http://192.168.1.50/multiacepro/
The printer restarts now. The page answers again in two to three minutes.
```

After a first installation the printer restarts by itself and your connection ends. The printer may then ask for the Wi-Fi password on its screen. Enter it again.

**In one step from your computer**, without logging in first:

```sh
ssh -t root@192.168.1.50 "curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh"
```

The `-t` is needed so that you can answer the question. To install everything without a question, end the line with `| sh -s -- --all` instead of `| sh`.

**Already using multiACE?** The same line changes the original multiACE to MultiAce Pro and keeps your settings, spool list and slot labels. If your version is newer than this release, the installer asks first, because this would be a step back.

If the installer stops, it says why. The messages are explained in [Troubleshooting](TROUBLESHOOTING.md#the-installer-stops).

## 6. Open the page

Open `http://192.168.1.50/multiacepro/` in a browser on your computer or phone.

On a computer, the menu on the left shows **Dashboard**, the print functions, **Spools**, **Settings**, **Devices** and **Calibration**. On a phone, **Settings**, **Devices** and **Calibration** are behind **Config**: tap it first, then choose from the second row. Some messages write this as "Config, Devices". The page calls the ACE units **MMU 1** to **MMU 4**.

![Dashboard with one unit, example data](img/dashboard.webp)

## 7. Connect the ACE units

Switch the printer and the units off while you connect cables.

### The USB cable

An ACE unit has a 4-pin plug, not a USB plug. It needs an adapter from USB to a 2x2 Molex socket. You can buy one [ready-made](https://postapocalyptic-diy.com/shop/) or build it. The [cable guide](https://postapocalyptic-diy.com/ace-pro-1-2-cable-guide/) by the author of multiACE has pictures.

| Pin on the unit's plug | Signal | USB wire |
|---|---|---|
| 1 | D- | D- |
| 2 | D+ | D+ |
| 3 | supply | **never connect** |
| 4 | GND | GND |

Look at the pictures in the guide for the numbering before you solder. Leave the 5 V wire of the USB side unconnected as well. Wrong wiring can damage the unit or the USB port of the printer. Check it with a multimeter first.

- **ACE 2 Pro:** the adapter goes on the 4-pin end of the K3 / S1 adapter cable that belongs to the unit.
- **ACE Pro (first generation):** the adapter goes on the 4-pin end of the 6-to-4-pin cable that comes with the unit.

Every unit also needs its own power supply. The USB cable carries data only.

### One, two, three or four units

| Units | ACE 2 Pro | ACE Pro (first generation) |
|---|---|---|
| 1 | Adapter cable into a USB port of the printer | Adapter cable into a USB port of the printer |
| 2 to 4 | One adapter cable per unit, all into a USB hub on the printer | Connect the units to each other with their own cables; one adapter for the whole chain |

You can mix unit types, up to four in total. If connections drop with several units, use a USB hub with its own power supply and short cables.

**ACE 2 Pro daisy chain.** Several ACE 2 Pro units can also share one adapter cable, unit to unit through their chain ports. This is off by default. Open **Devices**, then **Drivers** at the bottom, switch on **ACE 2 daisy chain (several units on one cable)** and restart the firmware. Two rules apply:

- With the daisy chain on, no ACE 2 Pro can get a firmware update. Update the units first, each on its own cable.
- The switch cannot be turned off while more than one unit is on a cable.

With two or more ACE 2 Pro units, the hub is the simpler way.

### The tubes

Decide how the slots reach the toolheads. You choose the matching mode later in the page.

**Multi mode**, the usual choice for two or more units. Slot 1 of every unit goes to toolhead 1, slot 2 to toolhead 2, and so on:

![Four units in Multi mode: slot 1 of every unit goes through a 4-to-1 splitter to toolhead 1, and so on](img/connection.webp)

You need four splitters, one per toolhead: 2-way for two units, 3-way for three, 4-way for four. With one unit, run each slot straight to its toolhead.

**Head mode.** All four slots of one unit go through a 4-to-1 combiner into one toolhead. Toolheads without a unit keep their own side feeder:

```text
MMU 1 slots 1 to 4 -- 4-to-1 combiner -- toolhead 1
side feeder ---------------------------- toolhead 2
```

For both modes:

- Push every tube fully into its fitting and lock the ring. A gap of one or two millimetres is enough to make loading fail.
- Avoid tight bends.

More pictures are in the [multiACE wiki](https://github.com/decay71/multiACE/wiki/Bowden-and-Splitters).

Then switch on the units and the printer.

![Dashboard with four units, example data](img/four-units.webp)

## 8. First setup in the page

1. **Give each unit its place.** Open **Devices**. Every unit that was found is listed. Open **Device settings** on the card of a unit and choose its **Place**, MMU 1 to MMU 4. Press **Locate** to see which box it is. You can also give it a **Name** there. Press **Restart Firmware** when the button appears. A unit keeps its place even in another USB port.
2. **Choose the mode.** Open **Settings**, **Mode** and select the mode that matches your tubes. The toolheads must be empty to change to or from normal mode.
3. **Check the ACE firmware**, if you want to use Bambu Lab or other tags. If the units were not connected during the installation, run the install line again or use the page. See [step 9](#9-ace-firmware-and-tags).
4. **Insert a spool.** Push the filament into a slot until the unit pulls it in. Insert one spool at a time and wait until the unit is still.
5. **Measure the tubes.** Open **Calibration**. Choose the unit, the slot and the toolhead, then press **Measure this route** and follow the steps. Nothing is heated. Save the values, check them with **Verify** and repeat this for every route. Restart the printer at the end; the saved values are used from then on.
6. **Test one slot.** On the Dashboard, press **Load** on a slot. The filament should arrive at the toolhead. Then press **Unload**.

Leave the automatic filament loading on the printer's screen switched on. multiACE needs it.

## 9. ACE firmware and tags

What a unit reads depends on its firmware:

| Tag | ACE 2 Pro, stock firmware | ACE 2 Pro, ACE2-Open 1.1.60O |
|---|---|---|
| Anycubic | yes | yes |
| Bambu Lab (genuine spools) | no | yes |
| OpenSpool, TigerTag, Elegoo, OpenTag3D and other [supported tags](../README.md#supported-filament-tags) | no | yes |
| Any other tag with a readable number | no | as a number that you link to a spool |

The install line in [step 5](#5-install-multiace-pro) already puts ACE2-Open on every connected ACE 2 Pro when you answer `y`. If you connected a unit later, run the same line again. The way back is described in [ACE firmware](ACE-FIRMWARE.md).

### Bambu Lab spools

Insert the spool and wait. The unit turns it to find the tag. In two timed tests this took 26 and 32 seconds; it depends on where the tag sits. Material, type, colour and brand then appear on the slot. During a print, the tag is read when the print has ended.

- Bambu Lab tags are read-only. They cannot be changed or reused for another filament.
- The weight comes from the tag as the weight of a full spool. It does not know how much is left.
- Slots 1 and 2 share one antenna, and so do slots 3 and 4. If the neighbour slot is loaded into a toolhead and its tag sits at the antenna, the new spool may not be read. Nothing wrong is stored. Unload the neighbour and use **Read tag**, or choose the filament by hand.

### Spools without a tag

Many brands sell spools without a tag. Click the slot on the Dashboard and choose the material, the vendor and the colour. The vendor list includes Bambu Lab, Overture, Polymaker, SUNLU, eSUN and others.

These extra brands are names only. They bring no temperatures of their own; your slicer profile sets the temperatures of a print.

### New tags

When the page finds a tag that belongs to no spool, it says so on the Dashboard. Press **Set up spool**, search the filament library or fill in the form, and save. From then on the spool is recognised in every slot. **Assign to a spool** links the tag to a spool that is already in your list. A spool can have several tags, for example one on each side.

If the brand uses its own layout, you can [add a tag format](ADD-A-TAG.md).

### Write a sticker

With ACE2-Open you can also write NFC stickers for spools without a tag. Use blank NTAG215 or NTAG216 stickers. NTAG213 is too small for an OpenSpool record with temperatures.

1. Put one sticker on each side of the spool, so that it is found whichever way the spool goes in.
2. Choose the filament of the slot by hand.
3. Press **Write to tag** in the slot window and choose the format: **OpenSpool** is the open standard, **Anycubic** is also read by units with stock firmware.

Writing was tested only in simulation so far. Phone apps such as TagMySpool (iPhone) and RFID ACE (Android) can write tags too, according to the multiACE wiki.

An OpenSpool record looks like this, with the type `application/json`:

```json
{"protocol":"openspool","version":"1.0","type":"PETG","subtype":"Matte","color_hex":"7A4A1E","brand":"Overture"}
```

## 10. Print from the slicer

There are three ways. The first one needs no change in your slicer.

**Upload the file (recommended).**

1. Slice in Snapmaker Orca as usual, then **export** the G-code to your computer instead of printing it.
2. On the Dashboard, press **G-code** at the top and choose the file.
3. Check which spool is used for each colour, then press the print button, for example **Print with current layout**.

**Use the printer profile.**

1. Under **Settings**, **Snapmaker Orca profile (virtual tools)**, press **Download profile**.
2. In Snapmaker Orca, choose **File**, **Import**, **Import Configs** and select the file.
3. Slice with this profile and send the print from Orca.

In this profile, filaments 1 to 4 are the four toolheads. Filament 5 is MMU 1 slot 1, filament 9 is MMU 2 slot 1, up to filament 20 for MMU 4 slot 4.

**Use the plugin.** For OrcaSlicer 2.5 and newer there is a plugin by the original project. Press **Open plugin page** under **Settings**, **OrcaSlicer plugin**. It was not tested with MultiAce Pro.

A file that is sliced with the normal profile and sent straight to the printer does not say which slot to use. With several units, or in head mode, use one of the ways above.

Choose the profile for PET-CF, PPS-CF and PPA-CF by hand and compare the temperatures with the label of the spool.

## Installer options

Options go after `sh -s --`, for example `... | sh -s -- --check`.

| Option | What it does |
|---|---|
| `--check` | Shows what is installed and what would happen. Changes nothing. |
| `--version TAG` | Installs this release instead of the latest, for example `--version v2.10.0`. |
| `--all` | Installs everything without asking, also the touchscreen pages and the ACE firmware. Works without a terminal. |
| `--yes` | Answers yes to every question. Also installs the touchscreen pages, but not the ACE firmware. Needed when there is no terminal to answer on. |
| `--no-reboot` | Does not restart the printer at the end. |
| `--screen` | Installs our touchscreen pages without asking. Also repairs them. |
| `--no-screen` | Keeps Snapmaker's own touchscreen. If our pages are installed, it only removes them: multiACE stays as it is, and it also works without internet. |
| `--ace-firmware` | Afterwards, updates the firmware of the ACE 2 Pro units. |
| `--original` | Goes back to the original multiACE by decay71 and keeps the settings. On U1 firmware 2.2, add `--version v2.01.1`. |
| `--uninstall` | Removes multiACE and restores the printer's own files. |
| `--help` | Shows this list. |

What the installer does, in this order:

1. Checks that it runs as root on a Snapmaker U1, that the firmware is supported, that there is enough free space (80 MB) and that the printer is idle.
2. Downloads the latest release from GitHub and compares its SHA-256 checksum.
3. Saves a backup of the current program and settings on the printer, and prints where it is.
4. Installs the program and the page, and restarts Klipper. If the installation fails, the previous files are put back.
5. Waits until Klipper and the page answer, then prints the address of the page.
6. Installs the touchscreen pages, if you want them. If this step fails, the screen stays as it was, and the rest of the installation is not affected.
7. Writes ACE2-Open to the ACE 2 Pro units, one after another, if you want it.
8. Restarts the printer after a first installation, and when the touchscreen was changed.

It stops without changing anything while a print is running or paused, or when the state of the printer is unknown. It also stops when multiACE is part of the firmware image, because two installers for the same files would break both. See [multiACE belongs to the firmware](TROUBLESHOOTING.md#multiace-belongs-to-the-paxx-extended-firmware).

Sections that you added to `ace.cfg` yourself are not carried over by an update. The installer names them, and they stay in the backup.

## Remove MultiAce Pro

The commands are in the [README](../README.md#go-back-or-uninstall). Unload the toolheads first.

`--uninstall` removes the program, our touchscreen pages and your settings; a backup stays on the printer. The spool list and your own tag formats stay as well, and a later installation finds them again. The program tells you where they are.

The file `/oem/.debug` stays as well. It makes the printer keep changed system files after a restart, and other changes to your printer may need it. If nothing else needs it, remove it in a root SSH session. The printer then restarts:

```sh
rm /oem/.debug && reboot
```

**Undo the last run:** the installer prints a line such as this one. Use the file name that it printed, and only while the printer still runs the firmware that it had when the backup was made.

```sh
tar -xzf /userdata/multiace-backups/multiace-20260101-120000.tar.gz -C / && reboot
```

## Next

- Everyday use, runout refill, drying and more: [multiACE wiki](https://github.com/decay71/multiACE/wiki)
- Something does not work: [Troubleshooting](TROUBLESHOOTING.md)
