-- Retours lus par les règles d'alerte (Delta N, CSBO+, contexte), pour UN type de vie.
-- Reprise de bibeye.io.oracle.read_returns_for_alerts (mêmes jointures, mêmes regroupements).
--
-- Remplacés par le code avant exécution (jamais une valeur saisie : seulement des noms fixes) :
--   {schema}  schéma des tables (BI1_DM)
--   {cai}     colonne CAI du retour   : CAI (neuf, carcasse) ou RETREAD_CAI (rechapé)
--   {fab}     date de fabrication     : MANUFACT_YEAR_MONTH ou RETREAD_YEAR_MONTH (AAAAMM)
--   {age}     âge au retour (mois)    : MANUFACT_AGE_MONTH ou RETREAD_AGE_MONTH
--   {filtres} conditions « AND … » générées, avec des binds (:retour_depuis, :m0…) pour les valeurs
-- Bind toujours présent : :langue (FRFR, comme bibeye.cfg)
SELECT r.CREATION_DT,
       cai.CAI,
       EXTRACT(YEAR FROM TO_DATE(r.{fab}, 'YYYYMM')) AS YEAR_NUM,
       pays.GEOGRAPHIC_AREA_C,
       ard.ARD_DAMAGE_GROUP_C,
       grd.RD_DAMAGE_GROUP_C,
       cai.CATEGORY_TB,
       cai.PRODUCT_LINE_TB,
       r.{age} AS AGE_MONTH,
       SUM(r.ITEM_NB) AS N_RETURNS
FROM {schema}.BI1_F_CLIENT_RETURN r
INNER JOIN {schema}.BI1_R_CT_TECH_CRITERIA ct
        ON ct.CT_TECH_CRITERIA_C = r.CTH_MAIN_TECH_LEVEL_C
       AND ct.LANGUAGE = :langue
INNER JOIN {schema}.BI1_R_RD_DAMAGE_GROUP grd
        ON grd.RD_DAMAGE_GROUP_C = ct.RD_DAMAGE_GROUP_C
       AND grd.LANGUAGE = :langue
INNER JOIN {schema}.BI1_R_GRD_DAMAGE_MGRP ard
        ON ard.GRD_DAMAGE_MGROUP_C = grd.GRD_DAMAGE_MGROUP_C
       AND ard.LANGUAGE = :langue
INNER JOIN {schema}.BI1_R_CAI cai
        ON cai.CAI = r.{cai}
INNER JOIN {schema}.BI1_R_COUNTRY pays
        ON pays.COUNTRY_C = r.COUNTRY_C
       AND pays.LANGUAGE = :langue
WHERE 1 = 1
{filtres}
GROUP BY r.CREATION_DT,
         cai.CAI,
         EXTRACT(YEAR FROM TO_DATE(r.{fab}, 'YYYYMM')),
         pays.GEOGRAPHIC_AREA_C,
         ard.ARD_DAMAGE_GROUP_C,
         grd.RD_DAMAGE_GROUP_C,
         cai.CATEGORY_TB,
         cai.PRODUCT_LINE_TB,
         r.{age}
