"""
refresh.py  --  keeps the siting data current without anyone running scripts by hand

Checks each public source, downloads what changed, rebuilds only the states it touches,
checks the rebuilt data against the previous build, and records what it saw in
data/refresh/state.json (in git, so every run starts from the last one's record).

    python scripts/refresh/refresh.py run daily              # interconnection queues
    python scripts/refresh/refresh.py run monthly            # + OSM substations, airports, Green Book, FEMA map list, EIA-860/861
    python scripts/refresh/refresh.py run quarterly          # + checks whether each parcel source has changed (report only)
    python scripts/refresh/refresh.py run monthly --only ga,pa    # limit to some states
    python scripts/refresh/refresh.py run daily --rebuild tx      # rebuild some states even if nothing changed
    python scripts/refresh/refresh.py run daily --dry-run         # check sources, download nothing, rebuild nothing
    python scripts/refresh/refresh.py status                 # what was last checked and when

Run on a schedule by .github/workflows/refresh.yml, which then commits the new data and
deploys the connector. The run writes data/refresh/last_run.json; its "changed" list says
whether there is anything to commit. Exit code 1 if a state failed its checks (its old data
was put back, the rest went ahead).

What is not refreshed automatically (each answer says how old it is instead):
  * parcels: a changed parcel source is reported (status "update_available"); rebuilding a state's
    parcels takes hours and runs by hand (workflow_dispatch with tier=parcels and a state).
  * Texas county scores, plants, ozone and water come from the Power BI / SQL build.
  * El Paso Electric's queue (a PDF), EIA's 2020 pipeline map, Census 2023 places.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/states"))
from config import STATES, QUEUES  # noqa: E402

RAW = REPO / "data/raw"
STATE_FILE = REPO / "data/refresh/state.json"
LAST_RUN = REPO / "data/refresh/last_run.json"
CONNECTOR = REPO / "connector/public/data"
PY = sys.executable
UA = {"User-Agent": "ercot-siting-screen-refresh/1.0 (github.com/ishaanmadhivanan/ercot-siting-screen)"}
TIERS = ["daily", "monthly", "quarterly"]
GEOFABRIK = {**{st: c["geofabrik"] for st, c in STATES.items()}, "tx": "texas", "oh": "ohio"}
ALL = sorted(set(STATES) | {"tx", "oh"})
# Which grid operators' queues feed each state's build.
GRIDS = {**{st: list(QUEUES.get(st, [])) for st in STATES}, "tx": ["ERCOT", "SPP", "MISO"], "oh": ["PJM"]}
NOW = dt.datetime.now(dt.timezone.utc)
TODAY = NOW.date().isoformat()


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ downloads
def get(url: str, data: dict | None = None, timeout: int = 120, tries: int = 4) -> bytes:
    if data:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(data)
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404) or k == tries - 1:
                raise
        except Exception:  # noqa: BLE001
            if k == tries - 1:
                raise
        time.sleep(5 * (k + 1))
    raise RuntimeError("unreachable")


def stream(url: str, dest: Path, timeout: int = 120) -> None:
    """Large file to disk without holding it in memory."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r, open(dest, "wb") as fh:
                shutil.copyfileobj(r, fh, 1 << 22)
                want = r.headers.get("Content-Length")
            if want and dest.stat().st_size != int(want):      # connection dropped early: the file is cut off
                raise OSError(f"got {dest.stat().st_size} of {want} bytes")
            return
        except Exception:  # noqa: BLE001
            if k == 3:
                raise
            time.sleep(10 * (k + 1))


