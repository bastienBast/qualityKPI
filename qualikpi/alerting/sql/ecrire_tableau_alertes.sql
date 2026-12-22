-- Tableau des alertes (bibeye : write_alert_board_table).
-- TEV_PERCENTAGE et TEV_ESP ne sont pas renseignées : l'alerte TEV n'existe plus dans run_alert (NULL).
INSERT INTO {schema}.BI1_F_ALERT_BOARD
       (ALERT_DATE, CAI, GEOGRAPHIC_AREA_C, RD_DAMAGE_GROUP_C, LIFE_TYPE, DELTA_N, CS, RETURN_NB, QLZ_PERCENTAGE)
VALUES (:1, :2, :3, :4, :5, :6, :7, :8, :9)
