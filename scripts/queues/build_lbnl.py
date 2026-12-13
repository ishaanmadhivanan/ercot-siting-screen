"""
build_lbnl.py  --  Berkeley Lab (LBNL) queue and interconnection-cost files -> inputs for the state builds

    python scripts/queues/build_lbnl.py

Reads the files downloaded by hand from emp.lbl.gov into data/raw/queues/utility/ (Berkeley Lab refuses
automated downloads):
  * LBNL_Ix_Queue_Data_File_thru<year>.xlsx  ("Queued Up": every US queue request, compiled with Interconnection.fyi)
  * <region>_costs_<year>_clean_data.xlsx, nyiso_<year>_..._cleaned_publication_vfinal.xlsx, ba_costs_<year>_clean_data.xlsx
    (generator interconnection costs from the grid operators' and utilities' studies, in real $/kW)

Writes
  data/raw/queues/lbnl_active.csv                 active and suspended requests outside the live market queues:
                                                  non-ISO utilities (Southeast and West) and ISO-NE
  data/processed/states/<st>/ixcosts.json         interconnection cost statistics by county and transmission owner
                                                  (every state but Texas, whose ERCOT costs are not in the series)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "data/raw/queues/utility"
sys.path.insert(0, str(REPO / "scripts/states"))
from config import STATES  # noqa: E402

ABBR = {c["abbr"]: st for st, c in STATES.items()}
ABBR["OH"] = "oh"


def newest(pattern: str) -> Path | None:
    f = sorted(SRC.glob(pattern), key=lambda p: (re.findall(r"20\d\d", p.name) or ["0"])[-1])
    return f[-1] if f else None


def ckey(v) -> str:
    return re.sub(r"[^a-z]", "", str(v).lower().replace("county", "").replace("parish", "").replace("saint", "st"))


def county_table() -> dict:
    import pyogrio
    _, _, _, f = pyogrio.raw.read(f"/vsizip/{REPO / 'data/raw/web/cb_2023_us_county_500k.zip'}", columns=["GEOID", "NAME", "STUSPS"],
                                  read_geometry=False)
    return {(st, ckey(n)): g for g, n, st in zip(f[0], f[1], f[2])}


COUNTY: dict = {}


def key(v) -> str:
    return re.sub(r"\s+", "", str(v)).upper()


def status_group(s) -> str:
    s = str(s).lower()
    if "withdrawn" in s or "terminated" in s or "deactivated" in s:
        return "withdrawn"
    if any(w in s for w in ("operational", "in service", "in-service", "complete", "done", "commercial", "online")):
        return "completed"
    return "active"


def main() -> None:
    COUNTY.update(county_table())
    qf = newest("LBNL_Ix_Queue_Data_File_thru*.xlsx")
    if not qf:
        sys.exit(f"no Berkeley Lab queue file in {SRC}")
    thru = re.findall(r"thru(20\d\d)", qf.name)[0]
    q = pd.read_excel(qf, sheet_name="03. Complete Queue Data", header=1)
    q["k"] = q.q_id.map(key)

    # 1) queue requests the live feeds do not cover
    live = q[q.q_status.isin(["active", "suspended"]) & q.region.isin(["Southeast", "West", "ISO-NE"])].copy()
    live["fips"] = pd.to_numeric(live.fips_code, errors="coerce").map(lambda v: f"{int(v):05d}" if pd.notna(v) else "")
    out = pd.DataFrame({
        "grid": np.where(live.region.eq("ISO-NE"), "ISO-NE", live.entity.astype(str)),
        "utility": live.utility, "queue_id": live.q_id.astype(str), "name": live.project_name.fillna(""), "poi": live.poi_name.fillna(""),
        "state": live.state, "county": live.county.fillna(""), "fips": live.fips, "mw": pd.to_numeric(live.mw_1, errors="coerce").fillna(0),
        "type": live.type_clean.fillna(""), "status": live.q_status, "phase": live.IA_phase_clean.fillna(""),
        "cod": pd.to_datetime(live.prop_date, errors="coerce").dt.strftime("%Y-%m").fillna(""),
        "q_date": pd.to_datetime(live.q_date, errors="coerce").dt.strftime("%Y-%m-%d").fillna("")})
    out["as_of"] = f"{thru}-12-31"
    out.to_csv(REPO / "data/raw/queues/lbnl_active.csv", index=False)
    print(f"{qf.name}: {len(out)} active or suspended non-ISO and ISO-NE requests in {out.state.nunique()} states")

    # 2) interconnection costs
    rows = []
    specs = [("PJM", "pjm_costs_*_clean_data.xlsx", "Project #", "Transmission Owner"),
             ("MISO", "miso_costs_*_clean_data.xlsx", "Project #", "Transmission Owner"),
             ("SPP", "spp_costs_*_clean_data.xlsx", "Project #", "Transmission Owner"),
             ("NYISO", "nyiso_*_publication_vfinal.xlsx", "Queue ID", "Interconnecting Transmission Owner"),
             ("BA", "ba_costs_*_clean_data.xlsx", "Project # in Queued Up", "Balancing Authority")]
    sources = {}
    for region, pat, idcol, owner in specs:
        f = newest(pat)
        if not f:
            continue
        year = re.findall(r"20\d\d", f.name)[0]
        d = pd.read_excel(f, sheet_name="Project Cost Data" if region == "BA" else "data")
        cols = {c: c for c in d.columns}
        tot = next(c for c in d.columns if "Total" in str(c) and "kW" in str(c))
        net = next(c for c in d.columns if "Network" in str(c) and "kW" in str(c))
        poi = next(c for c in d.columns if "POI" in str(c) and "kW" in str(c) and "Latitude" not in str(c))
        dollars = re.findall(r"\$?(20\d\d)", str(tot))
        sources[region] = {"file": f.name, "study_years_through": year, "dollars": dollars[0] if dollars else year}
        d["k"] = d[idcol].map(key)
        if region == "BA":       # queue IDs repeat across utilities: locate by the file's own county and state instead
            loc = pd.DataFrame(columns=["fips_code", "state"])
        else:
            loc = q[q.region.eq(region)].drop_duplicates("k").set_index("k")
        for r in d.to_dict("records"):
            lq = loc.loc[r["k"]] if r["k"] in loc.index else None
            fips = None
            if lq is not None and pd.notna(lq.get("fips_code")):
                fips = f"{int(lq['fips_code']):05d}"
            st = str(r.get("State") or (lq["state"] if lq is not None else "")).strip()
            if region == "BA" and pd.notna(r.get("County")):
                fips = COUNTY.get((st, ckey(r["County"])))
            lat, lon = r.get("Latitude of POI"), r.get("Longitude of POI")
            sy = pd.to_numeric(r.get("Study Year"), errors="coerce")
            if pd.isna(sy):
                sy = pd.to_datetime(r.get("Study Date"), errors="coerce").year
            rows.append({"region": region if region != "BA" else str(r.get("BA")), "state": st, "fips": fips,
                         "owner": str(r.get(owner) or "").strip(), "total": pd.to_numeric(r.get(tot), errors="coerce"),
                         "network": pd.to_numeric(r.get(net), errors="coerce"), "poi": pd.to_numeric(r.get(poi), errors="coerce"),
                         "mw": pd.to_numeric(r.get("Nameplate MW"), errors="coerce"), "fuel": str(r.get("Fuel") or r.get("Resource Type") or ""),
                         "status": status_group(r.get("Request Status")), "year": sy,
                         "lat": pd.to_numeric(lat, errors="coerce"), "lon": pd.to_numeric(lon, errors="coerce"),
                         "voltage": pd.to_numeric(r.get("Transmission Voltage"), errors="coerce")})
    c = pd.DataFrame(rows)
    c = c[c.total.notna()]
    print(f"cost records with a total $/kW: {len(c)}; with a county: {c.fips.notna().sum()}; with a point: {c.lat.notna().sum()}")

    def stats(g: pd.DataFrame) -> dict:
        done = g[g.status.eq("completed")]
        yrs = g.year.dropna()
        return {"n": int(len(g)), "median_total": round(float(g.total.median()), 0), "median_network": round(float(g.network.median()), 0),
                "median_poi": round(float(g.poi.median()), 0),
                "n_completed": int(len(done)), "median_total_completed": round(float(done.total.median()), 0) if len(done) else None,
                "study_years": f"{int(yrs.min())}-{int(yrs.max())}" if len(yrs) else ""}
    rel = c.copy()
    for st in sorted(ABBR):
        code = ABBR[st]
        if code == "tx":
            continue
        s = rel[rel.state.eq(st)]
        if not len(s):
            continue
        res = {"sources": {k: v for k, v in sources.items() if k in set(s.region) or (k == "BA" and s.region.isin(["PAC", "DEP", "DEC", "DEF", "BPA"]).any())},
               "by_region": {r: stats(g) for r, g in s.groupby("region")},
               "by_owner": {o: stats(g) for o, g in s.groupby("owner") if o and len(g) >= 3},
               "by_county": {f: stats(g) for f, g in s[s.fips.notna()].groupby("fips")},
               "points": [[round(r.lon, 4), round(r.lat, 4), int(round(r.total)), int(round(r.network)) if pd.notna(r.network) else None,
                           float(r.mw) if pd.notna(r.mw) else None, r.fuel, r.status, int(r.year) if pd.notna(r.year) else None, r.region]
                          for r in s[s.lat.notna()].itertuples()]}
        d = REPO / "data/processed/states" / code
        d.mkdir(parents=True, exist_ok=True)
        (d / "ixcosts.json").write_text(json.dumps(res, separators=(",", ":")))
        print(f"  {code}: {len(s)} cost records, {len(res['by_county'])} counties, {len(res['points'])} points")


if __name__ == "__main__":
    main()
