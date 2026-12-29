"""
Archaeological Survey of Israel (survey.iaa.org.il): download the site list of
every survey map sheet once, keep it in a cache, and turn the free-text site
descriptions into periods and sizes the period map can use.

What it fetches (politely: one request every 1.5 s, cached, resumable):
  GetMaps                                  the 153 map sheets      (1 request)
  Service_Eng.aspx/GetPolygonsSites        sites of a sheet, English text   (1 per sheet)
  Service.aspx/GetPolygonsSites            the same sites, Hebrew text      (1 per sheet)
About 310 requests, 8 minutes the first time; later runs read the cache
(data/cache/iaa_survey/) and fetch nothing unless you pass --refresh.

What it writes:
  data/iaa_survey_sites.csv    one row per site: sheet, site number, name, lat/lng,
                               periods found, size, size basis, site kind, finds text
  data/iaa_survey_sites.json   the same, read by import_open_settlements.py

How periods and sizes are read (text mining - check before you rely on a site):
  - Periods come from the finds line ("Pottery: Iron II, Persian, Roman.") when
    it names any; otherwise from the description ("dated_by" says which). The
    description also tells the history of research and later events (a church
    "after the Persian conquest"), so periods read from it are less certain. English text is used where it
    exists, Hebrew otherwise.
  - "MB I" / "Middle Bronze I" is read as the Intermediate Bronze Age (EB IV),
    as in the older survey volumes; "MB IIA/B/C" as MB I/II/III of the newer
    scheme. "MB II" alone, "Iron II", "Early Bronze" and the like are broad.
  - Size: "c. 5 dunams" -> 0.5 ha; otherwise a first-sentence extent such as
    "remains (c. 40x75 m)" -> 0.3 ha. Most sites state no size.
  - Kind: "settlement" when the text speaks of a ruin, settlement, village,
    tell, town, farmstead or building remains, or the name starts with
    H./Horbat/Kh./Tel/Tell; "installation" for sites that are only cisterns,
    pens, tombs, caves, winepresses, quarries, terraces, cairns and the like.

Usage (from the repo folder; needs internet access to survey.iaa.org.il):
  python scripts/extract_iaa_survey.py              # fetch what is missing, then parse
  python scripts/extract_iaa_survey.py --parse-only # parse the cache, fetch nothing
  python scripts/extract_iaa_survey.py --refresh    # fetch every sheet again

Etiquette: the site has no robots.txt and no published terms for its JSON
service. Keep the cache, do not run --refresh often, and ask the IAA before
publishing or sharing the downloaded texts (see docs/10, section 8).
"""
import argparse, csv, html, json, os, re, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcp_common as C

BASE = "https://survey.iaa.org.il/aspxService/"
CACHE = os.path.join(C.DATA, "cache", "iaa_survey")
UA = "IAA_LCP research script (Tel Aviv University student project; contact doronveeder@mail.tau.ac.il)"
PAUSE = 1.5


# ---------------------------------------------------------------- fetching
def get(path, params=""):
    url = BASE + path + (("?" + params) if params else "")
    req = urllib.request.Request(url, headers={"Content-Type": "application/json", "User-Agent": UA,
                                               "Accept": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.loads(r.read().decode("utf-8"))["d"]
            return json.loads(d) if isinstance(d, str) else d
        except Exception as e:
            if attempt == 3:
                raise
            print(f"    retry after {type(e).__name__}: {e}")
            time.sleep(5 * (attempt + 1))


def cached(name, fetch, refresh):
    path = os.path.join(CACHE, name)
    if os.path.exists(path) and not refresh:
        with open(path, encoding="utf-8") as f:
            return json.load(f), False
    data = fetch()
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"fetched": time.strftime("%Y-%m-%d %H:%M"), "data": data}, f, ensure_ascii=False)
    os.replace(tmp, path)
    with open(path, encoding="utf-8") as f:
        return json.load(f), True


