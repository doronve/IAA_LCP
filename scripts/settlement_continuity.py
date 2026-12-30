"""
Settlement continuity by region and main period, and a topographic description
for each settlement.

Inputs (made by the other scripts):
  data/external/villages_to_empires/archaeo_sites.csv   Titolo & Palmisano 2025
  data/cache/iaa_survey/                                 extract_iaa_survey.py
  data/settlements_open.json                             import_open_settlements.py (survey areas)
  data/lcp_sites_*.csv                                   extract_sites.py (regions)

Outputs:
  reports/settlement_continuity.xlsx   Strict and Lenient sheets (region x period: total,
                                       continuing, new, gone), a Settlements sheet, Notes
  reports/settlement_continuity.csv    the same tables, long form
  data/site_topography.csv             each settlement: region, periods, topography
                                       read from the text (IAA) or the morphology (Titolo)

Rules
  Settlements: Titolo types Settlement and Fortified Settlement; IAA survey sites that read
    as settlements, outside the Titolo survey areas (so nothing is counted twice).
  Region: the LCP region of the nearest LCP site (sites whose region is "all" are skipped).
  Main periods: Chalcolithic, Early Bronze, Intermediate Bronze, Middle Bronze, Late Bronze,
    Iron I, Iron II, Persian, Hellenistic, Roman. A Titolo phase counts in a main period it
    covers by at least half of that period. Strict: only datings that fall in one main period
    ("Iron Age" = Iron I + II is left out; "Roman-Byzantine" counts as Roman, Byzantine being
    outside the range). Lenient: broad datings count in every main period they span.
  Continuing = in this period and the one before; New = here, not in the one before;
    Gone = in the one before, not here.
  Topography from text: the first location phrase of the IAA description, sorted into
    summit, ridge/spur, slope, foot of hill, valley/wadi, plain/plateau, coast/kurkar;
    plus flags for a mentioned tell and for "acropolis / upper or lower city". In a check
    of 30 random sites, 24 were right; the misses were summit words not yet listed (fixed)
    and texts whose first place-word describes something else ("stones that slid down
    the slopes", "sites in the valley"). Check the card before relying on one.

Usage:  python scripts/settlement_continuity.py
"""
import csv, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcp_common as C
import extract_iaa_survey as X
import import_open_settlements as I

MP_OF = {"CH": "CH", "EB1": "EB", "EB2": "EB", "EB3": "EB", "IB": "IB", "MB1": "MB", "MB2": "MB", "MB3": "MB",
         "LB1": "LB", "LB2": "LB", "LB3": "LB", "IA1": "IA1", "IA2A": "IA2", "IA2B": "IA2", "IA2C": "IA2",
         "PER": "PER", "HEL": "HEL", "ER": "RO", "LR": "RO"}
MPS = [("CH", "Chalcolithic", -4500, -3800), ("EB", "Early Bronze", -3800, -2500),
       ("IB", "Intermediate Bronze", -2500, -2000), ("MB", "Middle Bronze", -2000, -1550),
       ("LB", "Late Bronze", -1550, -1150), ("IA1", "Iron I", -1150, -980), ("IA2", "Iron II", -980, -539),
       ("PER", "Persian", -539, -333), ("HEL", "Hellenistic", -333, -63), ("RO", "Roman", -63, 324)]
MPK = [m[0] for m in MPS]
LBL = {m[0]: m[1] for m in MPS}

