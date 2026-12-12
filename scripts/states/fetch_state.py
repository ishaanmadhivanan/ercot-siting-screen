"""
fetch_state.py  --  downloads for one state (resumable; each call stops after FETCH_BUDGET seconds)

    python scripts/states/fetch_state.py <st> parcels    # statewide parcels of about 95+ acres (config.py)
    python scripts/states/fetch_state.py <st> osm        # Geofabrik OpenStreetMap extract
    python scripts/states/fetch_state.py <st> places     # Census places
    python scripts/states/fetch_state.py <st> airports   # FAA airports
    python scripts/states/fetch_state.py <st> pipes      # EIA natural gas pipelines, state plus a 30-mile margin
    python scripts/states/fetch_state.py <st> greenbook  # EPA Green Book nonattainment page
    python scripts/states/fetch_state.py <st> fema       # FEMA 1% annual-chance flood zones and the list of digital flood maps
    python scripts/states/fetch_state.py <st> all        # every step not yet done (stops at the time budget)

Raw files go to data/raw/<st>/ (gitignored). Interconnection queues are national
files shared by all states (data/raw/queues/ and data/raw/oh/queues/ for PJM).
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pyogrio

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import STATES  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ST = sys.argv[1].lower()
CFG = STATES[ST]
RAW = REPO / "data/raw" / ST
BUDGET = int(os.environ.get("FETCH_BUDGET", 150))
T0 = time.time()
UA = {"User-Agent": "ercot-siting-screen/1.0 (github.com/ishaanmadhivanan/ercot-siting-screen)"}


def left() -> float:
    return BUDGET - (time.time() - T0)


def get(url: str, data: dict | None = None, timeout: int = 120) -> bytes:
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers=UA)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=max(10, min(timeout, left() - 5))) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 or attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
        except Exception:  # noqa: BLE001
            if attempt == 3 or left() < 15:
                raise
            time.sleep(3 * (attempt + 1))


def box(margin: float = 0.45) -> tuple:
    """State bounding box from Census county shapes, plus about 30 miles."""
    _, _, g, f = pyogrio.raw.read(f"/vsizip/{REPO / 'data/raw/web/cb_2023_us_county_500k.zip'}", columns=["GEOID"])
    import shapely
    keep = np.array([str(x).startswith(CFG["fips"]) for x in f[0]])
    b = shapely.total_bounds(shapely.from_wkb(g[keep]))
    if CFG["abbr"] == "AK":   # the Aleutians cross the antimeridian; keep the mainland and southeast
        b = [-170.0, 51.0, -129.0, 71.5]
    return (b[0] - margin, b[1] - margin, b[2] + margin, b[3] + margin)


def parcels() -> bool:
    """Pages by object ID. Shapes are generalized to about 5 m on the server (maxAllowableOffset), which keeps
    pages small; acres are recomputed later in an equal-area projection."""
    P = CFG["parcels"]
    if not P:
        print("parcels: no free statewide parcel source configured for this state"); return True
    urls = P.get("urls") or [P["url"]]
    out = RAW / "parcels"; out.mkdir(parents=True, exist_ok=True)
    state = out / "_state.json"
    st = json.loads(state.read_text()) if state.exists() else {"svc": 0, "last": -1, "page": 0, "n": 0, "done": False}
    oid = P["oid"]
    if P.get("by_ids"):
        # Some services are slow to filter and page at once; list the matching IDs first, then fetch them in batches.
        idf = out / "_ids.json"
        if not idf.exists():
            ids = json.loads(get(urls[0] + "/query", {"where": P["where"], "returnIdsOnly": "true", "f": "json"}))["objectIds"]
            idf.write_text(json.dumps(sorted(ids)))
        ids = json.loads(idf.read_text())
        from concurrent.futures import ThreadPoolExecutor
        size = P["page"]
        todo = [b for b in range(0, len(ids), size) if not (out / f"ids_{b // size:05d}.json").exists()]

        def one(b0):
            if left() < 40:
                return 0
            batch = ids[b0:b0 + size]
            try:
                d = json.loads(get(urls[0] + "/query", {"objectIds": ",".join(map(str, batch)), "outFields": ",".join(P["fields"]),
                                                        "outSR": "4326", "f": "json", "maxAllowableOffset": "0.00005", "geometryPrecision": "6"}))
            except Exception:  # noqa: BLE001  (slow batch: try again next run)
                return 0
            if "error" in d:
                raise RuntimeError(d["error"])
            feats = d.get("features", [])
            for ft in feats:
                ft["attributes"]["_svc"] = 0
            (out / f"ids_{b0 // size:05d}.json").write_text(json.dumps(feats))
            return len(feats)
        with ThreadPoolExecutor(P.get("threads", 6)) as ex:
            for r in ex.map(lambda b0: (lambda: one(b0))() if left() > 40 else 0, todo):
                pass
        have = len(list(out.glob("ids_*.json")))
        st["done"] = have >= -(-len(ids) // size); st["n"] = have * size
        state.write_text(json.dumps(st))
        # the build reads page_*.json: link finished id pages under that name
        for f in out.glob("ids_*.json"):
            pg = out / f"page_{f.stem[4:]}.json"
            if not pg.exists():
                f.replace(pg); f.write_text("[]")      # keep an empty marker so the batch counts as done
        print(f"parcels: {st['n']} of {len(ids)} fetched; done={st['done']}")
        return st["done"]
    passes = [(u, w) for u in urls for w in ([P["where"]] + P.get("extra_wheres", []))]
    while not st["done"] and left() > 40:
        url, where = passes[st["svc"]][0] + "/query", passes[st["svc"]][1]
        d = json.loads(get(url, {"where": f"({where}) AND {oid} > {st['last']}", "outFields": ",".join(P["fields"]),
                                 "outSR": "4326", "f": "json", "orderByFields": oid, "resultRecordCount": str(P["page"]),
                                 "maxAllowableOffset": "0.00005", "geometryPrecision": "6"}, timeout=170))
        if "error" in d:
            raise RuntimeError(f"{url}: {d['error']}")
        feats = d.get("features", [])
        if not feats:
            st["svc"] += 1; st["last"] = -1
            st["done"] = st["svc"] >= len(passes)
        else:
            for ft in feats:
                ft["attributes"]["_svc"] = st["svc"]
            (out / f"page_{st['page']:05d}.json").write_text(json.dumps(feats))
            ids = [f["attributes"].get(oid, f["attributes"].get(oid.upper(), f["attributes"].get(oid.lower()))) for f in feats]
            st["last"] = max(ids); st["page"] += 1; st["n"] += len(feats)
        state.write_text(json.dumps(st))
    print(f"parcels: {st['n']} fetched in {st['page']} pages (pass {min(st['svc'] + 1, len(passes))} of {len(passes)}); done={st['done']}")
    return st["done"]


def download(url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 1000:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    have = tmp.stat().st_size if tmp.exists() else 0
    req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={have}-"} if have else UA)
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "ab" if have else "wb") as fh:
        if have and r.status != 206:          # server ignored the range: start over
            fh.seek(0); fh.truncate()
        while chunk := r.read(1 << 20):
            fh.write(chunk)
            if left() < 5:
                print(f"{dest.name}: partial, {tmp.stat().st_size / 1e6:.0f} MB so far"); return False
    tmp.rename(dest); print(f"{dest.name}: {dest.stat().st_size / 1e6:.1f} MB")
    return True


def osm() -> bool:
    return download(f"https://download.geofabrik.de/north-america/us/{CFG['geofabrik']}-latest.osm.pbf",
                    RAW / f"osm/{CFG['geofabrik']}-latest.osm.pbf")


def places() -> bool:
    z = f"cb_2023_{CFG['fips']}_place_500k.zip"
    return download(f"https://www2.census.gov/geo/tiger/GENZ2023/shp/{z}", RAW / "web" / z)


def airports() -> bool:
    dest = RAW / "web" / f"airports_{ST}.geojson"
    if dest.exists():
        return True
    base = "https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/NTAD_Aviation_Facilities/FeatureServer/0/query"
    feats, offset = [], 0
    while True:
        page = json.loads(get(base, {"where": f"STATE_CODE='{CFG['abbr']}'", "outFields": "*", "outSR": 4326, "f": "geojson",
                                     "resultOffset": offset, "resultRecordCount": 1000, "orderByFields": "OBJECTID"}))
        got = page.get("features", []); feats += got
        if len(got) < 1000:
            break
        offset += 1000
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print("airports:", len(feats))
    return True


def pipes() -> bool:
    dest = RAW / "pipes" / f"eia_ng_pipelines_{ST}.geojson"
    if dest.exists():
        return True
    b = box()
    base = "https://geo.dot.gov/server/rest/services/hosted/Natural_Gas_Pipelines_US_EIA/FeatureServer/0/query"
    g = json.dumps({"xmin": b[0], "ymin": b[1], "xmax": b[2], "ymax": b[3], "spatialReference": {"wkid": 4326}})
    feats, offset = [], 0
    while True:
        d = json.loads(get(base, {"geometry": g, "geometryType": "esriGeometryEnvelope", "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
                                  "outFields": "*", "outSR": 4326, "f": "geojson", "resultOffset": offset, "resultRecordCount": 2000,
                                  "orderByFields": "objectid"}))
        got = d.get("features", []); feats += got
        if len(got) < 2000:
            break
        offset += 2000
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print("pipes:", len(feats))
    return True


def greenbook() -> bool:
    dest = RAW / "air" / f"epa_greenbook_{ST}.html"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            dest.write_bytes(get(f"https://www3.epa.gov/airquality/greenbook/anayo_{ST}.html"))
            print("greenbook saved")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            dest.write_text("")           # EPA has no page for states with no nonattainment area
            print("greenbook: no page (no nonattainment areas)")
    return True


FEMA = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"


def fema() -> bool:
    """FEMA 1%-annual-chance flood zones (SFHA_TF='T'), plus the list of DFIRM study IDs, which says which counties
    FEMA has mapped digitally at all (an unmapped county is not a dry county)."""
    d = RAW / "fema_sfha"; d.mkdir(parents=True, exist_ok=True)
    pre = CFG["fips"]
    ids = d / "_dfirm_ids.json"
    if not ids.exists():
        got = json.loads(get(FEMA, {"where": f"DFIRM_ID LIKE '{pre}%'", "returnDistinctValues": "true", "outFields": "DFIRM_ID",
                                    "returnGeometry": "false", "f": "json"}))
        ids.write_text(json.dumps(sorted(f["attributes"]["DFIRM_ID"] for f in got["features"])))
    if not CFG.get("parcels"):           # flood share is per parcel: without parcels only the map list is needed
        print("fema: map list only (no parcels)"); return True
    state = d / "_state.json"
    st = json.loads(state.read_text()) if state.exists() else {"last": 0, "page": 0, "done": False}
    while not st["done"] and left() > 40:
        body = get(FEMA, {"where": f"DFIRM_ID LIKE '{pre}%' AND SFHA_TF='T' AND OBJECTID > {st['last']}",
                          "outFields": "OBJECTID,DFIRM_ID,FLD_ZONE", "orderByFields": "OBJECTID",
                          "resultRecordCount": 500, "outSR": 4326, "geometryPrecision": 5, "maxAllowableOffset": 0.0002, "f": "geojson"},
                   timeout=170)
        feats = json.loads(body).get("features", [])
        if not feats:
            st["done"] = True
        else:
            (d / f"page_{st['page']:05d}.geojson").write_bytes(body)
            st["last"] = max(f["properties"]["OBJECTID"] for f in feats); st["page"] += 1
        state.write_text(json.dumps(st))
    print(f"fema: {st['page']} pages, done={st['done']}")
    return st["done"]


STEPS = {"places": places, "airports": airports, "pipes": pipes, "greenbook": greenbook, "osm": osm, "fema": fema, "parcels": parcels}

if __name__ == "__main__":
    step = sys.argv[2]
    if step == "all":
        for name, fn in STEPS.items():
            if left() < 25:
                print("out of time; run again"); break
            ok = fn()
            print(f"  {name}: {'done' if ok else 'not finished'}", flush=True)
            if not ok:
                break
    else:
        STEPS[step]()
