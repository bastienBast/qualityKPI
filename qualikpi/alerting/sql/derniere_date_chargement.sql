-- Date du dernier chargement des retours (bibeye : get_load_date) : borne du « dernier mois ».
-- :jusqu_au (rejeu à une date passée) : dernier chargement à cette date ; vide = le dernier en base.
SELECT MAX(CREATION_DT) AS DERNIERE_DATE
FROM {schema}.BI1_F_CLIENT_RETURN
WHERE (:jusqu_au IS NULL OR TRUNC(CREATION_DT, 'DD') <= :jusqu_au)
