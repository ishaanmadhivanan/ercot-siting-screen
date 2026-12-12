# ERCOT siting connector (for Claude)

A free connector that lets Claude answer siting questions from the same public data as the [ERCOT siting map](https://ishaanmadhivanan.github.io/ercot-siting-screen/). It covers all 50 states and DC. Every state has substations with queue load (PJM, MISO, SPP, CAISO and NYISO queues; Texas also ERCOT and El Paso), gas pipelines, power plants, the grid or utility balancing authority serving each county, airports, towns and ozone status. Twelve states also have parcels of 100+ acres for site search: Texas, Ohio, Indiana, Wisconsin, North Carolina, West Virginia, Mississippi, Arkansas, Florida, Montana, North Dakota and Utah. Parcel states also have distances from each parcel to pipelines, substations, roads, towns and airports, and floodplain share. Texas also has pipe diameters, water, power prices, data-center campuses and county scores; Ohio has power prices and data centers. It is an MCP server (Model Context Protocol) running as a Cloudflare Worker on the free plan.

## Tools

| Tool | What it answers |
| --- | --- |
| `describe_data` | What the data covers, sources and dates, limits, privacy rules |
| `find_parcels` | Parcels of 100+ acres (about 375,000) by grid, aquifer, groundwater district, size, distance to 20 in+ gas lines and substations (69/138/345 kV), roads, towns, airports, floodplain, owner type, county or area |
| `site_report` | Everything near one parcel or point: which grid, power prices, water (aquifer, groundwater district, county water-plan shortfall), substations with queue load, gas lines (operator, diameter), plants, ozone and NOx offsets, towns, airports, screening flags |
| `substations` | Substations by name, county, area or voltage, with the queue projects matched to each |
| `county_profile` | One county's grid (and whether it is split), 17 siting factors with 0-100 scores (ERCOT screen counties), plants, queue, pipeline operators, parcel counts |
| `rank_counties` | Rank the 195 counties of the ERCOT county screen with your own factor weights |
| `queue_projects` | Interconnection queues of every Texas grid (ERCOT, SPP, MISO, El Paso Electric) in one format, by grid, county, fuel, size, area or substation |
| `power_prices` | ERCOT hub and load zone prices by year (average, on-peak, hours at or below $0) and gas prices (Henry Hub, Texas power plants) |
| `data_centers` | Announced data center campuses (one source each), interconnection facilities as a fiber stand-in, ERCOT large-load totals, Texas data-center policy timeline |

Owner names are only given for government bodies and registered businesses, as on the website. Individuals', trusts' and estates' names and all addresses are never included.

## Deploy (one time)

From a command prompt, with Node.js installed:

```
cd D:\sql\ercot-siting-screen\connector
npm install
npx wrangler login
npx wrangler deploy
```

`wrangler login` opens a browser to sign in to (or create) a free Cloudflare account. `wrangler deploy` prints the address, for example `https://ercot-siting-connector.<your-name>.workers.dev`. The connector URL is that address plus `/mcp`.

## Add it to Claude

Settings > Connectors > Add custom connector. Name: `ERCOT siting`. URL: the address above ending in `/mcp`. No authentication. Then switch it on in a chat from the + menu.

## Refresh the data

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
npx wrangler dev
node test/run.mjs          (in a second window: calls every tool)
node test/cpu.mjs          (CPU time per tool, cold and warm)
```

## How it fits the free plan

Cloudflare's free plan allows 100,000 requests a day and about 10 ms of CPU time per request. The data ships as static files with the Worker (free and unlimited to read) and is split so each question reads only what it needs: parcels as one binary file of number columns, owner and ID text in small chunks, and points and pipelines in grid cells of 0.25 degrees. Once warm, most calls use 0.3 to 6 ms of CPU.

Layout is ready for more states: each state's files go in `public/data/<state>/` and are listed in `public/data/meta.json`.
