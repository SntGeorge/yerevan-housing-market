# Yerevan Housing Market 2018–2026

A monthly **district × zone** panel of apartment prices and transactions in Yerevan, built from
93 official PDF reports of the Cadastre Committee of Armenia. It covers January 2018 to September 2026.
No such long, district-level series is published in one place. The Cadastre Committee releases
one PDF per month, and the Central Bank's price index is quarterly and nationwide.

**Stack:** Python (OpenCV, Tesseract OCR, pandas) · SQLite + SQL views · Power BI

## Dashboard (Power BI)

Three pages: overview, districts & deals, dollars & affordability.
Files: [`powerbi/yerevan_housing.pbix`](powerbi/yerevan_housing.pbix) · [PDF export](powerbi/yerevan_housing.pdf)

![Overview](powerbi/overview.png)
![Districts and deals](powerbi/districts.png)
![Dollars and affordability](powerbi/affordability.png)

## Key findings

| | Jan 2018 | Sep 2026 |
|---|---|---|
| Kentron, AMD per m² | 485,000 | 994,300 (+105%) |
| Nor Nork, AMD per m² | 237,000 | 550,000 (+132%) |
| Kentron, USD per m² | 1,005 | 2,735 (+172%) |
| Kentron price ÷ average of other districts | 1.98× (Apr 2018) | 1.83× (low of the series; peak 2.20× in Oct 2023) |
| Avg. monthly sale-purchase deals in Yerevan | ~1,400–1,500 (2018–2024) | 2,355 (2026, Jan–Sep) |

1. **The centre–periphery gap is closing.** Kentron pulled away from the rest of the city until
   late 2023. In the 12 months to Sep 2026, Kentron grew +10.5% while Erebuni (+35.2%),
   Shengavit (+34.1%) and Nor Nork (+32.1%) led.
2. **Activity moved out of the centre too.** Kentron's share of all sale-purchase deals in Yerevan
   fell from 20.8% (2019) to 12.0% (2026). Nor Nork rose from 9.4% to 15.5%, and Malatia-Sebastia
   from 9.1% to 13.3%.
3. **2026 is a record year for volume.** Deals average 2,355 a month, about 60% above any year
   from 2018 to 2024.
4. **2025 was a pause.** 6 of 11 districts ended 2025 slightly negative, after the mortgage
   income-tax refund ended for new projects in Yerevan.
5. **In dollars the boom looks bigger.** The dram strengthened from 482 to 364 per USD, so
   Kentron rose +105% in AMD but +172% in USD. After inflation (CPI +29%), the gain is +58%.
6. **Wages kept up until 2024, then 2026 broke it.** An average 50 m² flat cost 6.1 years of the
   average Yerevan wage in 2018, peaked at 6.8 in 2020 and improved to 5.9 in 2024 (wages +46% in
   2021–2024). In 2026 it is back to 6.7 (using the latest published wage, 2024). In Kentron the
   same flat costs about 12.6 years of wages.

## Data quality: how the numbers were validated

Most report tables are images, so values are read with OCR. Every number is cross-checked:

- **Redundancy across reports.** Each report shows month M, M−1 and M−12, so most months appear
  in up to 3 reports. The panel keeps the value most reports agree on.
  - Prices: 4,753 of 5,346 values (89%) are confirmed by 2+ reports.
  - Deals: 1,088 of 1,236 district values (88%) are confirmed by 2+ reports.
- **Internal consistency.** The year-on-year change recomputed from extracted prices matches
  the change printed in the report for 95.7% of rows, within 0.2 percentage points.
- **Totals.** District deals must add up to the "Yerevan" total row. They match in 100% of
  months that have all districts present.
  - 12 cells were repaired, where OCR had dropped a digit (441 → 44) and exactly one fix
    reconciled the total.
  - 7 implausible values were removed rather than guessed.
  - Every row carries a `quality` flag.
- **External check.** 2025 price changes match Grant Thornton Armenia's annual review:
  Kentron −0.8% vs −1.4%, Arabkir −1.5% vs −1.75%, Shengavit −0.7% vs −0.98%.

## Data model

Star schema, available both as CSV (`data/model/`, used by Power BI) and as SQLite (`data/yerevan.db`).

