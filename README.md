# ffl-lookup

[![CI](https://github.com/rustydingo89/ffl-lookup/actions/workflows/ci.yml/badge.svg)](https://github.com/rustydingo89/ffl-lookup/actions/workflows/ci.yml)

Look up Federal Firearms Licensees in the public **ATF FFL list**: by name or city (typos are
fine), by ZIP, by radius from a ZIP, or by license number. It also checks whether an FFL number
someone sent you is well formed and listed. It's one small Python package with no runtime
dependencies, and it comes with a command-line tool, a local web page and a JSON API.

![Searching by name with typos in the local web tool](https://raw.githubusercontent.com/rustydingo89/ffl-lookup/main/.github/screenshots/web-search.png)

> Every screenshot uses synthetic demo data: fake dealers marked "(DEMO)", fake ZIPs, and fake
> states `YY` and `ZZ`. You load the real ATF list on your own machine. No list data is in this
> repo.

## Why

When you ship a firearm, you have to find a licensed dealer near the buyer and check the FFL
number someone typed into an email. You also want to confirm that the dealer is actually on the
ATF list. ATF publishes that list once a month as a large file with no search. This tool turns
the file into a local index that answers in milliseconds.

- **Free-text search:** `"pretend armry mockford"` finds Pretend Armory in Mockford. It matches
  business name, licensee name and city words, and allows one or two typos per word. A ZIP or a
  license number in the same box works too.
- **By ZIP:** an exact 5-digit ZIP, or the first 3 digits for an area.
- **By radius:** everyone within N miles of a ZIP, nearest first.
- **By license number:** the full `R-DD-CCC-TT-EE-SSSSS` number, any partial form, or the
  number as people paste it (`FFL# 1–57–017–01–7M–12345` with en dashes, spaces or no
  separators).
- **License check:** says whether the number is well formed, what each part means, and whether
  it's listed. When the expiration code is different, it shows the renewed number.
- **Filters:** state, license type, and "can receive transfers".
- **Output:** a readable table, `--json` or `--csv`.
- **Private by default:** results show business name, city, state, license type and number.
  Street addresses and phones stay hidden unless you ask for them locally (see
  [Addresses](#addresses)).
- **Library:** the CLI and the web page are thin wrappers around `FFLLookup`. See
  [docs/LIBRARY.md](https://github.com/rustydingo89/ffl-lookup/blob/main/docs/LIBRARY.md).

## Install

```bash
pip install git+https://github.com/rustydingo89/ffl-lookup
```

Not on PyPI yet; it is packaged and ready (see
[docs/releasing.md](https://github.com/rustydingo89/ffl-lookup/blob/main/docs/releasing.md)).
You can also clone the repo and run `pip install .` from it. It needs Python 3.9 or newer and
has no runtime dependencies. If your shell can't find `ffl-lookup` after installing, use
`python -m ffl_lookup` instead. It takes the same arguments.

## Try it first with made-up data

```bash
ffl-lookup demo --serve          # builds a demo cache, then serves http://127.0.0.1:8787
```

`demo` loads 140 fake dealers that ship with the package. They go into their own folder
(`<cache>/demo`), so your real cache is never touched. The command prints example searches you
can paste.

## Load the real ATF list

ATF blocks scripted downloads, so you download the file yourself. It takes one minute a month.

1. In your browser, open ATF's
   [Complete Federal Firearms Listings](https://www.atf.gov/firearms/listing-federal-firearms-licensees/complete)
   page. It's linked from the
   [Federal Firearms Listings](https://www.atf.gov/firearms/tools-and-services-firearms-industry/federal-firearms-listings)
   page. Download the newest **Complete Listing (.txt)**, a file named like
   `1226-ffl-list_complete.txt`. The `.xlsx` version works too.
2. Check it (optional) and import it:

```bash
ffl-lookup validate ~/Downloads/1226-ffl-list_complete.txt    # optional; changes nothing
ffl-lookup import ~/Downloads/1226-ffl-list_complete.txt
```

Here is the same import run on the demo list saved as a tab-separated `.txt`:

```console
$ ffl-lookup import 1226-ffl-list_complete.txt
Building the cache...
Loaded 140 dealers from 1226-ffl-list_complete.txt and 100 ZIP centroids (demo-zcta.txt).
Format:   tab, utf-8, list 2026-12
Rows:     140 read, 140 loaded, 0 skipped, 0 duplicate
Types:    01: 85, 02: 11, 03: 16, 07: 14, 09: 14
States:   2
warning: Only 140 licensees: this looks like a partial or single-state list, not the complete monthly list.
```

`import` accepts every format ATF has used:

| File | Format |
| --- | --- |
| `MMYY-ffl-list_complete.txt` | tab separated (the current monthly file) |
| `MMYY-ffl-list_complete.xlsx` | Excel; read with the standard library, and leading zeros are restored |
| `MMYY-ffl-list.csv` | comma separated (older files and most re-exports) |
| a single state's list, or a `.zip` holding one list | same as above |

Here's what `import` checks before it replaces anything:

- **Format:** it detects the delimiter, the encoding (UTF-8, with or without a BOM, else
  Windows-1252, so accented names survive) and Excel files.
- **Columns:** all six license-number columns are required. Headers like `Lic Regn` or
  `lic_regn` are fine. A missing column gets a plain-English error that lists what the file has.
- **Rows:** rows with a blank or malformed license number are skipped and counted, with line
  numbers. Duplicate license numbers are dropped and counted.
- **Sanity warnings:** it warns about a partial or single-state list, a list several months old,
  a date in the file name that's in the future, and a high share of unreadable rows.
- **Wrong files:** an empty file, a web error page, a PDF (the "FFL types by state" summary),
  a binary file or a folder are refused with a message that says what the file actually is.
- **Safety:** the new index is built in a temporary file and swapped in atomically. If anything
  fails, your current cache stays as it was. Importing the exact same file again does nothing
  (use `--force` to rebuild).

The first import also downloads the U.S. Census ZIP-centroid file (about 1 MB), which is reused
for a year. You can pass `--zcta-file` to stay fully offline. The last imported list is kept in
`<cache>/raw/`, so `ffl-lookup reindex` can rebuild the index after an upgrade without the
original download.

Each month, download the new list and run `import` again.

## Use

```console
$ ffl-lookup search "pretend armry mockfrd" --limit 2
9-01-077-03-3J-00091  [03]
  Pretend Armory 91 (DEMO)
  Mockford, YY
9-02-037-01-9D-00135  [01]
  Pretend Armory 135 (DEMO)
  Testburg, ZZ

2 shown of 47 (raise --limit to see more).
note: Name and city matches allow small typos; best matches first.
note: Addresses and phone numbers are hidden (see --show-addresses). ...
```

(Every example output in this README comes from the demo data.)

```bash
ffl-lookup search "acme arms"                         # name words, typos OK, best first
ffl-lookup search "springfield"                       # a city
ffl-lookup search "arms 90210"                        # name words in one ZIP
ffl-lookup search arms --zip 90210 --radius 25        # name words near a ZIP, nearest first
ffl-lookup search --zip 90210                         # exact ZIP
ffl-lookup search --zip 902                           # first 3 digits: a whole area
ffl-lookup search --zip 90210 --radius 50 --transfer-capable --limit 100
ffl-lookup search --license 1-57-017-01-7M-12345      # full number
ffl-lookup search --license 1-57                      # everyone in region 1, district 57
ffl-lookup search --license 1-XX-017-01               # X, XX, XXX or * for parts you don't know
ffl-lookup search --license 12345                     # 5 digits alone: the sequence number
ffl-lookup search --license 7M-12 --contains          # any substring of the number
ffl-lookup search --zip 90210 --radius 25 --state CA --type 01 --type 02
ffl-lookup search --zip 90210 --radius 25 --json      # clean JSON on stdout
ffl-lookup search --zip 90210 --radius 25 --csv > nearby.csv
ffl-lookup search --license 1-57-017-01-7M-12345 --show-addresses   # local use only
ffl-lookup license "FFL# 1-57-017-01-7M-12345"        # check a number someone sent you
ffl-lookup status                                     # what is loaded, and how old
```

### Checking a license number

```console
$ ffl-lookup license 9-04-052-01-9Z-00001
9-04-052-01-9Z-00001  well formed
  region 9, district 04, county 052, type 01 (Dealer in firearms (other than destructive devices)), expiration code 9Z, sequence 00001
  Not in the loaded list. The same license with a different expiration code is listed below; the dealer may have renewed.
    9-04-052-01-3C-00001  Example Tactical 1 (DEMO), Mockford, YY
```

"Well formed" means six parts with the right widths, a region from 1 to 9 and a known license
type. It doesn't mean the license is current. That's why the command also looks the number up
in the list you loaded. Exit codes: `0` listed (or format OK with no list loaded), `1` not
listed, `2` not a valid number.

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

All of these are accepted: dashes (including en and em dashes pasted from documents), spaces,
dots, no separator at all (`15701701 7M12345`), and labels like `FFL#`, `FFL No.` or
`License:`. With dashes you can give just the leading parts, and the last part can be cut short.
Unknown parts can be `X`, `XX`, `XXX` or `*`. Five digits alone are read as a sequence number.
Anything that can't be a license number gets a plain-English error, such as
`Part 2 ('O1') should be digits. (Is that a letter O instead of a zero?)`.

License types: `01` dealer, `02` pawnbroker, `03` collector of curios and relics, `06`
ammunition manufacturer, `07` firearms manufacturer, `08` importer, `09` destructive-device
dealer, `10` destructive-device manufacturer, `11` destructive-device importer.
`--transfer-capable` keeps `01, 02, 07, 08, 09, 10, 11`.

Search exit codes: `0` found something, `1` no matches, `2` bad input or no data.

### Addresses

By default every result carries only the **business name, city, state, license type and license
number**, plus distance for a radius search and a `score` for a free-text search. When ATF lists
no business name, the name on the license is shown instead.

Many licensees are home-based, so a premise address is often someone's house. Street, ZIP, phone
and mailing address are shown only when you pass `--show-addresses` to a local CLI search. The
web tool has no such option, and its API never returns those fields. Don't publish or host
`--show-addresses` output.

### JSON

```json
{
  "query": {"zip": "00144", "radius_mi": 15.0, "limit": 25},
  "count": 5, "total": 5, "truncated": false,
  "results": [
    {"license": "9-01-077-03-3J-00091", "license_type": "03",
     "license_type_name": "Collector of curios and relics",
     "business_name": "Pretend Armory 91 (DEMO)", "city": "Mockford", "state": "YY",
     "distance_mi": 0.0}
  ],
  "addresses_included": false,
  "data": {"ready": true, "source": "1226-ffl-list_complete.txt", "list_code": "1226",
           "list_month": "2026-12", "built_at": "2026-12-06T18:54:53Z", "age_days": 0.0,
           "stale": false, "dealer_count": 140, "zip_count": 100, "...": "..."},
  "notes": ["Distances are ZIP-centroid estimates.",
            "Addresses and phone numbers are hidden by default. ..."],
  "disclaimer": "Source: ATF Federal Firearms Listings (public). ..."
}
```

Free-text results also carry `"score"`. It's 1.0 when every word matched exactly, and lower for
prefix and typo matches. With `--show-addresses`, each result also has `licensee_name`,
`street`, `zip`, `phone`, `mail_street`, `mail_city`, `mail_state`, `mail_zip`, `lat` and `lon`.

## Web tool

```bash
ffl-lookup serve                     # http://127.0.0.1:8787
ffl-lookup serve --port 8082         # another port
```

It's a single page with three tabs:

- **Search:** one box for a name, city, ZIP or license number.
- **Near a ZIP:** a radius search with an optional name filter.
- **Check a license:** shows each part of the number and whether it's listed.

Every search can also be narrowed by state, license type and "can receive transfers". The page
works on a phone and follows dark mode. Results have a copy button for each license number and
can be downloaded as JSON or CSV. Searches are kept in the URL, so you can bookmark them and the
back button works. When no list is loaded, the page says how to load one.

| Near a ZIP | Check a license | Phone, dark mode |
| --- | --- | --- |
| ![Radius search](https://raw.githubusercontent.com/rustydingo89/ffl-lookup/main/.github/screenshots/web-radius.png) | ![License check](https://raw.githubusercontent.com/rustydingo89/ffl-lookup/main/.github/screenshots/web-license.png) | ![Mobile](https://raw.githubusercontent.com/rustydingo89/ffl-lookup/main/.github/screenshots/web-mobile.png) |

The same server answers:

| Route | What |
| --- | --- |
| `GET /api/search?q=&zip=&radius=&license=&name=&state=&type=&transfer=1&limit=` | JSON, same shape as the CLI |
| `GET /api/license?number=` | the license check, public fields only |
| `GET /api/status` | cache info, with no file paths |
| `GET /healthz` | `ok` |

It never returns street addresses, ZIPs or phone numbers, and no query parameter turns them on.
It uses only the standard library and is read-only: every other method returns 405. It binds to
`127.0.0.1` by default, and on a loopback bind it answers only to `localhost` and `127.0.0.1`
host names, which blocks DNS-rebinding tricks. It sends a strict Content-Security-Policy, and
its error messages never show server file paths. The page builds results with `textContent`,
never `innerHTML`.

There is no login. If you bind it beyond your machine (`--host 0.0.0.0`), it prints a warning.
Put it behind a reverse proxy with TLS and whatever auth you need.

## Updating and the cache

| Command | What it does |
| --- | --- |
| `ffl-lookup validate FILE` | Checks a list file and prints the report. Changes nothing. |
| `ffl-lookup import FILE` | Validates, builds the index, swaps it in, and keeps a copy of the list. |
| `ffl-lookup reindex` | Rebuilds the index from the kept copy, for example after an upgrade. |
| `ffl-lookup status` | Shows which list is loaded, its month, counts and age. |
| `ffl-lookup update --ffl-file FILE` | The 0.1 spelling of `import`. It still works. |

The cache lives in `$FFL_LOOKUP_HOME`, else `~/.cache/ffl-lookup`. Override it per command with
`--data-dir`. It is one SQLite file plus `raw/`, which holds the last two imported lists and the
Census file.

**Upgrading from 0.1:** the cache format changed, because it now includes the fuzzy-search
index. Run `ffl-lookup reindex`. If 0.1 never kept a copy of your list, import the file again.

Run without `--ffl-file`, `update` makes one plain, direct download attempt for the last three
months. ATF's site usually declines scripted downloads. When it does, `update` stops, keeps your
current cache, and prints the manual steps above. It does not retry through other means.

## Things to know

- **Distances are estimates.** Dealers are placed at the centroid of their ZIP, and so is your
  search point. That's fine for "within 25 miles" and wrong for driving directions.
- **The ATF list does not show SOT or NFA status.** Confirm a license with the dealer before you
  ship anything.
- A few dealers have a ZIP with no centroid (PO box ZIPs, new ZIPs). They are found by name, ZIP
  or license, not by radius. `import` and `status` tell you how many.
- This is a search tool for a public list. It isn't legal or compliance advice, and it isn't
  affiliated with ATF.

## Development

```bash
pip install -e '.[dev]'
ruff check . && ruff format --check .
pytest
```

The tests use only synthetic fixtures (`tests/fixtures/`, `src/ffl_lookup/demo/`), files they
generate on the fly (tab, cp1252, `.xlsx` and `.zip` versions of the fixture), and a throw-away
local HTTP server, so they never touch atf.gov. `tools/make_demo_data.py` regenerates the demo
data, and `tools/make_screenshots.py` captures the screenshots. CI runs ruff and pytest on
Python 3.9 to 3.13 ([`.github/workflows/ci.yml`](https://github.com/rustydingo89/ffl-lookup/blob/main/.github/workflows/ci.yml)).

## Roadmap

What's next, and what shipped each week: [ROADMAP.md](https://github.com/rustydingo89/ffl-lookup/blob/main/ROADMAP.md). Fixes and features land weekly with tests.

## Credits

Built with Grok: see [BUILT-WITH-GROK.md](https://github.com/rustydingo89/ffl-lookup/blob/main/BUILT-WITH-GROK.md).

## License

MIT. See [LICENSE](https://github.com/rustydingo89/ffl-lookup/blob/main/LICENSE).
