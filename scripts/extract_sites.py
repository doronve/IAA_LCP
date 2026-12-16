"""Extract LCP (Levantine Ceramics Project) sites for a country, with coordinates.

No API key needed. Uses two public endpoints of levantineceramics.org:
  1. /sites/datatable.json  - the data behind the Browse > Sites table
     (id, name, country/region, description, periods attested by vessels)
  2. /sites/{id}.json       - one site's record (lat, lng, alternate names...)

Output (in data/ by default):
  lcp_sites_<country>.csv      - one row per site, opens in Excel (UTF-8 BOM)
  lcp_sites_<country>.geojson  - same sites as map points (QGIS, geojson.io)

Usage (from the repo folder):
  python scripts/extract_sites.py                 # Israel only
  python scripts/extract_sites.py --include-pa    # + "Israel-Palestinian Authority"
  python scripts/extract_sites.py --country Jordan
  python scripts/extract_sites.py --list-countries

Per-site records are cached in data/cache/, so a re-run only fetches new sites
(use --refresh to fetch everything again - about 6-7 minutes, more as the LCP grows). Before the CSV and GeoJSON are
rewritten, the old ones are moved to data/backup/ with a timestamp.
Requests are spaced out
(--delay, default 0.5 s) to go easy on the LCP server.
"""
import argparse, csv, html, json, os, re, sys, time
import urllib.request, urllib.error

BASE = "https://www.levantineceramics.org"
UA = "LCP-preseason-briefing/0.1 (research script; python urllib)"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(os.path.dirname(HERE), "data")


def get_json(path, retries=3):
    url = BASE + path
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if attempt == retries - 1:
                raise RuntimeError(f"failed: {url}: {e}")
            time.sleep(2 * (attempt + 1))


