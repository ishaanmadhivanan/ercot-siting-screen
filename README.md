# ERCOT Siting Screen

## Site screening workspace

Open the [Texas screening workspace](https://ishaanmadhivanan.github.io/ercot-siting-screen/product/).
Choose a profile, adjust thresholds, review missing evidence and export a decision report.
The pilot covers 12 counties and parcels of 100+ gross acres. Mapped proximity does not establish firm power.

For a local preview, run `node scripts/build_product_site.mjs` and open `web/product/index.html`.
The generated screening page stays local until the Pages workflow builds it.

### Connector delivery

Run `npm --prefix connector test` and `node connector/test/deployment.mjs` locally.
GitHub Actions runs connector checks on pull requests and pushes to main.
The Deploy connector workflow runs after relevant changes to main or on manual dispatch.
Configure `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` as Actions secrets and
`CONNECTOR_URL` as an Actions variable containing the Worker HTTPS origin.
The deployment verifies health, the commit SHA, MCP discovery and a sample decision response.
Use `node scripts/verify_connector.mjs https://YOUR-WORKER.workers.dev` for a manual check.

The Worker serves public data without application authentication. Keep private evidence out
of requests. Add authentication, tenant isolation and request limits before accepting private data.

There are two components to this project: a [siting map](https://ishaanmadhivanan.github.io/ercot-siting-screen/) with Texas ERCOT data that lets you check how close a possible site is to the infrastructure that matters, and a dashboard that ranks counties against each other on metrics you set with sliders.

The siting map has a large list of layers and filters, all explained under How to use in the top right, and the county screen has 17 factors you can change to make your own county rankings and show them as a gradient map. Below are screenshots of both.

## Siting map

![Siting map](docs/siting_map.png)

## County screen (Power BI)

![County screen](docs/score_map.png)

