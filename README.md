# ffl-lookup

[![CI](https://github.com/rustydingo89/ffl-lookup/actions/workflows/ci.yml/badge.svg)](https://github.com/rustydingo89/ffl-lookup/actions/workflows/ci.yml)

Search the public **ATF FFL list** by ZIP, by radius from a ZIP, or by license number. One small
Python package, no runtime dependencies, with a command-line tool, a self-hostable web page and a
clean JSON API.

![Searching for dealers within 25 miles of a ZIP](.github/screenshots/web-radius.png)

<p align="center"><img src=".github/screenshots/demo-web.gif" alt="Demo of the web tool" width="520"></p>

> The screenshots use synthetic demo data (fake dealers marked "(DEMO)", fake ZIPs, fake states).
> You load the real ATF list on your own machine. No list data is ever in this repo.

## Why

Shipping a firearm to a dealer means finding a licensed FFL near the buyer, checking a license
number somebody typed into an email, or confirming that a dealer's address matches what is on the
ATF list. ATF publishes the list as a big monthly CSV with no search. This tool turns that file into
something you can query in a few milliseconds, on your own machine.

- **By ZIP:** exact 5-digit, or the first 3 digits for an area.
- **By radius:** everyone within N miles of a ZIP, nearest first.
- **By license number:** the full `R-DD-CCC-TT-EE-SSSSS` format, or any partial form.
- **Plus** name, state and license type filters, and a "can receive transfers" switch.
- **Output:** a readable table, `--json`, or `--csv`.
- **Private by default:** results show business name, city, state, license type and number.
  Street addresses and phone numbers stay hidden unless you ask for them locally (see
  [Addresses](#addresses)).
- **Cache:** one SQLite file. Updates are atomic, so a bad download never replaces a good cache.
- **Library:** the search core is importable, with the CLI and web page as thin wrappers.
  See [docs/LIBRARY.md](docs/LIBRARY.md).

## Install

```bash
pip install git+https://github.com/rustydingo89/ffl-lookup   # or: pip install -e . from a clone
```

Python 3.9 or newer. There are no runtime dependencies.

## Load the ATF list

1. Open ATF's [Federal Firearms Listings](https://www.atf.gov/firearms/tools-and-services-firearms-industry/federal-firearms-listings)
   page in your browser and download the newest complete list, a file named like
   `1126-ffl-list.csv` (month and year).
2. Build the cache from it:

```bash
ffl-lookup update --ffl-file ~/Downloads/1126-ffl-list.csv
```

The first run also downloads the ZIP-centroid file from the U.S. Census Bureau (about 1 MB),
which is reused for a year. Repeat step 1 and 2 when ATF posts a new month. See
[Updating](#updating) for the details.

## Use

```console
$ ffl-lookup search --zip 00144 --radius 15 --limit 3
9-01-077-03-3J-00091  [03]    0.0 mi
  Pretend Armory 91 (DEMO)
  Mockford, YY
9-04-052-01-3C-00001  [01]    0.0 mi
  Example Tactical 1 (DEMO)
  Mockford, YY
9-03-016-03-8E-00131  [03]   11.9 mi
  Pretend Sporting Goods 131 (DEMO)
  Sampleton, YY

3 shown of 5 (raise --limit to see more). Distances are ZIP-centroid estimates.
note: Addresses and phone numbers are hidden (see --show-addresses). ...
```

(That output comes from the synthetic demo data.)

```bash
ffl-lookup search --zip 90210                        # exact ZIP
ffl-lookup search --zip 902                          # first 3 digits: a whole area
ffl-lookup search --zip 90210 --radius 25            # within 25 miles, nearest first
ffl-lookup search --zip 90210 --radius 50 --transfer-capable --limit 100
ffl-lookup search --license 1-57-017-01-7M-12345     # full number
ffl-lookup search --license 1-57                     # everyone in region 1, district 57
ffl-lookup search --license 1-57-01                  # last part may be cut short (county 010-019)
ffl-lookup search --license 1-XX-017-01              # X, XX, XXX or * for parts you do not know
ffl-lookup search --license 12345                    # 5 digits alone: the sequence number
ffl-lookup search --license 7M-12 --contains         # any substring of the number
ffl-lookup search --zip 90210 --radius 25 --name arms --state CA --type 01 --type 02
ffl-lookup search --zip 90210 --radius 25 --json     # clean JSON on stdout
ffl-lookup search --zip 90210 --radius 25 --csv > nearby.csv
ffl-lookup search --license 1-57-017-01-7M-12345 --show-addresses   # local use only
ffl-lookup status                                    # what is cached, and how old
```

### License numbers

An FFL number looks like `1-57-017-01-7M-12345`:

| Part | Meaning |
| --- | --- |
| `1` | ATF region |
| `57` | ATF district office |
| `017` | County code |
| `01` | License type |
| `7M` | Expiration code |
| `12345` | Sequence number |

Spaces, dots and no separator at all (`15701701 7M12345`) are all accepted. With dashes you can
give just the leading parts, and the last part can be cut short. Unknown parts can be `X`, `XX`,
`XXX` or `*`. Five digits alone are read as a sequence number. Anything that cannot be a license
number gets a plain-English error, such as `Part 2 should be 2 characters, got '1'`.

License types: `01` dealer, `02` pawnbroker, `06` ammunition manufacturer, `07` firearms
manufacturer, `08` importer, `09` destructive-device dealer, `10` destructive-device manufacturer,
`11` destructive-device importer. `--transfer-capable` keeps `01, 02, 07, 08, 09, 10, 11`.

Exit codes: `0` found something, `1` no matches, `2` bad input or no data.

### Addresses

By default every result carries only the **business name, city, state, license type and license
number** (plus distance for a radius search). When ATF lists no business name, the name on the
license is shown instead.

Many licensees are home-based, so a premise address is often someone's house. Street, ZIP, phone
and mailing address are shown only when you pass `--show-addresses` to a local CLI search. The web
tool has no such option, and the JSON API never returns those fields. Do not publish or host
`--show-addresses` output.

### JSON

```json
{
  "query": {"zip": "00144", "radius_mi": 15.0, "limit": 25},
  "count": 5, "total": 5, "truncated": false,
  "results": [
    {"license": "9-04-052-01-3C-00001", "license_type": "01",
     "license_type_name": "Dealer in firearms (other than destructive devices)",
     "business_name": "Example Tactical 1 (DEMO)", "city": "Mockford", "state": "YY",
     "distance_mi": 0.0}
  ],
  "addresses_included": false,
  "data": {"ready": true, "list_code": "1126", "built_at": "2026-12-06T15:02:57Z",
           "age_days": 0.0, "stale": false, "dealer_count": 140},
  "notes": ["Distances are ZIP-centroid estimates.",
            "Addresses and phone numbers are hidden by default. ..."],
  "disclaimer": "Source: ATF Federal Firearms Listings (public). ..."
}
```

With `--show-addresses` each result also has `licensee_name`, `street`, `zip`, `phone`,
`mail_street`, `mail_city`, `mail_state`, `mail_zip`, `lat` and `lon`.

## Web tool

```bash
ffl-lookup serve                     # http://127.0.0.1:8787
ffl-lookup serve --host 0.0.0.0 --port 8080
```

A single page with three tabs (near a ZIP, exact ZIP, license number), name, state and transfer
filters, and JSON and CSV downloads. The same server answers:

| Route | What |
| --- | --- |
| `GET /api/search?zip=&radius=&license=&name=&state=&type=&transfer=1&limit=` | JSON, same shape as the CLI |
| `GET /api/status` | cache info |
| `GET /healthz` | `ok` |

It shows business name, city, state, license type and number only. It never returns street
addresses, ZIPs or phone numbers, and no query parameter turns them on. It uses only the standard
library, is read-only (every other method returns 405), binds to `127.0.0.1` by default and sends
a strict Content-Security-Policy. The page builds results with
`textContent`, never `innerHTML`. There is no login. If you expose it beyond your machine, put it
behind a reverse proxy with TLS and whatever auth you need.

## Updating

`ffl-lookup update` builds the cache from two public files:

| File | Source | Cadence |
| --- | --- | --- |
| ATF "complete list of FFLs" (`MMYY-ffl-list.csv`) | [atf.gov Federal Firearms Listings](https://www.atf.gov/firearms/tools-and-services-firearms-industry/federal-firearms-listings) | monthly |
| ZIP centroids (ZCTA Gazetteer) | U.S. Census Bureau | yearly |

Both are U.S. government works. **Nothing is bundled in this repo.**

**The ATF list: download it in your browser and pass it with `--ffl-file`.** That is the supported
path:

```bash
ffl-lookup update --ffl-file ~/Downloads/1126-ffl-list.csv
ffl-lookup update --ffl-file 1126-ffl-list.csv --zcta-file 2026_Gaz_zcta_national.zip   # fully offline
```

Run without `--ffl-file`, `update` makes one plain, direct download attempt for this month and the
two before. ATF's site often declines scripted downloads. When it does, `update` stops, keeps your
current cache, and prints the manual steps above. It does not retry through other means.

```bash
ffl-lookup update --max-age 25 --ffl-file ~/Downloads/1226-ffl-list.csv   # no-op if the cache is fresh
```

Safety rails: a file without the expected ATF columns is refused, a direct download under 10,000
dealers is refused, every download is checked and written atomically, and the previous cache stays
in place if anything fails. The cache lives in `$FFL_LOOKUP_HOME`, else `~/.cache/ffl-lookup`
(override per command with `--data-dir`).

## Things to know

- **Distances are estimates.** Dealers are placed at the centroid of their ZIP, and so is your
  search point. That is fine for "within 25 miles" and wrong for driving directions.
- **The ATF list does not show SOT or NFA status.** Confirm a license with the dealer before you
  ship anything.
- A few dealers have a ZIP with no centroid (PO box ZIPs, new ZIPs). They are found by ZIP or
  license, not by radius. `update` tells you how many.
- This is a search tool for a public list. It is not legal or compliance advice, and it is not
  affiliated with ATF.

## Development

```bash
pip install -e '.[dev]'
ruff check . && ruff format --check .
pytest
```

The tests use only synthetic fixtures (`tests/fixtures/`, `examples/demo/`) and a throw-away local
HTTP server, so they never touch atf.gov. `tools/make_demo_data.py` regenerates the demo data and
`tools/make_screenshots.py` captures the screenshots above. The GitHub Actions workflow is at
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

Try it without downloading anything:

```bash
ffl-lookup update --ffl-file examples/demo/0000-ffl-list.csv --zcta-file examples/demo/zcta.txt
ffl-lookup serve
```

## Credits

Built with Grok: see [BUILT-WITH-GROK.md](BUILT-WITH-GROK.md).

## License

MIT. See [LICENSE](LICENSE).
