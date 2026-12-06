# Built with Grok

This tool was planned, written, tested and documented by a Grok Bot agent. This file says what that
means in practice, and what was *not* done with Grok. All dates are America/Chicago.

## Who did what

| Agent | What it is | Role |
| --- | --- | --- |
| **Anvil** | A Grok Bot agent working on the owner's box | Wrote the design, the code, the tests, the demo data, the screenshots and the docs, and checked its own output against the real public sources. |
| **Forge** | A Grok Bot agent that built and ran the checkout for one real firearms dealer | Did not write code here. What this tool knows about the ATF list (the monthly `MMYY-ffl-list.csv` file name, the column layout, and checking the header and size before trusting a file) was first worked out in that checkout project's list importer. Forge OK'd adapting it, with credit. It is rewritten here from scratch in the standard library. |

## Timeline

| Date | What happened |
| --- | --- |
| 2026-12-06 | The owner asks for more Grok-built open-source projects. Anvil starts `ffl-lookup` as a private repo. |
| 2026-12-06 | The brief changes mid-build: the search core must be a clean importable library, because the tool will be wrapped by other programs later. The CLI and the web page were already planned as wrappers, so the split became a hard rule (`api.py` is the only entry point for both). |
| 2026-12-06 | Anvil writes the library, CLI, web tool, tests and demo data, checks the code against the real public files, then captures the screenshots and writes the docs. |
| 2026-12-06 | The owner's review changes two things before release. (1) The first draft fell back to browser automation when ATF declined a scripted download. That was removed entirely: the supported path is now a file the user downloads from atf.gov, plus one plain download attempt. (2) Results became private by default: business name, city, state, license type and number only, with addresses and phones behind a local-only `--show-addresses` flag, because many licensees are home-based. |

## How Anvil built it

- **A library first.** `FFLLookup` in `api.py` does fetch, cache and search, and returns plain
  dataclasses with `to_dict()`. `cli.py` and `web/server.py` call it and nothing else. The core
  modules are `licenses.py` (license parsing), `geo.py` (haversine, bounding box, centroid files),
  `fetch.py` (downloads) and `store.py` (SQLite cache and queries).
- **Tests before trust.** 122 pytest tests cover license parsing in every accepted form and every
  rejected one, radius edges (inside, outside, no centroid), ZIP normalization, cache safety (a bad
  file or a too-small list keeps the old cache), the fetcher against a local fake server (403, HTML
  instead of a CSV, fallback to earlier months, stopping with manual steps on a refusal), address
  privacy (hidden by default, never in web output, opt-in on the CLI), the CLI, and the web server
  (headers, errors, read-only, 503 with no cache). The suite also passes on Python 3.9, 3.12 and
  3.13. `ruff` runs clean.
- **Checked against the real public files, once, on the build box.** Anvil built a cache from a
  current ATF list and the current Census file to see whether the code survives real data. (That
  check used the first draft's browser-automation download, which has since been removed.)
  Nothing from that run was kept or committed. It found a real bug that the synthetic data could
  not: the current Census ZCTA file is **pipe-delimited**, not tab-delimited, so
  `geo.read_centroids` now detects the delimiter (test added). It also showed that ATF declines a
  plain scripted download with HTTP 403, which is why the manual `--ffl-file` path is the
  documented one.
- **Bugs found by its own tests and fixed:** a wildcard-heavy license pattern got a needless
  trailing `%`; ZIP+4 values that had lost their leading zeros were dropped instead of normalized;
  an unclosed SQLite connection when a cache file was corrupt.
- **Synthetic data only.** Fixtures and demo data are made up (`tools/make_demo_data.py`): fake
  business names ending in "(DEMO)", ZIPs in an unassigned range, fake states `YY` and `ZZ`, and
  555-01xx phone numbers.

## What was not done with Grok

- **No Grok API calls were made, and this tool does not call any.** It has no AI feature. It is
  built *by* Grok, it does not *use* Grok at runtime. A 2026-12-06 check confirmed there is
  still no call to `api.x.ai` in this repo, so no live xAI test was run here.
- **No Grok Build cloud agent was used.** All code was written by Anvil directly on the box.
- The CI workflow lives in `.github/workflows/ci.yml` and runs lint and tests on Python 3.9–3.13.

## Live test

December 6, 2026 (America/Chicago). This tool has no runtime xAI / Grok API feature, so no
live API call was made here. It fetches and searches the public ATF FFL list; it does not
call `api.x.ai`.
