-- =============================================================================
-- RETOURS clients — une ligne par pneu retourné (la quantité est ITEM_NB)
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :date_debut  date de retour minimale, 'YYYY-MM-DD'
--   :date_fin    date de retour maximale, 'YYYY-MM-DD'
--   :cais        liste de CAI séparés par des virgules ('753125,552938'), ou vide = tous
--
-- Les alias en minuscules sont les noms attendus par qualikpi :
--   return_date, prod_date, reference, market, site, root_cause, quantity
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
    r.MANUFACT_PLANT_C                            AS site,
    r.CTH_MAIN_TECH_LEVEL_C                       AS root_cause,
    r.ITEM_NB                                     AS quantity,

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

    -- Exemple d'enrichissement par un référentiel (à activer à l'étape BI1_R_CAI) :
    -- , c.PCP                                    AS family
FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
-- LEFT JOIN BI1_DM.BI1_R_CAI c
--        ON c.CAI = r.CAI
--       AND c.LANGUAGE_C = 'ENEN'
WHERE r.RETURN_DT >= TO_DATE(:date_debut, 'YYYY-MM-DD')
  AND r.RETURN_DT <  TO_DATE(:date_fin, 'YYYY-MM-DD') + 1
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(r.CAI) || ',') > 0)
