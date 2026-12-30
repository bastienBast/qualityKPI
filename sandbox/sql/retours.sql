-- =============================================================================
-- RETOURS clients — une ligne par pneu retourné (la quantité est ITEM_NB)
--
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :date_debut  date de retour minimale, 'YYYY-MM-DD'
--   :date_fin    date de retour maximale, 'YYYY-MM-DD'
--   :cais        liste de CAI séparés par des virgules ('753125,552938'), ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous (se cumule avec :cais)
--
-- Les colonnes gardent leur nom Oracle. Le rôle de chacune pour qualikpi (date de retour, CAI…)
-- est déclaré une seule fois dans ROLES (donnees_sql.py). Mêmes champs que la page IQLE/IQLP d'ATB :
--   article   : PCP, SCULPTURE_C, SCULPTURE_L, CATEGORY_TB, BUSINESS_LINE_TB, PRODUCT_LINE_TB, TRADE_NAME_SHORT
--               (BI1_R_CAI, BI1_R_SCULPTURE)
--   pays      : COUNTRY_L, REGION_C, REGION_L, GEOGRAPHIC_AREA_C (BI1_R_COUNTRY, BI1_R_REGION, ENEN)
--   usine     : PLANT_L, PLANT_COUNTRY_C = pays de l'usine (BI1_R_PLANT, ENEN ; renommé : COUNTRY_C désigne
--               déjà le pays de vente / de retour)
--   dommage   : CT_TECH_CRITERIA_L (CTH), RD_DAMAGE_GROUP_C / _L (RDH), ARD_DAMAGE_GROUP_C / _L (ARDH)
--               (BI1_R_CT_TECH_CRITERIA, BI1_R_RD_DAMAGE_GROUP, BI1_R_ARD_DAMAGE_GROUP, ENEN)
-- Filtres de langue dans les jointures : une ligne sans correspondance dans un référentiel est gardée
-- (libellés vides), elle n'est pas écartée.
--   fabrication : CGL_C (code CGL, le plus précis) et MACRO_CGL_C (mêmes codes, plus large), remplis en partie
--               (analyse CGL / matières : qualikpi.analyse_cgl)
-- MANUFACT_YEAR_MONTH reste au format AAAAMM : qualikpi le convertit (999912 -> date inconnue).
-- =============================================================================
SELECT
    r.RETURN_DT,
    r.CREATION_DT,                                -- date de saisie : un retour n'est connu qu'à partir d'elle
    r.MANUFACT_YEAR_MONTH,
    TRIM(r.CAI)                                   AS CAI,
    r.ITEM_NB,
    r.COUNTRY_C,
    TRIM(pa.COUNTRY_L)                            AS COUNTRY_L,
    TRIM(pa.REGION_C)                             AS REGION_C,
    TRIM(pa.REGION_L)                             AS REGION_L,
    TRIM(pa.GEOGRAPHIC_AREA_C)                    AS GEOGRAPHIC_AREA_C,
    r.MANUFACT_PLANT_C,
    TRIM(r.CGL_C)                                 AS CGL_C,
    TRIM(r.MACRO_CGL_C)                           AS MACRO_CGL_C,
    TRIM(us.PLANT_L)                              AS PLANT_L,
    TRIM(us.PLANT_COUNTRY_C)                      AS PLANT_COUNTRY_C,
    r.CTH_MAIN_TECH_LEVEL_C,
    TRIM(dm.CT_TECH_CRITERIA_L)                   AS CT_TECH_CRITERIA_L,
    TRIM(dm.RD_DAMAGE_GROUP_C)                    AS RD_DAMAGE_GROUP_C,
    TRIM(dm.RD_DAMAGE_GROUP_L)                    AS RD_DAMAGE_GROUP_L,
    TRIM(dm.ARD_DAMAGE_GROUP_C)                   AS ARD_DAMAGE_GROUP_C,
    TRIM(dm.ARD_DAMAGE_GROUP_L)                   AS ARD_DAMAGE_GROUP_L,
    TRIM(c.PCP)                                   AS PCP,
    TRIM(c.SCULPTURE_C)                           AS SCULPTURE_C,
    TRIM(c.SCULPTURE_L)                           AS SCULPTURE_L,
    TRIM(c.CATEGORY_TB)                           AS CATEGORY_TB,
    TRIM(c.BUSINESS_LINE_TB)                      AS BUSINESS_LINE_TB,
    TRIM(c.PRODUCT_LINE_TB)                       AS PRODUCT_LINE_TB,
    TRIM(c.TRADE_NAME_SHORT)                      AS TRADE_NAME_SHORT,

    -- Critères du dive-in (ajoute / retire des colonnes librement)
    r.EXAM_TYPE_C,
    r.MANIFESTATION_C,
    r.CLAIM_TYPE,
    r.CAPTOR_C,
    r.INSPECTOR_C,
    r.CT_TECH_CRITERIA_1_C,
    r.CT_TECH_CRITERIA_2_C,
    r.CT_TECH_CRITERIA_3_C
FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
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
) c ON c.CAI = TRIM(r.CAI)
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
) pa ON pa.COUNTRY_C = TRIM(r.COUNTRY_C)
LEFT JOIN (
    -- référentiel usine (langue ENEN) : libellé et pays de l'usine ; MAX : une ligne par usine garantie
    SELECT TRIM(pl.PLANT_C)   AS PLANT_C,
           MAX(pl.PLANT_L)    AS PLANT_L,
           MAX(pl.COUNTRY_C)  AS PLANT_COUNTRY_C
    FROM BI1_DM.BI1_R_PLANT pl
    WHERE pl.LANGUAGE = 'ENEN'
    GROUP BY TRIM(pl.PLANT_C)
) us ON us.PLANT_C = TRIM(r.MANUFACT_PLANT_C)
LEFT JOIN (
    -- critère technique (CTH) et ses groupes de dommage RDH / ARDH (langue ENEN) ; une ligne par critère
    SELECT TRIM(ct.CT_TECH_CRITERIA_C)            AS CT_TECH_CRITERIA_C,
           MAX(ct.CT_TECH_CRITERIA_L)             AS CT_TECH_CRITERIA_L,
           MAX(ct.RD_DAMAGE_GROUP_C)              AS RD_DAMAGE_GROUP_C,
           MAX(rd.RD_DAMAGE_GROUP_L)              AS RD_DAMAGE_GROUP_L,
           MAX(SUBSTR(ct.RD_DAMAGE_GROUP_C, 1, 1)) AS ARD_DAMAGE_GROUP_C,
           MAX(ard.ARD_DAMAGE_GROUP_L)            AS ARD_DAMAGE_GROUP_L
    FROM BI1_DM.BI1_R_CT_TECH_CRITERIA ct
    LEFT JOIN BI1_DM.BI1_R_RD_DAMAGE_GROUP rd
           ON rd.RD_DAMAGE_GROUP_C = ct.RD_DAMAGE_GROUP_C
          AND rd.LANGUAGE = 'ENEN'
    LEFT JOIN BI1_DM.BI1_R_ARD_DAMAGE_GROUP ard
           ON ard.ARD_DAMAGE_GROUP_C = SUBSTR(ct.RD_DAMAGE_GROUP_C, 1, 1)
          AND ard.LANGUAGE = 'ENEN'
    WHERE ct.LANGUAGE = 'ENEN'
    GROUP BY TRIM(ct.CT_TECH_CRITERIA_C)
) dm ON dm.CT_TECH_CRITERIA_C = TRIM(r.CTH_MAIN_TECH_LEVEL_C)
WHERE r.RETURN_DT >= TO_DATE(:date_debut, 'YYYY-MM-DD')
  AND r.RETURN_DT <  TO_DATE(:date_fin, 'YYYY-MM-DD') + 1
  AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(r.CAI) || ',') > 0)
  AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(c.PCP) || ',') > 0)
