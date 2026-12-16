"""Extract LCP petrographic samples (thin sections) for a country.

No API key needed. Uses public endpoints of levantineceramics.org:
  1. /petrographics.json        - the data behind Browse > Petrographic Samples:
     sample no., vessel, site name, country/region, period, petro-fabric,
     suggested clay provenance, description, contributors. All samples in one
     request (~6,300 samples, about 15 seconds).
  2. /petrographics/{id}.json   - one sample's record (only with --details):
     the LCP site id, vessel id, inclusions, matrix, local petrographic group,
     geological features, soil type.

Output (in data/ by default):
  lcp_petrographics_<country>.csv   - one row per sample, opens in Excel (UTF-8 BOM)
Before it is rewritten, the old file is moved to data/backup/ with a timestamp.

Usage (from the repo folder):
  python scripts/extract_petrographics.py                 # Israel only - about 15 seconds
  python scripts/extract_petrographics.py --include-pa    # + "Israel-Palestinian Authority"
  python scripts/extract_petrographics.py --country all   # every country
  python scripts/extract_petrographics.py --details       # + each sample's record (slow, see below)
  python scripts/extract_petrographics.py --list-countries

--details sends one request per sample, spaced out by --delay (default 0.5 s):
roughly 1 second per sample, so thousands of samples take about an hour.
Records are cached in data/cache/petrographics/, so an interrupted run picks
up where it stopped, and later runs only fetch new samples (--refresh fetches
them all again).

Without --details the LCP site id is found by matching the site name against
the site list made by extract_sites.py (column lcp_site_id; empty when the
name is missing or matches no single site).
"""
import argparse, csv, json, os, re, sys, time
import extract_sites as X

BASE = X.BASE
DEFAULT_OUT = X.DEFAULT_OUT
NCOLS = 12


def fetch_table():
    cols = "&".join(f"mDataProp_{i}={i}" for i in range(NCOLS))
    path = (f"/petrographics.json?sEcho=1&iColumns={NCOLS}&iDisplayStart=0&iDisplayLength=100000"
            "&iSortCol_0=0&sSortDir_0=asc&iSortingCols=1&" + cols)
    data = X.get_json(path)
    rows = data.get("aaData", [])
    total = data.get("iTotalRecords")
    if total and len(rows) < int(total):
        print(f"warning: got {len(rows)} of {total} samples", file=sys.stderr)
    return rows


def href(cell, kind):
    m = re.search(rf'href="(/{kind}/[^"]+)"', cell or "")
    return m.group(1) if m else ""


def multi_text(cell):
    """Cell text with <br>/<p> separated values joined by '; '."""
    return "; ".join(l for l in X.html_to_text(cell).splitlines() if l.strip())


def parse_row(r):
    r = list(r) + [""] * (NCOLS - len(r))
    p_path = href(r[0], "petrographics")
    v_path = href(r[1], "vessels")
    f_path = href(r[8], "petrofabrics")
    country, _, region = (r[3] or "").partition("/")
    num = lambda path: (re.match(r"/\w+/(\d+)", path) or [None, ""])[1]
    return {
        "petro_id": num(p_path),
        "sample_no": X.html_to_text(r[0]),
        "site_name": X.html_to_text(r[2] or ""),
        "lcp_site_id": "",
        "country": country.strip(),
        "region": region.strip(),
        "period": X.html_to_text(r[4] or ""),
        "petrofabric": X.html_to_text(r[8] or ""),
        "suggested_clay_provenance": multi_text(r[9]),
        "description": X.html_to_text(r[7] or "").replace("\n", " "),
        "vessel_id": num(v_path),
        "vessel": X.html_to_text(r[1] or ""),
        "thin_section_photos": "yes" if "Thin-Section" in (r[5] or "") else "no",
        "break_photos": "yes" if "Break" in (r[6] or "") else "no",
        "contributors": multi_text(r[10]),
        "url": BASE + p_path if p_path else "",
        "vessel_url": BASE + v_path if v_path else "",
        "petrofabric_url": BASE + f_path if f_path else "",
    }


DETAIL_COLS = ["local_petrographic_group", "inclusion_type", "matrix_type", "geological_features",
               "soil_type", "voids_shape", "petrofabric_id", "ware_id"]


