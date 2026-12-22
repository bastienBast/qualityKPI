-- =============================================================================
-- VENTES — quantités vendues par CAI x pays x mois
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--   :ym_debut    mois de vente minimal, AAAAMM (ex. 199001 = tout l'historique)
--
-- Pas de filtre sur la date de retour : un pneu retourné en 2016 a pu être vendu bien avant.
-- Les colonnes gardent leur nom Oracle. Le rôle de chacune pour qualikpi (date de retour, CAI…)
-- est déclaré une seule fois dans ROLES (donnees_sql.py). Mêmes champs que la page IQLE/IQLP d'ATB :
--   article   : PCP, SCULPTURE_C, SCULPTURE_L, CATEGORY_TB, BUSINESS_LINE_TB, PRODUCT_LINE_TB, TRADE_NAME_SHORT
--               (BI1_R_CAI, BI1_R_SCULPTURE)
--   pays      : COUNTRY_L, REGION_C, REGION_L, GEOGRAPHIC_AREA_C (BI1_R_COUNTRY, BI1_R_REGION, ENEN)
-- Quantité vendue = SALES_FIRST_USE_QT + SALES_REPLACE_QT + SALES_PROVISIONING_QT (somme faite par qualikpi).
-- YEAR_MONTH reste au format AAAAMM. Filtres de langue dans les jointures : rien n'est écarté.
-- =============================================================================
SELECT
    s.YEAR_MONTH,
    TRIM(s.CAI)                                   AS CAI,
    s.COUNTRY_C,
    TRIM(pa.COUNTRY_L)                            AS COUNTRY_L,
    TRIM(pa.REGION_C)                             AS REGION_C,
    TRIM(pa.REGION_L)                             AS REGION_L,
    TRIM(pa.GEOGRAPHIC_AREA_C)                    AS GEOGRAPHIC_AREA_C,
    TRIM(c.PCP)                                   AS PCP,
    TRIM(c.SCULPTURE_C)                           AS SCULPTURE_C,
    TRIM(c.SCULPTURE_L)                           AS SCULPTURE_L,
    TRIM(c.CATEGORY_TB)                           AS CATEGORY_TB,
    TRIM(c.BUSINESS_LINE_TB)                      AS BUSINESS_LINE_TB,
    TRIM(c.PRODUCT_LINE_TB)                       AS PRODUCT_LINE_TB,
    TRIM(c.TRADE_NAME_SHORT)                      AS TRADE_NAME_SHORT,
    SUM(NVL(s.SALES_FIRST_USE_QT, 0))             AS SALES_FIRST_USE_QT,
    SUM(NVL(s.SALES_REPLACE_QT, 0))               AS SALES_REPLACE_QT,
    SUM(NVL(s.SALES_PROVISIONING_QT, 0))          AS SALES_PROVISIONING_QT
FROM BI1_DM.BI1_F_SALES s
LEFT JOIN (
    -- référentiel article + libellé de sculpture : une ligne par CAI garantie (MAX)
    SELECT TRIM(ca.CAI)               AS CAI,
           MAX(ca.PCP)                AS PCP,
           MAX(ca.SCULPTURE_C)        AS SCULPTURE_C,
           MAX(sc.SCULPTURE_L)        AS SCULPTURE_L,
           MAX(ca.CATEGORY_TB)        AS CATEGORY_TB,
           MAX(ca.BUSINESS_LINE_TB)   AS BUSINESS_LINE_TB,
           MAX(ca.PRODUCT_LINE_TB)    AS PRODUCT_LINE_TB,
           MAX(ca.TRADE_NAME_SHORT)   AS TRADE_NAME_SHORT
    FROM BI1_DM.BI1_R_CAI ca
    LEFT JOIN BI1_DM.BI1_R_SCULPTURE sc
           ON sc.SCULPTURE_C = ca.SCULPTURE_C
    GROUP BY TRIM(ca.CAI)
) c ON c.CAI = TRIM(s.CAI)
LEFT JOIN (
    -- référentiel pays (langue ENEN) + sa région ; MAX : une ligne par pays garantie
    SELECT TRIM(co.COUNTRY_C)        AS COUNTRY_C,
           MAX(co.COUNTRY_L)         AS COUNTRY_L,
           MAX(co.REGION_C)          AS REGION_C,
           MAX(re.REGION_L)          AS REGION_L,
           MAX(co.GEOGRAPHIC_AREA_C) AS GEOGRAPHIC_AREA_C
    FROM BI1_DM.BI1_R_COUNTRY co
    LEFT JOIN BI1_DM.BI1_R_REGION re
           ON re.REGION_C = co.REGION_C
          AND re.LANGUAGE = 'ENEN'
    WHERE co.LANGUAGE = 'ENEN'
    GROUP BY TRIM(co.COUNTRY_C)
) pa ON pa.COUNTRY_C = TRIM(s.COUNTRY_C)
WHERE s.YEAR_MONTH >= :ym_debut
  AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
  AND s.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(s.CAI) || ',') > 0)
  AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(c.PCP) || ',') > 0)
GROUP BY s.YEAR_MONTH, TRIM(s.CAI), s.COUNTRY_C,
         TRIM(pa.COUNTRY_L), TRIM(pa.REGION_C), TRIM(pa.REGION_L), TRIM(pa.GEOGRAPHIC_AREA_C),
         TRIM(c.PCP), TRIM(c.SCULPTURE_C), TRIM(c.SCULPTURE_L), TRIM(c.CATEGORY_TB), TRIM(c.BUSINESS_LINE_TB),
         TRIM(c.PRODUCT_LINE_TB), TRIM(c.TRADE_NAME_SHORT)
