"""Report: everything found at an excavation site, by stratum and excavation square.

The LCP does not record excavation squares, so the squares and strata come from
the excavation's own finds registry (Excel or CSV), the file the team keeps
with one row per basket / find. The LCP adds the site's record and periods.

Registry columns are recognised by name, in Hebrew or English, in any order;
title rows above the header are skipped. Recognised (any one name is enough):
  square   ריבוע / Square / Sq        stratum  שכבה / Stratum / Layer / Phase
  area     שטח / Area                 locus    לוקוס / Locus
  basket   סל / Basket                period   תקופה / Period
  material חומר / Material / Category / סוג ממצא
  type     טיפוס / Type / Shape / Vessel type / פריט
  ware     Ware / Fabric              count    כמות / Count / Qty (blank = 1)
  reg. no  מספר רישום / Reg No        notes    תיאור / הערות / Description
  site     אתר / Site  (only needed when one file holds several sites)
Only square or stratum is required; the rest are used when present.
A blank template: data/finds/TEMPLATE_finds_registry.csv

Usage (from the repo folder):
  python scripts/site_finds.py "Tel Shadud" --finds "C:/dig/shadud_registry_2025.xlsx"
  python scripts/site_finds.py "Tel Shadud"     # reads every .xlsx/.csv in data/finds/tel-shadud/
  python scripts/site_finds.py "Tel Shadud" --finds a.xlsx --finds b.csv   # several seasons

Output (in reports/):
  finds_<site>.html   - report: stratum x square matrix, materials per stratum,
                        and the detailed finds of every square in every stratum
  finds_<site>.csv    - the same, one row per stratum / square / material / type / ware
--refresh no (default) uses the local LCP site list; yes downloads it again first (a few
seconds); full also re-downloads every site record (about 6-7 minutes, more as the LCP
grows). With yes/full the old file goes to data/backup/ with a timestamp.
Reading .xlsx needs openpyxl (pip install openpyxl); CSV needs nothing.
"""
import argparse, collections, csv, datetime, glob, html, os, re, sys
import lcp_common as C

FIELDS = {  # field -> header names (normalised by lcp_common.norm); longer names win
    "site": ["site", "site name", "אתר", "שם אתר"],
    "area": ["area", "field", "שטח", "אזור חפירה"],
    "square": ["square", "squares", "sq", "grid square", "unit", "ריבוע", "ריבועים", "ריבוע חפירה"],
    "locus": ["locus", "loc", "context", "לוקוס", "לוקוסים"],
    "basket": ["basket", "basket no", "bkt", "סל", "מספר סל", "מס סל"],
    "stratum": ["stratum", "strata", "str", "layer", "level", "phase", "local stratum", "local phase",
                "שכבה", "שכבות", "רובד", "פאזה", "שכבה מקומית"],
    "period": ["period", "dating", "date", "תקופה", "תיארוך", "תקופה ארכיאולוגית"],
    "material": ["material", "category", "find type", "class", "material category",
                 "חומר", "קטגוריה", "סוג ממצא", "סוג"],
    "type": ["type", "vessel type", "shape", "form", "object", "item", "typology",
             "טיפוס", "צורה", "כלי", "פריט", "סוג כלי", "טיפוס כלי"],
    "ware": ["ware", "fabric", "ware group", "חומר קרמי", "פבריק", "קבוצת חומר"],
    "count": ["count", "qty", "quantity", "n", "no of items", "pieces", "number of items",
              "כמות", "מספר פריטים", "מס פריטים", "כמות פריטים"],
    "regno": ["reg no", "registration", "registration no", "reg", "find no", "object no", "inventory",
              "inventory no", "מספר רישום", "מס רישום", "רישום", "מספר פריט"],
    "notes": ["description", "notes", "remarks", "comments", "תיאור", "הערות", "הערה"],
}
NONE = "(not given)"


# ------------------------------------------------------------------ reading

