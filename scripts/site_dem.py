"""
Topography of every mapped settlement from an elevation model.

Downloads the Copernicus GLO-30 DEM tiles (1 x 1 degree, 30 m; open data on AWS,
copernicus-dem-30m.s3.amazonaws.com; ~44 MB each, 9 tiles for Israel) into
data/cache/dem/, and for each site in data/settlements_open.json (Titolo sites and
dated IAA survey sites) computes:

  elev        elevation (m) at the site point
  slope       slope (degrees)
  tpi300      topographic position index: elevation minus the mean within ~300 m
  tpi1000     the same within ~1 km
  z300/z1000  the TPI divided by its standard deviation over the tile
  dem_class   slope position after Weiss (2001): ridge/hilltop (z300 > 1),
              upper slope (0.5 to 1), middle slope or flat (-0.5 to 0.5, slope above or
              below 5 degrees), lower slope (-1 to -0.5), valley (below -1)
  relief      for sites with a stated size: highest minus lowest elevation inside a
              circle of that area around the point
  hill_and_slopes   relief of 20 m or more: the site spans a hill and its slopes
              (an upper and a lower town, an acropolis above a slope settlement...)

Note: GLO-30 is a surface model (it includes buildings and trees), site points can be
off by tens of metres, and a 300 m window describes the setting more than the exact
spot. Read dem_class as the site's setting.

Output: data/site_dem.csv
Needs: pip install rasterio scipy numpy pandas

Usage: python scripts/site_dem.py
"""
import json, math, os, sys, urllib.request

import numpy as np
import pandas as pd
import rasterio
from scipy.ndimage import uniform_filter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcp_common as C

CACHE = os.path.join(C.DATA, "cache", "dem")
BASE = "https://copernicus-dem-30m.s3.amazonaws.com"


def tile(la, lo):
    n = f"Copernicus_DSM_COG_10_N{la:02d}_00_E{lo:03d}_00_DEM"
    return f"{BASE}/{n}/{n}.tif", os.path.join(CACHE, n + ".tif")


def sites():
    with open(os.path.join(C.DATA, "settlements_open.json"), encoding="utf-8") as f:
        d = json.load(f)
    rows = []
    for s in d["titolo"]:
        hs = [p["ha"] for p in s["ph"] if p["ha"] is not None]
        rows.append((s["id"], s["y"], s["x"], max(hs) if hs else None))
    for s in (d.get("iaa") or {}).get("sites", []):
        rows.append((s["id"], s["y"], s["x"], s["ha"]))
    return pd.DataFrame(rows, columns=["id", "lat", "lng", "ha"]).drop_duplicates("id")


def dem_class(z, s):
    if z > 1:
        return "ridge/hilltop"
    if z > 0.5:
        return "upper slope"
    if z >= -0.5:
        return "middle slope" if s > 5 else "flat"
    if z >= -1:
        return "lower slope"
    return "valley"


def main():
    os.makedirs(CACHE, exist_ok=True)
    P = sites()
    P["tile"] = list(zip(np.floor(P.lat).astype(int), np.floor(P.lng).astype(int)))
    out = []
    for (la, lo), g in P.groupby("tile"):
        url, path = tile(la, lo)
        if not os.path.exists(path):
            print("downloading", os.path.basename(path))
            urllib.request.urlretrieve(url, path + ".part"); os.replace(path + ".part", path)
        with rasterio.open(path) as r:
            z = r.read(1).astype("float32"); tr = r.transform
        dy = abs(tr.e) * 111320.0; dx = abs(tr.a) * 111320.0 * math.cos(math.radians(la + 0.5))
        gy, gx = np.gradient(z, dy, dx); slope = np.degrees(np.arctan(np.hypot(gx, gy)))
        k300 = int(round(2 * 300 / ((dx + dy) / 2))) | 1; k1000 = int(round(2 * 1000 / ((dx + dy) / 2))) | 1
        tpi300 = z - uniform_filter(z, k300, mode="nearest"); tpi1000 = z - uniform_filter(z, k1000, mode="nearest")
        sd300 = float(np.nanstd(tpi300)); sd1000 = float(np.nanstd(tpi1000))
        rows = ((g.lat.values - tr.f) / tr.e).astype(int).clip(0, z.shape[0] - 1)
        cols = ((g.lng.values - tr.c) / tr.a).astype(int).clip(0, z.shape[1] - 1)
        for (sid, lat, lng, ha), rr, cc in zip(g[["id", "lat", "lng", "ha"]].values, rows, cols):
            rec = dict(id=sid, elev=float(z[rr, cc]), slope=float(slope[rr, cc]), tpi300=float(tpi300[rr, cc]),
                       tpi1000=float(tpi1000[rr, cc]), z300=float(tpi300[rr, cc] / sd300), z1000=float(tpi1000[rr, cc] / sd1000),
                       relief=None, pos_in_site=None)
            if ha and ha == ha and ha > 0:
                rad = math.sqrt(ha * 1e4 / math.pi); ry = max(1, int(rad / dy)); rx = max(1, int(rad / dx))
                win = z[max(0, rr - ry):rr + ry + 1, max(0, cc - rx):cc + rx + 1]
                yy, xx = np.ogrid[-min(ry, rr):win.shape[0] - min(ry, rr), -min(rx, cc):win.shape[1] - min(rx, cc)]
                v = win[(yy * dy) ** 2 + (xx * dx) ** 2 <= rad ** 2]
                if v.size >= 3:
                    rec["relief"] = float(v.max() - v.min()); rec["pos_in_site"] = float((v <= z[rr, cc]).mean())
            out.append(rec)
    T = pd.DataFrame(out)
    T["dem_class"] = [dem_class(a, b) for a, b in zip(T.z300, T.slope)]
    T["hill_and_slopes"] = T.relief >= 20
    T.to_csv(os.path.join(C.DATA, "site_dem.csv"), index=False)
    print(f"{len(T)} sites; wrote data/site_dem.csv")
    print(T.dem_class.value_counts().to_string())


if __name__ == "__main__":
    main()
