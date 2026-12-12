"""
build_queues.py  --  one interconnection queue table for every grid in Texas

Each grid operator publishes its queue differently. This script reads each
one and writes the same columns for all of them:

  grid   source (saved under data/raw/ and data/raw/queues/)            location given as
  ERCOT  GIS Report (Excel, monthly)                                  county
  SPP    opsportal.spp.org/Studies/GenerateActiveCSV                  nearest town or county
  MISO   misoenergy.org/api/giqueue/getprojects (JSON)                county
  WECC   El Paso Electric active queue (PDF, epelectric.com)          county

Only requests still in progress are kept: withdrawn projects and projects
already in commercial operation are dropped. MISO's newest cycle hides the
location of some requests until later; those cannot be placed in a county
and are counted separately.

Output: data/processed/queue_unified.csv
    grid, queue_id, name, fips, location_text, mw, fuel, tech, status,
    phase, size, cod, poi, as_of

    python scripts/queues/build_queues.py
"""
from __future__ import annotations

import csv
import datetime as dt
import glob
import json
import re
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio
import shapely

REPO = Path(__file__).resolve().parents[2]
RAW, QRAW, SEED = REPO / "data/raw", REPO / "data/raw/queues", REPO / "data/seed"
OUT = REPO / "data/processed/queue_unified.csv"
COLS = ["grid", "queue_id", "name", "fips", "location_text", "mw", "fuel", "tech", "status", "phase", "size", "cod", "poi", "as_of"]

COUNTY = pd.read_csv(SEED / "dim_county_tx.csv", dtype=str)
KEY2FIPS = dict(zip(COUNTY.match_key, COUNTY.county_fips))


def county_key(text: str) -> str:
    t = re.split(r",|/|&|\band\b", str(text))[0].lower()
    t = re.sub(r"\s+(county|counties|co\.?)\b.*$", "", t.strip())
    return re.sub(r"[^a-z0-9]", "", t)


def fuel_of(text: str) -> str:
    t = str(text).lower()
    if re.search(r"\bgas\b|combustion|combined cycle|\bcc\b|\bct\b|\bctg\b|thermal|reciprocat", t):
        return "Gas"
    if re.search(r"solar|\bpv\b|photovoltaic", t):
        return "Solar"
    if "wind" in t:
        return "Wind"
    if re.search(r"batter|storage|bess", t):
        return "Battery"
    return "Other"


def date_ym(text) -> str:
    d = pd.to_datetime(text, errors="coerce")
    return "" if pd.isna(d) else d.strftime("%Y-%m")


# ----------------------------------------------------------------- ERCOT
FUEL_LABEL = {"GAS": "Gas", "SOL": "Solar", "WIN": "Wind", "OIL": "Other", "WAT": "Other", "HYD": "Other",
              "OTH": "Other", "BIO": "Other", "GEO": "Other", "NUC": "Other", "COA": "Other", "OTHER": "Other"}


