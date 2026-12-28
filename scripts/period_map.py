"""Interactive period map: the settlement pattern of a period in a region, and
the finds at the sites you pick.

Builds one self-contained HTML page (reports/period_map_bronze.html) that works
offline in any browser - no map server, no internet needed. In the page:

  - pick a region and one or more sub-periods (Chalcolithic, EB I ... LB III);
  - the map shows the LCP sites with vessels or thin sections of that period,
    sized by the number of vessels (other LCP sites stay as grey dots);
  - click sites to select them (click again to drop): the panel shows their
    vessel shapes, functional categories and petrography (fabrics, suggested
    clay provenance) for the chosen period, and - with two or more sites - a
    shape-by-site table marking what is shared and what appears at one site only.

Data (all from data/, made by the extract_*.py scripts):
  lcp_sites_*.csv               site list with coordinates   (extract_sites.py)
  lcp_vessels_*.csv             vessel table                 (extract_vessels.py)
     - if missing, falls back to lcp_vessels_bronze_agg.json (a Bronze Age
       summary pulled from the same LCP table on 28 Dec 2026)
  lcp_petrographics_*.csv       thin sections                (extract_petrographics.py)
  basemap_levant.json           country outlines (Natural Earth 1:10m, public domain)

Usage (from the repo folder):
  python scripts/period_map.py                  # -> reports/period_map_bronze.html
  python scripts/period_map.py --out my_map.html

Only the LCP so far: the map shows where the LCP has Bronze Age pottery, not the
full settlement pattern. Survey and excavation data (IAA) is the next layer.
"""
import argparse, csv, glob, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcp_common as C

# Sub-periods of the era, in order. key, label, group, LCP period names.
# A vessel dated to several periods counts in each of them.
BRONZE = [
    ("CH",  "Chalcolithic", "Chalcolithic", ["Chalcolithic"]),
    ("EB1", "EB I",   "Early Bronze",  ["Early Bronze Age I"]),
    ("EB2", "EB II",  "Early Bronze",  ["Early Bronze Age II"]),
    ("EB3", "EB III", "Early Bronze",  ["Early Bronze Age III"]),
    ("EB",  "EB (unspecified)", "Early Bronze", ["Early Bronze Age"]),
    ("IB",  "IBA / EB IV", "Intermediate Bronze", ["Intermediate Bronze Age (Early Bronze Age IV)",
                                                   "Early Bronze Age IV", "Intermediate Bronze Age"]),
    ("MB1", "MB I",   "Middle Bronze", ["Middle Bronze Age I"]),
    ("MB2", "MB II",  "Middle Bronze", ["Middle Bronze Age II"]),
    ("MB3", "MB III", "Middle Bronze", ["Middle Bronze Age III"]),
    ("MB",  "MB (unspecified)", "Middle Bronze", ["Middle Bronze Age"]),
    ("LB1", "LB I",   "Late Bronze",   ["Late Bronze Age I"]),
    ("LB2", "LB II",  "Late Bronze",   ["Late Bronze Age II"]),
    ("LB3", "LB III", "Late Bronze",   ["Late Bronze Age III"]),
    ("LB",  "LB (unspecified)", "Late Bronze", ["Late Bronze Age"]),
]


def period_keys(text, table):
    lut = {n.lower(): k for k, _, _, names in table for n in names}
    keys = []
    for p in (text or "").split(","):
        k = lut.get(p.strip().lower())
        if k and k not in keys:
            keys.append(k)
    return keys


def bump(d, k, n=1):
    k = (k or "").strip() or "?"
    d[k] = d.get(k, 0) + n


def ranked(d):
    return sorted(d.items(), key=lambda x: (-x[1], x[0]))


def latest(pattern):
    files = sorted(glob.glob(os.path.join(C.DATA, pattern)), key=os.path.getmtime)
    return files[-1] if files else None


def vessels_from_csv(path, table):
    agg = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ks = period_keys(r.get("period"), table)
            if not ks:
                continue
            s = agg.setdefault(r["site_name"], {"r": r.get("region", ""), "p": {}})
            for k in ks:
                e = s["p"].setdefault(k, [0, {}, {}])
                e[0] += 1
                bump(e[1], r.get("shape"))
                bump(e[2], r.get("functional_category"))
    for s in agg.values():
        for k, e in s["p"].items():
            s["p"][k] = [e[0], ranked(e[1]), ranked(e[2])]
    return agg


