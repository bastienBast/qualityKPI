-- Détail Delta N écrit un jour donné (comparaison avec un rejeu).
SELECT *
FROM {schema}.BI1_F_ALERT_DELTA_N
WHERE TRUNC(ALERT_DATE, 'DD') = :jour
