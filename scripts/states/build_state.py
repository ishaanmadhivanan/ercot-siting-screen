"""
build_state.py  --  one state's layers for the siting connector, in the same shapes as Texas and Ohio

Reads the downloads from fetch_state.py and extract_osm_state.py and writes data/processed/states/<st>/:
    app_data.json        county facts (grids, population, area, ozone, pipeline operators, queue by fuel), meta
    substations.geojson  OpenStreetMap substations of 60 kV and up, with queue load
    queue.geojson        PJM, MISO and SPP queue requests in the state, matched to substations by name and voltage
    plants.geojson, plants_proposed.geojson   EIA-860 (2024)
    airports.geojson     FAA, public and private
    counties.geojson
    parcels/<fips>.csv   parcels of 100+ acres with distances, owner type and floodplain share

Which grid serves a county: every utility serving the county (EIA-861 2025 service territories) and the
balancing authority each one reports (EIA-861 sales file). A county's main grid is the balancing authority
with the most operating power plant capacity in the county (EIA-860), else the one of the largest utility
serving it. PJM, MISO and SPP are named as such; other balancing authorities by their EIA code (e.g. DUK
for Duke Energy Carolinas), with names in grid_names.

    python scripts/states/build_state.py <st>            # everything except parcels (a minute or two)
    python scripts/states/build_state.py <st> parcels    # parcels (minutes to an hour; run where there is no time limit)
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import time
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

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(REPO / "scripts/web")); sys.path.insert(0, str(REPO / "scripts"))
from config import STATES, QUEUES  # noqa: E402
from queue_geography import queue_county  # noqa: E402
from build_layers import kv_list, match_queue  # noqa: E402
from build_parcels import STRONG, WEAK, TRUST, TYPE_RANK, CSV_COLS  # noqa: E402
import load_eia860 as e860  # noqa: E402

ST = sys.argv[1].lower()
CFG = STATES[ST]
ABBR, FIPS2, SNAME = CFG["abbr"], CFG["fips"], CFG["name"].upper()
RAW = REPO / "data/raw" / ST
OUT = REPO / "data/processed/states" / ST
OUT.mkdir(parents=True, exist_ok=True)
MI = 1609.344
SQM_PER_ACRE = 4046.8564224
MIN_ACRES = 100
_TO_EA = Transformer.from_crs("EPSG:4326", "EPSG:5070", always_xy=True)
FUEL = {"natural gas": "Gas", "gas": "Gas", "solar": "Solar", "wind": "Wind", "storage": "Battery", "battery": "Battery"}
GOV = re.compile(rf"\b(STATE OF {SNAME}|STATE OF {ABBR}|{SNAME} STATE|UNITED STATES|U S GOVERNMENT|U S A|USA|COUNTY OF|CITY OF|TOWN OF|VILLAGE OF|"
                 r"TOWNSHIP|TWP|BOARD OF EDUCATION|BOARD OF COMMISSIONERS|COUNTY COMMISSIONERS|COMMISSIONERS|SCHOOL DISTRICT|"
                 r"SCHOOL BOARD|PUBLIC SCHOOLS|UNIVERSITY|COLLEGE|DEPARTMENT OF|DEPT OF|DEPARTMENT|CONSERVANCY DISTRICT|PARK DISTRICT|"
                 r"PORT AUTHORITY|HOUSING AUTHORITY|SANITARY DISTRICT|WATER DISTRICT|WATER MANAGEMENT DISTRICT|CORPS OF ENGINEERS|"
                 r"NATIONAL FOREST|FOREST SERVICE|BUREAU OF LAND MANAGEMENT|FISH AND WILDLIFE|TRUSTEES OF THE INTERNAL IMPROVEMENT|"
                 r"LAND BANK|TRIBE|TRIBAL|NATION|COUNTY$)\b")
CLASS_GOV = re.compile(r"federal|state|county|municipal|local government|city|town|tribal|government", re.I)
RTO = {"PJM": "PJM", "MISO": "MISO", "SWPP": "SPP", "ERCO": "ERCOT", "CISO": "CAISO", "NYIS": "NYISO", "ISNE": "ISO-NE"}
RTO_NAME = {"PJM": "PJM Interconnection", "MISO": "MISO", "SPP": "Southwest Power Pool (SPP)", "ERCOT": "ERCOT", "CAISO": "California ISO (CAISO)",
            "NYISO": "New York ISO (NYISO)", "ISO-NE": "ISO New England (ISO-NE)"}


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


def to_ea(g):
    return shapely.transform(g, lambda xy: np.column_stack(_TO_EA.transform(xy[:, 0], xy[:, 1])))


def classify(name: str) -> tuple[str, bool]:
    n = re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", str(name or "").upper())).strip()
    if not n or n in ("UNKNOWN", "NONE", "NULL", "NAN", "N A", "NOT AVAILABLE", "CONFIDENTIAL"):
        return "U", False
    strong = bool(STRONG.search(n))
    if GOV.search(n) and (not strong or re.search(r"\b(CITY|COUNTY|STATE|VILLAGE|TOWN) OF\b", n)):
        return "G", True
    if strong:
        return "C", True
    if TRUST.search(n):
        return "T", False
    if WEAK.search(n):
        return "C", False
    return "I", False


def class_type(v) -> str:
    """Owner type from a state's property-class or ownership field, for states without owner names."""
    s = str(v or "").strip()
    if not s or s.lower() in ("none", "unknown", "<na>", "nan", "private"):
        return "U"
    if CFG["abbr"] == "IN":                       # Indiana DLGF property class: 600-670 government-owned exempt
        return "G" if s.isdigit() and 600 <= int(s) <= 670 else "U"
    if re.search(r"non ?profit|charit|relig|educational", s, re.I):
        return "U"
    return "G" if CLASS_GOV.search(s) else "U"