def ercot() -> pd.DataFrame:
    report = sorted(glob.glob(str(RAW / "*GIS_Report*.xlsx")))[-1]
    as_of = re.search(r"\.(20\d{6})\.", Path(report).name).group(1)
    frames = []
    for sheet, hdr, size in (("Project Details - Large Gen", 30, "Large"), ("Project Details - Small Gen", 14, "Small")):
        df = pd.read_excel(report, sheet_name=sheet, header=hdr, usecols="A:K")
        df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
        df = df[df["INR"].notna() & df["County"].notna()].copy()
        df["phase"] = df.iloc[:, 2].astype(str) if size == "Large" else ""
        df["size"] = size
        frames.append(df)
    q = pd.concat(frames, ignore_index=True)
    tech = q["Technology"].astype(str).str.upper()
    return pd.DataFrame({
        "grid": "ERCOT", "queue_id": q["INR"].astype(str), "name": q["Project Name"].astype(str),
        "fips": q["County"].map(lambda t: KEY2FIPS.get(county_key(t))), "location_text": q["County"].astype(str),
        "mw": pd.to_numeric(q["Capacity (MW)"], errors="coerce").fillna(0).clip(lower=0),
        "fuel": np.where(tech.eq("BA"), "Battery", q["Fuel"].astype(str).str.upper().map(FUEL_LABEL).fillna("Other")),
        "tech": q["Technology"].astype(str), "status": "Active (GIS Report)", "phase": q["phase"], "size": q["size"],
        "cod": q["Projected COD"].map(date_ym),
        "poi": q["POI Location"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip(),
        "as_of": f"{as_of[:4]}-{as_of[4:6]}-{as_of[6:]}"})


# ----------------------------------------------------------------- SPP
def place_lookup():
    """Texas town name -> county FIPS (Census places, located by an interior point)."""
    _, _, g, f = pyogrio.raw.read(f"/vsizip/{RAW / 'web' / 'cb_2023_48_place_500k.zip'}", columns=["NAME"])
    pts = shapely.point_on_surface(shapely.from_wkb(g))
    _, _, cg, cf = pyogrio.raw.read(f"/vsizip/{RAW / 'web' / 'cb_2023_us_county_500k.zip'}", columns=["GEOID"])
    keep = np.array([str(x).startswith("48") for x in cf[0]])
    polys, ids = shapely.from_wkb(cg[keep]), cf[0][keep]
    tree = shapely.STRtree(polys)
    ip, jp = tree.query(pts, predicate="within")
    out = {}
    for i, j in zip(ip, jp):
        out.setdefault(re.sub(r"[^a-z0-9]", "", str(f[0][i]).lower()), ids[j])
    return out


def spp() -> pd.DataFrame:
    path = QRAW / "spp_active.csv"
    rows = list(csv.reader(open(path, encoding="utf-8-sig")))
    as_of = pd.to_datetime(rows[0][1]).strftime("%Y-%m-%d")
    hdr = [h.strip() for h in rows[1]]
    d = pd.DataFrame([r[:len(hdr)] for r in rows[2:]], columns=hdr)
    d = d[d.State.str.strip().eq("TX")]
    d = d[~d.Status.str.upper().str.contains("COMMERCIAL OPERATION|WITHDRAWN|TERMINATED")]
    towns = place_lookup()

    typos = {"Dimmit": "Dimmitt"}    # the town of Dimmitt (Castro County); Dimmit County is in ERCOT

    def where(t):
        t = typos.get(str(t).strip(), t)
        k = county_key(t)
        if k in KEY2FIPS:          # a county name wins over a town of the same name (Yoakum County, not the town)
            return KEY2FIPS[k]
        return towns.get(re.sub(r"[^a-z0-9]", "", str(t).lower()))
    loc = d["Nearest Town or County"]
    gen = (d["Generation Type"] + " " + d["Fuel Type"]).str.strip()
    return pd.DataFrame({
        "grid": "SPP", "queue_id": d["Generation Interconnection Number"], "name": d["Generation Interconnection Number"],
        "fips": loc.map(where), "location_text": loc, "mw": pd.to_numeric(d["Capacity"], errors="coerce").fillna(0),
        "fuel": gen.map(fuel_of), "tech": gen, "status": d.Status.str.title(), "phase": d["Current Cluster"], "size": "",
        "cod": d["Commercial Operation Date"].map(date_ym), "poi": d["Substation or Line"].str.strip(), "as_of": as_of})


# ----------------------------------------------------------------- MISO
def miso() -> tuple[pd.DataFrame, list]:
    path = QRAW / "miso_queue.json"
    d = pd.DataFrame(json.loads(path.read_text()))
    as_of = dt.date.fromtimestamp(path.stat().st_mtime).isoformat()
    live = d.applicationStatus.isin(["Active", "Pending Revision Approval"]) | (
        d.applicationStatus.eq("Done") & ~d.postGIAStatus.isin(["In Service", "Withdrawn", "Terminated"]))
    hidden = d[live & d.state.eq("") & d.transmissionOwner.str.contains("TEXAS", case=False)]
    d = d[live & d.state.isin(["TX", "Texas"])]
    return pd.DataFrame({
        "grid": "MISO", "queue_id": d.projectNumber, "name": d.projectNumber,
        "fips": d.county.map(lambda t: KEY2FIPS.get(county_key(t))), "location_text": d.county,
        "mw": d.summerNetMW.fillna(0), "fuel": d.fuelType.map(fuel_of), "tech": d.fuelType,
        "status": d.applicationStatus + np.where(d.postGIAStatus.ne(""), " / " + d.postGIAStatus, ""),
        "phase": d.studyCycle, "size": "", "cod": d.inService.map(date_ym), "poi": d.poiName, "as_of": as_of}), \
        [{"grid": "MISO", "queue_id": r.projectNumber, "mw": r.summerNetMW, "owner": r.transmissionOwner} for r in hidden.itertuples()]


# ----------------------------------------------------------------- El Paso Electric (WECC)
def epe() -> pd.DataFrame:
    pdf = QRAW / "epe-interconnection-queue-active.pdf"
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    created = re.search(r"CreationDate:\s+(.+)", info).group(1).strip()
    as_of = pd.to_datetime(re.sub(r"\s+[A-Z]{2,5}$", "", created)).strftime("%Y-%m-%d")   # drop "UTC"/"EST": pandas 3 will not guess zones
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    rows = []
    for ln in text.splitlines():
        f = re.split(r"\s{2,}", ln.strip())
        if len(f) < 11 or f[0] not in ("LGIP", "SGIP") or ", TX" not in ln or "Withdrawn" in ln:
            continue
        rows.append({"grid": "WECC", "queue_id": f[1], "name": f[3], "fips": KEY2FIPS.get(county_key(f[7])),
                     "location_text": f[7], "mw": float(re.match(r"[\d.]+", f[6]).group(0)), "fuel": fuel_of(f[10]),
                     "tech": f[10], "status": f[12] if len(f) > 12 and not f[12].startswith("COD") else "Active",
                     "phase": f[11], "size": "Large" if f[0] == "LGIP" else "Small", "cod": date_ym(f[5]), "poi": f[8], "as_of": as_of})
    return pd.DataFrame(rows)


def main() -> None:
    m, hidden = miso()
    q = pd.concat([ercot(), spp(), m, epe()], ignore_index=True)[COLS]
    q["mw"] = q.mw.astype(float).round(1)
    q.to_csv(OUT, index=False, lineterminator="\n")
    print(q.groupby("grid").agg(projects=("mw", "size"), mw=("mw", "sum"), no_county=("fips", lambda s: s.isna().sum()),
                                as_of=("as_of", "max")).round(1).to_string())
    print(q.groupby(["grid", "fuel"]).mw.sum().round(0).unstack(fill_value=0).to_string())
    for g, s in q[q.fips.isna()].groupby("grid").location_text:
        print(f"  {g} not placed in a county: {sorted(set(s))}")
    (REPO / "data/processed/queue_unplaced.json").write_text(json.dumps(hidden, indent=1))
    print(f"  MISO requests in Texas with the location hidden: {len(hidden)}, {sum(h['mw'] for h in hidden):,.0f} MW")


if __name__ == "__main__":
    main()
