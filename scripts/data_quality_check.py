"""Check the local LCP data for possible duplicates, gaps and errors.

Reads the files already in data/ - no network, no API key:
  - lcp_sites_*.csv          (scripts/extract_sites.py)
  - lcp_petrographics_*.csv  (scripts/extract_petrographics.py) - checked if present

Output in reports/:
  data_quality.html            - summary and tables, with links to the LCP records
  data_quality_sites.csv       - one row per finding
  data_quality_petrographics.csv

Every finding is a record TO CHECK, not a confirmed LCP error.

Usage (from the repo folder):
  python scripts/data_quality_check.py
  python scripts/data_quality_check.py --max-km 1.0    # how near two same-name sites must be
"""
import argparse, collections, csv, difflib, glob, html, itertools, math, os, re, sys, unicodedata
import lcp_common as C

BASE = "https://www.levantineceramics.org"
PREFIX = {"tel", "tell", "khirbet", "khirbat", "kh", "horvat", "horbat", "hurvat", "h", "ein", "en", "ain",
          "el", "al", "et", "es", "esh", "ez", "er", "ed", "ha", "the"}


# same site + same sample number, most certain duplicates first
SAME_NO = ["same number and vessel: identical records", "same number and vessel: one record completes the other",
           "same number and vessel: records contradict", "same number, two vessel records: may be one sample split in two",
           "same number, two vessel records: details differ"]


