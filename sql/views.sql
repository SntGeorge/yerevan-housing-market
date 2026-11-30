-- Аналитические витрины поверх звезды. Источник правды — таблицы из build_model.py.
-- SQLite 3.25+ (оконные функции).

DROP VIEW IF EXISTS v_district_monthly;
CREATE VIEW v_district_monthly AS
-- Средняя цена по району (строки zone = 'avg') + изменения м/м и г/г
SELECT f.district_id,
       d.name_ru,
       f.period,
       f.price_amd_m2,
       f.quality,
       ROUND(100.0 * (f.price_amd_m2 / LAG(f.price_amd_m2, 1)
             OVER (PARTITION BY f.district_id ORDER BY f.period) - 1), 2) AS mom_pct,
       ROUND(100.0 * (f.price_amd_m2 / LAG(f.price_amd_m2, 12)
             OVER (PARTITION BY f.district_id ORDER BY f.period) - 1), 2) AS yoy_pct
FROM fact_price f
JOIN dim_district d USING (district_id)
WHERE f.zone = 'avg';

DROP VIEW IF EXISTS v_price_index;
CREATE VIEW v_price_index AS
-- Индекс цены района, первый доступный месяц = 100 (аналог ZHVI-индекса)
SELECT district_id, name_ru, period, price_amd_m2,
       ROUND(100.0 * price_amd_m2 / FIRST_VALUE(price_amd_m2)
             OVER (PARTITION BY district_id ORDER BY period), 1) AS index_base100
FROM v_district_monthly
WHERE price_amd_m2 IS NOT NULL;

DROP VIEW IF EXISTS v_center_gap;
CREATE VIEW v_center_gap AS
-- Во сколько раз Кентрон дороже среднего по остальным районам (без Норк-Мараша: ряд с 2025-01)
WITH p AS (
  SELECT period,
         MAX(CASE WHEN district_id = 'kentron' THEN price_amd_m2 END) AS center,
         AVG(CASE WHEN district_id NOT IN ('kentron', 'nork-marash') THEN price_amd_m2 END) AS periphery,
         COUNT(CASE WHEN district_id NOT IN ('kentron', 'nork-marash') THEN price_amd_m2 END) AS n_periphery
  FROM v_district_monthly GROUP BY period)
SELECT period, center, ROUND(periphery) AS periphery, n_periphery,
       ROUND(center / periphery, 3) AS center_to_periphery
FROM p WHERE center IS NOT NULL;

DROP VIEW IF EXISTS v_district_dispersion;
CREATE VIEW v_district_dispersion AS
-- Разброс цен между районами: коэффициент вариации (σ / среднее)
SELECT period, COUNT(*) AS n_districts,
       ROUND(AVG(price_amd_m2)) AS mean_price,
       ROUND(SQRT(AVG(price_amd_m2 * price_amd_m2) - AVG(price_amd_m2) * AVG(price_amd_m2))
             / AVG(price_amd_m2), 3) AS cv
FROM v_district_monthly
WHERE price_amd_m2 IS NOT NULL AND district_id <> 'nork-marash'
GROUP BY period;

DROP VIEW IF EXISTS v_zone_premium;
CREATE VIEW v_zone_premium AS
-- Премия лучшей зоны района над худшей (зоны с меньшим номером ближе к центру)
WITH z AS (
  SELECT district_id, period, CAST(zone AS INTEGER) AS zone_n, price_amd_m2
  FROM fact_price WHERE zone <> 'avg' AND price_amd_m2 IS NOT NULL),
e AS (
  SELECT district_id, period, MIN(zone_n) AS best_zone, MAX(zone_n) AS worst_zone
  FROM z GROUP BY district_id, period HAVING COUNT(*) >= 2)
SELECT e.district_id, e.period, e.best_zone, e.worst_zone,
       b.price_amd_m2 AS best_price, w.price_amd_m2 AS worst_price,
       ROUND(b.price_amd_m2 / w.price_amd_m2, 2) AS premium_ratio
FROM e
JOIN z b ON b.district_id = e.district_id AND b.period = e.period AND b.zone_n = e.best_zone
JOIN z w ON w.district_id = e.district_id AND w.period = e.period AND w.zone_n = e.worst_zone;

DROP VIEW IF EXISTS v_real_usd;
CREATE VIEW v_real_usd AS
-- Цена в постоянных ценах (ИПЦ, 2018-01 = 100) и в долларах по среднемесячному курсу ЦБ
SELECT v.district_id, v.name_ru, v.period, v.price_amd_m2,
       ROUND(v.price_amd_m2 * 100.0 / m.cpi_index) AS price_real_amd_2018,
       ROUND(v.price_amd_m2 / m.usd_amd) AS price_usd_m2
FROM v_district_monthly v
LEFT JOIN macro_monthly m USING (period);

DROP VIEW IF EXISTS v_affordability;
CREATE VIEW v_affordability AS
-- Сколько лет средней ереванской зарплаты стоит квартира 50 м² (аналог КДЖ Циан).
-- Зарплата годовая; для лет без данных берётся последний известный год (wage_year показывает какой).
SELECT v.district_id, v.name_ru, v.period, v.price_amd_m2,
       w.year AS wage_year, w.wage_yerevan_amd,
       ROUND(v.price_amd_m2 * 50.0 / (w.wage_yerevan_amd * 12), 1) AS years_of_wage_50m2
FROM v_district_monthly v
JOIN dim_date dd USING (period)
JOIN macro_annual w
  ON w.year = (SELECT MAX(year) FROM macro_annual
               WHERE year <= dd.year AND wage_yerevan_amd IS NOT NULL);

DROP VIEW IF EXISTS v_deals_monthly;
CREATE VIEW v_deals_monthly AS
-- Сделки купли-продажи (все типы объектов) по району: месяц, скользящая сумма за 12 мес., доля района
SELECT f.district_id, d.name_ru, f.period, f.deals, f.quality,
       SUM(f.deals) OVER (PARTITION BY f.district_id ORDER BY f.period
                          ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) AS deals_12m,
       COUNT(f.deals) OVER (PARTITION BY f.district_id ORDER BY f.period
                            ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) AS months_in_12m,
       ROUND(100.0 * f.deals / SUM(f.deals) OVER (PARTITION BY f.period), 1) AS share_of_city_pct
FROM fact_deals f
JOIN dim_district d USING (district_id);

DROP VIEW IF EXISTS v_deals_vs_price;
CREATE VIEW v_deals_vs_price AS
-- Рост активности vs рост цены по району (г/г): сделки — по 12-месячной сумме, чтобы сгладить шум
SELECT dm.district_id, dm.name_ru, dm.period,
       dm.deals_12m,
       ROUND(100.0 * (1.0 * dm.deals_12m / LAG(dm.deals_12m, 12)
             OVER (PARTITION BY dm.district_id ORDER BY dm.period) - 1), 1) AS deals_12m_yoy_pct,
       p.yoy_pct AS price_yoy_pct
FROM v_deals_monthly dm
LEFT JOIN v_district_monthly p ON p.district_id = dm.district_id AND p.period = dm.period
WHERE dm.months_in_12m = 12;
