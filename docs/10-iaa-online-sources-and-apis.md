# IAA online sources: what can be queried today, and what we would want

Checked 28 Dec 2026 by opening each site in a browser and watching the requests its own pages make. None of these interfaces is documented as a public API; what follows is what the IAA's own web apps use. Treat endpoint names and parameters as observed, not promised: they can change without notice.

## Short answer

- **Yes, we can query the IAA live, without keeping a full local copy.** Two IAA sites serve JSON to their own pages: the new National Archaeological Database (`discover.iaa.org.il`) and the Archaeological Survey of Israel (`survey.iaa.org.il`). A script can ask them for one region, one period or one site at the moment a map or report is built.
- **But the query has to run from a script or a small local server, not from inside the map page.** A page served from one website cannot call another website's API unless that site allows it. The published map page is blocked from calling outside sites altogether. So the pattern is: the script queries the IAA → keeps a small cache with the date it was fetched → builds the page.
- **A small cache is still needed,** to avoid querying the IAA servers again for every click, and to know *when* something changed. That is a cache with freshness checks (records with their IDs and fetch dates), not a copy of the IAA databases.

## 1. Inventory

| Source | What it holds | Machine access | Crawling rules | Notes |
|---|---|---|---|---|
| **National Archaeological Database** `discover.iaa.org.il` (launched Sep 2025) | Per the site's own counter (`/api/entity_type_numbers.js`): 6.1 M records, 972 k artifacts, 3.1 M images, 17 k photogrammetric models. Lookup lists: 12,387 excavations, 3,726 surveys, 17,790 permits (licences), 13,126 expeditions, 31,594 declared antiquities sites, 30 regions, a period tree (121 nodes), find types, materials | JSON API under `/api/` (see §2) | `robots.txt`: `Allow: /`, with a sitemap at `/api/sitemap.xml` | Researcher login (Azure AD B2C). Responses carry `unauthorizedLicensesAndExpeditions`, so some permits/expeditions are hidden from anonymous users. **Worth checking what a TAU researcher account unlocks.** |
| **Archaeological Survey of Israel** `survey.iaa.org.il` (formerly `survey.antiquities.org.il`) | 153 survey map sheets (10×10 km), **20,593 sites** with point coordinates, description, finds and bibliography | JSON (ASP.NET page methods) under `/aspxService/Service.aspx` (Hebrew) and `Service_Eng.aspx` (English), see §3 | No `robots.txt` (404) | Periods are **free text only** in each site's description. 2,608 site texts mention the Bronze Age / Chalcolithic / "Canaanite" (rough text match). Coordinates exist for sites the LCP lacks, e.g. ‘En Shaddud (map 33 Afula, site 1). |
| **Hadashot Arkheologiyot – ESI** `hadashot.iaa.org.il` (formerly `hadashot-esi.org.il`) | Preliminary reports of excavations and surveys, 2004 onward online (vol. 116+) | HTML only, as far as checked | **robots.txt blocks automated fetching** (our fetch tool was refused) | Do not crawl without IAA permission. Many reports appear in `discover` as `publication` entities with DOI links, which may be the better route. |
| Old excavation permit lists `antiquities.org.il/m_digs_eng.aspx?shana=YYYY` | Permit, excavator, site per year (2004–2016 and 1958) | — | — | Now redirects to `iaa.org.il`, so it seems retired. The same permits are in `discover` (`/api/licenses`, `/api/excavations`). |
| IAA Scientific Archive (Mandate files 1919–1948) | Scanned documents, plans, photographs | Not checked | — | Probably also inside `discover` (archive folders/documents entity types). |
| Third-party aggregators: LISROP (Bar-Ilan), DAAHL (UC San Diego) | IAA survey sites, combined with other layers | Varies | — | Useful cross-checks. DAAHL received about 18,500 survey sites from the IAA in 2016. |

## 2. `discover.iaa.org.il` API (observed)

**Lookup lists** (GET, all JSON, each returns the whole list):

