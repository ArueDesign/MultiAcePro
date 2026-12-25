# Contributing

Thank you for helping. You do not need to write code for the first three.

## Hardware reports

We own one Snapmaker U1 and one ACE 2 Pro. If you use something else, a short [hardware report](https://github.com/ArueDesign/MultiAcePro/issues/new?template=hardware_report.yml) tells everyone whether it works.

## Tag formats

A format is one JSON file in `multiace/tag_formats/`. The guide [Add your own tag format](docs/ADD-A-TAG.md) explains it.

- Use the [tag format form](https://github.com/ArueDesign/MultiAcePro/issues/new?template=tag_format.yml), or open a pull request with the file and at least one real tag as test data.
- Replace the UID in the test data with an invented one.
- Only formats that can be read without secret keys are accepted. No copying of tags, and nothing that gets around a signature.

## Translations

The texts of the page are in `multiace/i18n/`, one JSON file per language. Every key of `en.json` should exist in the other files. A missing key is shown in English.

## Code

- **Printer side:** `multiace/klipper/extras/`, Python 3.11, standard library only. This code runs inside Klipper. It must never block it and never move a loaded filament on its own.
- **Server of the page:** `multiace/web/backend/`, FastAPI.
- **Page:** `multiace/web/frontend/`, Vue without a build step. Run `python3 scripts/bump-assets.py` after a change.
- **Try the page without a printer:** `python3 dev/mock.py 8765`, then open `http://127.0.0.1:8765/`.

Run the tests that belong to your change. They need no printer. The commands are in [`.github/workflows/tests.yml`](.github/workflows/tests.yml).

Please say in the pull request what you tested on a real printer and what you did not.

## Changes that belong to multiACE

If something is wrong in the original multiACE as well, please report it [there](https://github.com/decay71/multiACE/issues) first, so that everyone gets the correction. We merge new versions of multiACE.
