-- Synthèse des alertes v2 écrite un jour donné (comparaison avec un rejeu).
SELECT *
FROM {schema}.BI1_F_ALERT_BOARD_V2
WHERE TRUNC(ALERT_DATE, 'DD') = :jour
