"""
Import open settlement datasets into one file the period map can read.

Sources (both kept under data/external/, unchanged):

  1. Titolo, A. & Palmisano, A. (2025). From Villages to Empires: Archaeological
     Settlements of the South Levant from the Chalcolithic to the Byzantine Period.
     Version 1.2. CC-BY 4.0. https://doi.org/10.5281/zenodo.15111732
     https://github.com/UnitoAssyrianGovernance/villages-to-empire-dataset
     Files: data/external/villages_to_empires/archaeo_sites.csv, dataset.gpkg
     One row per site phase: period, start/end date, size in hectares, type,
     morphology, source and pages. Coverage: Samaria and Judah (central hill
     country, Shephelah, Jordan valley edge) only, 31.13-32.57 N.

  2. Hanson, J. W. (2016). Cities Database (OXREP databases). Version 1.0.
     https://doi.org/10.5287/bodleian:eqapevAn8  (ORA terms of use; cite both
     the database and Hanson 2016, An Urban Geography of the Roman World,
     100 B.C. to A.D. 300, Archaeopress).
     File: data/external/hanson2016_levant.json, the 60 cities of the provinces
     Syria, Syria Palestina and Arabia, with their areas, monuments and civic
     status, taken from the ORA workbook "OxREP data.xlsx" on 29 Dec 2026.

  3. Archaeological Survey of Israel (IAA), survey.iaa.org.il, through
     data/iaa_survey_sites.json made by scripts/extract_iaa_survey.py (optional).
     Periods and sizes there are read from the site texts. Sites inside the
     Titolo & Palmisano survey areas are flagged ("in": 1) so the map can hide
     them by default and show the IAA layer where Titolo has no data.

Output: data/settlements_open.json

Periods follow the chronology of Titolo & Palmisano (their README). A site phase
is put in every map period that its date range covers by at least half of that
period's length. A phase that covers more than two map periods, or periods of
different groups, is marked broad ("b": 1), e.g. "Iron Age II" or
"Roman-Byzantine"; "Middle Bronze Age II-III" or "Roman" (Early + Late Roman),
the finest the source gives, are not.

Usage:
  python scripts/import_open_settlements.py
"""
import csv, json, math, os, sqlite3, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcp_common as C

EXT = os.path.join(C.DATA, "external")
TP_DIR = os.path.join(EXT, "villages_to_empires")
OUT = os.path.join(C.DATA, "settlements_open.json")

# key, start, end (years; BC negative). Same keys as the period map.
PERIOD_DATES = [
    ("CH", -4500, -3800), ("EB1", -3800, -3050), ("EB2", -3050, -2850),
    ("EB3", -2850, -2500), ("IB", -2500, -2000), ("MB1", -2000, -1750),
    ("MB2", -1750, -1650), ("MB3", -1650, -1550), ("LB1", -1550, -1400),
    ("LB2", -1400, -1200), ("LB3", -1200, -1150), ("IA1", -1150, -980),
    ("IA2A", -980, -830), ("IA2B", -830, -720), ("IA2C", -720, -539),
    ("PER", -539, -333), ("HEL", -333, -63), ("ER", -63, 70), ("LR", 70, 324),
]


GROUP = {"CH": "CH", "EB1": "EB", "EB2": "EB", "EB3": "EB", "IB": "IB", "MB1": "MB", "MB2": "MB",
         "MB3": "MB", "LB1": "LB", "LB2": "LB", "LB3": "LB", "IA1": "IA", "IA2A": "IA", "IA2B": "IA",
         "IA2C": "IA", "PER": "PER", "HEL": "HEL", "ER": "RO", "LR": "RO"}


def is_broad(ks):
    return len(ks) > 2 or len({GROUP[k] for k in ks}) > 1


def keys_for(start, end):
    out = []
    for k, a, b in PERIOD_DATES:
        ov = min(end, b) - max(start, a)
        if ov > 0 and ov >= 0.5 * (b - a):
            out.append(k)
    return out


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ---------- UTM 36N -> WGS84 (for the survey-area polygons)
def utm_to_ll(e, n, zone=36):
    a, f = 6378137.0, 1 / 298.257223563
    k0, e2 = 0.9996, f * (2 - f)
    ep2 = e2 / (1 - e2)
    x, y = e - 500000.0, n
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
          + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    c1, t1 = ep2 * math.cos(p1) ** 2, math.tan(p1) ** 2
    n1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                          + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(lat), (zone - 1) * 6 - 180 + 3 + math.degrees(lon)


