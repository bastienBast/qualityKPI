-- Synthèse des alertes v2 : une ligne par CAI × zone × groupe de dommage × type de vie.
INSERT INTO {schema}.BI1_F_ALERT_BOARD_V2
       (ALERT_DATE, CAI, GEOGRAPHIC_AREA_C, RD_DAMAGE_GROUP_C, LIFE_TYPE, RULES_TRIGGERED, NB_RULES, DELTA_N, Z_6Q,
        CS, CUSUM, EMERGENCE, FUNNEL, PROJECTION, COHORTE, RETURN_NB, QLZ_PERCENTAGE)
VALUES (:1, :2, :3, :4, :5, :6, :7, :8, :9, :10, :11, :12, :13, :14, :15, :16, :17)