def put(dest: Path, b: bytes) -> None:
    """Write a file even when the copy unpacked from the inputs bundle is read-only (Windows tar keeps that flag)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not os.access(dest, os.W_OK):
        dest.chmod(0o644)
    dest.write_bytes(b)


def sha(b: bytes | str) -> str:
    return hashlib.sha256(b.encode() if isinstance(b, str) else b).hexdigest()[:16]


def xlsx_digest(b: bytes) -> str:
    if b[:2] != b"PK":
        raise ValueError(f"not an Excel file ({len(b)} bytes starting {b[:40]!r}); the site may be refusing automated downloads")
    """Cell values only: a re-saved workbook with the same rows keeps its digest."""
    import pandas as pd
    sheets = pd.read_excel(io.BytesIO(b), sheet_name=None, header=None)
    return sha("".join(f"[{k}]" + v.to_csv(index=False) for k, v in sorted(sheets.items())))


# ------------------------------------------------------------------ sources
# Each check returns {"digest": ..., "files": {destination: bytes} or None, "latest": human-readable version}.
# A source counts as changed when its digest differs from the last run's; only then are its files written.
class Source:
    def __init__(self, sid, tier, check, affects, label):
        self.id, self.tier, self.check, self.affects, self.label = sid, tier, check, affects, label


def q_pjm():
    files = {}
    for f in ("PlanningQueues.xml", "transitionProjects.xml"):
        files[RAW / "oh/queues" / f] = get(f"https://www.pjm.com/pjmfiles/media/planning/queues-data/{f}", timeout=300)
    return {"digest": sha(b"".join(files.values())), "files": files, "latest": TODAY}


def q_miso():
    b = get("https://www.misoenergy.org/api/giqueue/getprojects", timeout=180)
    rows = json.loads(b)
    return {"digest": sha(json.dumps(rows, sort_keys=True)), "files": {RAW / "queues/miso_queue.json": b}, "latest": TODAY}


def q_spp():
    b = get("https://opsportal.spp.org/Studies/GenerateActiveCSV", timeout=180)
    body = b.decode("utf-8-sig", "replace").split("\n", 1)      # first line is the report's own timestamp
    return {"digest": sha(body[1] if len(body) > 1 else body[0]), "files": {RAW / "queues/spp_active.csv": b}, "latest": "report dated " + ((__import__("re").findall(r"\d+/\d+/\d{4}", body[0]) or ["?"])[0])}


def q_caiso():
    b = get("https://www.caiso.com/documents/publicqueuereport.xlsx", timeout=180)
    return {"digest": xlsx_digest(b), "files": {RAW / "queues/caiso_queue.xlsx": b}, "latest": TODAY}


def q_nyiso():
    b = get("https://www.nyiso.com/documents/20142/1407078/NYISO-Interconnection-Queue.xlsx", timeout=180)
    return {"digest": xlsx_digest(b), "files": {RAW / "queues/nyiso_queue.xlsx": b}, "latest": TODAY}


def q_ercot():
    """ERCOT's monthly GIS Report (report type 15933); the newest one is the only one the build reads."""
    d = json.loads(get("https://www.ercot.com/misapp/servlets/IceDocListJsonWS?reportTypeId=15933", timeout=120))
    docs = [x["Document"] for x in d["ListDocsByRptTypeRes"]["DocumentList"]]
    docs = [x for x in docs if "GIS_Report" in x["ConstructedName"] and x["ConstructedName"].endswith(".xlsx")]
    new = max(docs, key=lambda x: x["PublishDate"])
    dest = RAW / new["ConstructedName"]
    out = {"digest": new["ConstructedName"], "latest": f"{new['FriendlyName']} (published {new['PublishDate'][:10]})", "files": None}
    if not dest.exists():
        out["files"] = {dest: get(f"https://www.ercot.com/misdownload/servlets/mirDownload?doclookupId={new['DocID']}", timeout=180)}
    return out


def osm_paths(st):
    return RAW / "web/osm_subs.json" if st == "tx" else RAW / st / "osm/osm_subs.json"


