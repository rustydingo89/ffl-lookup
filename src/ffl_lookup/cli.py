"""Command-line front end. All real work happens in :mod:`ffl_lookup.api`."""

from __future__ import annotations

import argparse
import csv
import json
import sys

from . import __version__
from .api import (
    ADDRESS_FIELDS,
    PUBLIC_FIELDS,
    FetchError,
    FFLLookup,
    LookupInputError,
    SearchResult,
    StoreError,
)

ADDRESS_HELP = (
    "include street, ZIP, phone and mailing address (local use only; many licensees are "
    "home-based, so do not publish or host this output)"
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ffl-lookup",
        description="Search the public ATF FFL list by ZIP, radius or license number.",
    )
    p.add_argument("--version", action="version", version=f"ffl-lookup {__version__}")
    p.add_argument(
        "--data-dir",
        help="where the cache lives (default: $FFL_LOOKUP_HOME or ~/.cache/ffl-lookup)",
    )
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser(
        "search",
        help="find dealers",
        description=(
            "Find dealers. Type a name, city, ZIP or license number as free text, "
            "or use the flags. Free text forgives small typos."
        ),
    )
    s.add_argument(
        "text",
        nargs="*",
        help='free text: name or city words, a ZIP, or a license number (e.g. "acme arms dallas")',
    )
    s.add_argument("--zip", help="5-digit ZIP, or the first 3 digits for an area")
    s.add_argument("--radius", type=float, metavar="MILES", help="with --zip: dealers within MILES")
    s.add_argument("--license", help="full or partial license number, e.g. 1-57-017-01-7M-12345")
    s.add_argument(
        "--contains", action="store_true", help="treat --license as a substring of the number"
    )
    s.add_argument("--name", help="part of the licensee or business name")
    s.add_argument("--state", help="2-letter state code")
    s.add_argument(
        "--type",
        dest="types",
        action="append",
        metavar="CODE",
        help="license type code, e.g. 01 (repeatable)",
    )
    s.add_argument(
        "--transfer-capable",
        action="store_true",
        help="only license types that can receive a shipped transfer",
    )
    s.add_argument("--limit", type=int, default=25, help="max results (default 25, max 500)")
    s.add_argument("--show-addresses", action="store_true", help=ADDRESS_HELP)
    fmt = s.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="print JSON")
    fmt.add_argument("--csv", action="store_true", help="print CSV")
    s.add_argument("--no-update-hint", action="store_true", help=argparse.SUPPRESS)

    im = sub.add_parser(
        "import",
        help="import the monthly ATF list you downloaded (txt, csv, xlsx or zip)",
        description=(
            "Check and import the monthly FFL list you downloaded from the ATF Federal "
            "Firearms Listings page, then build the local search index. The current cache "
            "stays in place if anything is wrong with the file."
        ),
    )
    im.add_argument("file", help="the list file, e.g. ~/Downloads/0126-ffl-list_complete.txt")
    im.add_argument("--zcta-file", help="use this local Census ZCTA Gazetteer (.txt or .zip)")
    im.add_argument("--force", action="store_true", help="rebuild even if this file is loaded")
    im.add_argument("--min-rows", type=int, help="refuse a list smaller than this")
    im.add_argument("--json", action="store_true", help="print the import report as JSON")

    va = sub.add_parser(
        "validate",
        help="check a downloaded list file without importing it",
        description="Check a list file: format, columns and row statistics. Changes nothing.",
    )
    va.add_argument("file")
    va.add_argument("--json", action="store_true")

    li = sub.add_parser(
        "license",
        help="check one FFL number and look it up",
        description="Check that an FFL number is well formed and whether it is in the list.",
    )
    li.add_argument("number", nargs="+", help="e.g. 1-57-017-01-7M-12345")
    li.add_argument("--json", action="store_true")

    ri = sub.add_parser(
        "reindex",
        help="rebuild the cache from the last imported list (after an upgrade)",
    )
    ri.add_argument("--zcta-file", help="use this local Census ZCTA Gazetteer (.txt or .zip)")
    ri.add_argument("--json", action="store_true")

    de = sub.add_parser(
        "demo",
        help="load made-up demo data into a separate cache and try it",
        description=(
            "Build a cache from the synthetic demo list shipped with the package (fake "
            "dealers, fake ZIPs, fake states YY and ZZ). It goes in its own folder and "
            "never touches your real cache."
        ),
    )
    de.add_argument("--serve", action="store_true", help="then start the web tool on it")
    de.add_argument("--host", default="127.0.0.1")
    de.add_argument("--port", type=int, default=8787)

    u = sub.add_parser(
        "update",
        help="build the cache (same as import with --ffl-file; tries a download without it)",
    )
    u.add_argument("--ffl-file", help="use this local ATF CSV instead of downloading")
    u.add_argument("--zcta-file", help="use this local Census ZCTA Gazetteer (.txt or .zip)")
    u.add_argument(
        "--max-age",
        type=float,
        metavar="DAYS",
        help="do nothing if the cache is newer than DAYS (handy in cron)",
    )
    u.add_argument("--min-rows", type=int, help="refuse a list smaller than this")
    u.add_argument("--json", action="store_true")

    st = sub.add_parser("status", help="show what is cached")
    st.add_argument("--json", action="store_true")

    sv = sub.add_parser("serve", help="run the small web tool")
    sv.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    sv.add_argument("--port", type=int, default=8787, help="port (default 8787)")
    return p


