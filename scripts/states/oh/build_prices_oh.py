"""
build_prices_oh.py  --  Ohio wholesale power and gas prices (PJM)

PJM's hourly zone prices (Data Miner) need an API key, so this uses the
Independent Market Monitor's published annual tables instead:

  data/raw/prices/pjm/2024-som-pjm-sec3.pdf     State of the Market 2024, Section 3
  data/raw/prices/pjm/2025-som-pjm-sec3.pdf     State of the Market 2025, Section 3
  data/raw/prices/pjm/2026q3-som-pjm-sec3.pdf   Quarterly report, January to September 2026
      https://www.monitoringanalytics.com/reports/PJM_State_of_the_Market/
  Table 3-34: day-ahead and real-time average price (PLMP, the price PJM settles on) by zone
  Table 3-35: the same for PJM trading hubs

  data/raw/prices/eia_ice/ice_electric-*.xlsx   EIA's daily ICE next-day on-peak index, PJM Western Hub
  data/raw/prices/eia_henry_hub_daily.xls, eia_oh_electric_power_monthly.xls   EIA gas prices
  data/raw/oh/territories/iou_<id>.geojson      investor-owned utility service territories (HIFLD), -> PJM zone
      https://services3.arcgis.com/OYP7N6mAJJCyH6hd/arcgis/rest/services/Electric_Retail_Service_Territories_HIFLD/FeatureServer/0
      query where=ID='<id>', outSR=4326, maxAllowableOffset=0.002, f=geojson

Output: data/processed/states/oh/prices.json

    python scripts/states/oh/build_prices_oh.py      (needs pdftotext)
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[3]
RAW = REPO / "data/raw"
OUT = REPO / "data/processed/states/oh/prices.json"
OH_ZONES = ["AEP", "ATSI", "DAY", "DUKE"]          # DUKE is PJM's DEOK zone (Duke Energy Ohio/Kentucky)
OH_HUBS = ["AEP-DAYTON HUB", "OHIO HUB", "AEP GEN HUB", "ATSI GEN HUB", "WESTERN HUB", "CHICAGO HUB"]
# HIFLD territory IDs (EIA utility numbers) -> PJM zone
IOU_ZONE = {"14006": "AEP", "13998": "ATSI", "3755": "ATSI", "18997": "ATSI", "4922": "DAY", "3542": "DUKE"}
ZONE_NAME = {"AEP": "AEP (AEP Ohio, Ohio Power)", "ATSI": "ATSI (FirstEnergy: Ohio Edison, Cleveland Electric, Toledo Edison)",
             "DAY": "DAY (AES Ohio, formerly Dayton Power & Light)", "DUKE": "DEOK (Duke Energy Ohio)"}
SOM = {"2024": "2024-som-pjm-sec3.pdf", "2025": "2025-som-pjm-sec3.pdf", "2026 (Jan-Sep)": "2026q3-som-pjm-sec3.pdf"}
NUM = r"\(?\$?([\d,]+\.\d\d)\)?"


def table(text: str, caption: str, names: list[str]) -> dict:
    """Rows of Table 3-34 / 3-35 after the caption: name, DA DLMP, DA PLMP, diff, pct, RT DLMP, RT PLMP, ..."""
    i = re.search(r"\s+".join(map(re.escape, caption.split())), text).start()
    block = text[i:i + 12000]
    out = {}
    for n in names:
        m = re.search(r"(?<![A-Z-])" + re.escape(n) + r"\s+" + r"\s+".join([NUM] * 3) + r"\s+\(?[\d.]+%\)?\s+" + NUM + r"\s+" + NUM, block)
        if m:
            g = [float(x.replace(",", "")) for x in m.groups()]
            out[n] = {"day_ahead": g[1], "real_time": g[4]}
    return out


def som() -> tuple[dict, dict]:
    zones, hubs = {}, {}
    for label, f in SOM.items():
        txt = subprocess.run(["pdftotext", "-layout", str(RAW / "prices/pjm" / f), "-"], capture_output=True, text=True).stdout
        zones[label] = table(txt, "zonal average DLMP and PLMP (Dollars", OH_ZONES + ["OVEC", "DOM", "COMED"])
        hubs[label] = table(txt, "average DLMP and PLMP for PJM hubs", OH_HUBS)
        assert set(OH_ZONES) <= set(zones[label]), (label, zones[label].keys())
    return zones, hubs


def ice() -> dict:
    out = {}
    for f in sorted((RAW / "prices/eia_ice").glob("ice_electric-*.xlsx")):
        d = pd.read_excel(f)
        d = d[d["Price hub"].str.contains("PJM WH")]
        y = str(pd.to_datetime(d["Delivery start date"]).dt.year.mode()[0])
        out[y] = {"avg": round(float(d["Wtd avg price $/MWh"].mean()), 2), "days": int(len(d)),
                  "last_day": pd.to_datetime(d["Delivery start date"]).max().strftime("%Y-%m-%d")}
    return out


def gas() -> dict:
    out = {}
    for name, label, unit in (("eia_henry_hub_daily.xls", "henry_hub_daily", "$/MMBtu"), ("eia_oh_electric_power_monthly.xls", "ohio_electric_power_monthly", "$/Mcf")):
        d = pd.read_excel(RAW / "prices" / name, sheet_name="Data 1", header=2)
        d.columns = ["date", "price"]
        d = d.dropna()
        d["date"] = pd.to_datetime(d.date)
        last12 = d[d.date > d.date.max() - pd.DateOffset(years=1)]
        out[label] = {"last": round(float(d.price.iloc[-1]), 2), "last_date": d.date.iloc[-1].strftime("%Y-%m-%d"),
                      "avg_last_12_months": round(float(last12.price.mean()), 2), "unit": unit}
    return out


def county_zone() -> dict:
    """PJM zone(s) for each county: which investor-owned utility territories cover at least 10% of it
    (HIFLD retail service territories; co-ops and towns are priced in the zone their wires connect to).
    EIA-861's county list is not used: it names Duke Energy Ohio in 23 counties, but Duke serves about 8."""
    from pyproj import Transformer
    import numpy as np, pyogrio, shapely
    from shapely.geometry import shape
    t = Transformer.from_crs(4326, 5070, always_xy=True)
    ea = lambda g: shapely.transform(g, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))
    terr = {}
    for f in sorted((RAW / "oh/territories").glob("iou_*.geojson")):
        z = IOU_ZONE[f.stem[4:]]
        g = shapely.make_valid(shapely.union_all([shape(x["geometry"]) for x in json.loads(f.read_text())["features"]]))
        terr[z] = shapely.union_all([terr[z], g]) if z in terr else g
    _, _, cg, cf = pyogrio.raw.read(f"/vsizip/{RAW / 'web/cb_2023_us_county_500k.zip'}", columns=["GEOID"])
    out = {}
    for fp, g in zip(cf[0], shapely.from_wkb(cg)):
        if not str(fp).startswith("39"):
            continue
        a = ea(g).area
        share = {z: ea(shapely.intersection(g, tg)).area / a for z, tg in terr.items()}
        out[str(fp)] = sorted(z for z, v in share.items() if v >= 0.10) or [max(share, key=share.get)]
    return out


def main() -> None:
    zones, hubs = som()
    cz = county_zone()
    out = {"format": "pjm_zone_annual", "zones": zones, "hubs": hubs, "zone_name": ZONE_NAME, "county_zones": cz,
           "ice_pjm_western_hub_on_peak": ice(), "gas": gas(),
           "source": "Monitoring Analytics (PJM's Independent Market Monitor), State of the Market reports, Tables 3-34 and 3-35: simple average of the price PJM settles on (PLMP)."}
    OUT.write_text(json.dumps(out, indent=1))
    for y, z in zones.items():
        print(y, {k: z[k] for k in OH_ZONES}, {k: v["day_ahead"] for k, v in hubs[y].items()})
    print(len(cz), "counties with a zone;", sum(len(v) > 1 for v in cz.values()), "split")
    print(out["ice_pjm_western_hub_on_peak"], out["gas"])


if __name__ == "__main__":
    main()