def osm_check(st):
    """Geofabrik extract -> substations (scripts/states/extract_subs_fast.py). The digest covers only what the
    build uses (60 kV and up, or tagged transmission), so edits elsewhere in the map do not trigger a rebuild."""
    def run():
        sys.path.insert(0, str(REPO / "scripts/web"))
        from build_layers import kv_list
        with tempfile.TemporaryDirectory(dir=os.environ.get("REFRESH_TMP")) as tmp:
            pbf = Path(tmp) / f"{GEOFABRIK[st]}-latest.osm.pbf"
            base = os.environ.get("GEOFABRIK_BASE", "https://download.geofabrik.de/north-america/us")
            out = Path(tmp) / "osm_subs.json"
            for attempt in (1, 2):                     # a cut-off download shows up as "PBF error: unexpected EOF"
                stream(f"{base}/{GEOFABRIK[st]}-latest.osm.pbf", pbf, timeout=300)
                p = subprocess.run([PY, str(REPO / "scripts/states/extract_subs_fast.py"), st, str(pbf), str(out)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                if p.returncode == 0:
                    break
                if attempt == 2:
                    raise RuntimeError("OSM extract unreadable twice: " + p.stderr.strip().splitlines()[-1][:200])
            b = out.read_bytes()
        d = json.loads(b)
        keep = []
        for e in d["elements"]:
            t = e.get("tags", {}); kv = kv_list(t.get("voltage"))
            if (kv and kv[0] >= 60) or (not kv and t.get("substation") == "transmission"):
                c = e.get("center") or e
                keep.append((e["type"], e["id"], t.get("name", ""), t.get("operator", ""), t.get("voltage", ""), t.get("substation", ""),
                             round(c["lat"], 4), round(c["lon"], 4)))
        return {"digest": sha(json.dumps(sorted(keep))), "files": {osm_paths(st): b},
                "latest": d["osm3s"]["timestamp_osm_base"][:10] + f" ({len(keep)} substations 60 kV+)"}
    return run


def airport_path(st):
    return RAW / "web/airports_tx.geojson" if st == "tx" else RAW / st / "web" / f"airports_{st}.geojson"


def airports_check(st):
    abbr = "TX" if st == "tx" else "OH" if st == "oh" else STATES[st]["abbr"]

    def run():
        base = "https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/NTAD_Aviation_Facilities/FeatureServer/0/query"
        feats, offset = [], 0
        while True:
            page = json.loads(get(base, {"where": f"STATE_CODE='{abbr}'", "outFields": "*", "outSR": 4326, "f": "geojson",
                                         "resultOffset": offset, "resultRecordCount": 1000, "orderByFields": "OBJECTID"}))
            got = page.get("features", []); feats += got
            if len(got) < 1000:
                break
            offset += 1000
        if not feats:
            raise RuntimeError("FAA service returned no airports")
        key = sorted((f["properties"].get("ARPT_ID"), f["properties"].get("ARPT_NAME"), f["properties"].get("SITE_TYPE_CODE"),
                      f["properties"].get("ARPT_STATUS"), f["properties"].get("FACILITY_USE_CODE"),
                      tuple(round(c, 4) for c in (f.get("geometry") or {}).get("coordinates", [])[:2])) for f in feats)
        eff = max((f["properties"].get("EFF_DATE") or "") for f in feats)
        return {"digest": sha(json.dumps(key, default=str)), "latest": f"FAA cycle {eff}",
                "files": {airport_path(st): json.dumps({"type": "FeatureCollection", "features": feats}).encode()}}
    return run


def greenbook_check(st):
    def run():
        try:
            b = get(f"https://www3.epa.gov/airquality/greenbook/anayo_{st}.html")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            b = b""                                       # no page: no nonattainment area in the state
        import re
        text = re.sub(rb"<[^>]+>", b" ", b)
        return {"digest": sha(re.sub(rb"\s+", b" ", text)), "files": {RAW / st / "air" / f"epa_greenbook_{st}.html": b},
                "latest": "page updated " + ((re.findall(rb"[Uu]pdated\W{0,5}(\d{4}-\d\d-\d\d|\w+ \d{1,2}, \d{4})", b) or [b"?"])[0].decode()) if b else "no page"}
    return run


def fema_path(st):
    return RAW / "web/fema_sfha/_dfirm_ids.json" if st == "tx" else RAW / st / "fema_sfha/_dfirm_ids.json"


def fema_check(st):
    fips = "48" if st == "tx" else "39" if st == "oh" else STATES[st]["fips"]

    def run():
        got = json.loads(get("https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query",
                             {"where": f"DFIRM_ID LIKE '{fips}%'", "returnDistinctValues": "true", "outFields": "DFIRM_ID",
                              "returnGeometry": "false", "f": "json"}, timeout=180))
        ids = sorted(f["attributes"]["DFIRM_ID"] for f in got["features"])
        if not ids:
            raise RuntimeError("FEMA returned no flood map IDs")
        return {"digest": sha(json.dumps(ids)), "files": {fema_path(st): json.dumps(ids).encode()}, "latest": f"{len(ids)} digital flood maps"}
    return run


def newest_year(pattern: str) -> int:
    import re
    ys = [int(re.search(r"(20\d\d)", p.name).group(1)) for p in RAW.glob(pattern)]
    return max(ys) if ys else 2024


def eia860_check():
    """EIA publishes Form 860 once a year (final data about September). Looks for the next year's file."""
    have = newest_year("eia860*.zip")
    for y in range(NOW.year, have, -1):
        try:
            b = get(f"https://www.eia.gov/electricity/data/eia860/xls/eia860{y}.zip", timeout=300, tries=2)
        except urllib.error.HTTPError:
            continue
        if b[:2] == b"PK":
            return {"digest": str(y), "files": {RAW / f"eia860{y}.zip": b}, "latest": f"EIA-860 {y}"}
    return {"digest": str(have), "files": None, "latest": f"EIA-860 {have}"}


def eia861_check():
    have = newest_year("eia861/f861*.zip")
    for y in range(NOW.year, have, -1):
        try:
            b = get(f"https://www.eia.gov/electricity/data/eia861/zip/f861{y}.zip", timeout=300, tries=2)
        except urllib.error.HTTPError:
            continue
        if b[:2] == b"PK":
            return {"digest": str(y), "files": {RAW / f"eia861/f861{y}.zip": b}, "latest": f"EIA-861 {y}"}
    return {"digest": str(have), "files": None, "latest": f"EIA-861 {have}"}


def prices_check():
    """Hourly hub and zone prices (scripts/prices/fetch_iso_prices.py adds the new days to data/raw/prices/iso/) and EIA's
    ICE index file for this year. The digest is the last day on file for each grid operator."""
    r = subprocess.run([PY, str(REPO / "scripts/prices/fetch_iso_prices.py")], capture_output=True, text=True, timeout=7200)
    if r.returncode:
        raise RuntimeError((r.stdout + r.stderr)[-300:])
    files = {}
    y = NOW.year
    b = get(f"https://www.eia.gov/electricity/wholesale/xls/ice_electric-{y}.xlsx", timeout=120, tries=2)
    if b[:2] == b"PK":
        files[RAW / f"prices/eia_ice/ice_electric-{y}.xlsx"] = b
    hh = get("https://www.eia.gov/dnav/ng/hist_xls/RNGWHHDd.xls", timeout=120, tries=2)
    if hh[:4] == b"\xd0\xcf\x11\xe0":
        files[RAW / "prices/eia_henry_hub_daily.xls"] = hh
    last = {}
    for f in sorted((RAW / "prices/iso").glob("*.csv")):
        with open(f, "rb") as fh:
            fh.seek(max(0, f.stat().st_size - 200)); last[f.stem] = fh.read().decode(errors="replace").strip().splitlines()[-1].split(",")[0]
    for gf in (RAW / "prices/eia_gas").glob("*.xls"):     # state gas prices: fetched again by the build
        gf.unlink()
    return {"digest": sha(json.dumps(last, sort_keys=True) + str(len(b))), "files": files,
            "latest": "through " + min(last.values()) if last else "?"}


def parcels_check(st):
    """How many parcels each source would return now, and when the layer was last edited. A change is
    reported, not rebuilt: a parcel rebuild takes hours (workflow_dispatch, tier=parcels)."""
    P = STATES[st]["parcels"]

    def run():
        parts = []
        for u in P.get("urls") or [P["url"]]:
            n = json.loads(get(u + "/query", {"where": P["where"], "returnCountOnly": "true", "f": "json"}, timeout=180)).get("count")
            info = json.loads(get(u, {"f": "json"}, timeout=60))
            ed = (info.get("editingInfo") or {}).get("dataLastEditDate") or (info.get("editingInfo") or {}).get("lastEditDate")
            parts.append((n, ed))
        n = sum(p[0] or 0 for p in parts)
        eds = [p[1] for p in parts if p[1]]
        last = dt.datetime.fromtimestamp(max(eds) / 1000, dt.timezone.utc).date().isoformat() if eds else None
        return {"digest": sha(json.dumps(parts)), "files": None, "latest": f"{n:,} parcels" + (f", edited {last}" if last else "")}
    return run


def sources() -> list[Source]:
    out = [
        Source("queue:PJM", "daily", q_pjm, [st for st in ALL if "PJM" in GRIDS[st]], "PJM planning queues"),
        Source("queue:MISO", "daily", q_miso, [st for st in ALL if "MISO" in GRIDS[st]], "MISO interconnection queue"),
        Source("queue:SPP", "daily", q_spp, [st for st in ALL if "SPP" in GRIDS[st]], "SPP active requests"),
        Source("queue:CAISO", "daily", q_caiso, [st for st in ALL if "CAISO" in GRIDS[st]], "CAISO public queue report"),
        Source("queue:NYISO", "daily", q_nyiso, [st for st in ALL if "NYISO" in GRIDS[st]], "NYISO interconnection queue"),
        Source("queue:ERCOT", "daily", q_ercot, ["tx"], "ERCOT GIS Report"),
        Source("eia860", "monthly", eia860_check, [st for st in ALL if st != "tx"], "EIA Form 860"),
        Source("eia861", "monthly", eia861_check, [st for st in ALL if st not in ("tx", "oh")], "EIA Form 861"),
        Source("lbnl", "daily", lbnl_check, [st for st in ALL if st != "tx"], "Berkeley Lab queue and interconnection-cost files (hand-downloaded)"),
        Source("prices:iso", "monthly", prices_check, [st for st in ALL if st not in ("tx", "oh")], "Grid operators' hub and zone prices; EIA ICE index"),
    ]
    for st in ALL:
        out.append(Source(f"osm:{st}", "monthly", osm_check(st), [st], f"OpenStreetMap substations ({GEOFABRIK[st]})"))
        out.append(Source(f"airports:{st}", "monthly", airports_check(st), [st], "FAA airports"))
        out.append(Source(f"fema:{st}", "monthly", fema_check(st), [st], "FEMA digital flood map list"))
        if st != "tx":                      # Texas ozone comes from the SQL build
            out.append(Source(f"greenbook:{st}", "monthly", greenbook_check(st), [st], "EPA Green Book"))
        if STATES.get(st, {}).get("parcels"):
            out.append(Source(f"parcels:{st}", "quarterly", parcels_check(st), [], "parcel source"))
        if (REPO / f"data/seed/{st}_data_center_campuses.csv").exists():
            out.append(Source(f"seed:{st}", "daily", seed_check(st), [st], "hand-compiled data-center list (data/seed)"))
    return out


def lbnl_check():
    """Berkeley Lab refuses automated downloads, so its files arrive by hand in the inputs bundle
    (data/raw/queues/utility/). A new or changed file rebuilds every state but Texas."""
    fs = sorted((RAW / "queues/utility").glob("*.xlsx"))
    if not fs:
        raise FileNotFoundError("no Berkeley Lab files in data/raw/queues/utility")
    return {"digest": sha(b"".join(f.name.encode() + f.read_bytes() for f in fs)), "files": {},
            "latest": ", ".join(f.name for f in fs if "Queue_Data" in f.name)}


def seed_check(st):
    """The data-center campus and policy files kept in git: an edit rebuilds that state on the next run."""
    def run():
        b = b"".join((REPO / f"data/seed/{st}_data_center_{k}").read_bytes() for k in ("campuses.csv", "policy.json")
                     if (REPO / f"data/seed/{st}_data_center_{k}").exists())
        return {"digest": sha(b), "files": {}, "latest": TODAY}
    return run


# ------------------------------------------------------------------ rebuilds
def sh(args: list[str], env: dict | None = None, timeout: int = 3600) -> tuple[bool, str]:
    t = time.time()
    r = subprocess.run([str(a) for a in args], cwd=REPO, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})
    tail = (r.stdout + r.stderr)[-1500:]
    log(f"    {' '.join(str(a) for a in args[1:])}: {'ok' if r.returncode == 0 else 'FAILED'} ({time.time() - t:.0f}s)")
    if r.returncode:
        log(tail)
    return r.returncode == 0, tail


def qdigest(st: str) -> str | None:
    ok, out = sh([PY, REPO / "scripts/states/build_state.py", st, "qdigest"])
    if not ok:
        return None
    return json.loads(out.strip().splitlines()[-1])["digest"]


def processed_dir(st: str) -> Path:
    return REPO / "web/data" if st == "tx" else REPO / "data/processed/states" / st


def counts(st: str) -> dict:
    """Sizes the checks compare before and after a rebuild."""
    d, c = processed_dir(st), {}
    for name in ("substations", "queue", "plants", "counties", "airports"):
        p = d / f"{name}.geojson"
        c[name] = len(json.loads(p.read_text())["features"]) if p.exists() else None
    r = CONNECTOR / st / "_region.json"
    c["parcels"] = (json.loads(r.read_text()).get("parcels") or {}).get("n") if r.exists() else None
    return c


def check(st: str, old: dict, new: dict, changed: set) -> list[str]:
    bad = []
    if old.get("counties") and new.get("counties") != old["counties"]:
        bad.append(f"counties {old['counties']} -> {new.get('counties')}")
    if old.get("parcels") is not None and new.get("parcels") != old["parcels"]:
        bad.append(f"parcels {old['parcels']} -> {new.get('parcels')} (parcels are not rebuilt here)")
    floors = {"substations": 0.85, "plants": 0.75 if "eia860" in changed else 0.9, "airports": 0.8, "queue": 0.5}
    for k, f in floors.items():
        o, n = old.get(k), new.get(k)
        if o and o >= 20 and (n or 0) < f * o:
            bad.append(f"{k} {o} -> {n} (more than {100 - f * 100:.0f}% fewer)")
    return bad


def snapshot(st: str, into: Path) -> None:
    for src, name in ((processed_dir(st), "processed"), (CONNECTOR / st, "connector")):
        if src.exists():
            shutil.copytree(src, into / st / name, ignore=shutil.ignore_patterns("parcels") if name == "processed" else None)


def restore(st: str, frm: Path) -> None:
    for dst, name in ((processed_dir(st), "processed"), (CONNECTOR / st, "connector")):
        s = frm / st / name
        if not s.exists():
            continue
        for p in s.rglob("*"):
            if p.is_file():
                t = dst / p.relative_to(s); t.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, t)
        if name == "connector":                       # drop files the failed build added
            keep = {p.relative_to(s) for p in s.rglob("*") if p.is_file()}
            for p in list(dst.rglob("*")):
                if p.is_file() and p.relative_to(dst) not in keep:
                    p.unlink()


