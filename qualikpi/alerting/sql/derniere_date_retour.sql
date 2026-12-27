-- Date du dernier retour (bibeye : get_last_return_date) : borne des 6 derniers trimestres du Delta N.
-- :jusqu_au (rejeu à une date passée) : seulement les retours déjà chargés à cette date ; vide = tous.
SELECT MAX(RETURN_DT) AS DERNIERE_DATE
FROM {schema}.BI1_F_CLIENT_RETURN
WHERE (:jusqu_au IS NULL OR TRUNC(CREATION_DT, 'DD') <= :jusqu_au)
