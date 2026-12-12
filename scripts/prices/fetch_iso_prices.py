"""
fetch_iso_prices.py  --  hourly hub and zone prices from the grid operators' free public files (2024 on)

Keeps only the trading hubs / zones the connector reports, one compact CSV per grid operator and market
(data/raw/prices/iso/<iso>_<market>.csv: date, hour_ending, node, price). Resumable: days already in a
CSV are skipped, so later runs only add new days.

  MISO   docs.misoenergy.org/marketreports/<YYYYMMDD>_da_expost_lmp.csv and _rt_lmp_final.csv   (8 hubs; EST hours)
  SPP    portal.spp.org file-browser-api, da-lmp-by-settlement-location, By_Day/DA-LMP-SL-<YYYYMMDD>0100.csv
         (SPP North and South hubs; day-ahead only: SPP's real-time files are 5-minute and 35+ MB a day)
  NYISO  mis.nyiso.com/public/csv/damlbmp/<YYYYMM>01damlbmp_zone_csv.zip   (11 zones, day-ahead)
  CAISO  oasis.caiso.com OASIS PRC_LMP, market DAM: the three utility load areas (DLAP) and three trading hubs

    python scripts/prices/fetch_iso_prices.py [miso|spp|nyiso|caiso ...]     (all when none given)
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import sys
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "data/raw/prices/iso"
UA = {"User-Agent": "ercot-siting-screen/1.0 (github.com/ishaanmadhivanan/ercot-siting-screen)"}
START = dt.date(2024, 1, 1)
END = dt.date.today() - dt.timedelta(days=1)
MISO_HUBS = {"ARKANSAS.HUB", "ILLINOIS.HUB", "INDIANA.HUB", "LOUISIANA.HUB", "MICHIGAN.HUB", "MINN.HUB", "MS.HUB", "TEXAS.HUB"}
SPP_HUBS = {"SPPNORTH_HUB", "SPPSOUTH_HUB"}
CAISO_NODES = ["DLAP_PGAE-APND", "DLAP_SCE-APND", "DLAP_SDGE-APND", "TH_NP15_GEN-APND", "TH_SP15_GEN-APND", "TH_ZP26_GEN-APND"]


def get(url: str, timeout: int = 120, tries: int = 4) -> bytes | None:
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if k == tries - 1:
                raise
        except Exception:  # noqa: BLE001
            if k == tries - 1:
                raise
        time.sleep(4 * (k + 1))
    return None


def spp_time(text: str) -> dt.datetime:
    text = text.strip()
    for f in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):        # SPP dropped the seconds in April 2026
        try:
            return dt.datetime.strptime(text, f)
        except ValueError:
            pass
    raise ValueError(text)


def days(a: dt.date, b: dt.date):
    d = a
    while d <= b:
        yield d
        d += dt.timedelta(days=1)


def have_days(path: Path) -> set:
    if not path.exists():
        return set()
    with open(path) as fh:
        return {r[0] for r in csv.reader(fh) if r and r[0] != "date"}


def append(path: Path, rows: list) -> None:
    new = not path.exists()
    with open(path, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["date", "hour_ending", "node", "price"])
        w.writerows(rows)


def run_days(path: Path, one, threads: int = 8) -> None:
    done = have_days(path)
    todo = [d for d in days(START, END) if d.isoformat() not in done]
    print(f"{path.name}: {len(done)} days on file, {len(todo)} to fetch", flush=True)
    for i in range(0, len(todo), 64):
        with ThreadPoolExecutor(threads) as ex:
            res = list(ex.map(one, todo[i:i + 64]))
        rows = [r for rr in res if rr for r in rr]
        append(path, rows)
        print(f"  {path.name}: through {todo[min(i + 63, len(todo) - 1)]} ({sum(1 for r in res if r)} days with data)", flush=True)


# ------------------------------------------------------------------ MISO
def miso(kind: str):
    suffix = {"da": "da_expost_lmp", "rt": "rt_lmp_final"}[kind]

    def one(d: dt.date):
        b = get(f"https://docs.misoenergy.org/marketreports/{d:%Y%m%d}_{suffix}.csv")
        if not b:
            return None
        out = []
        for r in csv.reader(io.StringIO(b.decode("utf-8", "replace"))):
            if len(r) > 26 and r[0] in MISO_HUBS and r[2] == "LMP":
                out += [[d.isoformat(), h, r[0], r[2 + h]] for h in range(1, 25) if r[2 + h].strip()]
        return out
    run_days(OUT / f"miso_{kind}.csv", one)


# ------------------------------------------------------------------ SPP
def spp():
    def one(d: dt.date):
        b = get(f"https://portal.spp.org/file-browser-api/download/da-lmp-by-settlement-location?path=/{d:%Y/%m}/By_Day/DA-LMP-SL-{d:%Y%m%d}0100.csv")
        if not b:
            return None
        out = []
        for r in csv.DictReader(io.StringIO(b.decode("utf-8", "replace"))):
            loc = (r.get("Settlement Location") or "").strip()
            if loc in SPP_HUBS:
                t = spp_time(r["Interval"])       # interval ending, central prevailing time
                he = 24 if t.hour == 0 else t.hour
                out.append([d.isoformat(), he, loc, r["LMP"].strip()])
        return out
    path = OUT / "spp_da.csv"
    done = have_days(path)
    for y in range(START.year, END.year):        # past years are one zip of daily files, not By_Day files
        if sum(1 for x in done if x.startswith(str(y))) >= 360:
            continue
        b = get(f"https://portal.spp.org/file-browser-api/download/da-lmp-by-settlement-location?path=/{y}/{y}.zip", timeout=900)
        if not b:
            continue
        rows = []
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            for n in z.namelist():
                if not n.lower().endswith(".csv"):
                    continue
                for r in csv.DictReader(io.StringIO(z.read(n).decode("utf-8", "replace"))):
                    loc = (r.get("Settlement Location") or "").strip()
                    if loc in SPP_HUBS:
                        t = spp_time(r["Interval"])
                        day = (t - dt.timedelta(hours=1)).date()        # interval ending: midnight belongs to the day before
                        if day.isoformat() not in done:
                            rows.append([day.isoformat(), 24 if t.hour == 0 else t.hour, loc, r["LMP"].strip()])
        append(path, rows)
        print(f"  spp_da: {y} zip, {len(rows)} rows", flush=True)
    run_days(path, one, threads=4)


# ------------------------------------------------------------------ NYISO
def nyiso():
    path = OUT / "nyiso_da.csv"
    done = have_days(path)
    m = dt.date(START.year, START.month, 1)
    while m <= END:
        month_days = {d.isoformat() for d in days(m, min(END, (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)))}
        if not month_days <= done:
            b = get(f"http://mis.nyiso.com/public/csv/damlbmp/{m:%Y%m}01damlbmp_zone_csv.zip", timeout=180)
            rows = []
            if b:
                with zipfile.ZipFile(io.BytesIO(b)) as z:
                    for n in sorted(z.namelist()):
                        for r in csv.DictReader(io.StringIO(z.read(n).decode())):
                            t = dt.datetime.strptime(r["Time Stamp"], "%m/%d/%Y %H:%M")     # interval beginning, Eastern
                            if t.date().isoformat() in done:
                                continue
                            rows.append([t.date().isoformat(), t.hour + 1, r["Name"], r["LBMP ($/MWHr)"]])
            append(path, rows)
            done |= {r[0] for r in rows}
            print(f"  nyiso_da: {m:%Y-%m} {len(rows)} rows", flush=True)
        m = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


# ------------------------------------------------------------------ CAISO
def caiso():
    path = OUT / "caiso_da.csv"
    done = have_days(path)
    d = START
    while d <= END:
        e = min(d + dt.timedelta(days=30), END + dt.timedelta(days=1))
        if not {x.isoformat() for x in days(d, e - dt.timedelta(days=1))} <= done:
            url = ("https://oasis.caiso.com/oasisapi/SingleZip?queryname=PRC_LMP&market_run_id=DAM&version=1&resultformat=6"
                   f"&startdatetime={d:%Y%m%d}T08:00-0000&enddatetime={e:%Y%m%d}T08:00-0000&node={','.join(CAISO_NODES)}")
            b = get(url, timeout=240)
            rows = []
            if b and b[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(b)) as z:
                    for n in z.namelist():
                        for r in csv.DictReader(io.StringIO(z.read(n).decode())):
                            if r.get("LMP_TYPE") == "LMP":
                                rows.append([r["OPR_DT"], int(r["OPR_HR"]), r["NODE"], r["MW"]])    # Pacific prevailing time, hour ending
            rows = [r for r in rows if r[0] not in done]
            append(path, rows)
            done |= {r[0] for r in rows}
            print(f"  caiso_da: {d} to {e} {len(rows)} rows", flush=True)
            time.sleep(6)                     # OASIS allows about one request every 5 seconds
        d = e


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    want = sys.argv[1:] or ["miso", "spp", "nyiso", "caiso"]
    if "miso" in want:
        miso("da"); miso("rt")
    if "spp" in want:
        spp()
    if "nyiso" in want:
        nyiso()
    if "caiso" in want:
        caiso()