AQ_MAP = REPO / "data/raw/water_us/us_aquifers.shp"
DC_RAW = REPO / "data/raw/datacenters"


def static_inputs(states) -> None:
    """Fetch the few fixed inputs a rebuild needs that an older inputs bundle may lack (once, before parallel builds)."""
    import zipfile
    if not AQ_MAP.exists():
        try:
            z = zipfile.ZipFile(io.BytesIO(get("https://water.usgs.gov/GIS/dsdl/aquifers_us.zip")))
            AQ_MAP.parent.mkdir(parents=True, exist_ok=True)
            for n in z.namelist():
                if Path(n).name.startswith("us_aquifers."):
                    (AQ_MAP.parent / Path(n).name).write_bytes(z.read(n))
        except Exception as e:  # noqa: BLE001  aquifers then keep their bundled aquifers.json
            log(f"  USGS aquifer map not fetched: {e}")
    need = [("peeringdb_ix_us.json", "https://www.peeringdb.com/api/ix?country=US")]
    need += [(f"peeringdb_fac_{st}.json", f"https://www.peeringdb.com/api/fac?state={st.upper()}&country=US")
             for st in states if (REPO / f"data/seed/{st}_data_center_campuses.csv").exists() and st != "tx"]
    if (REPO / "data/seed/tx_data_center_campuses.csv").exists() and "tx" in states:
        need.append(("peeringdb_fac_tx.json", "https://www.peeringdb.com/api/fac?state=TX&country=US"))
    for name, url in need:
        if not (DC_RAW / name).exists():
            try:
                b = get(url)
                json.loads(b)["data"]
                DC_RAW.mkdir(parents=True, exist_ok=True)
                (DC_RAW / name).write_bytes(b)
                time.sleep(3)                             # PeeringDB rate-limits anonymous requests
            except Exception as e:  # noqa: BLE001
                log(f"  PeeringDB {name} not fetched: {e}")


