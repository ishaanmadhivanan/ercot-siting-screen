"""
inputs.py  --  the gitignored files the refresh job needs, packed into one archive

The refresh job (.github/workflows/refresh.yml) runs on a fresh GitHub machine each time. data/raw/ and
data/processed/ are not in git (too big, and re-downloadable), so the job keeps the part it needs in one
archive attached to the GitHub release "refresh-inputs": it downloads it at the start of a run and uploads
the updated one at the end. About 0.3 GB packed; the big downloads (OpenStreetMap extracts, raw parcel
pages, FEMA flood shapes, the Texas parcel files) are left out.

    python scripts/refresh/inputs.py pack release/refresh-inputs.tar.gz    # once on the laptop, then upload it
    python scripts/refresh/inputs.py list                                   # what goes in, with sizes
"""
from __future__ import annotations

import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/states"))
from config import STATES  # noqa: E402

PATTERNS = [
    # shared national files
    "data/raw/queues/*", "data/raw/oh/queues/PlanningQueues.xml", "data/raw/oh/queues/transitionProjects.xml",
    "data/raw/eia860*.zip", "data/raw/eia861/f861*.zip", "data/raw/co-est2025-alldata.csv", "data/raw/2024_Gaz_counties_national.zip",
    # Texas website build (scripts/web/build_layers.py core, scripts/queues/build_queues.py, connector pack)
    "data/raw/web/cb_2023_us_county_500k.zip", "data/raw/web/cb_2023_48_place_500k.zip", "data/raw/web/osm_subs.json",
    "data/raw/web/airports_tx.geojson", "data/raw/web/fema_sfha/_dfirm_ids.json", "data/raw/web/rrc_ngt/*",
    "data/processed/*.csv", "data/processed/*.json",
    # power prices (scripts/prices/): hourly hub and zone files, market monitor tables, ICE index, utility territories
    "data/raw/prices/iso/*", "data/raw/prices/pjm/*", "data/raw/prices/eia_ice/*", "data/raw/prices/eia_henry_hub_daily.xls",
    "data/raw/prices/territories/*",
    # data-center layers (scripts/datacenters/: PeeringDB facilities and exchanges) and the USGS aquifer map (scripts/water/)
    "data/raw/datacenters/*", "data/raw/water_us/us_aquifers.*",
    # Berkeley Lab queue and interconnection-cost workbooks (downloaded by hand) and what scripts/queues/build_lbnl.py makes of them
    "data/raw/queues/utility/*.xlsx", "data/raw/queues/lbnl_active.csv",
    # every state's built layers, including parcels with their distances
    "data/processed/states/**/*",
]
for st in sorted(set(STATES) | {"oh"}):
    PATTERNS += [f"data/raw/{st}/osm/osm_subs.json", f"data/raw/{st}/web/*", f"data/raw/{st}/air/*", f"data/raw/{st}/pipes/*",
                 f"data/raw/{st}/fema_sfha/_dfirm_ids.json", f"data/raw/{st}/parcels/_state.json"]


def files() -> list[Path]:
    out = set()
    for pat in PATTERNS:
        out |= {p for p in REPO.glob(pat) if p.is_file() and not p.name.endswith(".part")}
    gis = sorted(REPO.glob("data/raw/*GIS_Report*.xlsx"))          # ERCOT: only the newest report is read
    out |= set(gis[-1:])
    return sorted(out)


if __name__ == "__main__":
    fs = files()
    if sys.argv[1] == "list":
        for p in fs:
            print(f"{p.stat().st_size / 1e6:9.2f} MB  {p.relative_to(REPO)}")
    elif sys.argv[1] == "pack":
        dest = Path(sys.argv[2]); dest.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(dest, "w:gz", compresslevel=6) as tar:
            for p in fs:
                tar.add(p, arcname=str(p.relative_to(REPO)).replace("\\", "/"))
        print(f"{len(fs)} files, {sum(p.stat().st_size for p in fs) / 1e6:.0f} MB -> {dest} ({dest.stat().st_size / 1e6:.0f} MB)")