def fetch_all(refresh=False, parse_only=False):
    os.makedirs(CACHE, exist_ok=True)
    if parse_only:
        if not os.path.exists(os.path.join(CACHE, "maps.json")):
            raise SystemExit("No cache yet: run without --parse-only first.")
        refresh = False
    maps, fresh = cached("maps.json", lambda: get("Service_Eng.aspx/GetMaps"), refresh)
    maps = maps["data"]
    print(f"{len(maps)} map sheets")
    sheets = []
    n_new = 0
    for i, m in enumerate(sorted(maps, key=lambda m: m["id"])):
        out = {"map": m}
        for lang, svc in (("en", "Service_Eng.aspx"), ("he", "Service.aspx")):
            name = f"sheet_{m['id']}_{lang}.json"
            if parse_only and not os.path.exists(os.path.join(CACHE, name)):
                out[lang] = []
                continue
            def fetch(svc=svc, mid=m["id"]):
                time.sleep(PAUSE)
                return get(f"{svc}/GetPolygonsSites", f"MapId={mid}&sitesId=null")
            d, new = cached(name, fetch, refresh)
            n_new += new
            g = d["data"]
            out[lang] = g.get("features", []) if isinstance(g, dict) else (g or [])
        sheets.append(out)
        if (i + 1) % 10 == 0:
            print(f"  {i + 1}/{len(maps)} sheets ({n_new} requests this run)")
    return sheets


