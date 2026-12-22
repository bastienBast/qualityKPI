-- Détail des alertes Delta N (bibeye : write_alert_delta_n_table).
INSERT INTO {schema}.BI1_F_ALERT_DELTA_N
       (ALERT_DATE, CAI, GEOGRAPHIC_AREA_C, RD_DAMAGE_GROUP_C, FAMILY_AGE, DELTA_N)
VALUES (:1, :2, :3, :4, :5, :6)
