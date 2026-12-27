-- Seuils des alertes par ligne produit × ARD × zone × type de vie (bibeye : read_parametric_table).
-- Colonnes utilisées : PRODUCT_LINE_TB, ARD_DAMAGE_GROUP_C, GEOGRAPHIC_AREA_C, LIFE_TYPE,
-- THRESHOLD_DELTAN, THRESHOLD_CSBO
SELECT *
FROM {schema}.BI1_R_ALERT_PARAM
