"""Shared helpers for the LCP report scripts.

- load the LCP site list (data/lcp_sites_*.csv, made by extract_sites.py)
- find a site by name (English name, secondary/alternate names, or a Hebrew
  alias from data/site_aliases.csv) or by LCP id
- parse coordinates: decimal lat/lng, degrees-minutes-seconds, Israel TM Grid
  (ITM, "new grid") and the old Israel grid (Cassini, incl. 8-digit map refs)
- distances (haversine) and bearings

Standard library only, so it runs on any Python 3.8+.
"""
import csv, difflib, glob, math, os, re, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DATA = os.path.join(REPO, "data")
REPORTS = os.path.join(REPO, "reports")


# ---------------------------------------------------------------- sites

def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_sites(paths=None):
    """All sites from the LCP CSV files. Default: every data/lcp_sites_*.csv."""
    if not paths:
        paths = sorted(glob.glob(os.path.join(DATA, "lcp_sites_*.csv")))
    if not paths:
        raise SystemExit("No LCP site list found. Run first:  python scripts/extract_sites.py")
    sites, seen = [], set()
    for p in paths:
        with open(p, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            # the id is the first column; tolerate a damaged header name
            idcol = "lcp_id" if "lcp_id" in rd.fieldnames else rd.fieldnames[0]
            for r in rd:
                try:
                    sid = int(r.pop(idcol))
                except (TypeError, ValueError):
                    continue
                if sid in seen:
                    continue
                seen.add(sid)
                r["lcp_id"] = sid
                r["lat"] = to_float(r.get("lat"))
                r["lng"] = to_float(r.get("lng"))
                sites.append(r)
    return sites


def norm(s):
    """Lower-case, no accents/apostrophes/punctuation, single spaces."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[ְ-ׇ]", "", s)          # Hebrew niqqud
    s = re.sub(r"['’‘`ʿʾ\"״׳]", "", s.lower())
    s = re.sub(r"[^\w֐-׿]+", " ", s)
    return " ".join(s.split())


def load_aliases():
    """data/site_aliases.csv: alias,lcp_id  (e.g. Hebrew names)."""
    path = os.path.join(DATA, "site_aliases.csv")
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if (r.get("alias") or "").strip() and (r.get("lcp_id") or "").strip():
                    out[norm(r["alias"])] = int(r["lcp_id"])
    return out


def site_names(s):
    names = [s.get("name", ""), s.get("secondary_name", "")]
    names += [n for n in (s.get("alternate_names") or "").split(";")]
    return [norm(n) for n in names if n and n.strip()]


def find_site(query, sites):
    """Return (site, candidates). site is None when the match is ambiguous or empty."""
    q = (query or "").strip()
    by_id = {s["lcp_id"]: s for s in sites}
    if q.isdigit() and int(q) in by_id:
        return by_id[int(q)], []
    nq = norm(q)
    aliases = load_aliases()
    if nq in aliases and aliases[nq] in by_id:
        return by_id[aliases[nq]], []
    exact = [s for s in sites if nq in site_names(s)]
    if len(exact) == 1:
        return exact[0], []
    if len(exact) > 1:
        return None, exact
    part = [s for s in sites if any(nq in n for n in site_names(s))]
    if len(part) == 1:
        return part[0], []
    if part:
        return None, part
    pool = {}
    for s in sites:
        for n in site_names(s):
            pool.setdefault(n, s)
    close = difflib.get_close_matches(nq, list(pool), n=8, cutoff=0.6)
    cands = []
    for n in close:
        if pool[n] not in cands:
            cands.append(pool[n])
    return None, cands


# ---------------------------------------------------------- coordinates

# Israel Transverse Mercator (ITM / Israel 1993, GRS80).
_ITM = dict(a=6378137.0, f=1 / 298.257222101,
            lat0=math.radians(31 + 44 / 60 + 3.817 / 3600),
            lon0=math.radians(35 + 12 / 60 + 16.261 / 3600),
            k0=1.0000067, fe=219529.584, fn=626907.390)


def _meridian_arc(phi, a, e2):
    e4, e6 = e2 * e2, e2 * e2 * e2
    return a * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
                - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
                + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
                - (35 * e6 / 3072) * math.sin(6 * phi))


def itm_to_wgs84(e, n):
    """ITM easting/northing (m) -> (lat, lng). The Israel-1993 to WGS84 datum
    shift (a few tens of metres) is ignored: fine for radius searches."""
    p = _ITM
    a, f, k0 = p["a"], p["f"], p["k0"]
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    m = _meridian_arc(p["lat0"], a, e2) + (n - p["fn"]) / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
            + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
            + (151 * e1 ** 3 / 96) * math.sin(6 * mu)
            + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    s, c, t = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    n1 = a / math.sqrt(1 - e2 * s * s)
    r1 = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    c1, t1 = ep2 * c * c, t * t
    d = (e - p["fe"]) / (n1 * k0)
    lat = phi1 - (n1 * t / r1) * (d * d / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * ep2) * d ** 4 / 24
                                 + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * ep2 - 3 * c1 * c1) * d ** 6 / 720)
    lng = p["lon0"] + (d - (1 + 2 * t1 + c1) * d ** 3 / 6
                       + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * ep2 + 24 * t1 * t1) * d ** 5 / 120) / c
    return math.degrees(lat), math.degrees(lng)


def old_grid_to_itm(e, n):
    """Old Israel grid (Cassini) -> ITM, by the usual approximation
    (+50 km east, +500 km north; old northings above 1,000 km are the
    southern Negev). Off by up to a few hundred metres."""
    if n >= 1_000_000:
        n -= 1_000_000
    return e + 50_000, n + 500_000


_DMS = re.compile(r"""(\d+(?:\.\d+)?)\s*[°º:d\s]\s*(?:(\d+(?:\.\d+)?)\s*['’′:m\s]\s*)?(?:(\d+(?:\.\d+)?)\s*(?:["”″]|''|s)?\s*)?([NSEW])?""", re.I)


def _dms_values(text):
    out = []
    for m in _DMS.finditer(text):
        if not m.group(0).strip():
            continue
        deg = float(m.group(1)) + float(m.group(2) or 0) / 60 + float(m.group(3) or 0) / 3600
        h = (m.group(4) or "").upper()
        if h in ("S", "W"):
            deg = -deg
        out.append((deg, h))
    return out


def parse_coords(text):
    """Return (lat, lng, how) from a coordinate string, or None if it is not one.

    Accepts:  32.6603,35.2345 | 32°39'37"N 35°14'04"E | 228000 727000 (ITM)
              178000 227000 (old grid) | 17802270 (8-digit old-grid map ref)
    """
    t = (text or "").strip()
    if not t or re.search(r"[A-Za-z֐-׿]{3,}", t):
        return None
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", t)]
    # 8-digit map reference, e.g. 14412156 -> E 144.1 km, N 215.6 km (old grid)
    if re.fullmatch(r"\d{8}", t.replace(" ", "")):
        d = t.replace(" ", "")
        e, n = int(d[:4]) * 100, int(d[4:]) * 100
        lat, lng = itm_to_wgs84(*old_grid_to_itm(e, n))
        return lat, lng, f"old Israel grid map ref {d} (approx.)"
    if "°" in t or re.search(r"[NSEW]\b", t, re.I) or ("'" in t and len(nums) > 2):
        vals = _dms_values(t)
        if len(vals) >= 2:
            (a, ha), (b, hb) = vals[0], vals[1]
            if ha in ("E", "W") or hb in ("N", "S"):
                a, b = b, a
            return _latlng_order(a, b) + ("degrees-minutes-seconds",)
    if len(nums) != 2:
        return None
    a, b = nums
    if abs(a) <= 90 and abs(b) <= 180:
        return _latlng_order(a, b) + ("decimal lat/lng",)
    # projected metres: easting is ~100-300 km, northing ~0-1,300 km
    e, n = (a, b) if a < b else (b, a)
    if 350_000 <= n <= 850_000 and 100_000 <= e <= 300_000:
        lat, lng = itm_to_wgs84(e, n)
        return lat, lng, "Israel TM Grid (ITM)"
    if 100_000 <= e <= 300_000 and (n < 350_000 or n >= 1_000_000):
        lat, lng = itm_to_wgs84(*old_grid_to_itm(e, n))
        return lat, lng, "old Israel grid (approx.)"
    return None


def _latlng_order(a, b):
    # In the Levant latitude (29-38) < longitude (33-40) in most places;
    # if the first number looks like a longitude, swap.
    if 33 <= a <= 40 and 29 <= b < 33.5 and a > b:
        return b, a
    return a, b


def haversine_km(lat1, lng1, lat2, lng2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def bearing_deg(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


_COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def compass(deg):
    return _COMPASS[int((deg + 22.5) // 45) % 8]


def split_periods(text):
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def slugify(s):
    s = norm(s)
    s = re.sub(r"[^\w֐-׿]+", "-", s).strip("-")
    return s or "site"


def resolve_target(query, sites):
    """Site name / id / coordinates -> dict(name, lat, lng, site, how).
    Exits with a helpful message when it cannot decide."""
    c = parse_coords(query)
    if c:
        lat, lng, how = c
        return dict(name=f"{lat:.5f}, {lng:.5f}", lat=lat, lng=lng, site=None, how=how)
    site, cands = find_site(query, sites)
    if site is None:
        if cands:
            lines = "\n".join(f"  {s['lcp_id']:>6}  {s['name']}  ({s.get('region','')})" for s in cands[:15])
            raise SystemExit(f'"{query}" matches several LCP sites - run again with the id:\n{lines}')
        raise SystemExit(f'No LCP site matches "{query}". Try the English name, an LCP id, '
                         'coordinates, or add a Hebrew name to data/site_aliases.csv.')
    return dict(name=site["name"], lat=site["lat"], lng=site["lng"], site=site, how=f"LCP site {site['lcp_id']}")


# ------------------------------------------------------------- refreshing

def refresh_mode(v):
    """argparse type for --refresh no/yes/full."""
    s = str(v).strip().lower()
    if s in ("yes", "y", "true", "1", "כן"):
        return "yes"
    if s in ("no", "n", "false", "0", "לא"):
        return "no"
    if s in ("full", "מלא"):
        return "full"
    import argparse
    raise argparse.ArgumentTypeError("use no, yes or full")


def add_refresh_arg(ap):
    ap.add_argument("--refresh", type=refresh_mode, default="no", metavar="no/yes/full",
                    help="no (default) = use the local site list, no network. "
                         "yes = download the site list again first (one request, a few seconds); "
                         "site records already cached (coordinates, names) are kept. "
                         "full = download everything again, including every site record: "
                         "takes about 6-7 minutes, more as the LCP grows. "
                         "With yes/full the old file is moved to data/backup/ with a timestamp")


def refresh_site_lists(full=False):
    """Download again every data/lcp_sites_*.csv (Israel if there is none yet).
    full=True also re-downloads every site record (coordinates etc.), ~6-7 min.
    The old files go to data/backup/<name>_<timestamp>. If the download fails,
    the existing files are left untouched and the report uses them."""
    import extract_sites as X
    existing = sorted(glob.glob(os.path.join(DATA, "lcp_sites_*.csv")))
    try:
        print("Refreshing the LCP site list" + (" - FULL: every site record, about 6-7 minutes..." if full else "..."))
        sites = X.fetch_site_list()
        print(f"  {len(sites)} sites in the LCP")
        tags = [os.path.basename(p)[len("lcp_sites_"):-len(".csv")] for p in existing] or ["israel"]
        for tag in tags:
            countries = X.countries_for_tag(tag, sites)
            if not countries:
                print(f"  ! cannot tell which countries lcp_sites_{tag}.csv holds - left as is")
                continue
            X.extract(countries, DATA, refresh=full, sites=sites)
        print()
    except (RuntimeError, OSError) as e:
        if not existing:
            raise SystemExit(f"Download failed and there is no local site list: {e}")
        print(f"  ! download failed ({e}) - using the existing local file\n")