def fetch_detail(petro_id, cache_dir, refresh, delay):
    path = os.path.join(cache_dir, f"{petro_id}.json")
    if not refresh and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    d = X.get_json(f"/petrographics/{petro_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    time.sleep(delay)
    return d


def site_index(out):
    """site name -> LCP id, from the site lists made by extract_sites.py (unique names only)."""
    import glob
    seen = {}
    for p in glob.glob(os.path.join(out, "lcp_sites_*.csv")):
        with open(p, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            idcol = "lcp_id" if "lcp_id" in rd.fieldnames else rd.fieldnames[0]
            for r in rd:
                for n in [r.get("name")] + (r.get("alternate_names") or "").split(";"):
                    k = (n or "").strip().lower()
                    if k:
                        seen.setdefault(k, set()).add(r[idcol])
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--country", action="append",
                    help='country as LCP writes it (repeatable), or "all". Default: "Israel"')
    ap.add_argument("--include-pa", action="store_true",
                    help='also include samples listed under "Israel-Palestinian Authority"')
    ap.add_argument("--details", action="store_true",
                    help="also fetch each sample's record (site id, inclusions, matrix...) - about 1 s per sample")
    ap.add_argument("--refresh", action="store_true", help="with --details: ignore the cache and re-fetch every record")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between record requests (default 0.5)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="output folder (default: data/)")
    ap.add_argument("--list-countries", action="store_true", help="print sample counts per country and exit")
    a = ap.parse_args()

    t0 = time.time()
    print("Fetching the LCP petrographic samples table (about 15 seconds)...")
    rows = [parse_row(r) for r in fetch_table()]
    print(f"  {len(rows)} samples in the LCP")

    if a.list_countries:
        counts = {}
        for r in rows:
            k = r["country"] or "(none)"
            counts[k] = counts.get(k, 0) + 1
        for k, n in sorted(counts.items(), key=lambda x: -x[1]):
            print(f"  {n:5d}  {k}")
        return

    countries = a.country or ["Israel"]
    if a.include_pa:
        countries.append("Israel-Palestinian Authority")
    if any(c.lower() == "all" for c in countries):
        chosen, tag = rows, "all"
    else:
        wanted = {c.strip().lower() for c in countries}
        chosen = [r for r in rows if r["country"].lower() in wanted]
        tag = X.country_tag(countries)
        nocountry = sum(1 for r in rows if not r["country"])
        if nocountry:
            print(f"  ({nocountry} samples have no country in the LCP - only included with --country all)")
    print(f"  {len(chosen)} samples in: {', '.join(countries)}")
    if not chosen:
        print("Nothing matched. Run with --list-countries to see the names LCP uses.")
        return

    names = site_index(a.out)
    for r in chosen:
        r["lcp_site_id"] = names.get(r["site_name"].lower(), "")

    cols = list(chosen[0].keys())
    if a.details:
        cache_dir = os.path.join(a.out, "cache", "petrographics")
        os.makedirs(cache_dir, exist_ok=True)
        todo = sum(1 for r in chosen if a.refresh or not os.path.exists(os.path.join(cache_dir, f"{r['petro_id']}.json")))
        print(f"  fetching {todo} sample records (about {todo * (a.delay + 0.5) / 60:.0f} minutes; "
              f"{len(chosen) - todo} already cached)...")
        failed = []
        for i, r in enumerate(chosen, 1):
            if not r["petro_id"]:
                continue
            try:
                d = fetch_detail(r["petro_id"], cache_dir, a.refresh, a.delay)
            except RuntimeError as e:
                failed.append(r["petro_id"]); print(f"  ! {e}", file=sys.stderr); continue
            site = d.get("site") or {}
            if site.get("id"):
                r["lcp_site_id"] = str(site["id"])
                r["site_name"] = r["site_name"] or site.get("name") or ""
            if d.get("item_id"):
                r["vessel_id"] = str(d["item_id"])
            for c in DETAIL_COLS:
                v = d.get(c)
                r[c] = X.html_to_text(str(v)).replace("\n", " ") if v not in (None, "") else ""
            if i % 100 == 0 or i == len(chosen):
                print(f"  records {i}/{len(chosen)}")
        cols += DETAIL_COLS
        if failed:
            print(f"  {len(failed)} records failed - run again to retry (the rest are cached)")

    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"lcp_petrographics_{tag}.csv")
    for b in X.backup_existing([path], a.out):
        print(f"  old file backed up: {b}")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(chosen)

    matched = sum(1 for r in chosen if r["lcp_site_id"])
    print(f"\nWrote {len(chosen)} samples to {path}")
    print(f"  {matched} linked to an LCP site id"
          + ("" if a.details else " by name (run with --details for the exact site ids)"))
    print(f"  with petro-fabric: {sum(1 for r in chosen if r['petrofabric'])}, "
          f"with suggested clay provenance: {sum(1 for r in chosen if r['suggested_clay_provenance'])}")
    print(f"  took {time.time() - t0:.0f} s")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