| Endpoint | Returns |
|---|---|
| `/api/periods?prefix=` | period tree: `mid`, `wid`, Hebrew/English name, `address` (tree path) |
| `/api/excavations?prefix=` | `excavationId`, `entityExcavationId`, name (he/en, with years), `licenseIds` |
| `/api/surveys?prefix=` | `surveyId`, `entitySurveyId`, name, `licenseIds` |
| `/api/licenses?prefix=` | `licenseId`, `longName` (e.g. `A-5992/2010`), `shortName` |
| `/api/expeditions?prefix=` | `expeditionId`, name, `years`, `licenseIds` |
| `/api/hachrazot?prefix=` | declared sites: `hachrazaId` (e.g. `44206/0`), entity id, name |
| `/api/regions` | 30 regions (sub-districts), polygon in Israel TM Grid (WKT) |
| `/api/settlements`, `/api/persons`, `/api/findTypes`, `/api/materials`, `/api/thesaurus`, `/api/entity-types` | other lookup lists and trees |

**Search:** `POST /api/query` with a JSON body. Parameter names, from the app code: `freeText`, `periodMids`, `entityTypes`, `regionIds`, `settlementIds`, `thesaurusWids`, `advancedThesaurus`, `persons`, `licenses`, `excavations`, `surveys`, `expeditions`, `hachrazot`, `findTypeMids`, `materialMids`, `heritageSiteIds`.

Each result entity has:
- `entityType`: `hachraza` (declared site), `excavation`, `license`, `publication`, and others (artifacts, images, loci, coins…);
- title and description, in Hebrew and English;
- `licenses`: permit numbers, the key that links excavations, declared sites and reports;
- `thesaurus` terms. Periods are terms with `categoryId: 4` ("Period in Israel"), e.g. a declared site at Tel Qashish carries *Middle Palaeolithic* and *Chalcolithic*;
- `shapes`: polygons in WKT, Israel TM Grid (EPSG:2039), typed `boundary` / `license`;
- `parentEntities`: e.g. a permit → its declared site and its excavation;
- `uniqueUri`: a persistent id such as `https://id.iaa.org.il/730-281-0698`, **the key for tracking changes over time**.

Observed behaviour:
- `{"entityTypes":["hachrazot"], "periodMids":[…]}` returned **all 31,594 declared sites**, so the period filter did not narrow that query. The correct body format is still to be confirmed.
- A period-only query across all entity types **timed out (504)**. Queries must be narrowed (by region, entity type or permit), and paged if paging exists.
- `{"freeText": …}` alone was refused (400). The app sends more fields, so the exact body should be captured once from the app (one search, browser dev tools → Network → `query` → Payload).
- Excavation pages: `/api/ExcavationPage/…` and `/api/SurveyPage/…`, not yet explored.

## 3. `survey.iaa.org.il` service (observed)

All GET requests need the header `Content-Type: application/json`. The answer is in `d`.

| Method | Parameters | Returns |
|---|---|---|
| `/aspxService/Service_Eng.aspx/GetMaps` | — | 153 map sheets: `id`, `map_num`, name, author, ISBN, centre lat/lng |
| `…/GetMap` | `Id` | one map sheet |
| `…/GetPolygonsSites` | `MapId`, `sitesId=null` | GeoJSON points (WGS84) of the sites on the sheet; properties as key/value pairs: `id`, `site_num`, `gis_map_id`, `name_heb`, `description_heb`, `finding_heb`, `bibliography_heb` (in the `_Eng` service these hold the English text) |
| `…/GetPeriods`, `…/Getfoundings`, `…/GetSokrim` | `typed='…'`, `skip` | period / find-type / surveyor name lists for the search form (30 at a time, filtered by `typed`) |
| `…/search` | POST `{map: "<json>"}` with maps, periods, finds, surveyors, free text | server-side search **by period**. The body format was not resolved (to capture from the app once) |
| `…/GetSitesByLeftAndRightCorner` | bounding box | sites in a box (needs a `sitesIds` parameter, not resolved) |

Downloading every sheet once (153 requests, about 4 per second) took under a minute.

## 4. What the interactive map needs, and where it comes from

| Map layer | Best source today | Link to other layers |
|---|---|---|
| Settlement pattern of a period | `discover` declared sites (polygon + period terms) and survey sites (point + period in text) | coordinates; declared-site number |
| Excavations at a site, with years | `discover` excavations / licences (polygon, permit no., years, excavator) | permit no. |
| Reports and publications | `discover` publication entities (DOI); Hadashot by permit no. (manual for now) | permit no., DOI |
| Pottery by sub-period | LCP (vessels, thin sections) | site name → coordinates (matching needed) |

