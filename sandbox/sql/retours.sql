-- =============================================================================
-- RETOURS clients — une ligne par pneu retourné (la quantité est ITEM_NB)
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :date_debut  date de retour minimale, 'YYYY-MM-DD'
--   :date_fin    date de retour maximale, 'YYYY-MM-DD'
--   :cais        liste de CAI séparés par des virgules ('753125,552938'), ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--
-- Les alias en minuscules sont les noms attendus par qualikpi :
--   return_date, prod_date, reference, market, site, root_cause, quantity
-- pcp et sculpture (référentiel BI1_R_CAI) servent de mailles : by='pcp', by='sculpture'.
-- country_l, region, region_l (BI1_R_COUNTRY / BI1_R_REGION, langue ENEN) : by='region' pour comparer des régions.
-- Les autres colonnes gardent leur nom et servent de critères au dive-in.
-- =============================================================================
SELECT
    r.RETURN_DT                                   AS return_date,
    CASE
        WHEN r.MANUFACT_YEAR_MONTH BETWEEN 199001 AND TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
         AND MOD(r.MANUFACT_YEAR_MONTH, 100) BETWEEN 1 AND 12
        THEN TO_DATE(TO_CHAR(r.MANUFACT_YEAR_MONTH), 'YYYYMM')
    END                                           AS prod_date,     -- 999912, 0… -> vide
    TRIM(r.CAI)                                   AS reference,
    r.COUNTRY_C                                   AS market,
    TRIM(pa.COUNTRY_L)                            AS country_l,
    TRIM(pa.REGION_C)                             AS region,
    TRIM(pa.REGION_L)                             AS region_l,
    r.MANUFACT_PLANT_C                            AS site,
    r.CTH_MAIN_TECH_LEVEL_C                       AS root_cause,
    r.ITEM_NB                                     AS quantity,
    TRIM(c.PCP)                                   AS pcp,
    TRIM(c.SCULPTURE_C)                           AS sculpture,

    -- Critères du dive-in (ajoute / retire des colonnes librement)
    r.EXAM_TYPE_C,
    r.MANIFESTATION_C,
    r.CLAIM_TYPE,
    r.CAPTOR_C,
    r.INSPECTOR_C,
    TO_CHAR(r.MANUFACT_YEAR_MONTH)                AS manufact_year_month,
    r.CT_TECH_CRITERIA_1_C,
    r.CT_TECH_CRITERIA_2_C,
    r.CT_TECH_CRITERIA_3_C
FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
LEFT JOIN (
    -- référentiel article : une ligne par CAI garantie (MAX) pour ne jamais dupliquer les quantités
    SELECT TRIM(CAI) AS CAI, MAX(PCP) AS PCP, MAX(SCULPTURE_C) AS SCULPTURE_C
    FROM BI1_DM.BI1_R_CAI
    GROUP BY TRIM(CAI)
) c ON c.CAI = TRIM(r.CAI)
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
) pa ON pa.COUNTRY_C = TRIM(r.COUNTRY_C)
WHERE r.RETURN_DT >= TO_DATE(:date_debut, 'YYYY-MM-DD')
  AND r.RETURN_DT <  TO_DATE(:date_fin, 'YYYY-MM-DD') + 1
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(r.CAI) || ',') > 0)
  AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(c.PCP) || ',') > 0)