TOPO = [
    ("summit", r"\b(hill ?top|mountain ?top|summit|crest|(?:at |on )?(?:the )?top of (?:an? |the )?(?:escarpment|cliff|elevation)|top of (?:a |the )?(?:low |high |small |isolated |rounded |flat )?(?:hill|spur|ridge|mountain|mound|knoll|rise)"
               r"|on (?:a |the )?(?:low |high |small |isolated |rounded |prominent )?(?:hill|knoll|rise|mound|elevation|hillock)\b(?!side| slope))",
     r"ראש (?:ה)?(?:גבעה|הר|רכס|שלוחה)|פסגת|פסגה|על (?:ה)?גבעה"),
    ("ridge/spur", r"\b(spur|ridge|shoulder|saddle|promontory)", r"שלוח|רכס|אוכף|כתף"),
    ("slope", r"\b(slopes?|hillside|escarpment|cliff)", r"מדרון|מורד|צלע|מצוק"),
    ("foot of hill", r"\b(foot of|base of|bottom of the slope)", r"למרגלות|בתחתית"),
    ("valley/wadi", r"\b(valley|wadi|stream ?bed|river ?bed|ravine|channel of|banks? of|nahal bed|gully)", r"ואדי|עמק|אפיק|ערוץ|גדת"),
    ("plain/plateau", r"\b(plain|flat area|level area|level ground|flat ground|plateau|tableland)", r"מישור|רמה |שטח מישורי|שטח שטוח"),
    ("coast/kurkar", r"\b(kurkar|coast|sea ?shore|beach|sand dunes?)", r"כורכר|חוף|דיונ"),
]
TOPO_C = [(c, re.compile(e, re.I), re.compile(h)) for c, e, h in TOPO]
ACRO = re.compile(r"acropolis|upper city|lower city|lower town|upper tell|lower tell|אקרופוליס|העיר התחתונה|העיר העליונה|עיר תחתית", re.I)
TELL = re.compile(r"\btell?\b|\bmound\b|תל ", re.I)


def topo_text(t):
    if not t:
        return "", [], False, False
    hits = []
    for c, e, h in TOPO_C:
        for rx in (e, h):
            m = rx.search(t)
            if m:
                hits.append((m.start(), c))
    cls = []
    for _, c in sorted(hits):
        if c not in cls:
            cls.append(c)
    return (cls[0] if cls else ""), cls, bool(ACRO.search(t)), bool(TELL.search(t))


def mp_match(t, rules):
    spec, broad = set(), set()
    t = " " + t + " "
    for rx, ks, _ in rules:
        def hit(m):
            mps = {MP_OF[k] for k in ks}
            (spec if len(mps) == 1 else broad).update(mps)
            return " " * len(m.group(0))
        t = rx.sub(hit, t)
    return spec, broad