def counties():
    _, _, g, f = pyogrio.raw.read(f"/vsizip/{REPO / 'data/raw/web/cb_2023_us_county_500k.zip'}", columns=["GEOID", "NAME"])
    keep = np.array([str(x).startswith(FIPS2) for x in f[0]])
    ids, names, polys = list(f[0][keep]), list(f[1][keep]), shapely.from_wkb(g[keep])
    order = np.argsort(ids)
    return [ids[i] for i in order], [names[i] for i in order], polys[order]


def county_of(pts_lonlat, fips, polys):
    tree = STRtree(polys)
    pts = shapely.points(pts_lonlat)
    ip, jp = tree.query(pts, predicate="within")
    out = [None] * len(pts)
    for i, j in zip(ip, jp):
        out[i] = fips[j]
    return out


def ckey(s: str) -> str:
    s = re.split(r",|/|&|\band\b", str(s))[0].lower()
    s = re.sub(r"\s+(county|parish|co\.?)\b.*$", "", s.strip())
    return re.sub(r"^saint\b", "st", re.sub(r"[^a-z]", "", s.replace("st.", "st")))


def write_fc(name, feats):
    (OUT / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")))
    log(f"  {name}: {len(feats)}")


def places_zip():
    return RAW / "web" / f"cb_2023_{FIPS2}_place_500k.zip"


def latest(pattern: str) -> tuple[Path, int]:
    """Newest yearly file matching a glob under data/raw (the refresh job adds new years as EIA publishes them)."""
    found = sorted(REPO.glob("data/raw/" + pattern), key=lambda p: int(re.search(r"(20\d\d)", p.name).group(1)))
    return found[-1], int(re.search(r"(20\d\d)", found[-1].name).group(1))


def file_date(p: Path) -> str:
    return pd.Timestamp(p.stat().st_mtime, unit="s").strftime("%Y-%m-%d") if p.exists() else ""


# ------------------------------------------------------------------ grids by county (EIA-861)
def county_grids(fips, names, plant_ba):
    zpath, y = latest("eia861/f861*.zip")
    with zipfile.ZipFile(zpath) as z:
        st = pd.read_excel(z.open(next(n for n in z.namelist() if n.startswith("Service_Territory"))), sheet_name="Counties_States")
    st = st[st.State == ABBR]
    with zipfile.ZipFile(zpath) as z:
        sales = pd.read_excel(z.open(f"Sales_Ult_Cust_{y}.xlsx"), header=2)
        bas = pd.read_excel(z.open(f"Balancing_Authority_{y}.xlsx"))
    sales = sales[sales.State == ABBR]
    ba_of = sales.groupby("Utility Number")["BA Code"].agg(lambda s: s.dropna().mode().iloc[0] if s.notna().any() else None).to_dict()
    cust = pd.to_numeric(sales["Count"], errors="coerce").groupby(sales["Utility Number"]).max().to_dict()
    ba_name = dict(zip(bas["BA Code"], bas["Balancing Authority Name"]))
    key = {ckey(n): f for f, n in zip(fips, names)}
    out, names_used = {}, {}
    for cname, g in st.groupby("County"):
        f = key.get(ckey(cname))
        if not f:
            continue
        bas_here = defaultdict(float)
        for u in g["Utility Number"]:
            b = ba_of.get(u)
            if isinstance(b, str):
                bas_here[RTO.get(b, b)] += cust.get(u, 0) or 0
        if not bas_here:
            continue
        grids = sorted(bas_here, key=lambda b: -bas_here[b])
        pl = plant_ba.get(f, {})
        main, how = (max(pl, key=pl.get), "power plant capacity (EIA-860)") if pl else (grids[0], f"largest utility serving the county (EIA-861 {y})")
        if main not in grids:
            grids.insert(0, main)
        out[f] = {"grid": main, "grids": grids, "from": how}
        for b in grids:
            raw = next((k for k, v in RTO.items() if v == b), b)
            names_used[b] = RTO_NAME.get(b, ba_name.get(raw, b))
    if out or len(sales):
        if out:
            common = pd.Series([v["grid"] for v in out.values()]).mode().iloc[0]
        else:       # no county matched (Connecticut's 2022 planning regions): the state's balancing authority by customers
            w = defaultdict(float)
            for u, b in ba_of.items():
                if isinstance(b, str):
                    w[RTO.get(b, b)] += cust.get(u, 0) or 0
            common = max(w, key=w.get)
            raw = next((k for k, v in RTO.items() if v == common), common)
            names_used[common] = RTO_NAME.get(common, ba_name.get(raw, common))
        for f in fips:
            if f not in out:
                out[f] = {"grid": common, "grids": [common], "from": "state's most common balancing authority (county not matched in EIA-861)"}
                names_used.setdefault(common, common)
    return out, names_used


# ------------------------------------------------------------------ queues (PJM, MISO, SPP), filtered to the state
def fuel_of(text: str) -> str:
    t = str(text).lower()
    if re.search(r"\bgas\b|combustion|combined cycle|\bcc\b|\bct\b|\bctg\b|thermal|reciprocat", t):
        return "Gas"
    if re.search(r"solar|\bpv\b|photovoltaic", t):
        return "Solar"
    if "wind" in t:
        return "Wind"
    if re.search(r"storage|battery|\bbess\b", t):
        return "Battery"
    return "Other"


def num(v) -> float:
    x = pd.to_numeric(v, errors="coerce")
    return 0.0 if pd.isna(x) else float(x)


def ym(v) -> str:
    d = pd.to_datetime(v, errors="coerce")
    return "" if pd.isna(d) else d.strftime("%Y-%m")


# Retired county codes -> current ones. Connecticut replaced its 8 counties with 9 planning regions in 2022; each old
# county maps to the region holding its center (approximate: several counties straddle regions). Shannon County SD
# became Oglala Lakota County (46102) in 2015.
RETIRED_FIPS = {"09001": "09190", "09003": "09110", "09005": "09160", "09007": "09130", "09009": "09170",
                "09011": "09180", "09013": "09110", "09015": "09150", "46113": "46102"}


def queues(key, towns) -> pd.DataFrame:
    rows = []
    qraw = REPO / "data/raw/queues"
    if "PJM" in QUEUES[ST]:
        live = {"Active", "Engineering and Procurement", "Under Construction", "Partially in Service - Under Construction", "Suspended"}
        for fname in ("PlanningQueues.xml", "transitionProjects.xml"):
            root = ET.parse(REPO / "data/raw/oh/queues" / fname).getroot()
            for p in root:
                g = lambda k: (p.findtext(k) or "").strip()  # noqa: E731
                if g("State") not in (ABBR, CFG["name"]) or g("Status") not in live or "Generation" not in (g("ProjectType") or "Generation"):
                    continue
                mw = g("MaximumFacilityOutput") or g("MWO") or g("MWEnergy") or "0"
                qid = re.sub(r"\s*-\s*moved to TC\d.*$", "", g("ProjectNumber"))
                cod = g("ProjectedInServiceDate") or g("RevisedInServiceDate") or g("CommercialOperationMilestone")
                rows.append({"grid": "PJM", "queue_id": qid, "name": g("CommercialName") or g("Name"), "poi": g("Name"),
                             "fips": key.get(ckey(g("County"))), "location_text": g("County"), "mw": float(mw or 0),
                             "fuel": fuel_of(g("Fuel")), "tech": g("Fuel"), "status": g("Status"), "phase": g("Cycle") or g("Stage") or "",
                             "cod": ym(cod), "as_of": pd.Timestamp((REPO / "data/raw/oh/queues" / fname).stat().st_mtime, unit="s").strftime("%Y-%m-%d")})
    if "MISO" in QUEUES[ST]:
        path = qraw / "miso_queue.json"
        d = pd.DataFrame(json.loads(path.read_text()))
        live = d.applicationStatus.isin(["Active", "Pending Revision Approval"]) | (
            d.applicationStatus.eq("Done") & ~d.postGIAStatus.isin(["In Service", "Withdrawn", "Terminated"]))
        d = d[live & d.state.isin([ABBR, CFG["name"]])]
        as_of = pd.Timestamp(path.stat().st_mtime, unit="s").strftime("%Y-%m-%d")
        for r in d.itertuples():
            rows.append({"grid": "MISO", "queue_id": r.projectNumber, "name": r.projectNumber, "poi": r.poiName,
                         "fips": key.get(ckey(r.county)), "location_text": r.county, "mw": float(r.summerNetMW or 0),
                         "fuel": fuel_of(r.fuelType), "tech": r.fuelType,
                         "status": r.applicationStatus + (f" / {r.postGIAStatus}" if r.postGIAStatus else ""), "phase": r.studyCycle,
                         "cod": ym(r.inService), "as_of": as_of})
    if "SPP" in QUEUES[ST]:
        path = qraw / "spp_active.csv"
        raw = list(csv.reader(open(path, encoding="utf-8-sig")))
        as_of = pd.to_datetime(raw[0][1]).strftime("%Y-%m-%d")
        hdr = [h.strip() for h in raw[1]]
        d = pd.DataFrame([r[:len(hdr)] for r in raw[2:]], columns=hdr)
        d = d[d.State.str.strip().eq(ABBR) & ~d.Status.str.upper().str.contains("COMMERCIAL OPERATION|WITHDRAWN|TERMINATED")]
        for r in d.to_dict("records"):
            loc = r["Nearest Town or County"]
            k = ckey(loc)
            gen = f"{r['Generation Type']} {r['Fuel Type']}".strip()
            rows.append({"grid": "SPP", "queue_id": r["Generation Interconnection Number"], "name": r["Generation Interconnection Number"],
                         "poi": (r["Substation or Line"] or "").strip(), "fips": key.get(k) or towns.get(re.sub(r"[^a-z0-9]", "", str(loc).lower())),
                         "location_text": loc, "mw": float(pd.to_numeric(r["Capacity"], errors="coerce") or 0), "fuel": fuel_of(gen), "tech": gen,
                         "status": str(r["Status"]).title(), "phase": r["Current Cluster"], "cod": ym(r["Commercial Operation Date"]), "as_of": as_of})
    if "CAISO" in QUEUES[ST] and (qraw / "caiso_queue.xlsx").exists():
        path = qraw / "caiso_queue.xlsx"
        d = pd.read_excel(path, "Grid GenerationQueue", header=3)
        d = d[d["State"].astype(str).str.strip().eq(ABBR) & d["Queue Position"].notna()]
        as_of = pd.Timestamp(path.stat().st_mtime, unit="s").strftime("%Y-%m-%d")
        for r in d.to_dict("records"):
            fuels = " ".join(str(r.get(k) or "") for k in ("Fuel-1", "Fuel-2", "Fuel-3", "Type-1", "Type-2") if pd.notna(r.get(k)))
            rows.append({"grid": "CAISO", "queue_id": str(r["Queue Position"]), "name": str(r["Project Name"]), "poi": str(r.get("Station or Transmission Line") or ""),
                         "fips": key.get(ckey(r.get("County"))), "location_text": str(r.get("County") or ""),
                         "mw": num(r.get("Net MWs to Grid")), "fuel": fuel_of(fuels), "tech": fuels.strip(),
                         "status": str(r.get("Application Status") or "Active"), "phase": str(r.get("Study\nProcess") or ""),
                         "cod": ym(r.get("Current\nOn-line Date")), "as_of": as_of})
    if "NYISO" in QUEUES[ST] and (qraw / "nyiso_queue.xlsx").exists():
        path = qraw / "nyiso_queue.xlsx"
        as_of = pd.Timestamp(path.stat().st_mtime, unit="s").strftime("%Y-%m-%d")
        code = {"S": "Solar", "W": "Wind", "OSW": "Offshore wind", "ES": "Battery storage", "CC": "Gas combined cycle", "CT": "Gas combustion turbine",
                "NG": "Natural gas", "D": "Dual fuel", "H": "Hydro", "AC": "AC transmission", "DC": "DC transmission", "CR": "Capacity resource",
                "CS": "Solar + storage", "FC": "Fuel cell", "O": "Other"}
        for sheet in ("Interconnection Queue", " Cluster Projects"):
            d = pd.read_excel(path, sheet)
            d = d[d["State"].astype(str).str.strip().eq(ABBR) & d["Queue Pos."].notna()]
            for r in d.to_dict("records"):
                f = str(r.get("Type/ Fuel") or "").strip()
                tech = code.get(f, f)
                fuel = "Gas" if f in ("CC", "CT", "NG", "D") else "Solar" if f in ("S", "CS") else "Wind" if f in ("W", "OSW") else \
                    "Battery" if f == "ES" else "Other"
                rows.append({"grid": "NYISO", "queue_id": str(r["Queue Pos."]), "name": str(r.get("Project Name") or ""), "poi": str(r.get("Points of Interconnection") or ""),
                             "fips": key.get(ckey(r.get("County"))), "location_text": str(r.get("County") or ""),
                             "mw": num(r.get("SP (MW)")), "fuel": fuel, "tech": tech,
                             "status": f"NYISO status {r.get('Project Status #')}" if pd.notna(r.get("Project Status #")) else "Active",
                             "phase": "Cluster" if "Cluster" in sheet else "Serial", "cod": ym(r.get("Proposed COD")), "as_of": as_of})
    lb = qraw / "lbnl_active.csv"          # utilities outside the markets, and ISO-NE: Berkeley Lab snapshot (scripts/queues/build_lbnl.py)
    if lb.exists():
        d = pd.read_csv(lb, dtype=str).fillna("")
        valid = set(key.values())          # Berkeley Lab keeps retired codes (Connecticut's old counties, Shannon County SD)
        for r in d[d.state.eq(ABBR)].to_dict("records"):
            # Preserve the existing approximate CT crosswalk and retain source_fips below.
            f0 = RETIRED_FIPS.get(r["fips"], r["fips"])
            fips = queue_county(f0, FIPS2, valid, key.get(ckey(r["county"])))
            rows.append({"grid": r["grid"], "queue_id": r["queue_id"], "name": r["name"] or r["queue_id"], "poi": r["poi"],
                         "source_fips": r["fips"],
                         "fips": fips, "location_text": r["county"], "mw": num(r["mw"]), "fuel": fuel_of(r["type"]), "tech": r["type"],
                         "status": r["status"].title() + " (end of 2025, Berkeley Lab)", "phase": r["phase"], "cod": r["cod"],
                         "as_of": r["as_of"]})
    cols = ["grid", "queue_id", "name", "poi", "fips", "location_text", "mw", "fuel", "tech", "status", "phase", "cod", "as_of"]
    q = pd.DataFrame(rows, columns=cols + ["source_fips"])
    return q.drop_duplicates(["grid", "queue_id"], keep="last") if len(q) else q


# ------------------------------------------------------------------ layers
def layers() -> None:
    fips, names, polys = counties()
    key = {ckey(n): f for f, n in zip(fips, names)}
    cent = {f: (p.representative_point().x, p.representative_point().y) for f, p in zip(fips, polys)}
    _, _, plg, plf = pyogrio.raw.read(f"/vsizip/{places_zip()}", columns=["NAME"])
    pl_pts = shapely.point_on_surface(shapely.from_wkb(plg))
    pl_cty = county_of([(p.x, p.y) for p in pl_pts], fips, polys)
    towns = {re.sub(r"[^a-z0-9]", "", str(n).lower()): f for n, f in zip(plf[0], pl_cty) if f}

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

    q = queues(key, towns)
    qa = {g: str(s.max()) for g, s in q.groupby("grid").as_of}
    unplaced = q[q.fips.isna()] if len(q) else q
    # Preserve ambiguous Berkeley Lab requests for statewide queries only.
    statewide = unplaced[unplaced.source_fips.notna()].to_dict("records")
    q = q[q.fips.notna()].reset_index(drop=True) if len(q) else q
    stats = {}
    sub_q = defaultdict(lambda: {"direct": [], "tap": []})
    qfeats = []
    if len(q):
        q["size"] = ""
        match_queue(q, subs, cent)
        for r in q.itertuples():
            rec = [r.queue_id, r.name, r.fuel, round(r.mw, 1), r.cod, r.match]
            if r.sub and not r.sub2:
                sub_q[r.sub]["direct" if "Taps" not in r.how else "tap"].append(rec)
            elif r.sub and r.sub2:
                sub_q[r.sub]["tap"].append(rec); sub_q[r.sub2]["tap"].append(rec)
            qfeats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r.lon, r.lat]},
                           "properties": {"inr": r.queue_id, "grid": r.grid, "name": r.name, "fuel": r.fuel, "tech": r.tech, "mw": round(r.mw, 1),
                                          "cod": r.cod, "phase": r.phase, "size": "", "status": r.status, "as_of": r.as_of,
                                          "fips": r.fips, "county": names[fips.index(r.fips)], "poi": r.poi,
                                          "kv": None if pd.isna(r.kv) else r.kv, "match": r.match, "how": r.how, "sub": r.sub, "sub2": r.sub2}})
        stats = q.groupby("match").agg(n=("mw", "size"), mw=("mw", "sum")).round(0).to_dict("index")
    write_fc("queue.geojson", qfeats)
    log("  queue:", len(q), "placed in a county,", len(unplaced), "not;", stats)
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

    # EIA-860 plants, with each plant's balancing authority
    fuelmap = dict(pd.read_csv(REPO / "data/seed/dim_fuel.csv")[["technology", "fuel_category"]].values)
    e860_zip, e860_year = latest("eia860*.zip")
    with zipfile.ZipFile(e860_zip) as zf:
        pm, gm = e860.find_member(zf, r"^2_+.*plant"), e860.find_member(zf, r"^3_1.*generator")
        pl = e860.read_sheet(zf, pm, 0, "Plant Code")
        pl = pl[pl[e860.pick(pl, "State")].astype(str).str.upper() == ABBR]
        pl = pl.rename(columns={e860.pick(pl, "Plant Code"): "code", e860.pick(pl, "Plant Name"): "pname", e860.pick(pl, "Latitude"): "lat",
                                e860.pick(pl, "Longitude"): "lon", e860.pick(pl, "Balancing Authority Code"): "ba"})[["code", "pname", "lat", "lon", "ba"]]
        gens = []
        for sheet, grp in (("Operable", "Operating"), ("Proposed", "Proposed")):
            g = e860.read_sheet(zf, gm, sheet, "Plant Code")
            gens.append(pd.DataFrame({"code": g[e860.pick(g, "Plant Code")], "mw": pd.to_numeric(g[e860.pick(g, "Nameplate Capacity (MW)")], errors="coerce"),
                                      "tech": g[e860.pick(g, "Technology")], "year": pd.to_numeric(g.get("Operating Year"), errors="coerce"), "grp": grp}))
    gen = pd.concat(gens).merge(pl, on="code")
    gen["fuel"] = gen.tech.map(fuelmap).fillna("Other")
    gen.loc[gen.fuel.isin(["Biomass", "Geothermal", "Oil", "Hydro"]), "fuel"] = "Other"
    gen = gen[pd.to_numeric(gen.lat, errors="coerce").notna()].copy()
    gen["lat"] = gen.lat.astype(float); gen["lon"] = gen.lon.astype(float)
    gen["fips"] = county_of(list(zip(gen.lon, gen.lat)), fips, polys)
    gen["grid"] = gen.ba.map(lambda b: RTO.get(str(b), str(b)) if isinstance(b, str) and b.strip() else "")
    plant_ba = defaultdict(lambda: defaultdict(float))
    for r in gen[(gen.grp == "Operating") & gen.fips.notna() & gen.grid.ne("")].itertuples():
        plant_ba[r.fips][r.grid] += r.mw or 0
    for grp, name in (("Operating", "plants.geojson"), ("Proposed", "plants_proposed.geojson")):
        feats = []
        for code, g in gen[gen.grp == grp].groupby("code"):
            by = g.groupby("fuel").mw.sum().sort_values(ascending=False)
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(float(g.lon.iloc[0]), 5), round(float(g.lat.iloc[0]), 5)]},
                          "properties": {"id": int(code), "name": g.pname.iloc[0], "fips": g.fips.iloc[0], "grid": g.grid.iloc[0], "mw": round(float(g.mw.sum()), 1),
                                         "fuel": by.index[0], "mix": "; ".join(f"{k} {v:,.0f} MW" for k, v in by.items()),
                                         "tech": "; ".join(sorted(set(map(str, g.tech)))), "units": int(len(g)),
                                         "first": int(g.year.min()) if g.year.notna().any() else None}})
        write_fc(name, feats)

    grids, grid_names = county_grids(fips, names, plant_ba)

    air = json.loads((RAW / "web" / f"airports_{ST}.geojson").read_text())["features"]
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

    pop = pd.read_csv(REPO / "data/raw/co-est2025-alldata.csv", encoding="latin-1", dtype={"STATE": str, "COUNTY": str})
    pop = pop[(pop.STATE == FIPS2) & (pop.COUNTY != "000")]
    popd = dict(zip(FIPS2 + pop.COUNTY, pop.POPESTIMATE2025))
    with zipfile.ZipFile(REPO / "data/raw/2024_Gaz_counties_national.zip") as z:
        gz = pd.read_csv(z.open(z.namelist()[0]), sep="\t", dtype={"GEOID": str})
    gz.columns = [c.strip() for c in gz.columns]
    area = dict(zip(gz.GEOID, gz.ALAND_SQMI))
    oz = ozone(fips)
    pipes = json.loads((RAW / "pipes" / f"eia_ng_pipelines_{ST}.geojson").read_text())["features"]
    pg = [(shapely.geometry.shape(f["geometry"]), f["properties"]) for f in pipes if f.get("geometry")]
    county_pipes = defaultdict(lambda: defaultdict(float))
    if pg:
        pg_ea = to_ea(np.array([g for g, _ in pg]))
        cpolys_ea = to_ea(polys)
        tree = STRtree(pg_ea)
        for ci, cp in enumerate(cpolys_ea):
            for j in tree.query(cp, predicate="intersects"):
                county_pipes[fips[ci]][(pg[j][1].get("operator") or "").strip()] += shapely.length(shapely.intersection(pg_ea[j], cp)) / MI
    rules = pd.read_csv(REPO / "data/seed/ozone_classification_rules.csv").set_index("classification")
    dfirm = dfirm_ids()
    cs = {}
    for f, n in zip(fips, names):
        a = {"ozone_classification": "Attainment"}
        if f in oz:
            cls, detail = oz[f]; r = rules.loc[cls]
            a = {"ozone_classification": cls, "ozone_standards_detail": detail, "nox_major_source_tpy": float(r["nox_major_source_tpy"]),
                 "nox_offset_ratio": float(r["nox_offset_ratio"])}
        top = sorted(county_pipes[f].items(), key=lambda kv: -kv[1])[:8]
        a["gas_pipe_miles"] = round(sum(county_pipes[f].values()), 1)
        gi = grids.get(f, {"grid": "", "grids": [], "from": "no utility listed in EIA-861"})
        a["main_grid_from"] = gi["from"]
        cq = q[q.fips == f].groupby("fuel").agg(n=("mw", "size"), mw=("mw", "sum")) if len(q) else pd.DataFrame()
        cs[f] = {"name": n, "ercot": False, "grid": gi["grid"], "grids": gi["grids"], "pop": int(popd.get(f, 0)), "sqmi": float(area.get(f, 0)),
                 "f": {}, "s": {}, "a": a, "flood_mapped": (f + "C") in dfirm, "pipes": [[k.title(), round(v, 1), None] for k, v in top if k],
                 "queue": {k: [int(v.n), round(float(v.mw), 1)] for k, v in cq.iterrows()}}
    cfe = [{"type": "Feature", "id": int(f), "geometry": json.loads(shapely.to_geojson(shapely.set_precision(shapely.simplify(p, 0.003, preserve_topology=True), 0.0001))),
            "properties": {"fips": f, "name": n, "ercot": False, "grid": cs[f]["grid"], "grids": ";".join(cs[f]["grids"]), "ozone": cs[f]["a"]["ozone_classification"]}}
           for f, n, p in zip(fips, names, polys)]
    write_fc("counties.geojson", cfe)
    meta = {"built": pd.Timestamp.now().strftime("%Y-%m-%d"), "osm": osm["osm3s"]["timestamp_osm_base"], "pipes": "EIA map, updated 2020",
            "queue": max(qa.values()) if qa else "", "queue_as_of": qa, "eia": e860_year, "eia861": latest("eia861/f861*.zip")[1],
            "airports": eff.replace("/", "-"), "greenbook": OZ_DATE[0] or file_date(RAW / "air" / f"epa_greenbook_{ST}.html"),
            "fema": file_date(RAW / "fema_sfha" / "_dfirm_ids.json"), "parcels": file_date(RAW / "parcels" / "_state.json")[:7],
            "queue_match": {k: {"n": int(v["n"]), "mw": float(v["mw"])} for k, v in stats.items()},
            "queue_unplaced": int(len(unplaced)), "grid_names": grid_names}
    (OUT / "app_data.json").write_text(json.dumps({"meta": meta, "metrics": [], "counties": cs,
                                                  "sub_queue": dict(sub_q), "statewide_queue": statewide}))
    gcount = defaultdict(int)
    for c in cs.values():
        gcount[c["grid"]] += 1
    log("  counties:", len(cs), "main grids:", dict(gcount), "ozone nonattainment:",
        sum(1 for c in cs.values() if c["a"]["ozone_classification"] != "Attainment"), "flood-mapped:", sum(c["flood_mapped"] for c in cs.values()))