def html_to_text(s):
    if not s:
        return ""
    s = re.sub(r"<\s*(br|/p|/li|/div)\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in s.splitlines()]
    return "\n".join(l for l in lines if l)


def link_slug(cell):
    m = re.search(r'href="(/sites/[^"]+)"', cell or "")
    return m.group(1) if m else None


def fetch_site_list():
    """All sites from the Browse > Sites table (one request)."""
    cols = "&".join(f"mDataProp_{i}={i}" for i in range(8))
    path = ("/sites/datatable.json?sEcho=1&iColumns=8&iDisplayStart=0&iDisplayLength=5000"
            "&iSortCol_0=0&sSortDir_0=asc&iSortingCols=1&" + cols)
    data = get_json(path)
    rows = []
    for r in data.get("aaData", []):
        rows.append({
            "id": int(r[0]),
            "name": html_to_text(r[1]),
            "country_region": (r[2] or "").strip(),
            "description": html_to_text(r[3]),
            "periods": html_to_text(r[6]),
            "slug": link_slug(r[1]),
        })
    total = data.get("iTotalRecords")
    if total and len(rows) < int(total):
        print(f"warning: got {len(rows)} of {total} sites", file=sys.stderr)
    return rows


def fetch_site_detail(site_id, cache_dir, refresh, delay):
    path = os.path.join(cache_dir, f"{site_id}.json")
    if not refresh and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    d = get_json(f"/sites/{site_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    time.sleep(delay)
    return d


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def matches(country_region, countries):
    top = country_region.split("/")[0].strip().lower()
    return top in countries


def country_tag(countries):
    return "_".join(re.sub(r"[^a-z0-9]+", "-", c.lower()).strip("-") for c in countries)


def backup_existing(paths, out):
    """Move existing output files to <out>/backup/<name>_<YYYYMMDD-HHMMSS>.<ext>."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(out, "backup")
    moved = []
    for p in paths:
        if os.path.exists(p):
            os.makedirs(bdir, exist_ok=True)
            stem, ext = os.path.splitext(os.path.basename(p))
            dest = os.path.join(bdir, f"{stem}_{stamp}{ext}")
            os.replace(p, dest)
            moved.append(dest)
    return moved


def countries_for_tag(tag, sites):
    """Turn a file tag (e.g. 'israel_israel-palestinian-authority') back into LCP country names."""
    names = {s["country_region"].split("/")[0].strip() for s in sites}
    by_slug = {country_tag([n]): n for n in names if n}
    return [by_slug[t] for t in tag.split("_") if t in by_slug]


def extract(countries, out=DEFAULT_OUT, delay=0.5, refresh=False, sites=None):
    """Download the sites of these countries and write the CSV + GeoJSON.
    Existing files are moved to <out>/backup/ with a timestamp first.
    Returns (csv_path, geojson_path), or None if nothing matched."""
    if sites is None:
        print("Fetching the LCP site list...")
        sites = fetch_site_list()
        print(f"  {len(sites)} sites in the LCP")
    wanted = {c.strip().lower() for c in countries}
    chosen = [s for s in sites if matches(s["country_region"], wanted)]
    print(f"  {len(chosen)} sites in: {', '.join(countries)}")
    if not chosen:
        print("Nothing matched. Run with --list-countries to see the names LCP uses.")
        return None

    os.makedirs(out, exist_ok=True)
    cache_dir = os.path.join(out, "cache", "sites")
    os.makedirs(cache_dir, exist_ok=True)

    out_rows, failed = [], []
    for i, s in enumerate(chosen, 1):
        try:
            d = fetch_site_detail(s["id"], cache_dir, refresh, delay)
        except RuntimeError as e:
            failed.append(s["id"]); print(f"  ! {e}", file=sys.stderr); d = {}
        if i % 25 == 0 or i == len(chosen):
            print(f"  details {i}/{len(chosen)}")
        country, _, region = s["country_region"].partition("/")
        alts = d.get("alternate_names") or {}
        alt_names = "; ".join(alts.keys()) if isinstance(alts, dict) else str(alts)
        out_rows.append({
            "lcp_id": s["id"],
            "name": s["name"],
            "secondary_name": d.get("secondary_name") or "",
            "alternate_names": alt_names,
            "country": country,
            "region": region,
            "lat": to_float(d.get("lat")),
            "lng": to_float(d.get("lng")),
            "periods_attested": s["periods"],
            "description": s["description"],
            "local_geology": html_to_text(d.get("local_geology") or "").replace("\n", " "),
            "url": BASE + (s["slug"] or f"/sites/{s['id']}"),
            "lcp_updated_at": d.get("updated_at") or "",
        })

    tag = country_tag(countries)
    csv_path = os.path.join(out, f"lcp_sites_{tag}.csv")
    gj_path = os.path.join(out, f"lcp_sites_{tag}.geojson")
    # everything is downloaded: only now move the old files aside
    for b in backup_existing([csv_path, gj_path], out):
        print(f"  old file backed up: {b}")

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader(); w.writerows(out_rows)

    feats = [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [r["lng"], r["lat"]]},
        "properties": {k: v for k, v in r.items() if k not in ("lat", "lng", "description")},
    } for r in out_rows if r["lat"] is not None and r["lng"] is not None]
    with open(gj_path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f, ensure_ascii=False, indent=1)

    no_xy = sum(1 for r in out_rows if r["lat"] is None)
    print(f"\nWrote {len(out_rows)} sites:\n  {csv_path}\n  {gj_path} ({len(feats)} with coordinates)")
    if no_xy:
        print(f"  {no_xy} sites have no coordinates in the LCP (kept in the CSV, left off the map)")
    if failed:
        print(f"  {len(failed)} sites failed to download - run again to retry: {failed}")
    return csv_path, gj_path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--country", action="append",
                    help='country as LCP writes it (repeatable). Default: "Israel"')
    ap.add_argument("--include-pa", action="store_true",
                    help='also include sites listed under "Israel-Palestinian Authority"')
    ap.add_argument("--out", default=DEFAULT_OUT, help="output folder (default: data/)")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between site requests")
    ap.add_argument("--refresh", action="store_true", help="ignore the cache and re-fetch every site record (about 6-7 minutes, more as the LCP grows)")
    ap.add_argument("--list-countries", action="store_true", help="print site counts per country and exit")
    a = ap.parse_args()

    print("Fetching the LCP site list...")
    sites = fetch_site_list()
    print(f"  {len(sites)} sites in the LCP")

    if a.list_countries:
        counts = {}
        for s in sites:
            k = s["country_region"].split("/")[0] or "(none)"
            counts[k] = counts.get(k, 0) + 1
        for k, n in sorted(counts.items(), key=lambda x: -x[1]):
            print(f"  {n:5d}  {k}")
        return

    countries = a.country or ["Israel"]
    if a.include_pa:
        countries.append("Israel-Palestinian Authority")
    extract(countries, a.out, a.delay, a.refresh, sites)


if __name__ == "__main__":
    main()
