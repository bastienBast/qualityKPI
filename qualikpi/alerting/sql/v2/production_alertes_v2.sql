-- Production pour les alertes v2 par USINE (COHORTE, PROJECTION_USINE) : quantité produite par CAI x usine x
-- trimestre de fabrication (FAB_Q = AAAA * 10 + trimestre). Quantité = RUNNING_PROD_QT + INDUS_TESTING_PROD_QT,
-- comme la page IQLP d'ATB. CATEGORY_TB / PRODUCT_LINE_TB : référence des CAI sans cluster.
-- Bind : :ym_debut (AAAAMM)
SELECT TRIM(p.CAI)                                                      AS CAI,
       TRIM(p.PLANT_C)                                                  AS PLANT_C,
       c.CATEGORY_TB,
       c.PRODUCT_LINE_TB,
       FLOOR(p.YEAR_MONTH / 100) * 10 + CEIL(MOD(p.YEAR_MONTH, 100) / 3) AS FAB_Q,
       SUM(NVL(p.RUNNING_PROD_QT, 0) + NVL(p.INDUS_TESTING_PROD_QT, 0)) AS QTY
FROM {schema}.BI1_F_PRODUCTION p
INNER JOIN (SELECT TRIM(CAI) AS CAI, MAX(PRODUCT_LINE_TB) AS PRODUCT_LINE_TB, MAX(CATEGORY_TB) AS CATEGORY_TB
            FROM {schema}.BI1_R_CAI GROUP BY TRIM(CAI)) c
        ON c.CAI = TRIM(p.CAI)
WHERE p.YEAR_MONTH >= :ym_debut
  AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
  AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
GROUP BY TRIM(p.CAI), TRIM(p.PLANT_C), c.CATEGORY_TB, c.PRODUCT_LINE_TB,
         FLOOR(p.YEAR_MONTH / 100) * 10 + CEIL(MOD(p.YEAR_MONTH, 100) / 3)