# ---------------------------------------------------------------- parsing
def text(h):
    h = re.sub(r"<br\s*/?>|</p>|</div>", " ", h or "", flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    return re.sub(r"\s+", " ", html.unescape(h)).strip()


R = r"(?:\s*(?:-|–|and|to)\s*)"
# (regex, keys, broad). Order matters: specific before general; matched text is blanked.
EN = [
    (r"chalcolithic", ["CH"], 0),
    (r"(?:early bronze(?: age)?|eb) ?(?:iv|4)\b|intermediate bronze(?: age)?", ["IB"], 0),
    (r"(?:middle bronze(?: age)?|mb) ?(?:iia|ii a|2a)\s*(?:-|–|/)\s*(?:b|iib)\b", ["MB1", "MB2"], 0),
    (r"(?:middle bronze(?: age)?|mb) ?(?:iib|ii b|2b)\s*(?:-|–|/)\s*(?:c|iic)\b", ["MB2", "MB3"], 0),
    (r"(?:middle bronze(?: age)?|mb) ?(?:iia|ii a|2a)\b", ["MB1"], 0),
    (r"(?:middle bronze(?: age)?|mb) ?(?:iib|ii b|2b)\b", ["MB2"], 0),
    (r"(?:middle bronze(?: age)?|mb) ?(?:iic|ii c|2c)\b", ["MB3"], 0),
    (r"(?:middle bronze(?: age)?|mb) ?(?:ii|2)\b", ["MB1", "MB2", "MB3"], 1),
    (r"(?:middle bronze(?: age)?|mb) ?(?:i|1)\b", ["IB"], 0),
    (r"(?:early bronze(?: age)?|eb) ?(?:i|1)" + R + r"(?:ii|2)\b", ["EB1", "EB2"], 0),
    (r"(?:early bronze(?: age)?|eb) ?(?:ii|2)" + R + r"(?:iii|3)\b", ["EB2", "EB3"], 0),
    (r"(?:early bronze(?: age)?|eb) ?(?:iii|3)\b", ["EB3"], 0),
    (r"(?:early bronze(?: age)?|eb) ?(?:ii|2)\b", ["EB2"], 0),
    (r"(?:early bronze(?: age)?|eb) ?(?:i[ab]?|1)\b", ["EB1"], 0),
    (r"early bronze(?: age)?", ["EB1", "EB2", "EB3"], 1),
    (r"middle bronze(?: age)?", ["MB1", "MB2", "MB3"], 1),
    (r"(?:late bronze(?: age)?|lb) ?(?:iii|3)\b", ["LB3"], 0),
    (r"(?:late bronze(?: age)?|lb) ?(?:ii[ab]?|2)\b", ["LB2"], 0),
    (r"(?:late bronze(?: age)?|lb) ?(?:i[ab]?|1)\b", ["LB1"], 0),
    (r"late bronze(?: age)?", ["LB1", "LB2", "LB3"], 0),
    (r"iron(?: age)? ?(?:iia|ii a|2a)\b", ["IA2A"], 0),
    (r"iron(?: age)? ?(?:iib|ii b|2b)\b", ["IA2B"], 0),
    (r"iron(?: age)? ?(?:iic|ii c|2c)\b", ["IA2C"], 0),
    (r"iron(?: age)? ?(?:ii|2)\b", ["IA2A", "IA2B", "IA2C"], 1),
    (r"iron(?: age)? ?(?:i[ab]?|1)\b", ["IA1"], 0),
    (r"iron age", ["IA1", "IA2A", "IA2B", "IA2C"], 1),
    (r"persian|achaemenid", ["PER"], 0),
    (r"hellenistic|hasmonean|ptolemaic|seleucid", ["HEL"], 0),
    (r"early roman|herodian", ["ER"], 0),
    (r"late roman|middle roman", ["LR"], 0),
    (r"\broman", ["ER", "LR"], 0),
]
HE = [
    (r"כלקולית", ["CH"], 0),
    (r"ברונזה הביניים|ברונזה (?:קדומה|קדומ) ?(?:4|ד)", ["IB"], 0),
    (r"ברונזה (?:התיכונה|תיכונה) ?(?:ב|2)", ["MB1", "MB2", "MB3"], 1),
    (r"ברונזה (?:התיכונה|תיכונה) ?(?:א|1)", ["MB1"], 0),
    (r"ברונזה (?:הקדומה|קדומה) ?(?:א|1)", ["EB1"], 0),
    (r"ברונזה (?:הקדומה|קדומה) ?(?:ב|2)", ["EB2"], 0),
    (r"ברונזה (?:הקדומה|קדומה) ?(?:ג|3)", ["EB3"], 0),
    (r"ברונזה (?:הקדומה|קדומה)", ["EB1", "EB2", "EB3"], 1),
    (r"ברונזה (?:התיכונה|תיכונה)", ["MB1", "MB2", "MB3"], 1),
    (r"ברונזה (?:המאוחרת|מאוחרת)", ["LB1", "LB2", "LB3"], 0),
    (r"ברזל (?:א|1)", ["IA1"], 0),
    (r"ברזל (?:ב|2)", ["IA2A", "IA2B", "IA2C"], 1),
    (r"ברזל (?:ג|3)", ["PER"], 0),
    (r"(?:תקופת )?ה?ברזל", ["IA1", "IA2A", "IA2B", "IA2C"], 1),
    (r"פרסית", ["PER"], 0),
    (r"הלניסטית|חשמונאית", ["HEL"], 0),
    (r"רומית (?:הקדומה|קדומה)|הרודיאנית", ["ER"], 0),
    (r"רומית (?:המאוחרת|מאוחרת)", ["LR"], 0),
    (r"רומית", ["ER", "LR"], 0),
]
EN_C = [(re.compile(r"\b" + r, re.I), k, b) for r, k, b in EN]
HE_C = [(re.compile(r), k, b) for r, k, b in HE]


def periods(t, rules):
    """{key: broad} for the periods named in text t."""
    found = {}
    t = " " + t + " "
    for rx, ks, broad in rules:
        def hit(m):
            for k in ks:
                found[k] = min(found.get(k, 1), broad)
            return " " * len(m.group(0))
        t = rx.sub(hit, t)
    return found


DUNAM = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(?:dunams?|dunums?|דונם|ד')", re.I)
DIMS = re.compile(r"\(?\s*(?:c\.|ca\.|about|כ-?)?\s*(\d{2,4})\s*[x×X]\s*(\d{2,4})\s*(?:m|מ')\b")


def size(desc_en, desc_he):
    for t in (desc_en, desc_he):
        m = DUNAM.search(t or "")
        if m:
            v = float(m.group(2) or m.group(1))
            if 0 < v < 3000 and "scores of" not in t[max(0, m.start() - 12):m.start()]:
                return round(v / 10, 2), "dunams in text"
    for t in (desc_en, desc_he):
        m = DIMS.search((t or "")[:160])  # an extent given near the start describes the whole site
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a >= 20 and b >= 20:
                return round(a * b / 10000, 2), "extent in first sentence"
    return None, ""


SETTLE = re.compile(r"\b(ruins?|structural remains|settlement|village|hamlet|town|city|tell?|farmstead|farm|building remains|"
                    r"remains of (?:buildings?|structures|walls)|dwellings?|houses?|fort(?:ress)?)\b|"
                    r"חורבה|יישוב|ישוב|כפר|תל |חווה|שרידי (?:מבנים|בניין|קירות)|מצודה|מבצר", re.I)
NAME_SETTLE = re.compile(r"^(?:H\.|Horbat|Hurvat|Kh\.|Khirbet|Khirbat|Tel |Tell |חורבת|ח'|תל )", re.I)


def kind(name, desc):
    if NAME_SETTLE.search(name or "") or SETTLE.search(desc or ""):
        return "settlement"
    return "installation" if desc else ""


def props(f):
    return {p["key"]: p.get("value") or "" for p in f.get("properties", [])}


def parse(sheets):
    rows = []
    for s in sheets:
        m = s["map"]
        he = {props(f).get("id"): f for f in s.get("he", [])}
        for f in s.get("en", []) or s.get("he", []):
            pe = props(f)
            ph = props(he.get(pe.get("id"), {})) if he else {}
            sid = pe.get("id")
            lng, lat = (f.get("geometry") or {}).get("coordinates", [None, None])[:2]
            if lat is None or lng is None:
                continue
            d_en, f_en = text(pe.get("description_heb")), text(pe.get("finding_heb"))
            d_he, f_he = text(ph.get("description_heb")), text(ph.get("finding_heb"))
            if (d_en or f_en) and re.search(r"[A-Za-z]", d_en + f_en):
                lang, desc, finds, rules = "en", d_en, f_en, EN_C
            else:
                lang, desc, finds, rules = "he", d_he, f_he, HE_C
            p = periods(finds, rules)
            dated_by = "finds" if p else ""
            if not p:
                p = periods(desc, rules)
                dated_by = "description" if p else ""
            ha, basis = size(d_en, d_he)
            name = text(pe.get("name_heb"))
            name_he = text(ph.get("name_heb"))
            k = kind(name or name_he, d_en or d_he)
            if basis.startswith("extent") and k != "settlement":
                ha, basis = None, ""  # the size of a pen or a cistern is not a site size
            rows.append({
                "id": f"S{sid}", "sheet": m.get("map_num"), "sheet_name": m.get("name"), "site": pe.get("site_num"),
                "name": name or name_he, "name_he": name_he if name_he != name else "",
                "lat": round(float(lat), 6), "lng": round(float(lng), 6),
                "periods": {k: v for k, v in p.items()}, "dated_by": dated_by, "ha": ha, "size_basis": basis,
                "kind": k, "lang": lang,
                "finds": finds[:400], "desc": desc[:600],
                "bib": text(pe.get("bibliography_heb") or ph.get("bibliography_heb"))[:300],
            })
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="fetch every sheet again")
    ap.add_argument("--parse-only", action="store_true", help="use the cache only")
    a = ap.parse_args()
    sheets = fetch_all(a.refresh, a.parse_only)
    rows = parse(sheets)
    keys = ["CH", "EB1", "EB2", "EB3", "IB", "MB1", "MB2", "MB3", "LB1", "LB2", "LB3",
            "IA1", "IA2A", "IA2B", "IA2C", "PER", "HEL", "ER", "LR"]
    with open(os.path.join(C.DATA, "iaa_survey_sites.json"), "w", encoding="utf-8") as f:
        json.dump({"source": "Archaeological Survey of Israel, survey.iaa.org.il",
                   "fetched": time.strftime("%Y-%m-%d"), "sites": rows}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(C.DATA, "iaa_survey_sites.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "sheet", "sheet_name", "site", "name", "name_he", "lat", "lng", "periods",
                    "broad_periods", "dated_by", "ha", "size_basis", "kind", "text_language", "finds", "description", "bibliography"])
        for r in rows:
            w.writerow([r["id"], r["sheet"], r["sheet_name"], r["site"], r["name"], r["name_he"], r["lat"], r["lng"],
                        " ".join(k for k in keys if k in r["periods"]),
                        " ".join(k for k in keys if r["periods"].get(k) == 1), r["dated_by"],
                        r["ha"] if r["ha"] is not None else "", r["size_basis"], r["kind"], r["lang"],
                        r["finds"], r["desc"], r["bib"]])
    dated = [r for r in rows if r["periods"]]
    print(f"{len(rows)} sites; {len(dated)} with a period from Chalcolithic to Late Roman; "
          f"{sum(1 for r in rows if r['ha'])} with a size; {sum(1 for r in rows if r['kind'] == 'settlement')} settlement-like; "
          f"{sum(1 for r in rows if r['lang'] == 'he')} read from the Hebrew text")
    for k in keys:
        print(f"  {k:5} {sum(1 for r in rows if k in r['periods']):5}")
    print("Wrote data/iaa_survey_sites.csv and data/iaa_survey_sites.json")


if __name__ == "__main__":
    main()
