-- Détail des alertes Delta N v2 (une ligne par classe d'âge).
INSERT INTO {schema}.BI1_F_ALERT_DELTA_N_V2
       (ALERT_DATE, CAI, GEOGRAPHIC_AREA_C, RD_DAMAGE_GROUP_C, LIFE_TYPE, FAMILY_AGE, OBSERVED, EXPECTED, DELTA_N)
VALUES (:1, :2, :3, :4, :5, :6, :7, :8, :9)