OZ_DATE = [""]          # "data current as of" date printed on the Green Book page


def ozone(fips) -> dict:
    from io import StringIO
    html = (RAW / "air" / f"epa_greenbook_{ST}.html").read_text(errors="replace")
    if not html.strip():
        log("  Green Book: EPA lists no nonattainment area in this state"); return {}
    m = re.search(r"current as of ([A-Za-z]+ \d{1,2}, \d{4})", html)
    if m:
        OZ_DATE[0] = pd.to_datetime(m.group(1)).strftime("%Y-%m-%d")
    yy = f"{int(m.group(1)[-4:]) % 100:02d}" if m else "26"
    try:
        df = pd.read_html(StringIO(html))[0].iloc[:, :9]
    except ValueError:
        log("  Green Book: no table (no nonattainment areas listed)"); return {}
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
    log("  Green Book:", m.group(1) if m else "?", "ozone counties", len(out))
    return out


# ------------------------------------------------------------------ parcels
NOT_LAND = re.compile(r"^(ROW|R/?W|R-O-W|RW|WATER|WTR|LAKE|RIVER|GAP|HYDRO|RAIL|RAILROAD|RR|ROAD|ROADS|STREET|ALLEY|CANAL|POND|RESERVOIR|"
                      r"UNKNOWN|UNK|NO RECORD|<NEW PARCEL>|NONE|NULL)$|\b(RIVER|LAKE|WATER|RESERVOIR)\b", re.I)