def km(a, b):
    la, lo, lb, lp = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    x = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin((lp - lo) / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def skeleton(name):
    """Name without prefixes and vowels, so spellings like Rechesh/Rekhesh or Keisan/Kison agree."""
    s = unicodedata.normalize("NFKD", name.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"['’‘`ʽʼ]", "", s)
    words = [w for w in re.split(r"[^a-z0-9]+", s) if w]
    core = [w for w in words if w not in PREFIX] or words
    s = "".join(core).replace("kh", "h").replace("ch", "h").replace("q", "k").replace("w", "v").replace("tz", "z")
    s = re.sub(r"[aeiouy]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def is_part(name):
    """Name that marks an area, trench or excavation of a larger site."""
    return "," in name or "(" in name


def has_coords(s):
    return s["lat"] is not None and s["lng"] is not None


def filled(s):
    n = len([p for p in (s.get("periods_attested") or "").split(",") if p.strip()])
    return n * 10 + bool(s.get("description")) + bool(s.get("alternate_names"))


def label(s):
    return f"{s['lcp_id']} {s['name']}"


def check_sites(sites, max_km):
    out = []

    def add(kind, a, detail, b=None, dist=None):
        out.append({"check": kind, "lcp_id": a["lcp_id"], "name": a["name"], "region": a.get("region") or "",
                    "other_id": b["lcp_id"] if b else "", "other_name": b["name"] if b else "",
                    "distance_km": "" if dist is None else f"{dist:.2f}", "detail": detail,
                    "url": a.get("url") or "", "other_url": (b.get("url") or "") if b else ""})

    located = [s for s in sites if has_coords(s)]
    for a, b in itertools.combinations(located, 2):
        d = km(a, b)
        if d > max_km:
            continue
        ka, kb = skeleton(a["name"]), skeleton(b["name"])
        same = len(ka) > 1 and len(kb) > 1 and (ka == kb or (min(len(ka), len(kb)) > 3 and
                                               difflib.SequenceMatcher(None, ka, kb).ratio() >= .85))
        if same and not (is_part(a["name"]) or is_part(b["name"])):
            keep, other = (a, b) if filled(a) >= filled(b) else (b, a)
            nk, no = keep.get("periods_attested") or "none", other.get("periods_attested") or "none"
            add("possible duplicate", keep, f"periods here: {nk} | periods in the other record: {no}", other, d)
        elif d < 0.01 and not (is_part(a["name"]) and is_part(b["name"])):
            add("different names, same coordinates", a, f"both at {a['lat']}, {a['lng']}", b, d)

    for s in sites:
        if not has_coords(s):
            add("no coordinates", s, "")
        elif round(s["lat"], 1) == s["lat"] and round(s["lng"], 1) == s["lng"]:
            add("rounded coordinates", s, f"{s['lat']}, {s['lng']} - accurate to several km at best")
        if not (s.get("periods_attested") or "").strip():
            add("no periods", s, "" if s.get("description") else "no description either")
        if (s.get("region") or "").strip().lower() in ("", "all"):
            add("no region", s, f"region is '{s.get('region') or ''}'")
    for s in located:
        near = sorted((km(s, o), o["lcp_id"], o) for o in located if o is not s)[:7]
        regs = collections.Counter(o.get("region") for _, _, o in near)
        top, n = regs.most_common(1)[0]
        if regs[s.get("region")] == 0 and n >= 5 and (s.get("region") or "").lower() != "all":
            add("region differs from neighbours", s, f"{n} of the 7 nearest sites are in {top}", near[0][2], near[0][0])
    return out


def load_petro():
    rows, seen = [], set()
    for p in sorted(glob.glob(os.path.join(C.DATA, "lcp_petrographics_*.csv"))):
        with open(p, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("petro_id") and r["petro_id"] in seen:
                    continue
                seen.add(r.get("petro_id"))
                rows.append(r)
    return rows


def check_petro(rows):
    out = []

    def add(kind, r, detail, o=None):
        out.append({"check": kind, "petro_id": r["petro_id"], "sample_no": r["sample_no"], "site": r["site_name"],
                    "other_id": o["petro_id"] if o else "", "detail": detail, "url": r.get("url") or "",
                    "other_url": (o.get("url") or "") if o else ""})

    def groups(key):
        g = collections.defaultdict(list)
        for r in rows:
            k = key(r)
            if k:
                g[k].append(r)
        return [v for v in g.values() if len(v) > 1]

    nk = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    fields = ("period", "petrofabric", "suggested_clay_provenance", "description")
    pairs = []
    for g in groups(lambda r: nk(r["sample_no"]) and nk(r["site_name"]) and (nk(r["site_name"]), nk(r["sample_no"]))):
        differ = [c for c in fields if len({r.get(c) or "" for r in g}) > 1]
        clash = [c for c in fields if len({r[c] for r in g if r.get(c)}) > 1]
        same_vessel = len({r.get("vessel_id") for r in g}) == 1
        kind = SAME_NO[0 if same_vessel and not differ else 1 if same_vessel and not clash else 2 if same_vessel
                       else 3 if not clash else 4]
        if clash:
            detail = " || ".join(f"{c}: " + " <> ".join(sorted({r[c][:120] for r in g if r[c]})) for c in clash)
        else:
            detail = ("filled in only one record: " + ", ".join(differ)) if differ else ""
        pairs.append((kind, g, detail))
    for kind, g, detail in sorted(pairs, key=lambda x: SAME_NO.index(x[0])):
        for o in g[1:]:
            add(kind, g[0], detail, o)
    for g in groups(lambda r: r.get("vessel_id")):
        fabrics = {r["petrofabric"] for r in g if r["petrofabric"]}
        if len(fabrics) > 1:
            add("one vessel, several petro-fabrics", g[0], "; ".join(sorted(fabrics)), g[1])
    for col, kind in (("site_name", "no site"), ("period", "no period"), ("petrofabric", "no petro-fabric"),
                      ("suggested_clay_provenance", "no clay provenance"), ("description", "no description")):
        for r in rows:
            if not (r.get(col) or "").strip():
                add(kind, r, "")
    for r in rows:
        if r.get("thin_section_photos") == "no":
            add("no thin-section photo", r, "")
    return out


def write_csv(path, rows):
    if rows:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


def table(rows, cols, limit=200):
    e = lambda v: html.escape(str(v))

    def cell(r, c):
        url = {"name": "url", "sample_no": "url", "other_name": "other_url", "other_id": "other_url"}.get(c)
        u = r.get(url) if url else ""
        return f'<a href="{e(u)}">{e(r[c])}</a>' if u and r[c] != "" else e(r[c])
    cols = [c for c in cols if any(r[c] != "" for r in rows)]
    h = "".join(f"<th>{e(c.replace('_', ' '))}</th>" for c in cols)
    b = "".join("<tr>" + "".join(f"<td>{cell(r, c)}</td>" for c in cols) + "</tr>" for r in rows[:limit])
    more = f"<p>First {limit} of {len(rows)}; the rest are in the CSV.</p>" if len(rows) > limit else ""
    return f"<div class=t><table><tr>{h}</tr>{b}</table></div>{more}"


def section(title, total, found, cols):
    order = list(dict.fromkeys(r["check"] for r in found))
    by = {k: [r for r in found if r["check"] == k] for k in order}
    s = f"<h2>{title} ({total} records)</h2><ul>" + "".join(f"<li>{html.escape(k)}: <b>{len(v)}</b></li>" for k, v in by.items()) + "</ul>"
    return s + "".join(f"<h3>{html.escape(k)} ({len(v)})</h3>" + table(v, cols) for k, v in by.items())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-km", type=float, default=1.0, help="largest distance between possible duplicates (default 1.0)")
    a = ap.parse_args()
    sites = C.load_sites()
    sf = check_sites(sites, a.max_km)
    rank = ["possible duplicate", "different names, same coordinates", "rounded coordinates", "no coordinates",
            "region differs from neighbours", "no region", "no periods"]
    sf.sort(key=lambda r: rank.index(r["check"]))
    petro = load_petro()
    pf = check_petro(petro) if petro else []
    os.makedirs(C.REPORTS, exist_ok=True)
    write_csv(os.path.join(C.REPORTS, "data_quality_sites.csv"), sf)
    write_csv(os.path.join(C.REPORTS, "data_quality_petrographics.csv"), pf)
    body = section("Sites", len(sites), sf, ["lcp_id", "name", "region", "other_id", "other_name", "distance_km", "detail"])
    if petro:
        body += section("Petrographic samples", len(petro), pf, ["petro_id", "sample_no", "site", "other_id", "detail"])
    else:
        body += ("<h2>Petrographic samples</h2><p>Not checked: no lcp_petrographics_*.csv in data/. "
                 "Run <code>python scripts/extract_petrographics.py</code> first.</p>")
    page = ("<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<title>LCP data quality check</title><style>body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2em auto;"
            "padding:0 1em;color:#222;background:#fff}.t{overflow-x:auto}table{border-collapse:collapse;width:100%}"
            "td,th{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top}th{background:#eee}</style>"
            "<h1>LCP data quality check</h1><p>Records to check, not confirmed errors. Source: the local copy of the LCP data in "
            f"<code>data/</code>. Same-name sites are compared within {a.max_km} km.</p>{body}</html>")
    path = os.path.join(C.REPORTS, "data_quality.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    for title, n, rows in (("Sites", len(sites), sf), ("Petrographic samples", len(petro), pf)):
        print(f"{title}: {n} records")
        for k, v in collections.Counter(r["check"] for r in rows).items():
            print(f"  {v:5d}  {k}")
    print(f"\nWrote {path}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