def gpkg_polygons(blob):
    """Rings of a GeoPackage POLYGON / MULTIPOLYGON blob, as lists of (x, y)."""
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 7]
    w = memoryview(blob)[8 + env:]
    pos = 0

    def geom():
        nonlocal pos
        bo = "<" if w[pos] == 1 else ">"
        (gt,) = struct.unpack_from(bo + "I", w, pos + 1); pos += 5
        gt %= 1000
        rings = []
        if gt == 3:
            (nr,) = struct.unpack_from(bo + "I", w, pos); pos += 4
            for _ in range(nr):
                (npt,) = struct.unpack_from(bo + "I", w, pos); pos += 4
                pts = struct.unpack_from(bo + "%dd" % (2 * npt), w, pos); pos += 16 * npt
                rings.append(list(zip(pts[0::2], pts[1::2])))
        elif gt == 6:
            (ng,) = struct.unpack_from(bo + "I", w, pos); pos += 4
            for _ in range(ng):
                rings += geom()
        return rings
    return geom()


def thin(ring, tol=150.0):
    """Drop points closer than tol metres to the last kept one."""
    out = [ring[0]]
    for p in ring[1:]:
        if math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) >= tol:
            out.append(p)
    return out


def survey_areas(path):
    con = sqlite3.connect(path)
    areas = []
    for geom, ref, name, sqkm, mapno in con.execute(
            "select geom, reference, area, area_sqkm, map_number from archaeo_survey_areas"):
        rings = []
        for r in gpkg_polygons(geom):
            r = thin(r)
            if len(r) >= 3:
                rings.append([[round(c, 4) for c in reversed(utm_to_ll(x, y))] for x, y in r])
        areas.append({"ref": ref or "", "name": name or (f"map {mapno}" if mapno else ""),
                      "km2": round(sqkm or 0, 1), "rings": rings})
    return areas


def titolo():
    path = os.path.join(TP_DIR, "archaeo_sites.csv")
    sites = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            # a few names in the source CSV hold broken characters (U+FFFD); mark them "?"
            r = {k: (v or "").replace("\ufffd", "?") for k, v in r.items()}
            lat, lng = num(r["Latitude"]), num(r["Longitude"])
            a, b = num(r["StartDate"]), num(r["EndDate"])
            if lat is None or lng is None or a is None or b is None:
                continue
            sid = r["SiteID"]
            s = sites.get(sid)
            if not s:
                an = r["AncientName"] if r["AncientName"] not in ("", "NA") else ""
                s = sites[sid] = {"id": "T" + sid, "n": r["Name"].strip(), "an": an.strip(),
                                  "alt": r["NameAlt"] if r["NameAlt"] not in ("", "NA") else "",
                                  "y": round(lat, 5), "x": round(lng, 5), "rg": r["Region"],
                                  "ph": [], "p": {}}
            ks = keys_for(a, b)
            ha = num(r["SizeHa"])
            s["ph"].append({"per": r["Period"], "a": int(a), "b": int(b), "ha": ha, "q": r["SizeQual"],
                            "ty": r["Type"], "mo": r["Morphology"], "st": r["ArchaeoStatus"],
                            "src": r["Source"], "pg": r["Pages"], "sub": r["Subtype"].strip("{}"),
                            "nt": r["Notes"]})
            for k in ks:
                prev = s["p"].get(k)
                cur = [ha if ha is not None else -1, 1 if is_broad(ks) else 0,
                       1 if r["Type"] == "Fortified Settlement" else 0]
                # keep the most specific phase, then the larger size
                if not prev or (cur[1], -cur[0]) < (prev[1], -prev[0]):
                    s["p"][k] = cur
    return list(sites.values())


