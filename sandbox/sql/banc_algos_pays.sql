-- Banc des algorithmes : pays -> zone géographique (lecture seule).
-- Remplacé avant exécution : {schema} ; bind :langue (FRFR)
SELECT DISTINCT pays.COUNTRY_C,
       pays.GEOGRAPHIC_AREA_C
FROM {schema}.BI1_R_COUNTRY pays
WHERE pays.LANGUAGE = :langue
  AND pays.GEOGRAPHIC_AREA_C IS NOT NULL