| Table | Grain | Source |
|---|---|---|
| `fact_price` | district × zone × month: avg price per m², quality flag | Cadastre PDFs (OCR) |
| `fact_deals` | district × month: sale-purchase deals (all property types) | Cadastre PDFs (OCR / text layer) |
| `dim_district` | 12 districts, names in EN / RU / HY, centre flag | — |
| `dim_date` | month | — |
| `macro_monthly` | CPI index (2018-01 = 100), AMD per USD / EUR / RUB | Armstat, Central Bank of Armenia |
| `macro_annual` | average monthly wage: Armenia, Yerevan | Armstat |
| `events` | annotations: relocation waves, tax-refund change, etc. | — |

SQL views (`sql/views.sql`):

| View | What it calculates |
|---|---|
| `v_district_monthly` | month-on-month and year-on-year change per district |
| `v_price_index` | price index per district, first month = 100 |
| `v_center_gap` | Kentron price ÷ average of other districts |
| `v_district_dispersion` | coefficient of variation of prices across districts |
| `v_zone_premium` | best zone vs worst zone price within a district |
| `v_real_usd` | prices in constant 2018 AMD and in USD |
| `v_affordability` | years of average Yerevan wage for 50 m² |
| `v_deals_monthly` | deals per month, rolling 12-month total, district share of city |
| `v_deals_vs_price` | growth in deals vs growth in price, per district |

## Pipeline

```
scraper/download_cadastre.py   93 monthly PDFs (2019-01 … 2026-09)
parser/table_ocr.py            table grid detection (OpenCV) + per-cell Tesseract (eng digits, hye labels)
parser/extract_prices.py       → data/processed/prices_raw_*.csv
parser/extract_deals.py        → data/processed/deals_raw_*.csv  (text layer first, OCR fallback)
parser/build_panel.py          consensus + checks → prices_panel.csv
parser/build_deals_panel.py    consensus + total reconciliation → deals_panel.csv
scraper/download_macro.py      Armstat PxWeb API (CPI, wages) + CBA SOAP API (FX)
parser/build_model.py          → data/model/*.csv + data/yerevan.db (+ sql/views.sql)
```

To reproduce:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # + tesseract and poppler: brew install tesseract poppler
python3 scraper/download_cadastre.py
python3 parser/extract_prices.py data/cadastre/pdf data/processed/prices_raw.csv
python3 parser/extract_deals.py  data/cadastre/pdf data/processed/deals_raw.csv
python3 parser/build_panel.py data/processed/prices_raw*.csv
python3 parser/build_deals_panel.py data/processed/deals_raw*.csv
python3 scraper/download_macro.py
python3 parser/build_model.py
```

## Limitations

- **Not quality-adjusted.** Prices are the Cadastre's average price per m² for secondary-market
  apartments. If the mix of sold flats changes, the average moves too. The Central Bank's index
  uses a hedonic method and covers all of Armenia quarterly, so the two are not directly comparable.
- **Deals cover all property types**, not only apartments. Apartments are roughly 60–65% of Yerevan sale-purchase deals (61.7% in May 2019, 64.4% in Sep 2026).
- **Nork-Marash** appears in the price table only from January 2025 and is excluded from city averages.
- **Gaps:** Nubarashen has no prices for Jan–Mar 2018, so city-level measures start in April 2018. One isolated missing month (Kentron, Nov 2018) is linearly interpolated and flagged `interpolated`; isolated unconfirmed values with no neighbours (likely OCR errors) are dropped.
- **Wages are annual** and published up to 2024. Affordability for 2025–2026 uses the 2024 wage,
  so it is slightly overstated.
- **No rent data.** The Cadastre reports only the number of registered leases, not rent prices.
- **No listing-based metrics.** Time on market, discounts and rent yields need listing data;
  list.am blocks automated access, and bot protection was deliberately not bypassed.

## Sources

- Cadastre Committee of Armenia, monthly real estate market reports (cadastre.am)
- Armstat, ArmStatBank PxWeb: CPI (EF-cpi-mi1), wages (PS-eu-19)
- Central Bank of Armenia, exchange rates API (api.cba.am)
