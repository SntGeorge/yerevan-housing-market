"""Собирает модель данных: CSV-звезда для Power BI + SQLite с SQL-витринами.

    python3 parser/build_model.py

Вход:  data/processed/prices_panel.csv  (build_panel.py)
       data/macro/*.csv                  (scraper/download_macro.py, необязательно)
Выход: data/model/*.csv  и  data/yerevan.db
"""
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(".")
MODEL = ROOT / "data/model"
MACRO = ROOT / "data/macro"
DB = ROOT / "data/yerevan.db"

DISTRICTS = [  # id, en, ru, hy, центр?
    ("kentron", "Kentron", "Кентрон", "Կենտրոն", 1),
    ("arabkir", "Arabkir", "Арабкир", "Արաբկիր", 0),
    ("kanaker-zeytun", "Kanaker-Zeytun", "Канакер-Зейтун", "Քանաքեռ-Զեյթուն", 0),
    ("nor-nork", "Nor Nork", "Нор-Норк", "Նոր-Նորք", 0),
    ("erebuni", "Erebuni", "Эребуни", "Էրեբունի", 0),
    ("shengavit", "Shengavit", "Шенгавит", "Շենգավիթ", 0),
    ("davtashen", "Davtashen", "Давташен", "Դավթաշեն", 0),
    ("ajapnyak", "Ajapnyak", "Аджапняк", "Աջափնյակ", 0),
    ("malatia-sebastia", "Malatia-Sebastia", "Малатия-Себастия", "Մալաթիա-Սեբաստիա", 0),
    ("avan", "Avan", "Аван", "Ավան", 0),
    ("nork-marash", "Nork-Marash", "Норк-Мараш", "Նորք-Մարաշ", 0),
    ("nubarashen", "Nubarashen", "Нубарашен", "Նուբարաշեն", 0),
]

EVENTS = [  # период, короткая подпись, пояснение
    ("2020-03", "COVID-19", "Карантин в Армении"),
    ("2020-09", "Карабахская война", "44-дневная война, сентябрь–ноябрь 2020"),
    ("2022-03", "Релоканты, волна 1", "Приток граждан РФ после 24.02.2022"),
    ("2022-09", "Мобилизация в РФ", "Вторая волна переезда"),
    ("2025-01", "Отмена возврата налога", "Возврат подоходного налога по ипотеке в Ереване не действует для новых проектов"),
    ("2026-01", "Новая волна спроса", "Рост цен по всем районам Еревана в 2026 году"),
]


