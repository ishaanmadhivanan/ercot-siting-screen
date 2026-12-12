"""
build_prices_states.py  --  wholesale power prices for every state outside Texas and Ohio

Each county gets the public price point(s) that best stand for power there, and each point gets yearly
day-ahead (and where free, real-time) averages, on-peak and off-peak averages and the share of hours at
or below zero. Written to data/processed/states/<st>/prices.json; the connector reads it per county.

Price points by grid:
  PJM    the 21 PJM transmission zones and PJM hubs: yearly averages from the Independent Market Monitor's
         State of the Market tables (Monitoring Analytics, Tables 3-34 and 3-35; PJM's hourly data needs an
         API key). County -> zone from investor-owned utility service territories (HIFLD) covering 10%+ of
         the county; co-op-only counties take the nearest zone (Kentucky's take EKPC, the co-ops' zone).
  MISO   the 8 MISO trading hubs, hourly day-ahead and real-time (MISO market reports); county -> nearest hub.
  SPP    SPP North and South hubs, hourly day-ahead (SPP market files); county -> North above 37 N, else South.
  NYISO  the 11 NYISO zones, hourly day-ahead (NYISO); county -> zone(s) named for it in NYISO's
         interconnection queue (every project lists county and zone), 25%+ of mentions.
  CAISO  utility load areas (PG&E, SCE, SDG&E) and trading hubs (NP15, SP15, ZP26), hourly day-ahead (OASIS);
         county -> utility territories covering 10%+ (HIFLD), else nearest trading hub.
  ISO-NE and the West outside CAISO: daily next-day on-peak index from ICE via EIA (Mass Hub; Mid-C;
         Palo Verde). On-peak only: the only free daily price there.
  Southeast and other utility areas outside organized markets: no public wholesale price; the note says so.
Gas: Henry Hub daily and the state's monthly natural gas price to power plants (EIA).

    python scripts/prices/fetch_iso_prices.py           (hourly ISO files)
    python scripts/prices/build_prices_states.py [st ...]
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import math
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/states"))
from config import STATES  # noqa: E402

RAW = REPO / "data/raw/prices"
ISO = RAW / "iso"
PROC = REPO / "data/processed/states"
UA = {"User-Agent": "ercot-siting-screen/1.0 (github.com/ishaanmadhivanan/ercot-siting-screen)"}
HIFLD = "https://services3.arcgis.com/OYP7N6mAJJCyH6hd/arcgis/rest/services/Electric_Retail_Service_Territories_HIFLD/FeatureServer/0/query"
_EA = Transformer.from_crs(4326, 5070, always_xy=True)

# PJM zones (State of the Market names) and the investor-owned utilities (EIA / HIFLD IDs) that make them up
PJM_ZONE_NAME = {
    "ACEC": "Atlantic City Electric", "AEP": "AEP (Appalachian Power, Indiana Michigan Power, Kentucky Power, AEP Ohio, Wheeling Power)",
    "APS": "Allegheny Power (Mon Power, Potomac Edison, West Penn Power)", "ATSI": "ATSI (FirstEnergy Ohio and Penn Power)",
    "BGE": "Baltimore Gas and Electric", "COMED": "Commonwealth Edison", "DAY": "Dayton (AES Ohio)", "DUKE": "Duke Energy Ohio and Kentucky (DEOK)",
    "DOM": "Dominion Energy Virginia", "DPL": "Delmarva Power", "DUQ": "Duquesne Light", "EKPC": "East Kentucky Power Cooperative",
    "JCPLC": "Jersey Central Power & Light", "MEC": "Met-Ed", "OVEC": "Ohio Valley Electric", "PECO": "PECO Energy", "PE": "Penelec",
    "PEPCO": "Potomac Electric Power", "PPL": "PPL Electric Utilities", "PSEG": "Public Service Electric and Gas", "REC": "Rockland Electric"}
PJM_IOU = {"15270": "PEPCO", "5027": "DPL", "4110": "COMED", "9324": "AEP", "19446": "DUKE", "1167": "BGE", "963": "ACEC", "15477": "PSEG",
           "733": "AEP", "3755": "ATSI", "4922": "DAY", "3542": "DUKE", "9726": "JCPLC", "22053": "AEP", "10331": "AEP", "12390": "MEC",
           "13998": "ATSI", "14006": "AEP", "14711": "PE", "14716": "ATSI", "18997": "ATSI", "20521": "AEP", "5487": "DUQ", "12796": "APS",
           "14940": "PECO", "14715": "PPL", "15263": "APS", "20387": "APS", "19876": "DOM", "3597": "PPL", "19390": "PPL", "20334": "PE",
           "1764": "APS", "16213": "REC"}
PJM_HUBS = ["WESTERN HUB", "EASTERN HUB", "AEP-DAYTON HUB", "CHICAGO HUB", "DOMINION HUB", "N ILLINOIS HUB", "NEW JERSEY HUB", "OHIO HUB"]
SOM = {"2024": "2024-som-pjm-sec3.pdf", "2025": "2025-som-pjm-sec3.pdf", "2026 (Jan-Sep)": "2026q3-som-pjm-sec3.pdf"}
CAISO_IOU = {"14328": "DLAP_PGAE-APND", "17609": "DLAP_SCE-APND", "16609": "DLAP_SDGE-APND"}
MISO_HUB_AT = {"ARKANSAS.HUB": (34.75, -92.3), "ILLINOIS.HUB": (40.0, -89.2), "INDIANA.HUB": (39.8, -86.2), "LOUISIANA.HUB": (30.6, -91.4),
               "MICHIGAN.HUB": (42.8, -84.6), "MINN.HUB": (45.0, -93.5), "MS.HUB": (32.3, -90.2), "TEXAS.HUB": (30.3, -94.2)}
NAMES = {"ARKANSAS.HUB": "MISO Arkansas Hub", "ILLINOIS.HUB": "MISO Illinois Hub", "INDIANA.HUB": "MISO Indiana Hub",
         "LOUISIANA.HUB": "MISO Louisiana Hub", "MICHIGAN.HUB": "MISO Michigan Hub", "MINN.HUB": "MISO Minnesota Hub", "MS.HUB": "MISO Mississippi Hub",
         "TEXAS.HUB": "MISO Texas Hub", "SPPNORTH_HUB": "SPP North Hub", "SPPSOUTH_HUB": "SPP South Hub",
         "DLAP_PGAE-APND": "CAISO PG&E load area", "DLAP_SCE-APND": "CAISO SCE load area", "DLAP_SDGE-APND": "CAISO SDG&E load area",
         "TH_NP15_GEN-APND": "CAISO NP15 hub", "TH_SP15_GEN-APND": "CAISO SP15 hub", "TH_ZP26_GEN-APND": "CAISO ZP26 hub",
         "ICE:Nepool MH DA LMP Peak": "ISO-NE Mass Hub (ICE next-day on-peak)", "ICE:Mid C Peak": "Mid-Columbia (ICE next-day on-peak)",
         "ICE:Palo Verde Peak": "Palo Verde (ICE next-day on-peak)", "ICE:PJM WH Real Time Peak": "PJM Western Hub (ICE next-day on-peak)"}
NY_ZONES = {"WEST": "A", "GENESE": "B", "CENTRL": "C", "NORTH": "D", "MHK VL": "E", "CAPITL": "F", "HUD VL": "G", "MILLWD": "H",
            "DUNWOD": "I", "N.Y.C.": "J", "LONGIL": "K"}
NY_NAME = {"A": "West", "B": "Genesee", "C": "Central", "D": "North", "E": "Mohawk Valley", "F": "Capital", "G": "Hudson Valley", "H": "Millwood",
           "I": "Dunwoodie", "J": "New York City", "K": "Long Island"}
WEST_ICE = {"wa": "Mid C", "or": "Mid C", "id": "Mid C", "mt": "Mid C", "az": "Palo Verde", "nm": "Palo Verde", "nv": "Palo Verde",
            "ut": "Palo Verde", "co": "Palo Verde", "wy": "Palo Verde", "ca": "Palo Verde"}
WEST_BA = {"BPAT", "PACW", "PACE", "PSEI", "AVA", "IPCO", "NWMT", "PGE", "SCL", "TPWR", "CHPD", "DOPD", "GCPD", "PSCO", "WACM", "WAUW", "AZPS",
           "SRP", "TEPC", "EPE", "PNM", "NEVP", "WALC", "LDWP", "BANC", "IID", "TIDC", "GRID", "GWA", "WWA", "AVRN", "NWMT", "DEAA", "HGMA", "GRIF"}


def ea(g):
    return shapely.transform(g, lambda xy: np.column_stack(_EA.transform(xy[:, 0], xy[:, 1])))


def get(url: str, params: dict | None = None, timeout: int = 180) -> bytes:
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------ hourly ISO files -> yearly statistics
def hourly_stats(path: Path, peak_he: range) -> dict:
    """{node: {year: {...}}} from date, hour_ending, node, price. On-peak = weekdays in peak_he (local time)."""
    if not path.exists():
        return {}
    d = pd.read_csv(path, dtype={"node": str})
    d["price"] = pd.to_numeric(d.price, errors="coerce")
    d = d.dropna(subset=["price"]).drop_duplicates(["date", "hour_ending", "node"])
    d["date"] = pd.to_datetime(d.date)
    d["year"] = d.date.dt.year.astype(str)
    d["peak"] = (d.date.dt.weekday < 5) & d.hour_ending.isin(peak_he)
    out = collections.defaultdict(dict)
    for (node, y), g in d.groupby(["node", "year"]):
        out[node][y] = {"avg": round(g.price.mean(), 2), "on_peak": round(g.price[g.peak].mean(), 2), "off_peak": round(g.price[~g.peak].mean(), 2),
                        "pct_at_or_below_zero": round(100 * (g.price <= 0).mean(), 1), "hours": int(len(g)),
                        "through": g.date.max().strftime("%Y-%m-%d")}
    return dict(out)


def merge_rt(da: dict, rt: dict) -> dict:
    out = {}
    for node, years in da.items():
        out[node] = {}
        for y, s in years.items():
            s = {"day_ahead_avg": s["avg"], "day_ahead_on_peak": s["on_peak"], "day_ahead_off_peak": s["off_peak"],
                 "day_ahead_pct_at_or_below_zero": s["pct_at_or_below_zero"], "through": s["through"]}
            r = rt.get(node, {}).get(y)
            if r:
                s.update(real_time_avg=r["avg"], real_time_pct_at_or_below_zero=r["pct_at_or_below_zero"])
            out[node][y] = s
    return out


def som() -> tuple[dict, dict]:
    """PJM zone and hub yearly averages (PLMP, the price PJM settles on) from the market monitor's tables."""
    num = r"\(?\$?([\d,]+\.\d\d)\)?"

    def table(text, caption, names):
        i = re.search(r"\s+".join(map(re.escape, caption.split())), text).start()
        block, out = text[i:i + 12000], {}
        for n in names:
            m = re.search(r"(?<![A-Z-])" + re.escape(n) + r"\s+" + r"\s+".join([num] * 3) + r"\s+\(?[\d.]+%\)?\s+" + num + r"\s+" + num, block)
            if m:
                g = [float(x.replace(",", "")) for x in m.groups()]
                out[n] = {"day_ahead_avg": g[1], "real_time_avg": g[4]}
        return out
    zones, hubs = collections.defaultdict(dict), collections.defaultdict(dict)
    for label, f in SOM.items():
        txt = subprocess.run(["pdftotext", "-layout", str(RAW / "pjm" / f), "-"], capture_output=True, text=True).stdout
        for z, v in table(txt, "zonal average DLMP and PLMP (Dollars", list(PJM_ZONE_NAME)).items():
            zones["PJM:" + z][label] = v
        for h, v in table(txt, "average DLMP and PLMP for PJM hubs", PJM_HUBS).items():
            hubs["PJM:" + h][label] = v
        assert len([z for z in zones if label in zones[z]]) >= 20, (label, sorted(zones))
    return dict(zones), dict(hubs)


