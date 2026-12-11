"""
county_grid.py  --  which power grid(s) each Texas county is on

Texas has four grids: ERCOT, SPP (Panhandle, northeast), MISO (southeast,
Entergy Texas) and the western grid (WECC: El Paso Electric). Several
counties are split between two of them.

    main_grid   1. the grid of the balancing authority that holds most of the
                   county's operating power plant capacity (EIA-860), or
                2. with no plants, the grid with the most MW of interconnection
                   requests in the county (data/processed/queue_unified.csv,
                   from scripts/queues/build_queues.py), or
                3. the grid of most electric utilities that serve the county
                   (EIA-861 service territories)
    grids       the main grid, plus every grid that has a plant or a queue
                request in the county or that a utility serving the county
                operates in (only utilities that operate in a single grid
                count, so a co-op spanning two grids does not mark all its
                counties)

Writes data/seed/county_grid.csv.

    python scripts/county_grid.py
"""
from pathlib import Path
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
E861 = REPO / "data/raw/eia861"
BA_GRID = {"ERCO": "ERCOT", "SWPP": "SPP", "MISO": "MISO", "EPE": "WECC"}
NERC_GRID = {"TRE": "ERCOT", "SPP": "SPP", "SERC": "MISO", "WECC": "WECC"}
ORDER = ["ERCOT", "SPP", "MISO", "WECC"]

c = pd.read_csv(REPO / "data/seed/dim_county_tx.csv", dtype=str)

# 1. plants
g = pd.read_csv(REPO / "data/processed/fact_generator_capacity.csv", dtype={"county_fips": str})
op = g[(g.status_group == "Operating") & (g.data_vintage_year == g.data_vintage_year.max())].copy()
op["grid"] = op.balancing_authority.map(BA_GRID)
mw = op.groupby(["county_fips", "grid"]).nameplate_mw.sum().unstack(fill_value=0)
by_plants = mw.idxmax(axis=1).to_dict()
plant_grids = op.groupby("county_fips").grid.agg(set).to_dict()

# 2. queue requests
q = pd.read_csv(REPO / "data/processed/queue_unified.csv", dtype={"fips": str})
qmw = q.groupby(["fips", "grid"]).mw.sum().unstack(fill_value=0)
by_queue = qmw.idxmax(axis=1).to_dict()
queue_grids = q.groupby("fips").grid.agg(set).to_dict()

# 3. utilities
u = pd.read_excel(next(E861.glob("Utility_Data_*.xlsx")), sheet_name="States", header=1)
year = int(u["Data Year"].max())
u = u[(u.State == "TX") & ~u["Ownership Type"].isin(["Retail Power Marketer", "Wholesale Power Marketer", "Behind the Meter"])]
def utility_grids(r):
    s = {k for k, col in (("ERCOT", "ERCOT"), ("SPP", "SPP.1"), ("MISO", "MISO")) if r[col] == "Y"}
    return s or {NERC_GRID.get(r["NERC Region"], "")} - {""}
u["grids"] = u.apply(utility_grids, axis=1)
multi = u[u.grids.map(len) > 1]
u = u[u.grids.map(len) == 1]
u["grid"] = u.grids.map(lambda s: next(iter(s)))
st = pd.read_excel(next(E861.glob("Service_Territory_*.xlsx")), sheet_name="Counties_States")
st0 = st[st.State == "TX"].assign(key=lambda d: d.County.str.lower().str.replace(r"[^a-z0-9]", "", regex=True))
st = st[st.State == "TX"].merge(u[["Utility Number", "grid"]], on="Utility Number")
st["key"] = st.County.str.lower().str.replace(r"[^a-z0-9]", "", regex=True)
util = st.merge(c[["match_key", "county_fips"]], left_on="key", right_on="match_key")

rows = []
for r in c.itertuples():
    ug = util[util.county_fips == r.county_fips].grid
    counts = ug.value_counts()
    if r.county_fips in by_plants:
        main, how = by_plants[r.county_fips], "power plant capacity (EIA-860)"
    elif r.county_fips in by_queue:
        main, how = by_queue[r.county_fips], "interconnection queue requests"
    elif len(counts):
        main, how = counts.index[0], f"utilities serving the county (EIA-861 {year})"
    else:
        main, how = "", "no data"
    grids = set(ug) | ({main} - {""}) | plant_grids.get(r.county_fips, set()) | queue_grids.get(r.county_fips, set())
    if not grids:      # only co-ops that span grids serve this county
        name_key = r.county_name.lower().replace(" ", "")
        for m in multi.itertuples():
            if ((st0.key == name_key) & (st0["Utility Number"] == m._2)).any():
                grids |= m.grids
        how = f"utilities serving the county (EIA-861 {year}); split, main grid unknown"
    grids = sorted(grids, key=ORDER.index)
    rows.append({"county_fips": r.county_fips, "county_name": r.county_name, "main_grid": main,
                 "grids": ";".join(grids), "main_grid_from": how})
out = pd.DataFrame(rows)
out.to_csv(REPO / "data/seed/county_grid.csv", index=False, lineterminator="\n")
print(out.main_grid.value_counts().to_dict())
print("split counties:", (out.grids.str.contains(";")).sum())
