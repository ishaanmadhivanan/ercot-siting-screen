"""
build_water.py  --  water facts for siting: aquifers, groundwater districts, and the State Water Plan

Inputs (data/raw/water/, from the Texas Water Development Board):
  major_aquifers.zip, minor_aquifers.zip   aquifer extents (TWDB GIS data)
  GCD_Shapefiles.zip                       groundwater conservation districts (Nov 2019 boundaries)
  RWPA_Shapefile.zip                       regional water planning areas
  2027StateWaterPlanDataSummaryWorkbook_v1.xlsx   2027 State Water Plan (2026 regional plans)

Outputs (data/processed/):
  water.json          per county: planning region, projected demand and shortfall ("need")
                      in 2030 and 2050, total and for manufacturing, steam-electric power
                      and mining; lists of aquifers and districts; a 0.02-degree grid
                      (about 2 km) with the aquifers and district at each cell, for points
  parcel_water.csv    per parcel (at its center point): major aquifer, minor aquifer, district

A "need" is the State Water Plan's projected shortfall: demand that existing
supplies cannot meet in a drought of record, before new water projects.
Groundwater districts set pumping rules and permits; outside a district,
Texas follows the rule of capture.

    python scripts/water/build_water.py
"""
from __future__ import annotations

import base64
import glob
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio
import shapely

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data/raw/water"
PROC = REPO / "data/processed"
GRID = 0.02
BBOX = (-106.7, 25.8, -93.5, 36.55)


def layer(name: str, keep=None):
    df = pyogrio.read_dataframe(f"/vsizip/{RAW / name}").to_crs(4326)
    if keep is not None:
        df = df[keep(df)]
    df["geometry"] = shapely.make_valid(df.geometry.values)
    return df.reset_index(drop=True)


def first_hit(points, polys, codes):
    """Code of the first polygon containing each point (0 = none)."""
    tree = shapely.STRtree(points)                  # tree over the points, prepared polygons as queries: fast
    shapely.prepare(polys)
    jp, ip = tree.query(polys, predicate="contains")
    out = np.zeros(len(points), dtype=np.int32)
    order = np.argsort(ip, kind="stable")
    seen = np.zeros(len(points), dtype=bool)
    for i, j in zip(ip[order], jp[order]):
        if not seen[i]:
            out[i] = codes[j]; seen[i] = True
    return out