def build() -> None:
    MODEL.mkdir(parents=True, exist_ok=True)

    dim_district = pd.DataFrame(DISTRICTS, columns=["district_id", "name_en", "name_ru", "name_hy", "is_center"])
    en2id = dict(zip(dim_district.name_en, dim_district.district_id))

    panel = pd.read_csv(ROOT / "data/processed/prices_panel.csv", dtype={"zone": str})
    fact = (panel.assign(district_id=panel.district.map(en2id))
                 [["district_id", "zone", "period", "price_amd_m2", "quality", "n_reports", "n_valid"]])
    assert fact.district_id.notna().all(), "неизвестный район в панели"

    # Одиночные пропуски в средней цене района (3 ячейки за 2018 год) заполняем линейной интерполяцией
    # между соседними месяцами: иначе среднее по городу «проваливается» без самого дорогого района.
    new_rows = []
    for d, g in fact[fact.zone == "avg"].groupby("district_id"):
        s_ = g.set_index("period").price_amd_m2.sort_index()
        full = pd.period_range(s_.index.min(), s_.index.max(), freq="M").astype(str)
        s_ = s_.reindex(full)  # месяца может не быть в панели совсем
        filled = s_.interpolate(limit=1, limit_area="inside")
        for per in s_.index[s_.isna() & filled.notna()]:
            new_rows.append({"district_id": d, "zone": "avg", "period": per,
                             "price_amd_m2": round(filled[per], -2), "quality": "interpolated",
                             "n_reports": 0, "n_valid": 0})
    gaps = {(r["district_id"], r["period"]) for r in new_rows}
    fact = fact[~((fact.zone == "avg") & fact[["district_id", "period"]].apply(tuple, axis=1).isin(gaps))]
    fact = pd.concat([fact, pd.DataFrame(new_rows)], ignore_index=True)

    deals_f = ROOT / "data/processed/deals_panel.csv"
    if deals_f.exists():
        dp = pd.read_csv(deals_f)
        dp = dp[dp.district != "Yerevan"]  # итог считаем суммой районов (сверено в build_deals_panel)
        fact_deals = (dp.assign(district_id=dp.district.map(en2id))
                        [["district_id", "period", "deals", "quality", "n_valid"]])
    else:
        fact_deals = pd.DataFrame(columns=["district_id", "period", "deals", "quality", "n_valid"])

    periods = pd.period_range(fact.period.min(), fact.period.max(), freq="M")
    dim_date = pd.DataFrame({"period": periods.astype(str), "date": periods.to_timestamp().date,
                             "year": periods.year, "quarter": periods.quarter, "month": periods.month})

    events = pd.DataFrame(EVENTS, columns=["period", "label", "description"])

    # --- макро (если скачано) ---
    macro_monthly = pd.DataFrame({"period": dim_date.period})
    cpi_f, fx_f, wage_f = MACRO / "cpi_mom.csv", MACRO / "fx_daily.csv", MACRO / "wages_annual.csv"
    if cpi_f.exists():
        cpi = pd.read_csv(cpi_f)
        cpi["chain"] = (cpi.cpi_mom_pct / 100).cumprod()
        base = cpi.loc[cpi.period == "2018-01", "chain"].iloc[0]
        cpi["cpi_index"] = (100 * cpi.chain / base).round(2)  # 2018-01 = 100
        macro_monthly = macro_monthly.merge(cpi[["period", "cpi_mom_pct", "cpi_index"]], how="left")
    if fx_f.exists():
        fx = pd.read_csv(fx_f)
        fx["rate"] = fx.rate_amd / pd.to_numeric(fx.amount, errors="coerce").fillna(1)
        fx["period"] = fx.date.str[:7]
        fxm = (fx.pivot_table(index="period", columns="iso", values="rate", aggfunc="mean")
                 .rename(columns=lambda c: f"{c.lower()}_amd").round(3).reset_index())
        macro_monthly = macro_monthly.merge(fxm, how="left")
    macro_annual = pd.read_csv(wage_f) if wage_f.exists() else pd.DataFrame(
        columns=["year", "wage_armenia_amd", "wage_yerevan_amd"])
    for col in ["cpi_mom_pct", "cpi_index", "usd_amd", "eur_amd", "rub_amd"]:
        if col not in macro_monthly:
            macro_monthly[col] = pd.NA

    tables = {"dim_district": dim_district, "dim_date": dim_date, "fact_price": fact, "fact_deals": fact_deals,
              "events": events, "macro_monthly": macro_monthly, "macro_annual": macro_annual}
    for name, df in tables.items():
        df.to_csv(MODEL / f"{name}.csv", index=False)

    # --- SQLite ---
    DB.unlink(missing_ok=True)
    with sqlite3.connect(DB) as con:
        for name, df in tables.items():
            df.to_sql(name, con, index=False)
        con.executescript("""
            CREATE INDEX ix_fact ON fact_price(district_id, zone, period);
            CREATE UNIQUE INDEX ux_date ON dim_date(period);
        """)
        con.executescript((ROOT / "sql/views.sql").read_text(encoding="utf-8"))
        for v in ["v_center_gap", "v_district_dispersion", "v_affordability", "v_deals_vs_price"]:
            n = con.execute(f"SELECT COUNT(*) FROM {v}").fetchone()[0]
            print(f"  {v}: {n} строк")

    print("Таблицы:", ", ".join(f"{k} ({len(v)})" for k, v in tables.items()))
    print("Макро:", "ИПЦ" if cpi_f.exists() else "—", "курсы" if fx_f.exists() else "—",
          "зарплаты" if wage_f.exists() else "—")


if __name__ == "__main__":
    build()
