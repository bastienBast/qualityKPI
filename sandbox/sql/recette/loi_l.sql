-- =============================================================================
-- RECETTE LOI L — calcul indépendant en SQL, à comparer à qualikpi (KPI law_l, by = reference)
--
-- Paramètres : :cais, :ref_quarter, :exposure, :date_debut, :date_fin, :ym_debut (voir iqle.sql)
--              :seuil_ventes   volume minimum pour entrer dans le calcul (sales_threshold, 1000 par défaut)
--
-- Règle (dernière année glissante de l'IQLE, valeurs arrondies à l'unité comme dans l'appli ATB) :
--   ventes = ROUND(moyenne des volumes des fenêtres 0, 1, 2) ; retours = ROUND(retours fenêtre 0)
--   ppm = ROUND(retours × 1e6 / moyenne)
--   périmètre : ventes > seuil, retours et ppm renseignés
--   µRet = moyenne des retours ; µppM = 1e6 × Σ retours / Σ ventes ; A = 1/µRet ; B = 1/µppM ; D = √(A² + B²)
--   distance = 10 × (B·ppm + A·retours − 1) / D ; σL = écart-type échantillon des distances
--   FctL = distance / σL ; rang = rang décroissant de |FctL|
-- NB : Oracle arrondit 0,5 vers le haut, Python vers le pair : un ppm pile en x,5 peut différer de 1.
-- =============================================================================
WITH params AS (
    SELECT TO_NUMBER(SUBSTR(:ref_quarter, 1, 4)) * 12 + TO_NUMBER(SUBSTR(:ref_quarter, 6, 1)) * 3 AS ref_m
    FROM dual
),
retours AS (
    SELECT TRIM(r.CAI) AS reference,
           EXTRACT(YEAR FROM r.RETURN_DT) * 12 + EXTRACT(MONTH FROM r.RETURN_DT) AS m,
           NVL(r.ITEM_NB, 0) AS qte
    FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
    WHERE r.RETURN_DT >= TO_DATE(:date_debut, 'YYYY-MM-DD')
      AND r.RETURN_DT < TO_DATE(:date_fin, 'YYYY-MM-DD') + 1
      AND INSTR(',' || :cais || ',', ',' || TRIM(r.CAI) || ',') > 0
),
volumes AS (
    SELECT TRIM(s.CAI) AS reference, TRUNC(s.YEAR_MONTH / 100) * 12 + MOD(s.YEAR_MONTH, 100) AS m,
           NVL(s.SALES_FIRST_USE_QT, 0) + NVL(s.SALES_REPLACE_QT, 0) + NVL(s.SALES_PROVISIONING_QT, 0) AS qte
    FROM BI1_DM.BI1_F_SALES s
    WHERE :exposure = 'sales'
      AND s.YEAR_MONTH >= :ym_debut AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
      AND s.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND INSTR(',' || :cais || ',', ',' || TRIM(s.CAI) || ',') > 0
    UNION ALL
    SELECT TRIM(p.CAI), TRUNC(p.YEAR_MONTH / 100) * 12 + MOD(p.YEAR_MONTH, 100),
           NVL(p.RUNNING_PROD_QT, 0) + NVL(p.INDUS_TESTING_PROD_QT, 0)
    FROM BI1_DM.BI1_F_PRODUCTION p
    WHERE :exposure = 'production'
      AND p.YEAR_MONTH >= :ym_debut AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
      AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0
),
retours_k AS (
    SELECT x.reference, FLOOR((p.ref_m - x.m) / 12) AS k, SUM(x.qte) AS qte
    FROM retours x CROSS JOIN params p
    WHERE x.m <= p.ref_m
    GROUP BY x.reference, FLOOR((p.ref_m - x.m) / 12)
),
volumes_k AS (
    SELECT x.reference, FLOOR((p.ref_m - x.m) / 12) AS k, SUM(x.qte) AS qte
    FROM volumes x CROSS JOIN params p
    WHERE x.m <= p.ref_m
    GROUP BY x.reference, FLOOR((p.ref_m - x.m) / 12)
),
cles AS (
    SELECT reference FROM retours_k WHERE k < 1
    UNION
    SELECT reference FROM volumes_k WHERE k < 3
),
base AS (
    SELECT c.reference,
           ROUND((NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0)) / 3) AS ventes,
           ROUND(NVL(r.qte, 0))                                           AS retours,
           CASE WHEN NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0) = 0 THEN NULL
                ELSE ROUND(NVL(r.qte, 0) * 1000000 / ((NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0)) / 3))
           END                                                            AS ppm
    FROM cles c
    LEFT JOIN retours_k r  ON r.reference = c.reference  AND r.k = 0
    LEFT JOIN volumes_k v0 ON v0.reference = c.reference AND v0.k = 0
    LEFT JOIN volumes_k v1 ON v1.reference = c.reference AND v1.k = 1
    LEFT JOIN volumes_k v2 ON v2.reference = c.reference AND v2.k = 2
),
perimetre AS (
    SELECT b.* FROM base b WHERE b.ventes > :seuil_ventes AND b.retours IS NOT NULL AND b.ppm IS NOT NULL
),
moyennes AS (
    SELECT AVG(retours) AS mu_ret, 1000000 * SUM(retours) / SUM(ventes) AS mu_ppm, COUNT(*) AS n
    FROM perimetre
),
droite AS (
    SELECT m.*, 1 / m.mu_ret AS a, 1 / m.mu_ppm AS b,
           SQRT(POWER(1 / m.mu_ret, 2) + POWER(1 / m.mu_ppm, 2)) AS d
    FROM moyennes m
    WHERE m.mu_ret <> 0 AND m.mu_ppm <> 0
),
distances AS (
    SELECT p.reference, 10 * (d.b * p.ppm + d.a * p.retours - 1) / d.d AS distance
    FROM perimetre p CROSS JOIN droite d
),
sigma AS (SELECT STDDEV_SAMP(distance) AS sigma_l FROM distances)
SELECT b.reference,
       b.ventes,
       b.retours,
       b.ppm,
       CASE WHEN x.reference IS NOT NULL THEN 1 ELSE 0 END             AS dans_perimetre,
       x.distance,
       x.distance / NULLIF(s.sigma_l, 0)                              AS fct_l,
       CASE WHEN x.reference IS NOT NULL AND s.sigma_l > 0
            THEN RANK() OVER (ORDER BY CASE WHEN x.reference IS NOT NULL AND s.sigma_l > 0
                                            THEN ABS(x.distance / s.sigma_l) END DESC NULLS LAST)
       END                                                            AS rang,
       d.mu_ret, d.mu_ppm, s.sigma_l
FROM base b
LEFT JOIN distances x ON x.reference = b.reference
CROSS JOIN sigma s
LEFT JOIN droite d ON 1 = 1
ORDER BY rang NULLS LAST, b.reference
