# Changelog

## Unreleased

**Packaging (ready for PyPI, not published)**
- Full PyPI metadata: SPDX `MIT` license with the license file, author, classifiers for
  Python 3.9 to 3.13, and project URLs. README images and links are absolute, so the PyPI
  page renders them.
- New `release.yml`: PyPI trusted publishing, manual-only and switched off until the
  maintainer enables it. See [docs/releasing.md](docs/releasing.md).
- CI builds the sdist and wheel, runs `twine check --strict`, and runs the installed wheel
  from a clean venv.

**Removed**
- The unused `web-error.png` screenshot (nothing linked to it).

## 0.2.0 - 2026-12-06

A new-user walkthrough on a clean venv found that the main path was broken for real files. This
release fixes that and makes the tool usable day to day.

### Fixed

- **The current ATF file would not load.** ATF now publishes the complete list as a
  tab-separated `MMYY-ffl-list_complete.txt` (and an `.xlsx`). 0.1 read only comma-separated
  CSV, so the file it told you to download failed with "missing columns". Tab, comma, pipe and
  semicolon files are now detected, and so are `.xlsx` and a `.zip` holding one list.
- Names in Windows-1252 files (`PEÑA`) came out as `PE�A`. The encoding is now detected.
- A pasted license number with en or em dashes, full-width digits or an `FFL#` / `FFL No.` /
  `License:` label was rejected. All of these are now normalized. A letter O typed for a zero
  gets a hint, and a word typed into the license box gets a clear message.
- An empty file, a web error page, a PDF or a binary file got a "missing columns" error. Each now
  gets a message that says what the file is. A folder passed as the file says so.
- A bad list file triggered the Census download before it was rejected. Files are now checked
  first.
- The web API's "no data" error showed the server's cache path. Error messages no longer show
  file paths.
- The `.gitignore` rules only blocked `*-ffl-list.csv`. They now block every ATF file name
  (`*ffl-list*`, `*.xlsx`) and Census files outside the synthetic folders.
- Messages pointed at `ffl-lookup update`, which without `--ffl-file` just hits ATF's block.
  They now point at `ffl-lookup import <file>`, `reindex` or `demo`.
- Grammar in counts ("1 dealers").

### Added

- `ffl-lookup import FILE`: validates the monthly list (format, encoding, column check, rows
  read, loaded, skipped and duplicate, counts by license type and state, sample problems with
  line numbers, warnings for partial, old or misdated lists), builds the index atomically, and
  keeps a copy. Re-importing the same file is a no-op unless `--force`.
- `ffl-lookup validate FILE`: the same checks with no changes.
- `ffl-lookup reindex`: rebuilds from the kept copy, for example after this upgrade.
- Free-text, typo-tolerant search on business name, licensee name and city, with ZIPs and license
  numbers detected in the same box. It's backed by a word and trigram index in the SQLite cache,
  and results have a `score`. CLI: `ffl-lookup search "pretend armry mockford"`. Library:
  `search(query=...)`. It combines with radius, state, type and transfer filters.
- `ffl-lookup license NUMBER` / `FFLLookup.check_license()` / `GET /api/license`: format
  validation with each part explained, a listed/not-listed lookup, and the renewed number when
  only the expiration code differs. `licenses.validate()` is the format check on its own.
- `ffl-lookup demo [--serve]`: loads the bundled synthetic list into a separate folder, so you
  can try everything without downloading.
- Web tool rebuilt: Search, Near a ZIP and Check a license tabs, a license-type filter, a status
  pill with the list month, copy buttons, searches kept in the URL, "show more", empty and
  no-data states, and a phone layout. It still never shows addresses.
- The web server refuses unexpected Host headers on a loopback bind (DNS rebinding) and overlong
  URLs, and warns when bound beyond loopback.
- `status` shows the list month, format and how many dealers have no ZIP centroid.

### Changed

- The cache format is now schema 3. A 0.1 cache reports that it needs `ffl-lookup reindex`.
- The demo data moved from `examples/demo/` into the package (`src/ffl_lookup/demo/`).
- The public `FFLLookup` API is backward compatible: 0.1 calls, arguments, exceptions and
  result-row keys are unchanged, and new fields have defaults.

## 0.1.0 - 2026-12-06

First release.

- Importable library (`FFLLookup`): fetch, cache and search, with no CLI or web code in it.
- Search by ZIP (exact or 3-digit area), by radius from a ZIP, and by license number
  (full, partial, wildcard, sequence-only, or substring), plus name, state and license type.
- Load the monthly ATF list from a file you download (`update --ffl-file`), with one plain
  direct-download attempt and clear manual steps when ATF declines it. Census ZIP centroids are
  downloaded. Nothing is bundled.
- Private by default: business name, city, state, license type and number only. `--show-addresses`
  (local CLI) adds street, ZIP, phone and mailing address. The web tool never shows them.
- SQLite cache with atomic swap and size guards.
- CLI (`search`, `update`, `status`, `serve`) with table, JSON and CSV output.
- Self-hostable web tool and JSON API on the standard library.