def ice() -> dict:
    out = collections.defaultdict(dict)
    for f in sorted((RAW / "eia_ice").glob("ice_electric-*.xlsx")):
        d = pd.read_excel(f)
        d["day"] = pd.to_datetime(d["Delivery start date"])
        for hub, g in d.groupby("Price hub"):
            y = str(g.day.dt.year.mode()[0])
            out["ICE:" + hub][y] = {"on_peak_index_avg": round(float(g["Wtd avg price $/MWh"].mean()), 2), "days": int(len(g)),
                                    "through": g.day.max().strftime("%Y-%m-%d")}
    return dict(out)


# ------------------------------------------------------------------ gas
def gas(st: str) -> dict:
    out = {}
    hh = pd.read_excel(RAW / "eia_henry_hub_daily.xls", sheet_name="Data 1", header=2)
    hh.columns = ["date", "price"]; hh = hh.dropna(); hh["date"] = pd.to_datetime(hh.date)
    last12 = hh[hh.date > hh.date.max() - pd.DateOffset(years=1)]
    out["henry_hub_daily"] = {"last": round(float(hh.price.iloc[-1]), 2), "last_date": hh.date.iloc[-1].strftime("%Y-%m-%d"),
                              "avg_last_12_months": round(float(last12.price.mean()), 2), "unit": "$/MMBtu"}
    f = RAW / "eia_gas" / f"N3045{st.upper()}3m.xls"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            f.write_bytes(get(f"https://www.eia.gov/dnav/ng/hist_xls/N3045{st.upper()}3m.xls"))
        except Exception:  # noqa: BLE001
            f.write_bytes(b"")
    if f.stat().st_size > 1000:
        try:
            d = pd.read_excel(f, sheet_name="Data 1", header=2)
            d.columns = ["date", "price"]; d = d.dropna(); d["date"] = pd.to_datetime(d.date)
            if len(d):
                l12 = d[d.date > d.date.max() - pd.DateOffset(years=1)]
                out["state_electric_power_monthly"] = {"last": round(float(d.price.iloc[-1]), 2), "last_date": d.date.iloc[-1].strftime("%Y-%m"),
                                                       "avg_last_12_months": round(float(l12.price.mean()), 2), "unit": "$/Mcf",
                                                       "what": f"EIA: natural gas price delivered to power plants in {STATES[st]['name']}"}
                if d.date.max() < pd.Timestamp.now() - pd.DateOffset(months=15):
                    out["state_electric_power_monthly"]["note"] = (f"EIA has published no newer figure for {STATES[st]['name']} since "
                                                                   f"{d.date.max():%B %Y} (often withheld when few plants report); use Henry Hub instead.")
        except Exception:  # noqa: BLE001
            pass
    return out


