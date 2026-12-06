# Contributing

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
ruff check . && ruff format --check .
pytest
```

Rules for this repo:

- **No real ATF data, ever.** Tests and screenshots use the synthetic files in `tests/fixtures/`
  and `src/ffl_lookup/demo/` (fake names ending in "(DEMO)", fake ZIPs, fake states `YY`/`ZZ`).
  Tests that need other formats (tab, cp1252, `.xlsx`, `.zip`) build them from the fixture at
  run time; don't commit such files.
  Regenerate the demo set with `python tools/make_demo_data.py`.
- Keep the core (`api.py`, `atflist.py`, `fuzzy.py`, `fetch.py`, `store.py`, `licenses.py`,
  `geo.py`) free of CLI and web code. The CLI and web server call `FFLLookup` and nothing else.
- No runtime dependencies, and no browser automation in the package. The ATF list is loaded
  from a file the user downloads (`ffl-lookup import`), plus one plain download attempt.
- Results hide street, ZIP, phone and mailing address unless `include_addresses=True`. The web
  tool must never set it.
- Never commit data files (real ATF lists, caches, Census files). `.gitignore` blocks
  `*ffl-list*`, `*.xlsx`, `*.sqlite` and Census files outside the synthetic folders.
- Keep the public `FFLLookup` API backward compatible: other projects wrap it.
- Add a test with every behavior change.
