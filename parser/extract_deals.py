"""Число сделок купли-продажи в Ереване по административным районам (таблица 3.2.1).

Каждый отчёт за месяц M содержит три значения: M-12, M и M-1 — как и таблица цен,
поэтому один и тот же месяц подтверждается несколькими отчётами (см. build_deals_panel).

    python3 parser/extract_deals.py pdfs data/processed/deals_raw.csv [k/n]
"""
import csv
import difflib
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from extract_prices import parse_label, shift_month  # noqa: E402
from table_ocr import extract_table, find_table, find_tables, render_pages, to_number  # noqa: E402

START = "առուվաճառքի գործարքները ըստ տարիների"   # график «сделки купли-продажи по годам»
STOP = "Իրավաբանական անձանց"                      # раздел 3.4 «юридические лица»
TOTAL = "Երևան"


def page_texts(pdf: Path) -> list[str]:
    out = subprocess.run(["pdftotext", "-q", str(pdf), "-"],
                         capture_output=True, text=True).stdout
    return [" ".join(t.split()) for t in out.split("\f")]  # переносы строк внутри заголовков


def section_pages(pdf: Path) -> range:
    texts = page_texts(pdf)
    start = next((i + 1 for i, t in enumerate(texts) if START in t), None)
    if start is None:
        return range(0)
    stop = next((i + 1 for i, t in enumerate(texts) if i + 1 > start and STOP in t), start + 10)
    return range(start + 1, stop)


def label_to_district(label: str) -> str | None:
    clean = label.replace("՝", "").strip(" .,:")
    if len(clean) <= len(TOTAL) + 2 and difflib.SequenceMatcher(None, clean, TOTAL).ratio() >= 0.75:
        return "Yerevan"  # итоговая строка; OCR путает «վ» и «ն» (Երնան)
    parsed = parse_label(label)
    return parsed[0] if parsed and parsed[1] == "avg" else None


ROW = re.compile(r"^\s*(\D+?)\s+([\d,]+)\s+(\S+)\s+([\d,]+)\s+(\S+)\s+([\d,]+)\s*$")


def from_text_layer(pdf: Path, pages: range, periods: list[str]) -> list[dict]:
    """Если у страницы есть текстовый слой с таблицей — читаем его напрямую (точнее OCR)."""
    for page in pages:
        txt = subprocess.run(["pdftotext", "-q", "-layout", "-f", str(page), "-l", str(page), str(pdf), "-"],
                             capture_output=True, text=True).stdout
        rows = []
        for line in txt.splitlines():
            mt = ROW.match(line)
            if not mt:
                continue
            district = label_to_district(mt.group(1))
            if not district:
                continue
            counts = [to_number(mt.group(i)) for i in (2, 4, 6)]
            for period, v in zip(periods, counts):
                rows.append({"report": pdf.stem, "page": page, "label_raw": mt.group(1).strip(),
                             "district": district, "period": period, "deals": v, "method": "text"})
        if len({r["district"] for r in rows}) >= 11:
            return rows
    return []


def extract_report(pdf: Path) -> list[dict]:
    y, m = map(int, pdf.stem.split("-"))
    periods = [shift_month(y, m, -12), shift_month(y, m, 0), shift_month(y, m, -1)]
    pages = section_pages(pdf)
    if not pages:
        return []
    rows = from_text_layer(pdf, pages, periods)
    if rows:
        return rows
    small = render_pages(pdf, pages.start, pages.stop - 1, dpi=80)
    for page in sorted(p for p, im in small.items() if find_table(im) is not None):
        img = render_pages(pdf, page, page, dpi=250)[page]
        for t in find_tables(img):  # на странице может быть несколько таблиц
            try:
                table = extract_table(img, t=t)
            except Exception:
                continue
            rows = []
            for cells in table:
                if len(cells) < 6:
                    continue
                district = label_to_district(cells[0])
                vals = [to_number(c) for c in cells[1:6]]
                counts = [vals[0], vals[2], vals[4]]
                if not district or all(v is None for v in counts):
                    continue
                counts = [None if v is not None and (v < 0 or v > 50_000 or v != int(v)) else v
                          for v in counts]
                for period, v in zip(periods, counts):
                    rows.append({"report": pdf.stem, "page": page, "label_raw": cells[0],
                                 "district": district, "period": period, "deals": v, "method": "ocr"})
            if len({r["district"] for r in rows}) >= 8:  # нашли таблицу по районам
                return rows
    return []


def main() -> None:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    k, n = map(int, sys.argv[3].split("/")) if len(sys.argv) > 3 else (0, 1)
    dst.parent.mkdir(parents=True, exist_ok=True)
    done = {r["report"] for r in csv.DictReader(open(dst, encoding="utf-8"))} if dst.exists() else set()
    new = not dst.exists()
    with open(dst, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["report", "page", "label_raw", "district", "period", "deals", "method"])
        if new:
            w.writeheader()
        for pdf in sorted(src.glob("*.pdf")):
            y, m = map(int, pdf.stem.split("-"))
            if (y * 12 + m) % n != k or pdf.stem in done:
                continue
            rows = extract_report(pdf)
            w.writerows(rows)
            f.flush()
            print(f"{pdf.stem}: {len(rows) // 3} районов", flush=True)


if __name__ == "__main__":
    main()