The permit number is the backbone. A declared site or survey site gives the place and the periods. Its permits give the excavations, and each excavation's reports give the finds.

## 5. What we would want from an IAA API (wish list)

1. **Documented and versioned,** with a stated licence (e.g. CC BY) and rate limits, so a research tool can rely on it.
2. **One query** by bounding box or region + period(s) + entity type, with **paging**, answered fast enough for a map.
3. **GeoJSON in WGS84** as an output option (today: WKT in Israel TM Grid).
4. **Periods as structured fields everywhere,** including the survey sites (today free text), ideally with the dating basis (surface sherds / excavated stratum).
5. **Change tracking:** a `last_modified` date on every record and a "changed since" query or feed. This is the answer to *when* the site was updated, and it also catches records uploaded years after the fieldwork.
6. **Excavation status** per permit: permit issued → fieldwork done → preliminary report → final report → publication, each with a date. This is the field that would make the gap of unpublished excavations visible.
7. **Links** from each permit to its Hadashot report(s) and publications.
8. **Cross-origin access (CORS) for read-only endpoints,** so a web map can query live.
9. **A periodic bulk download** of the open layers (declared sites, survey sites, permits) for offline research.
10. **Researcher API keys** tied to the existing researcher login, for the parts not open to everyone.

## 6. Handling the three problems you raised

**We don't know when the IAA sites update.** We would poll the lookup lists (counts plus a checksum) on a schedule, daily or weekly. For records we use, we keep `uniqueUri` + fetch date + a hash of the content. When the hash changes, the record changed. Until there is a `last_modified` field, this is how we find out.

**Data uploaded years after the fact.** We never infer the fieldwork date from when a record appeared. We store two dates: the date the record says (permit year, excavation years) and the date *we first saw it*. A report on "what's new" lists records first seen since the last run, whatever their year.

**Excavations that never got updated.** For every permit we check: is there a report or publication entity linked to it? Is there a Hadashot report under that permit number? Permits older than N years with neither go on a **gap list**. This is module 06 (unpublished excavations), now with a real permit list behind it.

## 7. Idea: speeding up reports for old excavations

The gap list tells us *which* excavations lack even a preliminary report. A tool could then assemble a **draft preliminary report kit** for each one, from what already exists:
- permit, dates, excavator and polygon (IAA);
- the declared site's periods and description (IAA);
- nearby sites and their periods (IAA + survey);
- comparable pottery for those periods (LCP);
- the excavation's own registry (finds by stratum/square: `site_finds.py`), photos, plans;
- a skeleton in the Hadashot submission format.

The excavator (or a student working with them) checks, corrects and submits it. The tool never publishes on anyone's behalf. The excavation data and the right to publish it stay with the excavator and the IAA. A pilot could be one excavation the team knows well. A pilot like this is something to propose *with* the IAA, together with the lecturer, rather than to build alone.

## 8. Etiquette and permissions

- `discover` explicitly allows crawling; the survey site has no rules; Hadashot forbids automated fetching. Oral permission from lecturers covers the research, but not bulk downloading from IAA servers. For anything beyond light, cached querying, ask the IAA. The planned meeting with a lecturer is the place to raise it, together with the wish list in §5.
- In scripts: at most about 1 request per second, cache everything, identify the tool with a contact address in the User-Agent, and never send many heavy queries (the period-only search above already timed out once).
- What we sent while checking: a handful of `discover` lookups and queries (one of them returned all declared sites, a large answer); the survey map list plus one request per map sheet (153, spaced at 4 per second). Nothing was saved from either site except this description.
- 29 Dec 2026: `scripts/extract_iaa_survey.py` downloaded the site lists of all 153 survey sheets once, English and Hebrew (307 requests, one every 1.5 s, User-Agent naming the project and the TAU address). Kept in `data/cache/iaa_survey/` for research use; later runs read the cache. Ask the IAA before publishing or sharing the texts or a page built from them.

## Next steps

1. Capture the exact `POST /api/query` body once from the `discover` app (one search with a period and a region selected), and confirm paging.
2. Log in with the TAU researcher account and see what `unauthorizedLicensesAndExpeditions` hides.
3. Write `scripts/iaa_query.py`: region + period → declared sites, survey sites and permits, cached by `uniqueUri` with fetch dates. Then add these as a layer on the period map, next to the LCP pottery.
4. Bring §5 and §7 to the meeting with the IAA.