# ------------------------------------------------------------------ territories
def territories(ids: list[str]) -> dict:
    cache = RAW / "territories"; cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for i in ids:
        f = cache / f"hifld_{i}.geojson"
        if not f.exists():
            f.write_bytes(get(HIFLD, {"where": f"ID='{i}'", "outFields": "ID,NAME", "outSR": 4326, "maxAllowableOffset": 0.002, "f": "geojson"}, timeout=300))
        feats = json.loads(f.read_text()).get("features", [])
        if feats:
            out[i] = shapely.union_all(shapely.make_valid(np.array([shapely.geometry.shape(x["geometry"]) for x in feats if x.get("geometry")], dtype=object)))
    return out


def shares(cgeom, terr: dict, key: dict, min_share=0.10) -> list:
    a = ea(cgeom).area
    tot = collections.defaultdict(float)
    for i, g in terr.items():
        if g.intersects(cgeom):
            tot[key[i]] += ea(shapely.intersection(cgeom, g)).area / a
    return sorted([z for z, v in tot.items() if v >= min_share], key=lambda z: -tot[z]) or ([max(tot, key=tot.get)] if tot else [])


def ny_county_zones() -> dict:
    """County -> NYISO zone letters, from the zone given for each project in NYISO's queue workbook (all sheets)."""
    x = pd.read_excel(REPO / "data/raw/queues/nyiso_queue.xlsx", sheet_name=None)
    c = collections.defaultdict(collections.Counter)
    for d in x.values():
        cols = {str(k).strip(): k for k in d.columns}
        zc = cols.get("NYISO Zone") or cols.get("Zone") or cols.get("Z")
        if "County" not in cols or not zc:
            continue
        for cty, st, z in zip(d[cols["County"]], d[cols["State"]] if "State" in cols else ["NY"] * len(d), d[zc]):
            z = str(z).strip().upper()
            if str(st).strip() == "NY" and len(z) == 1 and z in NY_NAME and isinstance(cty, str):
                for part in re.split(r"[/,&]| and ", cty):
                    k = re.sub(r"[^a-z]", "", part.lower().replace("county", "").replace("st.", "saint"))
                    if k:
                        c[k][z] += 1
    return {k: [z for i, (z, n) in enumerate(v.most_common()) if i == 0 or (n >= 2 and n >= 0.3 * sum(v.values()))] for k, v in c.items()}


