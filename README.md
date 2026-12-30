# IAA_LCP — Pre-season ceramics briefing tool

A tool built on the [Levantine Ceramics Project (LCP)](https://www.levantineceramics.org/) database that helps an excavation team prepare for a new digging season.

For any site, it compares the ceramics already found there (from past seasons) with ceramics found at nearby sites, per period, so the team knows:

- what is **regionally normal** for the periods they are digging,
- what is **known nearby but not yet found** at the site,
- what would count as **exceptional** — a new type, an import, a period mismatch — and needs more investigation,
- what to **expect in earlier periods** if they dig deeper,
- where neighbouring sites **stopped sharing clay sources** — a possible sign of conflict between them,
- which **excavated sites are missing from the LCP** — material in IAA storerooms worth studying,
- where the LCP and the IAA **disagree on a site's periods** — LCP records worth checking.

Tel Shadud (northern Israel) is the first example site, but the tool is meant for any excavation.

## Status

Design stage. First script in place: `scripts/extract_sites.py` pulls the LCP site list with coordinates **without an API key**, using the public data behind the Browse > Sites page (`/sites/datatable.json`) and each site's `/sites/{id}.json`. The full vessel/ware data still needs the API key.

```
python scripts/extract_sites.py                # all LCP sites in Israel -> data/lcp_sites_israel.csv + .geojson
python scripts/extract_sites.py --refresh      # re-fetch every site record (~6-7 minutes, more as the LCP grows)
python scripts/extract_sites.py --include-pa   # also sites listed as "Israel-Palestinian Authority"
python scripts/extract_sites.py --list-countries
```

### Petrographic samples (no key needed)

`scripts/extract_petrographics.py` pulls the LCP petrographic samples (thin sections) from the public data behind Browse > Petrographic Samples (`/petrographics.json`): sample no., site, period, petro-fabric, **suggested clay provenance**, description, vessel, contributors. The whole table is one request (~6,300 samples, about 15 seconds). The input for module 05 (clay-source divergence).

```
python scripts/extract_petrographics.py                # Israel -> data/lcp_petrographics_israel.csv (~15 s)
python scripts/extract_petrographics.py --include-pa   # + Israel-Palestinian Authority
python scripts/extract_petrographics.py --country all  # every country
python scripts/extract_petrographics.py --details      # + each sample's record: exact site id, inclusions,
                                                       #   matrix, local petrographic group (~1 s per sample)
```

Without `--details`, `lcp_site_id` is matched by site name against the site list. `--details` records are cached in `data/cache/petrographics/`, so an interrupted run resumes. Vessel records (`/vessels/{id}.json`: ware, shape, context) are public too - a later step.

The site list now also has a `local_geology` column (filled for about a quarter of the sites).

### EAMENA: sites across the border (Lebanon, Jordan, Syria)

`data/eamena_border_sites_20km.csv` - 1,041 heritage places from the [EAMENA database](https://database.eamena.org) (Endangered Archaeology in the Middle East and North Africa) in Lebanon (529), Jordan (504) and Syria (8) within 20 km of the area under Israeli control (Blue Line, Golan ceasefire line, Jordan River/Arava; border outline from Natural Earth, accurate to a few hundred metres). Columns: EAMENA id, country, district, name, lat/lng, distance to the border (km), periods, sub-periods, site type, condition, link. Pulled 19 Dec 2026 through a registered EAMENA account. EAMENA does not cover Israel itself and holds no petrographic data.

Licence: CC BY 4.0 - cite the EAMENA database (and the data papers behind the records used).

## Reports (work now, offline, from the site list)

**1. Sites within a radius** — `scripts/nearby_sites.py`
Input: a site name (English, or Hebrew via `data/site_aliases.csv`), an LCP id, or coordinates (decimal lat/lng, degrees-minutes-seconds, Israel TM Grid, or the old Israel grid / 8-digit map ref). Output in `reports/`: an HTML report (map sketch, periods at the nearby sites, the list by distance and direction), a CSV for Excel and a GeoJSON for QGIS.

```
python scripts/nearby_sites.py "Tel Shadud"              # 10 km by default
python scripts/nearby_sites.py "תל שדוד" --radius 15
python scripts/nearby_sites.py "228000 727000"           # ITM coordinates
python scripts/nearby_sites.py "Tel Shadud" --period "Iron Age II"
python scripts/nearby_sites.py "Tel Shadud" --refresh yes   # download the site list again first (seconds)
python scripts/nearby_sites.py "Tel Shadud" --refresh full  # download everything again (~6-7 minutes)
```

Both reports take `--refresh no/yes/full`:

| Value | What it does | Time |
|---|---|---|
| `no` (default) | uses the local site list, no network | instant |
| `yes` | downloads the site list again (one request: names, regions, periods); site records already in `data/cache/` (coordinates, alternate names) are kept, only new sites are fetched | a few seconds |
| `full` | downloads everything again, including every site record — picks up corrected coordinates | **about 6-7 minutes**, more as the LCP grows |

With `yes` or `full` the old `lcp_sites_*.csv` / `.geojson` are moved to `data/backup/<name>_<YYYYMMDD-HHMMSS>` (also when running `extract_sites.py` directly). If the download fails, the existing file is kept and used.

**2. Finds by stratum and square** — `scripts/site_finds.py`
The LCP does not record excavation squares, so this reads the excavation's own finds registry (.xlsx/.csv; Hebrew or English column names, e.g. ריבוע, שכבה, לוקוס, סל, תקופה, חומר, טיפוס, כמות). Output: an HTML report (stratum × square matrix, materials per stratum, the finds in every square of every stratum) and a CSV.

```
python scripts/site_finds.py "Tel Shadud" --finds "path/to/registry.xlsx"
python scripts/site_finds.py "Tel Shadud"     # reads data/finds/tel-shadud/*.xlsx|csv
```

**3. Period map (Chalcolithic to Roman)** — `scripts/period_map.py`
An interactive map page (`reports/period_map.html`, one file, works offline): choose a region and sub-periods (Chalcolithic, EB I-III, IBA/EB IV, MB I-III, LB I-III, Iron I-IIC, Persian, Hellenistic, Early and Late Roman, plus "unspecified" datings) and three layers. **Survey settlements** sized by hectares, with every phase, its source and page (Titolo & Palmisano 2025, *From Villages to Empires*, CC-BY 4.0, Samaria and Judah only, survey areas drawn as dashed outlines; filter by size to see the urban hierarchy). **Roman cities** sized by inhabited area, with their monuments, city-plan elements (urban grid, colonnaded streets, walls, agora/forum) and civic status (Hanson 2016, OXREP Cities Database). **LCP pottery**: see the LCP sites with pottery of that time (sized by number of vessels), click sites to see their vessel shapes, functional categories and thin-section clay provenance, and compare shapes across the selected sites ("one site" = found at only one of them). Country outlines: Natural Earth 1:10m (public domain), `data/basemap_levant.json`.

```
python scripts/extract_iaa_survey.py       # IAA survey sites -> data/iaa_survey_sites.csv/.json (~8 min first time; needs internet)
python scripts/import_open_settlements.py  # data/external/* -> data/settlements_open.json (seconds)
python scripts/extract_vessels.py          # refresh the LCP vessel table (~7 minutes; cached and resumable)
python scripts/site_dem.py                  # elevation, slope, topographic position per site (needs rasterio)
python scripts/settlement_continuity.py     # continuity tables + site topography (about a minute)
python scripts/period_map.py               # rebuild the map page (seconds, offline)
```

The open datasets sit unchanged in `data/external/`: `villages_to_empires/` (GitHub UnitoAssyrianGovernance/villages-to-empire-dataset v1.2, doi:10.5281/zenodo.15111732; CC-BY 4.0, cite Titolo & Palmisano) and `hanson2016_levant.json` (the 60 cities of Syria, Syria Palestina and Arabia from the ORA workbook, doi:10.5287/bodleian:eqapevAn8; ORA terms of use, cite the database and Hanson 2016). A settlement phase is put in every map period its dates cover by at least half; one that spans more than two periods, or two period groups, shows as "broadly dated". **Compare two periods**: the "Compare two periods" button turns the period chips into two sets, A and B (a whole group counts too, e.g. Middle Bronze against Late Bronze). Every site is coloured by whether it exists only in A, in both, or only in B, with counts per layer, the share of A's settlements that go on into B, the share of B's that are new, stated hectares in each, and the largest sites of each kind. Broad datings ("Iron II", or IAA sites dated only from the description) are left out unless "count broad datings" is ticked, so that "in both" means dated to both. **Settlement continuity and topography** (`scripts/settlement_continuity.py`, run after `import_open_settlements.py`): for every region and main period (Chalcolithic, Early Bronze, Intermediate Bronze, Middle Bronze, Late Bronze, Iron I, Iron II, Persian, Hellenistic, Roman), how many settlements there are, how many continue from the period before, how many are new and how many of the previous period's are gone. Settlements are Titolo & Palmisano settlements plus settlement-like IAA survey sites outside the Titolo areas; a site's region is that of the nearest LCP site. Strict and Lenient sheets (broad datings such as "Iron Age" left out or counted) in `reports/settlement_continuity.xlsx`, with a Settlements sheet and Notes. `data/site_topography.csv` gives each settlement's location as the survey text describes it (summit, ridge/spur, slope, foot of hill, valley/wadi, plain/plateau, coast/kurkar), whether a tell or an acropolis / lower city is mentioned, and the Titolo morphology. In the map: the region's continuity table in the panel, a "Location" filter and the location on IAA site cards. **Elevation model** (`scripts/site_dem.py`, needs `pip install rasterio scipy`): downloads the Copernicus GLO-30 elevation tiles (open data, 9 tiles, ~400 MB, cached in `data/cache/dem/`) and gives every mapped settlement its elevation, slope, topographic position (hilltop/ridge, upper, middle or lower slope, flat, valley; Weiss 2001) and, for sites with a size, the relief inside the site: 20 m or more marks a site that spans a hill and its slopes, as with an acropolis above a lower town. `data/site_dem.csv`; shown on the map cards and in the Location filter. The model and the survey texts agree for about half of the sites (the text describes the spot, the model its setting within ~300 m). **Longest sequences and population**: `reports/longest_sequences.csv` (settlements with an unbroken run of 5+ main periods) and `reports/settled_area_population.csv` (settled hectares per period with a 200 and 250 persons/ha estimate; an upper bound, since sites of a long period were not all inhabited at once). **Climate (proxy evidence)**: `data/paleoclimate_proxies.csv` lists, per main period, what Dead Sea lake levels, pollen (Sea of Galilee, Dead Sea shore) and Soreq Cave speleothems show (wetter, drier, mixed), each with its source and DOI and whether only the abstract was read; `data/paleoclimate_summary.csv` gives one label per period; `reports/paleoclimate_proxies.md` is the written review (Hebrew). In the map: a climate column in the continuity table and the evidence list under it. These records describe the southern Levant as a whole, not each region. A regional layer from the CHELSA-TraCE21k climate model (1 km, 100-year steps) is the next step. **IAA survey layer** (`scripts/extract_iaa_survey.py`): the site lists of the 153 map sheets of the Archaeological Survey of Israel (survey.iaa.org.il), cached in `data/cache/iaa_survey/`. Periods, sizes ("c. 5 dunams") and site kind (settlement-like or installation) are read from each site's free text, English where it exists and Hebrew otherwise, so check a site's card before relying on it. By default the map shows the settlement-like sites outside the Titolo & Palmisano areas, filling the gaps (Galilee, valleys, coastal plain, Negev). Ask the IAA before publishing or sharing the downloaded texts. Neither dataset has city plans themselves: they give size, phases and plan elements. Plans stay in the excavation reports.

Without `data/lcp_vessels_*.csv` the map uses `data/lcp_vessels_bronze_agg.json`, a Bronze Age summary pulled from the same public table on 28 Dec 2026 (2,581 vessels at 88 sites). The map shows where the LCP has published pottery, not the full settlement pattern; IAA survey/excavation data is the next layer.

**3. Data quality check** — `scripts/data_quality_check.py`
Possible duplicate sites, shared or rounded coordinates, missing coordinates, regions and periods; and, once `extract_petrographics.py` has been run, repeated sample numbers and samples without a fabric, provenance or photo. Findings are records to check, not confirmed LCP errors.

```
python scripts/data_quality_check.py
```

Reports are in English. Input can be Hebrew: registry column headers (ריבוע, שכבה, לוקוס...) and site names via `data/site_aliases.csv` are recognised; values inside the registry appear in the report as written.

Blank registry template: `data/finds/TEMPLATE_finds_registry.csv`. Excel files need `pip install openpyxl`.

## Documents

| File | Contents |
|---|---|
| [docs/01-lcp-overview.md](docs/01-lcp-overview.md) | What the LCP is, what data it holds, how the site is organized |
| [docs/02-lcp-api.md](docs/02-lcp-api.md) | What the LCP API offers, its gaps, and how a radius + period query would work |
| [docs/03-comparison-tool-concept.md](docs/03-comparison-tool-concept.md) | First concept: comparing one site's assemblage to its region |
| [docs/04-pre-season-briefing-design.md](docs/04-pre-season-briefing-design.md) | Current design: a general pre-season briefing generator for any excavation |
| [docs/05-clay-source-divergence.md](docs/05-clay-source-divergence.md) | Module: detecting changes in shared clay sources between neighbouring sites (possible conflict indicator) |
| [docs/06-unpublished-excavations-gap.md](docs/06-unpublished-excavations-gap.md) | Module: cross-referencing IAA excavation records with the LCP to find excavated sites whose ceramics are missing |
| [docs/07-site-period-conflicts.md](docs/07-site-period-conflicts.md) | Module: periods the LCP records for a site that the IAA does not — conflicts to check. **Build before 06** (shares site matching + period crosswalk) |
| [docs/08-multi-source-materials-instruments.md](docs/08-multi-source-materials-instruments.md) | (Hebrew) Proposal: sources beyond the LCP (IAA, university sites, articles), materials beyond ceramics (stone, flint, shells, metals, glass), report structure, three confidence levels, portable instruments |
| [docs/09-thin-section-automation-feasibility.md](docs/09-thin-section-automation-feasibility.md) | (Hebrew) Feasibility question: can thin-section preparation from sherds be automated? |
| [docs/10-iaa-online-sources-and-apis.md](docs/10-iaa-online-sources-and-apis.md) | IAA online sources checked Dec 2026: the National Archaeological Database (`discover.iaa.org.il`) and Survey of Israel JSON services, what they return, what is missing, an API wish list, handling late/missing updates, and a draft-report idea for unpublished excavations |

## Next steps

1. ~~Site list~~ done without a key (see Status). Request an API key from the LCP editors (Editors/Contact page), mentioning the excavation project; check the LCP terms of service on bulk download.
2. Build a prototype report for one site using hand-collected data, to settle the design with the team.
3. Build the data snapshot + report generator once the key arrives.

Module build order: shared site matching + period crosswalk → 07 (period conflicts) → 06 (unpublished excavations gap).