def petro_index(path, table, sites_by_id, sites_by_name):
    """site id -> period key -> {n, fabrics, provenance}"""
    out = {}
    if not path:
        return out
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ks = period_keys(r.get("period"), table)
            if not ks:
                continue
            sid = r.get("lcp_site_id", "").strip()
            site = sites_by_id.get(int(sid)) if sid.isdigit() else sites_by_name.get(r.get("site_name", ""))
            if not site:
                continue
            for k in ks:
                e = out.setdefault(site["lcp_id"], {}).setdefault(k, [0, {}, {}])
                e[0] += 1
                bump(e[1], r.get("petrofabric"))
                bump(e[2], r.get("suggested_clay_provenance"))
    for per in out.values():
        for k, e in per.items():
            per[k] = [e[0], ranked(e[1]), ranked(e[2])]
    return out


def build(out_path):
    table = BRONZE
    sites = C.load_sites()
    by_id = {s["lcp_id"]: s for s in sites}
    by_name = {}
    for s in sites:
        by_name.setdefault(s["name"], s)

    vpath = latest("lcp_vessels_*.csv")
    if vpath:
        vessels, vsource = vessels_from_csv(vpath, table), os.path.basename(vpath)
    else:
        apath = os.path.join(C.DATA, "lcp_vessels_bronze_agg.json")
        if not os.path.exists(apath):
            raise SystemExit("No vessel data. Run first:  python scripts/extract_vessels.py")
        with open(apath, encoding="utf-8") as f:
            vessels = json.load(f)
        vsource = "lcp_vessels_bronze_agg.json (LCP vessel table, 28 Dec 2026)"
    ppath = latest("lcp_petrographics_*.csv")
    petro = petro_index(ppath, table, by_id, by_name)

    rows, unmatched, no_xy = [], [], []
    used = set()
    for name, v in vessels.items():
        s = by_name.get(name)
        if not s:
            unmatched.append(name); continue
        used.add(s["lcp_id"])
    for s in sites:
        v = vessels.get(s["name"], {"p": {}})
        pe = petro.get(s["lcp_id"], {})
        if s["lat"] is None or s["lng"] is None:
            if v["p"] or pe:
                no_xy.append(s["name"])
            continue
        rows.append({
            "id": s["lcp_id"], "n": s["name"], "r": s.get("region") or "",
            "y": round(s["lat"], 5), "x": round(s["lng"], 5),
            "u": s.get("url") or f"https://www.levantineceramics.org/sites/{s['lcp_id']}",
            "v": v["p"], "t": pe,
        })

    with open(os.path.join(C.DATA, "basemap_levant.json"), encoding="utf-8") as f:
        basemap = json.load(f)

    data = {
        "periods": [{"k": k, "l": l, "g": g} for k, l, g, _ in table],
        "sites": rows,
        "basemap": basemap["countries"],
        "sources": {"vessels": vsource, "petro": os.path.basename(ppath) if ppath else "",
                    "sites": "lcp_sites_*.csv", "built": time.strftime("%d %b %Y")},
        "noxy": no_xy,
    }
    with open(os.path.join(HERE, "period_map_template.html"), encoding="utf-8") as f:
        page = f.read()
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = page.replace("/*__DATA__*/null", blob)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)

    with_finds = sum(1 for r in rows if r["v"] or r["t"])
    print(f"Wrote {out_path}")
    print(f"  {with_finds} sites with Bronze Age vessels or thin sections, {len(rows)} sites on the map")
    print(f"  vessels from {vsource}")
    if unmatched:
        print(f"  {len(unmatched)} vessel site names not in the site list: {', '.join(unmatched[:8])}")
    if no_xy:
        print(f"  {len(no_xy)} sites with finds but no coordinates (left off the map): {', '.join(no_xy[:8])}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(C.REPORTS, "period_map_bronze.html"))
    a = ap.parse_args()
    build(a.out)


if __name__ == "__main__":
    main()
