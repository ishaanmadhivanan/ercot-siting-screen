"""
build_prices.py  --  ERCOT wholesale power prices by hub and load zone, and gas prices

Inputs (data/raw/prices/, downloaded from ERCOT's public MIS and EIA):
  DAMLZHBSPP_<year>.zip   ERCOT "Historical DAM Load Zone and Hub Prices" (report 13060), hourly
  RTMLZHBSPP_<year>.zip   ERCOT "Historical RTM Load Zone and Hub Prices" (report 13061), 15-minute
  eia_*.xls               EIA natural gas prices (Henry Hub daily; Texas price to electric power, monthly)

For each hub and load zone and each year: average price, weekday on-peak
(hour ending 7-22, Monday-Friday) and off-peak averages, and the share of
hours (day-ahead) or 15-minute intervals (real-time) at or below $0.

ERCOT publishes resource-node prices only for the last month, and does not
publish where the nodes are, so prices here are by hub and load zone.

Each Texas county is given a price area (ERCOT hub) from the "CDR Reporting
Zone" ERCOT assigns to queue projects in that county (Coastal counts as South).

Output: data/processed/prices.json

    python scripts/prices/build_prices.py            # all years, cached per year
"""
from __future__ import annotations

import glob
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data/raw/prices"
CACHE = REPO / "data/processed/prices_cache"
CACHE.mkdir(parents=True, exist_ok=True)
OUT = REPO / "data/processed/prices.json"
ZONE_HUB = {"WEST": "HB_WEST", "FAR WEST": "HB_WEST", "PANHANDLE": "HB_PAN", "NORTH": "HB_NORTH",
            "SOUTH": "HB_SOUTH", "COASTAL": "HB_SOUTH", "HOUSTON": "HB_HOUSTON"}
HUB_ZONE = {"HB_WEST": "LZ_WEST", "HB_PAN": "LZ_WEST", "HB_NORTH": "LZ_NORTH", "HB_SOUTH": "LZ_SOUTH", "HB_HOUSTON": "LZ_HOUSTON"}


def read_year(path: Path) -> pd.DataFrame:
    """One year of hub/zone prices -> rows of (time, point, price, interval hours)."""
    cache = CACHE / (path.stem + ".pkl")
    if cache.exists() and cache.stat().st_mtime > path.stat().st_mtime:
        return pd.read_pickle(cache)
    z = zipfile.ZipFile(path)
    frames = pd.read_excel(io.BytesIO(z.read(z.namelist()[0])), sheet_name=None)
    d = pd.concat(frames.values(), ignore_index=True)
    d.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in d.columns]
    rt = "Delivery Interval" in d.columns
    he = d["Delivery Hour" if rt else "Hour Ending"].astype(str).str.slice(0, 2).astype(int)
    out = pd.DataFrame({
        "date": pd.to_datetime(d["Delivery Date"]), "he": he,
        "point": d["Settlement Point Name" if rt else "Settlement Point"].astype(str),
        "price": pd.to_numeric(d["Settlement Point Price"], errors="coerce")})
    out = out[out.point.str.match(r"^(HB|LZ)_")]
    out.to_pickle(cache)
    return out


def stats(d: pd.DataFrame) -> dict:
    wk = d.date.dt.dayofweek < 5
    on = wk & d.he.between(7, 22)
    r = lambda v: None if pd.isna(v) else round(float(v), 2)
    return {"avg": r(d.price.mean()), "on_peak": r(d.price[on].mean()), "off_peak": r(d.price[~on].mean()),
            "share_at_or_below_zero": r((d.price <= 0).mean()), "max": r(d.price.max()), "min": r(d.price.min()),
            "first_day": d.date.min().strftime("%Y-%m-%d"), "last_day": d.date.max().strftime("%Y-%m-%d")}


def county_price_area() -> dict:
    report = sorted(glob.glob(str(REPO / "data/raw/*GIS_Report*.xlsx")))[-1]
    rows = []
    for sheet, hdr in (("Project Details - Large Gen", 30), ("Project Details - Small Gen", 14)):
        df = pd.read_excel(report, sheet_name=sheet, header=hdr, usecols="A:K")
        df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
        rows.append(df[["County", "CDR Reporting Zone"]].dropna())
    q = pd.concat(rows)
    c = pd.read_csv(REPO / "data/seed/dim_county_tx.csv", dtype=str)
    key = dict(zip(c.match_key, c.county_fips))
    q["fips"] = (q.County.astype(str).str.split(r"[,/]").str[0].str.lower().str.replace(r"\s+county$", "", regex=True)
                 .str.replace(r"[^a-z0-9]", "", regex=True)).map(key)
    q["hub"] = q["CDR Reporting Zone"].astype(str).str.upper().str.strip().map(ZONE_HUB)
    q = q.dropna(subset=["fips", "hub"])
    return {f: g.hub.value_counts().index[0] for f, g in q.groupby("fips")}


def eia_gas() -> dict:
    out = {}
    for name, label in (("eia_henry_hub_daily.xls", "henry_hub_daily"), ("eia_tx_electric_power_monthly.xls", "texas_electric_power_monthly")):
        p = RAW / name
        if not p.exists():
            continue
        d = pd.read_excel(p, sheet_name="Data 1", header=2)
        d.columns = ["date", "price"]
        d = d.dropna()
        d["date"] = pd.to_datetime(d.date)
        last12 = d[d.date > d.date.max() - pd.DateOffset(years=1)]
        out[label] = {"last": round(float(d.price.iloc[-1]), 2), "last_date": d.date.iloc[-1].strftime("%Y-%m-%d"),
                      "avg_last_12_months": round(float(last12.price.mean()), 2), "unit": "$/MMBtu" if "daily" in label else "$/Mcf"}
    return out


def main() -> None:
    files = sorted(RAW.glob("*LZHBSPP_*.zip"))
    if len(sys.argv) > 1:                       # one file per call keeps each run short
        files = [f for f in files if sys.argv[1] in f.name]
    result = json.loads(OUT.read_text()) if OUT.exists() else {"dam": {}, "rtm": {}}
    for f in files:
        mkt = "dam" if f.name.startswith("DAM") else "rtm"
        year = re.search(r"_(\d{4})", f.name).group(1)
        d = read_year(f)
        result[mkt][year] = {p: stats(g) for p, g in d.groupby("point")}
        print(f.name, len(d), "rows")
    result["county_hub"] = county_price_area()
    result["hub_zone"] = HUB_ZONE
    result["gas"] = eia_gas()
    OUT.write_text(json.dumps(result, indent=1))
    for y, v in sorted(result["dam"].items()):
        print(y, {k: v[k]["avg"] for k in ("HB_WEST", "HB_NORTH", "HB_SOUTH", "HB_HOUSTON", "HB_PAN") if k in v})
    print(len(result["county_hub"]), "counties with a price area;", result["gas"])


if __name__ == "__main__":
    main()
