-- Alertes v2 déjà levées, une ligne par algorithme déclenché : une alerte n'est pas relevée le même mois
-- par le même algorithme (RULE × CAI × zone × pays × groupe de dommage × vie).
SELECT *
FROM {schema}.BI1_F_ALERT_RULE_V2