# ------------------------------------------------------------------ per state
def county_table(st: str):
    app = json.loads((PROC / st / "app_data.json").read_text())["counties"]
    feats = json.loads((PROC / st / "counties.geojson").read_text())["features"]
    out = []
    for ft in feats:
        f = ft["properties"]["fips"]; a = app.get(f, {})
        g = shapely.geometry.shape(ft["geometry"])
        rp = g.representative_point()
        out.append({"fips": f, "name": a.get("name"), "grid": a.get("grid", ""), "grids": a.get("grids") or [], "geom": g, "lat": rp.y, "lon": rp.x})
    return out


def miles(a, b):
    return math.hypot((a[0] - b[0]) * 69, (a[1] - b[1]) * 69 * math.cos(math.radians(a[0])))


def build(st: str, P: dict) -> dict | None:
    cs = county_table(st)
    pts, cmap, cnote = {}, {}, {}
    pjm_terr = P["pjm_terr"]; caiso_terr = P["caiso_terr"]
    ny = P["ny"] if st == "ny" else {}
    for c in cs:
        grids = [c["grid"]] + [g for g in c["grids"] if g != c["grid"]]
        mine = []
        for g in grids:
            if g == "PJM":
                zs = shares(c["geom"], pjm_terr, PJM_IOU)
                if not zs:
                    pt = shapely.Point(c["lon"], c["lat"])
                    zs = ["EKPC"] if st == "ky" else [min(P["pjm_zone_geom"], key=lambda z: P["pjm_zone_geom"][z].distance(pt))]
                    cnote[c["fips"]] = ("No investor-owned utility covers this county: its co-ops and towns are priced in the zone their wires "
                                        f"connect to (taken as {zs[0]}).")
                mine += ["PJM:" + z for z in zs]
            elif g == "MISO":
                mine.append(min(MISO_HUB_AT, key=lambda h: miles((c["lat"], c["lon"]), MISO_HUB_AT[h])))
            elif g == "SPP":
                mine.append("SPPNORTH_HUB" if c["lat"] >= 37.0 else "SPPSOUTH_HUB")
            elif g == "NYISO" and st == "ny":
                k = re.sub(r"[^a-z]", "", c["name"].lower().replace("st.", "saint"))
                mine += ["NYISO:" + z for z in (ny.get(k) or [])] or ["NYISO:" + P["ny_fallback"](c)]
            elif g == "CAISO" and st in ("ca", "nv"):
                zs = shares(c["geom"], caiso_terr, CAISO_IOU)
                mine += zs or ["TH_NP15_GEN-APND" if c["lat"] >= 35.6 else "TH_SP15_GEN-APND"]
            elif g == "ISO-NE" and st in ("ct", "ma", "me", "nh", "ri", "vt"):
                mine.append("ICE:Nepool MH DA LMP Peak")
            elif g in WEST_BA and st in WEST_ICE and not mine:          # a western utility area: the nearest ICE hub, only if no market price applies
                mine.append(f"ICE:{WEST_ICE[st]} Peak")
        mine = list(dict.fromkeys(mine))
        if mine:
            cmap[c["fips"]] = mine
            main = c["grid"]
            if main and main not in ("PJM", "MISO", "SPP", "NYISO", "CAISO", "ISO-NE") and not (main in WEST_BA and st in WEST_ICE):
                cnote[c["fips"]] = (f"Most of this county is served by {P['ba_names'].get(main, main)} ({main}), a utility outside the organized "
                                    "markets with no public wholesale price; the price points shown cover only the parts of the county in an "
                                    "organized market. " + cnote.get(c["fips"], ""))
        elif c["grid"]:
            cnote[c["fips"]] = (f"{P['ba_names'].get(c['grid'], c['grid'])} ({c['grid']}) is a utility outside the organized markets: there is "
                                "no public wholesale price for this area. A large load pays the utility's tariff or a negotiated contract.")
    if not cmap and not cnote:
        return None
    used = {p for v in cmap.values() for p in v}
    for p in used:
        pts[p] = {"name": P["names"].get(p, p), "kind": P["kinds"][p], "by_year": P["series"][p]}
    # the state's market hubs, for context
    ctx = {}
    if any(p.startswith("PJM:") for p in used):
        ctx.update({h: {"name": "PJM " + h[4:].title(), "kind": "PJM hub, yearly average (market monitor)", "by_year": v} for h, v in P["pjm_hubs"].items()
                    if h in ("PJM:WESTERN HUB", "PJM:AEP-DAYTON HUB", "PJM:DOMINION HUB", "PJM:N ILLINOIS HUB", "PJM:EASTERN HUB", "PJM:NEW JERSEY HUB")})
        ctx["ICE:PJM WH Real Time Peak"] = {"name": NAMES["ICE:PJM WH Real Time Peak"], "kind": "ICE next-day on-peak index via EIA",
                                            "by_year": P["series"]["ICE:PJM WH Real Time Peak"]}
    if any(p in ("TH_NP15_GEN-APND", "TH_SP15_GEN-APND") or p.startswith("DLAP") for p in used):
        for h in ("TH_NP15_GEN-APND", "TH_SP15_GEN-APND", "TH_ZP26_GEN-APND"):
            ctx[h] = {"name": NAMES[h], "kind": "CAISO trading hub, hourly day-ahead", "by_year": P["series"][h]}
    through = max(((s.get("through") or "") for p in list(pts.values()) + list(ctx.values()) for s in p["by_year"].values()), default="")
    return {"format": "market_points", "points": pts, "context_points": ctx, "county_points": cmap, "county_notes": cnote,
            "gas": gas(st), "through": through, "sources": P["sources"], "notes": P["notes"]}


