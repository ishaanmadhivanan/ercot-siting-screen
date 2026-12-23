"""
build_data.py  --  data files for the siting connector (Claude / MCP)

Packs what the website build already produced into small files that the
connector (connector/, a Cloudflare Worker) reads at request time. Nothing
here is recomputed; distances, queue matches and county factors come from
the website build so the map and the connector always agree.

Layout is national-ready: everything sits under connector/public/data/<state>/
and meta.json lists the regions. Covers all of Texas: ERCOT and the parts on
the SPP, MISO and western (WECC) grids.

PRIVACY. Owner names are written only for government bodies and registered
businesses (owner type G or C), exactly as on the website. No individual,
trust or estate names and no addresses.

    python scripts/connector/build_data.py          # Texas (from the website build)
    python scripts/connector/build_data.py oh       # Ohio (from scripts/states/oh/build_oh.py)
    python scripts/connector/build_data.py in       # any state in scripts/states/config.py (from scripts/states/build_state.py)
    python scripts/connector/build_data.py meta     # only meta.json and _refresh.json (after states built with SKIP_META=1)

Each state writes its files and a _region.json under connector/public/data/<state>/;
meta.json is then assembled from every state's _region.json.
"""
from __future__ import annotations

import csv
import glob
import json
import math
import os
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pyogrio
import shapely

REPO = Path(__file__).resolve().parents[2]
STATE = (sys.argv[1] if len(sys.argv) > 1 else "tx").lower()
WEB = REPO / "web" / "data" if STATE == "tx" else REPO / "data" / "processed" / "states" / STATE
RAWWEB = REPO / "data" / "raw" / "web"
OUT = REPO / "connector" / "public" / "data"
SOUT = OUT / STATE
sys.path.insert(0, str(REPO / "scripts/states"))
from config import STATES, QUEUES, QUEUE_GAPS  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from owner_names import public_name  # noqa: E402
CFG = STATES.get(STATE, {})
PLACES_ZIP = {"tx": RAWWEB / "cb_2023_48_place_500k.zip", "oh": REPO / "data/raw/oh/web/cb_2023_39_place_500k.zip"}.get(STATE) or \
    REPO / f"data/raw/{STATE}/web/cb_2023_{CFG.get('fips')}_place_500k.zip"


def pipe_features():
    """(shape, operator, diameter in inches or None, interstate 0/1, system name) for each gas transmission line."""
    if STATE == "tx":
        for f in sorted(glob.glob(str(RAWWEB / "rrc_ngt" / "page_*.geojson"))):
            for ft in json.loads(open(f).read())["features"]:
                if ft.get("geometry"):
                    p = ft["properties"]
                    yield (shapely.geometry.shape(ft["geometry"]), (p.get("OPER_NM") or "").strip().title(), p.get("DIAMETER") or 0,
                           1 if p.get("INTERSTATE") == "Y" else 0, (p.get("SYS_NM") or "").strip())
    else:
        for ft in json.loads((REPO / f"data/raw/{STATE}/pipes/eia_ng_pipelines_{STATE}.geojson").read_text())["features"]:
            p = ft["properties"]
            if ft.get("geometry") and (p.get("status") or "Operating") == "Operating":
                yield (shapely.geometry.shape(ft["geometry"]), (p.get("operator") or "").strip(), None,
                       1 if p.get("typepipe") == "Interstate" else 0, "")
PROC = REPO / "data" / "processed"
CELL = 0.25         # degrees, grid cell for pipelines and point layers (about 17 by 15 miles)
TEXT_CHUNK = 1024   # parcels per owner/ID text file
BLOCK = 4           # cells per block side: one file holds BLOCK x BLOCK grid cells (keeps the Worker under 20,000 files)
OWNER_CODES = ["G", "C", "T", "I", "U"]   # government, company, trust/estate, individual, not listed
MISSING16 = 65535


