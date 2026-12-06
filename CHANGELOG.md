# Changelog

## 0.1.0 - 2026-12-06

First release.

- Importable library (`FFLLookup`): fetch, cache and search, with no CLI or web code in it.
- Search by ZIP (exact or 3-digit area), by radius from a ZIP, and by license number
  (full, partial, wildcard, sequence-only, or substring), plus name, state and license type.
- Fetcher for the monthly ATF list and the Census ZCTA Gazetteer. Nothing is bundled.
- SQLite cache with atomic swap and size guards.
- CLI (`search`, `update`, `status`, `serve`) with table, JSON and CSV output.
- Self-hostable web tool and JSON API on the standard library.