def build_layers(st: str, changed_ids: set) -> tuple[bool, str]:
    if st == "tx":                                    # queues (seconds), then the website's core layers
        ok, out = sh([PY, REPO / "scripts/queues/build_queues.py"])
        if not ok:
            return ok, out
        ok, out = sh([PY, REPO / "scripts/web/build_layers.py", "core"])
    elif st == "oh":
        ok, out = sh([PY, REPO / "scripts/states/oh/build_oh.py"])
    else:
        ok, out = sh([PY, REPO / "scripts/states/build_state.py", st])
    if not ok:
        return ok, out
    # hand-compiled data-center lists (data/seed/<st>_data_center_*) and principal aquifers: rebuilt each time,
    # so an edited seed file reaches the connector on the next rebuild of that state
    if (REPO / f"data/seed/{st}_data_center_campuses.csv").exists() and (DC_RAW / f"peeringdb_fac_{st}.json").exists():
        ok, o2 = sh([PY, REPO / "scripts/datacenters/build_datacenters.py", st])
        if not ok:
            return ok, o2
    if st not in ("tx", "ak") and AQ_MAP.exists():
        ok, o3 = sh([PY, REPO / "scripts/water/build_aquifers_states.py", st])
        if not ok:
            return ok, o3
    return True, out


# ------------------------------------------------------------------ run
def load_state() -> dict:
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {"sources": {}, "qdigest": {}, "runs": []}