def _clean(o):
    """NaN is not valid JSON: write null instead."""
    if isinstance(o, float) and o != o:
        return None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def dump(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    s = json.dumps(_clean(obj), separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    path.write_text(s, encoding="utf-8")
    return len(s.encode())


def write_blocks(sub: str, cells: dict) -> int:
    """Grid cells grouped into blocks of BLOCK x BLOCK cells, one file per block: {cell key: content}."""
    d = SOUT / sub
    if d.exists():
        shutil.rmtree(d)
    blocks = {}
    for k, v in cells.items():
        i, j = map(int, k.split("_"))
        blocks.setdefault(f"{math.floor(i / BLOCK)}_{math.floor(j / BLOCK)}", {})[k] = v
    return sum(dump(d / f"{b}.json", v) for b, v in blocks.items())


HEAVY = ("pipe_cells", "point_cells", "county_fips", "parcels")


def lite(r: dict) -> dict:
    """meta.json keeps only what is needed to pick a state and describe it; the Worker loads <st>/_region.json for the rest."""
    out = {k: v for k, v in r.items() if k not in HEAVY}
    out["fips2"] = r["county_fips"][0][:2]
    out["n_parcels"] = r["parcels"]["n"]
    return out


def r5(x):
    return None if x is None else round(float(x), 5)


# ------------------------------------------------------------------ freshness
# For each layer: how old its data may get before answers flag it, how often the refresh job
# (scripts/refresh/refresh.py) checks the source, and which of the job's source IDs cover it.
# The Worker turns these into notes at question time, so a note appears even if refreshes stop.
FRESH = {
    "Parcels of 100+ acres": (540, 92, ["parcels:{st}"]),
    "Gas transmission pipelines": (730, 0, []),
    "Substations and power lines": (180, 31, ["osm:{st}"]),
    "Interconnection queue": (60, 3, ["queue:{grid}"]),
    "Grid by county": (760, 31, ["eia861"]),
    "Power plants": (640, 31, ["eia860"]),
    "Airports": (120, 31, ["airports:{st}"]),
    "Ozone nonattainment": (400, 31, ["greenbook:{st}"]),
    "Ozone nonattainment and NOx offsets": (400, 0, []),
    "Towns": (1100, 0, []),
    "Floodplain": (540, 31, ["fema:{st}"]),
    "Floodplain share": (540, 31, ["fema:{st}"]),
    "Power prices": (75, 31, ["prices:iso"]),
    "Data centers": (120, 0, []),
    "Aquifers": (1825, 0, []),
    "Utility interconnection queues": (180, 0, []),
    "Interconnection costs": (730, 0, []),
}
LIVE_QUEUES = {"PJM", "MISO", "SPP", "CAISO", "NYISO", "ERCOT"}
LBNL_QUEUE_SRC = "Berkeley Lab \"Queued Up\" interconnection queue dataset, through 2025 (with Interconnection.fyi)"
IXCOST_NOTE = ("Generator interconnection costs assigned in the grid operators' and utilities' own studies (Berkeley Lab), in real $/kW: "
               "POI = equipment at the point of interconnection, network = wider grid upgrades. Withdrawn projects usually carry higher "
               "estimates; a data center's load connection is studied differently, so treat these as a guide to how costly the local grid is to join.")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def vintage(text) -> str | None:
    """The date a dataset describes, from its as_of text: '2026-11-26', '2024' (end of year), 'Sept 2026',
    'PJM 2026-12-01; MISO 2026-11-30' (the oldest), '2024 to Sept 2026' (the end)."""
    import calendar
    import re
    t = str(text or "")
    if " to " in t:
        t = t.split(" to ")[-1]
    t = re.sub(r"\b20\d\d-(20\d\d)\b", r"\1", t)       # a span of years: its end
    found = []
    for m in re.finditer(r"(?:([A-Za-z]{3,9})\.? )?(20\d\d)(?:-(0[1-9]|1[0-2])(?!\d)(?:-(\d\d))?)?", t):
        y, mo, d = int(m.group(2)), m.group(3), m.group(4)
        mon = MONTHS.get((m.group(1) or "")[:3].lower())
        mo = int(mo) if mo else (mon or 12)
        d = int(d) if d else calendar.monthrange(y, mo)[1]
        found.append(f"{y:04d}-{mo:02d}-{d:02d}")
    return min(found) if found else None


AUTO_QUEUES = {"PJM", "MISO", "SPP", "CAISO", "NYISO", "ERCOT"}     # queues the refresh job downloads (not El Paso's PDF)


def refreshed(sid: str, st: str) -> bool:
    """Whether scripts/refresh/refresh.py checks this source for this state."""
    kind = sid.split(":")[0]
    if st == "tx" and kind in ("eia860", "eia861", "greenbook", "parcels"):    # Texas plants, grids and ozone come from the SQL build
        return False
    if st == "oh" and kind in ("eia861", "parcels"):
        return False
    if kind == "prices" and st in ("tx", "oh"):                    # Texas and Ohio prices have their own builds
        return False
    return kind != "parcels" or bool((STATES.get(st) or {}).get("parcels"))


def add_freshness(datasets: list, st: str, grids: list) -> list:
    for ds in datasets:
        if not ds.get("as_of"):                       # layer not available in this state
            continue
        rule = FRESH.get(ds["layer"], (400, 0, []))
        ids = []
        for t in rule[2]:
            ids += [t.format(st=st, grid=g) for g in grids if g in AUTO_QUEUES] if "{grid}" in t else [t.format(st=st)]
        ids = [i for i in ids if refreshed(i, st)]
        ds["vintage"] = vintage(ds.get("as_of"))
        ds["max_age_days"] = rule[0]
        if ids:
            ds["refresh"] = {"sources": ids, "every_days": rule[1]}
    return datasets


def generic_region(am, counties, n, layout, n_text, fips_list, pcells, point_cells) -> dict:
    """Region entry for states built by scripts/states/build_state.py (config.py)."""
    P = CFG["parcels"] or {}; name = CFG["name"]
    gcount = {}
    for c in counties:
        gcount[c["grid"] or "not listed"] = gcount.get(c["grid"] or "not listed", 0) + 1
    gnames = am.get("grid_names", {})
    grid_txt = ", ".join(f"{k} ({gnames.get(k, k)}) {v}" if k not in ("PJM", "MISO", "SPP") else f"{k} {v}"
                         for k, v in sorted(gcount.items(), key=lambda kv: -kv[1]))
    qall = sorted((am.get("queue_as_of") or {}).keys())    # grid operators and utilities with at least one request in the state
    qs = [g for g in qall if g in LIVE_QUEUES]
    ql = [g for g in qall if g not in LIVE_QUEUES]          # Berkeley Lab snapshot: utilities outside the markets, ISO-NE
    gap = (f"Utility queues ({', '.join(ql)}) come from Berkeley Lab's dataset as of the end of 2025, not a live feed."
           if ql else QUEUE_GAPS.get(STATE, ""))
    n_flood = sum(1 for c in counties if c.get("flood_mapped"))
    return {
        "state": CFG["abbr"], "path": STATE, "name": name,
        "grid_operators": sorted({c["grid"] for c in counties if c["grid"]} | {g for c in counties for g in c.get("grids", [])}),
        "grid_names": gnames,
        "note": (f"All {len(counties)} {name} counties; main grid by county: {grid_txt}. "
                 + (f"Parcels of 100+ acres in {n_text} counties from {P['source']}. " if P else
                    f"No parcel layer: {name} has no free statewide parcel data in this build, so parcel search is not available; site reports by point work. ")
                 + "Gas pipelines come from EIA's national map without diameters" + (", so 20-inch-plus distances are blank. " if P else ". ")
                 + (f"Floodplain share is computed in the {n_flood} counties with a countywide FEMA digital map. " if P else
                    f"{n_flood} of {len(counties)} counties have a countywide FEMA digital flood map. ")
                 + (f"Interconnection queue: {', '.join(qall)} requests in {name}. " if qall else "No interconnection queue data. ")
                 + (gap + " " if gap else "")
                 + (CFG.get("owner_note", "") + " " if CFG.get("owner_note") else "")
                 + "No water, power-price or data-center layers yet, and no county 0-100 scores."),
        "parcels": {"n": n, "min_acres": 100, "layout": layout, "owner_codes": OWNER_CODES,
                    "missing_u16": MISSING16, "distance_scale": 0.1, "flood_missing": 255},
        "county_fips": fips_list, "county_names": [c["name"] for c in counties],
        "cell_deg": CELL, "block": BLOCK, "text_chunk": TEXT_CHUNK, "pipe_cells": sorted(pcells), "point_cells": point_cells,
        "layers": {"parcels": bool(P), "pipe_diameter": False, "water": False, "prices": False, "datacenters": False, "flood": bool(P), "county_scores": False},
        "owner_office": CFG["owner_office"],
        "datasets": [
            {"layer": "Parcels of 100+ acres", "source": P.get("source", "none (no free statewide parcel layer found yet)"), "as_of": (P.get("vintage") or am.get("parcels") or "2026-12") if P else None,
             "notes": ("Acres recomputed in an equal-area projection; shapes generalized to about 5 m by the server. Distances from the parcel edge, in miles."
                       + (" " + CFG["owner_note"] if CFG.get("owner_note") else "")) if P else "Parcel search is not available for this state yet."},
            {"layer": "Gas transmission pipelines", "source": "EIA natural gas interstate and intrastate pipelines (via US DOT/BTS)", "as_of": am.get("pipes"),
             "notes": "Route, operator, interstate or intrastate. No diameter, capacity or pressure; operator names are as of 2020."},
            {"layer": "Substations and power lines", "source": f"OpenStreetMap (Geofabrik {name} extract)", "as_of": am.get("osm"),
             "notes": "Voltage where tagged; volunteer-mapped, gaps in small substations."},
            {"layer": "Interconnection queue", "source": "; ".join({"PJM": "PJM planning queues (PlanningQueues.xml, transitionProjects.xml)",
                                                                   "MISO": "MISO interconnection queue (misoenergy.org giqueue API)",
                                                                   "SPP": "SPP active generation interconnection requests",
                                                                   "CAISO": "CAISO public queue report", "NYISO": "NYISO interconnection queue"}[g] for g in qs) or "none",
             "as_of": "; ".join(f"{k} {v}" for k, v in sorted((am.get("queue_as_of") or {}).items()) if k in LIVE_QUEUES),
             "notes": ("Requests still in progress in " + name + ", matched to substations by name and voltage. " if qs else "")
                      + gap},
            {"layer": "Grid by county", "source": f"EIA-861 {am.get('eia861', 2025)} utility service territories and each utility's balancing authority; EIA-860 plant balancing authorities",
             "as_of": str(am.get("eia861", 2025)), "notes": "Main grid = balancing authority with the most operating plant capacity in the county, else the largest utility's. Every grid present is listed; split counties need a check with the local utility."},
            {"layer": "Power plants", "source": "EIA Form 860", "as_of": str(am.get("eia"))},
            {"layer": "Airports", "source": "FAA", "as_of": am.get("airports")},
            {"layer": "Ozone nonattainment", "source": "EPA Green Book", "as_of": am.get("greenbook") or "2026-11-30"},
            {"layer": "Towns", "source": "US Census Bureau places, 2023", "as_of": "2023"},
            {"layer": "Floodplain", "source": "FEMA National Flood Hazard Layer, special flood hazard areas (1% annual chance)", "as_of": am.get("fema") or "2026-12",
             "notes": "Share of each parcel in the floodplain. Counties without a countywide digital FEMA map are left blank, not treated as dry."
                      if P else "Only which counties have a countywide digital FEMA map (county profile)."},
        ],
        "queue_match": am.get("queue_match"),
    }


def state_region(am, counties, n, layout, n_text, fips_list, pcells, point_cells, prices) -> dict:
    """Region entry for Ohio (scripts/states/oh/)."""
    assert STATE == "oh"
    return {
        "state": "OH", "path": STATE, "grid_operators": ["PJM"],
        "note": (f"All {len(counties)} Ohio counties, all in PJM. Parcels of 100+ acres in {n_text} counties from Ohio's statewide parcel layer. "
                 "Gas pipelines come from EIA's national map without diameters, so 20-inch-plus distances are blank. "
                 f"Floodplain share is computed only in the {sum(1 for c in counties if c.get('flood_mapped'))} counties with a countywide FEMA digital map. "
                 "Power prices are annual PJM zone and hub averages, not hourly. No water layer and no county 0-100 scores."),
        "parcels": {"n": n, "min_acres": 100, "layout": layout, "owner_codes": OWNER_CODES,
                    "missing_u16": MISSING16, "distance_scale": 0.1, "flood_missing": 255},
        "county_fips": fips_list, "county_names": [c["name"] for c in counties],
        "cell_deg": CELL, "block": BLOCK, "text_chunk": TEXT_CHUNK, "pipe_cells": sorted(pcells), "point_cells": point_cells,
        "layers": {"pipe_diameter": False, "water": False, "prices": True, "datacenters": True, "flood": True, "county_scores": False},
        "owner_office": "County Auditor",
        "datasets": [
            {"layer": "Parcels of 100+ acres", "source": "Ohio statewide parcels (OGRIP, from county auditors), via the ODNR map service",
             "as_of": "2026-12", "notes": "Acres recomputed in an equal-area projection; shapes generalized to about 5 m by the server. Distances from the parcel edge, in miles."},
            {"layer": "Gas transmission pipelines", "source": "EIA natural gas interstate and intrastate pipelines (via US DOT/BTS)", "as_of": am.get("pipes"),
             "notes": "Route, operator, interstate or intrastate. No diameter, capacity or pressure; operator names are as of 2020."},
            {"layer": "Substations and power lines", "source": "OpenStreetMap (Geofabrik Ohio extract)", "as_of": am.get("osm"),
             "notes": "Voltage where tagged; volunteer-mapped, gaps in small substations."},
            {"layer": "Interconnection queue", "source": "PJM planning queues (PlanningQueues.xml, transitionProjects.xml)", "as_of": am.get("queue"),
             "notes": "Active, suspended, engineering and under-construction requests in Ohio, matched to substations by name and voltage. New Cycle 1 requests may not be in these files."},
            {"layer": "Power plants", "source": "EIA Form 860", "as_of": str(am.get("eia"))},
            {"layer": "Airports", "source": "FAA", "as_of": am.get("airports")},
            {"layer": "Ozone nonattainment", "source": "EPA Green Book", "as_of": am.get("greenbook") or "2026-11-30",
             "notes": "No Ohio county is in nonattainment for the 2008 or 2015 ozone standards (Cleveland was redesignated to maintenance in June 2026)."},
            {"layer": "Towns", "source": "US Census Bureau places, 2023", "as_of": "2023"},
            {"layer": "Floodplain", "source": "FEMA National Flood Hazard Layer, special flood hazard areas (1% annual chance)", "as_of": am.get("fema") or "2026-12",
             "notes": "Share of each parcel in the floodplain. Counties without a countywide digital FEMA map are left blank, not treated as dry."},
            {"layer": "Power prices", "source": "Monitoring Analytics (PJM Independent Market Monitor), State of the Market 2024, 2025 and Q3 2026, Tables 3-34 and 3-35",
             "as_of": "2024 to Sept 2026", "notes": "Annual average day-ahead and real-time settlement price (PLMP) by PJM zone (AEP, ATSI, DAY, DEOK) and hub. County zones from EIA-861 2025 utility service territories. PJM's hourly data needs an API key and is not included."},
            {"layer": "Power price index", "source": "EIA wholesale electricity data (ICE next-day on-peak, PJM Western Hub)",
             "as_of": max(v["last_day"] for v in prices["ice_pjm_western_hub_on_peak"].values())},
            {"layer": "Gas prices", "source": "EIA: Henry Hub daily spot; Ohio natural gas price to electric power (monthly)",
             "as_of": ", ".join(f"{k} {v['last_date']}" for k, v in prices["gas"].items())},
            {"layer": "Data centers", "source": "Hand-compiled campus list (one source per campus), PeeringDB facilities, AEP Ohio and PUCO filings, Ohio HB 15",
             "as_of": "2026-12-11", "notes": "Large campuses only; not complete. Sites placed at the named town unless a site was reported."},
        ],
        "queue_match": am.get("queue_match"),
    }


def main() -> None:
    app = json.loads((WEB / "app_data.json").read_text())
    sizes = {}

    # ---------------------------------------------------------------- counties
    cgeo = json.loads((WEB / "counties.geojson").read_text())["features"]
    counties, shapes = [], []
    for ft in cgeo:
        p = ft["properties"]
        a = app["counties"].get(p["fips"], {})
        g = shapely.geometry.shape(ft["geometry"]).simplify(0.002)
        rp = g.representative_point()
        counties.append({
            "fips": p["fips"], "name": a.get("name", p["name"]), "ercot": bool(a.get("ercot", p.get("ercot"))),
            "grid": a.get("grid", ""), "grids": a.get("grids", []),
            "ozone": p.get("ozone"), "pop": a.get("pop"), "sqmi": a.get("sqmi"),
            "lat": r5(rp.y), "lon": r5(rp.x),
            "factors": a.get("f", {}), "scores": a.get("s", {}), "attributes": a.get("a", {}),
            "flood_mapped": a.get("flood_mapped"), "top_pipe_operators": a.get("pipes", []),
            "queue_by_fuel": a.get("queue", {}),
        })
        polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
        shapes.append({"fips": p["fips"], "bbox": [r5(v) for v in g.bounds],
                       "rings": [[[r5(x), r5(y)] for x, y in poly.exterior.coords] for poly in polys], "_g": g})
    fips_list = [c["fips"] for c in counties]
    fips_idx = {f: i for i, f in enumerate(fips_list)}
    sizes["county_index.json"] = dump(SOUT / "county_index.json",
        [[c["fips"], c["name"], c["ercot"], c["ozone"], c["grid"], c["grids"]] for c in counties])
    for c in counties:
        sizes.setdefault("counties/*", 0)
        sizes["counties/*"] += dump(SOUT / "counties" / f"{c['fips']}.json", c)
    sizes["county_scores.json"] = dump(SOUT / "county_scores.json",
        {c["fips"]: c["scores"] for c in counties if c["scores"]})
    sizes["metrics.json"] = dump(SOUT / "metrics.json", app["metrics"])
    cells = {}   # point grid: counties, substations, plants, airports, towns

    def cell_of(lon, lat):
        return f"{math.floor(lon / CELL)}_{math.floor(lat / CELL)}"

    def put(kind, lon, lat, row):
        cells.setdefault(cell_of(lon, lat), {}).setdefault(kind, []).append(row)

    for s_ in shapes:
        g = s_.pop("_g")
        for part in ([g] if g.geom_type == "Polygon" else list(g.geoms)):   # per part: Alaska and Hawaii counties span huge boxes
            w, so, e, n_ = part.bounds
            for i in range(math.floor(w / CELL), math.floor(e / CELL) + 1):
                for j in range(math.floor(so / CELL), math.floor(n_ / CELL) + 1):
                    if not part.intersects(shapely.box(i * CELL, j * CELL, (i + 1) * CELL, (j + 1) * CELL)):
                        continue
                    lst = cells.setdefault(f"{i}_{j}", {}).setdefault("counties", [])
                    if not lst or lst[-1][0] != s_["fips"]:
                        lst.append([s_["fips"], s_["rings"]])

    # ---------------------------------------------------------------- parcels (binary, column-major)
    rows = []
    for f in sorted(glob.glob(str(WEB / "parcels" / "*.csv"))):
        with open(f, newline="", encoding="utf-8") as fh:
            rows.extend(csv.DictReader(fh))
    n = len(rows)

    def d16(v):
        return MISSING16 if v in ("", None) else min(int(round(float(v) * 10)), MISSING16 - 1)

    cols_i32 = {"lat_e5": [], "lon_e5": [], "acres": []}
    cols_u16 = {k: [] for k in ["county", "local", "dp20", "dpa", "ds69", "ds138", "ds345", "drd", "dpl", "dair", "gcd"]}
    cols_u8 = {"owner_type": [], "flood_pct": [], "n_owner_records": [], "aq_major": [], "aq_minor": []}
    water_of = {r["id"]: r for r in csv.DictReader(open(PROC / "parcel_water.csv", newline=""))} if STATE == "tx" else {}
    text = {}
    for r in rows:
        fips, local = r["id"].split("-")
        local = int(local)
        cols_i32["lat_e5"].append(round(float(r["lat"]) * 1e5))
        cols_i32["lon_e5"].append(round(float(r["lon"]) * 1e5))
        cols_i32["acres"].append(int(round(float(r["ac"]))))
        cols_u16["county"].append(fips_idx[fips])
        cols_u16["local"].append(local)
        for k in ["dp20", "dpa", "ds69", "ds138", "ds345", "drd", "dpl", "dair"]:
            cols_u16[k].append(d16(r[k]))
        ot = r["ot"] if r["ot"] in OWNER_CODES else "U"
        cols_u8["owner_type"].append(OWNER_CODES.index(ot))
        cols_u8["flood_pct"].append(255 if r["fl"] in ("", None) or float(r["fl"]) < 0 else min(int(float(r["fl"])), 100))
        cols_u8["n_owner_records"].append(min(int(r["no"] or 0), 254))
        wtr = water_of.get(r["id"], {})
        cols_u8["aq_major"].append(int(wtr.get("major", 0))); cols_u8["aq_minor"].append(int(wtr.get("minor", 0)))
        cols_u16["gcd"].append(int(wtr.get("gcd", 0)))
        t = text.setdefault(fips, {"pid": [], "gid": [], "owner": []})
        while len(t["pid"]) <= local:
            t["pid"].append(""); t["gid"].append(""); t["owner"].append("")
        t["pid"][local] = r["pid"]
        t["gid"][local] = r["gid"]
        t["owner"][local] = public_name(r["on"], ot)   # privacy: businesses and government only

    layout, chunks, off = [], [], 0
    for typ, cols, size in (("i32", cols_i32, 4), ("u16", cols_u16, 2), ("u8", cols_u8, 1)):
        dt = {"i32": np.int32, "u16": np.uint16, "u8": np.uint8}[typ]
        for name, vals in cols.items():
            arr = np.asarray(vals, dtype=dt)
            layout.append({"name": name, "type": typ, "offset": off})
            chunks.append(arr.tobytes()); off += arr.nbytes
    SOUT.mkdir(parents=True, exist_ok=True)
    (SOUT / "parcels.bin").write_bytes(b"".join(chunks))
    if (SOUT / "parcel_text").exists():
        shutil.rmtree(SOUT / "parcel_text")
    sizes["parcels.bin"] = off
    for fips, t in text.items():
        for k in range(0, len(t["pid"]), TEXT_CHUNK):
            part = {key: vals[k:k + TEXT_CHUNK] for key, vals in t.items()}
            sizes.setdefault("parcel_text/*", 0)
            sizes["parcel_text/*"] += dump(SOUT / "parcel_text" / f"{fips}_{k // TEXT_CHUNK}.json", part)

    # ---------------------------------------------------------------- grid: substations, queue, plants
    subs = json.loads((WEB / "substations.geojson").read_text())["features"]
    sub_rows = []
    for ft in subs:
        p = ft["properties"]; x, y = ft["geometry"]["coordinates"]
        sub_rows.append([p["id"], p.get("name") or "", p.get("op") or "", p.get("kv"), p.get("kvs") or "", p.get("kind") or "",
                         p.get("fips") or "", r5(y), r5(x), p.get("q_n", 0), p.get("q_mw", 0), p.get("q_gas_n", 0),
                         p.get("q_gas_mw", 0), p.get("tap_n", 0), p.get("tap_mw", 0)])
    sizes["substations.json"] = dump(SOUT / "substations.json", {
        "columns": ["id", "name", "operator", "kv", "kv_text", "kind", "fips", "lat", "lon", "queue_n", "queue_mw",
                    "queue_gas_n", "queue_gas_mw", "tap_n", "tap_mw"], "rows": sub_rows})
    sub_cols = ["id", "name", "operator", "kv", "kv_text", "kind", "fips", "lat", "lon", "queue_n", "queue_mw",
                "queue_gas_n", "queue_gas_mw", "tap_n", "tap_mw"]
    sizes["substations_345.json"] = dump(SOUT / "substations_345.json",
        {"columns": sub_cols, "rows": [r for r in sub_rows if (r[3] or 0) >= 340]})
    for r in sub_rows:
        put("substations", r[8], r[7], r)
    sizes["sub_queue.json"] = dump(SOUT / "sub_queue.json", app["sub_queue"])

    q = json.loads((WEB / "queue.geojson").read_text())["features"]
    q_rows = []
    for ft in q:
        p = ft["properties"]; x, y = ft["geometry"]["coordinates"]
        q_rows.append([p["inr"], p["name"], p["fuel"], p.get("mw"), p.get("cod"), p.get("phase"), p.get("fips"),
                       p.get("county"), p.get("poi"), p.get("kv"), p.get("match"), p.get("sub"), r5(y), r5(x),
                       p.get("grid"), p.get("status"), p.get("tech")])
    statewide = app.get("statewide_queue", [])
    if statewide:
        for row in q_rows:
            row.extend([None, None])
    for p in statewide:
        q_rows.append([p["queue_id"], p["name"], p["fuel"], p.get("mw"), p.get("cod"), p.get("phase"), None,
                       None, p.get("poi"), None, "state_only", None, None, None, p["grid"], p["status"], p["tech"],
                       p["source_fips"], p["location_text"]])
    sizes["queue.json"] = dump(SOUT / "queue.json", {
        "columns": ["inr", "name", "fuel", "mw", "cod", "phase", "fips", "county", "poi_text", "kv", "match", "substation_id",
                    "lat", "lon", "grid", "status", "tech"] + (["source_fips", "source_county"] if statewide else []),
        "rows": q_rows})

    pl_rows = []
    for fname, status in (("plants.geojson", "operating"), ("plants_proposed.geojson", "proposed")):
        for ft in json.loads((WEB / fname).read_text())["features"]:
            p = ft["properties"]; x, y = ft["geometry"]["coordinates"]
            pl_rows.append([p["id"], p["name"], status, p.get("fuel"), p.get("mw"), p.get("mix"), p.get("tech"),
                            p.get("first"), p.get("fips"), r5(y), r5(x), p.get("grid", "")])
    for r in pl_rows:
        put("plants", r[10], r[9], r)
    sizes["plants.json"] = dump(SOUT / "plants.json", {
        "columns": ["eia_id", "name", "status", "fuel", "mw", "mix", "tech", "first_year", "fips", "lat", "lon", "grid"], "rows": pl_rows})

    # ---------------------------------------------------------------- points: airports, LNG, towns
    air = []
    for ft in json.loads((WEB / "airports.geojson").read_text())["features"]:
        p = ft["properties"]; x, y = ft["geometry"]["coordinates"]
        air.append([p["id"], p["name"], p.get("city"), p.get("use"), r5(y), r5(x)])
    for r in air:
        put("airports", r[5], r[4], r)
    sizes["airports.json"] = dump(SOUT / "airports.json", {"columns": ["faa_id", "name", "city", "use", "lat", "lon"], "rows": air})
    lng = []
    for ft in (json.loads((WEB / "lng.geojson").read_text())["features"] if (WEB / "lng.geojson").exists() else []):
        p = ft["properties"]; x, y = ft["geometry"]["coordinates"]
        lng.append([p["name"], p.get("status"), p.get("county"), r5(y), r5(x)])
    sizes["lng.json"] = dump(SOUT / "lng.json", {"columns": ["name", "status", "county", "lat", "lon"], "rows": lng})

    meta, _, geom, fields = pyogrio.raw.read(f"/vsizip/{PLACES_ZIP}", columns=["NAME", "LSAD"])
    towns = []
    for g, nm, lsad in zip(shapely.from_wkb(geom), fields[0], fields[1]):
        pt = g.representative_point()
        towns.append([nm, "census-designated place" if lsad == "57" else "city or town", r5(pt.y), r5(pt.x)])
    for r in towns:
        put("towns", r[3], r[2], r)
    sizes["cells/*"] = write_blocks("cells", cells)
    point_cells = sorted(cells)
    sizes["towns.json"] = dump(SOUT / "towns.json", {"columns": ["name", "kind", "lat", "lon"], "rows": towns})

    # ---------------------------------------------------------------- gas transmission pipelines, gridded
    ops, op_idx, pcells = [], {}, {}
    for shp, op, diam, inter, sysn in pipe_features():
        if op not in op_idx:
            op_idx[op] = len(ops); ops.append(op)
        shp = shp.simplify(0.0003)
        parts = [shp] if shp.geom_type == "LineString" else list(getattr(shp, "geoms", []))
        for part in parts:
                cs = list(part.coords)
                if len(cs) < 2:
                    continue
                flat = []
                for x, y in cs:
                    flat += [round(x * 1e5), round(y * 1e5)]
                seg = [op_idx[op], diam, inter, sysn, flat]
                x0, y0, x1, y1 = part.bounds
                for i in range(math.floor(x0 / CELL), math.floor(x1 / CELL) + 1):
                    for j in range(math.floor(y0 / CELL), math.floor(y1 / CELL) + 1):
                        pcells.setdefault(f"{i}_{j}", []).append(seg)
    sizes["pipe_operators.json"] = dump(SOUT / "pipe_operators.json", ops)
    sizes["pipes/*"] = write_blocks("pipes", pcells)

    # ---------------------------------------------------------------- county summaries (so a county question reads one small file)
    acres_arr = np.asarray(cols_i32["acres"]); cty_arr = np.asarray(cols_u16["county"])
    for ci, c in enumerate(counties):
        sel = cty_arr == ci
        c["parcel_stats"] = {"count": int(sel.sum()), "total_acres": int(acres_arr[sel].sum()),
                             "count_500ac_plus": int((sel & (acres_arr >= 500)).sum())}
        op, pr = {}, {}
        for r in pl_rows:
            if r[8] == c["fips"]:
                t = op if r[2] == "operating" else pr
                t[r[3]] = round(t.get(r[3], 0) + (r[4] or 0), 1)
        c["plants_operating_mw"], c["plants_proposed_mw"] = op, pr
        dump(SOUT / "counties" / f"{c['fips']}.json", c)

    am = app["meta"]
    if STATE == "tx":
        # ---------------------------------------------------------------- water and prices
        water = json.loads((PROC / "water.json").read_text())
        g = water.pop("grid")
        import base64
        blobs = [base64.b64decode(g[k]) for k in ("major", "minor", "gcd")]
        (SOUT / "water_grid.bin").write_bytes(b"".join(blobs))
        water["grid"] = {"origin": g["origin"], "cell_deg": g["cell_deg"], "cols": g["cols"], "rows": g["rows"],
                         "layout": [{"name": "major", "type": "u8", "offset": 0}, {"name": "minor", "type": "u8", "offset": len(blobs[0])},
                                    {"name": "gcd", "type": "u16", "offset": len(blobs[0]) + len(blobs[1])}]}
        sizes["water.json"] = dump(SOUT / "water.json", water)
        sizes["water_grid.bin"] = sum(len(b) for b in blobs)
        sizes["datacenters.json"] = dump(SOUT / "datacenters.json", json.loads((PROC / "datacenters.json").read_text()))
        prices = json.loads((PROC / "prices.json").read_text())
        sizes["prices.json"] = dump(SOUT / "prices.json", prices)

        # ---------------------------------------------------------------- meta
        vint = sorted({c["attributes"].get("land_parcel_vintage") for c in counties if c["attributes"].get("land_parcel_vintage")})
        region = {
            "state": "TX", "path": STATE, "grid_operators": ["ERCOT", "SPP", "MISO", "WECC (El Paso Electric)"],
            "note": (f"All 254 Texas counties: {sum(c['grid'] == 'ERCOT' for c in counties)} mainly on ERCOT, the rest on SPP "
                     "(Panhandle, northeast), MISO (southeast) or WECC (El Paso area); several counties are split. "
                     f"Parcels cover {len(text)} counties (Donley County has no parcel file). "
                     "County 0-100 scores exist only for the 195 counties in the original ERCOT screen."),
            "parcels": {"n": n, "min_acres": 100, "layout": layout, "owner_codes": OWNER_CODES,
                        "missing_u16": MISSING16, "distance_scale": 0.1, "flood_missing": 255},
            "county_fips": fips_list, "county_names": [c["name"] for c in counties],
            "cell_deg": CELL, "block": BLOCK, "text_chunk": TEXT_CHUNK, "pipe_cells": sorted(pcells), "point_cells": point_cells,
            "datasets": [
                {"layer": "Parcels of 100+ acres", "source": "TxGIO StratMap Land Parcels (county appraisal districts)",
                 "as_of": f"parcel files {vint[0][:4]}-{vint[-1][:4]}" if vint else "2025",
                 "notes": "Acres recomputed from the shapes. Harris County's file is incomplete. Distances measured from the parcel edge, in miles."},
                {"layer": "Gas transmission pipelines", "source": "Railroad Commission of Texas pipeline map (NGT lines)", "as_of": am.get("pipes"),
                 "notes": "Location, diameter, operator, interstate flag. No capacity, pressure or flow."},
                {"layer": "Substations and power lines", "source": "OpenStreetMap", "as_of": am.get("osm"),
                 "notes": "Voltage where tagged. OpenStreetMap is volunteer-mapped: good coverage of large substations, gaps in small ones."},
                {"layer": "Interconnection queue", "source": "ERCOT GIS Report; SPP active generation interconnection requests; MISO interconnection queue; El Paso Electric active queue",
                 "as_of": "; ".join(f"{k} {v}" for k, v in sorted((am.get("queue_as_of") or {}).items())),
                 "notes": "Each grid's queue decoded into one format. Projects matched to substations by connection-point name and voltage; match confidence is reported. Queue counts at a substation are a floor. MISO hides the location of its newest requests; those are not included."},
                {"layer": "Grid by county", "source": "EIA-860 plant balancing authorities, EIA-861 utility service territories, queue locations",
                 "as_of": "2025", "notes": "Main grid and every grid present in the county. Split counties need a check with the local utility."},
                {"layer": "Power plants", "source": "EIA Form 860 / 923", "as_of": str(am.get("eia"))},
                {"layer": "Airports", "source": "FAA", "as_of": am.get("airports")},
                {"layer": "Floodplain share", "source": "FEMA National Flood Hazard Layer (1% annual chance zone)", "as_of": am.get("fema"),
                 "notes": "Measured per parcel only. Some counties have no digital FEMA map."},
                {"layer": "Ozone nonattainment and NOx offsets", "source": "EPA Green Book; TCEQ emission credit trades", "as_of": "2026"},
                {"layer": "County factors", "source": "Project database (see docs/methodology.md)", "as_of": am.get("built")},
                {"layer": "Towns", "source": "US Census Bureau places, 2023", "as_of": "2023"},
                {"layer": "Power prices", "source": "ERCOT historical day-ahead and real-time hub and load zone prices (reports 13060, 13061)",
                 "as_of": "; ".join(f"{m.upper()} 2024 to {max(prices[m][max(prices[m])][p]['last_day'] for p in prices[m][max(prices[m])])}" for m in ("dam", "rtm")),
                 "notes": "ERCOT counties only, by hub; the county's hub comes from ERCOT's CDR reporting zone. Node prices are not published with locations. No prices for the SPP, MISO or El Paso parts of Texas yet."},
                {"layer": "Gas prices", "source": "EIA: Henry Hub daily spot; Texas natural gas price to electric power (monthly)",
                 "as_of": ", ".join(f"{k} {v['last_date']}" for k, v in prices.get("gas", {}).items()),
                 "notes": "West Texas (Waha) and Houston Ship Channel prices are sold by price reporters and are not included."},
                {"layer": "Data center campuses (announced)", "source": "Compiled from company announcements and news, one source URL per campus",
                 "as_of": "2026-12-11", "notes": "21 large campuses; not complete. Sites mostly not published, so many are placed at a town or county center."},
                {"layer": "Interconnection facilities (fiber proxy)", "source": "PeeringDB", "as_of": "2026-12-11",
                 "notes": "No free long-haul fiber map exists; carrier-neutral facilities where networks meet stand in for access to fiber backbone."},
                {"layer": "Water", "source": "; ".join(water["sources"].values()), "as_of": "2026 (plan); aquifers TWDB; districts Nov 2019",
                 "notes": "A county 'need' is the plan's projected shortfall in a drought of record before new projects. Aquifer and district are read at the parcel's center, or from a 2 km grid for a bare point."},
            ],
            "queue_match": am.get("queue_match"),
        }
        region["layers"] = {"pipe_diameter": True, "water": True, "prices": True, "datacenters": True, "flood": True, "county_scores": True}
        region["owner_office"] = "County Appraisal District"
    elif STATE != "oh":
        region = generic_region(am, counties, n, layout, len(text), fips_list, pcells, point_cells)
        for f in ("prices.json", "datacenters.json"):           # layers added later per state
            if (WEB / f).exists():
                sizes[f] = dump(SOUT / f, json.loads((WEB / f).read_text()))
                region["layers"]["prices" if f == "prices.json" else "datacenters"] = True
        if (WEB / "prices.json").exists():                      # scripts/prices/build_prices_states.py
            pj = json.loads((WEB / "prices.json").read_text())
            mk = sorted({k for k in pj.get("sources", {}) if any(k in (v.get("kind") or "") or (k == "ICE" and "ICE" in (v.get("kind") or ""))
                                                                 for v in list(pj["points"].values()) + list(pj.get("context_points", {}).values()))})
            if {"PJM", "CAISO"} & set(mk):
                mk.append("HIFLD")
            region["datasets"].append({
                "layer": "Power prices", "source": "; ".join(pj["sources"][k] for k in mk) or "none",
                "as_of": f"2024 to {pj.get('through') or '?'}",
                "notes": "Yearly averages at each county's public price point (zone, hub or utility load area). " + " ".join(pj.get("notes", [])[:2])
                         + (f" Counties in utility areas with no public wholesale price: {nopr}." if (nopr := len([f for f in pj.get('county_notes', {})
                                                                                                                    if f not in pj['county_points']])) else "")})
            region["note"] = region["note"].replace("No water, power-price or data-center layers yet", "Power prices by county; no water or data-center layers yet")
        if (WEB / "aquifers.json").exists():                    # scripts/water/build_aquifers_states.py
            aq = json.loads((WEB / "aquifers.json").read_text())
            sizes["aquifers.json"] = dump(SOUT / "aquifers.json", aq)
            region["layers"]["aquifers"] = True
            region["datasets"].append({"layer": "Aquifers", "source": aq["source"], "as_of": aq["as_of"],
                                       "notes": "Principal (regional) aquifers only; no well yields, depth to water, water rights or permits."})
            region["note"] = region["note"].replace("no water layer yet", "principal aquifers (USGS 2003 map); no water-plan or district layer yet") \
                                           .replace("no water or data-center layers yet", "principal aquifers (USGS 2003 map); no data-center layer yet") \
                                           .replace("No water, power-price or data-center layers yet", "Principal aquifers (USGS 2003 map); no power-price or data-center layers yet")
        if (WEB / "datacenters.json").exists():                 # scripts/datacenters/build_datacenters.py <st>
            dcj = json.loads((WEB / "datacenters.json").read_text())
            region["datasets"].append({
                "layer": "Data centers", "source": "Hand-compiled campus list (one source per campus: trackers, company and news reports); "
                                                   "PeeringDB facilities; dated state policy timeline and utility large-load figures",
                "as_of": dcj["sources"].get("as_of"), "notes": dcj["sources"]["campuses"]})
            region["note"] = (region["note"].replace("; no data-center layer yet", "; data-center campuses and policy")
                              .replace("no water or data-center layers yet", "data-center campuses and policy; no water layer yet")
                              .replace("No water, power-price or data-center layers yet", "Data-center campuses and policy; no water or power-price layers yet"))
    else:
        # prices and data centers built by scripts/states/oh/build_prices_oh.py and scripts/datacenters/build_datacenters.py oh
        prices = json.loads((WEB / "prices.json").read_text())
        sizes["prices.json"] = dump(SOUT / "prices.json", prices)
        sizes["datacenters.json"] = dump(SOUT / "datacenters.json", json.loads((WEB / "datacenters.json").read_text()))
        region = state_region(am, counties, n, layout, len(text), fips_list, pcells, point_cells, prices)
        if (WEB / "aquifers.json").exists():                    # scripts/water/build_aquifers_states.py oh
            aq = json.loads((WEB / "aquifers.json").read_text())
            sizes["aquifers.json"] = dump(SOUT / "aquifers.json", aq)
            region["layers"]["aquifers"] = True
            region["datasets"].append({"layer": "Aquifers", "source": aq["source"], "as_of": aq["as_of"],
                                       "notes": "Principal (regional) aquifers only; no well yields, depth to water, water rights or permits."})
            region["note"] = region["note"].replace("No water layer and no county 0-100 scores.",
                                                    "Principal aquifers from USGS's 2003 national map; no water-plan layer and no county 0-100 scores.")
    lq = {k: v for k, v in (am.get("queue_as_of") or {}).items() if k not in LIVE_QUEUES}
    if statewide:
        region["note"] += (f" {len(statewide)} Berkeley Lab queue requests have unresolved county geography. "
                           "Included only in statewide queries, excluded from county and distance results.")
    if lq:                                                      # scripts/queues/build_lbnl.py: utilities and ISO-NE, end of 2025
        region["datasets"].append({"layer": "Utility interconnection queues", "source": LBNL_QUEUE_SRC, "as_of": max(lq.values()),
                                   "notes": f"Active and suspended requests at {', '.join(sorted(lq))}, status as of the end of 2025; "
                                            "matched to substations by name and voltage. Berkeley Lab publishes once a year and its file "
                                            "must be downloaded by hand, so this is not refreshed automatically."})
    if (WEB / "ixcosts.json").exists():                         # scripts/queues/build_lbnl.py
        ix = json.loads((WEB / "ixcosts.json").read_text())
        sizes["ixcosts.json"] = dump(SOUT / "ixcosts.json", ix)
        region["layers"]["ixcosts"] = True
        src = ix["sources"]
        region["datasets"].append({"layer": "Interconnection costs", "source": "Berkeley Lab generator interconnection cost studies: "
                                   + "; ".join(f"{'non-ISO utilities (PacifiCorp, BPA, Duke)' if k == 'BA' else k} studies through {v['study_years_through']}"
                                               for k, v in src.items()),
                                   "as_of": min(v["study_years_through"] for v in src.values()) if src else None, "notes": IXCOST_NOTE})
    grids = sorted(k for k in (am.get("queue_as_of") or {}) if k in LIVE_QUEUES) or (["PJM"] if STATE == "oh" else [])
    add_freshness(region.get("datasets", []), STATE, grids)
    bb = [min(s_["bbox"][0] for s_ in shapes), min(s_["bbox"][1] for s_ in shapes), max(s_["bbox"][2] for s_ in shapes), max(s_["bbox"][3] for s_ in shapes)]
    region["bbox"] = [r5(v) for v in bb]
    dump(SOUT / "_region.json", region)
    if not os.environ.get("SKIP_META"):           # the refresh job builds states in parallel, then writes meta.json once
        write_meta(am.get("built"))
    total = sum(sizes.values())
    print(json.dumps(sizes, indent=1)); print("parcels:", n, "total bytes:", total)


def write_meta(built: str | None = None) -> None:
    """meta.json from every state's _region.json, plus _refresh.json: when the refresh job last checked each source."""
    import datetime as dt
    regions = [json.loads(p.read_text()) for p in sorted(OUT.glob("*/_region.json"))]
    state = REPO / "data" / "refresh" / "state.json"
    if state.exists():
        st = json.loads(state.read_text())
        dump(OUT / "_refresh.json", {"last_run": st.get("last_run"),
                                     "sources": {k: {f: v.get(f) for f in ("checked", "changed", "status", "latest")}
                                                 for k, v in st.get("sources", {}).items()}})
    dump(OUT / "meta.json", {
        "name": f"Siting connector ({len(regions)} states: {', '.join(r['state'] for r in regions)})",
        "built": built or (json.loads((OUT / "meta.json").read_text()).get("built") if (OUT / "meta.json").exists() else None)
                 or dt.date.today().isoformat(), "version": 4,
        "website": "https://ishaanmadhivanan.github.io/ercot-siting-screen/",
        "privacy": "Owner names are given only for government bodies and registered businesses. Individuals', trusts' and estates' names and all addresses are never included; use the parcel ID with the county office that keeps property records.",
        "limits": ["Screening only, not due diligence.",
                   "Cannot confirm grid capacity: grid operators' detailed models are restricted.",
                   "Cannot confirm gas supply, pressure or capacity on a pipeline.",
                   "Cannot confirm that land is for sale, its price or its zoning."],
        "regions": [lite(r) for r in regions]})


if __name__ == "__main__":
    write_meta(sys.argv[2] if len(sys.argv) > 2 else None) if STATE == "meta" else main()
