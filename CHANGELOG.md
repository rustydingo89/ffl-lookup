# Changelog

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
