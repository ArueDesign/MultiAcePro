# Licences of the MultiAce Pro screen

The program is a changed version of [HelixScreen](https://github.com/prestonbrown/helixscreen),
copyright (C) 2025-2026 356C LLC and contributors, and is published under the
GNU General Public License, version 3 or later, with the additional permissions
in LICENSE-EXCEPTIONS.md. The changes were made from 24 December 2026 on,
copyright (C) 2026 ARUÉ Design, under the same licence. It is not the original,
and its authors are not responsible for it. There is no warranty.

The full source: https://github.com/ArueDesign/MultiAcePro, folder `screen`.

| Part | Where | Licence |
|---|---|---|
| HelixScreen, with changes | `bin/helix-screen`, `ui_xml`, `assets/config`, `assets/filaments.json` | GPL-3.0-or-later |
| `stockshim.so` | `bin` | GPL-3.0-or-later, written for this project |
| Archivo typeface | inside the program | SIL OFL 1.1, `third_party/OFL-Archivo.txt` |
| Noto Sans, Noto Sans CJK, Source Code Pro | inside the program, `assets/fonts` | SIL OFL 1.1 |
| Material Design Icons | inside the program | Apache-2.0 |
| Icons of the pages | inside the program | drawn for this project, GPL-3.0-or-later |
| Pictures of the filament box and the spools | `assets/images/multiace` | made for this project with an image generator, then edited; see below |
| Small drawing of the tool path at the nozzle, picture of the 3DBenchy | `assets/images/toolheads`, `assets/images` | from HelixScreen, under its licence; its `COPYRIGHT` names no other source for them |
| LVGL and the libraries in it | inside the program | MIT and others, `third_party/lvgl*.txt` |
| libhv, nlohmann/json, spdlog, fmt, Lua, glm, libyuv, libjpeg-turbo, helix-xml, lv_markdown, quirc, stb, miniz tinfl, minilzo, monocypher, mldsa-native, slhdsa-c, mdns, wpa_supplicant client, libnl | inside the program | see `third_party` |
| Time zone data (IANA) | `assets/zoneinfo` | public domain |

glibc, OpenSSL, zlib, libdrm and ALSA are not part of the package. The program
uses the copies that are on the printer.

COPYRIGHT is the unchanged list of HelixScreen. It also names parts that are not
in this package, such as its sounds, printer photos and the pictures of other
filament systems.

## Pictures of the machine

The pictures in `assets/images/multiace` are the ones of the MultiAce Pro web
page. The generator was given product pictures as a visual reference. The results
are not photos by Snapmaker or Anycubic. The designs of the products belong to
their makers. As far as we hold rights in these pictures, they are published
under the licence of this project.

## Not in the package

The package holds no file of Snapmaker. It starts the screen program that is
already on the printer and shows its pages.

"Snapmaker", "Anycubic" and "Bambu Lab" are names of their owners. This project
is not made, supported or approved by them.
