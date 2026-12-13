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

Output: data/processed/datacenters.json (Texas) or data/processed/states/<st>/datacenters.json

    python scripts/datacenters/build_datacenters.py        # Texas
    python scripts/datacenters/build_datacenters.py oh     # Ohio (data/seed/oh_*, peeringdb_fac_oh.json)
    python scripts/datacenters/build_datacenters.py va     # also ga, az, pa, il, in, nc, sc, tn, nv, ne, ia, wi, mn, ok, la, ms, al, ky, mo, mi, ny, co, ut, or, wa (data/seed/<st>_*, peeringdb_fac_<st>.json)
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import numpy as np
import pyogrio
import shapely

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data/raw"
ST = sys.argv[1].lower() if len(sys.argv) > 1 else "tx"
CFG = {
    "tx": {"fips": "48", "name": "Texas", "ix_cities": {"dallas", "houston", "austin", "san antonio", "el paso", "mcallen", "fort worth", "laredo"},
           "out": REPO / "data/processed/datacenters.json", "places": "cb_2023_48_place_500k.zip",
           "note": "Compiled from company announcements and news; one source per campus. Not complete: trackers list about 200 Texas projects."},
    "oh": {"fips": "39", "name": "Ohio", "ix_cities": {"columbus", "cleveland", "cincinnati", "dayton"},
           "out": REPO / "data/processed/states/oh/datacenters.json", "places": "oh/web/cb_2023_39_place_500k.zip",
           "note": "Compiled from company announcements, news and tracker records; one source per campus. Not complete: trackers list 70 to 180 Ohio sites, many of them small."},
}.get(ST) or None
_IX = {"va": {"ashburn", "reston", "richmond", "herndon", "vienna", "sterling", "manassas"}, "ga": {"atlanta"},
       "az": {"phoenix", "tempe", "mesa", "chandler", "tucson"}, "pa": {"philadelphia", "pittsburgh"}, "il": {"chicago"},
       "in": {"indianapolis"}, "nc": {"charlotte", "raleigh", "durham"}, "sc": {"columbia", "charleston", "greenville"},
       "tn": {"nashville", "memphis", "chattanooga", "knoxville"}, "nv": {"las vegas", "reno"}, "ne": {"omaha", "lincoln"},
       "ia": {"des moines", "cedar rapids"}, "wi": {"milwaukee", "madison"}, "mn": {"minneapolis", "minneapolis, mn", "st. paul", "saint paul"},
       "ok": {"oklahoma city", "tulsa"}, "la": {"new orleans", "baton rouge"}, "ms": {"jackson"}, "al": {"birmingham", "huntsville"},
       "ky": {"louisville", "lexington"}, "mo": {"kansas city", "st. louis", "saint louis"}, "mi": {"detroit", "southfield", "grand rapids"},
       "ny": {"new york", "buffalo", "albany", "syracuse", "rochester"}, "co": {"denver"}, "ut": {"salt lake city"},
       "or": {"portland", "hillsboro"}, "wa": {"seattle", "quincy", "moses lake"}}
if CFG is None:                       # states added later: names and paths from scripts/states/config.py
    sys.path.insert(0, str(REPO / "scripts/states"))
    from config import STATES  # noqa: E402
    _c = STATES[ST]
    CFG = {"fips": _c["fips"], "name": _c["name"], "ix_cities": _IX.get(ST, set()),
           "out": REPO / f"data/processed/states/{ST}/datacenters.json", "places": f"{ST}/web/cb_2023_{_c['fips']}_place_500k.zip",
           "note": "Compiled from trackers, company announcements and news; one source per campus. Large campuses only, not complete; "
                   "MW figures are often tracker estimates and differ between trackers (noted where they do)."}


def main() -> None:
    _, _, cg, cf = pyogrio.raw.read(f"/vsizip/{RAW / 'web/cb_2023_us_county_500k.zip'}", columns=["GEOID", "NAME"])
    keep = np.array([str(x).startswith(CFG["fips"]) for x in cf[0]])
    key = {re.sub(r"[^a-z0-9]", "", str(n).lower()): str(f) for f, n in zip(cf[0][keep], cf[1][keep])}
    centers = {f: shapely.point_on_surface(g) for f, g in zip(cf[0][keep], shapely.from_wkb(cg[keep]))}
    places = RAW / "web" / CFG["places"] if ST == "tx" else RAW / CFG["places"]
    _, _, pg, pf = pyogrio.raw.read(f"/vsizip/{places}", columns=["NAME"])
    towns = {re.sub(r"^(town|city|village) of ", "", str(n).lower()): shapely.point_on_surface(g) for n, g in zip(pf[0], shapely.from_wkb(pg))}

    campuses = []
    for r in csv.DictReader(open(REPO / f"data/seed/{ST}_data_center_campuses.csv", encoding="utf-8")):
        fips = key.get(re.sub(r"[^a-z0-9]", "", r["county"].lower()))
        if not fips:
            raise SystemExit(f"{r['id']}: county {r['county']!r} not found in {CFG['name']}")
        if r["lat"]:
            lat, lon, how = float(r["lat"]), float(r["lon"]), "reported site"
        elif r["town"] and r["town"].lower() in towns:
            p = towns[r["town"].lower()]; lat, lon, how = p.y, p.x, f"town of {r['town']} (site not published)"
        else:
            p = centers[fips]; lat, lon, how = p.y, p.x, "county center (site not published)"
        campuses.append({**{k: v for k, v in r.items() if k not in ("lat", "lon")}, "fips": fips,
                         "mw": float(r["mw"]) if r["mw"] else None, "lat": round(lat, 5), "lon": round(lon, 5), "location": how})

    fac = json.loads((RAW / f"datacenters/peeringdb_fac_{ST}.json").read_text())["data"]
    facilities = [{"name": f["name"], "operator": f.get("org_name"), "city": f.get("city"), "lat": round(f["latitude"], 5),
                   "lon": round(f["longitude"], 5), "networks": f.get("net_count"), "exchanges": f.get("ix_count")}
                  for f in fac if f.get("latitude") and f.get("status") == "ok"]
    ix = json.loads((RAW / "datacenters/peeringdb_ix_us.json").read_text())["data"]
    exchanges = [{"name": i["name"], "city": i["city"], "networks": i.get("net_count")} for i in ix
                 if (i.get("city") or "").lower() in CFG["ix_cities"] and (i.get("region_continent") or "North America") == "North America"
                 and (i.get("state") in (None, "", ST.upper())) and i.get("status") == "ok"]
    pol = json.loads((REPO / f"data/seed/{ST}_data_center_policy.json").read_text())
    out = {"campuses": campuses, "facilities": facilities, "exchanges": exchanges, **pol,
           "sources": {"campuses": CFG["note"],
                       "facilities": f"PeeringDB interconnection facilities (peeringdb.com), {CFG['name']}", "as_of": "2026-12-12"}}
    CFG["out"].write_text(json.dumps(out, indent=1))
    print(len(campuses), "campuses;", len(facilities), "facilities;", len(exchanges), "exchanges")
    for x in campuses:
        print(f"  {x['id']:18} {x['county']:12} {x['fips']} {x['mw']} {x['location']}")


if __name__ == "__main__":
    main()