def load_settlements():
    sites = {}
    with open(os.path.join(C.DATA, "external", "villages_to_empires", "archaeo_sites.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["Type"] not in ("Settlement", "Fortified Settlement"):
                continue
            try:
                a, b, lat, lng = float(r["StartDate"]), float(r["EndDate"]), float(r["Latitude"]), float(r["Longitude"])
            except ValueError:
                continue
            cov = [k for k, _, s, e in MPS if (min(b, e) - max(a, s)) > 0 and (min(b, e) - max(a, s)) >= 0.5 * (e - s)]
            s = sites.setdefault("T" + r["SiteID"], {"id": "T" + r["SiteID"], "src": "Titolo", "name": r["Name"].strip(),
                                                    "lat": lat, "lng": lng, "spec": set(), "broad": set(),
                                                    "morph": r["Morphology"], "ha": None, "text": "", "dated_by": ""})
            (s["spec"] if len(cov) == 1 else s["broad"]).update(cov)
            try:
                s["ha"] = max(s["ha"] or 0, float(r["SizeHa"]))
            except ValueError:
                pass
    for s in sites.values():
        s["broad"] -= s["spec"]
    with open(os.path.join(C.DATA, "settlements_open.json"), encoding="utf-8") as f:
        areas = json.load(f)["areas"]
    boxes = []
    for a in areas:
        xs = [p[0] for rr in a["rings"] for p in rr]; ys = [p[1] for rr in a["rings"] for p in rr]
        boxes.append((min(xs), max(xs), min(ys), max(ys), a["rings"]))
    in_tp = lambda x, y: any(b[0] <= x <= b[1] and b[2] <= y <= b[3] and I.inside(x, y, b[4]) for b in boxes)
    sheets = X.fetch_all(parse_only=True)
    txt = {}
    for sh in sheets:
        he = {X.props(f).get("id"): f for f in sh.get("he", [])}
        for f in sh.get("en", []) or sh.get("he", []):
            pe = X.props(f); ph = X.props(he.get(pe.get("id"), {})) if he else {}
            txt["S" + str(pe.get("id"))] = (X.text(pe.get("description_heb")), X.text(pe.get("finding_heb")),
                                            X.text(ph.get("description_heb")), X.text(ph.get("finding_heb")))
    for r in X.parse(sheets):
        if r["kind"] != "settlement" or in_tp(r["lng"], r["lat"]):
            continue
        d_en, f_en, d_he, f_he = txt[r["id"]]
        d, fi, rules = (d_en, f_en, X.EN_C) if r["lang"] == "en" else (d_he, f_he, X.HE_C)
        spec, broad = mp_match(fi, rules); by = "finds"
        if not spec and not broad:
            spec, broad = mp_match(d, rules); by = "description"
        if not spec and not broad:
            continue
        sites[r["id"]] = {"id": r["id"], "src": "IAA", "name": r["name"], "lat": r["lat"], "lng": r["lng"],
                          "spec": spec, "broad": broad - spec, "morph": "", "ha": r["ha"], "text": d, "dated_by": by}
    return list(sites.values())


def lcp_regions():
    path = sorted(glob.glob(os.path.join(C.DATA, "lcp_sites_*.csv")), key=len)[-1]
    pts = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            reg = (r.get("region") or "").strip()
            try:
                lat, lng = float(r["lat"]), float(r["lng"])
            except (TypeError, ValueError):
                continue
            if reg and reg.lower() != "all":
                pts.append((lat, lng, reg))
    return pts


def nearest_region(pts, lat, lng):
    import math
    k = math.cos(math.radians(31.5))
    best = min(pts, key=lambda p: (p[0] - lat) ** 2 + ((p[1] - lng) * k) ** 2)
    return best[2], math.hypot(best[0] - lat, (best[1] - lng) * k) * 111.2


def continuity(sites, lenient):
    rows = []
    pres = {s["id"]: (s["spec"] | s["broad"]) if lenient else s["spec"] for s in sites}
    regions = sorted({s["region"] for s in sites})
    for reg in regions + ["ALL REGIONS"]:
        ids = [s["id"] for s in sites if reg == "ALL REGIONS" or s["region"] == reg]
        for i, m in enumerate(MPK):
            cur = {x for x in ids if m in pres[x]}
            if i == 0:
                rows.append({"region": reg, "period": m, "total": len(cur), "continuing": None, "new": None, "gone": None})
                continue
            prev = {x for x in ids if MPK[i - 1] in pres[x]}
            rows.append({"region": reg, "period": m, "total": len(cur), "continuing": len(cur & prev),
                         "new": len(cur - prev), "gone": len(prev - cur)})
    return rows


def write_xlsx(path, strict, lenient, sites, notes):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    F = Font(name="Arial", size=10); FB = Font(name="Arial", size=10, bold=True); FH = Font(name="Arial", size=12, bold=True)
    fill = {"Total": "E8E8E8", "Continuing": "E6DDF7", "New": "D9EEF2", "Gone": "F7E0D4"}
    thin = Side(style="thin", color="BBBBBB")
    count = {}
    for s in sites:
        count[s["region"]] = count.get(s["region"], 0) + 1
    order = sorted(count, key=lambda r: -count[r]) + ["ALL REGIONS"]

    def safe(v):
        return v

    wb = Workbook(); wb.remove(wb.active)
    for title, rows, note in (("Strict", strict, "Settlements per region and period - strict: only datings within one main period count"),
                              ("Lenient", lenient, 'Settlements per region and period - lenient: broad datings (e.g. "Iron Age") count in every main period they span')):
        ws = wb.create_sheet(title); ws["A1"] = note; ws["A1"].font = FH
        ws.append([]); ws.append(["Region", "Measure"] + [LBL[m] for m in MPK])
        for c in ws[3]:
            c.font = FB; c.alignment = Alignment(wrap_text=True, vertical="bottom")
        by = {(r["region"], r["period"]): r for r in rows}
        for reg in order:
            for meas, col in (("Total", "total"), ("Continuing", "continuing"), ("New", "new"), ("Gone", "gone")):
                ws.append([reg if meas == "Total" else None, meas] + [by[(reg, m)][col] for m in MPK])
                for c in ws[ws.max_row]:
                    c.font = FB if (meas == "Total" or c.column == 1) else F
                    if c.column >= 2:
                        c.fill = PatternFill("solid", fgColor=fill[meas])
                    if meas == "Gone":
                        c.border = Border(bottom=thin)
        ws.column_dimensions["A"].width = 24; ws.column_dimensions["B"].width = 12
        for i in range(3, 3 + len(MPK)):
            ws.column_dimensions[get_column_letter(i)].width = 12
        ws.freeze_panes = "C4"
    ws = wb.create_sheet("Settlements")
    ws.append(["id", "source", "name", "region", "km to nearest LCP site", "lat", "lng", "periods (specific)",
               "periods (broad only)", "hectares", "dated by (IAA)", "topography (text)", "all location words",
               "tell", "acropolis / lower city", "morphology (Titolo)", "DEM class", "elevation (m)", "slope (deg)",
               "relief within site (m)", "spans hill and slopes"])
    for c in ws[1]:
        c.font = FB
    for s in sorted(sites, key=lambda s: (s["region"], s["name"])):
        ws.append([s["id"], s["src"], s["name"], s["region"], round(s["region_km"], 1), s["lat"], s["lng"],
                   ", ".join(LBL[m] for m in MPK if m in s["spec"]), ", ".join(LBL[m] for m in MPK if m in s["broad"]),
                   s["ha"], s["dated_by"], s["topo"], "; ".join(s["topo_all"]), "yes" if s["tell"] else "",
                   "yes" if s["acro"] else "", s["morph"], s["dem_class"], s["elev"], s["slope_deg"], s["relief"],
                   "yes" if s["hill_and_slopes"] else ""])
        for c in ws[ws.max_row]:
            c.font = F
            if isinstance(c.value, str) and c.value.startswith("="):
                c.data_type = "s"  # text from the data, never a formula
    for col, w in zip("ABCDEFGHIJKLMNOPQRSTU", [10, 8, 34, 22, 10, 10, 10, 44, 30, 9, 12, 14, 30, 6, 10, 22, 14, 10, 9, 12, 10]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws = wb.create_sheet("Notes")
    for n in notes:
        ws.append([n]); ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True, vertical="top"); ws.cell(ws.max_row, 1).font = F
    ws["A1"].font = FH; ws.column_dimensions["A"].width = 120
    wb.save(path)


def main():
    sites = load_settlements()
    pts = lcp_regions()
    for s in sites:
        s["region"], s["region_km"] = nearest_region(pts, s["lat"], s["lng"])
        s["topo"], s["topo_all"], s["acro"], s["tell"] = topo_text(s["text"])
        if s["src"] == "Titolo":
            s["tell"] = s["morph"] == "Mound/Tell"
    dem = {}
    dpath = os.path.join(C.DATA, "site_dem.csv")  # from site_dem.py, if run
    if os.path.exists(dpath):
        with open(dpath, encoding="utf-8") as f:
            dem = {r["id"]: r for r in csv.DictReader(f)}
    for s in sites:
        r = dem.get(s["id"], {})
        s["dem_class"] = r.get("dem_class", ""); s["elev"] = r.get("elev", ""); s["slope_deg"] = r.get("slope", "")
        s["relief"] = r.get("relief", ""); s["hill_and_slopes"] = r.get("hill_and_slopes", "") == "True"
        for k in ("elev", "slope_deg", "relief"):
            s[k] = round(float(s[k]), 1) if s[k] not in ("", None) else ""
    strict, lenient = continuity(sites, False), continuity(sites, True)
    for rows in (strict, lenient):
        prev = {}
        for r in rows:
            if r["continuing"] is not None:
                assert r["continuing"] + r["new"] == r["total"]
                assert r["continuing"] + r["gone"] == prev[r["region"]]
            prev[r["region"]] = r["total"]
    n_iaa = sum(1 for s in sites if s["src"] == "IAA")
    n_desc = sum(1 for s in sites if s["dated_by"] == "description")
    kms = sorted(s["region_km"] for s in sites)
    dt = lambda y: f"{-y} BC" if y < 0 else f"AD {y}"
    notes = [
        "How the counts were made",
        "Settlements: Titolo & Palmisano 2025 (From Villages to Empires, v1.2, CC-BY 4.0), types Settlement and Fortified Settlement; "
        "plus Archaeological Survey of Israel (IAA, survey.iaa.org.il) sites that read as settlements, outside the Titolo & Palmisano "
        "survey areas so that no site is counted twice. Roman cities (Hanson) and LCP sites are not counted.",
        f"Region: the LCP region of the nearest LCP site (median distance {kms[len(kms)//2]:.1f} km, 90% within {kms[int(len(kms)*0.9)]:.1f} km).",
        "Main periods: " + "; ".join(f"{m[1]} {dt(m[2])} to {dt(m[3])}" for m in MPS) + ".",
        "A Titolo phase counts in a main period it covers by at least half of that period's length. Strict: only phases that fall in one "
        "main period count; a phase such as 'Iron Age' (Iron I + II) is left out. 'Roman-Byzantine' counts as Roman, since Byzantine is "
        f"outside the range. IAA sites: periods read from the finds line of the survey text, or from the description when the finds line "
        f"names none ({n_desc} of {n_iaa} IAA sites); a term such as 'Iron Age' counts only in the lenient sheet.",
        "Continuing: in this period and the one before. New: in this period, not in the one before (it may have existed earlier). "
        "Gone: in the period before, not in this one. Continuing + New = Total; Continuing + Gone = previous Total.",
        "Topography (Settlements sheet): for IAA sites, the first location phrase in the survey description (summit, ridge/spur, slope, "
        "foot of hill, valley/wadi, plain/plateau, coast/kurkar), every location word found, and whether a tell or an acropolis / upper "
        "or lower city is mentioned. For Titolo sites, the dataset's morphology (tell, flat site on a natural mound, flat site).",
        "Elevation model (if site_dem.py was run): Copernicus GLO-30 (30 m surface model). DEM class = slope position after Weiss (2001) "
        "from the topographic position index within ~300 m; relief = highest minus lowest point inside a circle of the site's stated area; "
        "20 m or more marks a site that spans a hill and its slopes. The text and the model agree for about half of the IAA settlements: "
        "the text describes the spot, the model its setting.",
        "Caution: a site missing from a period in survey data does not prove it was empty then; surveys differ in intensity and in how "
        "they date. Counts are of sites, not of settled area or population.",
    ]
    os.makedirs(C.REPORTS, exist_ok=True)
    write_xlsx(os.path.join(C.REPORTS, "settlement_continuity.xlsx"), strict, lenient, sites, notes)
    with open(os.path.join(C.REPORTS, "settlement_continuity.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["version", "region", "period", "period_name", "total", "continuing", "new", "gone"])
        w.writeheader()
        for ver, rows in (("strict", strict), ("lenient", lenient)):
            for r in rows:
                w.writerow({"version": ver, "period_name": LBL[r["period"]], **r})
    with open(os.path.join(C.DATA, "site_topography.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "source", "name", "region", "lat", "lng", "topography_text", "location_words", "tell",
                    "acropolis_lower_city", "morphology_titolo", "dated_by", "periods_specific", "periods_broad",
                    "dem_class", "elev_m", "slope_deg", "relief_in_site_m", "hill_and_slopes"])
        for s in sites:
            w.writerow([s["id"], s["src"], s["name"], s["region"], s["lat"], s["lng"], s["topo"], "; ".join(s["topo_all"]),
                        int(s["tell"]), int(s["acro"]), s["morph"], s["dated_by"],
                        " ".join(m for m in MPK if m in s["spec"]), " ".join(m for m in MPK if m in s["broad"]),
                        s["dem_class"], s["elev"], s["slope_deg"], s["relief"], int(s["hill_and_slopes"])])
    print(f"{len(sites)} settlements ({len(sites) - n_iaa} Titolo, {n_iaa} IAA), {len({s['region'] for s in sites})} regions")
    allr = [r for r in strict if r["region"] == "ALL REGIONS"]
    for r in allr:
        print(f"  {LBL[r['period']]:20} total {r['total']:5}  continuing {r['continuing'] if r['continuing'] is not None else '':>5}"
              f"  new {r['new'] if r['new'] is not None else '':>5}  gone {r['gone'] if r['gone'] is not None else '':>5}")
    print("Wrote reports/settlement_continuity.xlsx, reports/settlement_continuity.csv, data/site_topography.csv")


if __name__ == "__main__":
    main()
