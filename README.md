# ERCOT Siting Screen

There are two components to this project: a [siting map](https://ishaanmadhivanan.github.io/ercot-siting-screen/) with Texas ERCOT data that lets you check how close a possible site is to the infrastructure that matters, and a dashboard that ranks counties against each other on metrics you set with sliders.

The siting map has a large list of layers and filters, all explained under How to use in the top right, and the county screen has 17 factors you can change to make your own county rankings and show them as a gradient map. Below are screenshots of both.

## Siting map

![Siting map](docs/siting_map.png)

## County screen (Power BI)

![County screen](docs/score_map.png)

## Power BI report: install and open

1. Install [Power BI Desktop](https://www.microsoft.com/en-us/power-platform/products/power-bi/desktop). It's free and runs on Windows 10 or 11 (also in the Microsoft Store).
2. Download `ercot_siting_screen.pbix` from the [latest release](https://github.com/ishaanmadhivanan/ercot-siting-screen/releases/latest), under **Assets**.
3. Double-click the file to open it.
4. If Power BI asks to refresh or connect to a database, click **Cancel**. The data is already saved in the file.

No Windows? See [all four pages as a PDF](docs/ercot_siting_report.pdf) with default weights.

## Updating the web map

The site is the `web/` folder: plain HTML and JavaScript plus data files, published by GitHub Pages. To refresh the data:

1. `pip install -r requirements.txt`
2. In SSMS, open `sql/05_export/30_export_web.sql`, press F5, right-click the results, choose **Save Results As**, and save as `data\processed\web_export.csv`.
3. `python scripts/web/fetch_layers.py` downloads the public map data (about 15 minutes). It skips what is already there, so to download something again, delete it from `data/raw/web/` first. If a server drops the connection, run it again.
4. `python scripts/web/build_layers.py` builds every layer except parcels.
5. `python scripts/web/build_parcels.py`, then `python scripts/web/build_parcels.py tiles`. To redo the parcels, delete `data/processed/web/parcels/` first.
6. To look at it on your own computer: `node scripts/web/serve.js web`, then open http://localhost:8765.
7. Commit and push. The site republishes itself in a few minutes.

To change how a layer looks or what its legend says, edit `web/js/layers.js`.
