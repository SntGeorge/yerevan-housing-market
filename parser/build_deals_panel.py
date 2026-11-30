"""Панель сделок купли-продажи «район × месяц» с консенсусом по отчётам и проверками.

    python3 parser/build_deals_panel.py data/processed/deals_raw_*.csv

Проверки:
  1) один месяц приходит из 3 отчётов (M, M+1, M+12) — берём значение, с которым согласно
     больше всего отчётов; расхождения помечаем;
  2) сумма районов должна совпадать с итоговой строкой «Ереван».
"""
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path("data/processed")


def _window(period: str, k: int = 3) -> tuple[str, str]:
    p = pd.Period(period, freq="M")
    return str(p - k), str(p + k)


def main(paths: list[str]) -> None:
    raw = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    rows = []
    for (d, p), g in raw.groupby(["district", "period"]):
        vals = g.deals.dropna().astype(int).tolist()
        if not vals:
            rows.append({"district": d, "period": p, "deals": None, "n_valid": 0, "n_agree": 0})
            continue
        val, n = Counter(vals).most_common(1)[0]
        rows.append({"district": d, "period": p, "deals": val, "n_valid": len(vals), "n_agree": n})
    panel = pd.DataFrame(rows).sort_values(["district", "period"])
    panel["quality"] = "confirmed"
    panel.loc[panel.n_valid == 1, "quality"] = "single"
    panel.loc[(panel.n_valid > 1) & (panel.n_agree == 1), "quality"] = "conflict"
    panel.loc[panel.n_valid == 0, "quality"] = "missing"

    # Исправление по итогу: OCR иногда теряет цифру (441 -> 44). Если ровно одна ячейка месяца
    # объясняет расхождение «сумма районов vs итог Еревана» как потерянную цифру — восстанавливаем.
    def dropped_digit(short: int, full: int) -> bool:
        s_, f_ = str(short), str(full)
        return len(f_) == len(s_) + 1 and any(f_[:i] + f_[i + 1:] == s_ for i in range(len(f_)))

    # Явные выбросы (в 4+ раза от медианы ±3 мес. того же района) — убираем, чтобы не врали
    pv = panel.pivot(index="period", columns="district", values="deals")
    med = pv.rolling(7, center=True, min_periods=3).median()
    ratio = (pv / med).stack()
    out = ratio[(ratio < 0.25) | (ratio > 4)].index
    for per, d in out:
        if d == "Yerevan":
            continue
        m = (panel.period == per) & (panel.district == d) & (panel.quality != "fixed_by_total")
        panel.loc[m, ["deals", "quality"]] = [np.nan, "outlier_removed"]
    print(f"Убрано выбросов: {len(out)}")

    fixed = 0
    for period, g in panel.groupby("period"):
        tot = g.loc[g.district == "Yerevan", "deals"]
        parts = g[(g.district != "Yerevan")]
        if tot.empty or pd.isna(tot.iloc[0]) or parts.deals.isna().sum() > 1:
            continue
        gap = int(tot.iloc[0]) - int(parts.deals.fillna(0).sum())
        if gap == 0:
            continue
        if parts.deals.isna().sum() == 1 and gap > 0:  # одна пустая ячейка = итог минус остальные
            if gap > 5 * max(1, parts.deals.median()):  # неправдоподобно — не трогаем
                continue
            idx = parts.index[parts.deals.isna()][0]
            panel.loc[idx, ["deals", "quality"]] = [gap, "fixed_by_total"]
            fixed += 1
            continue
        cand = [i for i, v in parts.deals.items() if gap > 0 and dropped_digit(int(v), int(v) + gap)]
        if len(cand) > 1:  # несколько кандидатов: берём того, кому исправление ближе к соседним месяцам
            def gain(i):
                d = panel.loc[i, "district"]
                near = panel[(panel.district == d) & (panel.period != period)
                             & (panel.period.between(*_window(period)))].deals.median()
                v = panel.loc[i, "deals"]
                return abs(np.log(max(v, 1) / near)) - abs(np.log((v + gap) / near))
            gains = sorted(((gain(i), i) for i in cand), reverse=True)
            cand = [gains[0][1]] if gains[0][0] > 0.5 and gains[1][0] < 0.1 else []
        if len(cand) == 1:
            panel.loc[cand[0], "deals"] += gap
            panel.loc[cand[0], "quality"] = "fixed_by_total"
            fixed += 1
    print(f"Исправлено по итогу Еревана: {fixed} ячеек")

    # Сверка: сумма районов vs итог по Еревану
    wide = panel.pivot(index="period", columns="district", values="deals")
    if "Yerevan" in wide:
        parts = wide.drop(columns="Yerevan")
        full = parts.notna().sum(axis=1) == parts.shape[1]
        diff = (parts.sum(axis=1) - wide["Yerevan"])[full & wide["Yerevan"].notna()]
        print(f"Сумма районов = итог Еревана: {(diff == 0).mean():.1%} из {len(diff)} месяцев")
        bad = diff[diff != 0]
        if len(bad):
            print("  расхождения:", bad.head(10).to_dict())
        panel.loc[panel.period.isin(bad.index) & (panel.quality == "confirmed"), "quality"] = "sum_mismatch"

    panel.to_csv(OUT / "deals_panel.csv", index=False)
    print("Отчётов:", raw.report.nunique(), "| месяцев:", panel.period.nunique(),
          f"({panel.period.min()} … {panel.period.max()})")
    print(panel.quality.value_counts().to_string())


if __name__ == "__main__":
    main(sys.argv[1:])
