"""Распознавание таблиц цен из отчётов Кадастра (в большинстве PDF у таблиц нет текстового слоя).

1. Находим таблицу: контур сетки шириной на всю страницу, в котором есть
   n_cols+1 вертикальных линий почти на всю высоту (столбики диаграмм так не выглядят).
2. Строки ищем по проекции текста, а не по линиям: в части отчётов горизонтальные
   линии есть не у каждой строки.
3. Каждую ячейку распознаём отдельно: первую колонку — по-армянски, остальные — как числа.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np
import pytesseract

TESSDATA = str(Path(__file__).resolve().parent.parent / "tessdata")


def render_pages(pdf: Path, first: int, last: int, dpi: int) -> dict[int, np.ndarray]:
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["pdftoppm", "-f", str(first), "-l", str(last), "-r", str(dpi),
                        "-gray", "-png", str(pdf), str(Path(td) / "p")], check=True)
        out = {}
        for png in Path(td).glob("p-*.png"):
            out[int(png.stem.split("-")[-1])] = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE)
        return out


def render_page(pdf: Path, page: int, dpi: int = 250) -> np.ndarray:
    return render_pages(pdf, page, page, dpi)[page]


def _masks(img: np.ndarray):
    binary = cv2.adaptiveThreshold(255 - img, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                   cv2.THRESH_BINARY, 15, -2)
    h, w = binary.shape
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(10, int(w * 0.05)), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(5, int(h * 0.012))))
    return cv2.morphologyEx(binary, cv2.MORPH_OPEN, hk), cv2.morphologyEx(binary, cv2.MORPH_OPEN, vk)


def _group(xs: np.ndarray, offset: int) -> list[int]:
    out, cur = [], []
    for i in xs:
        if cur and i - cur[-1] > 3:
            out.append(offset + int(np.mean(cur)))
            cur = []
        cur.append(i)
    if cur:
        out.append(offset + int(np.mean(cur)))
    return out


def find_tables(img: np.ndarray, n_cols: int = 6) -> list:
    """Все подходящие таблицы страницы сверху вниз: [(границы колонок, y0, y1), ...]."""
    hmask, vmask = _masks(img)
    h, w = img.shape
    grid = cv2.dilate(hmask | vmask, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < w * 0.6 or bh < h * 0.04:
            continue
        coverage = (vmask[y:y + bh, x:x + bw] > 0).sum(axis=0) / bh
        cols = _group(np.where(coverage > 0.6)[0], x)
        if len(cols) >= n_cols + 1:
            if len(cols) > n_cols + 1:
                cols = [cols[0]] + cols[-n_cols:]
            out.append((cols, y, y + bh))
    return sorted(out, key=lambda t: t[1])


def find_table(img: np.ndarray, n_cols: int = 6):
    """(границы колонок, y0, y1) самой высокой подходящей таблицы или None."""
    hmask, vmask = _masks(img)
    h, w = img.shape
    grid = cv2.dilate(hmask | vmask, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < w * 0.6 or bh < h * 0.04:
            continue
        coverage = (vmask[y:y + bh, x:x + bw] > 0).sum(axis=0) / bh
        cols = _group(np.where(coverage > 0.6)[0], x)
        if len(cols) >= n_cols + 1 and (best is None or bh > best[2] - best[1]):
            best = (cols, y, y + bh)
    if best is None:
        return None
    cols, y0, y1 = best
    if len(cols) > n_cols + 1:
        cols = [cols[0]] + cols[-n_cols:]
    return cols, y0, y1


def text_rows(img: np.ndarray, x0: int, x1: int, y0: int, y1: int) -> list[tuple[int, int]]:
    region = img[y0:y1, x0:x1]
    if region.size == 0 or x1 - x0 < 10:
        return []
    ink = (region < 140).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(10, (x1 - x0) // 3), 1))
    ink = ink & (1 - cv2.morphologyEx(ink, cv2.MORPH_OPEN, k))       # без горизонтальных линий
    on = ink.sum(axis=1) > 2
    bands, start = [], None
    for i, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start > 8:
                bands.append((y0 + start, y0 + i))
            start = None
    return bands


def ocr_cell(img: np.ndarray, numeric: bool) -> str:
    if img.size == 0 or img.min() > 200:
        return ""
    cell = cv2.copyMakeBorder(img, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    if numeric:
        cfg = f"--tessdata-dir {TESSDATA} --psm 7 -c tessedit_char_whitelist=0123456789,.%-NA/"
        return pytesseract.image_to_string(cell, lang="eng", config=cfg).strip()
    return pytesseract.image_to_string(cell, lang="hye", config=f"--tessdata-dir {TESSDATA} --psm 7").strip()


def extract_table(img: np.ndarray, n_cols: int = 6, t=None) -> list[list[str]]:
    t = t or find_table(img, n_cols)
    if t is None:
        return []
    cols, y0, y1 = t
    if len(cols) < n_cols + 1:
        return []
    m = 6
    # строки определяем по колонке «текущий месяц» (3-я колонка значений)
    bands = text_rows(img, cols[3] + m, cols[4] - m, y0, y1)
    out = []
    for r0, r1 in bands:
        r0, r1 = max(0, r0 - 6), r1 + 6
        cells = []
        for j, (c0, c1) in enumerate(zip(cols[:-1], cols[1:])):
            cells.append(ocr_cell(img[r0:r1, c0 + m:c1 - m], numeric=j > 0))
        out.append(cells)
    return out


def to_number(s: str) -> float | None:
    s = s.replace(" ", "")
    if not s or "N" in s:
        return None
    if s.endswith("%"):
        try:
            return float(s[:-1].replace(",", "."))
        except ValueError:
            return None
    digits = re.sub(r"[^\d]", "", s)
    return float(digits) if digits else None
