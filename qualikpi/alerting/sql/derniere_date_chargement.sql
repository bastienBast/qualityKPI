-- Date du dernier chargement des retours (bibeye : get_load_date) : borne du « dernier mois ».
SELECT MAX(CREATION_DT) AS DERNIERE_DATE
FROM {schema}.BI1_F_CLIENT_RETURN
