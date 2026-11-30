"""Сводит сырые OCR-строки в панель district × zone × month и проверяет качество.

Каждый месяц встречается до 3 раз (в отчётах M, M+1 и M+12), поэтому
итоговое значение = консенсус по всем отчётам; расхождения помечаются.

    python3 parser/build_panel.py data/processed/prices_raw_*.csv
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path("data/processed")


def consensus(vals: pd.Series) -> tuple[float, int, float]:
    v = vals.dropna().to_numpy()
    if len(v) == 0:
        return np.nan, 0, np.nan
    # значение, с которым согласны больше всего наблюдений (±1%)
    agree = [(np.abs(v - x) <= 0.01 * x).sum() for x in v]
    best = v[int(np.argmax(agree))]
    spread = (v.max() - v.min()) / best if best else np.nan
    return float(best), int(max(agree)), float(spread)


def main(paths: list[str]) -> None:
    raw = pd.concat([pd.read_csv(p, dtype={"zone": str}) for p in paths], ignore_index=True)
    raw = raw.dropna(subset=["district"])
    raw.loc[raw.zone == "0", "zone"] = "1"  # OCR путает «1)» с «0» (Kentron 2025-07/08)
    raw.loc[raw.price_amd_m2 < 50_000, "price_amd_m2"] = np.nan  # OCR-мусор
    raw.loc[raw.price_amd_m2 > 5_000_000, "price_amd_m2"] = np.nan

    rows = []
    for (d, z, p), g in raw.groupby(["district", "zone", "period"]):
        val, n_agree, spread = consensus(g.price_amd_m2)
        rows.append({"district": d, "zone": z, "period": p, "price_amd_m2": val,
                     "n_reports": g.report.nunique(), "n_valid": int(g.price_amd_m2.notna().sum()), "n_agree": n_agree, "spread": spread})
    panel = pd.DataFrame(rows).sort_values(["district", "zone", "period"])

    # Внутренняя проверка: YoY, посчитанный из консенсуса, против YoY из отчёта
    p = panel.set_index(["district", "zone", "period"]).price_amd_m2
    cur = raw[raw.period == raw.report].copy()
    prev_period = (pd.PeriodIndex(cur.period, freq="M") - 12).astype(str)
    cur["prev"] = [p.get((d, z, pp), np.nan) for d, z, pp in zip(cur.district, cur.zone, prev_period)]
    cur["now"] = [p.get((d, z, pp), np.nan) for d, z, pp in zip(cur.district, cur.zone, cur.period)]
    cur["yoy_calc"] = (cur.now / cur.prev - 1) * 100
    cur["yoy_diff"] = (cur.yoy_calc - cur.yoy_pct_reported).abs()
    chk = cur.dropna(subset=["yoy_diff"])

    panel["quality"] = np.select(
        [panel.price_amd_m2.isna(), (panel.n_valid > 1) & (panel.n_agree == 1), panel.n_valid == 1],
        ["missing", "conflict", "single"], "confirmed")
    panel.to_csv(OUT / "prices_panel.csv", index=False)

    print("Отчётов:", raw.report.nunique(), "| месяцев в панели:", panel.period.nunique(),
          f"({panel.period.min()} … {panel.period.max()})")
    print(panel.quality.value_counts().to_string())
    print(f"YoY сверка: {len(chk)} строк, |Δ|≤0.2 п.п. у {(chk.yoy_diff <= 0.2).mean():.1%}")
    bad = panel[panel.quality == "conflict"]
    if len(bad):
        print("\nКонфликты (первые 15):")
        print(bad.head(15).to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1:])
