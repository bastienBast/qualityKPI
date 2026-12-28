-- Banc des algorithmes : référentiel CAI (lecture seule), pour proposer des sculptures, lignes produit et
-- catégories réelles aux CAI fictifs du scénario. Le cluster vient de la table des clusters (Azure).
-- Remplacé avant exécution : {schema}
SELECT cai.CAI,
       cai.SCULPTURE_C,
       cai.PRODUCT_LINE_TB,
       cai.CATEGORY_TB
FROM {schema}.BI1_R_CAI cai
WHERE cai.SCULPTURE_C IS NOT NULL
