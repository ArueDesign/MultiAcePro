# ACE firmware

**You do not need a separate step for this.** The [install line](../README.md#install) already puts this firmware on every connected ACE 2 Pro when you answer `y`. Use this page to read about the risk, to update a unit by itself, or to go back.

This page is about the firmware inside the **ACE 2 Pro**. The first ACE Pro has [its own part](#ace-pro-first-generation) below. The firmware of the printer is described in [U1 firmware](U1-FIRMWARE.md).

- [Do you need it?](#do-you-need-it)
- [Before you start](#before-you-start)
- [Update in the page](#update-in-the-page)
- [Update on the command line](#update-on-the-command-line)
- [What the update does](#what-the-update-does)
- [Go back to Anycubic's firmware](#go-back-to-anycubics-firmware)
- [Use your own firmware file](#use-your-own-firmware-file)
- [When something goes wrong](#when-something-goes-wrong)
- [ACE Pro (first generation)](#ace-pro-first-generation)
- [Other units](#other-units)

## Do you need it?

| | Stock 1.1.31 (Anycubic) | ACE2-Open 1.1.60O |
|---|---|---|
| Load, unload, swap, dry | yes | yes |
| Read Anycubic tags | yes | yes |
| Read Bambu Lab tags | no | yes |
| Read OpenSpool tags | no | yes |
| Write tags | no | yes |
| Way back | | to stock 1.1.31 (tested only in simulation so far) |

ACE2-Open is community firmware by [Simon-CR](https://github.com/Simon-CR/ace2-pro-firmware-research), based on Anycubic's version 1.1.31. Anycubic does not make or support it, and installing it may end the warranty of the unit. You install it at your own risk. In rare cases a unit can stay unusable for good.

A unit with Anycubic's newer version 1.1.34 can be updated as well. The way back installs 1.1.31. The one-step update from 1.1.34 was not tested on a real unit.

**Why 1.1.60O and not a higher number?** The versions 1.1.61O to 1.1.63O have known faults. MultiAce Pro therefore installs 1.1.60O. A unit that already has a higher version is shown as **Newer version installed** and is changed only if you choose that unit yourself.

## Before you start

- No print is running, and no filament is being loaded or unloaded.
- The dryer of every ACE unit is off.
- Unload the toolheads. The update does not check whether filament of a unit is loaded in a toolhead.
- Each ACE 2 Pro has its own USB cable, directly or through a hub. The **ACE 2 daisy chain** switch (**Devices**, **Drivers**) must be off. A unit on a daisy chain cannot be updated, not even a single unit while the switch is on.
- The printer has internet access the first time. The checked file is then kept on the printer.

> [!WARNING]
> Do not switch off the printer or an ACE unit, do not unplug a USB cable and do not restart anything until the update has finished. The page blocks its own print, restart and settings buttons during an update. It cannot block a restart or a print that is started from Fluidd, the slicer, a plugin, SSH or the printer's screen.

## Update in the page

1. Open the page and go to **Devices**. On a phone, tap **Config** first.
2. The card **ACE firmware** lists your units and their state.
3. Press **Update ACE firmware**, read the text and press **Update now**.
4. Wait until the card says **Finished. The units are ready to use.** The page allows about two minutes per unit. That is an estimate, not a measured time.

All units that need the update are done one after another. You can close the page; the update goes on.

| State | Meaning |
|---|---|
| Up to date | The unit runs ACE2-Open 1.1.60O, or CV1.3.871 on an ACE Pro. |
| Update available | The unit can be updated. |
| Newer version installed | The unit stays as it is. |
| Community firmware installed | An ACE Pro that already reads tags of other brands. It stays as it is. |
| Not supported | A unit or a firmware that this update does not know. |
| Not connected | Check power and USB cable, then press **Check again**. |
| Busy | A print, a filament action or the dryer is running. |

## Update on the command line

The [install line](INSTALL.md#5-install-multiace-pro) includes this update when you answer `y`. To update only the units, without the touchscreen pages, run this in an SSH session on the printer:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --ace-firmware
```

This installs or repairs MultiAce Pro first and then updates the units. If MultiAce Pro is already installed, you can also use its tool directly:

```sh
python3 /home/lava/multiace_web/tools/ace_firmware.py --list
python3 /home/lava/multiace_web/tools/ace_firmware.py --update
```

| Option | What it does |
|---|---|
| `--list` | Shows the units. This is also what happens without an option. |
| `--update` | Installs ACE2-Open on every ACE 2 Pro that can take it. |
| `--update --ace 2` | Only unit 2. An ACE Pro of the first generation is updated only this way, and only from its stock firmware. Repeat `--ace` for more units. The numbers are the ones in the list. |
| `--stock --ace 1` | Puts Anycubic's stock firmware back on unit 1. |
| `--dry-run` | Test run together with `--update` or `--stock`. Writes nothing. |
| `--file FILE` | For the ACE 2 Pro: uses your own stock 1.1.31 file, a `.bin` or a `.swu` without a password. |
| `--yes` | Does not ask. |

The tool asks `Write this firmware now? Type yes to go on:` before it writes. Ctrl-C closes only the display; the update itself goes on.

The exit code is 0 when it is done, 1 when it failed or was refused, and 2 for wrong options.

## What the update does

We do not host or link to Anycubic's firmware. The update prepares the file on your own printer:

1. It takes your own stock file if you gave one, or the checked copy of an earlier run. Otherwise it downloads the file `ACE2-Open-V1.1.61O-baseline.bin` from Simon-CR's release on GitHub and restores the stock image 1.1.31 from it.
2. It checks size and checksums of the download and of the stock image.
3. It applies the ACE2-Open 1.1.60O patch and checks the result. If one check differs, nothing is written.
4. It checks that the printer is idle, compares the serial number of the unit, writes the firmware and waits until the unit reports the new version.
5. It goes on with the next unit. At the first failure it stops and leaves the remaining units untouched.

| Image | Size in bytes | MD5 |
|---|---|---|
| Download, 1.1.61O baseline | 79660 | `0165af91eab3c0b38768b78da8dc0974` |
| Stock 1.1.31 | 71592 | `79fb22e7914bae1dc75ac91b30739c19` |
| ACE2-Open 1.1.60O | 79582 | `0426c316ab6cac90bc2b334293c4bcba` |

**What was tested.** One real ACE 2 Pro was changed from stock 1.1.31 to ACE2-Open 1.1.60O with an earlier script that uses the same files and the same flasher. The one-step update in the page and on the command line, several units in a row, and the way back to stock were tested only in simulation.

## Go back to Anycubic's firmware

In the page: **Devices**, **ACE firmware**, **Go back to the original firmware**, choose the unit, then **Install original**.

On the command line, for unit 1:

```sh
python3 /home/lava/multiace_web/tools/ace_firmware.py --stock --ace 1
```

This installs stock 1.1.31. The unit can then no longer read Bambu Lab or OpenSpool tags. You can update it again at any time.

Removing MultiAce Pro does not change the firmware of the units. If you want both back to original, do this step first.

## Use your own firmware file

This part is for the ACE 2 Pro. For the first ACE Pro see [below](#ace-pro-first-generation).

If the printer has no internet access, or the download fails, you can use Anycubic's own file `ACE2_V1.1.31_20260306` as `.bin` or `.swu`. Only this version fits.

1. Open **Devices** and press **Update firmware** on the card of the unit.
2. Under **Firmware source**, choose **Local firmware file**.
3. Press **Choose file** and select the file. If it is a locked `.swu`, enter its password and press **Check file**. We cannot give you this password.
4. Do not press **Flash…** there. Go back to the card **ACE firmware** and press **Update ACE firmware**.

The same place also offers the single steps for experts, such as **Dry run** and the choice between **Anycubic Stock** and **ACE2-Open**. They are described in [ACE2_FLASH.md](../multiace/docs/ACE2_FLASH.md).

## When something goes wrong

The bootloader of the unit is not overwritten, so in most cases the firmware can be written again. Stay calm and **leave the unit powered**.

| Message or symptom | What to do |
|---|---|
| "A print is running." or "The dryer of this unit is on. Stop it first." | Nothing was written. Wait or stop the dryer, then start again. |
| "The firmware file could not be prepared: ..." | Nothing was written. Check the internet access of the printer, or [use your own file](#use-your-own-firmware-file) (ACE Pro: see [its part](#ace-pro-first-generation)). |
| "The units changed their places. Check the list again." | Nothing was written. Another unit is at the place that you chose. Press **Check again** and choose again. |
| "The printer did not answer." or "release not confirmed by the printer" | Nothing was written. Try again. If the unit stays disconnected, restart Klipper. |
| "The unit did not confirm its serial number. Nothing was written." | Switch the unit off and on, wait a minute and try again. Check the cable. |
| "More than one ACE 2 Pro answers on this cable (daisy chain). ..." | Nothing was written. Connect the unit alone on its cable, switch the daisy chain off and restart the firmware. |
| "This unit runs ace2k. Flash the stock firmware 1.1.31 first." | See [ACE2_FLASH.md](../multiace/docs/ACE2_FLASH.md). |
| "The firmware ... was written and checked, but the unit did not reconnect. ..." | Leave the unit powered for two minutes, then switch it off and on. |
| The update stopped while writing | Leave the unit powered and do not restart the printer. Press **Update firmware** on the card of the unit and install the firmware from there. |
| The page no longer finds the unit | ACE 2 Pro only: use the rescue below. |

**Rescue on the command line, only for the ACE 2 Pro.** If the page cannot reach the unit any more, the flasher of the ace2k project can write the stock image 1.1.31. Do this in a root SSH session, and not during a print.

1. Look for the stock file. The one-step update keeps a checked copy on the printer as soon as it has prepared the file once:

   ```sh
   md5sum /home/lava/printer_data/multiace/acefw/ACE2_V1.1.31_20260306.bin
   ```

   The result must be `79fb22e7914bae1dc75ac91b30739c19`. If the file is not there, copy your own stock 1.1.31 `.bin` file to the printer, check it in the same way and use its path below.

2. Stop Klipper. This cannot be done in Fluidd on the U1:

   ```sh
   /etc/init.d/S60klipper stop
   ```

3. Find the port of the unit. If several are listed, unplug the USB cables of the other ACE units and list them again. The flasher writes nothing when no ACE 2 Pro answers on the port:

   ```sh
   ls /dev/serial/by-path/
   ```

4. Write the firmware. Replace `PORT-OF-THE-UNIT` with the name from the list:

   ```sh
   HOME=/home/lava python3 /home/lava/multiace_web/backend/vendor/ace2k_flash.pyz --version 1.1.31 --port /dev/serial/by-path/PORT-OF-THE-UNIT /home/lava/printer_data/multiace/acefw/ACE2_V1.1.31_20260306.bin
   ```

5. Plug the other units in again and start Klipper:

   ```sh
   /etc/init.d/S60klipper start
   ```

If an ACE Pro (first generation) with community firmware is connected, look at its version afterwards. One user of another setup reported that starting Klipper this way put the stock firmware back. We did not find such a step in the U1 firmware 2.1.2-paxx12-25; other versions were not checked.

This way comes from the [multiACE guide](../multiace/docs/ACE2_FLASH.md#if-something-goes-wrong). We checked that the flasher accepts the stock file with this command, but we have not used it on a unit. The risk that a unit stays unusable cannot be ruled out.

## ACE Pro (first generation)

With Anycubic's firmware, the first ACE Pro reads only Anycubic's own tags. With community firmware it also reads tags of other brands, by itself, when you insert a spool. The material and the colour then appear in the slot.

| | Stock 1.3.863 (Anycubic) | CV1.3.871 (community) |
|---|---|---|
| Load, unload, swap, dry | yes | yes |
| Read Anycubic tags | yes | yes |
| Read Bambu Lab, TigerTag and OpenSpool tags | no | yes, reported on real units |
| Read Elegoo and OpenPrintTag tags | no | in the firmware, no report yet |
| Card number of the spool | no | only on request, with **Read tag**; from about one to several minutes (calculated, not measured) |

> [!IMPORTANT]
> **This is a beta and not tested on a real unit by us.** We do not own a first ACE Pro. We tested this installation only in a simulation, with the real firmware file. The makers of [multiACE](https://github.com/decay71/multiACE) report that the same file and the same flasher worked on their ACE Pro units, there and back.

CV1.3.871 is [OpenCubic](https://github.com/Jupsi/OpenCubic) by Jupsi with [additions by Godless50](https://github.com/Godless50/ACE-PRO-v1.-NFC-UID). Anycubic does not make or support it, and installing it may end the warranty of the unit. You install it at your own risk. In rare cases a unit can stay unusable for good.

**Install it.** Read [Before you start](#before-you-start) first. Then open **Devices**. In the card **ACE firmware**, press **Install tag reading (beta)** in the row of the unit. On the command line, for unit 1:

```sh
python3 /home/lava/multiace_web/tools/ace_firmware.py --update --ace 1
```

The button **Update ACE firmware** and the install line never change an ACE Pro.

**What it does.** The printer downloads `ACE_V1.3.863_tunnel_ops.bin` from Godless50's repository and checks the size and the checksums. If the file differs, nothing is written. It installs over the versions 1.3.856 and 1.3.863. An ACE Pro has no serial number that we can read, so the update compares the USB socket, the model and the version. Do not swap cables while it runs.

| Image | Size in bytes | MD5 |
|---|---|---|
| CV1.3.871, `ACE_V1.3.863_tunnel_ops.bin` | 114632 | `219df3df77f7c7e1e15a79d580a2379e` |
| Stock 1.3.863, `ACE_V1.3.863_20250518.bin` | 105652 | `dcd04589dcadd5b4feab66d33e772531` |

**Good to know**

- Slots 1 and 2 share one antenna, and so do slots 3 and 4. If a slot shows the wrong spool, take the other spool of the pair out and insert this one again.
- Two spools of the same kind cannot be told apart, because the unit does not report the number of the card.
- Writing tags is not possible with this unit.

**Without internet access.** Get `ACE_V1.3.863_tunnel_ops.bin` from [Godless50's repository](https://github.com/Godless50/ACE-PRO-v1.-NFC-UID). Press **Update firmware** on the card of the unit, choose **Local firmware file** and select the file. Then press **Install tag reading (beta)** in the card **ACE firmware**.

**Go back.** We do not host or link to Anycubic's firmware. You need your own copy of `ACE_V1.3.863_20250518.bin`. Open **Devices**, press **Update firmware** on the card of the unit, choose **Local firmware file**, select the file and press **Flash…**.

**When it stopped while writing.** Leave the unit powered. The bootloader is not overwritten. Press **Update firmware** on the card of the unit, choose **OpenCubic** and the version, and press **Flash…**. If the page no longer finds the unit, switch it off and on once. We have no rescue on the command line for this unit. Do not use the rescue of the ACE 2 Pro. More about the flasher: [GEN1_FLASH.md](../multiace/docs/GEN1_FLASH.md).

## Other units

- **ace2k** is another community firmware for the ACE 2 Pro, by tobecwb. It has its own driver, see [ACE2_FLASH.md](../multiace/docs/ACE2_FLASH.md).
- **Creality CFS Nano:** no firmware update from here.
