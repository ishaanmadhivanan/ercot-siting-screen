# U.S. Power and Data Center Siting Screen

There are three components to this project, all built from free public data: an MCP connector that lets AI models answer siting questions for every U.S. state, a website with a Texas siting map and screening page, and a Power BI dashboard that ranks Texas counties on metrics you set with sliders. The data refreshes itself every day.

## MCP connector

The connector is an MCP server (Model Context Protocol, the open standard for giving AI models tools), so it works with any model or app that supports remote MCP servers, such as Claude, ChatGPT, Cursor or VS Code. Add `https://ercot-siting-connector.ishaan-m.workers.dev/mcp` as a remote MCP server or custom connector (no sign-in), then ask in plain English, for example "find 500+ acre parcels within 3 miles of a 345 kV substation in Ohio" or "give me a site report for 31.42, -103.49".

It covers all 50 states and DC: substations with the interconnection queue at each, gas pipelines, power plants, which grid serves each county, power prices, airports, towns and ozone status. 24 states also have a search of 100+ acre land parcels with distances to infrastructure and floodplain share, and 28 states have data center campuses. For Texas it can also screen a project against your requirements and write a decision report that separates what the data shows from what still needs checking, such as firm power from the utility.

It is a first screen, not due diligence: it cannot confirm grid capacity, gas supply or whether land is for sale. Owner names are shown only for companies and government; for individuals it gives the parcel ID and the county office to ask. The connector code is in `connector/`.

## Website

The [siting map](https://ishaanmadhivanan.github.io/ercot-siting-screen/) shows Texas ERCOT data so you can check how close a possible site is to the infrastructure that matters. It has a large list of layers and filters, all explained under How to use in the top right.

The [site screening page](https://ishaanmadhivanan.github.io/ercot-siting-screen/product/) lets you set land and infrastructure thresholds for 12 Texas counties, see why each parcel passes or fails, and export a decision report.

![Siting map](docs/siting_map.png)

## County screen (Power BI)

The county screen ranks 195 ERCOT counties on 17 factors you can change with sliders, and shows the result as a gradient map. The report is in `powerbi/`, and how each factor is scored is in `docs/methodology.md`.

![County screen](docs/score_map.png)

## How it stays current

A GitHub Actions job checks the sources daily (interconnection queues), monthly (substations, flood maps, airports, ozone, plants) and quarterly (parcels), rebuilds what changed, and redeploys the connector and website. Every connector deploy is tested and then checked against the live server.
