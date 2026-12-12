"""
build_oh.py  --  Ohio layers for the siting connector, in the same shapes the Texas build produces

Reads the downloads from fetch_oh.py / extract_osm.py and writes
data/processed/states/oh/:
    app_data.json        county facts (grid, population, area, ozone, pipeline operators, queue by fuel), meta
    substations.geojson  OpenStreetMap substations of 60 kV and up, with queue load
    queue.geojson        PJM queue requests in Ohio, matched to substations by name and voltage
    plants.geojson, plants_proposed.geojson   EIA-860 (2024)
    airports.geojson     FAA, public and private
    parcels/<fips>.csv   parcels of 100+ acres with distances (same columns as Texas)

Differences from Texas, all stated in the connector's data notes:
  * gas pipelines: EIA's national pipeline map (route, operator, interstate or
    intrastate). No diameters, so "20-inch-plus" distances are left blank.
  * floodplain share from FEMA's NFHL (fetch_oh.py fema), only in counties with a countywide
    digital flood map (DFIRM ID <fips>C); elsewhere it is left blank (-1). No water layer.
  * all 88 counties are in PJM.

    python scripts/states/oh/build_oh.py            # everything except parcels
    python scripts/states/oh/build_oh.py parcels    # parcels (run after the first step)
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio
import shapely
from pyproj import Transformer
from shapely import STRtree

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts/web")); sys.path.insert(0, str(REPO / "scripts"))
from build_layers import kv_list, match_queue, norm_name  # noqa: E402
from build_parcels import STRONG, WEAK, TRUST, TYPE_RANK, CSV_COLS  # noqa: E402
import load_eia860 as e860  # noqa: E402

RAW = REPO / "data/raw/oh"
OUT = REPO / "data/processed/states/oh"
OUT.mkdir(parents=True, exist_ok=True)
FIPS2 = "39"
MI = 1609.344
SQM_PER_ACRE = 4046.8564224
MIN_ACRES = 100
_TO_EA = Transformer.from_crs("EPSG:4326", "EPSG:5070", always_xy=True)
FUEL = {"natural gas": "Gas", "solar": "Solar", "wind": "Wind", "storage": "Battery", "battery": "Battery"}
GOV = re.compile(r"\b(STATE OF OHIO|STATE OF OH|UNITED STATES|U S GOVERNMENT|USA|COUNTY OF|CITY OF|VILLAGE OF|TOWNSHIP|TWP|"
                 r"BOARD OF EDUCATION|BOARD OF COMMISSIONERS|COUNTY COMMISSIONERS|COMMISSIONERS|SCHOOL DISTRICT|LOCAL SCHOOL|"
                 r"CITY SCHOOL|UNIVERSITY|COLLEGE|DEPARTMENT OF|DEPT OF|ODNR|ODOT|OHIO DEPARTMENT|CONSERVANCY DISTRICT|"
                 r"PARK DISTRICT|METRO PARKS|METROPARKS|PORT AUTHORITY|HOUSING AUTHORITY|SANITARY DISTRICT|WATER DISTRICT|"
                 r"CORPS OF ENGINEERS|NATIONAL FOREST|LAND BANK|COUNTY$)\b")


def to_ea(g):
    return shapely.transform(g, lambda xy: np.column_stack(_TO_EA.transform(xy[:, 0], xy[:, 1])))


def classify(name: str) -> tuple[str, bool]:
    n = re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", str(name or "").upper())).strip()
    if not n or n in ("UNKNOWN", "NONE", "NULL", "NAN"):
        return "U", False
    strong = bool(STRONG.search(n))
    if GOV.search(n) and (not strong or re.search(r"\b(CITY|COUNTY|STATE|VILLAGE) OF\b", n)):
        return "G", True
    if strong:
        return "C", True
    if TRUST.search(n):
        return "T", False
    if WEAK.search(n):
        return "C", False
    return "I", False


def counties():
    _, _, g, f = pyogrio.raw.read(f"/vsizip/{REPO / 'data/raw/web/cb_2023_us_county_500k.zip'}", columns=["GEOID", "NAME"])
    keep = np.array([str(x).startswith(FIPS2) for x in f[0]])
    ids, names, polys = list(f[0][keep]), list(f[1][keep]), shapely.from_wkb(g[keep])
    order = np.argsort(ids)
    return [ids[i] for i in order], [names[i] for i in order], polys[order]


def county_of(pts_lonlat, fips, polys):
    tree = STRtree(pts_lonlat if False else polys)
    pts = shapely.points(pts_lonlat)
    ip, jp = tree.query(pts, predicate="within")
    out = [None] * len(pts)
    for i, j in zip(ip, jp):
        out[i] = fips[j]
    return out


def write_fc(name, feats):
    (OUT / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")))
    print(f"  {name}: {len(feats)}")


# ------------------------------------------------------------------ layers
def layers() -> None:
    fips, names, polys = counties()
    key = {re.sub(r"[^a-z]", "", n.lower()): f for f, n in zip(fips, names)}
    cent = {f: (p.representative_point().x, p.representative_point().y) for f, p in zip(fips, polys)}

    # substations (same filter as Texas: 60 kV and up, or tagged transmission)
    osm = json.loads((RAW / "osm/osm_subs.json").read_text())
    subs = []
    for e in osm["elements"]:
        t = e.get("tags", {}); kvs = kv_list(t.get("voltage")); top = kvs[0] if kvs else None
        if not ((top and top >= 60) or (top is None and t.get("substation") == "transmission")):
            continue
        c = e.get("center") or e
        subs.append({"id": e["type"][0] + str(e["id"]), "name": t.get("name", ""), "op": t.get("operator", ""), "kv": top, "kvs": kvs,
                     "kind": t.get("substation", ""), "lat": round(c["lat"], 5), "lon": round(c["lon"], 5)})
    for s, f in zip(subs, county_of([(s["lon"], s["lat"]) for s in subs], fips, polys)):
        s["fips"] = f
    subs = [s for s in subs if s["fips"]]

    # PJM queue: serial queue + transition cycle, Ohio, still in progress
    live = {"Active", "Engineering and Procurement", "Under Construction", "Partially in Service - Under Construction", "Suspended"}
    rows = []
    for fname in ("PlanningQueues.xml", "transitionProjects.xml"):
        root = ET.parse(RAW / "queues" / fname).getroot()
        for p in root:
            g = lambda k: (p.findtext(k) or "").strip()  # noqa: E731
            if g("State") not in ("OH", "Ohio") or g("Status") not in live or "Generation" not in (g("ProjectType") or "Generation"):
                continue
            mw = g("MaximumFacilityOutput") or g("MWO") or g("MWEnergy") or "0"
            fuel_txt = g("Fuel")
            fuel = next((v for k, v in FUEL.items() if k in fuel_txt.lower()), "Other")
            cod = g("ProjectedInServiceDate") or g("RevisedInServiceDate") or g("CommercialOperationMilestone")
            qid = g("ProjectNumber"); moved = re.search(r"moved to (TC\d)", qid)
            qid = re.sub(r"\s*-\s*moved to TC\d.*$", "", qid)
            rows.append({"grid": "PJM", "queue_id": qid, "name": g("CommercialName") or g("Name"), "poi": g("Name"),
                         "fips": key.get(re.sub(r"[^a-z]", "", g("County").lower().replace("county", ""))), "location_text": g("County"),
                         "mw": float(mw or 0), "fuel": fuel, "tech": fuel_txt, "status": g("Status"),
                         "phase": g("Cycle") or g("Stage") or (f"Transition Cycle {moved.group(1)[2:]}" if moved else ""), "size": "", "as_of": "",
                         "cod": (pd.to_datetime(cod, errors="coerce").strftime("%Y-%m") if cod and not pd.isna(pd.to_datetime(cod, errors="coerce")) else "")})
    q = pd.DataFrame(rows).drop_duplicates("queue_id", keep="last")      # a project can sit in both files; the transition file is newer
    stamp = pd.Timestamp((RAW / "queues/PlanningQueues.xml").stat().st_mtime, unit="s").strftime("%Y-%m-%d")
    q["as_of"] = stamp
    unplaced = q[q.fips.isna()]
    q = q[q.fips.notna()].reset_index(drop=True)
    match_queue(q, subs, cent)
    sub_q = defaultdict(lambda: {"direct": [], "tap": []})
    qfeats = []
    for r in q.itertuples():
        rec = [r.queue_id, r.name, r.fuel, round(r.mw, 1), r.cod, r.match]
        if r.sub and not r.sub2:
            sub_q[r.sub]["direct" if "Taps" not in r.how else "tap"].append(rec)
        elif r.sub and r.sub2:
            sub_q[r.sub]["tap"].append(rec); sub_q[r.sub2]["tap"].append(rec)
        qfeats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r.lon, r.lat]},
                       "properties": {"inr": r.queue_id, "grid": "PJM", "name": r.name, "fuel": r.fuel, "tech": r.tech, "mw": round(r.mw, 1),
                                      "cod": r.cod, "phase": r.phase, "size": "", "status": r.status, "as_of": r.as_of,
                                      "fips": r.fips, "county": names[fips.index(r.fips)], "poi": r.poi,
                                      "kv": None if pd.isna(r.kv) else r.kv, "match": r.match, "how": r.how, "sub": r.sub, "sub2": r.sub2}})
    write_fc("queue.geojson", qfeats)
    stats = q.groupby("match").agg(n=("mw", "size"), mw=("mw", "sum")).round(0).to_dict("index")
    print("  queue:", len(q), "placed in a county,", len(unplaced), "not;", stats)
    sfeats = []
    for s in subs:
        d = sub_q.get(s["id"], {"direct": [], "tap": []})
        gas = [p for p in d["direct"] if p[2] == "Gas"]
        sfeats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                       "properties": {"id": s["id"], "name": s["name"], "op": s["op"], "kv": s["kv"], "kvs": "/".join(f"{v:g}" for v in s["kvs"]),
                                      "kind": s["kind"], "fips": s["fips"], "q_n": len(d["direct"]), "q_mw": round(sum(p[3] for p in d["direct"]), 1),
                                      "q_gas_n": len(gas), "q_gas_mw": round(sum(p[3] for p in gas), 1), "tap_n": len(d["tap"]),
                                      "tap_mw": round(sum(p[3] for p in d["tap"]), 1)}})
    write_fc("substations.geojson", sfeats)

    # EIA-860 plants
    fuelmap = dict(pd.read_csv(REPO / "data/seed/dim_fuel.csv")[["technology", "fuel_category"]].values)
    e860_zip = sorted(REPO.glob("data/raw/eia860*.zip"))[-1]
    e860_year = int(re.search(r"(20\d\d)", e860_zip.name).group(1))
    with zipfile.ZipFile(e860_zip) as zf:
        pm, gm = e860.find_member(zf, r"^2_+.*plant"), e860.find_member(zf, r"^3_1.*generator")
        pl = e860.read_sheet(zf, pm, 0, "Plant Code")
        pl = pl[pl[e860.pick(pl, "State")].astype(str).str.upper() == "OH"]
        pl = pl.rename(columns={e860.pick(pl, "Plant Code"): "code", e860.pick(pl, "Plant Name"): "pname",
                                e860.pick(pl, "Latitude"): "lat", e860.pick(pl, "Longitude"): "lon"})[["code", "pname", "lat", "lon"]]
        gens = []
        for sheet, grp in (("Operable", "Operating"), ("Proposed", "Proposed")):
            g = e860.read_sheet(zf, gm, sheet, "Plant Code")
            gens.append(pd.DataFrame({"code": g[e860.pick(g, "Plant Code")], "mw": pd.to_numeric(g[e860.pick(g, "Nameplate Capacity (MW)")], errors="coerce"),
                                      "tech": g[e860.pick(g, "Technology")], "year": pd.to_numeric(g.get("Operating Year"), errors="coerce"), "grp": grp}))
    gen = pd.concat(gens).merge(pl, on="code")
    gen["fuel"] = gen.tech.map(fuelmap).fillna("Other")
    gen.loc[gen.fuel.isin(["Biomass", "Geothermal", "Oil", "Hydro"]), "fuel"] = "Other"
    gen = gen[gen.lat.notna()]
    pf = county_of(list(zip(gen.lon, gen.lat)), fips, polys); gen["fips"] = pf
    plant_mw = {}
    for grp, name in (("Operating", "plants.geojson"), ("Proposed", "plants_proposed.geojson")):
        feats = []
        for code, g in gen[gen.grp == grp].groupby("code"):
            by = g.groupby("fuel").mw.sum().sort_values(ascending=False)
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(float(g.lon.iloc[0]), 5), round(float(g.lat.iloc[0]), 5)]},
                          "properties": {"id": int(code), "name": g.pname.iloc[0], "fips": g.fips.iloc[0], "grid": "PJM", "mw": round(float(g.mw.sum()), 1),
                                         "fuel": by.index[0], "mix": "; ".join(f"{k} {v:,.0f} MW" for k, v in by.items()),
                                         "tech": "; ".join(sorted(set(map(str, g.tech)))), "units": int(len(g)),
                                         "first": int(g.year.min()) if g.year.notna().any() else None}})
        write_fc(name, feats)

    # airports
    air = json.loads((RAW / "web/airports_oh.geojson").read_text())["features"]
    afe, eff = [], ""
    for a in air:
        p = a["properties"]
        if p.get("SITE_TYPE_CODE") != "A" or p.get("ARPT_STATUS") != "O" or not a.get("geometry"):
            continue
        eff = max(eff, p.get("EFF_DATE") or "")
        afe.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(c, 5) for c in a["geometry"]["coordinates"][:2]]},
                    "properties": {"id": p["ARPT_ID"], "name": p["ARPT_NAME"].title(), "city": (p.get("CITY") or "").title(),
                                   "use": "Public" if p.get("FACILITY_USE_CODE") == "PU" else "Private"}})
    write_fc("airports.geojson", afe)

    # county facts
    pop = pd.read_csv(REPO / "data/raw/co-est2025-alldata.csv", encoding="latin-1", dtype={"STATE": str, "COUNTY": str})
    pop = pop[(pop.STATE == FIPS2) & (pop.COUNTY != "000")]
    popd = dict(zip(FIPS2 + pop.COUNTY, pop.POPESTIMATE2025))
    with zipfile.ZipFile(REPO / "data/raw/2024_Gaz_counties_national.zip") as z:
        gz = pd.read_csv(z.open(z.namelist()[0]), sep="\t", dtype={"GEOID": str})
    gz.columns = [c.strip() for c in gz.columns]
    area = dict(zip(gz.GEOID, gz.ALAND_SQMI))
    oz = ozone(fips)
    pipes = json.loads((RAW / "pipes/eia_ng_pipelines_oh.geojson").read_text())["features"]
    pg = [(shapely.geometry.shape(f["geometry"]), f["properties"]) for f in pipes if f.get("geometry")]
    pg_ea = to_ea(np.array([g for g, _ in pg]))
    cpolys_ea = to_ea(polys)
    county_pipes = defaultdict(lambda: defaultdict(float))
    tree = STRtree(pg_ea)
    for ci, cp in enumerate(cpolys_ea):
        for j in tree.query(cp, predicate="intersects"):
            county_pipes[fips[ci]][(pg[j][1].get("operator") or "").strip()] += shapely.length(shapely.intersection(pg_ea[j], cp)) / MI
    rules = pd.read_csv(REPO / "data/seed/ozone_classification_rules.csv").set_index("classification")
    cs = {}
    for f, n in zip(fips, names):
        a = {"ozone_classification": "Attainment"}
        if f in oz:
            cls, detail = oz[f]; r = rules.loc[cls]
            a = {"ozone_classification": cls, "ozone_standards_detail": detail, "nox_major_source_tpy": float(r["nox_major_source_tpy"]),
                 "nox_offset_ratio": float(r["nox_offset_ratio"])}
        top = sorted(county_pipes[f].items(), key=lambda kv: -kv[1])[:8]
        a["gas_pipe_miles"] = round(sum(county_pipes[f].values()), 1)
        cq = q[q.fips == f].groupby("fuel").agg(n=("mw", "size"), mw=("mw", "sum"))
        cs[f] = {"name": n, "ercot": False, "grid": "PJM", "grids": ["PJM"], "pop": int(popd.get(f, 0)), "sqmi": float(area.get(f, 0)),
                 "f": {}, "s": {}, "a": a, "flood_mapped": (f + "C") in dfirm_ids(), "pipes": [[k.title(), round(v, 1), None] for k, v in top if k],
                 "queue": {k: [int(v.n), round(float(v.mw), 1)] for k, v in cq.iterrows()}}
    cfe = [{"type": "Feature", "id": int(f), "geometry": json.loads(shapely.to_geojson(shapely.set_precision(shapely.simplify(p, 0.003, preserve_topology=True), 0.0001))),
            "properties": {"fips": f, "name": n, "ercot": False, "grid": "PJM", "grids": "PJM", "ozone": cs[f]["a"]["ozone_classification"]}}
           for f, n, p in zip(fips, names, polys)]
    write_fc("counties.geojson", cfe)
    meta = {"built": pd.Timestamp.now().strftime("%Y-%m-%d"), "osm": osm["osm3s"]["timestamp_osm_base"], "pipes": "EIA map, updated 2020",
            "queue": stamp, "queue_as_of": {"PJM": stamp}, "eia": e860_year, "airports": eff.replace("/", "-"),
            "greenbook": pd.Timestamp((RAW / "air/epa_greenbook_oh.html").stat().st_mtime, unit="s").strftime("%Y-%m-%d"),
            "fema": pd.Timestamp((RAW / "fema_sfha/_dfirm_ids.json").stat().st_mtime, unit="s").strftime("%Y-%m-%d"),
            "queue_match": {k: {"n": int(v["n"]), "mw": float(v["mw"])} for k, v in stats.items()}}
    (OUT / "app_data.json").write_text(json.dumps({"meta": meta, "metrics": [], "counties": cs, "sub_queue": dict(sub_q)}))
    print("  counties:", len(cs), "ozone nonattainment:", sum(1 for c in cs.values() if c["a"]["ozone_classification"] != "Attainment"))


def ozone(fips) -> dict:
    from io import StringIO
    html = (RAW / "air/epa_greenbook_oh.html").read_text(errors="replace")
    m = re.search(r"current as of ([A-Za-z]+ \d{1,2}, \d{4})", html)
    yy = f"{int(m.group(1)[-4:]) % 100:02d}" if m else "26"
    df = pd.read_html(StringIO(html))[0].iloc[:, :9]
    df.columns = ["county", "naaqs", "area", "years", "redesig", "classification", "whole_part", "pop2010", "fips"]
    years = df["years"].fillna("").astype(str).str.findall(r"\b(\d{2})\b")     # missing cells stay missing in pandas 3: fill first
    cur = years.apply(lambda ys: isinstance(ys, list) and yy in ys) & ~df["redesig"].fillna("").astype(str).str.contains(r"\d")
    oz = df[cur & df["naaqs"].isin({"8-Hour Ozone (2008)", "8-Hour Ozone (2015)"})].copy()
    rank = {"Marginal": 1, "Moderate": 2, "Serious": 3, "Severe": 4, "Extreme": 5}
    out = {}
    for r in oz.itertuples():
        f = str(r.fips).replace("/", "").strip(); cls = str(r.classification).split()[0]
        yr = re.search(r"(\d{4})", str(r.naaqs)).group(1)
        det = f"{yr}: {r.classification}"
        if f not in out or rank.get(cls, 0) > rank.get(out[f][0], 0):
            out[f] = (cls, det if f not in out else out[f][1] + "; " + det)
        else:
            out[f] = (out[f][0], out[f][1] + "; " + det)
    print("  Green Book:", m.group(1) if m else "?", "ozone counties", len(out))
    return out


# ------------------------------------------------------------------ parcels
def esri_poly(rings):
    ext, holes = [], []
    for r in rings:
        if len(r) < 4:
            continue
        lr = shapely.LinearRing(r)
        (holes if lr.is_ccw else ext).append(r)
    if not ext:
        return None
    if len(ext) == 1:
        return shapely.Polygon(ext[0], holes)
    out = shapely.make_valid(shapely.MultiPolygon([shapely.Polygon(e) for e in ext]))
    if not holes:
        return out
    try:
        return shapely.difference(out, shapely.union_all(shapely.make_valid(np.array([shapely.Polygon(h) for h in holes]))))
    except shapely.errors.GEOSException:
        return out


def dfirm_ids() -> set:
    p = RAW / "fema_sfha/_dfirm_ids.json"
    return set(json.loads(p.read_text())) if p.exists() else set()


def flood_layer():
    fl = [shapely.geometry.shape(ft["geometry"]) for f in sorted((RAW / "fema_sfha").glob("page_*.geojson"))
          for ft in json.loads(f.read_text())["features"] if ft.get("geometry")]
    return shapely.make_valid(to_ea(np.array(fl, dtype=object)))


def flood_share(g, fl, tree) -> np.ndarray:
    """Percent of each parcel (equal-area) inside FEMA's 1% annual-chance floodplain. Overlapping zone polygons are
    summed and capped at 100, as for Texas."""
    out = np.zeros(len(g))
    ip, iflood = tree.query(g, predicate="intersects")
    if len(ip):
        with np.errstate(all="ignore"):
            part = shapely.area(shapely.intersection(g[ip], fl[iflood]))
        np.add.at(out, ip, np.nan_to_num(part))
        out = np.clip(out / shapely.area(g), 0, 1) * 100
    return np.round(out, 1)


def nearest(tree, geoms):
    idx, dist = tree.query_nearest(geoms, return_distance=True, all_matches=False)
    out = np.full(len(geoms), np.nan); out[idx[0]] = dist
    return np.round(out / MI, 1)


def parcels() -> None:
    fips, names, polys = counties()
    key = {re.sub(r"[^a-z]", "", n.lower()): f for f, n in zip(fips, names)}
    recs, geoms = [], []
    for pg in sorted((RAW / "parcels").glob("page_*.json")):
        for ft in json.loads(pg.read_text()):
            g = ft.get("geometry")
            if not g or not g.get("rings"):
                continue
            poly = esri_poly(g["rings"])
            if poly is None or poly.is_empty:
                continue
            recs.append(ft["attributes"]); geoms.append(poly)
    geoms = shapely.make_valid(np.array(geoms))
    wk = np.array([hashlib.md5(shapely.to_wkb(shapely.set_precision(g, 1e-6))).hexdigest() for g in geoms])
    _, first, inverse = np.unique(wk, return_index=True, return_inverse=True)
    ea = to_ea(geoms[first]); acres = shapely.area(ea) / SQM_PER_ACRE
    big = np.where(acres >= MIN_ACRES)[0]
    print(f"  {len(recs)} records, {len(first)} unique shapes, {len(big)} of 100+ acres")
    # reference layers
    subs = json.loads((OUT / "substations.geojson").read_text())["features"]
    def sub_tree(minkv):
        pts = [shapely.Point(f["geometry"]["coordinates"]) for f in subs if (f["properties"]["kv"] or 0) >= minkv]
        return STRtree(to_ea(np.array(pts)))
    pipes = [shapely.geometry.shape(f["geometry"]) for f in json.loads((RAW / "pipes/eia_ng_pipelines_oh.geojson").read_text())["features"]
             if f.get("geometry") and (f["properties"].get("status") or "Operating") == "Operating"]
    roads = [shapely.LineString(r["coords"]) for r in json.loads((RAW / "osm/roads.json").read_text())]
    _, _, plg, _ = pyogrio.raw.read(f"/vsizip/{RAW / 'web/cb_2023_39_place_500k.zip'}", columns=["NAME"])
    places = shapely.from_wkb(plg)
    air = [shapely.Point(f["geometry"]["coordinates"]) for f in json.loads((OUT / "airports.geojson").read_text())["features"] if f["properties"]["use"] == "Public"]
    trees = {"pipe": STRtree(to_ea(np.array(pipes))), "s69": sub_tree(60), "s138": sub_tree(130), "s345": sub_tree(340),
             "road": STRtree(to_ea(np.array(roads))), "place": STRtree(to_ea(places)), "air": STRtree(to_ea(np.array(air)))}
    g = ea[big]
    d = {k: nearest(t, g) for k, t in trees.items()}
    fl = flood_layer()
    d["flood"] = flood_share(g, fl, STRtree(fl))
    print(f"  flood: {len(fl)} zone polygons, {int((d['flood'] > 0).sum())} parcels touch the floodplain")
    pts = shapely.point_on_surface(geoms[first][big])
    by_shape = defaultdict(list)
    for r, s in enumerate(inverse):
        by_shape[int(s)].append(r)
    pfips = county_of([(p.x, p.y) for p in pts], fips, polys)
    rows = defaultdict(list)
    mapped = dfirm_ids()
    for n, s in enumerate(big):
        rr = by_shape[int(s)]
        names_ = sorted({str(recs[r].get(k) or "").strip() for r in rr for k in ("OWNER1", "OWNER2") if str(recs[r].get(k) or "").strip()})
        typed = [classify(x) + (x,) for x in names_] or [("U", False, "")]
        code, publish, nm = max(typed, key=lambda t: TYPE_RANK[t[0]])
        a = recs[rr[0]]
        pin = str(a.get("PIN") or "").strip()
        if code == "U" and pin in ("", "0", "9999", "None"):
            continue                       # no parcel number and no owner: road right-of-way or unparcelled land
        f = pfips[n] or key.get(re.sub(r"[^a-z]", "", str(a.get("COUNTY") or "").lower()))
        if not f:
            continue
        rows[f].append({"fips": f, "ac": int(round(acres[s])), "ot": code, "on": re.sub(r"\s+", " ", nm).title() if publish else "",
                        "no": len(names_), "pid": str(a.get("PIN") or "").strip(), "gid": str(a.get("AUD_LINK") or "").strip(),
                        "dp20": "", "dpa": d["pipe"][n], "ds69": d["s69"][n], "ds138": d["s138"][n], "ds345": d["s345"][n],
                        "drd": d["road"][n], "dpl": d["place"][n], "dair": d["air"][n], "fl": d["flood"][n] if (f + "C") in mapped else -1, "lat": round(pts[n].y, 5), "lon": round(pts[n].x, 5)})
    (OUT / "parcels").mkdir(exist_ok=True)
    tot = 0
    for f, rr in rows.items():
        with open(OUT / "parcels" / f"{f}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow(CSV_COLS)
            for k, r in enumerate(rr):
                r["id"] = f"{f}-{k}"; w.writerow([r[c] for c in CSV_COLS]); tot += 1
    print(f"  parcels written: {tot} in {len(rows)} counties")


if __name__ == "__main__":
    parcels() if sys.argv[1:] == ["parcels"] else layers()
