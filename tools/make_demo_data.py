#!/usr/bin/env python3
"""Generate the synthetic demo data in src/ffl_lookup/demo/ (used by `ffl-lookup demo`).

Everything is made up: fake business names ending in "(DEMO)", ZIP codes in the
unassigned 001xx range, state codes YY and ZZ, and 555-01xx phone numbers. The
output is deterministic so it can be committed and diffed.

    python tools/make_demo_data.py
"""

import csv
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "ffl_lookup" / "demo"
ADJ = ["Example", "Sample", "Placeholder", "Testcase", "Mock", "Fictional", "Pretend", "Demo"]
NOUN = ["Arms", "Outfitters", "Gun Works", "Sporting Goods", "Tactical", "Pawn", "Armory", "Supply"]
STREETS = ["Sample St", "Fictional Ave", "Mock Rd", "Test Blvd", "Placeholder Ln", "Demo Way"]
TOWNS = ["Demoville", "Sampleton", "Mockford", "Testburg", "Fakeview", "Exampleton"]
TYPES = ["01"] * 6 + ["02", "07", "09", "03"]


def main() -> None:
    rng = random.Random(1911)
    OUT.mkdir(parents=True, exist_ok=True)
    zips = []
    # A 10 x 10 grid of fake ZIPs, ~0.18 degrees apart (about 12 miles).
    for i in range(100):
        zip5 = f"{100 + i:05d}"
        lat = 38.0 + (i // 10) * 0.18
        lon = -101.0 + (i % 10) * 0.22
        zips.append((zip5, lat, lon))
    with open(OUT / "demo-zcta.txt", "w", newline="") as fh:
        fh.write("GEOID\tALAND\tAWATER\tALAND_SQMI\tAWATER_SQMI\tINTPTLAT\tINTPTLONG\n")
        for zip5, lat, lon in zips:
            fh.write(f"{zip5}\t1\t0\t0\t0\t{lat:.6f}\t{lon:.6f}   \n")

    header = [
        *("LIC_REGN", "LIC_DIST", "LIC_CNTY", "LIC_TYPE", "LIC_XPRDTE", "LIC_SEQN"),
        *("LICENSE_NAME", "BUSINESS_NAME", "PREMISE_STREET", "PREMISE_CITY", "PREMISE_STATE"),
        *("PREMISE_ZIP_CODE", "MAIL_STREET", "MAIL_CITY", "MAIL_STATE", "MAIL_ZIP_CODE"),
        "VOICE_PHONE",
    ]
    with open(OUT / "demo-ffl-list.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for seq in range(1, 141):
            zip5, _, _ = rng.choice(zips)
            n = int(zip5) - 100
            name = f"{rng.choice(ADJ)} {rng.choice(NOUN)}"
            state = "YY" if n < 50 else "ZZ"
            street = f"{rng.randint(1, 999)} {rng.choice(STREETS)}"
            town = TOWNS[n % len(TOWNS)]
            w.writerow(
                [
                    9,
                    f"{rng.randint(0, 5):02d}",
                    f"{rng.randint(1, 99):03d}",
                    rng.choice(TYPES),
                    f"{rng.randint(0, 9)}{rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}",
                    f"{seq:05d}",
                    f"{name.upper()} LLC",
                    f"{name} {seq} (DEMO)",
                    street,
                    town,
                    state,
                    f"{zip5}{rng.randint(0, 9999):04d}",
                    street,
                    town,
                    state,
                    zip5,
                    f"555010{rng.randint(0, 9999):04d}",
                ]
            )


if __name__ == "__main__":
    main()
