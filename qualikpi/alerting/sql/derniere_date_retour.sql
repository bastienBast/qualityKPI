-- Date du dernier retour (bibeye : get_last_return_date) : borne des 6 derniers trimestres du Delta N.
SELECT MAX(RETURN_DT) AS DERNIERE_DATE
FROM {schema}.BI1_F_CLIENT_RETURN
