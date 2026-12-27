-- Retours lus par les règles d'alerte v2, pour UN type de vie : comme retours_alertes.sql (v1), plus
-- COUNTRY_C, RETURN_MONTH (mois de retour : CUSUM, EMERGENCE), FAB_YEAR_MONTH (mois de fabrication AAAAMM :
-- COHORTE), SCULPTURE_C (BI1_R_CAI) et
-- CLUSTER_RESULT (table des clusters, si configurée).
--
-- Remplacés par le code avant exécution (jamais une valeur saisie : seulement des noms fixes) :
--   {schema} {cai} {fab} {age} {filtres}   : comme en v1
--   {colonne_cluster}                       : clu.CLUSTER_RESULT, ou NULL sans table de clusters
--   {jointure_clusters}                     : LEFT JOIN sur la table des clusters (une ligne par CAI), ou rien
-- Bind toujours présent : :langue (FRFR)
SELECT r.CREATION_DT,
       TRUNC(r.RETURN_DT, 'MM') AS RETURN_MONTH,
       cai.CAI,
       EXTRACT(YEAR FROM TO_DATE(r.{fab}, 'YYYYMM')) AS YEAR_NUM,
       r.{fab} AS FAB_YEAR_MONTH,
       pays.GEOGRAPHIC_AREA_C,
       r.COUNTRY_C,
       ard.ARD_DAMAGE_GROUP_C,
       grd.RD_DAMAGE_GROUP_C,
       cai.CATEGORY_TB,
       cai.PRODUCT_LINE_TB,
       cai.SCULPTURE_C,
       {colonne_cluster} AS CLUSTER_RESULT,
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
{jointure_clusters}
WHERE 1 = 1
{filtres}
GROUP BY r.CREATION_DT,
         TRUNC(r.RETURN_DT, 'MM'),
         cai.CAI,
         EXTRACT(YEAR FROM TO_DATE(r.{fab}, 'YYYYMM')),
         r.{fab},
         pays.GEOGRAPHIC_AREA_C,
         r.COUNTRY_C,
         ard.ARD_DAMAGE_GROUP_C,
         grd.RD_DAMAGE_GROUP_C,
         cai.CATEGORY_TB,
         cai.PRODUCT_LINE_TB,
         cai.SCULPTURE_C,
         {colonne_cluster},
         r.{age}
