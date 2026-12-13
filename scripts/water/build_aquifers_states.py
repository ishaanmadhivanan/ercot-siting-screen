"""
build_aquifers_states.py  --  principal aquifers for every state outside Texas

USGS "Principal Aquifers of the 48 Conterminous United States, Hawaii, Puerto Rico and the U.S. Virgin
Islands" (National Atlas, 1:2,500,000, published 2003; water.usgs.gov/GIS/dsdl/aquifers_us.zip) is the most
recent free national aquifer map. It shows which regional aquifer lies under a place, not well yields,
depth to water or permits. Alaska is not covered.

Writes data/processed/states/<st>/aquifers.json:
    aquifers: [[name, rock type], ...]
    polys:    [[aquifer index, [[[lon, lat], ...] ring, ...] polygon], ...]   simplified to about 500 m
    county:   {fips: [[aquifer index, share of county area %], ...]}   (5%+ of the county)

    python scripts/water/build_aquifers_states.py [st ...]
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

import numpy as np
import pyogrio
import shapely
from pyproj import Transformer

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/states"))
from config import STATES  # noqa: E402

SRC = REPO / "data/raw/water_us/us_aquifers.shp"
PROC = REPO / "data/processed/states"
_EA = Transformer.from_crs(4326, 5070, always_xy=True)
TOL = 0.005                                     # degrees, about 500 m


def ea(g):
    return shapely.transform(g, lambda xy: np.column_stack(_EA.transform(xy[:, 0], xy[:, 1])))


def rings(poly):
    return [[[round(x, 4), round(y, 4)] for x, y in r.coords] for r in [poly.exterior, *poly.interiors]]


def main(states):
    _, _, geom, f = pyogrio.raw.read(SRC, columns=["ROCK_NAME", "AQ_NAME", "AQ_CODE"])
    g = shapely.make_valid(shapely.from_wkb(geom))           # NAD83: within a meter of WGS84 at this scale
    keep = f[2] != 999                                        # "Other rocks": no principal aquifer
    g, rock, name = g[keep], f[0][keep], f[1][keep]
    tree = shapely.STRtree(g)
    for st in states:
        cpath = PROC / st / "counties.geojson"
        if st in ("tx", "ak") or not cpath.exists():
            continue
        cfeats = json.loads(cpath.read_text())["features"]
        cgeoms = [shapely.geometry.shape(x["geometry"]) for x in cfeats]
        state = shapely.union_all(cgeoms)
        idx = tree.query(state, predicate="intersects")
        names, polys, county = {}, [], {}
        for i in idx:
            part = shapely.intersection(g[i], state)
            if part.is_empty:
                continue
            key = (str(name[i]), str(rock[i]))
            k = names.setdefault(key, len(names))
            part = shapely.simplify(part, TOL, preserve_topology=True)
            for p in getattr(part, "geoms", [part]):
                if p.geom_type == "Polygon" and not p.is_empty and p.area > 1e-6:
                    polys.append([k, rings(p)])
        by_aq = collections.defaultdict(list)
        for k, ps in ((k, shapely.Polygon(r[0], r[1:])) for k, r in polys):
            by_aq[k].append(ps)
        aq_union = {k: shapely.make_valid(shapely.union_all(shapely.make_valid(np.array(v, dtype=object)))) for k, v in by_aq.items()}
        for cf, cg in zip(cfeats, cgeoms):
            a = ea(cg).area
            sh = [(k, round(100 * ea(shapely.intersection(cg, u)).area / a)) for k, u in aq_union.items() if u.intersects(cg)]
            sh = sorted([x for x in sh if x[1] >= 5], key=lambda x: -x[1])
            if sh:
                county[cf["properties"]["fips"]] = sh
        out = {"source": "USGS Principal Aquifers of the United States (National Atlas, 1:2,500,000)", "as_of": "2003",
               "aquifers": [list(k) for k, _ in sorted(names.items(), key=lambda x: x[1])], "polys": polys, "county": county}
        (PROC / st / "aquifers.json").write_text(json.dumps(out, separators=(",", ":")))
        print(f"{st}: {len(names)} aquifers, {len(polys)} polygons, {len(county)}/{len(cfeats)} counties over one, "
              f"{(PROC / st / 'aquifers.json').stat().st_size // 1024} KB")


if __name__ == "__main__":
    main([s.lower() for s in sys.argv[1:]] or sorted(set(STATES) | {"oh"}))   # Ohio is built by scripts/states/oh/
