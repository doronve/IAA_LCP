"""Report: LCP sites within a radius of an excavation site.

Input: a site name, LCP id, or coordinates. Output (in reports/):
  nearby_<site>_<R>km.csv      - one row per site, opens in Excel
  nearby_<site>_<R>km.html     - report: map sketch, period summary, table
  nearby_<site>_<R>km.geojson  - the same sites as map points (QGIS, geojson.io)

Usage (from the repo folder):
  python scripts/nearby_sites.py "Tel Shadud"
  python scripts/nearby_sites.py "תל שדוד"                 # via data/site_aliases.csv
  python scripts/nearby_sites.py 1796                      # LCP id
  python scripts/nearby_sites.py "32.6603, 35.2345"         # decimal lat, lng
  python scripts/nearby_sites.py "228000 727000"            # Israel TM Grid (new grid)
  python scripts/nearby_sites.py "Tel Shadud" --radius 15
  python scripts/nearby_sites.py "Tel Shadud" --period "Iron Age"   # only sites with that period

Works offline from the site list made by extract_sites.py (data/lcp_sites_*.csv).
  --refresh no    use the local file, no network (default)
  --refresh yes   download the site list again first - a few seconds
                  (cached site records are kept; old file -> data/backup/<name>_<timestamp>)
  --refresh full  download everything again, including every site record -
                  about 6-7 minutes (more as the LCP grows)
"""
import argparse, csv, html, json, os, sys
import lcp_common as C


def nearby(target, sites, radius_km, period=None):
    rows = []
    for s in sites:
        if s["lat"] is None or s["lng"] is None:
            continue
        if target["site"] and s["lcp_id"] == target["site"]["lcp_id"]:
            continue
        d = C.haversine_km(target["lat"], target["lng"], s["lat"], s["lng"])
        if d > radius_km:
            continue
        periods = C.split_periods(s.get("periods_attested"))
        if period and not any(period.lower() in p.lower() for p in periods):
            continue
        b = C.bearing_deg(target["lat"], target["lng"], s["lat"], s["lng"])
        rows.append(dict(s, distance_km=round(d, 2), bearing=round(b), direction=C.compass(b), periods=periods))
    rows.sort(key=lambda r: r["distance_km"])
    return rows


def no_coord_same_region(target, sites):
    """LCP sites with no coordinates in the target's region - may be nearby."""
    if not target["site"]:
        return []
    reg = (target["site"].get("region") or "").strip()
    return [s for s in sites if s["lat"] is None and reg and (s.get("region") or "").strip() == reg]


def period_summary(rows):
    count = {}
    for r in rows:
        for p in r["periods"]:
            count.setdefault(p, []).append(r["name"])
    return sorted(count.items(), key=lambda kv: (-len(kv[1]), kv[0]))


# ------------------------------------------------------------------ output

CSV_COLS = ["distance_km", "direction", "bearing", "lcp_id", "name", "secondary_name", "region",
            "lat", "lng", "periods_attested", "url"]


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write_geojson(path, target, rows):
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [target["lng"], target["lat"]]},
              "properties": {"name": target["name"], "role": "target"}}]
    for r in rows:
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lng"], r["lat"]]},
                      "properties": {k: r[k] for k in CSV_COLS if k not in ("lat", "lng")}})
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f, ensure_ascii=False, indent=1)


def svg_map(target, rows, radius_km, size=520):
    """North-up sketch: target in the centre, radius circle, numbered sites."""
    import math
    pad = 30
    half = (size - 2 * pad) / 2
    cx = cy = size / 2
    k = half / radius_km
    kx = 111.32 * math.cos(math.radians(target["lat"]))
    ky = 110.57
    out = [f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" xmlns="http://www.w3.org/2000/svg" '
           'style="max-width:100%;height:auto;background:#fbfaf7;border:1px solid #ddd;border-radius:6px" direction="ltr">',
           f'<circle cx="{cx}" cy="{cy}" r="{half}" fill="none" stroke="#b9b2a3" stroke-dasharray="4 4"/>',
           f'<circle cx="{cx}" cy="{cy}" r="{half/2}" fill="none" stroke="#e3ddd0" stroke-dasharray="2 4"/>',
           f'<text x="{cx}" y="{pad-10}" text-anchor="middle" font-size="12" fill="#888">N</text>',
           f'<text x="{cx+half/2+3}" y="{cy-4}" font-size="10" fill="#aaa">{radius_km/2:g} km</text>',
           f'<text x="{cx+half+3}" y="{cy-4}" font-size="10" fill="#aaa">{radius_km:g} km</text>']
    for i, r in enumerate(rows, 1):
        x = cx + (r["lng"] - target["lng"]) * kx * k
        y = cy - (r["lat"] - target["lat"]) * ky * k
        t = html.escape(f'{i}. {r["name"]} - {r["distance_km"]} km')
        out.append(f'<g><title>{t}</title><circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#2f6f8f"/>'
                   f'<text x="{x+7:.1f}" y="{y+4:.1f}" font-size="11" fill="#234">{i}</text></g>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="7" fill="#c0392b"/>')
    out.append(f'<text x="{cx+10}" y="{cy+16}" font-size="12" font-weight="bold" fill="#c0392b">'
               f'{html.escape(target["name"])}</text></svg>')
    return "\n".join(out)


