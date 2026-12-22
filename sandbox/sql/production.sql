-- =============================================================================
-- PRODUCTION — quantités produites par CAI x usine x mois
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--   :ym_debut    mois de fabrication minimal, AAAAMM (ex. 199001 = tout l'historique)
--
-- Pas de filtre sur la date de retour : un pneu retourné en 2016 a pu être fabriqué bien avant.
-- Les colonnes gardent leur nom Oracle. Le rôle de chacune pour qualikpi (date de retour, CAI…)
-- est déclaré une seule fois dans ROLES (donnees_sql.py). Mêmes champs que la page IQLE/IQLP d'ATB :
--   article   : PCP, SCULPTURE_C, SCULPTURE_L, CATEGORY_TB, BUSINESS_LINE_TB, PRODUCT_LINE_TB, TRADE_NAME_SHORT
--               (BI1_R_CAI, BI1_R_SCULPTURE)
--   usine     : PLANT_L, PLANT_COUNTRY_C = pays de l'usine (BI1_R_PLANT, ENEN ; renommé : COUNTRY_C désigne
--               déjà le pays de vente / de retour)
-- Quantité produite = RUNNING_PROD_QT + INDUS_TESTING_PROD_QT (somme faite par qualikpi).
-- YEAR_MONTH reste au format AAAAMM. Filtres de langue dans les jointures : rien n'est écarté.
-- =============================================================================
SELECT
    p.YEAR_MONTH,
    TRIM(p.CAI)                                   AS CAI,
    p.PLANT_C,
    TRIM(us.PLANT_L)                              AS PLANT_L,
    TRIM(us.PLANT_COUNTRY_C)                      AS PLANT_COUNTRY_C,
    TRIM(c.PCP)                                   AS PCP,
    TRIM(c.SCULPTURE_C)                           AS SCULPTURE_C,
    TRIM(c.SCULPTURE_L)                           AS SCULPTURE_L,
    TRIM(c.CATEGORY_TB)                           AS CATEGORY_TB,
    TRIM(c.BUSINESS_LINE_TB)                      AS BUSINESS_LINE_TB,
    TRIM(c.PRODUCT_LINE_TB)                       AS PRODUCT_LINE_TB,
    TRIM(c.TRADE_NAME_SHORT)                      AS TRADE_NAME_SHORT,
    SUM(NVL(p.RUNNING_PROD_QT, 0))                AS RUNNING_PROD_QT,
    SUM(NVL(p.INDUS_TESTING_PROD_QT, 0))          AS INDUS_TESTING_PROD_QT
FROM BI1_DM.BI1_F_PRODUCTION p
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
) c ON c.CAI = TRIM(p.CAI)
LEFT JOIN (
    -- référentiel usine (langue ENEN) : libellé et pays de l'usine ; MAX : une ligne par usine garantie
    SELECT TRIM(pl.PLANT_C)   AS PLANT_C,
           MAX(pl.PLANT_L)    AS PLANT_L,
           MAX(pl.COUNTRY_C)  AS PLANT_COUNTRY_C
    FROM BI1_DM.BI1_R_PLANT pl
    WHERE pl.LANGUAGE = 'ENEN'
    GROUP BY TRIM(pl.PLANT_C)
) us ON us.PLANT_C = TRIM(p.PLANT_C)
WHERE p.YEAR_MONTH >= :ym_debut
  AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
  AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0)
  AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(c.PCP) || ',') > 0)
GROUP BY p.YEAR_MONTH, TRIM(p.CAI), p.PLANT_C, TRIM(us.PLANT_L), TRIM(us.PLANT_COUNTRY_C),
         TRIM(c.PCP), TRIM(c.SCULPTURE_C), TRIM(c.SCULPTURE_L), TRIM(c.CATEGORY_TB), TRIM(c.BUSINESS_LINE_TB),
         TRIM(c.PRODUCT_LINE_TB), TRIM(c.TRADE_NAME_SHORT)
