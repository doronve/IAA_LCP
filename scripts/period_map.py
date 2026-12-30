"""Interactive period map: the settlement pattern of a period in a region, and
the finds at the sites you pick.

Builds one self-contained HTML page (reports/period_map.html) that works
offline in any browser - no map server, no internet needed. In the page:

  - pick a region and one or more sub-periods (Chalcolithic ... Late Roman);
  - four layers: LCP pottery, IAA survey sites (periods read from the site texts
    of survey.iaa.org.il, see extract_iaa_survey.py), survey settlements with their size in hectares
    (Titolo & Palmisano 2025, Samaria and Judah only) and Roman cities with
    their area, monuments and civic status (Hanson 2016);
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
  settlements_open.json         open settlement layers   (import_open_settlements.py)

Usage (from the repo folder):
  python scripts/period_map.py                  # -> reports/period_map.html
  python scripts/period_map.py --out my_map.html

The settlement layer covers only the survey areas it was built from (drawn as
dashed outlines). IAA survey and excavation data is the next layer.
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
    ("IA1", "Iron I",   "Iron Age", ["Iron Age I", "Iron Age IA", "Iron Age IB"]),
    ("IA2A", "Iron IIA", "Iron Age", ["Iron Age IIA"]),
    ("IA2B", "Iron IIB", "Iron Age", ["Iron Age IIB"]),
    ("IA2C", "Iron IIC", "Iron Age", ["Iron Age IIC"]),
    ("IA",  "Iron (unspecified)", "Iron Age", ["Iron Age", "Iron Age II"]),
    ("PER", "Persian", "Persian", ["Achaemenid Persian", "Neo-Babylonian Period"]),
    ("HEL", "Hellenistic", "Hellenistic", ["Hellenistic", "Early Hellenistic", "Middle Hellenistic",
                                           "Late Hellenistic", "Hasmonean", "Hellenistic I"]),
    ("ER",  "Early Roman", "Roman", ["Early Roman", "Herodian"]),
    ("LR",  "Late Roman", "Roman", ["Late Roman", "Middle Roman"]),
    ("RO",  "Roman (unspecified)", "Roman", ["Roman"]),
]
PERIODS = BRONZE  # Chalcolithic to Roman; the name BRONZE is kept for older imports


def regions_and_topography():
    """Region (nearest LCP site, as in settlement_continuity.py), topography read from the
    survey texts, and the continuity tables, if those scripts have been run."""
    try:
        import settlement_continuity as SC
    except Exception:
        return None
    pts = SC.lcp_regions()
    topo = {}
    path = os.path.join(C.DATA, "iaa_survey_sites.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for r in json.load(f)["sites"]:
                t = SC.topo_text(r.get("desc", ""))
                topo[r["id"]] = [t[0], t[1], int(t[3]), int(t[2])]
    tpath = os.path.join(C.DATA, "site_topography.csv")  # full-text reading for the settlements: use it where it exists
    if os.path.exists(tpath):
        with open(tpath, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r["source"] == "IAA":
                    topo[r["id"]] = [r["topography_text"], [w for w in r["location_words"].split("; ") if w],
                                     int(r["tell"]), int(r["acropolis_lower_city"])]
    cont = []
    cpath = os.path.join(C.REPORTS, "settlement_continuity.csv")
    if os.path.exists(cpath):
        with open(cpath, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                cont.append([r["version"][0], r["region"], r["period"], int(r["total"]),
                             *(int(r[k]) if r[k] not in ("", None) else None for k in ("continuing", "new", "gone"))])
    dem = {}
    dpath = os.path.join(C.DATA, "site_dem.csv")
    if os.path.exists(dpath):
        with open(dpath, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rel = float(r["relief"]) if r["relief"] else None
                dem[r["id"]] = [r["dem_class"], round(float(r["elev"])), round(float(r["slope"]), 1),
                                round(rel) if rel is not None else None, 1 if r["hill_and_slopes"] == "True" else 0]
    clim = {"sum": {}, "rows": []}
    for name, key in (("paleoclimate_summary.csv", "sum"), ("paleoclimate_proxies.csv", "rows")):
        path = os.path.join(C.DATA, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if key == "sum":
                        clim["sum"][r["period"]] = [r["label"], r["summary"]]
                    else:
                        clim["rows"].append([r["period"], r["signal"], r["record"], r["evidence"], r["source"], r["doi"], r["read"]])
    return {"region": lambda lat, lng: SC.nearest_region(pts, lat, lng)[0], "topo": topo, "cont": cont, "dem": dem, "clim": clim,
            "mps": [[k, l] for k, l, _, _ in SC.MPS]}


def open_layers():
    """Settlement layers from scripts/import_open_settlements.py, packed for the page.
    Phase fields are dictionary-coded to keep the page small."""
    path = os.path.join(C.DATA, "settlements_open.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    lut = {f: [] for f in ("per", "ty", "mo", "st", "src")}
    idx = {f: {} for f in lut}

    def code(f, v):
        v = v or ""
        if v not in idx[f]:
            idx[f][v] = len(lut[f]); lut[f].append(v)
        return idx[f][v]
    rt = regions_and_topography()
    reg = rt["region"] if rt else (lambda lat, lng: "")
    tp = []
    for s in d["titolo"]:
        ph = [[code("per", p["per"]), p["a"], p["b"], p["ha"], p["q"], code("ty", p["ty"]),
               code("mo", p["mo"]), code("st", p["st"]), code("src", p["src"]), (p["pg"] or "")[:60]]
              for p in s["ph"]]
        tell = int(any(LUT_MO == "Mound/Tell" for LUT_MO in (p["mo"] for p in s["ph"])))
        tp.append([s["id"], s["n"], s["an"], s["alt"], s["y"], s["x"], s["rg"], s["p"], ph, reg(s["y"], s["x"]), tell,
                   (rt["dem"].get(s["id"]) if rt else None)])
    ia = None
    if d.get("iaa"):
        tt = rt["topo"] if rt else {}
        ia = [[s["id"], s["n"], s["nh"], s["y"], s["x"], s["sh"], s["shn"], s["st"], s["k"], s["ha"], s["hb"],
               s["in"], s["lg"], s["f"], s["p"], s.get("db", ""), reg(s["y"], s["x"]), *(tt.get(s["id"]) or ["", [], 0, 0]),
               rt["dem"].get(s["id"]) if rt else None]
              for s in d["iaa"]["sites"]]
    return {"tp": tp, "lut": lut, "areas": d["areas"], "hn": d["hanson"], "src": d["sources"], "pd": d["periods"],
            "ia": ia, "iaf": (d.get("iaa") or {}).get("fetched", ""),
            "cont": rt["cont"] if rt else [], "mps": rt["mps"] if rt else [], "clim": rt["clim"] if rt else None}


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
    table = PERIODS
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
        vsource = "lcp_vessels_bronze_agg.json (LCP vessel table, 28 Dec 2026; Bronze Age only - run extract_vessels.py for later periods)"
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
        "open": open_layers(),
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
    print(f"  {with_finds} LCP sites with vessels or thin sections, {len(rows)} LCP sites on the map")
    if data["open"]:
        print(f"  + {len(data['open']['tp'])} survey settlements (Titolo & Palmisano), {len(data['open']['hn'])} Roman cities (Hanson)")
        if data["open"]["ia"]:
            print(f"  + {len(data['open']['ia'])} dated IAA survey sites")
    else:
        print("  (no data/settlements_open.json: run scripts/import_open_settlements.py to add the settlement layers)")
    print(f"  page size {os.path.getsize(out_path)/1e6:.1f} MB")
    print(f"  vessels from {vsource}")
    if unmatched:
        print(f"  {len(unmatched)} vessel site names not in the site list: {', '.join(unmatched[:8])}")
    if no_xy:
        print(f"  {len(no_xy)} sites with finds but no coordinates (left off the map): {', '.join(no_xy[:8])}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(C.REPORTS, "period_map.html"))
    a = ap.parse_args()
    build(a.out)


if __name__ == "__main__":
    main()
