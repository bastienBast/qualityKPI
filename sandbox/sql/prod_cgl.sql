-- =============================================================================
-- PRODUCTION PAR CGL — quantités produites par CAI x CGL x usine x mois (BI1_F_PROD_CGL)
--
-- Remplace BI1_F_PRODUCTION comme dénominateur des KPI CGL / matière (table cgl_production de qualikpi).
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--   :ym_debut    mois de fabrication minimal, AAAAMM
--
-- Les colonnes gardent leur nom Oracle ; leur rôle est déclaré dans ROLES (donnees_sql.py).
-- Mêmes attributs article que production.sql (BI1_R_CAI, BI1_R_SCULPTURE) : le périmètre d'un bilan
-- (CAI, SCULPTURE_C, PCP…) s'applique directement à cette table.
-- YEAR_MONTH reste au format AAAAMM. CGL_C et PLANT_C sans espaces (rapprochés des retours).
-- =============================================================================
SELECT
    p.YEAR_MONTH,
    TRIM(p.CAI)                                   AS CAI,
    TRIM(p.PLANT_C)                               AS PLANT_C,
    TRIM(p.CGL_C)                                 AS CGL_C,
    TRIM(p.LPC)                                   AS LPC,
    TRIM(p.INDUS_TYPE)                            AS INDUS_TYPE,
    TRIM(c.PCP)                                   AS PCP,
    TRIM(c.SCULPTURE_C)                           AS SCULPTURE_C,
    TRIM(c.CATEGORY_TB)                           AS CATEGORY_TB,
    TRIM(c.BUSINESS_LINE_TB)                      AS BUSINESS_LINE_TB,
    TRIM(c.PRODUCT_LINE_TB)                       AS PRODUCT_LINE_TB,
    SUM(NVL(p.PROD_QT, 0))                        AS PROD_QT
FROM BI1_DM.BI1_F_PROD_CGL p
LEFT JOIN (
    -- référentiel article : une ligne par CAI garantie (MAX)
    SELECT TRIM(ca.CAI)               AS CAI,
           MAX(ca.PCP)                AS PCP,
           MAX(ca.SCULPTURE_C)        AS SCULPTURE_C,
           MAX(ca.CATEGORY_TB)        AS CATEGORY_TB,
           MAX(ca.BUSINESS_LINE_TB)   AS BUSINESS_LINE_TB,
           MAX(ca.PRODUCT_LINE_TB)    AS PRODUCT_LINE_TB
    FROM BI1_DM.BI1_R_CAI ca
    GROUP BY TRIM(ca.CAI)
) c ON c.CAI = TRIM(p.CAI)
WHERE p.YEAR_MONTH >= :ym_debut
  AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
  AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0)
  AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(c.PCP) || ',') > 0)
GROUP BY p.YEAR_MONTH, TRIM(p.CAI), TRIM(p.PLANT_C), TRIM(p.CGL_C), TRIM(p.LPC), TRIM(p.INDUS_TYPE),
         TRIM(c.PCP), TRIM(c.SCULPTURE_C), TRIM(c.CATEGORY_TB), TRIM(c.BUSINESS_LINE_TB), TRIM(c.PRODUCT_LINE_TB)
