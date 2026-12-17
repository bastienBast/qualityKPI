-- =============================================================================
-- VENTES — quantités vendues par CAI x pays x mois
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :ym_debut    mois de vente minimal, AAAAMM (ex. 199001 = tout l'historique)
--
-- Pas de filtre sur la date de retour : un pneu retourné en 2016 a pu être vendu bien avant.
-- Alias attendus par qualikpi : period, reference, market, quantity
-- =============================================================================
SELECT
    TO_DATE(TO_CHAR(s.YEAR_MONTH), 'YYYYMM')      AS period,
    TRIM(s.CAI)                                   AS reference,
    s.COUNTRY_C                                   AS market,
    SUM(NVL(s.SALES_FIRST_USE_QT, 0))             AS sales_first_use_qt,
    SUM(NVL(s.SALES_REPLACE_QT, 0))               AS sales_replace_qt,
    SUM(NVL(s.SALES_PROVISIONING_QT, 0))          AS sales_provisioning_qt,
    SUM(NVL(s.SALES_FIRST_USE_QT, 0)
      + NVL(s.SALES_REPLACE_QT, 0)
      + NVL(s.SALES_PROVISIONING_QT, 0))          AS quantity
FROM BI1_DM.BI1_F_SALES s
WHERE s.YEAR_MONTH >= :ym_debut
  AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
  AND s.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(s.CAI) || ',') > 0)
GROUP BY s.YEAR_MONTH, TRIM(s.CAI), s.COUNTRY_C
