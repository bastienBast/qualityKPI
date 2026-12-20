-- =============================================================================
-- PRODUCTION — quantités produites par CAI x usine x mois
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--   :ym_debut    mois de fabrication minimal, AAAAMM (ex. 199001 = tout l'historique)
--
-- Pas de filtre sur la date de retour : un pneu retourné en 2016 a pu être fabriqué bien avant.
-- Alias attendus par qualikpi : prod_date, reference, site, quantity
-- pcp et sculpture (référentiel BI1_R_CAI) servent de mailles : by='pcp', by='sculpture'.
-- =============================================================================
SELECT
    TO_DATE(TO_CHAR(p.YEAR_MONTH), 'YYYYMM')      AS prod_date,
    TRIM(p.CAI)                                   AS reference,
    TRIM(c.PCP)                                   AS pcp,
    TRIM(c.SCULPTURE_C)                           AS sculpture,
    p.PLANT_C                                     AS site,
    SUM(NVL(p.RUNNING_PROD_QT, 0))                AS running_prod_qt,
    SUM(NVL(p.INDUS_TESTING_PROD_QT, 0))          AS indus_testing_prod_qt,
    SUM(NVL(p.RUNNING_PROD_QT, 0)
      + NVL(p.INDUS_TESTING_PROD_QT, 0))          AS quantity
FROM BI1_DM.BI1_F_PRODUCTION p
LEFT JOIN (
    -- référentiel article : une ligne par CAI garantie (MAX) pour ne jamais dupliquer les quantités
    SELECT TRIM(CAI) AS CAI, MAX(PCP) AS PCP, MAX(SCULPTURE_C) AS SCULPTURE_C
    FROM BI1_DM.BI1_R_CAI
    GROUP BY TRIM(CAI)
) c ON c.CAI = TRIM(p.CAI)
WHERE p.YEAR_MONTH >= :ym_debut
  AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
  AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0)
  AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(c.PCP) || ',') > 0)
GROUP BY p.YEAR_MONTH, TRIM(p.CAI), p.PLANT_C, TRIM(c.PCP), TRIM(c.SCULPTURE_C)
