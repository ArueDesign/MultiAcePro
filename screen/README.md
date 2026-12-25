# The MultiAce Pro screen: source

Own Home and Filament pages for the touchscreen of the Snapmaker U1, for use
with MultiAce Pro. All other pages (Control, Files, Settings, Messages, a
running print in detail) are the ones of Snapmaker's own program, which stays
on the printer unchanged and runs behind this one.

It is a changed [HelixScreen](https://github.com/prestonbrown/helixscreen)
(GPL-3.0-or-later). It is not made or supported by the HelixScreen authors:
please report problems here, not there.

## What is in this folder

| | |
|---|---|
| `BASE` | the exact public version of HelixScreen and of each of its submodules |
| `changes.patch` | the changes to existing files of HelixScreen |
| `files/` | the new files, in their places: the pages are in `files/src/ui/mp` |
| `stockshim.c` | lets Snapmaker's program draw into memory instead of onto the screen |
| `art/`, `tools/icons.json` | the pictures, the typeface and the icons the tables in `files/` are made from |
| `tools/` | `build.sh` builds everything, `pack.sh` makes the archive, `assets.py`, `fonts.py` and `icons.py` remake the tables |
| `tests/` | the tests of `screen.sh`, which installs, checks and removes the screen on the printer. It is in `multiace/screen/` of this repository |
| `LICENSES.md`, `licenses/` | who made what, and under which licence |

## Build

    tools/build.sh

needs git, Docker (about 18 GB of memory for 8 jobs, `J=2` for less), python3
and about 12 GB of space. The first run takes about an hour. It downloads the public
source, checks the versions in `BASE`, adds the changes, compiles for the
printer and writes `dist/screen.tar.gz`, with a copy of `screen.sh` beside it. The tools of the printer come from
Debian 13 at the time of the first run: with other versions of them the program
does the same but is not the same byte for byte.

The tables in `files/` are ready. To change them (Pillow and fonttools needed):

    python3 tools/icons.py build/helixscreen
    python3 tools/assets.py build/helixscreen
    python3 tools/fonts.py build/helixscreen     # after "npm install" there

## Test the installer

    docker run --rm -v "$PWD":/w:ro <Debian arm64 image with busybox and python3> sh /w/tests/screen-test.sh

Run it in this folder. It takes `dist/screen.sh` and `dist/screen.tar.gz`, which
`tools/build.sh` puts there. Without a build:

    mkdir -p dist
    cp ../multiace/screen/screen.sh dist/
    cp <screen.tar.gz of a release> dist/

## How the pages work

- `mp_model.cpp` reads one plain picture of the printer a few times a second.
- `mp_ui.cpp` draws the pages, `mp_kit.cpp` holds their building blocks.
- `mp_art.cpp` draws the filament box and the printer in the colours that are loaded.
- `stock_host.cpp` starts Snapmaker's program, shows its picture 1:1 and passes
  touches on. It opens a page there by touching the places a finger would touch
  on its Home page. That is why `screen.sh` only accepts versions of that
  program that were tried.
- The list of tried programs (`TESTED` in `screen.sh`) goes into the package as
  `known-programs.txt`. When the screen starts beside any other one, for example
  after a firmware update, it takes itself off `/usr/bin/gui` and starts
  Snapmaker's program in its place, at every start, until a version that knows
  the program is installed. `screen.sh status` then says `(off)`.
- To add a firmware: try every page with its program, then add its sha256.
