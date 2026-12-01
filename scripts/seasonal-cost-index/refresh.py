#!/usr/bin/env python3
"""Refresh the seasonal cost index from Statistics Canada table 18-10-0004-01.

Downloads the official English CSV cube (monthly, not seasonally adjusted),
keeps Canada only, and rewrites:

- data/seasonal-cost-index.csv
- the generated block in guides/data/seasonal-cost-index.html
- the generated block in embed/seasonal-cost-index.html
- the sitemap lastmod for the data page

For each series, and for each of the last five full calendar years, the
script compares a month's index with that year's average of the twelve
monthly indexes. It then averages those percents across the five years.
Nothing is filled in. A missing product, a vector mismatch, or a gap in
the five-year window stops the run and leaves the published files unchanged.

Usage (from the repository root):

    python3 scripts/seasonal-cost-index/refresh.py
    python3 scripts/seasonal-cost-index/refresh.py --zip /path/to/18100004-eng.zip
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import re
import sys
import tempfile
import urllib.request
import zipfile
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from pathlib import Path
from xml.dom import minidom

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "data" / "seasonal-cost-index.csv"
PAGE_PATH = ROOT / "guides" / "data" / "seasonal-cost-index.html"
EMBED_PATH = ROOT / "embed" / "seasonal-cost-index.html"
SITEMAP_PATH = ROOT / "sitemap.xml"

ZIP_URL = "https://www150.statcan.gc.ca/n1/tbl/csv/18100004-eng.zip"
TABLE_URL = "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1810000401"
PAGE_URL = "https://savingoptimizer.com/guides/data/seasonal-cost-index.html"
TABLE_ID = "18-10-0004-01"
GEO = "Canada"
UOM = "2002=100"
FULL_YEARS = 5
FULL_YEARS_WORDS = {5: "five"}
USER_AGENT = "SavingOptimizer seasonal-cost-index refresh (+https://savingoptimizer.com)"

# Official "Products and product groups" labels, Canada, from cube 18100004.
# expected_vector is the VECTOR in that cube. A mismatch stops the refresh.
SERIES = [
    {
        "product": "Gasoline",
        "legend": "Gasoline",
        "expected_vector": "v41691136",
        "color": "#C2410C",
        "width": 1.75,
    },
    {
        "product": "Natural gas",
        "legend": "Natural gas",
        "expected_vector": "v41691065",
        "color": "#0369A1",
        "width": 1.75,
    },
    {
        "product": "Electricity",
        "legend": "Electricity",
        "expected_vector": "v41691063",
        "color": "#A16207",
        "width": 1.75,
    },
    {
        "product": "Fuel oil and other fuels",
        "legend": "Fuel oil",
        "expected_vector": "v41691066",
        "color": "#44403C",
        "width": 1.75,
    },
    {
        "product": "Air transportation",
        "legend": "Air transportation",
        "expected_vector": "v41691151",
        "color": "#6D28D9",
        "width": 2.25,
    },
    {
        "product": "Traveller accommodation",
        "legend": "Traveller accommodation",
        "expected_vector": "v41691191",
        "color": "#0F7A4B",
        "width": 2.75,
    },
    {
        "product": "Fresh fruit",
        "legend": "Fresh fruit",
        "expected_vector": "v41691011",
        "color": "#BE185D",
        "width": 1.75,
    },
    {
        "product": "Fresh vegetables",
        "legend": "Fresh vegetables",
        "expected_vector": "v41691021",
        "color": "#0F766E",
        "width": 1.75,
    },
    {
        "product": "Clothing",
        "legend": "Clothing",
        "expected_vector": "v41691109",
        "color": "#1D4ED8",
        "width": 1.75,
    },
    {
        "product": "Toys, games (excluding video games) and hobby supplies",
        "legend": "Toys and games",
        "expected_vector": "v41713382",
        "color": "#A21CAF",
        "width": 1.75,
    },
]

MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTHS_SHORT = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

PAGE_START = "<!-- SEASONAL_BLOCK_START -->"
PAGE_END = "<!-- SEASONAL_BLOCK_END -->"
EMBED_START = "<!-- SEASONAL_EMBED_START -->"
EMBED_END = "<!-- SEASONAL_EMBED_END -->"
CREDIT = (
    'Chart by <a href="https://savingoptimizer.com/guides/data/seasonal-cost-index.html">'
    "Saving Optimizer</a>"
)


class RefreshError(Exception):
    """The published files were not changed."""


def quantize_pct(value: Decimal) -> Decimal:
    """One decimal, half away from zero. Signed zero becomes 0.0."""
    quantized = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized == 0:
        return Decimal("0.0")
    return quantized


def format_pct(value: Decimal) -> str:
    quantized = quantize_pct(value)
    if quantized > 0:
        return f"+{quantized}%"
    return f"{quantized}%"


def format_places(value: Decimal, places: str) -> str:
    quantized = value.quantize(Decimal(places), rounding=ROUND_HALF_UP)
    if places == "0.1" and quantized == 0:
        quantized = Decimal("0.0")
    return format(quantized, "f")


def display_date(day: date) -> str:
    return f"{day.day} {MONTHS_SHORT[day.month - 1]} {day.year}"


def month_long(year: int, month: int) -> str:
    return f"{MONTHS[month - 1]} {year}"


def join_names(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + " and " + names[-1]


def download_zip(destination: Path) -> None:
    request = urllib.request.Request(ZIP_URL, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = response.read()
    except Exception as exc:  # noqa: BLE001 — report any transport failure and stop
        raise RefreshError(f"Could not download {ZIP_URL}: {exc}") from exc
    if len(payload) < 5_000_000:
        raise RefreshError(
            f"Download was only {len(payload)} bytes. Refusing to treat that as the CPI cube."
        )
    destination.write_bytes(payload)


def load_series(zip_path: Path) -> tuple[dict[str, dict[str, Decimal]], dict[str, str], str]:
    wanted = {item["product"]: item for item in SERIES}
    values: dict[str, dict[str, Decimal]] = {name: {} for name in wanted}
    vectors: dict[str, str] = {}
    try:
        archive = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise RefreshError(f"{zip_path} is not a valid zip file: {exc}") from exc
    latest_any = ""
    with archive:
        members = [
            name
            for name in archive.namelist()
            if name.endswith("18100004.csv") and "MetaData" not in name
        ]
        if len(members) != 1:
            raise RefreshError(f"Expected one 18100004.csv in the cube zip, found {members!r}.")
        with archive.open(members[0]) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
            required = {
                "REF_DATE",
                "GEO",
                "Products and product groups",
                "UOM",
                "VECTOR",
                "VALUE",
            }
            if reader.fieldnames is None or not required.issubset(set(reader.fieldnames)):
                raise RefreshError(f"Unexpected CSV columns: {reader.fieldnames!r}")
            for row in reader:
                product = row["Products and product groups"]
                if product not in wanted or row["GEO"] != GEO:
                    continue
                if row["UOM"] != UOM:
                    raise RefreshError(f"{product} has UOM {row['UOM']!r}, expected {UOM}.")
                vector = row["VECTOR"].strip()
                if product in vectors and vectors[product] != vector:
                    raise RefreshError(f"{product} has more than one vector id.")
                vectors[product] = vector
                ref = row["REF_DATE"].strip()
                if ref > latest_any:
                    latest_any = ref
                raw_value = row["VALUE"].strip()
                if not raw_value:
                    continue
                try:
                    parsed = Decimal(raw_value)
                except Exception as exc:  # noqa: BLE001
                    raise RefreshError(
                        f"Unreadable index for {product} {ref}: {raw_value!r}"
                    ) from exc
                if ref in values[product] and values[product][ref] != parsed:
                    raise RefreshError(f"{product} {ref} has two different index values.")
                values[product][ref] = parsed
    for item in SERIES:
        product = item["product"]
        if not values[product]:
            raise RefreshError(
                f"No Canada rows for {product!r}. Drop the series only after checking the cube; "
                "this refresh stops instead of skipping a series that was expected."
            )
        found = vectors.get(product, "")
        if found != item["expected_vector"]:
            raise RefreshError(
                f"{product} vector is {found or '(missing)'}, expected {item['expected_vector']}."
            )
    if not latest_any:
        raise RefreshError("The cube had no Canada rows for the seasonal series.")
    return values, vectors, latest_any


def full_year_window(latest: str) -> tuple[int, int]:
    year_text, month_text = latest.split("-")
    year = int(year_text)
    month = int(month_text)
    end_year = year if month == 12 else year - 1
    start_year = end_year - (FULL_YEARS - 1)
    if start_year < 1914:
        raise RefreshError(f"Not enough history for {FULL_YEARS} full years ending {end_year}.")
    return start_year, end_year


def require_window(values: dict[str, dict[str, Decimal]], start_year: int, end_year: int) -> None:
    missing = []
    for item in SERIES:
        product = item["product"]
        for year in range(start_year, end_year + 1):
            for month in range(1, 13):
                ref = f"{year}-{month:02d}"
                if ref not in values[product]:
                    missing.append(f"{product} {ref}")
    if missing:
        preview = "; ".join(missing[:8])
        raise RefreshError(
            f"Refusing to fill a gap in {start_year}–{end_year}: {preview}"
        )


def year_average(indexes: list[Decimal]) -> Decimal:
    if len(indexes) != 12:
        raise RefreshError(f"A year average needs 12 months, got {len(indexes)}.")
    return sum(indexes, Decimal(0)) / Decimal(12)


def seasonal_rows(
    values: dict[str, dict[str, Decimal]], start_year: int, end_year: int
) -> dict[str, dict[int, dict[str, Decimal]]]:
    """Per product, per calendar month: unrounded mean percent and the displayed rounding.

    yearly[month] is the list of unrounded percents, one per year, in year order.
    """
    built: dict[str, dict[int, dict[str, Decimal]]] = {}
    for item in SERIES:
        product = item["product"]
        yearly: dict[int, list[Decimal]] = {month: [] for month in range(1, 13)}
        for year in range(start_year, end_year + 1):
            indexes = [values[product][f"{year}-{month:02d}"] for month in range(1, 13)]
            average = year_average(indexes)
            if average == 0:
                raise RefreshError(f"{product} {year} has an annual average of 0.")
            for month in range(1, 13):
                percent = (indexes[month - 1] / average - Decimal(1)) * Decimal(100)
                yearly[month].append(percent)
        product_rows: dict[int, dict[str, Decimal]] = {}
        for month in range(1, 13):
            mean = sum(yearly[month], Decimal(0)) / Decimal(len(yearly[month]))
            product_rows[month] = {"mean": mean, "shown": quantize_pct(mean)}
        residue = sum((product_rows[month]["mean"] for month in range(1, 13)), Decimal(0))
        if abs(residue) > Decimal("0.0000001"):
            raise RefreshError(
                f"{product} seasonal percents sum to {residue}, expected about 0 before rounding."
            )
        built[product] = product_rows
    return built


def extremes(shown: dict[int, Decimal]) -> tuple[list[int], list[int]]:
    low = min(shown.values())
    high = max(shown.values())
    if low == high:
        return [], []
    cheap = [month for month in range(1, 13) if shown[month] == low]
    pricey = [month for month in range(1, 13) if shown[month] == high]
    return cheap, pricey


# Strength of the heatmap tint. Kept light so #111827 text stays readable.
HEAT_STRENGTH = 0.62


def heat_bg(value: Decimal, max_abs: Decimal) -> str:
    if value == 0 or max_abs == 0:
        return "#FFFFFF"
    ratio = float(abs(value) / max_abs)
    strength = min(ratio, 1) * HEAT_STRENGTH
    if value < 0:
        target = (15, 122, 75)
    else:
        target = (194, 65, 12)
    channels = []
    for _index, channel in enumerate(target):
        mixed = round(255 + (channel - 255) * strength)
        channels.append(max(0, min(255, mixed)))
    return f"#{channels[0]:02X}{channels[1]:02X}{channels[2]:02X}"


def summary_sentence(item: dict, shown: dict[int, Decimal]) -> str:
    cheap, pricey = extremes(shown)
    name = item["product"]
    vector = item["expected_vector"]
    if not cheap:
        flat = format_pct(shown[1])
        return (
            f"{name}, vector {vector}: every month rounds to {flat} versus the year's average."
        )
    cheap_text = join_names([MONTHS[month - 1] for month in cheap])
    pricey_text = join_names([MONTHS[month - 1] for month in pricey])
    both = "both " if len(cheap) > 1 else ""
    both_high = "both " if len(pricey) > 1 else ""
    return (
        f"{name}, vector {vector}: cheapest in {cheap_text} "
        f"({both}{format_pct(shown[cheap[0]])} versus the year's average). "
        f"Priciest in {pricey_text} ({both_high}{format_pct(shown[pricey[0]])})."
    )


def widest_sentence(seasonal: dict[str, dict[int, dict[str, Decimal]]]) -> str:
    spans = []
    for item in SERIES:
        shown = {month: seasonal[item["product"]][month]["shown"] for month in range(1, 13)}
        cheap, pricey = extremes(shown)
        if not cheap:
            continue
        span = shown[pricey[0]] - shown[cheap[0]]
        spans.append((span, item, shown, cheap, pricey))
    if not spans:
        raise RefreshError("Every series rounded to a flat year. Refusing to invent a gap.")
    spans.sort(key=lambda item: item[0], reverse=True)
    top = spans[0][0]
    winners = [item for item in spans if item[0] == top]
    sentences = []
    for _span, item, shown, cheap, pricey in winners:
        cheap_text = join_names([MONTHS[month - 1] for month in cheap])
        pricey_text = join_names([MONTHS[month - 1] for month in pricey])
        sentences.append(
            f"{item['product']} runs from {format_pct(shown[cheap[0]])} in {cheap_text} "
            f"to {format_pct(shown[pricey[0]])} in {pricey_text}"
        )
    if len(sentences) == 1:
        return sentences[0] + ". That is the widest gap in this set, using the rounded figures."
    return (
        "Tied for the widest gap in this set, using the rounded figures: "
        + "; ".join(sentences)
        + "."
    )


def takeaways_html(
    seasonal: dict[str, dict[int, dict[str, Decimal]]],
    start_year: int,
    end_year: int,
    latest: str,
) -> str:
    latest_year, latest_month = (int(part) for part in latest.split("-"))
    period = (
        f"Average of {month_long(start_year, 1)} to {month_long(end_year, 12)}, "
        f"the last {FULL_YEARS_WORDS.get(FULL_YEARS, str(FULL_YEARS))} full calendar years in this release. "
        f"The latest month published for these series is {month_long(latest_year, latest_month)}, "
        "so the incomplete year is not in the average. Canada, table 18-10-0004-01, "
        "not seasonally adjusted, index 2002=100."
    )
    bullets = [
        period,
        widest_sentence(seasonal),
        "A negative percent is below that series' own yearly average. It is not a sale price, "
        "not a household bill, and not a forecast.",
    ]
    items = "".join(f"<li>{html.escape(bullet)}</li>" for bullet in bullets)
    return f'<div class="takeaways"><h2>Key takeaways</h2><ul>{items}</ul></div>'


def summary_html(seasonal: dict[str, dict[int, dict[str, Decimal]]]) -> str:
    items = []
    for item in SERIES:
        shown = {month: seasonal[item["product"]][month]["shown"] for month in range(1, 13)}
        items.append(f"<li>{html.escape(summary_sentence(item, shown))}</li>")
    return (
        "<h2>Cheapest month and priciest month</h2>"
        "<p>Cheapest and priciest use the one-decimal figure in the table. "
        "When two months show the same percent, both are named.</p>"
        '<ul class="seasonal-summary">'
        + "".join(items)
        + "</ul>"
    )


def heatmap_html(
    seasonal: dict[str, dict[int, dict[str, Decimal]]], start_year: int, end_year: int
) -> str:
    shown_values = [
        seasonal[item["product"]][month]["shown"]
        for item in SERIES
        for month in range(1, 13)
    ]
    max_abs = max((abs(value) for value in shown_values), default=Decimal(0))
    header = "".join(
        f'<th scope="col">{MONTHS_SHORT[month - 1]}</th>' for month in range(1, 13)
    )
    body = []
    for item in SERIES:
        shown = {month: seasonal[item["product"]][month]["shown"] for month in range(1, 13)}
        cheap, pricey = extremes(shown)
        cells = []
        for month in range(1, 13):
            role = ""
            if month in cheap:
                role = "low"
            elif month in pricey:
                role = "high"
            value = shown[month]
            bg = heat_bg(value, max_abs)
            extra = ""
            css = ""
            if role == "low":
                css = ' class="heat-low"'
                extra = '<span class="sr-only">, cheapest month</span>'
            elif role == "high":
                css = ' class="heat-high"'
                extra = '<span class="sr-only">, priciest month</span>'
            cells.append(
                f'<td{css} style="background:{bg}">{html.escape(format_pct(value))}{extra}</td>'
            )
        label = (
            html.escape(item["product"])
            + '<span class="heat-vector">'
            + html.escape(item["expected_vector"])
            + "</span>"
        )
        body.append(f'<tr><th scope="row">{label}</th>{"".join(cells)}</tr>')
    low_bg = heat_bg(-max_abs, max_abs) if max_abs else "#FFFFFF"
    high_bg = heat_bg(max_abs, max_abs) if max_abs else "#FFFFFF"
    caption = (
        f"Average percent versus each year's own average, Canada, "
        f"{month_long(start_year, 1)} to {month_long(end_year, 12)}. "
        "Green is below the year's average. Orange is above. "
        "Bold cells are the cheapest and priciest month in that row, at one decimal."
    )
    key = (
        '<p class="heat-key">'
        f'<span class="heat-swatch" style="background:{low_bg}"></span>Below the year\'s average '
        '<span class="heat-swatch" style="background:#FFFFFF"></span>Near the average '
        f'<span class="heat-swatch" style="background:{high_bg}"></span>Above the year\'s average. '
        "The number in the cell is the figure. Colour only repeats the sign."
        "</p>"
    )
    return (
        '<div class="table-wrap heat-scroll"><table class="heat-table"><caption>'
        + html.escape(caption)
        + '</caption><thead><tr><th scope="col">Component</th>'
        + header
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
        + key
    )


def chart_svg(seasonal: dict[str, dict[int, dict[str, Decimal]]], *, compact: bool) -> str:
    width = 640 if compact else 720
    height = 300 if compact else 380
    left = 48
    right = 16
    top = 16
    bottom = 36
    plot_w = width - left - right
    plot_h = height - top - bottom
    flat = [
        seasonal[item["product"]][month]["shown"]
        for item in SERIES
        for month in range(1, 13)
    ]
    low = min(flat)
    high = max(flat)
    span = high - low
    step = Decimal(5) if span > 16 else Decimal(2) if span > 8 else Decimal(1)
    # Decimal // rounds toward zero, so a negative low needs an extra step of padding.
    y_min = (low // step) * step
    if y_min >= low:
        y_min -= step
    y_max = ((high + step - Decimal("0.1")) // step) * step
    if y_max <= high:
        y_max += step
    if y_min > 0:
        y_min = Decimal(0)
    if y_max < 0:
        y_max = Decimal(0)

    def x_at(index: int) -> float:
        return left + plot_w * (index / 11)

    def y_at(level: Decimal) -> float:
        ratio = (level - y_min) / (y_max - y_min)
        return top + plot_h * (1 - float(ratio))

    def tick_label(level: Decimal) -> str:
        if level == int(level):
            return str(int(level))
        return format_places(level, "0.1")

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'role="img" aria-labelledby="seasonal-chart-title seasonal-chart-desc">',
        '<title id="seasonal-chart-title">Seasonal cost index by calendar month, Canada</title>',
        '<desc id="seasonal-chart-desc">'
        + html.escape(
            "Line chart of the average percent above or below each year's own average, "
            "by calendar month, for ten Consumer Price Index series. "
            "The heat-map table lists every plotted percent."
        )
        + "</desc>",
    ]
    tick = y_min
    while tick <= y_max:
        y = y_at(tick)
        stroke = "#111827" if tick == 0 else "#E5E7EB"
        weight = "1.25" if tick == 0 else "1"
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" '
            f'stroke="{stroke}" stroke-width="{weight}"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" '
            'font-size="12" font-family="Inter, system-ui, sans-serif" fill="#6B7280">'
            f"{html.escape(tick_label(tick))}</text>"
        )
        tick += step
    for index, label in enumerate(MONTHS_SHORT):
        anchor = "start" if index == 0 else "end" if index == 11 else "middle"
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{height - 10}" text-anchor="{anchor}" '
            'font-size="11" font-family="Inter, system-ui, sans-serif" fill="#6B7280">'
            f"{label}</text>"
        )
    for item in SERIES:
        points = " ".join(
            f"{x_at(month - 1):.1f},{y_at(seasonal[item['product']][month]['shown']):.1f}"
            for month in range(1, 13)
        )
        parts.append(
            f'<polyline fill="none" stroke="{item["color"]}" stroke-width="{item["width"]}" '
            f'stroke-linejoin="round" stroke-linecap="round" points="{points}"/>'
        )
    parts.append("</svg>")
    svg = "".join(parts)
    minidom.parseString(svg.encode("utf-8"))
    return svg


def legend_html() -> str:
    items = []
    for item in SERIES:
        items.append(
            '<li><span class="cpi-swatch" style="background:'
            + item["color"]
            + '"></span>'
            + html.escape(item["legend"])
            + "</li>"
        )
    return '<ul class="cpi-legend">' + "".join(items) + "</ul>"


def worked_html(
    values: dict[str, dict[str, Decimal]],
    seasonal: dict[str, dict[int, dict[str, Decimal]]],
    start_year: int,
    end_year: int,
) -> str:
    product = "Gasoline"
    if product not in seasonal:
        return ""
    month = 1
    rows = []
    for year in range(start_year, end_year + 1):
        indexes = [values[product][f"{year}-{cursor:02d}"] for cursor in range(1, 13)]
        average = year_average(indexes)
        january = indexes[0]
        percent = (january / average - Decimal(1)) * Decimal(100)
        rows.append(
            "<tr><th scope=\"row\">"
            + str(year)
            + "</th><td>"
            + format_places(january, "0.1")
            + "</td><td>"
            + format_places(percent, "0.000001")
            + "</td></tr>"
        )
    mean = seasonal[product][month]["mean"]
    shown = seasonal[product][month]["shown"]
    intro = (
        "January is one cell in the gasoline row. For each year, the percent is "
        "January's index divided by the average of that year's twelve monthly gasoline indexes, "
        "minus 1, times 100. The yearly percent is printed to 6 decimal places, matching "
        "pct_vs_year_average in the CSV. The heatmap cell is the average of those "
        "full-precision percents, then rounded half up to one decimal. "
        "It is not the average of percents that were already rounded to one decimal."
    )
    closing = (
        f"The average of the full-precision January percents is {format_places(mean, '0.000001')}, "
        f"which rounds half up to {format_pct(shown)}. That is the January gasoline cell."
    )
    return (
        "<h2>Gasoline in January, from the published indexes</h2>"
        f"<p>{html.escape(intro)}</p>"
        + '<div class="table-wrap"><table><caption>'
        + html.escape(
            "Gasoline, Canada, January index (2002=100) and the percent versus that year's average. "
            f"{start_year} to {end_year}."
        )
        + "</caption><thead><tr>"
        + '<th scope="col">Year</th>'
        + '<th scope="col">January index</th>'
        + '<th scope="col">Percent vs that year\'s average</th>'
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        + f"<p>{html.escape(closing)}</p>"
    )


def source_line(retrieved: date, start_year: int, end_year: int, latest: str) -> str:
    latest_year, latest_month = (int(part) for part in latest.split("-"))
    return (
        '<p class="cpi-source">Source: Statistics Canada, '
        f'<a href="{TABLE_URL}">Table {TABLE_ID}</a>, '
        "Consumer Price Index, monthly, not seasonally adjusted, Canada, "
        f"retrieved {html.escape(display_date(retrieved))}. "
        f"Seasonal averages use {month_long(start_year, 1)} to {month_long(end_year, 12)}. "
        f"The cube's latest month for these series is {month_long(latest_year, latest_month)}.</p>"
    )


def tracker_block(
    values: dict[str, dict[str, Decimal]],
    seasonal: dict[str, dict[int, dict[str, Decimal]]],
    start_year: int,
    end_year: int,
    latest: str,
    retrieved: date,
) -> str:
    low = min(
        seasonal[item["product"]][month]["shown"] for item in SERIES for month in range(1, 13)
    )
    high = max(
        seasonal[item["product"]][month]["shown"] for item in SERIES for month in range(1, 13)
    )
    chart_note = (
        f"Each line is that series' row in the table, plotted at the one-decimal figure. "
        f"The zero line is the year's average. The scale runs from {format_pct(low)} to "
        f"{format_pct(high)}. Series with a small gap sit close to zero. "
        "Fuel oil on the chart is the series Fuel oil and other fuels. "
        "Toys and games is Toys, games (excluding video games) and hobby supplies."
    )
    return "\n".join(
        [
            takeaways_html(seasonal, start_year, end_year, latest),
            summary_html(seasonal),
            f"<h2>Heat map, {html.escape(str(start_year))} to {html.escape(str(end_year))}</h2>",
            "<p>Each cell is that calendar month's average percent versus the same year's average. "
            "Read across a row to compare months. Read down a column to compare series in one month.</p>",
            heatmap_html(seasonal, start_year, end_year),
            "<h2>The same figures as a chart</h2>",
            f"<p>{html.escape(chart_note)}</p>",
            '<figure class="article-figure">',
            chart_svg(seasonal, compact=False),
            "<figcaption>Percent versus each year's own average, averaged across "
            + html.escape(f"{start_year} to {end_year}")
            + ". Zero is the year's average. Plotted values match the table.</figcaption>",
            "</figure>",
            legend_html(),
            worked_html(values, seasonal, start_year, end_year),
            source_line(retrieved, start_year, end_year, latest),
            '<p>The processed file is <a href="/data/seasonal-cost-index.csv">seasonal-cost-index.csv</a>. '
            "Month rows are the published indexes used here, that year's 12-month average, and the "
            "month's percent versus that average. Seasonal rows are the five-year average. "
            "seasonal_average_pct is the figure in the table.</p>",
        ]
    )


def embed_block(
    seasonal: dict[str, dict[int, dict[str, Decimal]]],
    start_year: int,
    end_year: int,
    latest: str,
    retrieved: date,
) -> str:
    return "\n".join(
        [
            "<p class=\"embed-latest\"><strong>"
            + html.escape(widest_sentence(seasonal))
            + "</strong> "
            + html.escape(
                f"{month_long(start_year, 1)} to {month_long(end_year, 12)}, Canada, not seasonally adjusted."
            )
            + "</p>",
            heatmap_html(seasonal, start_year, end_year),
            '<figure class="article-figure">',
            chart_svg(seasonal, compact=True),
            "<figcaption>Percent versus each year's average. Zero is that average. "
            + html.escape(f"{start_year} to {end_year}.")
            + "</figcaption>",
            "</figure>",
            legend_html(),
            source_line(retrieved, start_year, end_year, latest),
        ]
    )


def csv_text(
    values: dict[str, dict[str, Decimal]],
    vectors: dict[str, str],
    seasonal: dict[str, dict[int, dict[str, Decimal]]],
    start_year: int,
    end_year: int,
) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "row_type",
            "ref_date",
            "calendar_month",
            "month_name",
            "year",
            "geo",
            "seasonal_adjustment",
            "table_id",
            "product",
            "vector",
            "uom",
            "index_2002",
            "year_annual_average",
            "pct_vs_year_average",
            "period_start_year",
            "period_end_year",
            "seasonal_average_unrounded",
            "seasonal_average_pct",
        ]
    )
    for item in SERIES:
        product = item["product"]
        for year in range(start_year, end_year + 1):
            indexes = [values[product][f"{year}-{month:02d}"] for month in range(1, 13)]
            average = year_average(indexes)
            for month in range(1, 13):
                index = indexes[month - 1]
                percent = (index / average - Decimal(1)) * Decimal(100)
                writer.writerow(
                    [
                        "month",
                        f"{year}-{month:02d}",
                        month,
                        MONTHS[month - 1],
                        year,
                        GEO,
                        "not seasonally adjusted",
                        TABLE_ID,
                        product,
                        vectors[product],
                        UOM,
                        format_places(index, "0.1"),
                        format_places(average, "0.000001"),
                        format_places(percent, "0.000001"),
                        start_year,
                        end_year,
                        "",
                        "",
                    ]
                )
        for month in range(1, 13):
            row = seasonal[product][month]
            writer.writerow(
                [
                    "seasonal_average",
                    "",
                    month,
                    MONTHS[month - 1],
                    "",
                    GEO,
                    "not seasonally adjusted",
                    TABLE_ID,
                    product,
                    vectors[product],
                    UOM,
                    "",
                    "",
                    "",
                    start_year,
                    end_year,
                    format_places(row["mean"], "0.000001"),
                    format_places(row["shown"], "0.1"),
                ]
            )
    return buffer.getvalue()


def verify_csv_text(text: str, seasonal: dict[str, dict[int, dict[str, Decimal]]]) -> None:
    """Recompute the heatmap from the monthly indexes in the CSV text."""
    reader = csv.DictReader(io.StringIO(text))
    months: dict[tuple[str, int], list[Decimal]] = {}
    published: dict[tuple[str, int], Decimal] = {}
    for row in reader:
        product = row["product"]
        month = int(row["calendar_month"])
        if row["row_type"] == "month":
            months.setdefault((product, int(row["year"])), []).append(Decimal(row["index_2002"]))
        elif row["row_type"] == "seasonal_average":
            published[(product, month)] = Decimal(row["seasonal_average_pct"])
        else:
            raise RefreshError(f"Unexpected row_type {row['row_type']!r}.")
    for item in SERIES:
        product = item["product"]
        years = sorted({year for (name, year) in months if name == product})
        if len(years) != FULL_YEARS:
            raise RefreshError(f"{product} CSV has {len(years)} years, expected {FULL_YEARS}.")
        yearly: dict[int, list[Decimal]] = {month: [] for month in range(1, 13)}
        for year in years:
            indexes = months[(product, year)]
            if len(indexes) != 12:
                raise RefreshError(f"{product} {year} has {len(indexes)} monthly indexes in the CSV.")
            average = year_average(indexes)
            for month in range(1, 13):
                yearly[month].append((indexes[month - 1] / average - Decimal(1)) * Decimal(100))
        for month in range(1, 13):
            mean = sum(yearly[month], Decimal(0)) / Decimal(len(yearly[month]))
            shown = quantize_pct(mean)
            if shown != seasonal[product][month]["shown"]:
                raise RefreshError(f"CSV recompute mismatch for {product} month {month}.")
            if published[(product, month)] != shown:
                raise RefreshError(
                    f"CSV seasonal_average_pct for {product} month {month} is "
                    f"{published[(product, month)]}, expected {shown}."
                )
            from_printed = quantize_pct(
                sum(
                    (value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP) for value in yearly[month]),
                    Decimal(0),
                )
                / Decimal(len(yearly[month]))
            )
            if from_printed != shown:
                raise RefreshError(
                    f"Six-decimal yearly percents do not reproduce {product} month {month}."
                )


def verify_page_figures(block: str, seasonal: dict[str, dict[int, dict[str, Decimal]]]) -> None:
    for item in SERIES:
        for month in range(1, 13):
            label = format_pct(seasonal[item["product"]][month]["shown"])
            if label not in block:
                raise RefreshError(f"Generated page is missing {item['product']} {label}.")
        if item["expected_vector"] not in block:
            raise RefreshError(f"Generated page is missing vector {item['expected_vector']}.")


def replace_block(page: str, start: str, end: str, block: str) -> str:
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    replacement = start + "\n" + block.strip() + "\n" + end
    updated, count = pattern.subn(replacement, page, count=1)
    if count != 1:
        raise RefreshError(f"Expected exactly one {start} block.")
    return updated


def replace_dates(page: str, retrieved: date) -> str:
    iso = retrieved.isoformat()
    visible = display_date(retrieved)

    def time_repl(_match: re.Match[str]) -> str:
        return f'<time id="seasonal-updated" datetime="{iso}">{visible}</time>'

    updated, time_count = re.subn(
        r'<time id="seasonal-updated" datetime="[^"]*">[^<]*</time>',
        time_repl,
        page,
        count=1,
    )
    updated, meta_count = re.subn(
        r'<meta name="article:modified_time" content="[^"]*"',
        f'<meta name="article:modified_time" content="{iso}"',
        updated,
        count=1,
    )
    updated, json_count = re.subn(
        r'"dateModified"\s*:\s*"[^"]*"',
        f'"dateModified": "{iso}"',
        updated,
        count=1,
    )
    if time_count != 1 or meta_count != 1 or json_count != 1:
        raise RefreshError(
            "Expected one seasonal-updated time, one article:modified_time, and one dateModified."
        )
    if f"as of <time id=\"seasonal-updated\" datetime=\"{iso}\">" not in updated:
        raise RefreshError('The visible date stamp must read "as of [date]".')
    return updated


def update_sitemap(retrieved: date) -> None:
    text = SITEMAP_PATH.read_text(encoding="utf-8")
    if "embed/seasonal-cost-index.html" in text:
        raise RefreshError("Embed URL is in sitemap.xml. Remove it before refreshing.")
    line = (
        f"  <url><loc>{PAGE_URL}</loc><lastmod>{retrieved.isoformat()}</lastmod>"
        "<changefreq>monthly</changefreq><priority>0.85</priority></url>"
    )
    pattern = re.compile(
        r"  <url><loc>"
        + re.escape(PAGE_URL)
        + r"</loc><lastmod>\d{4}-\d{2}-\d{2}</lastmod><changefreq>monthly</changefreq><priority>0\.85</priority></url>"
    )
    if pattern.search(text):
        text, count = pattern.subn(line, text, count=1)
        if count != 1:
            raise RefreshError("Could not update the seasonal cost index sitemap entry.")
    else:
        grocery = re.compile(
            r"  <url><loc>https://savingoptimizer.com/guides/data/grocery-price-tracker\.html</loc>"
            r"<lastmod>\d{4}-\d{2}-\d{2}</lastmod><changefreq>monthly</changefreq><priority>0\.85</priority></url>\n"
        )
        if not grocery.search(text):
            raise RefreshError("Could not find the grocery tracker sitemap entry to insert after.")
        text, count = grocery.subn(lambda match: match.group(0) + line + "\n", text, count=1)
        if count != 1:
            raise RefreshError("Could not insert the seasonal cost index sitemap entry.")
    if "embed/seasonal-cost-index.html" in text:
        raise RefreshError("Refusing to write a sitemap that lists the embed page.")
    SITEMAP_PATH.write_text(text, encoding="utf-8")


def write_outputs(
    csv_body: str,
    page_block: str,
    embed_block_text: str,
    retrieved: date,
) -> None:
    page = PAGE_PATH.read_text(encoding="utf-8")
    embed = EMBED_PATH.read_text(encoding="utf-8")
    page = replace_block(page, PAGE_START, PAGE_END, page_block)
    page = replace_dates(page, retrieved)
    embed = replace_block(embed, EMBED_START, EMBED_END, embed_block_text)
    embed = replace_dates(embed, retrieved)
    if "noindex" not in embed:
        raise RefreshError("Embed page is missing noindex. Refusing to write it.")
    if CREDIT not in embed:
        raise RefreshError('Embed page is missing the "Saving Optimizer" credit link.')
    if re.search(r">Seasonal cost index</a>", embed):
        raise RefreshError("Embed credit must not use a keyword anchor.")
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    CSV_PATH.write_text(csv_body, encoding="utf-8")
    PAGE_PATH.write_text(page, encoding="utf-8")
    EMBED_PATH.write_text(embed, encoding="utf-8")
    update_sitemap(retrieved)


def _check_rounding() -> None:
    checks = (
        (Decimal("1.25"), Decimal("1.3")),
        (Decimal("-1.25"), Decimal("-1.3")),
        (Decimal("-0.04"), Decimal("0.0")),
        (Decimal("2.04"), Decimal("2.0")),
        (Decimal("-6.84"), Decimal("-6.8")),
        (Decimal("-6.85"), Decimal("-6.9")),
    )
    for raw, expected in checks:
        got = quantize_pct(raw)
        if got != expected:
            raise RefreshError(f"Rounding check failed: {raw} -> {got}, expected {expected}")
    if format_pct(Decimal("-0.04")) != "0.0%":
        raise RefreshError("Signed zero should display as 0.0%.")
    if format_pct(Decimal("2.04")) != "+2.0%":
        raise RefreshError("Positive percents should keep the plus sign.")
    if format_pct(Decimal("-6.8")) != "-6.8%":
        raise RefreshError("Negative percents should keep the minus sign.")


def _check_synthetic_season() -> None:
    """One year, repeated: January 110, every other month 100. No StatCan figures."""
    indexes = [Decimal(110)] + [Decimal(100)] * 11
    average = year_average(indexes)
    january = (indexes[0] / average - Decimal(1)) * Decimal(100)
    february = (indexes[1] / average - Decimal(1)) * Decimal(100)
    if quantize_pct(january) != Decimal("9.1"):
        raise RefreshError(f"Synthetic January percent rounded to {quantize_pct(january)}.")
    if quantize_pct(february) != Decimal("-0.8"):
        raise RefreshError(f"Synthetic February percent rounded to {quantize_pct(february)}.")
    mean = sum([january] * 5, Decimal(0)) / Decimal(5)
    if quantize_pct(mean) != Decimal("9.1"):
        raise RefreshError("Averaging identical years changed the synthetic result.")


def _check_date_replacement() -> None:
    sample = (
        'as of <time id="seasonal-updated" datetime="2020-01-01">1 Jan 2020</time>'
        '<meta name="article:modified_time" content="2020-01-01"'
        '"dateModified": "2020-01-01"'
    )
    updated = replace_dates(sample, date(2026, 12, 1))
    if 'as of <time id="seasonal-updated" datetime="2026-12-01">1 Dec 2026</time>' not in updated:
        raise RefreshError(f"Date replacement broke the time element: {updated}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--zip",
        type=Path,
        help="Use an already downloaded 18100004-eng.zip instead of fetching it.",
    )
    parser.add_argument(
        "--retrieved",
        help="Retrieval date (YYYY-MM-DD). Defaults to today. Used for the source line and sitemap.",
    )
    args = parser.parse_args()
    _check_rounding()
    _check_synthetic_season()
    _check_date_replacement()
    retrieved = date.fromisoformat(args.retrieved) if args.retrieved else date.today()
    try:
        if args.zip:
            if not args.zip.is_file():
                raise RefreshError(f"Zip not found: {args.zip}")
            values, vectors, latest = load_series(args.zip)
        else:
            with tempfile.TemporaryDirectory(prefix="seasonal-cost-") as temporary:
                zip_path = Path(temporary) / "18100004-eng.zip"
                download_zip(zip_path)
                values, vectors, latest = load_series(zip_path)
        start_year, end_year = full_year_window(latest)
        require_window(values, start_year, end_year)
        seasonal = seasonal_rows(values, start_year, end_year)
        csv_body = csv_text(values, vectors, seasonal, start_year, end_year)
        verify_csv_text(csv_body, seasonal)
        page_block = tracker_block(values, seasonal, start_year, end_year, latest, retrieved)
        embed_block_text = embed_block(seasonal, start_year, end_year, latest, retrieved)
        verify_page_figures(page_block, seasonal)
        verify_page_figures(embed_block_text, seasonal)
        write_outputs(csv_body, page_block, embed_block_text, retrieved)
    except RefreshError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Latest month in the cube: {latest}")
    print(f"Full years: {start_year} to {end_year}")
    print(f"Retrieved: {retrieved.isoformat()}")
    print(f"CSV -> {CSV_PATH.relative_to(ROOT)}")
    for item in SERIES:
        shown = {month: seasonal[item["product"]][month]["shown"] for month in range(1, 13)}
        print(f"  {summary_sentence(item, shown)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
