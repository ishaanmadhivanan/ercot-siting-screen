"""
fetch_oh.py  --  downloads for Ohio (resumable; each call stops after FETCH_BUDGET seconds)

    python scripts/states/oh/fetch_oh.py parcels     # OGRIP statewide parcels of ~100+ acres (ODNR map service)
    python scripts/states/oh/fetch_oh.py osm         # OpenStreetMap Ohio extract (Geofabrik)
    python scripts/states/oh/fetch_oh.py pipes       # EIA natural gas pipelines (US Energy Atlas), Ohio and a 30-mile margin
    python scripts/states/oh/fetch_oh.py places      # Census places, Ohio
    python scripts/states/oh/fetch_oh.py airports    # FAA airports, Ohio
    python scripts/states/oh/fetch_oh.py queue       # PJM queue XML files

Parcels: the service holds 6.3 million parcels; only those with a calculated
or assessed area of about 100 acres or more are fetched (the calculated area
is in Web Mercator, so it is redone in an equal-area projection later).
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RAW = REPO / "data/raw/oh"
BUDGET = int(os.environ.get("FETCH_BUDGET", 150))
T0 = time.time()
UA = {"User-Agent": "ercot-siting-screen/1.0 (github.com/ishaanmadhivanan/ercot-siting-screen)"}
PARCELS = "https://gis.ohiodnr.gov/arcgis/rest/services/OIT_Services/odnr_landbase_v2/MapServer/4/query"
OH_BOX = (-85.25, 38.25, -80.35, 42.35)          # Ohio with a ~30 mile margin


def get(url: str, data: dict | None = None, timeout: int = 120) -> bytes:
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers=UA)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def parcels() -> None:
    """Pages by OBJECTID. Shapes are generalized to about 5 m on the server (maxAllowableOffset):
    full-detail shapes come back at about 0.5 MB per parcel and the service errors on larger pages."""
    out = RAW / "parcels"; out.mkdir(parents=True, exist_ok=True)
    state = out / "_state.json"
    st = json.loads(state.read_text()) if state.exists() else {"last": -1, "page": 0, "n": 0, "done": False}
    while not st["done"] and time.time() - T0 < BUDGET:
        d = json.loads(get(PARCELS, {"where": f"(CALC_ACRES >= 95 OR ASSR_ACRES >= 95) AND OBJECTID > {st['last']}",
                                     "outFields": "OBJECTID,OWNER1,OWNER2,PIN,COUNTY,STATEWIDE_PIN,ASSR_ACRES,CALC_ACRES,AUD_LINK",
                                     "outSR": "4326", "f": "json", "orderByFields": "OBJECTID", "resultRecordCount": "200",
                                     "maxAllowableOffset": "0.00005", "geometryPrecision": "6"}))
        if "error" in d:
            raise RuntimeError(d["error"])
        feats = d.get("features", [])
        if not feats:
            st["done"] = True; break
        (out / f"page_{st['page']:04d}.json").write_text(json.dumps(feats))
        st["last"] = max(f["attributes"]["OBJECTID"] for f in feats); st["page"] += 1; st["n"] += len(feats)
        state.write_text(json.dumps(st))
    print(f"parcels: {st['n']} fetched in {st['page']} pages; done={st['done']}")


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 1000:
        print(f"{dest.name}: have it"); return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=170) as r, open(tmp, "wb") as fh:
        while chunk := r.read(1 << 20):
            fh.write(chunk)
    tmp.rename(dest); print(f"{dest.name}: {dest.stat().st_size / 1e6:.1f} MB")


def osm() -> None:
    download("https://download.geofabrik.de/north-america/us/ohio-latest.osm.pbf", RAW / "osm/ohio-latest.osm.pbf")


def places() -> None:
    download("https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_39_place_500k.zip", RAW / "web/cb_2023_39_place_500k.zip")


def queue() -> None:
    for f in ("PlanningQueues.xml", "transitionProjects.xml"):
        dest = RAW / "queues" / f
        if dest.exists():
            dest.unlink()
        download(f"https://www.pjm.com/pjmfiles/media/planning/queues-data/{f}", dest)


def airports() -> None:
    base = "https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/NTAD_Aviation_Facilities/FeatureServer/0/query"
    feats, offset = [], 0
    while True:
        page = json.loads(get(base, {"where": "STATE_CODE='OH'", "outFields": "*", "outSR": 4326, "f": "geojson",
                                     "resultOffset": offset, "resultRecordCount": 1000, "orderByFields": "OBJECTID"}))
        got = page.get("features", []); feats += got
        if len(got) < 1000:
            break
        offset += 1000
    (RAW / "web").mkdir(parents=True, exist_ok=True)
    (RAW / "web/airports_oh.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print("airports:", len(feats))


def pipes() -> None:
    base = "https://geo.dot.gov/server/rest/services/hosted/Natural_Gas_Pipelines_US_EIA/FeatureServer/0/query"
    g = json.dumps({"xmin": OH_BOX[0], "ymin": OH_BOX[1], "xmax": OH_BOX[2], "ymax": OH_BOX[3], "spatialReference": {"wkid": 4326}})
    d = get(base, {"geometry": g, "geometryType": "esriGeometryEnvelope", "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
                   "outFields": "*", "outSR": 4326, "f": "geojson", "resultRecordCount": 5000})
    (RAW / "pipes").mkdir(parents=True, exist_ok=True)
    (RAW / "pipes/eia_ng_pipelines_oh.geojson").write_bytes(d)
    print("pipes:", len(json.loads(d)["features"]))


def greenbook() -> None:
    (RAW / "air").mkdir(parents=True, exist_ok=True)
    (RAW / "air/epa_greenbook_oh.html").write_bytes(get("https://www3.epa.gov/airquality/greenbook/anayo_oh.html"))
    print("greenbook saved")


FEMA = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"


def fema() -> None:
    """FEMA 1%-annual-chance flood zones (SFHA_TF='T') with Ohio DFIRM IDs, plus the list of DFIRM study IDs
    (which counties FEMA has mapped digitally: an unmapped county is not a dry county). Same as Texas."""
    d = RAW / "fema_sfha"; d.mkdir(parents=True, exist_ok=True)
    ids = d / "_dfirm_ids.json"
    if not ids.exists():
        got = json.loads(get(FEMA, {"where": "DFIRM_ID LIKE '39%'", "returnDistinctValues": "true", "outFields": "DFIRM_ID",
                                    "returnGeometry": "false", "f": "json"}))
        ids.write_text(json.dumps(sorted(f["attributes"]["DFIRM_ID"] for f in got["features"])))
    state = d / "_state.json"
    st = json.loads(state.read_text()) if state.exists() else {"last": 0, "page": 0, "done": False}
    while not st["done"] and time.time() - T0 < BUDGET:
        body = get(FEMA, {"where": f"DFIRM_ID LIKE '39%' AND SFHA_TF='T' AND OBJECTID > {st['last']}",
                          "outFields": "OBJECTID,DFIRM_ID,FLD_ZONE,ZONE_SUBTY", "orderByFields": "OBJECTID",
                          "resultRecordCount": 500, "outSR": 4326, "geometryPrecision": 5, "maxAllowableOffset": 0.0002, "f": "geojson"})
        feats = json.loads(body).get("features", [])
        if not feats:
            st["done"] = True
        else:
            (d / f"page_{st['page']:04d}.geojson").write_bytes(body)
            st["last"] = max(f["properties"]["OBJECTID"] for f in feats); st["page"] += 1
        state.write_text(json.dumps(st))
    print(f"fema: {st['page']} pages, done={st['done']}")


if __name__ == "__main__":
    {"parcels": parcels, "osm": osm, "places": places, "queue": queue, "airports": airports, "pipes": pipes, "greenbook": greenbook, "fema": fema}[sys.argv[1]]()
