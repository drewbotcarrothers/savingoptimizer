# Seasonal cost index refresh

The seasonal cost index is built from Statistics Canada table **18-10-0004-01** (Consumer Price Index, monthly, not seasonally adjusted). The page does not contain typed-in index values. `refresh.py` downloads the official English cube and rewrites the CSV, the generated blocks on the data page and the embed, and the sitemap `lastmod` for the data page.

Published files:

| File | URL |
| --- | --- |
| `data/seasonal-cost-index.csv` | https://savingoptimizer.com/data/seasonal-cost-index.csv |
| `guides/data/seasonal-cost-index.html` | https://savingoptimizer.com/guides/data/seasonal-cost-index.html |
| `embed/seasonal-cost-index.html` | https://savingoptimizer.com/embed/seasonal-cost-index.html |

The embed page is `noindex` and is not listed in `sitemap.xml`. The script stops if that URL shows up in the sitemap. The credit link text on the embed is exactly `Saving Optimizer`.

## Series

Canada only, index 2002=100. The product label and vector id are the ones in the cube. The script stops if a vector does not match.

| Product | Vector |
| --- | --- |
| Gasoline | v41691136 |
| Natural gas | v41691065 |
| Electricity | v41691063 |
| Fuel oil and other fuels | v41691066 |
| Air transportation | v41691151 |
| Traveller accommodation | v41691191 |
| Fresh fruit | v41691011 |
| Fresh vegetables | v41691021 |
| Clothing | v41691109 |
| Toys, games (excluding video games) and hobby supplies | v41713382 |

## Method

Use the last five **full** calendar years. If the cube’s latest month is not December, the current year is left out.

For each series and each of those years:

1. The year’s average is the arithmetic mean of the twelve monthly indexes.
2. A month’s percent is `(index ÷ year’s average − 1) × 100`.

The seasonal figure is the arithmetic mean of those five percents, then rounded half up to one decimal (ties move away from zero). Yearly percents are not rounded before that average. A missing month stops the script. It does not interpolate.

`seasonal_average_pct` in the CSV is the figure on the page. `pct_vs_year_average` is the unrounded yearly percent, printed to 6 decimal places. Recomputing from the `index_2002` column must match the page. The script checks that before it writes.

Air transportation: the cube’s series note says price movements from April 2020 to July 2021 were imputed, with an August 2021 adjustment. A cube note also lists air transportation among indexes imputed through November 2021 and in January and February 2022. The page uses the published indexes and says so. Do not replace those months with an estimate.

## Monthly run

From the repository root, after Statistics Canada publishes a December CPI (that is when a new full year can enter):

```bash
python3 scripts/seasonal-cost-index/refresh.py
```

That downloads `https://www150.statcan.gc.ca/n1/tbl/csv/18100004-eng.zip`. If the download fails, or a series is missing, the script exits non-zero and does not replace the published CSV or HTML.

To rebuild from a cube zip you already have (same checks, no download):

```bash
python3 scripts/seasonal-cost-index/refresh.py --zip /path/to/18100004-eng.zip
```

`--retrieved YYYY-MM-DD` sets the “as of” date, the source line, and the sitemap `lastmod`. The default is the day you run the script.

Commit `data/seasonal-cost-index.csv`, both HTML files, and `sitemap.xml` together. The source line should read:

`Source: Statistics Canada, Table 18-10-0004-01, Consumer Price Index, monthly, not seasonally adjusted, Canada, retrieved <date>.`

The October 2026 reference month was in the Statistics Canada release of 16 Nov 2026. The first build of this page retrieved the cube on 1 Dec 2026 and averaged January 2021 to December 2025.
