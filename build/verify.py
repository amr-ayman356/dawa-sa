#!/usr/bin/env python3
"""Check the generated site against drugs.json: prices, names, dates, JSON-LD, sitemap.

Usage: python3 build/verify.py --app eg --out /tmp/eg-test [--sample 6]
"""
import argparse
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prerender import APPS, AR_MONTHS, asof_label, build_slugs, money, per_unit, has_unit_line  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True, choices=["eg", "sa"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--src", default=".")
    ap.add_argument("--sample", type=int, default=6)
    ap.add_argument("--base", default=None)
    args = ap.parse_args()
    app = APPS[args.app]
    base = args.base or ("https://amr-ayman356.github.io/dawa" if args.app == "eg"
                         else "https://amr-ayman356.github.io/dawa-sa")

    data = json.load(open(os.path.join(args.src, "data", "drugs.json"), encoding="utf-8"))
    rows, asof = data["rows"], data["asOf"]
    slugs = build_slugs(rows)
    label = asof_label(asof)

    problems = []

    # sitemap count
    sm = open(os.path.join(args.out, "sitemap.xml"), encoding="utf-8").read()
    locs = re.findall(r"<loc>([^<]+)</loc>", sm)
    if len(locs) != len(rows) + 2:
        problems.append(f"sitemap has {len(locs)} urls, expected {len(rows) + 2}")
    missing = [u for u in locs if u.startswith(base + "/d/") and not os.path.exists(
        os.path.join(args.out, u.replace(base, "").strip("/"), "index.html"))]
    if missing:
        problems.append(f"{len(missing)} sitemap urls have no file, e.g. {missing[:3]}")

    # robots
    rb = open(os.path.join(args.out, "robots.txt"), encoding="utf-8").read()
    if f"Sitemap: {base}/sitemap.xml" not in rb:
        problems.append("robots.txt missing Sitemap line")

    # home page
    home = open(os.path.join(args.out, "index.html"), encoding="utf-8").read()
    for needle in (f'<link rel="canonical" href="{base}/">', f"{len(rows):,}", label, "application/ld+json"):
        if needle not in home:
            problems.append(f"home page missing {needle!r}")

    random.seed(7)
    idxs = sorted(random.sample(range(len(rows)), args.sample))
    checks = []
    for i in idxs:
        p = os.path.join(args.out, "d", slugs[i], "index.html")
        if not os.path.exists(p):
            problems.append(f"missing page for row {i} ({slugs[i]})")
            continue
        html = open(p, encoding="utf-8").read()
        r = rows[i]
        price = money(r[7])
        want = [r[0], (r[2] or r[0]), f"{price} <i>{app['cur']}</i>", label,
                f'<link rel="canonical" href="{base}/d/{slugs[i]}/">']
        if has_unit_line(r):
            want.append(f"{per_unit(r[11])} {app['cur']}")
        for w in want:
            if w not in html:
                problems.append(f"row {i} page missing {w!r}")
        m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        if not m:
            problems.append(f"row {i} no JSON-LD")
            continue
        try:
            ld = json.loads(m.group(1))
        except Exception as e:
            problems.append(f"row {i} JSON-LD does not parse: {e}")
            continue
        types = [n.get("@type") for n in ld.get("@graph", [])]
        if "Drug" not in types or "BreadcrumbList" not in types:
            problems.append(f"row {i} JSON-LD types {types}")
            continue
        drug = [n for n in ld["@graph"] if n.get("@type") == "Drug"][0]
        offer = drug.get("offers", {})
        if offer.get("price") != f"{float(r[7]):.2f}" or offer.get("priceCurrency") != app["cur_code"]:
            problems.append(f"row {i} offer {offer.get('price')} {offer.get('priceCurrency')} != {r[7]}")
        if not offer.get("priceValidUntil") or not offer.get("validFrom"):
            problems.append(f"row {i} offer missing priceValidUntil/validFrom")
        checks.append({
            "row": i, "slug": slugs[i], "name": r[0],
            "price_in_html": f"{price} {app['cur']}",
            "jsonld_price": offer.get("price"), "jsonld_currency": offer.get("priceCurrency"),
            "priceValidUntil": offer.get("priceValidUntil"), "bytes": len(html.encode()),
        })

    print(json.dumps({
        "app": args.app, "drugs": len(rows), "sitemap_urls": len(locs),
        "home_bytes": os.path.getsize(os.path.join(args.out, "index.html")),
        "problems": problems, "sample": checks,
    }, ensure_ascii=False, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
