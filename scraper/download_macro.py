"""Макроданные для анализа доступности и реальных цен.

Источники (официальные открытые API):
  * Armstat PxWeb  — ИПЦ к предыдущему месяцу (EF-cpi-mi1.px)
                     и среднемесячная номинальная зарплата (PS-eu-19-*.px)
  * ЦБ Армении     — дневные курсы USD/EUR/RUB (SOAP ExchangeRatesByDateRangeByISO)

Только стандартная библиотека. Запуск из корня проекта:
    python3 scraper/download_macro.py
Результат: data/macro/cpi_mom.csv, data/macro/wages_annual.csv, data/macro/fx_daily.csv
(+ сырые ответы в data/macro/raw/ для проверки).
"""
import csv
import json
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

OUT = Path("data/macro")
RAW = OUT / "raw"
UA = {"User-Agent": "yerevan-housing-research/1.0 (portfolio project)"}
PX = "https://statbank.armstat.am/api/v1/en/ArmStatBank/"
CPI_PATH = "1 Econnomy and finance/12 Consumer Prices/1.2.1 Monthly indicators/EF-cpi-mi1.px"
WAGE_DIR = "2 Population and social processes/23 Employment and unemployment/"
START_YEAR = 2017


def http(url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def px_url(path: str) -> str:
    return PX + urllib.parse.quote(path)


def px_query(path: str, selection: dict[str, list[str]]) -> dict:
    body = {"query": [{"code": c, "selection": {"filter": "item", "values": v}}
                      for c, v in selection.items()],
            "response": {"format": "json"}}
    raw = http(px_url(path), json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(raw.decode("utf-8-sig"))


def meta(path: str) -> dict:
    return json.loads(http(px_url(path)).decode("utf-8-sig"))


def var(m: dict, code: str) -> dict:
    return next(v for v in m["variables"] if v["code"] == code)


# ---------- ИПЦ ----------
def download_cpi() -> None:
    m = meta(CPI_PATH)
    months, years = var(m, "months"), var(m, "years")
    yrs = [v for v, t in zip(years["values"], years["valueTexts"]) if int(t[:4]) >= START_YEAR]
    res = px_query(CPI_PATH, {"months": months["values"], "years": yrs})
    (RAW / "cpi_mom.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    mtext = dict(zip(months["values"], range(1, 13)))
    ytext = dict(zip(years["values"], years["valueTexts"]))
    rows = []
    for d in res["data"]:
        k = dict(zip([c["code"] for c in res["columns"] if c["type"] != "c"], d["key"]))
        v = d["values"][0]
        if v in ("", ".", "..", "-"):
            continue
        rows.append({"period": f"{ytext[k['years']][:4]}-{mtext[k['months']]:02d}",
                     "cpi_mom_pct": float(v)})  # ИПЦ к пред. месяцу, % (напр. 100.4)
    rows.sort(key=lambda r: r["period"])
    write(OUT / "cpi_mom.csv", rows)


# ---------- Зарплаты ----------
def download_wages() -> None:
    tables = json.loads(http(px_url(WAGE_DIR)).decode("utf-8-sig"))
    cand = sorted(t["id"] for t in tables if t["id"].startswith("PS-eu-19-"))
    path = WAGE_DIR + cand[-1]  # самая свежая версия таблицы
    m = meta(path)
    ind, years = var(m, "indicators"), var(m, "years")
    want = {}
    for v, t in zip(ind["values"], ind["valueTexts"]):
        t0 = " ".join(t.split())
        if t0 == "Average Monthly Nominal Wages, AMD":
            want[v] = "wage_armenia_amd"
        elif t0.endswith("by RA Marzes and Yerevan - Yerevan") and "Sectors" not in t0:
            want[v] = "wage_yerevan_amd"
    res = px_query(path, {"indicators": list(want), "years": years["values"]})
    (RAW / "wages.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    ytext = dict(zip(years["values"], years["valueTexts"]))
    by_year: dict[str, dict] = {}
    for d in res["data"]:
        k = dict(zip([c["code"] for c in res["columns"] if c["type"] != "c"], d["key"]))
        # «2018***» = год с новой методологией: звёздочки убираем; при дубле
        # («2017» и «2017***») побеждает более поздняя в списке, т.е. новая методология
        y = ytext[k["years"]].rstrip("*")
        if not y.isdigit() or int(y) < START_YEAR:
            continue
        v = d["values"][0]
        if v in ("", ".", "..", "-"):
            continue
        by_year.setdefault(y, {"year": int(y)})[want[k["indicators"]]] = float(v)
    write(OUT / "wages_annual.csv", sorted(by_year.values(), key=lambda r: r["year"]),
          fields=["year", "wage_armenia_amd", "wage_yerevan_amd"])
    print(f"  таблица зарплат: {cand[-1]}")


# ---------- Курсы ЦБ ----------
SOAP = """<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body>
    <ExchangeRatesByDateRangeByISO xmlns="http://www.cba.am/">
      <ISOCodes>{iso}</ISOCodes><DateFrom>{d0}T00:00:00</DateFrom><DateTo>{d1}T00:00:00</DateTo>
    </ExchangeRatesByDateRangeByISO>
  </soap:Body>
</soap:Envelope>"""


def download_fx() -> None:
    rows = []
    for y in range(START_YEAR, date.today().year + 1):
        d1 = min(date(y, 12, 31), date.today())
        body = SOAP.format(iso="USD,EUR,RUB", d0=f"{y}-01-01", d1=d1.isoformat()).encode()
        raw = http("https://api.cba.am/exchangerates.asmx", body, {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": '"http://www.cba.am/ExchangeRatesByDateRangeByISO"'})
        (RAW / f"fx_{y}.xml").write_bytes(raw)
        root = ET.fromstring(raw)
        # строки DataSet: элементы, у которых есть дочерние ISO и Rate (имена тегов без namespace)
        for el in root.iter():
            kids = {c.tag.split("}")[-1]: (c.text or "").strip() for c in el}
            if "ISO" in kids and "Rate" in kids:
                dt = next((kids[k] for k in kids if "Date" in k), "")
                rows.append({"date": dt[:10], "iso": kids["ISO"],
                             "rate_amd": float(kids["Rate"]), "amount": kids.get("Amount", "1")})
        print(f"  курсы {y}: {len(rows)} строк накоплено")
        time.sleep(1)
    if not rows:
        raise SystemExit("ЦБ вернул ответ без строк — пришли мне data/macro/raw/fx_*.xml")
    write(OUT / "fx_daily.csv", sorted(rows, key=lambda r: (r["date"], r["iso"])))


def write(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    fields = fields or list(rows[0])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"  {path}: {len(rows)} строк")


if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    for name, fn in [("ИПЦ", download_cpi), ("Зарплаты", download_wages), ("Курсы", download_fx)]:
        print(name)
        try:
            fn()
        except Exception as e:  # один источник не должен ронять остальные
            print(f"  ОШИБКА {name}: {e!r}")