def hanson():
    path = os.path.join(EXT, "hanson2016_levant.json")
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    out = []
    for r in rows:
        start = int(r["s"]) if r["s"] not in ("", "NULL") else -323
        ks = ["ER", "LR"] if start < 70 else ["LR"]
        area = None
        if r["ar"]:
            try:
                area = float(r["ar"][0].split(":")[0])
            except ValueError:
                pass
        out.append({"id": "H" + r["k"].split("_")[-1], "n": r["a"], "mod": r["m"], "pr": r["p"],
                    "co": r["c"], "y": r["y"], "x": r["x"], "s": start, "ha": area,
                    "ar": r["ar"], "mo": r["mo"], "cs": r["cs"], "bib": r["b"], "p": ks,
                    "grid": any(m.lower().startswith("urban grid") for m in r["mo"])})
    return out


def inside(x, y, rings):
    hit = False
    for r in rings:
        j = len(r) - 1
        for i in range(len(r)):
            xi, yi = r[i]; xj, yj = r[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                hit = not hit
            j = i
    return hit


def iaa(areas):
    """IAA survey sites from extract_iaa_survey.py, if it has been run."""
    path = os.path.join(C.DATA, "iaa_survey_sites.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    boxes = []
    for a in areas:
        xs = [p[0] for r in a["rings"] for p in r]; ys = [p[1] for r in a["rings"] for p in r]
        boxes.append((min(xs), max(xs), min(ys), max(ys), a["rings"]))
    out = []
    for s in d["sites"]:
        if not s["periods"]:
            continue
        x, y = s["lng"], s["lat"]
        in_tp = any(b[0] <= x <= b[1] and b[2] <= y <= b[3] and inside(x, y, b[4]) for b in boxes)
        ks = [k for k, _, _ in PERIOD_DATES if k in s["periods"]]
        ha = s["ha"] if s["ha"] is not None else -1
        out.append({"id": s["id"], "n": s["name"], "nh": s["name_he"], "y": s["lat"], "x": s["lng"],
                    "sh": s["sheet"], "shn": s["sheet_name"], "st": s["site"], "k": s["kind"],
                    "ha": s["ha"], "hb": s["size_basis"], "in": 1 if in_tp else 0, "lg": s["lang"],
                    "db": s.get("dated_by", ""), "f": s["finds"][:200],
                    # periods read only from the description count as uncertain, drawn like broad ones
                    "p": {k: [ha, 1 if (s["periods"][k] or s.get("dated_by") == "description") else 0, 0] for k in ks}})
    return {"sites": out, "fetched": d.get("fetched", "")}


def main():
    areas = survey_areas(os.path.join(TP_DIR, "dataset.gpkg"))
    data = {
        "periods": [{"k": k, "a": a, "b": b} for k, a, b in PERIOD_DATES],
        "titolo": titolo(),
        "areas": areas,
        "hanson": hanson(),
        "iaa": iaa(areas),
        "sources": {
            "titolo": "Titolo & Palmisano 2025, From Villages to Empires, v1.2 (CC-BY 4.0), doi:10.5281/zenodo.15111732",
            "hanson": "Hanson 2016, Cities Database (OXREP), doi:10.5287/bodleian:eqapevAn8",
            "iaa": "Archaeological Survey of Israel (Israel Antiquities Authority), survey.iaa.org.il",
        },
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    t = data["titolo"]
    print(f"Wrote {OUT}")
    print(f"  {len(t)} settlement sites, {sum(len(s['ph']) for s in t)} phases (Titolo & Palmisano)")
    print(f"  {len(data['areas'])} survey areas, {len(data['hanson'])} Roman cities (Hanson)")
    if data["iaa"]:
        ii = data["iaa"]["sites"]
        print(f"  {len(ii)} dated IAA survey sites, {sum(1 for s in ii if not s['in'])} outside the Titolo & Palmisano areas")
    else:
        print("  no data/iaa_survey_sites.json: run scripts/extract_iaa_survey.py to add the IAA survey layer")
    for k, _, _ in PERIOD_DATES:
        n = sum(1 for s in t if k in s["p"])
        big = sum(1 for s in t if k in s["p"] and s["p"][k][0] >= 10)
        print(f"  {k:5} {n:5} sites, {big:3} of 10 ha or more")


if __name__ == "__main__":
    main()
