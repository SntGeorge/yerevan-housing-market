"""Скачивает ежемесячные отчёты Кадастрового комитета РА (2019–2026) в data/cadastre/pdf/.

Список отчётов (год, месяц, id файла) лежит в data/cadastre/monthly_index.csv —
собран со страницы https://cadastre.gov.am/շուկայի-վերլուծություն
Уже скачанные файлы пропускаются, между загрузками пауза 2 секунды.

Запуск: python scraper/download_cadastre.py [--from-year 2022]
"""
import argparse
import csv
import time
from pathlib import Path

import requests

BASE = "https://cadastre.gov.am/api/assets/"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-year", type=int, default=2019)
    args = ap.parse_args()

    out_dir = Path("data/cadastre/pdf")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open("data/cadastre/monthly_index.csv", encoding="utf-8")))
    rows = [r for r in rows if int(r["year"]) >= args.from_year]

    s = requests.Session()
    for r in rows:
        path = out_dir / f"{r['year']}-{int(r['month']):02d}.pdf"
        if path.exists() and path.stat().st_size > 10_000:
            continue
        resp = s.get(BASE + r["asset_id"], timeout=120)
        if resp.status_code != 200 or not resp.content.startswith(b"%PDF"):
            print(f"! {path.name}: HTTP {resp.status_code}, не PDF — пропускаю")
            continue
        path.write_bytes(resp.content)
        print(f"{path.name}: {len(resp.content) / 1e6:.1f} МБ")
        time.sleep(2)


if __name__ == "__main__":
    main()
