-- Banc des algorithmes : RD -> ARD (lecture seule), mêmes jointures que les retours des alertes.
-- Remplacé avant exécution : {schema} ; bind :langue (FRFR)
SELECT DISTINCT grd.RD_DAMAGE_GROUP_C,
       ard.ARD_DAMAGE_GROUP_C
FROM {schema}.BI1_R_RD_DAMAGE_GROUP grd
INNER JOIN {schema}.BI1_R_GRD_DAMAGE_MGRP ard
        ON ard.GRD_DAMAGE_MGROUP_C = grd.GRD_DAMAGE_MGROUP_C
       AND ard.LANGUAGE = :langue
WHERE grd.LANGUAGE = :langue