def main(states: list[str]) -> None:
    da_e = range(8, 24)   # HE 8-23 local: PJM/NYISO/MISO peak definition
    da_c = range(7, 23)   # HE 7-22: SPP, CAISO
    miso = merge_rt(hourly_stats(ISO / "miso_da.csv", da_e), hourly_stats(ISO / "miso_rt.csv", da_e))
    spp = merge_rt(hourly_stats(ISO / "spp_da.csv", da_c), {})
    nyiso = merge_rt(hourly_stats(ISO / "nyiso_da.csv", da_e), {})
    caiso = merge_rt(hourly_stats(ISO / "caiso_da.csv", da_c), {})
    zones, hubs = som()
    ic = ice()
    series = {**miso, **spp, **caiso, **{"NYISO:" + NY_ZONES[k]: v for k, v in nyiso.items() if k in NY_ZONES}, **zones, **ic}
    kinds = {**{k: "MISO trading hub, hourly day-ahead and real-time" for k in miso}, **{k: "SPP trading hub, hourly day-ahead" for k in spp},
             **{k: ("CAISO utility load area" if k.startswith("DLAP") else "CAISO trading hub") + ", hourly day-ahead" for k in caiso},
             **{"NYISO:" + NY_ZONES[k]: "NYISO zone, hourly day-ahead" for k in nyiso if k in NY_ZONES},
             **{k: "PJM zone, yearly average (market monitor)" for k in zones}, **{k: "ICE next-day on-peak index via EIA" for k in ic}}
    names = {**NAMES, **{"PJM:" + z: f"PJM {z} zone ({n})" for z, n in PJM_ZONE_NAME.items()},
             **{"NYISO:" + z: f"NYISO Zone {z} ({n})" for z, n in NY_NAME.items()}}
    pjm_terr = territories(list(PJM_IOU)); caiso_terr = territories(list(CAISO_IOU))
    by_zone = collections.defaultdict(list)
    for i, g in pjm_terr.items():
        by_zone[PJM_IOU[i]].append(g)
    pjm_zone_geom = {z: shapely.union_all(gs) for z, gs in by_zone.items()}
    ny = ny_county_zones()
    ba_names = {}
    for st in STATES:
        p = PROC / st / "app_data.json"
        if p.exists():
            ba_names.update(json.loads(p.read_text())["meta"].get("grid_names") or {})
    P = {"series": series, "kinds": kinds, "names": names, "pjm_terr": pjm_terr, "caiso_terr": caiso_terr, "pjm_zone_geom": pjm_zone_geom,
         "pjm_hubs": hubs, "ny": ny, "ba_names": ba_names,
         "ny_fallback": lambda c: "J" if c["lat"] < 40.9 and c["lon"] > -74.3 else ("K" if c["lon"] > -73.8 and c["lat"] < 41.2 else "F"),
         "sources": {"PJM": "Monitoring Analytics (PJM's market monitor), State of the Market 2024, 2025 and Q3 2026, Tables 3-34 and 3-35",
                     "MISO": "MISO market reports: day-ahead ex-post and real-time final LMPs, daily files", "SPP": "SPP marketplace: day-ahead LMP by settlement location",
                     "NYISO": "NYISO day-ahead zonal LBMP (mis.nyiso.com)", "CAISO": "CAISO OASIS day-ahead LMP (PRC_LMP)",
                     "ICE": "EIA wholesale electricity data: ICE next-day on-peak index", "HIFLD": "HIFLD electric retail service territories (county -> PJM zone, CAISO utility)"},
         "notes": ["Hub and zone prices are wholesale energy only: a large load also pays capacity, transmission, utility and tax charges on top.",
                   "On-peak = weekdays, hours ending 8-23 local time in the eastern markets, 7-22 in SPP and CAISO. Holidays are not removed.",
                   "MISO and SPP counties are matched to the nearest trading hub; a site's own node can differ, sometimes a lot, especially where wind is heavy.",
                   "ICE indexes are next-day on-peak trades only (no off-peak, no negative-hour share)."]}
    for st in states:
        if st in ("tx", "oh") or not (PROC / st / "app_data.json").exists():
            continue
        out = build(st, P)
        dest = PROC / st / "prices.json"
        if out is None:
            if dest.exists():
                dest.unlink()
            print(f"{st}: no price points"); continue
        dest.write_text(json.dumps(out, separators=(",", ":")))
        kinds_used = collections.Counter(out["points"][p]["kind"].split(",")[0] for p in out["points"])
        print(f"{st}: {len(out['county_points'])} counties priced, {len(out['county_notes'])} with a note; points {dict(kinds_used)}")


if __name__ == "__main__":
    main([s.lower() for s in sys.argv[1:]] or sorted(STATES))
