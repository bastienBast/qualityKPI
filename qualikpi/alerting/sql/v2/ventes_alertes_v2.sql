-- Ventes pour les alertes v2 (FUNNEL, PROJECTION) : quantité vendue par CAI x zone x mois.
-- Quantité = premières montes + remplacement + provisioning (BI1_F_SALES), comme la page IQLE d'ATB.
-- PRODUCT_LINE_TB / CATEGORY_TB : zone « # » des lignes AV AG GC et référence des CAI sans cluster.
-- Binds : :ym_debut (AAAAMM), :langue (FRFR)
SELECT TRIM(s.CAI)                     AS CAI,
       pays.GEOGRAPHIC_AREA_C,
       c.PRODUCT_LINE_TB,
       c.CATEGORY_TB,
       s.YEAR_MONTH,
       SUM(NVL(s.SALES_FIRST_USE_QT, 0) + NVL(s.SALES_REPLACE_QT, 0) + NVL(s.SALES_PROVISIONING_QT, 0)) AS QTY
FROM {schema}.BI1_F_SALES s
INNER JOIN (SELECT TRIM(CAI) AS CAI, MAX(PRODUCT_LINE_TB) AS PRODUCT_LINE_TB, MAX(CATEGORY_TB) AS CATEGORY_TB
            FROM {schema}.BI1_R_CAI GROUP BY TRIM(CAI)) c
        ON c.CAI = TRIM(s.CAI)
INNER JOIN {schema}.BI1_R_COUNTRY pays
        ON pays.COUNTRY_C = s.COUNTRY_C
       AND pays.LANGUAGE = :langue
WHERE s.YEAR_MONTH >= :ym_debut
  AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
GROUP BY TRIM(s.CAI), pays.GEOGRAPHIC_AREA_C, c.PRODUCT_LINE_TB, c.CATEGORY_TB, s.YEAR_MONTH
