-- Alertes écrites un jour donné dans le tableau des alertes (comparaison avec un rejeu).
SELECT *
FROM {schema}.BI1_F_ALERT_BOARD
WHERE TRUNC(ALERT_DATE, 'DD') = :jour