PUBLIC_ID = re.compile(r"\b(USA|US|BLM|USFS|FOREST|SITLA|STATE|SCHOOL LAND|NATIONAL|NM|NRA|GCNRA|PARK|INDIAN|TRIBAL|FEDERAL|NSA|ARMY|NAVY|"
                       r"CORPS|IND|MILITARY|WILDLIFE|REFUGE)\b", re.I)


def clean_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Drop shapes that are not land parcels (right-of-way, water, gaps, placeholders) and mark public-land
    placeholders (parcel ID 'BLM', 'USA', 'SITLA'...) as government. Only IDs without digits are judged; numbered
    parcels are kept as they are."""
    out, dropped = [], 0
    for r in rows:
        pid = str(r["pid"]).strip().replace("_", " ")
        if pid and not re.search(r"\d", pid):
            if PUBLIC_ID.search(pid) and not NOT_LAND.search(pid):
                if r["ot"] == "U":
                    r["ot"] = "G"
            elif NOT_LAND.search(pid) or r["ot"] == "U":
                dropped += 1
                continue
        elif not pid and r["ot"] not in ("G",):
            dropped += 1
            continue
        r["on"] = str(r["on"]).strip(" ,;")
        out.append(r)
    return out, dropped


def write_parcels(rows_by_fips: dict) -> int:
    pdir = OUT / "parcels"
    pdir.mkdir(exist_ok=True)
    for old in pdir.glob("*.csv"):
        old.unlink()
    tot = 0
    for f, rr in sorted(rows_by_fips.items()):
        with open(pdir / f"{f}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow(CSV_COLS)
            for k, r in enumerate(rr):
                r["id"] = f"{f}-{k}"
                w.writerow(["" if (isinstance(r[c], float) and np.isnan(r[c])) else r[c] for c in CSV_COLS]); tot += 1
    return tot


def clean() -> None:
    """Re-apply clean_rows to parcels/<fips>.csv already written (renumbers parcel IDs)."""
    rows, dropped = {}, 0
    for f in sorted((OUT / "parcels").glob("*.csv")):
        rr, d = clean_rows(list(csv.DictReader(open(f, newline="", encoding="utf-8"))))
        rows[f.stem] = rr; dropped += d
    log(f"  cleaned: {write_parcels(rows)} parcels kept, {dropped} not-land shapes dropped")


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


def flood_tiles(tile: float = 2000.0):
    """FEMA zones in equal-area meters, cut into tiles of `tile` meters so each intersection with a parcel stays small
    (intersecting whole county-size zone polygons was 90% of the run time)."""
    fl = [shapely.geometry.shape(ft["geometry"]) for f in sorted((RAW / "fema_sfha").glob("page_*.geojson"))
          for ft in json.loads(f.read_text())["features"] if ft.get("geometry")]
    if not fl:
        return np.array([], dtype=object)
    fl = shapely.make_valid(to_ea(np.array(fl, dtype=object)))
    pieces = []
    for g in fl:
        x0, y0, x1, y1 = g.bounds
        if x1 - x0 <= tile and y1 - y0 <= tile:
            pieces.append(g); continue
        for i in range(int(x0 // tile), int(x1 // tile) + 1):
            for j in range(int(y0 // tile), int(y1 // tile) + 1):
                try:
                    c = shapely.clip_by_rect(g, i * tile, j * tile, (i + 1) * tile, (j + 1) * tile)
                except shapely.errors.GEOSException:          # a degenerate ring in FEMA's shape: snap to 1 cm and retry
                    g = shapely.make_valid(shapely.set_precision(g, 0.01))
                    c = shapely.clip_by_rect(g, i * tile, j * tile, (i + 1) * tile, (j + 1) * tile)
                if not c.is_empty:
                    pieces.append(c)
    return np.array(pieces, dtype=object)


def flood_share(g, fl) -> np.ndarray:
    """Percent of each parcel inside FEMA's 1% annual-chance floodplain. Overlapping zone polygons are summed and
    capped at 100, as for Texas and Ohio."""
    out = np.zeros(len(g))
    if not len(fl):
        return out
    ip, iflood = STRtree(fl).query(g, predicate="intersects")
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
    P = CFG["parcels"]
    fips, names, polys = counties()
    key = {ckey(n): f for f, n in zip(fips, names)}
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
    log(f"  read {len(recs)} records")
    geoms = shapely.make_valid(np.array(geoms))
    wk = np.array([hashlib.md5(shapely.to_wkb(shapely.set_precision(g, 1e-6))).hexdigest() for g in geoms])
    _, first, inverse = np.unique(wk, return_index=True, return_inverse=True)
    ea = to_ea(geoms[first]); acres = shapely.area(ea) / SQM_PER_ACRE
    big = np.where(acres >= MIN_ACRES)[0]
    log(f"  {len(recs)} records, {len(first)} unique shapes, {len(big)} of 100+ acres")
    subs = json.loads((OUT / "substations.geojson").read_text())["features"]

    def pt_tree(minkv):
        pts = [shapely.Point(f["geometry"]["coordinates"]) for f in subs if (f["properties"]["kv"] or 0) >= minkv]
        return STRtree(to_ea(np.array(pts))) if pts else None
    pipes = [shapely.geometry.shape(f["geometry"]) for f in json.loads((RAW / "pipes" / f"eia_ng_pipelines_{ST}.geojson").read_text())["features"]
             if f.get("geometry") and (f["properties"].get("status") or "Operating") == "Operating"]
    roads = [shapely.LineString(r["coords"]) for r in json.loads((RAW / "osm/roads.json").read_text())]
    _, _, plg, _ = pyogrio.raw.read(f"/vsizip/{places_zip()}", columns=["NAME"])
    air = [shapely.Point(f["geometry"]["coordinates"]) for f in json.loads((OUT / "airports.geojson").read_text())["features"] if f["properties"]["use"] == "Public"]
    trees = {"pipe": STRtree(to_ea(np.array(pipes))) if pipes else None, "s69": pt_tree(60), "s138": pt_tree(130), "s345": pt_tree(340),
             "road": STRtree(to_ea(np.array(roads))), "place": STRtree(to_ea(shapely.from_wkb(plg))),
             "air": STRtree(to_ea(np.array(air))) if air else None}
    g = ea[big]
    d = {k: (nearest(t, g) if t is not None else np.full(len(g), np.nan)) for k, t in trees.items()}
    log("  distances done")
    fl = flood_tiles()
    d["flood"] = flood_share(g, fl)
    log(f"  flood: {len(fl)} zone pieces, {int((d['flood'] > 0).sum())} parcels touch the floodplain")
    pts = shapely.point_on_surface(geoms[first][big])
    by_shape = defaultdict(list)
    for r, s in enumerate(inverse):
        by_shape[int(s)].append(r)
    pfips = county_of([(p.x, p.y) for p in pts], fips, polys)
    rows = defaultdict(list)
    mapped = dfirm_ids()
    skipped = 0
    for n, s in enumerate(big):
        rr = by_shape[int(s)]
        names_ = sorted({str(recs[r].get(k) or "").strip() for r in rr for k in P["owners"] if str(recs[r].get(k) or "").strip()})
        typed = [classify(x) + (x,) for x in names_]
        if not typed and P.get("class"):
            typed = [(class_type(recs[r].get(P["class"])), False, "") for r in rr]
        typed = typed or [("U", False, "")]
        code, publish, nm = max(typed, key=lambda t: TYPE_RANK[t[0]])
        a = recs[rr[0]]
        pin = str(a.get(P["pid"]) or "").strip()
        if pin in ("", "0", "9999", "None") and code == "U":
            skipped += 1
            continue                       # no parcel number and no owner: road right-of-way or unparcelled land
        f = pfips[n]
        if not f:
            continue
        rows[f].append({"fips": f, "ac": int(round(acres[s])), "ot": code, "on": re.sub(r"\s+", " ", nm).title() if publish else "",
                        "no": len(names_), "pid": pin, "gid": str(a.get(P["gid"]) or "").strip(),
                        "dp20": "", "dpa": d["pipe"][n], "ds69": d["s69"][n], "ds138": d["s138"][n], "ds345": d["s345"][n],
                        "drd": d["road"][n], "dpl": d["place"][n], "dair": d["air"][n],
                        "fl": d["flood"][n] if (f + "C") in mapped else -1, "lat": round(pts[n].y, 5), "lon": round(pts[n].x, 5)})
    dropped = 0
    for f in list(rows):
        rows[f], d = clean_rows(rows[f]); dropped += d
    tot = write_parcels(rows)
    log(f"  parcels written: {tot} in {len(rows)} counties ({skipped + dropped} right-of-way, water and unnumbered shapes dropped)")


def qdigest() -> None:
    """Fingerprint of this state's queue requests (dates left out), so the refresh job rebuilds only states whose queue changed."""
    fips, names, polys = counties()
    key = {ckey(n): f for f, n in zip(fips, names)}
    _, _, plg, plf = pyogrio.raw.read(f"/vsizip/{places_zip()}", columns=["NAME"])
    pl_cty = county_of([(p.x, p.y) for p in shapely.point_on_surface(shapely.from_wkb(plg))], fips, polys)
    towns = {re.sub(r"[^a-z0-9]", "", str(n).lower()): f for n, f in zip(plf[0], pl_cty) if f}
    q = queues(key, towns)
    body = q.drop(columns=["as_of"]).sort_values(["grid", "queue_id"]).to_csv(index=False) if len(q) else ""
    print(json.dumps({"state": ST, "n": int(len(q)), "digest": hashlib.sha256(body.encode()).hexdigest()[:16]}))


if __name__ == "__main__":
    {"parcels": parcels, "clean": clean, "qdigest": qdigest}.get((sys.argv[2:] or [""])[0], layers)()
