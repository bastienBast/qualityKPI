-- Retours pour PROJECTION (v2), pour UN type de vie, AGRÉGÉS dans Oracle : une ligne par CAI x zone x RD x
-- année de fabrication x année d'âge (pas de date de chargement ni de pays : 6 ans de retours restent légers).
--
-- Remplacés par le code avant exécution (noms fixes) : {schema} {cai} {fab} {age} {filtres} {colonne_cluster}
-- {jointure_clusters}, comme retours_alertes_v2.sql. Bind : :langue (FRFR)
SELECT cai.CAI,
       pays.GEOGRAPHIC_AREA_C,
       ard.ARD_DAMAGE_GROUP_C,
       grd.RD_DAMAGE_GROUP_C,
       cai.CATEGORY_TB,
       cai.PRODUCT_LINE_TB,
       cai.SCULPTURE_C,
       {colonne_cluster} AS CLUSTER_RESULT,
       EXTRACT(YEAR FROM TO_DATE(r.{fab}, 'YYYYMM')) AS YEAR_NUM,
       FLOOR(r.{age} / 12) AS AGE_AN,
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
WHERE r.{age} >= 0
{filtres}
GROUP BY cai.CAI,
         pays.GEOGRAPHIC_AREA_C,
         ard.ARD_DAMAGE_GROUP_C,
         grd.RD_DAMAGE_GROUP_C,
         cai.CATEGORY_TB,
         cai.PRODUCT_LINE_TB,
         cai.SCULPTURE_C,
         {colonne_cluster},
         EXTRACT(YEAR FROM TO_DATE(r.{fab}, 'YYYYMM')),
         FLOOR(r.{age} / 12)
