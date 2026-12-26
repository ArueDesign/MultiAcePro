# U1 firmware

This page is about the firmware of the **printer**. The firmware of the ACE units is described in [ACE firmware](ACE-FIRMWARE.md).

## Which version works

| Firmware on the printer | MultiAce Pro |
|---|---|
| Stock older than 1.4 | No. Update the printer first. |
| paxx12 Extended Firmware 2.1.2-paxx12-25 | Yes, this is the one on our printer now. Installed and running since December 26, 2026, not printed with yet |
| paxx12 Extended Firmware 2.0.0-paxx12-24 | Yes, tested on our printer, with prints |
| Stock 1.4 to 2.1 (including 2.1.2), and other Extended Firmware based on it | Yes, according to multiACE; not tested by us |
| Stock 2.2.0 | Yes, according to the pre-release multiACE 2.01.1; not tested by us |
| Any later version | No, until a new release says so |

The version is on the printer's screen under **Settings**, **About**, **Firmware Version**. The installer also shows it:

```sh
curl -fsSL https://raw.githubusercontent.com/ArueDesign/MultiAcePro/main/install.sh | sh -s -- --check
```

**About 2.2.0.** MultiAce Pro replaces some Klipper files of the printer, so every new U1 firmware needs its own adaptation. For 2.2.0 this was done by decay71 in multiACE 2.01, which is still marked as a pre-release. MultiAce Pro contains that work. We have not run it on a printer with 2.2.0 ourselves. If you do, please [tell us how it went](https://github.com/ArueDesign/MultiAcePro/issues).

**Later versions.** The installer refuses firmware 2.3 and later and changes nothing, because the replaced files could stop the printer from starting. The option `--yes` does not change that. Do not accept such an update on the printer's screen until a release of MultiAce Pro supports it.

## Stock or Extended Firmware

Both work. You do not need the Extended Firmware for MultiAce Pro.

The [Extended Firmware by paxx12](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware) is a free community firmware that is built on Snapmaker's own. It adds remote access to the screen, more camera functions and other settings under `http://PRINTER-IP/firmware-config/`. Snapmaker does not support it.

Use a normal release such as [2.1.2-paxx12-25](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware/releases/tag/v2.1.2-paxx12-25). Its file is `U1_extended_2.1.2-paxx12-25_upgrade.bin`, with this SHA-256 checksum:

```text
0191376d47f87185faea9fadcdb880c6f8a26d148432328dd8ef607202879ec8
```

Some development builds of the Extended Firmware and some firmware images of the multiACE project already contain multiACE and manage it themselves. The installer of MultiAce Pro stops on them. See [multiACE belongs to the firmware](TROUBLESHOOTING.md#multiace-belongs-to-the-paxx-extended-firmware).

## Our touchscreen pages

The touchscreen pages are an extra. MultiAce Pro works without them.

They need the Extended Firmware, because only it can start another program on the screen. They also open pages of Snapmaker's own program by touching the places where a finger would touch, so every version of that program has to be tried first. The installer checks this and leaves the screen alone when the version is unknown. `--check` shows what is installed.

| Extended Firmware | Tested |
|---|---|
| 2.0.0-paxx12-24 | an earlier build on our printer, this build on a computer with a simulated screen |
| 2.1.2-paxx12-25 | this build on our printer |
| others | not tested, the installer leaves the screen alone |

After an update of the printer's firmware, run the install line again. If the new firmware brings a version of Snapmaker's program that our pages do not know, Snapmaker's own screen runs until a release fits.

## Before you update the printer's firmware

A firmware update replaces or removes the program files of MultiAce Pro. After it, Klipper may report an error until MultiAce Pro is installed again or removed completely. There are two ways.

**Way 1, the one the author of multiACE recommends: remove, update, install.**

1. Check in the table above that the new version is supported.
2. Unload all toolheads.
3. Remove MultiAce Pro with the option `--uninstall`, see the [README](../README.md#go-back-or-uninstall). This also removes your settings and slot labels; the spool list and your own tag formats stay. Write down what you need, such as the tube lengths.
4. Update the firmware as shown below.
5. Switch Root Access on again if needed and run the install line.

**Way 2: update, then run the install line again.** Settings in `printer_data` stay on the printer during a firmware update, and the installer carries them over. We did this once on our printer, from 2.0.0-paxx12-24 to 2.1.2-paxx12-25, and the spools, slots and settings were kept. The Wi-Fi password had to be entered again on the screen. If Klipper does not start after this way, use the uninstall option and install again.

In both cases:

- Do not unpack a backup from before the firmware update as a whole. It contains Klipper files of the old firmware.
- After the update, the printer may ask for the Wi-Fi password.
- Your computer may refuse the SSH connection because the printer has a new key. See [SSH does not connect](TROUBLESHOOTING.md#ssh-does-not-connect).

## Install a firmware file from a USB stick

This works for Snapmaker's files and for the Extended Firmware. Snapmaker lists its versions in the [release notes](https://wiki.snapmaker.com/en/snapmaker_u1/firmware/release_notes) and describes the update in its [guide](https://wiki.snapmaker.com/en/snapmaker_u1/firmware_update_procedure).

1. Download the `.bin` file and compare its checksum, if one is given.
2. Format a USB stick as FAT32 and copy the file to its top level, not into a folder.
3. Put the stick into the printer.
4. On the screen, open **Settings**, **About**, **Firmware Version** and tap **Local Update**.
5. Choose the file and tap **Confirm**.
6. Wait until the printer has restarted by itself. **Never cut the power during this time.**

To compare the checksum on your computer:

| System | Command |
|---|---|
| Windows (PowerShell) | `Get-FileHash FILE.bin` |
| Mac | `shasum -a 256 FILE.bin` |
| Linux | `sha256sum FILE.bin` |

Firmware changes are at your own risk. A failed update can leave the printer unusable until it is recovered.
