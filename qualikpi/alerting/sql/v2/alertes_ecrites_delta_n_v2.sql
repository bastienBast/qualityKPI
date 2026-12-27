-- Détail Delta N v2 écrit un jour donné (comparaison avec un rejeu).
SELECT *
FROM {schema}.BI1_F_ALERT_DELTA_N_V2
WHERE TRUNC(ALERT_DATE, 'DD') = :jour
