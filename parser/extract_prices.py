"""Извлекает таблицу «цена 1 м² по районам и зонам Еревана» из ежемесячных отчётов Кадастра.

Для каждого отчёта:
  1. ищет страницы с таблицей из 6 колонок (метка + 5 значений);
  2. распознаёт ячейки (table_ocr.py) и оставляет строки с районами Еревана;
  3. раскладывает в длинный формат: одна строка = район × зона × месяц цены.

В каждом отчёте за месяц M есть цены за M-12, M и M-1 — один и тот же месяц
встречается в трёх разных отчётах, это используется для проверки (validate.py).

Запуск: python parser/extract_prices.py data/cadastre/pdf data/processed/prices_raw.csv
"""
from __future__ import annotations

import csv
import difflib
import re
import subprocess
import sys
from pathlib import Path

from table_ocr import extract_table, find_table, render_pages, to_number

DISTRICTS = {
    "Կենտրոն": "Kentron", "Արաբկիր": "Arabkir", "Քանաքեռ-Զեյթուն": "Kanaker-Zeytun",
    "Նոր-Նորք": "Nor Nork", "Էրեբունի": "Erebuni", "Շենգավիթ": "Shengavit",
    "Դավթաշեն": "Davtashen", "Աջափնյակ": "Ajapnyak", "Մալաթիա-Սեբաստիա": "Malatia-Sebastia",
    "Ավան": "Avan", "Նորք-Մարաշ": "Nork-Marash", "Նուբարաշեն": "Nubarashen",
}
_KEYS = list(DISTRICTS)


def parse_label(label: str) -> tuple[str, str] | None:
    """'Արաբկիր (Գոտի 5)' -> ('Arabkir', '5'); 'Կենտրոն միջին' -> ('Kentron', 'avg')."""
    if not label:
        return None
    lab = label.replace("Ջ", "Զ").replace("—", "-").replace("–", "-")
    name = re.split(r"[\(]|միջին|\d", lab)[0].strip(" .,-")
    name = re.sub(r"\s*-\s*", "-", name)
    match = difflib.get_close_matches(name, [k.replace("Ջ", "Զ") for k in _KEYS], n=1, cutoff=0.6)
    if not match:
        return None
    district = DISTRICTS[_KEYS[[k.replace("Ջ", "Զ") for k in _KEYS].index(match[0])]]
    if "միջին" in lab:
        return district, "avg"
    zone = re.search(r"(\d{1,2})", lab)
    return district, zone.group(1) if zone else "avg"


def page_count(pdf: Path) -> int:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    return int(re.search(r"Pages:\s+(\d+)", out).group(1))


def shift_month(y: int, m: int, delta: int) -> str:
    t = y * 12 + (m - 1) + delta
    return f"{t // 12}-{t % 12 + 1:02d}"


def extract_report(pdf: Path) -> list[dict]:
    y, m = map(int, pdf.stem.split("-"))
    periods = [shift_month(y, m, -12), shift_month(y, m, 0), shift_month(y, m, -1)]
    n = page_count(pdf)
    # 1) быстрый проход на низком разрешении: где вообще есть таблицы из 6 колонок
    small = render_pages(pdf, 25, min(n, 70), dpi=80)
    candidates = sorted(p for p, im in small.items() if find_table(im) is not None)
    rows_out, started, misses = [], False, 0
    for page in candidates:
        img = render_pages(pdf, page, page, dpi=250)[page]
        found = 0
        try:
            table = extract_table(img)
        except Exception as e:  # битая страница не должна ронять весь прогон
            print(f"  {pdf.stem} p{page}: {e.__class__.__name__}", flush=True)
            table = []
        for cells in table:
            if len(cells) < 6:
                continue
            parsed = parse_label(cells[0])
            vals = [to_number(c) for c in cells[1:6]]
            prices = [v for v in (vals[0], vals[2], vals[4]) if v is not None]
            if not parsed or not prices or max(prices) < 50_000:
                continue
            found += 1
            district, zone = parsed
            for i, (period, price) in enumerate(((periods[0], vals[0]), (periods[1], vals[2]),
                                                 (periods[2], vals[4]))):
                rows_out.append({
                    "report": pdf.stem, "page": page, "label_raw": cells[0],
                    "district": district, "zone": zone, "period": period,
                    "price_amd_m2": price,
                    "yoy_pct_reported": vals[1] if i == 1 else None,
                    "mom_pct_reported": vals[3] if i == 1 else None,
                })
        if found:
            started, misses = True, 0
        elif started:
            misses += 1
            if misses >= 1:
                break
    return rows_out


def main() -> None:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if dst.exists():
        done = {r["report"] for r in csv.DictReader(open(dst, encoding="utf-8"))}
    fields = ["report", "page", "label_raw", "district", "zone", "period", "price_amd_m2",
              "yoy_pct_reported", "mom_pct_reported"]
    new_file = not dst.exists()
    with open(dst, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new_file:
            w.writeheader()
        k, n = (map(int, sys.argv[3].split("/")) if len(sys.argv) > 3 else (0, 1))
        for pdf in sorted(src.glob("*.pdf")):
            y, m = map(int, pdf.stem.split("-"))
            if (y * 12 + m) % n != k or pdf.stem in done:
                continue
            rows = extract_report(pdf)
            w.writerows(rows)
            f.flush()
            print(f"{pdf.stem}: {len(rows) // 3} строк таблицы", flush=True)


if __name__ == "__main__":
    main()