def writable(*dirs: Path) -> None:
    """Files unpacked from the inputs bundle can be read-only (made on Windows); the builds rewrite them in place."""
    for d in dirs:
        for root, _, files in os.walk(d):
            for f in files:
                p = os.path.join(root, f)
                if not os.access(p, os.W_OK):
                    os.chmod(p, 0o644)


def run(tier: str, only: set | None, force: set, dry: bool, workers: int) -> int:
    writable(REPO / "data", REPO / "web/data", CONNECTOR)
    state = load_state()
    want = [s for s in sources() if TIERS.index(s.tier) <= TIERS.index(tier)]
    if only:      # sources shared with other states are left alone, or those states would miss the change
        want = [s for s in want if (s.affects and set(s.affects) <= only) or (not s.affects and s.id.split(":")[-1] in only)]
    log(f"refresh {tier}: checking {len(want)} sources")

    def one(s: Source):
        t = time.time()
        try:
            res = s.check()
            return s, res, None, time.time() - t
        except Exception as e:  # noqa: BLE001
            return s, None, f"{type(e).__name__}: {e}"[:300], time.time() - t

    changed, results = set(), []
    heavy = [s for s in want if s.id.startswith("osm:")]
    light = [s for s in want if not s.id.startswith("osm:")]
    with ThreadPoolExecutor(8) as ex:
        results += list(ex.map(one, light))
    with ThreadPoolExecutor(workers) as ex:             # OpenStreetMap extracts: big downloads, CPU-heavy extraction
        results += list(ex.map(one, heavy))
    for s, res, err, secs in results:
        rec = state["sources"].setdefault(s.id, {})
        rec["label"] = s.label
        if err:
            rec.update(status="error", error=err, error_at=TODAY)
            log(f"  {s.id:22s} ERROR {err}")
            continue
        rec.pop("error", None)
        rec["checked"] = TODAY
        new = res["digest"] != rec.get("digest")
        if s.id.startswith("parcels:"):
            rec["status"] = "update_available" if new and rec.get("digest") else "ok"
            if new and rec.get("digest"):
                rec["update_seen"] = TODAY
            elif not rec.get("digest"):
                rec["digest"] = res["digest"]
            rec["latest"] = res["latest"]
            log(f"  {s.id:22s} {rec['status']:16s} {res['latest']}")
            continue
        rec["status"] = "ok"
        if new and not dry:
            try:
                for dest, b in (res["files"] or {}).items():
                    put(dest, b)
            except Exception as e:  # noqa: BLE001
                rec.update(status="error", error=f"saving files: {type(e).__name__}: {e}"[:300], error_at=TODAY)
                log(f"  {s.id:22s} ERROR saving files: {e}")
                continue
            rec.update(digest=res["digest"], changed=TODAY, latest=res["latest"])
            changed.add(s.id)
        rec["latest"] = res["latest"]
        log(f"  {s.id:22s} {'CHANGED' if new else 'same':16s} {res['latest']}  ({secs:.0f}s)")

    # which states to rebuild
    by_id = {s.id: s for s in want}
    touched = set(force) | set(state.get("retry", []))          # states whose last rebuild failed are tried again
    for sid in changed:
        touched |= set(by_id[sid].affects)
    if only:
        touched &= only | force
    queue_only = {st for st in touched if all(c.startswith("queue:") for c in changed if st in by_id[c].affects) and st not in force}
    rebuild, pending = set(touched), {}
    for st in sorted(queue_only - {"tx", "oh"} - set(state.get("retry", []))):   # a new queue file may not change this state's requests
        dg = None if dry else qdigest(st)
        if dg and dg == state["qdigest"].get(st):
            rebuild.discard(st)
        pending[st] = dg
    log(f"rebuild: {sorted(rebuild) or 'nothing'}")

    report = {"tier": tier, "date": NOW.isoformat(timespec="seconds"), "changed_sources": sorted(changed), "rebuilt": [], "failed": {},
              "errors": {s.id: state["sources"][s.id]["error"] for s, _, err, _ in results if err}}
    if rebuild and not dry:
        backup = Path(tempfile.mkdtemp(prefix="refresh_backup_"))
        before = {}
        for st in rebuild:
            before[st] = counts(st)
            snapshot(st, backup)
        if "lbnl" in changed:                             # utility queues and interconnection costs for every state
            sh([PY, REPO / "scripts/queues/build_lbnl.py"])
        if "prices:iso" in changed:                       # county price points for every state, from the new hourly files
            sh([PY, REPO / "scripts/prices/build_prices_states.py"])
        static_inputs(rebuild)
        order = sorted(rebuild, key=lambda s: s != "tx")      # Texas is the longest chain: start it first
        with ThreadPoolExecutor(workers) as ex:
            built = dict(zip(order, ex.map(lambda st: build_layers(st, changed), order)))
        ok_states = [st for st in order if built[st][0]]
        for st in order:
            if not built[st][0]:
                report["failed"][st] = ["build failed: " + built[st][1][-300:]]
        with ThreadPoolExecutor(workers) as ex:
            packed = dict(zip(ok_states, ex.map(lambda st: sh([PY, REPO / "scripts/connector/build_data.py", st], env={"SKIP_META": "1"}), ok_states)))
        for st in ok_states:
            if not packed[st][0]:
                report["failed"][st] = ["connector pack failed: " + packed[st][1][-300:]]
                continue
            bad = check(st, before[st], counts(st), changed)
            if bad:
                report["failed"][st] = bad
            else:
                report["rebuilt"].append(st)
                if st not in ("tx", "oh"):
                    state["qdigest"][st] = pending.get(st) or qdigest(st) or state["qdigest"].get(st)
        for st in report["failed"]:
            log(f"  {st}: FAILED {report['failed'][st]}; previous data put back")
            restore(st, backup)
        shutil.rmtree(backup, ignore_errors=True)

    state["retry"] = sorted(report["failed"])
    state["last_run"] = {k: report[k] for k in ("tier", "date", "changed_sources", "rebuilt")} | {"failed": sorted(report["failed"])}
    state["runs"] = ([state["last_run"]] + state.get("runs", []))[:30]
    if not dry:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True))
        sh([PY, REPO / "scripts/connector/build_data.py", "meta"] + ([TODAY] if report["rebuilt"] else []))
        nfiles = sum(1 for p in CONNECTOR.rglob("*") if p.is_file())
        report["connector_files"] = nfiles
        if nfiles > 19500:
            report["failed"]["_all"] = [f"{nfiles} files: over Cloudflare's 20,000-file limit"]
    report["changed"] = bool(report["rebuilt"]) or bool(changed)
    LAST_RUN.parent.mkdir(parents=True, exist_ok=True)
    LAST_RUN.write_text(json.dumps(report, indent=1))
    summary(report, state)
    return 1 if report["failed"] else 0


