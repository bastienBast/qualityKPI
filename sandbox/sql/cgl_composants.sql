-- =============================================================================
-- NOMENCLATURE DES CGL — postes, type de composant et matière de chaque CGL (BI1_R_CGL_COMPONENT)
--
-- Table cgl_components de qualikpi. Une ligne par CGL x poste ; un CGL a plusieurs matières.
-- BUILDING_BLOCK_ID est ignoré pour l'instant ; pas de date de validité (nomenclature actuelle).
-- Paramètres (valeurs dans PARAMS, en haut de donnees_sql.py) :
--   :cais        liste de CAI séparés par des virgules, ou vide = tous
--   :pcps        liste de PCP séparés par des virgules, ou vide = tous
-- Seuls les CGL produits pour le périmètre sont gardés (EXISTS sur BI1_F_PROD_CGL) : la table reste petite.
-- =============================================================================
SELECT DISTINCT
    TRIM(n.CGL_C)                                 AS CGL_C,
    TRIM(n.POST_C)                                AS POST_C,
    TRIM(n.COMPONENT_TYPE)                        AS COMPONENT_TYPE,
    TRIM(n.MATERIAL_C)                            AS MATERIAL_C
FROM BI1_DM.BI1_R_CGL_COMPONENT n
WHERE EXISTS (
    SELECT 1
    FROM BI1_DM.BI1_F_PROD_CGL p
    LEFT JOIN BI1_DM.BI1_R_CAI ca ON TRIM(ca.CAI) = TRIM(p.CAI)
    WHERE TRIM(p.CGL_C) = TRIM(n.CGL_C)
      AND (:cais IS NULL OR INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0)
      AND (:pcps IS NULL OR INSTR(',' || :pcps || ',', ',' || TRIM(ca.PCP) || ',') > 0)
)
