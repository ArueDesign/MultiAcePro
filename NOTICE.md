# Notices

MultiAce Pro is free software under the GNU General Public License, version 3. The full text is in [LICENSE](LICENSE). The source code is at <https://github.com/ArueDesign/MultiAcePro>.

There is no warranty, to the extent permitted by law. See sections 15 and 16 of the licence.

## A changed version of multiACE

MultiAce Pro is a modified version of [multiACE](https://github.com/decay71/multiACE), copyright (c) 2026 decay71 and contributors, GPL-3.0. It is not the original, and decay71 is not responsible for it. The first commit of the repository is the unchanged original 2.00, and multiACE 2.01.1 was merged later, so every change can be seen in the history.

Files changed or added in December 2026, relative to the folder `multiace`:

| Changed |
|---|
| `VERSION` |
| `config/extended/ace.cfg` |
| `docs/ACE2_FLASH.md` |
| `i18n/de.json` |
| `i18n/en.json` |
| `i18n/tr.json` |
| `i18n/zh.json` |
| `install_multiace.sh` |
| `uninstall_multiace.sh` |
| `klipper/extras/ace.py` |
| `klipper/extras/ace_gen1_tunnel.py` |
| `klipper/extras/ace_protocol_ace2k.py` |
| `klipper/extras/ace_protocol_cfs.py` |
| `klipper/extras/ace_protocol_v1.py` |
| `klipper/extras/ace_protocol_v2.py` |
| `klipper/extras/ace_rc522.py` |
| `klipper/extras/ace_settings.py` |
| `klipper/extras/ace_spool.py` |
| `klipper/extras/ace_unit.py` |
| `klipper/kinematics/extruder_ace.py` (from multiACE 2.01.1) |
| `managed/` |
| `tools/git-hooks/post-commit` |
| `tools/multiace_update.sh` |
| `web/README.md` |
| `web/backend/main.py` |
| `web/deploy/multiace-web.nginx.conf` |
| `web/frontend/app.js` |
| `web/frontend/index.html` |
| `web/frontend/manifest.webmanifest` |
| `web/frontend/style-new.css` |
| `web/frontend/style.css` |

| Added |
|---|
| `klipper/extras/ace_tag_formats.py` |
| `klipper/extras/ace_tangle.py` |
| `screen/` (installer of the touchscreen pages, and the changed HelixScreen, see below) |
| `tag_formats/` |
| `tools/ace_firmware.py` |
| `web/backend/acefw_auto.py` |
| `web/backend/filament_extra.json` |
| `web/backend/filament_library.py` |
| `web/backend/filament_library.txt.gz` (data of SpoolmanDB) |
| `web/backend/spoolman_tags.py` |
| `web/backend/tag_formats_store.py` |
| `web/frontend/arue-ui.js` |
| `web/frontend/arue.css` |
| `web/frontend/fonts/` (Archivo) |
| `web/frontend/multiace-pro.svg` and its PNG sizes, in place of `icon.svg` |
| `web/frontend/img/` (pictures of the page) |
| `web/frontend/stage.js` |
| `web/frontend/tags.css` |
| `web/frontend/tags.js` |

The installer, the tests, the build script and the guides in the repository were added as well. When it is installed, multiACE replaces some files of the printer's Klipper with its own versions. The original files are kept on the printer.

## Included parts

| Part | Where | Licence |
|---|---|---|
| multiACE by decay71 and contributors | `multiace/` | GPL-3.0 |
| Klipper extensions, some based on files of Klipper and of Snapmaker's Klipper version | `klipper/` | GPL-3.0 |
| ACE 2 Pro updater, based on the work of hakimio, used in multiACE with permission | `web/backend/ace2_ota.py` | distributed by multiACE under GPL-3.0; hakimio's permission is quoted in the header of the file |
| ACE2-Open patch data and method by Simon-CR | `web/backend/ace2_open_60_patch.json`, `web/backend/ace2_ota.py` | MIT, text below |
| Flasher of ace2k 0.17.1 by tobecwb, unchanged | `web/backend/vendor/ace2k_flash.pyz` | GPL-3.0, [source](https://github.com/tobecwb/ace2k/tree/v0.17.1/firmware/tools/ace2k_flash) |
| SpoolmanDB, filament data of 2026-12-24, shortened to the fields that the page shows | `web/backend/filament_library.txt.gz` | MIT, text below |
| HelixScreen by 356C LLC and contributors, **changed by us in December 2026**: the pages Home and Filament, and Snapmaker's own program for all other pages | `screen/screen.tar.gz` in the release | GPL-3.0-or-later. Source of our changes, the exact version they belong to and the build script: folder [`screen`](screen/README.md) of the repository. Licences of its libraries, fonts and icons: [`screen/LICENSES.md`](screen/LICENSES.md) |
| TigerTag lists of materials, brands and finishes | `tag_formats/data/` | [CC0-1.0](https://github.com/TigerTag-Project/TigerTag-RFID-Guide), public domain |
| Vue 3.4.21 | `web/frontend/vendor/vue.global.prod.js` | MIT, text below |
| Archivo typeface | `web/frontend/fonts/` | SIL Open Font License 1.1, text below |

The tests in the repository contain the content of real filament tags from [OpenRFID](https://github.com/suchmememanyskill/OpenRFID) (GPL-3.0) and from the research of Simon-CR (MIT). They are not part of a release.

Everyone whose work this project uses is named in [CREDITS.md](CREDITS.md).

## No firmware of other makers

This project does not contain or host firmware files of Anycubic, Snapmaker or Bambu Lab. The ACE firmware update prepares its file on the user's own printer, from a file that the user provides or from a public release by Simon-CR.

## Names and trademarks

Snapmaker, Anycubic, Bambu Lab, Creality, Elegoo, QIDI and all other product and company names belong to their owners. They are used only to describe what this software works with. MultiAce Pro is an independent project. It is not affiliated with, endorsed by or supported by any of these companies.

## Licence texts

### ACE2-Open, MIT License

```text
MIT License

Copyright (c) 2026 Simon-CR

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```

### SpoolmanDB, MIT License

```text
MIT License

Copyright (c) 2024 Donkie

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Vue, MIT License

```text
The MIT License (MIT)

Copyright (c) 2018-present, Yuxi (Evan) You and Vue contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

### Archivo, SIL Open Font License 1.1

```text
Copyright 2020 The Archivo Project Authors (https://github.com/Omnibus-Type/Archivo)

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
http://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded, 
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.

```

## Pictures of the machine

The pictures in `multiace/web/frontend/img` were made for this project with an image generator and then edited. The screenshots in `docs/img` show the page with these pictures. The generator was given product pictures as a visual reference. The results are not photos by Snapmaker or Anycubic and carry no logo of theirs. The machines in them follow the look of real products only so that you recognise your own printer; colours, details and proportions differ.

The designs of the products belong to their makers. As far as we hold rights in these pictures, they are published under the licence of this project.