def summary(report: dict, state: dict) -> None:
    lines = [f"## Data refresh ({report['tier']}, {report['date'][:16].replace('T', ' ')} UTC)", "",
             f"**Changed sources:** {', '.join(report['changed_sources']) or 'none'}  ",
             f"**Rebuilt:** {', '.join(s.upper() for s in report['rebuilt']) or 'nothing'}  "]
    if report["failed"]:
        lines.append("**Failed checks (previous data kept):**")
        lines += [f"- {k.upper()}: {'; '.join(v)}" for k, v in report["failed"].items()]
    if report["errors"]:
        lines.append("**Sources that could not be reached:**")
        lines += [f"- {k}: {v}" for k, v in report["errors"].items()]
    upd = [k for k, v in state["sources"].items() if v.get("status") == "update_available"]
    if upd:
        lines.append(f"**Newer parcel data published (run the parcels refresh by hand):** {', '.join(upd)}")
    text = "\n".join(lines) + "\n"
    log("\n" + text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(text)


def status() -> None:
    state = load_state()
    log(json.dumps(state.get("last_run"), indent=1))
    for k, v in sorted(state["sources"].items()):
        log(f"{k:22s} {v.get('status', ''):16s} checked {v.get('checked', '-'):10s} changed {v.get('changed', '-'):10s} {v.get('latest', '')}"
            + (f"  ERROR {v['error']}" if v.get("error") else ""))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "status"])
    ap.add_argument("tier", nargs="?", default="daily", choices=TIERS)
    ap.add_argument("--only", default="")
    ap.add_argument("--rebuild", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=max(1, min(4, (os.cpu_count() or 2))))
    a = ap.parse_args()
    if a.cmd == "status":
        status()
    else:
        sys.exit(run(a.tier, {s.strip().lower() for s in a.only.split(",") if s.strip()} or None,
                     {s.strip().lower() for s in a.rebuild.split(",") if s.strip()}, a.dry_run, a.workers))
