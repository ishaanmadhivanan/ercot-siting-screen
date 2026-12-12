"""
extract_osm_state.py  --  substations, power lines and main roads from a Geofabrik state extract

Writes data/raw/<st>/osm/osm_subs.json in the same shape as an Overpass answer
(elements with tags and a center), so the Texas substation code can read it,
plus power_lines.json and roads.json (lists of [lon, lat] lines with tags).

    python scripts/states/extract_osm_state.py <st>
"""
import json
import sys
import time
from pathlib import Path

import osmium

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import STATES  # noqa: E402
ST = sys.argv[1].lower()
SRC = REPO / "data/raw" / ST / "osm" / f"{STATES[ST]['geofabrik']}-latest.osm.pbf"
OUT = REPO / "data/raw" / ST / "osm"
ROADS = {"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link"}

t0 = time.time()
subs, lines, roads = [], [], []
fp = (osmium.FileProcessor(str(SRC)).with_locations()
      .with_filter(osmium.filter.KeyFilter("power", "highway")))
for o in fp:
    tags = dict(o.tags)
    if o.is_node():
        if tags.get("power") == "substation":
            subs.append({"type": "node", "id": o.id, "lat": o.location.lat, "lon": o.location.lon, "tags": tags})
        continue
    if not o.is_way():
        continue
    try:
        pts = [(n.location.lon, n.location.lat) for n in o.nodes if n.location.valid()]
    except Exception:
        continue
    if len(pts) < 2:
        continue
    if tags.get("power") == "substation":
        xs, ys = zip(*pts)
        subs.append({"type": "way", "id": o.id, "center": {"lat": sum(ys) / len(ys), "lon": sum(xs) / len(xs)}, "tags": tags})
    elif tags.get("power") in ("line", "minor_line", "cable"):
        lines.append({"id": o.id, "tags": {k: tags[k] for k in ("power", "voltage", "operator", "name", "circuits") if k in tags},
                      "coords": [[round(x, 6), round(y, 6)] for x, y in pts]})
    elif tags.get("highway") in ROADS:
        roads.append({"id": o.id, "hw": tags["highway"], "coords": [[round(x, 5), round(y, 5)] for x, y in pts]})
stamp = time.strftime("%Y-%m-%d", time.gmtime(SRC.stat().st_mtime))
(OUT / "osm_subs.json").write_text(json.dumps({"osm3s": {"timestamp_osm_base": stamp}, "elements": subs}))
(OUT / "power_lines.json").write_text(json.dumps(lines))
(OUT / "roads.json").write_text(json.dumps(roads))
print(f"{len(subs)} substations, {len(lines)} power lines, {len(roads)} road ways in {time.time() - t0:.0f}s")
