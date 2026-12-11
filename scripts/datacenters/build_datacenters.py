"""
build_datacenters.py  --  data-center layers: announced campuses, network hubs, policy status

Inputs
  data/seed/tx_data_center_campuses.csv   announced and under-construction campuses, compiled by hand
                                          from company releases and news, one source URL each
  data/seed/tx_data_center_policy.json    dated Texas policy events on data centers, and ERCOT's
                                          large-load totals (ERCOT publishes totals only, not sites)
  data/raw/datacenters/peeringdb_fac_tx.json   PeeringDB interconnection facilities in Texas
  data/raw/datacenters/peeringdb_ix_us.json    PeeringDB internet exchanges (Texas ones kept)
      curl "https://www.peeringdb.com/api/fac?state=TX&country=US"
      curl "https://www.peeringdb.com/api/ix?country=US"

There is no free map of long-haul fiber. Carrier-neutral interconnection
facilities (where networks meet) are used as a stand-in for "close to
fiber backbone": they sit on the major routes.

A campus is placed at its published site where one is known, else at the
named town (Census places), else at the county's center; `location` says which.

Output: data/processed/datacenters.json

    python scripts/datacenters/build_datacenters.py
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import numpy as np
import pyogrio
import shapely

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data/raw"
TX_IX_CITIES = {"dallas", "houston", "austin", "san antonio", "el paso", "mcallen", "fort worth", "laredo"}


def main() -> None:
    c = list(csv.DictReader(open(REPO / "data/seed/dim_county_tx.csv")))
    key = {r["match_key"]: r["county_fips"] for r in c}
    _, _, cg, cf = pyogrio.raw.read(f"/vsizip/{RAW / 'web/cb_2023_us_county_500k.zip'}", columns=["GEOID"])
    keep = np.array([str(x).startswith("48") for x in cf[0]])
    centers = {f: shapely.point_on_surface(g) for f, g in zip(cf[0][keep], shapely.from_wkb(cg[keep]))}
    _, _, pg, pf = pyogrio.raw.read(f"/vsizip/{RAW / 'web/cb_2023_48_place_500k.zip'}", columns=["NAME"])
    towns = {re.sub(r"^(town|city|village) of ", "", str(n).lower()): shapely.point_on_surface(g) for n, g in zip(pf[0], shapely.from_wkb(pg))}

    campuses = []
    for r in csv.DictReader(open(REPO / "data/seed/tx_data_center_campuses.csv", encoding="utf-8")):
        fips = key.get(re.sub(r"[^a-z0-9]", "", r["county"].lower()))
        if r["lat"]:
            lat, lon, how = float(r["lat"]), float(r["lon"]), "published site"
        elif r["town"] and r["town"].lower() in towns:
            p = towns[r["town"].lower()]; lat, lon, how = p.y, p.x, f"town of {r['town']} (site not published)"
        else:
            p = centers[fips]; lat, lon, how = p.y, p.x, "county center (site not published)"
        campuses.append({**{k: v for k, v in r.items() if k not in ("lat", "lon")}, "fips": fips,
                         "mw": float(r["mw"]) if r["mw"] else None, "lat": round(lat, 5), "lon": round(lon, 5), "location": how})

    fac = json.loads((RAW / "datacenters/peeringdb_fac_tx.json").read_text())["data"]
    facilities = [{"name": f["name"], "operator": f.get("org_name"), "city": f.get("city"), "lat": round(f["latitude"], 5),
                   "lon": round(f["longitude"], 5), "networks": f.get("net_count"), "exchanges": f.get("ix_count")}
                  for f in fac if f.get("latitude") and f.get("status") == "ok"]
    ix = json.loads((RAW / "datacenters/peeringdb_ix_us.json").read_text())["data"]
    exchanges = [{"name": i["name"], "city": i["city"], "networks": i.get("net_count")} for i in ix
                 if (i.get("city") or "").lower() in TX_IX_CITIES and i.get("status") == "ok"]
    pol = json.loads((REPO / "data/seed/tx_data_center_policy.json").read_text())
    out = {"campuses": campuses, "facilities": facilities, "exchanges": exchanges, **pol,
           "sources": {"campuses": "Compiled from company announcements and news; one source per campus. Not complete: trackers list about 200 Texas projects.",
                       "facilities": "PeeringDB interconnection facilities (peeringdb.com), Texas", "as_of": "2026-12-11"}}
    (REPO / "data/processed/datacenters.json").write_text(json.dumps(out, indent=1))
    print(len(campuses), "campuses;", len(facilities), "facilities;", len(exchanges), "exchanges")
    for x in campuses:
        print(f"  {x['id']:18} {x['county']:12} {x['fips']} {x['mw']} {x['location']}")


if __name__ == "__main__":
    main()