def _err(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


def _print_table(result: SearchResult, out) -> None:
    if not result.dealers:
        print("No matches.", file=out)
        hint = _no_match_hint(result)
        if hint:
            print(hint, file=out)
        return
    show_dist = any(d.distance_mi is not None for d in result.dealers)
    for d in result.dealers:
        dist = f"  {d.distance_mi:>5.1f} mi" if d.distance_mi is not None else ""
        print(f"{d.license}  [{d.license_type}]{dist}", file=out)
        print(f"  {d.business_name}", file=out)
        if d.addresses_included:
            if d.licensee_name and d.licensee_name.upper() != d.business_name.upper():
                print(f"  ({d.licensee_name})", file=out)
            print(f"  {d.street}, {d.city}, {d.state} {d.zip or ''}  {d.phone}".rstrip(), file=out)
            mail = f"{d.mail_street}, {d.mail_city}, {d.mail_state} {d.mail_zip or ''}".strip()
            if d.mail_street and d.mail_street != d.street:
                print(f"  mail: {mail}", file=out)
        else:
            print(f"  {d.city}, {d.state}", file=out)
    tail = f"{result.count} shown"
    if result.truncated:
        tail += f" of {result.total} (raise --limit to see more)"
    print(f"\n{tail}." + (" Distances are ZIP-centroid estimates." if show_dist else ""), file=out)
    for note in result.notes:
        if not note.startswith("Distances"):
            print(
                f"note: {note.replace('hidden by default', 'hidden (see --show-addresses)')}",
                file=out,
            )


def _no_match_hint(result: SearchResult) -> str:
    q = result.query
    if q.get("radius_mi"):
        return "Try a bigger --radius, or drop the --name/--state/--type filters."
    if q.get("query"):
        return "Try fewer words, or check the spelling of the city."
    if q.get("license"):
        return "Try fewer parts of the number (e.g. just the last 5 digits)."
    if q.get("zip") and len(str(q["zip"])) >= 5:
        return "Try --radius 25 to look around that ZIP."
    return ""


def _print_csv(result: SearchResult, out) -> None:
    show = any(d.addresses_included for d in result.dealers)
    fields = list(PUBLIC_FIELDS) + (list(ADDRESS_FIELDS) if show else [])
    w = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for d in result.dealers:
        w.writerow(d.to_dict())


def run(argv: list, out=None, err=None) -> int:
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    ffl = FFLLookup(args.data_dir)

    try:
        if args.command == "search":
            text = " ".join(args.text).strip() or None
            if text is None and not any(
                [args.zip, args.license, args.name, args.state, args.types, args.transfer_capable]
            ):
                return _err(
                    'Say what to search for, e.g. ffl-lookup search "acme arms", '
                    "--zip 90210 --radius 25, or --license 1-57-017-01-7M-12345."
                )
            result = ffl.search(
                query=text,
                zip=args.zip,
                radius=args.radius,
                license=args.license,
                contains=args.contains,
                name=args.name,
                state=args.state,
                types=args.types,
                transfer_capable=args.transfer_capable,
                limit=args.limit,
                include_addresses=args.show_addresses,
            )
            if args.json:
                json.dump(result.to_dict(), out, indent=2)
                out.write("\n")
            elif args.csv:
                _print_csv(result, out)
            else:
                _print_table(result, out)
            return 0 if result.dealers else 1

        if args.command == "update":
            log = (lambda m: None) if args.json else (lambda m: print(m, file=sys.stderr))
            report = ffl.update(
                ffl_file=args.ffl_file,
                zcta_file=args.zcta_file,
                max_age_days=args.max_age,
                min_rows=args.min_rows,
                log=log,
            )
            if report is None:
                if args.json:
                    json.dump({"updated": False}, out)
                    out.write("\n")
                return 0
            return _print_update(report, args.json, out)

        if args.command == "import":
            log = (lambda m: None) if args.json else (lambda m: print(m, file=sys.stderr))
            report = ffl.import_list(
                args.file,
                zcta_file=args.zcta_file,
                force=args.force,
                min_rows=args.min_rows,
                log=log,
            )
            return _print_update(report, args.json, out)

        if args.command == "validate":
            rep = ffl.validate_list(args.file)
            if args.json:
                json.dump(rep.to_dict(), out, indent=2)
                out.write("\n")
            else:
                _print_import_report(rep.to_dict(), out)
            return 0 if rep.ok else 1

        if args.command == "license":
            res = ffl.check_license(" ".join(args.number))
            if args.json:
                json.dump(res, out, indent=2)
                out.write("\n")
            else:
                _print_license(res, out)
            if not res["check"]["valid"]:
                return 2
            return 1 if res["found"] is False else 0

        if args.command == "reindex":
            log = (lambda m: None) if args.json else (lambda m: print(m, file=sys.stderr))
            report = ffl.reindex(zcta_file=args.zcta_file, log=log)
            return _print_update(report, args.json, out)

        if args.command == "demo":
            return _demo(args, out)

        if args.command == "status":
            s = ffl.status()
            if args.json:
                json.dump(s.to_dict(), out, indent=2)
                out.write("\n")
            elif not s.ready:
                print(s.message or f"No data yet at {s.path}.", file=out)
            else:
                month = f", {s.list_month}" if s.list_month else ""
                print(f"Cache:    {s.path}", file=out)
                print(f"Source:   {s.source} (list {s.list_code or 'n/a'}{month})", file=out)
                print(f"Dealers:  {s.dealer_count:,}   ZIP centroids: {s.zip_count:,}", file=out)
                if s.without_location:
                    print(
                        f"No ZIP centroid: {s.without_location:,} (not in radius searches)",
                        file=out,
                    )
                print(f"Built:    {s.built_at} ({s.age_days} days ago)", file=out)
                if s.stale:
                    print(
                        "The cache is stale. Download this month's list from atf.gov and run "
                        "`ffl-lookup import <file>`.",
                        file=out,
                    )
            return 0 if s.ready else 1

        if args.command == "serve":
            from .web.server import serve

            try:
                serve(ffl, args.host, args.port)
            except OSError as exc:
                return _err(f"cannot listen on {args.host}:{args.port}: {exc.strerror or exc}")
            return 0
    except LookupInputError as exc:
        return _err(str(exc))
    except (StoreError, FetchError) as exc:
        return _err(str(exc))
    except KeyboardInterrupt:
        return 130
    return 0


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _print_update(report, as_json: bool, out) -> int:
    if as_json:
        json.dump({"updated": not report.unchanged, **report.to_dict()}, out, indent=2)
        out.write("\n")
        return 0
    if report.unchanged:
        print(
            f"{report.ffl_source} is already loaded ({_plural(report.dealers, 'dealer')}). "
            "Nothing changed; use --force to rebuild anyway.",
            file=out,
        )
        return 0
    print(
        f"Loaded {_plural(report.dealers, 'dealer')} from {report.ffl_source} "
        f"and {_plural(report.zips, 'ZIP centroid')} ({report.zcta_source}).",
        file=out,
    )
    if report.import_report:
        _print_import_stats(report.import_report, out)
    if report.dealers_without_location:
        print(
            f"{_plural(report.dealers_without_location, 'dealer')} without a ZIP centroid "
            "(found by ZIP or license, not by radius).",
            file=out,
        )
    for w in report.warnings:
        print(f"warning: {w}", file=out)
    return 0


def _print_import_stats(rep: dict, out) -> None:
    fmt = rep.get("format", "")
    enc = f", {rep['encoding']}" if rep.get("encoding") else ""
    month = f", list {rep['list_month']}" if rep.get("list_month") else ""
    print(f"Format:   {fmt}{enc}{month}", file=out)
    skipped = rep.get("rows_skipped", 0)
    dups = rep.get("duplicates", 0)
    print(
        f"Rows:     {rep.get('rows_read', 0):,} read, {rep.get('rows_loaded', 0):,} loaded, "
        f"{skipped:,} skipped, {dups:,} duplicate",
        file=out,
    )
    for reason, n in (rep.get("skipped_reasons") or {}).items():
        print(f"          {n:,} skipped: {reason}", file=out)
    types = rep.get("by_type") or {}
    if types:
        print("Types:    " + ", ".join(f"{t}: {n:,}" for t, n in types.items()), file=out)
    states = rep.get("by_state") or {}
    if states:
        print(f"States:   {len(states)}", file=out)


def _print_import_report(rep: dict, out) -> None:
    verdict = "looks like the ATF FFL list" if rep["ok"] else "has problems"
    print(f"{rep['file']} {verdict}.", file=out)
    print(f"Size:     {rep['size_bytes']:,} bytes  sha256 {rep['sha256'][:16]}...", file=out)
    _print_import_stats(rep, out)
    for p in rep.get("sample_problems") or []:
        print(f"  line {p['line']}: {p['reason']}", file=out)
    for w in rep.get("warnings") or []:
        print(f"warning: {w}", file=out)
    if rep["ok"]:
        print(f"Import it with: ffl-lookup import {rep['file']}", file=out)


def _print_license(res: dict, out) -> None:
    check = res["check"]
    if not check["valid"]:
        print(f"Not a valid FFL number: {check['input']}", file=out)
        for p in check["problems"]:
            print(f"  {p}", file=out)
        return
    parts = check["parts"]
    print(f"{check['normalized']}  well formed", file=out)
    print(
        f"  region {parts['region']}, district {parts['district']}, county {parts['county']}, "
        f"type {parts['license_type']} ({check['license_type_name']}), "
        f"expiration code {parts['expiration_code']}, sequence {parts['sequence']}",
        file=out,
    )
    if not check["transfer_capable"]:
        print("  This license type does not normally receive shipped transfers.", file=out)
    if res["found"] is None:
        print(f"  {res.get('note', '')}", file=out)
    elif res["found"]:
        d = res["listing"]
        print(f"  Listed: {d['business_name']}, {d['city']}, {d['state']}", file=out)
    else:
        print(f"  {res.get('note', 'Not in the loaded list.')}", file=out)
        for d in res.get("matches") or []:
            print(f"    {d['license']}  {d['business_name']}, {d['city']}, {d['state']}", file=out)
    data = res.get("data") or {}
    if data.get("list_code") or data.get("source"):
        print(f"  (checked against list {data.get('list_code') or data.get('source')})", file=out)


def _demo(args, out) -> int:
    from importlib import resources

    base = FFLLookup(args.data_dir)
    demo = FFLLookup(base.data_dir / "demo")
    pkg = resources.files("ffl_lookup") / "demo"
    with (
        resources.as_file(pkg / "demo-ffl-list.csv") as ffl_file,
        resources.as_file(pkg / "demo-zcta.txt") as zcta_file,
    ):
        report = demo.update(ffl_file=ffl_file, zcta_file=zcta_file)
    print(
        f"Demo cache ready: {_plural(report.dealers, 'made-up dealer')} in {demo.data_dir}",
        file=out,
    )
    print("Try:", file=out)
    print(f'  ffl-lookup --data-dir "{demo.data_dir}" search "pretend armory"', file=out)
    print(f'  ffl-lookup --data-dir "{demo.data_dir}" search --zip 00144 --radius 15', file=out)
    print(f'  ffl-lookup --data-dir "{demo.data_dir}" license 9-04-052-01-3C-00001', file=out)
    print(f'  ffl-lookup --data-dir "{demo.data_dir}" serve', file=out)
    if args.serve:
        from .web.server import serve

        out.flush()
        try:
            serve(demo, args.host, args.port)
        except OSError as exc:
            return _err(f"cannot listen on {args.host}:{args.port}: {exc.strerror or exc}")
    return 0


def main(argv: list | None = None) -> int:
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except BrokenPipeError:  # e.g. `| head`
        return 0
