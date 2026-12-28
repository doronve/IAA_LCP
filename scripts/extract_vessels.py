"""Extract LCP vessel records (the Browse > Vessels table) for a country.

No API key needed. Uses the public data behind Browse > Vessels
(/vessels/datatable.json): vessel id, registration no., shape, functional
category, date, period, site name, country/region, contributors, and whether
photos/drawings exist. Ware is not in this table (it is in each vessel's
/vessels/{id}.json record - a later step).

The LCP server refuses large pages, so the table is read 500 rows at a time
(~62 pages for ~30,600 vessels, about 7 minutes). Pages are cached in
data/cache/vessels/, so an interrupted run resumes; --refresh starts over.

Output (data/):
  lcp_vessels_<country>.csv   one row per vessel (UTF-8 BOM, opens in Excel)

Usage (from the repo folder):
  python scripts/extract_vessels.py                # Israel + Israel-Palestinian Authority
  python scripts/extract_vessels.py --country all  # every country
  python scripts/extract_vessels.py --refresh      # ignore the page cache
"""
import argparse, csv, json, os, re, sys, time
import extract_sites as X

NCOLS = 12
PAGE = 500


def page_path(n):
    cols = "&".join(f"mDataProp_{i}={i}" for i in range(NCOLS))
    return (f"/vessels/datatable.json?sEcho=1&iColumns={NCOLS}&iDisplayStart={n}"
            f"&iDisplayLength={PAGE}&iSortCol_0=0&sSortDir_0=asc&iSortingCols=1&" + cols)


def fetch_all(cache_dir, refresh, delay):
    os.makedirs(cache_dir, exist_ok=True)
    rows, start, total = [], 0, None
    while total is None or start < total:
        cp = os.path.join(cache_dir, f"page_{start:06d}.json")
        if not refresh and os.path.exists(cp):
            with open(cp, encoding="utf-8") as f:
                d = json.load(f)
        else:
            d = X.get_json(page_path(start))
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            time.sleep(delay)
        total = int(d.get("iTotalRecords") or 0)
        got = d.get("aaData", [])
        rows.extend(got)
        print(f"  {min(start + PAGE, total)}/{total}")
        if not got:
            break
        start += PAGE
    return rows, total


def href(cell):
    m = re.search(r'href="(/vessels/[^"]+)"', cell or "")
    return X.BASE + m.group(1) if m else ""


def multi_text(cell):
    parts = [X.html_to_text(p) for p in re.split(r"</a>", cell or "")]
    return "; ".join(p for p in parts if p)


def parse(r):
    country, _, region = X.html_to_text(r[9]).partition("/")
    return {
        "vessel_id": r[0],
        "reg_no": X.html_to_text(r[1]),
        "shape": X.html_to_text(r[4]),
        "functional_category": X.html_to_text(r[5]),
        "date": X.html_to_text(r[6]),
        "period": X.html_to_text(r[7]),
        "site_name": X.html_to_text(r[8]),
        "country": country,
        "region": region,
        "contributors": multi_text(r[10]),
        "photos": "yes" if "View" in (r[2] or "") else "no",
        "drawings": "yes" if "View" in (r[3] or "") else "no",
        "url": href(r[1]) or f"{X.BASE}/vessels/{r[0]}",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--country", action="append",
                    help='country as LCP writes it (repeatable), or "all". '
                         'Default: Israel + Israel-Palestinian Authority')
    ap.add_argument("--out", default=X.DEFAULT_OUT)
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between page requests")
    ap.add_argument("--refresh", action="store_true", help="ignore the cached pages")
    a = ap.parse_args()

    countries = a.country or ["Israel", "Israel-Palestinian Authority"]
    every = any(c.lower() == "all" for c in countries)
    wanted = {c.lower() for c in countries}

    print("Fetching the LCP vessel table (500 rows per request)...")
    raw, total = fetch_all(os.path.join(a.out, "cache", "vessels"), a.refresh, a.delay)
    out = [parse(r) for r in raw]
    if not every:
        out = [v for v in out if v["country"].strip().lower() in wanted]
    tag = "all" if every else X.country_tag(countries)
    path = os.path.join(a.out, f"lcp_vessels_{tag}.csv")
    X.backup_existing([path], a.out)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader(); w.writerows(out)
    print(f"\nWrote {len(out)} of {total} vessels: {path}")


if __name__ == "__main__":
    main()