def main() -> None:
    maj = layer("major_aquifers.zip", lambda d: d.AQUIFER != 0)
    mnr = layer("minor_aquifers.zip")
    gcd = layer("GCD_Shapefiles.zip")
    rwp = layer("RWPA_Shapefile.zip")
    maj_names = sorted(maj.AQ_NAME.str.replace("_", " ").str.title().unique())
    mnr_names = sorted(mnr.AQU_NAME.str.replace("_", " ").str.title().unique())
    gcd = gcd.sort_values("DISTNAME").reset_index(drop=True)
    gcd_list = [{"name": r.DISTNAME, "short": r.SHORTNAM, "established": str(r.EST_DATE)[:10]} for r in gcd.itertuples()]
    maj_code = maj.AQ_NAME.str.replace("_", " ").str.title().map({n: i + 1 for i, n in enumerate(maj_names)}).values
    mnr_code = mnr.AQU_NAME.str.replace("_", " ").str.title().map({n: i + 1 for i, n in enumerate(mnr_names)}).values
    gcd_code = np.arange(1, len(gcd) + 1)

    # ---- grid for bare points
    xs = np.arange(BBOX[0] + GRID / 2, BBOX[2], GRID); ys = np.arange(BBOX[1] + GRID / 2, BBOX[3], GRID)
    gx, gy = np.meshgrid(xs, ys)
    pts = shapely.points(gx.ravel(), gy.ravel())
    grid = {"origin": [BBOX[0], BBOX[1]], "cell_deg": GRID, "cols": len(xs), "rows": len(ys)}
    for key, polys, codes, dt in (("major", maj.geometry.values, maj_code, np.uint8), ("minor", mnr.geometry.values, mnr_code, np.uint8),
                                  ("gcd", gcd.geometry.values, gcd_code, np.uint16)):
        grid[key] = base64.b64encode(first_hit(pts, polys, codes).astype(dt).tobytes()).decode()

    # ---- parcels (center points)
    rows = []
    for f in sorted(glob.glob(str(PROC / "web/parcels/*.geojsonl"))):
        for ln in open(f):
            if ln.strip():
                p = json.loads(ln)["properties"]
                rows.append((p["id"], p["lon"], p["lat"]))
    ids = [r[0] for r in rows]
    pp = shapely.points([r[1] for r in rows], [r[2] for r in rows])
    pw = pd.DataFrame({"id": ids, "major": first_hit(pp, maj.geometry.values, maj_code),
                       "minor": first_hit(pp, mnr.geometry.values, mnr_code), "gcd": first_hit(pp, gcd.geometry.values, gcd_code)})
    pw.to_csv(PROC / "parcel_water.csv", index=False, lineterminator="\n")

    # ---- counties: State Water Plan
    wb = next(RAW.glob("2027StateWaterPlanDataSummaryWorkbook*.xlsx"))
    n = pd.read_excel(wb, sheet_name="WUGSurplus&Need", header=3)
    n.columns = [" ".join(str(c).split()) for c in n.columns]
    c = pd.read_csv(REPO / "data/seed/dim_county_tx.csv", dtype=str)
    key = dict(zip(c.match_key, c.county_fips))
    n["fips"] = n["WUG Split County"].astype(str).str.lower().str.replace(r"[^a-z0-9]", "", regex=True).map(key)
    counties = {}
    for f, g in n.dropna(subset=["fips"]).groupby("fips"):
        rec = {"planning_regions": sorted(set(g["WUG Split Region"].astype(str)))}
        for yr in (2030, 2050):
            dem, need = f"Projected Water Demand {yr}", f"Water Supply Need Only (surplus shown as zero) {yr}"
            rec[f"demand_{yr}_af"] = int(round(g[dem].sum()))
            rec[f"need_{yr}_af"] = int(round(g[need].abs().sum()))
            for t, k in (("Manufacturing", "manufacturing"), ("Steam Electric Power", "steam_electric"), ("Mining", "mining"), ("Municipal", "municipal")):
                s = g[g["WUG Type"] == t]
                rec[f"{k}_demand_{yr}_af"] = int(round(s[dem].sum()))
                rec[f"{k}_need_{yr}_af"] = int(round(s[need].abs().sum()))
            rec[f"need_share_{yr}"] = round(rec[f"need_{yr}_af"] / rec[f"demand_{yr}_af"], 3) if rec[f"demand_{yr}_af"] else None
        counties[f] = rec
    # aquifers and districts present in each county (from the grid cells inside the county)
    _, _, cg, cf = pyogrio.raw.read(f"/vsizip/{REPO / 'data/raw/web/cb_2023_us_county_500k.zip'}", columns=["GEOID"])
    keep = np.array([str(x).startswith("48") for x in cf[0]])
    cpoly, cids = shapely.from_wkb(cg[keep]), cf[0][keep]
    cell_county = first_hit(pts, cpoly, np.arange(1, len(cids) + 1))
    for key_, names in (("major", maj_names), ("minor", mnr_names), ("gcd", [g["name"] for g in gcd_list])):
        arr = np.frombuffer(base64.b64decode(grid[key_]), dtype=np.uint16 if key_ == "gcd" else np.uint8).astype(int)
        for ci, fips in enumerate(cids, start=1):
            vals, cnt = np.unique(arr[(cell_county == ci) & (arr > 0)], return_counts=True)
            share = {names[v - 1]: round(k / max((cell_county == ci).sum(), 1), 2) for v, k in zip(vals, cnt)}
            counties.setdefault(fips, {})[{"major": "major_aquifers", "minor": "minor_aquifers", "gcd": "groundwater_districts"}[key_]] = \
                dict(sorted(share.items(), key=lambda kv: -kv[1]))
    out = {"sources": {"aquifers": "TWDB major and minor aquifers (GIS data)", "districts": "TWDB groundwater conservation districts, Nov 2019 boundaries",
                       "plan": "2027 Texas State Water Plan data summary, version 1 (2026 regional water plans)"},
           "major_names": maj_names, "minor_names": mnr_names, "gcd_list": gcd_list,
           "regions": {r.LETTER: r.REG_NAME for r in rwp.itertuples()}, "grid": grid, "counties": counties}
    (PROC / "water.json").write_text(json.dumps(out))
    print(len(maj_names), "major,", len(mnr_names), "minor,", len(gcd_list), "districts;", len(pw), "parcels;",
          (pw.major > 0).mean().round(3), "of parcels over a major aquifer,", (pw.gcd > 0).mean().round(3), "in a district")
    for f in ("48389", "48141", "48453", "48375"):
        r = counties.get(f, {})
        print(f, r.get("planning_regions"), r.get("need_2050_af"), r.get("need_share_2050"), list(r.get("major_aquifers", {}))[:3], list(r.get("groundwater_districts", {}))[:2])


if __name__ == "__main__":
    main()
