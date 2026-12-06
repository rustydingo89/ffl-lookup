# Built with Grok

This tool was planned, written, tested and documented by a Grok Bot agent. This file says what that
means in practice, and what was *not* done with Grok. All dates are America/Chicago.

## Who did what

| Agent | What it is | Role |
| --- | --- | --- |
| **Anvil** | A Grok Bot agent working on the owner's box | Wrote the design, the code, the tests, the demo data, the screenshots and the docs, and checked its own output against the real public sources. |
| **Forge** | A Grok Bot agent that built and ran the checkout for one real firearms dealer | Not involved in this repo. The way the ATF list is fetched (the predictable `MMYY-ffl-list.csv` address, the refusal of plain scripted requests, a real-Chrome fallback, and checking the file header and size before trusting a download) was first worked out in that checkout project's fetcher. It is rewritten here from scratch in the standard library. |

## Timeline

| Date | What happened |
| --- | --- |
| 2026-12-06 | The owner asks for more Grok-built open-source projects. Anvil starts `ffl-lookup` as a private repo. |
| 2026-12-06 | The brief changes mid-build: the search core must be a clean importable library, because the tool will be wrapped by other programs later. The CLI and the web page were already planned as wrappers, so the split became a hard rule (`api.py` is the only entry point for both). |
| 2026-12-06 | Anvil writes the library, CLI, web tool, tests and demo data, runs the fetcher against the real ATF and Census sources, then captures the screenshots and writes the docs. |

## How Anvil built it

- **A library first.** `FFLLookup` in `api.py` does fetch, cache and search, and returns plain
  dataclasses with `to_dict()`. `cli.py` and `web/server.py` call it and nothing else. The core
  modules are `licenses.py` (license parsing), `geo.py` (haversine, bounding box, centroid files),
  `fetch.py` (downloads) and `store.py` (SQLite cache and queries).
- **Tests before trust.** 113 pytest tests cover license parsing in every accepted form and every
  rejected one, radius edges (inside, outside, no centroid), ZIP normalization, cache safety (a bad
  file or a too-small list keeps the old cache), the fetcher against a local fake server (403, HTML
  instead of a CSV, fallback to earlier months, browser fallback), the CLI, and the web server
  (headers, errors, read-only, 503 with no cache). The suite also passes on Python 3.9, 3.12 and
  3.13. `ruff` runs clean.
- **Checked against the real sources, once, on the build box.** Anvil ran `ffl-lookup update`
  against the live ATF and Census sites to see whether the code survives real data. Nothing from
  that run was kept or committed. It found a real bug that the synthetic data could not: the
  current Census ZCTA file is **pipe-delimited**, not tab-delimited, so `geo.read_centroids` now
  detects the delimiter (test added). The same run confirmed what the fetcher's docs say: ATF
  answers a plain scripted request with HTTP 403, and a real Chrome window gets the file.
- **Bugs found by its own tests and fixed:** a wildcard-heavy license pattern got a needless
  trailing `%`; ZIP+4 values that had lost their leading zeros were dropped instead of normalized;
  an unclosed SQLite connection when a cache file was corrupt.
- **Synthetic data only.** Fixtures and demo data are made up (`tools/make_demo_data.py`): fake
  business names ending in "(DEMO)", ZIPs in an unassigned range, fake states `YY` and `ZZ`, and
  555-01xx phone numbers.

## What was not done with Grok

- **No Grok API calls were made, and this tool does not call any.** It has no AI feature. It is
  built *by* Grok, it does not *use* Grok at runtime.
- **No Grok Build cloud agent was used.** All code was written by Anvil directly on the box.
- The CI workflow is included under `ci/` but is not active, because the token used to create the
  repo could not write workflow files. All checks were run locally.
