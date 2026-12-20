-- =============================================================================
-- VENTES — quantités vendues par CAI x pays x mois
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--   :ym_debut    mois de vente minimal, AAAAMM (ex. 199001 = tout l'historique)
--
-- Pas de filtre sur la date de retour : un pneu retourné en 2016 a pu être vendu bien avant.
-- Alias attendus par qualikpi : period, reference, market, quantity
-- pcp et sculpture (référentiel BI1_R_CAI) servent de mailles : by='pcp', by='sculpture'.
-- country_l, region, region_l (BI1_R_COUNTRY / BI1_R_REGION, langue ENEN) : by='region' pour comparer des régions.
-- =============================================================================
SELECT
    TO_DATE(TO_CHAR(s.YEAR_MONTH), 'YYYYMM')      AS period,
    TRIM(s.CAI)                                   AS reference,
    TRIM(c.PCP)                                   AS pcp,
    TRIM(c.SCULPTURE_C)                           AS sculpture,
    s.COUNTRY_C                                   AS market,
    TRIM(pa.COUNTRY_L)                            AS country_l,
    TRIM(pa.REGION_C)                             AS region,
    TRIM(pa.REGION_L)                             AS region_l,
    SUM(NVL(s.SALES_FIRST_USE_QT, 0))             AS sales_first_use_qt,
    SUM(NVL(s.SALES_REPLACE_QT, 0))               AS sales_replace_qt,
    SUM(NVL(s.SALES_PROVISIONING_QT, 0))          AS sales_provisioning_qt,
    SUM(NVL(s.SALES_FIRST_USE_QT, 0)
      + NVL(s.SALES_REPLACE_QT, 0)
      + NVL(s.SALES_PROVISIONING_QT, 0))          AS quantity
FROM BI1_DM.BI1_F_SALES s
LEFT JOIN (
    -- référentiel article : une ligne par CAI garantie (MAX) pour ne jamais dupliquer les quantités
    SELECT TRIM(CAI) AS CAI, MAX(PCP) AS PCP, MAX(SCULPTURE_C) AS SCULPTURE_C
    FROM BI1_DM.BI1_R_CAI
    GROUP BY TRIM(CAI)
) c ON c.CAI = TRIM(s.CAI)
LEFT JOIN (
    -- référentiel pays (langue ENEN) + sa région ; MAX : une ligne par pays garantie
    SELECT TRIM(co.COUNTRY_C) AS COUNTRY_C,
           MAX(co.COUNTRY_L)  AS COUNTRY_L,
           MAX(co.REGION_C)   AS REGION_C,
           MAX(re.REGION_L)   AS REGION_L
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
GROUP BY s.YEAR_MONTH, TRIM(s.CAI), s.COUNTRY_C, TRIM(c.PCP), TRIM(c.SCULPTURE_C),
         TRIM(pa.COUNTRY_L), TRIM(pa.REGION_C), TRIM(pa.REGION_L)
