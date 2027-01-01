-- Retours pour les alertes v2 par USINE (COHORTE, PROJECTION_USINE) : pneus neufs (vie N), AGRÉGÉS dans Oracle,
-- une ligne par CAI x usine de fabrication x RD x trimestre de fabrication x trimestre d'âge.
-- N_CHARGES : retours de la ligne chargés depuis :charge_depuis (déclencheur « retours chargés le dernier mois »).
--
-- Remplacés par le code avant exécution (noms fixes) : {schema} {filtres} {colonne_cluster} {jointure_clusters},
-- comme retours_alertes_v2.sql. Binds : :langue (FRFR), :fab_depuis (AAAAMM), :charge_depuis (date)
SELECT cai.CAI,
       TRIM(r.MANUFACT_PLANT_C) AS PLANT_C,
       ard.ARD_DAMAGE_GROUP_C,
       grd.RD_DAMAGE_GROUP_C,
       cai.CATEGORY_TB,
       cai.PRODUCT_LINE_TB,
       cai.SCULPTURE_C,
       {colonne_cluster} AS CLUSTER_RESULT,
       FLOOR(TO_NUMBER(r.MANUFACT_YEAR_MONTH) / 100) * 10
         + CEIL(MOD(TO_NUMBER(r.MANUFACT_YEAR_MONTH), 100) / 3) AS FAB_Q,
       FLOOR(r.MANUFACT_AGE_MONTH / 3) AS AGE_Q,
       SUM(r.ITEM_NB) AS N_RETURNS,
       SUM(CASE WHEN TRUNC(r.CREATION_DT, 'DD') >= :charge_depuis THEN r.ITEM_NB ELSE 0 END) AS N_CHARGES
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
        ON cai.CAI = r.CAI
{jointure_clusters}
WHERE r.MANUFACT_AGE_MONTH >= 0
  AND r.MANUFACT_PLANT_C IS NOT NULL
  AND TO_NUMBER(r.MANUFACT_YEAR_MONTH) >= :fab_depuis
  AND MOD(TO_NUMBER(r.MANUFACT_YEAR_MONTH), 100) BETWEEN 1 AND 12
{filtres}
GROUP BY cai.CAI,
         TRIM(r.MANUFACT_PLANT_C),
         ard.ARD_DAMAGE_GROUP_C,
         grd.RD_DAMAGE_GROUP_C,
         cai.CATEGORY_TB,
         cai.PRODUCT_LINE_TB,
         cai.SCULPTURE_C,
         {colonne_cluster},
         FLOOR(TO_NUMBER(r.MANUFACT_YEAR_MONTH) / 100) * 10 + CEIL(MOD(TO_NUMBER(r.MANUFACT_YEAR_MONTH), 100) / 3),
         FLOOR(r.MANUFACT_AGE_MONTH / 3)
