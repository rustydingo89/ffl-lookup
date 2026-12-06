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

    s = sub.add_parser("search", help="find dealers", description="Find dealers.")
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

    u = sub.add_parser("update", help="download the ATF list and ZIP centroids, build the cache")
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
    sv.add_argument("--port", type=int, default=8787)
    return p


def _err(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


def _print_table(result: SearchResult, out) -> None:
    if not result.dealers:
        print("No matches.", file=out)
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
            result = ffl.search(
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
            if args.json:
                json.dump({"updated": True, **report.to_dict()}, out, indent=2)
                out.write("\n")
            else:
                print(
                    f"Loaded {report.dealers:,} dealers from {report.ffl_source} "
                    f"and {report.zips:,} ZIP centroids ({report.zcta_source}).",
                    file=out,
                )
                if report.dealers_without_location:
                    print(
                        f"{report.dealers_without_location:,} dealers have no ZIP centroid "
                        "(found by ZIP or license, not by radius).",
                        file=out,
                    )
            return 0

        if args.command == "status":
            s = ffl.status()
            if args.json:
                json.dump(s.to_dict(), out, indent=2)
                out.write("\n")
            elif not s.ready:
                print(f"No data yet at {s.path}. Run `ffl-lookup update`.", file=out)
            else:
                print(f"Cache:    {s.path}", file=out)
                print(f"Source:   {s.source} (list {s.list_code or 'n/a'})", file=out)
                print(f"Dealers:  {s.dealer_count:,}   ZIP centroids: {s.zip_count:,}", file=out)
                print(f"Built:    {s.built_at} ({s.age_days} days ago)", file=out)
                if s.stale:
                    print("The cache is stale. Run `ffl-lookup update`.", file=out)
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


def main(argv: list | None = None) -> int:
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except BrokenPipeError:  # e.g. `| head`
        return 0