def read_table(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise SystemExit("Reading Excel needs openpyxl:  pip install openpyxl   (or save the sheet as CSV)")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        tables = []
        for ws in wb.worksheets:
            rows = [["" if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]
            tables.append((ws.title, rows))
        return tables
    if ext in (".csv", ".txt", ".tsv"):
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "cp1255", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t") if text.strip() else csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(text.splitlines(), dialect)]
        return [(os.path.basename(path), rows)]
    raise SystemExit(f"Unsupported file type: {path} (use .xlsx or .csv)")


def map_header(cells):
    """Return {field: column index} for a header row."""
    found, used = {}, set()
    normed = [C.norm(c) for c in cells]
    syn = sorted(((s, f) for f, names in FIELDS.items() for s in names), key=lambda x: -len(x[0]))
    for want_exact in (True, False):
        for s, f in syn:
            if f in found:
                continue
            for i, h in enumerate(normed):
                if i in used or not h:
                    continue
                if (h == s) if want_exact else (len(s) > 2 and (h.startswith(s + " ") or h.endswith(" " + s))):
                    found[f] = i
                    used.add(i)
                    break
    return found


def find_header(rows):
    best = (0, None, None)
    for i, r in enumerate(rows[:20]):
        m = map_header(r)
        if ("square" in m or "stratum" in m) and len(m) > best[0]:
            best = (len(m), i, m)
    return best[1], best[2]


def load_records(paths):
    recs, used = [], []
    for p in paths:
        for sheet, rows in read_table(p):
            hi, cols = find_header(rows)
            if hi is None:
                print(f"  skipped {os.path.basename(p)} [{sheet}]: no square/stratum column found", file=sys.stderr)
                continue
            n0 = len(recs)
            for r in rows[hi + 1:]:
                if not any(r):
                    continue
                rec = {f: (r[i].strip() if i < len(r) else "") for f, i in cols.items()}
                rec["_source"] = f"{os.path.basename(p)} [{sheet}]"
                recs.append(rec)
            used.append((p, sheet, len(recs) - n0, sorted(cols)))
    return recs, used


def to_count(v):
    try:
        n = float(str(v).replace(",", "."))
        return int(n) if n == int(n) else n
    except (TypeError, ValueError):
        return 1


# ---------------------------------------------------------------- ordering

_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def roman(s):
    total, prev = 0, 0
    for ch in reversed(s.upper()):
        v = _ROMAN[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


def square_key(v):
    """Squares: letters first, then the number: A2, A10, B2."""
    if v == NONE:
        return (9, "", 0, "")
    m = re.match(r"^(.*?)(\d+)(\D*)$", v.strip())
    if m:
        return (0, m.group(1).lower(), int(m.group(2)), m.group(3).lower())
    return (1, v.lower(), 0, "")


def natural_key(v):
    """Strata: 'Str. IVb', '4b', 'שכבה 3' sort as people expect."""
    if v == NONE:
        return (9, 0, "", "")
    s = re.sub(r"(?i)^(stratum|str\.?|layer|level|phase|שכבה|רובד|פאזה)\s*", "", v.strip())
    m = re.match(r"^([IVXLC]+)([a-z]?)\b(.*)$", s)
    if m and m.group(1).upper() == m.group(1):
        return (0, roman(m.group(1)), m.group(2), m.group(3))
    m = re.match(r"^([A-Za-z\u0590-\u05ff]*)\s*-?\s*(\d+)(.*)$", s)
    if m:
        return (1, int(m.group(2)), m.group(1).lower(), m.group(3).lower())
    return (2, 0, s.lower(), "")


def square_label(r):
    sq = r.get("square") or ""
    area = r.get("area") or ""
    if not sq:
        return NONE if not area else f"{area} (no square)"
    if area and not sq.lower().startswith(area.lower()):
        return f"{area}: {sq}"
    return sq


# ----------------------------------------------------------------- the site

def pick_site(query, sites):
    """LCP site for the query, or None (the registry can still be reported)."""
    c = C.parse_coords(query)
    if c:
        lat, lng, _ = c
        near = sorted((C.haversine_km(lat, lng, s["lat"], s["lng"]), s) for s in sites
                      if s["lat"] is not None)
        return near[0][1] if near and near[0][0] <= 1.0 else None
    s, cands = C.find_site(query, sites)
    if s is None and cands:
        print("Note: the name matches several LCP sites - the report uses no LCP record. "
              "Give the LCP id to link one:", file=sys.stderr)
        for x in cands[:10]:
            print(f"  {x['lcp_id']:>6}  {x['name']}", file=sys.stderr)
    return s


def filter_site(recs, query, lcp_site):
    """If the registry has a site column, keep the rows of this site."""
    vals = {C.norm(r.get("site", "")) for r in recs if r.get("site")}
    if not vals:
        return recs
    names = {C.norm(query)}
    if lcp_site:
        names |= set(C.site_names(lcp_site))
        names |= {a for a, i in C.load_aliases().items() if i == lcp_site["lcp_id"]}
    names.discard("")

    def ok(v):
        v = C.norm(v)
        return not v or any(v == n or n in v or v in n for n in names)

    kept = [r for r in recs if ok(r.get("site", ""))]
    if not kept:
        listed = ", ".join(sorted({r["site"] for r in recs if r.get("site")})[:15])
        raise SystemExit(f'The registry has a site column, but no row matches "{query}". Sites in it: {listed}')
    return kept


# ------------------------------------------------------------------ report

def build(recs):
    has_stratum = any(r.get("stratum") for r in recs)
    for r in recs:
        r["_stratum"] = (r.get("stratum") if has_stratum else r.get("period")) or NONE
        r["_square"] = square_label(r)
        r["_material"] = r.get("material") or NONE
        r["_n"] = to_count(r.get("count"))
    strata = sorted({r["_stratum"] for r in recs}, key=natural_key)
    squares = sorted({r["_square"] for r in recs}, key=square_key)
    materials = sorted({r["_material"] for r in recs}, key=lambda m: (m == NONE, m))
    return has_stratum, strata, squares, materials


def group_rows(recs):
    g = collections.OrderedDict()
    for r in recs:
        k = (r["_stratum"], r["_square"], r["_material"], r.get("type") or "", r.get("ware") or "", r.get("period") or "")
        e = g.setdefault(k, {"n": 0, "records": 0, "loci": set(), "baskets": set(), "regnos": [], "notes": []})
        e["n"] += r["_n"]
        e["records"] += 1
        for f, key in (("locus", "loci"), ("basket", "baskets")):
            if r.get(f):
                e[key].add(r[f])
        if r.get("regno"):
            e["regnos"].append(r["regno"])
        if r.get("notes") and len(e["notes"]) < 3:
            e["notes"].append(r["notes"])
    return g


def fmt_n(n):
    return f"{n:g}" if isinstance(n, float) else str(n)


def short_list(items, k=6):
    items = sorted(items, key=natural_key)
    return ", ".join(items[:k]) + (f" (+{len(items) - k})" if len(items) > k else "")


STYLE = """
body{font-family:'Segoe UI',Arial,sans-serif;margin:2rem auto;max-width:1200px;padding:0 1rem;color:#222;line-height:1.5}
h1{margin-bottom:.2rem} .sub{color:#666;margin-top:0} h2{margin-top:2rem} h3{margin:1.4rem 0 .3rem}
table{border-collapse:collapse;margin:.6rem 0 1rem;font-size:.9rem}
th,td{border:1px solid #ddd;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f3f1ec;position:sticky;top:0} tr:nth-child(even) td{background:#fbfaf8}
.num{text-align:center;white-space:nowrap}
.zero{color:#ccc} .scroll{overflow-x:auto}
td.heat{text-align:center} td.heat a{color:inherit;text-decoration:none;display:block}
.toc a{margin-right:.8rem} .note{background:#fff8e6;border-left:4px solid #e0b84c;padding:.5rem .8rem;margin:1rem 0}
details>summary{cursor:pointer;font-weight:600;margin:.6rem 0}
"""


def heat(n, top):
    if not n:
        return ""
    a = 0.12 + 0.6 * (n / top if top else 0)
    return f' style="background:rgba(47,111,143,{a:.2f});color:{"#fff" if a > .45 else "#123"}"'


def write_html(path, query, lcp_site, recs, used, has_stratum, strata, squares, materials, groups):
    e = html.escape
    title = lcp_site["name"] if lcp_site else query
    strat_word = "Stratum" if has_stratum else "Period"
    strat_plural = "strata" if has_stratum else "periods"
    tot = collections.Counter()
    by_ss = collections.Counter()
    by_sm = collections.Counter()
    for r in recs:
        tot[r["_stratum"]] += r["_n"]
        by_ss[(r["_stratum"], r["_square"])] += r["_n"]
        by_sm[(r["_stratum"], r["_material"])] += r["_n"]
    total_n = sum(tot.values())
    p = [f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Finds by {strat_word.lower()} and square - '
         f'{e(title)}</title><style>{STYLE}</style></head><body>',
         f'<h1>Finds by {strat_word.lower()} and square - {e(title)}</h1>',
         f'<p class="sub">Generated {datetime.date.today().isoformat()} · {len(recs)} registry rows · '
         f'{fmt_n(total_n)} items · {len(strata)} {strat_plural} · {len(squares)} squares</p>']
    if lcp_site:
        p.append(f'<p>LCP record: <a href="{e(lcp_site["url"])}">{e(lcp_site["name"])} '
                 f'(#{lcp_site["lcp_id"]})</a> · periods the LCP records at the site: '
                 f'{e(lcp_site.get("periods_attested") or "") or "(no vessels recorded in the LCP)"}</p>')
    else:
        p.append('<p>Site not found in the LCP - this report is based on the finds registry only.</p>')
    if not has_stratum:
        p.append('<div class="note">The registry has no stratum column, so finds are grouped by period.</div>')
    src = "".join(f'<li>{e(os.path.basename(f))} [{e(s)}] - {n} rows; columns: {e(", ".join(c))}</li>'
                  for f, s, n, c in used)
    p.append(f'<details><summary>Source files</summary><ul>{src}</ul></details>')

    # periods in the registry the LCP does not list for the site
    lcp_p = [x.lower() for x in C.split_periods((lcp_site or {}).get("periods_attested"))]
    if lcp_p and any(r.get("period") for r in recs):
        reg_p = sorted({r["period"] for r in recs if r.get("period")})
        extra = [x for x in reg_p if not any(x.lower() in l or l in x.lower() for l in lcp_p)]
        if extra:
            p.append('<div class="note"><b>Periods in the registry that the LCP does not list for the site</b> '
                     '(rough name comparison - may only be a spelling difference): <span>'
                     + e(", ".join(extra)) + '</span></div>')

    # matrix stratum x square
    top = max(by_ss.values(), default=0)
    hdr = "".join(f'<th>{e(s)}</th>' for s in squares)
    body = ""
    for st in strata:
        cells = "".join(
            (f'<td class="heat"{heat(by_ss[(st, sq)], top)}><a href="#{C.slugify(st)}">{fmt_n(by_ss[(st, sq)])}</a></td>'
             if by_ss[(st, sq)] else '<td class="zero num">·</td>') for sq in squares)
        body += f'<tr><th><a href="#{C.slugify(st)}">{e(st)}</a></th>{cells}<td class="num"><b>{fmt_n(tot[st])}</b></td></tr>'
    p.append(f'<h2>Matrix: {strat_word.lower()} × square (number of items)</h2><div class="scroll"><table>'
             f'<tr><th>{strat_word} \\ square</th>{hdr}<th>Total</th></tr>{body}</table></div>')

    # materials per stratum
    hdr = "".join(f'<th>{e(m)}</th>' for m in materials)
    body = "".join(
        f'<tr><th>{e(st)}</th>' + "".join(
            f'<td class="num">{fmt_n(by_sm[(st, m)])}</td>' if by_sm[(st, m)] else '<td class="zero num">·</td>'
            for m in materials) + '</tr>' for st in strata)
    p.append(f'<h2>Find categories per {strat_word.lower()}</h2><div class="scroll"><table>'
             f'<tr><th>{strat_word}</th>{hdr}</tr>{body}</table></div>')

    # details
    p.append(f'<h2>Details by {strat_word.lower()} and square</h2><p class="toc">'
             + "".join(f'<a href="#{C.slugify(st)}">{e(st)}</a>' for st in strata) + '</p>')
    for st in strata:
        p.append(f'<h3 id="{C.slugify(st)}">{strat_word} {e(st)} '
                 f'<small class="sub">({fmt_n(tot[st])} items)</small></h3>')
        for sq in squares:
            items = [(k, v) for k, v in groups.items() if k[0] == st and k[1] == sq]
            if not items:
                continue
            rows = "".join(
                f'<tr><td>{e(k[2])}</td><td>{e(k[3])}</td><td>{e(k[4])}</td>'
                f'<td>{e(k[5])}</td><td class="num">{fmt_n(v["n"])}</td>'
                f'<td>{e(short_list(v["loci"]))}</td><td>{e(short_list(v["baskets"]))}</td>'
                f'<td>{e(short_list(v["regnos"], 4))}</td><td>{e(" | ".join(v["notes"]))}</td></tr>'
                for k, v in sorted(items, key=lambda kv: (kv[0][2] == NONE, kv[0][2], kv[0][3])))
            p.append(f'<details open><summary>Square {e(sq)}</summary><div class="scroll"><table>'
                     '<tr><th>Material</th><th>Type</th><th>Ware</th><th>Period</th><th>Count</th>'
                     f'<th>Loci</th><th>Baskets</th><th>Reg. nos</th><th>Notes</th></tr>{rows}</table></div></details>')
    p.append('</body></html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(p))


def write_csv(path, groups, has_stratum):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["stratum" if has_stratum else "period_group", "square", "material", "type", "ware", "period",
                    "count", "registry_rows", "loci", "baskets", "reg_nos"])
        for k, v in sorted(groups.items(), key=lambda kv: (natural_key(kv[0][0]), square_key(kv[0][1]), kv[0][2:])):
            w.writerow(list(k) + [fmt_n(v["n"]), v["records"], "; ".join(sorted(v["loci"], key=natural_key)),
                                  "; ".join(sorted(v["baskets"], key=natural_key)), "; ".join(v["regnos"])])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("site", help="site name, LCP id, or coordinates (in quotes)")
    ap.add_argument("--finds", action="append",
                    help="finds registry file (.xlsx/.csv), repeatable; default: data/finds/<site>/*")
    ap.add_argument("--sites-csv", action="append", help="LCP site list(s); default: data/lcp_sites_*.csv")
    ap.add_argument("--out", default=C.REPORTS, help="output folder (default: reports/)")
    C.add_refresh_arg(ap)
    a = ap.parse_args()

    if a.refresh != "no":
        C.refresh_site_lists(full=(a.refresh == "full"))
    sites = C.load_sites(a.sites_csv)
    lcp_site = pick_site(a.site, sites)
    name = lcp_site["name"] if lcp_site else a.site
    slug = C.slugify(name)

    paths = a.finds
    if not paths:
        folder = os.path.join(C.DATA, "finds", slug)
        paths = sorted(x for x in glob.glob(os.path.join(folder, "*"))
                       if os.path.splitext(x)[1].lower() in (".xlsx", ".xlsm", ".csv")
                       and not os.path.basename(x).startswith(("~$", "TEMPLATE")))
        if not paths:
            raise SystemExit(f"No finds registry given. Put the excavation's registry (.xlsx/.csv) in\n  {folder}\n"
                             "or pass it with --finds. Template: data/finds/TEMPLATE_finds_registry.csv")
    for x in paths:
        if not os.path.exists(x):
            raise SystemExit(f"File not found: {x}")

    recs, used = load_records(paths)
    if not recs:
        raise SystemExit("No rows read. The registry needs a header row with a square (ריבוע) or stratum (שכבה) column.")
    recs = filter_site(recs, a.site, lcp_site)
    has_stratum, strata, squares, materials = build(recs)
    groups = group_rows(recs)

    os.makedirs(a.out, exist_ok=True)
    base = os.path.join(a.out, f"finds_{slug}")
    write_html(base + ".html", a.site, lcp_site, recs, used, has_stratum, strata, squares, materials, groups)
    write_csv(base + ".csv", groups, has_stratum)

    print(f"{name}: {len(recs)} registry rows, {len(strata)} {'strata' if has_stratum else 'periods'}, {len(squares)} squares")
    for f, s, n, cols in used:
        print(f"  {os.path.basename(f)} [{s}]: {n} rows; columns found: {', '.join(cols)}")
    if not has_stratum:
        print("  (no stratum column - grouped by period)")
    print(f"\nWrote:\n  {base}.html\n  {base}.csv")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