STYLE = """
body{font-family:'Segoe UI',Arial,sans-serif;margin:2rem auto;max-width:1100px;padding:0 1rem;color:#222;line-height:1.5}
h1{margin-bottom:.2rem} .sub{color:#666;margin-top:0}
table{border-collapse:collapse;width:100%;margin:1rem 0;font-size:.92rem}
th,td{border:1px solid #ddd;padding:.35rem .5rem;text-align:left;vertical-align:top}
th{background:#f3f1ec} tr:nth-child(even) td{background:#fbfaf8}
.num{text-align:center;white-space:nowrap}
.grid{display:grid;grid-template-columns:minmax(0,520px) 1fr;gap:1.5rem;align-items:start}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
.note{background:#fff8e6;border-left:4px solid #e0b84c;padding:.5rem .8rem;margin:1rem 0}
.bar{display:inline-block;height:.7rem;background:#2f6f8f;border-radius:2px;vertical-align:middle}
"""


def write_html(path, target, rows, radius_km, period, missing_xy, generated):
    e = html.escape
    t = target
    head = (f'<p class="sub">Centre: {t["lat"]:.5f}, {t["lng"]:.5f} '
            f'({e(t["how"])}) · radius {radius_km:g} km'
            + (f' · filtered to period: {e(period)}' if period else "")
            + f' · generated {e(generated)}</p>')
    parts = [f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
             f'<title>Sites within {radius_km:g} km - {e(t["name"])}</title><style>{STYLE}</style></head><body>',
             f'<h1>LCP sites within {radius_km:g} km of {e(t["name"])}</h1>', head]
    if t["site"]:
        own = C.split_periods(t["site"].get("periods_attested"))
        parts.append(f'<p>Periods the LCP records at the site itself: {e(", ".join(own)) or "(no vessels recorded)"}</p>')
    parts.append(f'<p><b>{len(rows)}</b> sites in range.</p>')

    summ = period_summary(rows)
    biggest = max((len(v) for _, v in summ), default=1)
    ptab = "".join(f'<tr><td>{e(p)}</td><td class="num">{len(v)}</td>'
                   f'<td><span class="bar" style="width:{6 + 120 * len(v) / biggest:.0f}px"></span></td></tr>'
                   for p, v in summ)
    parts.append('<div class="grid"><div>' + svg_map(t, rows, radius_km) + '</div><div>'
                 '<h2>Periods at the nearby sites</h2>'
                 '<table><tr><th>Period (LCP)</th><th>Sites</th><th></th></tr>'
                 + (ptab or '<tr><td colspan="3">No period data</td></tr>') + '</table></div></div>')

    body = "".join(
        f'<tr><td class="num">{i}</td><td class="num">{r["distance_km"]:.2f}</td><td>{e(r["direction"])}</td>'
        f'<td><a href="{e(r["url"])}">{e(r["name"])}</a>'
        + (f'<br><small>{e(r["secondary_name"])}</small>' if r.get("secondary_name") else "")
        + f'</td><td>{e(r.get("region",""))}</td><td>{e(", ".join(r["periods"])) or "-"}</td></tr>'
        for i, r in enumerate(rows, 1))
    parts.append('<h2>Sites</h2><table><tr><th>#</th><th>Distance (km)</th><th>Direction</th><th>Site</th>'
                 '<th>Region</th><th>Periods recorded in the LCP</th></tr>' + body + '</table>')

    if missing_xy:
        li = "".join(f'<li><a href="{e(s["url"])}">{e(s["name"])}</a> - '
                     f'{e(s.get("periods_attested") or "")}</li>' for s in missing_xy)
        parts.append('<div class="note"><b>Sites in the same region with no coordinates in the LCP</b> - '
                     'left out of the calculation and possibly within range; worth checking by hand:<ul>'
                     + li + '</ul></div>')
    parts.append('<p class="sub">Source: the LCP site list (levantineceramics.org). Sites not in the LCP, '
                 'or without coordinates there, are not shown. Periods are those the LCP records for '
                 'vessels from each site, not every period of occupation.</p></body></html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("site", help="site name, LCP id, or coordinates (in quotes)")
    ap.add_argument("--radius", type=float, default=10, help="radius in km (default 10)")
    ap.add_argument("--period", help='keep only sites with this period, e.g. "Iron Age II"')
    ap.add_argument("--sites-csv", action="append", help="LCP site list(s); default: data/lcp_sites_*.csv")
    ap.add_argument("--out", default=C.REPORTS, help="output folder (default: reports/)")
    C.add_refresh_arg(ap)
    a = ap.parse_args()

    if a.refresh != "no":
        C.refresh_site_lists(full=(a.refresh == "full"))
    sites = C.load_sites(a.sites_csv)
    target = C.resolve_target(a.site, sites)
    if target["lat"] is None:
        raise SystemExit(f'{target["name"]} has no coordinates in the LCP - give coordinates instead.')

    rows = nearby(target, sites, a.radius, a.period)
    missing = no_coord_same_region(target, sites)

    import datetime
    os.makedirs(a.out, exist_ok=True)
    stem = f'nearby_{C.slugify(target["name"])}_{a.radius:g}km' + (f'_{C.slugify(a.period)}' if a.period else "")
    base = os.path.join(a.out, stem)
    write_csv(base + ".csv", rows)
    write_geojson(base + ".geojson", target, rows)
    write_html(base + ".html", target, rows, a.radius, a.period, missing,
               datetime.date.today().isoformat())

    print(f'{target["name"]}  ({target["lat"]:.5f}, {target["lng"]:.5f}; {target["how"]})')
    print(f'{len(rows)} LCP sites within {a.radius:g} km:\n')
    for r in rows:
        print(f'  {r["distance_km"]:6.2f} km  {r["bearing"]:3d}°  {r["name"]}')
    if missing:
        print(f'\n{len(missing)} sites in the same region have no coordinates (listed in the HTML report).')
    print(f'\nWrote:\n  {base}.html\n  {base}.csv\n  {base}.geojson')


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
