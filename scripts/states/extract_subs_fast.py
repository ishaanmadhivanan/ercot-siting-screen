"""
extract_subs_fast.py  --  substations only, in two quick passes (for states without parcels, which need no roads)

Pass 1 reads only ways and relations tagged power=substation and keeps their node IDs; pass 2 reads only nodes
and keeps those coordinates (plus substation nodes). Much faster than building a location index for every node.
Writes data/raw/<st>/osm/osm_subs.json in the same Overpass-like shape as extract_osm_state.py.

    python scripts/states/extract_subs_fast.py <st>
    python scripts/states/extract_subs_fast.py <st> <extract.osm.pbf> <out.json>
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

import osmium

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import STATES  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ST = sys.argv[1].lower()
# Optional: an explicit extract and output file (the refresh job uses these for Texas and Ohio too).
SRC = Path(sys.argv[2]) if len(sys.argv) > 2 else REPO / "data/raw" / ST / "osm" / f"{STATES[ST]['geofabrik']}-latest.osm.pbf"
OUT_FILE = Path(sys.argv[3]) if len(sys.argv) > 3 else REPO / "data/raw" / ST / "osm" / "osm_subs.json"
t0 = time.time()

ways, rel_ways = {}, {}
need = set()
fp = osmium.FileProcessor(str(SRC), osmium.osm.WAY | osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("power"))
for o in fp:
    if o.tags.get("power") != "substation":
        continue
    if o.is_way():
        ids = [n.ref for n in o.nodes]
        ways[o.id] = (dict(o.tags), ids)
        need.update(ids)
    else:
        rel_ways[o.id] = (dict(o.tags), [m.ref for m in o.members if m.type == "w"])
# relation members that are not tagged ways themselves: second look at ways
miss = {w for _, ws in rel_ways.values() for w in ws if w not in ways}
member_nodes = {}
if miss:
    for o in osmium.FileProcessor(str(SRC), osmium.osm.WAY):
        if o.id in miss:
            ids = [n.ref for n in o.nodes]; member_nodes[o.id] = ids; need.update(ids)
coords, node_subs = {}, []
for o in osmium.FileProcessor(str(SRC), osmium.osm.NODE):
    if o.id in need:
        coords[o.id] = (o.location.lat, o.location.lon)
    if o.tags and o.tags.get("power") == "substation":
        node_subs.append({"type": "node", "id": o.id, "lat": o.location.lat, "lon": o.location.lon, "tags": dict(o.tags)})


def center(ids):
    pts = [coords[i] for i in ids if i in coords]
    if not pts:
        return None
    return {"lat": (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, "lon": (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2}


els = list(node_subs)
for wid, (tags, ids) in ways.items():
    c = center(ids)
    if c:
        els.append({"type": "way", "id": wid, "center": c, "tags": tags})
for rid, (tags, ws) in rel_ways.items():
    ids = [i for w in ws for i in (ways.get(w, (None, []))[1] or member_nodes.get(w, []))]
    c = center(ids)
    if c:
        els.append({"type": "relation", "id": rid, "center": c, "tags": tags})
# The extract's own date (Geofabrik writes it into the file header); the file date as a fallback.
stamp = osmium.io.Reader(str(SRC), osmium.osm.NOTHING).header().get("osmosis_replication_timestamp") or \
    dt.datetime.fromtimestamp(SRC.stat().st_mtime, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
OUT_FILE.write_text(json.dumps({"osm3s": {"timestamp_osm_base": stamp}, "elements": els}))
print(f"{ST}: {len(els)} substations in {time.time() - t0:.0f}s")
