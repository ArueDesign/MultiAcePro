# Troubleshooting

Find your problem in the list. In all examples, replace `192.168.1.50` with the address of your printer.

- [SSH does not connect](#ssh-does-not-connect)
- [The installer stops](#the-installer-stops)
- [multiACE belongs to the paxx Extended Firmware](#multiace-belongs-to-the-paxx-extended-firmware)
- [Klipper does not start after the installation](#klipper-does-not-start-after-the-installation)
- [The page does not open](#the-page-does-not-open)
- [The printer asks for the Wi-Fi password](#the-printer-asks-for-the-wi-fi-password)
- [MultiAce Pro is gone after a restart](#multiace-pro-is-gone-after-a-restart)
- [An ACE unit is not found](#an-ace-unit-is-not-found)
- [The connection to a unit drops](#the-connection-to-a-unit-drops)
- [A spool is not recognised](#a-spool-is-not-recognised)
- [Loading fails](#loading-fails)
- [A print pauses or is refused](#a-print-pauses-or-is-refused)
- [The ACE firmware update fails](#the-ace-firmware-update-fails)
- [Start again from a clean state](#start-again-from-a-clean-state)
- [Restore a backup](#restore-a-backup)
- [Log files](#log-files)
- [Report a problem](#report-a-problem)

## SSH does not connect

| Message | What to do |
|---|---|
| `Connection refused` | Root Access is off. See [step 2 of the installation](INSTALL.md#2-switch-on-root-access). With the Extended Firmware, SSH must also be on in its settings page. |
| `Connection timed out` or `No route to host` | The address is wrong, the printer is off, or your computer is in another network such as a guest Wi-Fi. |
| `Permission denied` | The password is wrong. Nothing appears while you type it. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Normal after a firmware update of the printer, or when another device now has this address. If you are sure that it is your printer, run `ssh-keygen -R 192.168.1.50` on your computer and connect again. |

## The installer stops

The installer says why it stops. Unless it says otherwise, nothing was changed.

| Message | What to do |
|---|---|
| "This must run as root on the printer." | You ran the line on your computer. Connect first with `ssh root@192.168.1.50`. |
| "This is not a Snapmaker U1" or "This does not look like a Snapmaker U1." | MultiAce Pro works only on the U1. |
| "Firmware ... is newer than this release supports" | Your printer has firmware 2.3 or later. See [U1 firmware](U1-FIRMWARE.md). |
| "Firmware ... is too old." | Update the printer to 1.4 or later, but below 2.3. |
| "The release ... could not be read from GitHub." | The printer has no internet access, GitHub does not answer, or the release does not exist. Check the network of the printer and try again later. |
| "The checksum of the download is wrong." | The download was damaged. Run the line again. If it happens again, do not install and report it. |
| "Not enough free space at ..." | Delete old print files and videos on the printer. |
| A print is running, or filament is being loaded or unloaded | Wait until the printer is idle. |
| "Moonraker, the printer's local service, does not answer ..." | Restart the printer and try again. |
| "Klipper is starting. Try again in a minute." | Wait and run the line again. |
| "There is no terminal to answer on." | Add `--yes` as shown in the message, or connect with `ssh -t`. |
| "This installer is already running." | Wait for the other run to finish. |

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 1 | Error |
| 2 | multiACE is managed by the firmware of the printer |
| 3 | The printer is busy or its state is unknown |
| 4 | A question needs an answer |

## multiACE belongs to the paxx Extended Firmware

The installer stops with "multiACE on this printer belongs to the paxx Extended Firmware, which installs and updates it itself."

Two installers for the same files would break both. To use MultiAce Pro:

1. Open `http://192.168.1.50/firmware-config/` and switch multiACE off under **Integrations**.
2. Restart the printer.
3. Run the install line again.

If your firmware image has multiACE built in and offers no such switch, install a normal release of the firmware first. See [U1 firmware](U1-FIRMWARE.md).

## Klipper does not start after the installation

The installer says "Klipper did not get ready after the installation". **Do not print.**

1. Read the message on the printer's screen or in Fluidd.
2. Restart the printer once and wait three minutes.
3. If it stays, go back to the state before with the line that the installer printed, see [Restore a backup](#restore-a-backup).
4. Report the problem with the [log files](#log-files).

If you have just updated the firmware of the printer, the files of the old and the new version may be mixed. Uninstall and install again, see [U1 firmware](U1-FIRMWARE.md#before-you-update-the-printers-firmware).

## The page does not open

- Use the address with the part at the end: `http://192.168.1.50/multiacepro/`, with `http` and not `https`.
- After a restart, wait two to three minutes.
- The page needs some Python packages, which the printer downloads during the first installation. If it had no internet access then, connect it and run the install line again.
- The page looks old or broken after an update: reload it without the cache, with Ctrl+F5 on Windows and Linux or Command+Shift+R on a Mac.
- Look at `multiace_web.log` and `multiace_install.log`, see [Log files](#log-files).

## The printer asks for the Wi-Fi password

This can happen once after the first installation. The installer creates the file `/oem/.debug`, which makes the printer keep changed system files after a restart. The Wi-Fi settings may be reset by this. Enter the password again on the screen.

## MultiAce Pro is gone after a restart

The printer keeps changed system files only while the file `/oem/.debug` exists. The installer creates it. A firmware update removes it, and so does **Disable** under **Settings**, **MultiAce Pro updates**, **Persistent updates**.

Run the install line again. It creates the file and restores the program; your settings are kept.

## An ACE unit is not found

1. Open **Devices**. Is the unit listed, and does it have a **Place** under **Device settings**? A unit without a place is not used. Press **Restart Firmware** after a change.
2. Is the driver on? Look under **Devices**, **Drivers**. The drivers for CFS Nano and ace2k are off by default.
3. Is the unit switched on, and does it have its own power supply?
4. Does the printer see the cable? Run `ls /dev/serial/by-path/` before and after you plug it in. If no new line appears, the cable or the hub is the problem. Compare a home-made cable with the [table](INSTALL.md#the-usb-cable).
5. Do you use a different USB adapter chip in the cable, such as a CH340? Add this line under `[ace]` in `ace.cfg` and restart Klipper: `v2_extra_usb_ids: 1a86:7523`. The file is in `/home/lava/printer_data/config/extended/`; in Fluidd, open the configuration files and the folder `extended`.
6. Several ACE 2 Pro units on one cable need the **ACE 2 daisy chain** switch under **Devices**, **Drivers**.
7. Switch the unit off and on.

If the console says that the unit answers as a bootloader, its firmware is not running. Leave it powered and install the firmware again, see [ACE firmware](ACE-FIRMWARE.md#when-something-goes-wrong).

## The connection to a unit drops

Single serial errors in the console are normal; the program connects again by itself. If you see "USB unstable" or a print stops because a unit does not answer, the cause is nearly always the cable, the hub or the power:

- Use a USB hub with its own power supply when you have several units.
- Use short cables. On a home-made cable, twist the two data wires around each other.
- Run `ACE_USB_STATS` in the console. `multiace_usb.log` lists every connection and interruption.

## A spool is not recognised

- **Bambu Lab or OpenSpool spool:** the unit must be an ACE 2 Pro with ACE2-Open 1.1.60O, or an [ACE Pro (first generation)](ACE-FIRMWARE.md#ace-pro-first-generation) with the community firmware CV1.3.871. Look under **Devices**. With stock firmware only Anycubic tags are read.
- **Wait.** Reading takes about half a minute, sometimes longer. During a print, the tag is read when the print has ended.
- **Insert one spool at a time.** Slots 1 and 2 share an antenna, and so do slots 3 and 4. If the neighbour slot is loaded into a toolhead, its tag may cover the new one. Unload that toolhead, then use **Read tag** in the slot window.
- **An old label stays:** a label that you set by hand before the first tag was read may stay. Clear the label of the slot once and read the tag again.
- **The spool has no tag:** many brands have none. Choose material, vendor and colour by hand in the slot window.
- **The weight is wrong:** the tag holds the weight of the full spool, not what is left. Correct it under **Spools**.

## Loading fails

- **The filament does not arrive at the toolhead.** Check for a knot on the spool, a tube that is not fully pushed in, or a sharp bend. Then check the route under **Calibration**.
- **The unit turns but the filament does not move.** Pull the filament out, cut the tip straight and insert it again.
- **The filament arrives but nothing comes out of the nozzle.** The nozzle is probably blocked.
- **"the stock feed channel REFUSED the load".** The automatic filament loading is off on the printer's screen. Switch it on; multiACE needs it.

After fixing the cause, press **Load** again. You do not have to unload first.

## A print pauses or is refused

Read the message, fix the cause and press **Resume**. The failed step is repeated.

If the message says that the print was sent straight from the slicer, the file does not say which slot to use. Upload it with the **G-code** button on the Dashboard, or use the printer profile. See [Print from the slicer](INSTALL.md#10-print-from-the-slicer).

If the message says that the spool is stuck, the ACE pulled and no filament came. Free the spool, pull a little filament by hand to check that it moves, and press **Resume**. If the extruder has ground a flat spot into the filament, unload and load it again before you resume. If it pauses although the spool turns freely, set `tangle_time: 12` under `[ace]` in `ace.cfg` and restart Klipper (a stuck spool is then found later), or switch off **Tangle detection** on the Settings page.

For homing error `0003-0528`, add `trsync_timeout: 0.250` under `[ace]` in `ace.cfg` and restart Klipper.

The [troubleshooting page of the multiACE wiki](https://github.com/decay71/multiACE/wiki/Troubleshooting) explains the pause messages one by one.

## The ACE firmware update fails

Leave the unit powered and read [When something goes wrong](ACE-FIRMWARE.md#when-something-goes-wrong).

"An ACE firmware update is running. Try again when it is done." means that the page blocks this action until the update has ended.

## Start again from a clean state

If the page or the printer shows the wrong filament:

1. Unload all toolheads on the printer's screen. Make sure that no filament is stuck.
2. Run `ACE_CLEAR_HEADS` in the console.
3. Switch the printer off and on again. A restart of Klipper is not enough.
4. Load again from the page.

## Restore a backup

The installer makes a backup before every change. The files are in `/userdata/multiace-backups`, or in `/home/lava/printer_data/multiace-backups` if the first folder cannot be used. The oldest one and the newest five are kept.

```sh
ls -l /userdata/multiace-backups
```

To go back to one of them, use its real name:

```sh
tar -xzf /userdata/multiace-backups/multiace-20260101-120000.tar.gz -C / && reboot
```

- Do this only when no print is running.
- Do not use a backup from before a firmware update of the printer. It contains Klipper files of the old firmware.
- Do not share a backup. It contains your printer configuration and may hold private data.

## Log files

They are in `/home/lava/printer_data/logs`. Fluidd shows this folder too, where you can download them.

| File | Content |
|---|---|
| `multiace_install.log` | Installation and updates |
| `multiace_uninstall.log` | Uninstallation |
| `multiace_web.log` | The page and ACE firmware updates |
| `multiace_state.log` | What multiACE did |
| `multiace_usb.log` | USB connections of the units |
| `klippy.log` | Klipper |

## Report a problem

Open an [issue](https://github.com/ArueDesign/MultiAcePro/issues) and add:

- the output of the install line with `--check`,
- the number and type of your ACE units and their firmware,
- what you did, what you expected and what happened,
- the matching log files. Look through them first and remove private data such as addresses, names and keys.

For questions, there is a [Facebook group](https://www.facebook.com/groups/multiacepro) and a [Telegram group](https://t.me/multiacepro). Remove private data before you post a log or a picture there too.

Please do not send problems with MultiAce Pro to decay71 or to the paxx12 project.
