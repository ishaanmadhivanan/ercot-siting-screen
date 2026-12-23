# Siting connector

A free connector that lets an AI model answer siting questions from the same public data as the [ERCOT siting map](https://ishaanmadhivanan.github.io/ercot-siting-screen/). It covers all 50 states and DC. Every state has substations with queue load (PJM, MISO, SPP, CAISO and NYISO queues; Texas also ERCOT and El Paso), gas pipelines, power plants, the grid or utility balancing authority serving each county, airports, towns and ozone status. Twenty-four states also have parcels of 100+ acres for site search: Texas, Ohio, Indiana, Wisconsin, North Carolina, West Virginia, Mississippi, Arkansas, Florida, Montana, North Dakota, Utah, Colorado, Connecticut, Delaware, Hawaii, Iowa (2017 data), Massachusetts, Minnesota (open counties), Nebraska, New Jersey, Virginia, Vermont and Washington. Where the only free statewide parcel layer is old (Iowa's dates from 2017), answers say so. Parcel states also have distances from each parcel to pipelines, substations, roads, towns and airports, and floodplain share. Power prices by county come from each grid operator's public prices. Data-center campuses, utility large-load figures and policy timelines cover Texas, Ohio, Virginia, Georgia, Arizona, Pennsylvania, Illinois, Indiana, North Carolina, South Carolina, Tennessee, Nevada, Nebraska, Iowa, Wisconsin, Minnesota, Oklahoma, Louisiana, Mississippi, Alabama, Kentucky, Missouri, Michigan, New York, Colorado, Utah, Oregon and Washington. Texas also has pipe diameters and its full water layer; other states (not Alaska) have principal aquifers from USGS's 2003 national map, flagged as potentially outdated. It is an MCP server (Model Context Protocol) running as a Cloudflare Worker on the free plan.

## Tools

| Tool | What it answers |
| --- | --- |
| `describe_data` | What the data covers, sources and dates, limits, privacy rules |
| `find_parcels` | Parcels of 100+ acres (about 375,000) by grid, aquifer, groundwater district, size, distance to 20 in+ gas lines and substations (69/138/345 kV), roads, towns, airports, floodplain, owner type, county or area |
| `site_report` | Everything near one parcel or point: which grid, power prices, water (aquifer, groundwater district, county water-plan shortfall), substations with queue load, gas lines (operator, diameter), plants, ozone and NOx offsets, towns, airports, screening flags |
| `substations` | Substations by name, county, area or voltage, with the queue projects matched to each |
| `county_profile` | One county's grid (and whether it is split), 17 measured siting factors (ERCOT screen counties), plants, queue, pipeline operators, parcel counts |
| `queue_projects` | Interconnection queues of every Texas grid (ERCOT, SPP, MISO, El Paso Electric) in one format, by grid, county, fuel, size, area or substation |
| `power_prices` | ERCOT hub and load zone prices by year (average, on-peak, hours at or below $0) and gas prices (Henry Hub, Texas power plants) |
| `data_centers` | Announced data center campuses (one source each), interconnection facilities as a fiber stand-in, utility large-load figures (ERCOT totals in Texas), dated state policy timeline (28 states) |
| `create_decision_package` | Texas: a shortlist and a Markdown report that sorts sites into pass, unknown and fail, with the evidence still missing for each |
| `screen_project` | Texas: pass, unknown and fail counts for a set of requirements |
| `analyze_constraints` | Texas: which requirement rules out the most sites |
| `relax_constraints` | Texas: how many sites are gained or lost if a threshold changes |
| `compare_sites` | Compare up to 200 sites, yours or Texas parcels, and list the ones no other site beats |

Owner names are only given for government bodies and registered businesses, as on the website. `scripts/owner_names.py` drops people listed next to a company (co-owners, trustees, mailing contacts) and leaves the name blank when it can't tell. Trusts' and estates' names and all addresses are never included.

## Deploy (one time)

From a command prompt, with Node.js installed:

```
cd D:\sql\ercot-siting-screen\connector
npm install
npx wrangler login
npx wrangler deploy
```

`wrangler login` opens a browser to sign in to (or create) a free Cloudflare account. `wrangler deploy` prints the address, for example `https://ercot-siting-connector.<your-name>.workers.dev`. The connector URL is that address plus `/mcp`.

## Add it to an AI app

It works with any app that supports remote MCP servers. In Claude: Settings > Connectors > Add custom connector. Name: `ERCOT siting`. URL: the address above ending in `/mcp`. No authentication. Then switch it on in a chat from the + menu.

## Automatic refresh

`.github/workflows/refresh.yml` runs `scripts/refresh/refresh.py` on GitHub every day. It checks each public source,
downloads what changed, rebuilds only the states it touches, checks the result against the previous build (a state
whose substations, plants or queue shrink sharply, or whose parcel count moves, keeps its old data), commits the new
files and redeploys the connector (and the website when Texas changed).

| How often | Sources |
|---|---|
| daily | PJM, MISO, SPP, CAISO and NYISO queues; ERCOT's monthly GIS Report |
| monthly (3rd) | OpenStreetMap substations (Geofabrik), FAA airports, FEMA flood-map list, EPA Green Book, new EIA-860 and EIA-861 years, power prices (MISO, SPP, NYISO and CAISO hourly files; EIA's ICE index; state gas prices) |
| quarterly (5th of Jan, Apr, Jul, Oct) | whether each state's parcel source changed (reported, not rebuilt) |

What it records is in `data/refresh/state.json`; the connector reads a copy (`public/data/_refresh.json`) and adds a
note starting with `*` to answers whose data is old: either "potentially outdated, based on X, the most recent free
version when last checked" or "not re-checked since ...". Not refreshed automatically: PJM zone prices (they come from the market monitor's yearly and quarterly reports: add each new report to `data/raw/prices/pjm/` and `SOM` in `scripts/prices/build_prices_states.py`), parcels (hours per state; run
the steps below for that state), Texas county factors, plants, ozone and water (Power BI / SQL build), El Paso
Electric's queue (a PDF), EIA's 2020 pipeline map and Census 2023 places.

The job runs on a fresh machine, so the gitignored inputs it needs (about 110 MB packed) live in the GitHub release
`refresh-inputs`; each run downloads them and uploads the updated set. To create or reset it from this laptop:

```
python scripts/refresh/inputs.py pack release/refresh-inputs.tar.gz
gh release create refresh-inputs release/refresh-inputs.tar.gz --prerelease --title "Refresh inputs" --notes "Used by the refresh workflow"
```

Deploys need two repository secrets: `CLOUDFLARE_API_TOKEN` (Cloudflare's "Edit Cloudflare Workers" token
template) and `CLOUDFLARE_ACCOUNT_ID`. Run it by hand from the Actions tab (Refresh data > Run workflow), or locally:
`python scripts/refresh/refresh.py run daily` (`status` shows what was checked when). Pull before working: the job
commits to `main`.

For a benchmark, freeze the data by deploying a tagged copy under another Worker name, which the job never touches:
`git tag bench-YYYY-MM-DD`, then `cd connector; npx wrangler deploy --name ercot-siting-bench`.

## Refresh the data by hand

The data files in `public/data/` are built from the website's data, so refresh the website first (see the main README), then:

```
python scripts/queues/build_queues.py      (after downloading new queue files, see that script)
python scripts/prices/build_prices.py      (new ERCOT and EIA price files in data/raw/prices)
python scripts/water/build_water.py        (TWDB files in data/raw/water)
python scripts/datacenters/build_datacenters.py   (campus list in data/seed, PeeringDB files in data/raw/datacenters)
python scripts/county_grid.py
python scripts/web/build_layers.py core
python scripts/connector/build_data.py          (Texas)
python scripts/states/oh/fetch_oh.py parcels|osm|pipes|places|airports|queue|greenbook|fema   (Ohio downloads)
python scripts/states/oh/extract_osm.py
python scripts/states/oh/build_oh.py; python scripts/states/oh/build_oh.py parcels   (parcels takes about 10 minutes)
python scripts/states/oh/build_prices_oh.py   (PJM market monitor PDFs, EIA files, HIFLD territories; see its header)
python scripts/datacenters/build_datacenters.py oh
python scripts/connector/build_data.py oh       (Ohio)
python scripts/states/fetch_state.py <st> all   (other states, repeat until done; settings in scripts/states/config.py)
python scripts/states/extract_osm_state.py <st>   (parcel states; others: extract_subs_fast.py <st>)
python scripts/states/build_state.py <st>; python scripts/states/build_state.py <st> parcels
python scripts/connector/build_data.py <st>
cd connector
npx wrangler deploy
```

## Test locally

```
cd connector
npm test                   (offline tests)
npx wrangler dev
node test/run.mjs          (in a second window: calls every tool)
node test/cpu.mjs          (CPU time per tool, cold and warm)
```

## How it fits the free plan

Cloudflare's free plan allows 100,000 requests a day and about 10 ms of CPU time per request. The data ships as static files with the Worker (free and unlimited to read) and is split so each question reads only what it needs: parcels as one binary file of number columns, owner and ID text in small chunks, and points and pipelines in grid cells of 0.25 degrees. Once warm, most calls use 0.3 to 6 ms of CPU.

Each state's files are in `public/data/<state>/` and listed in `public/data/meta.json`.
