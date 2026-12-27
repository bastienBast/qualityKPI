-- =============================================================================
-- CONTRÔLE IQLE / IQLP d'un CAI, calculé entièrement en SQL (sans qualikpi)
--
-- À lancer dans SQL Developer, puis à comparer au tableau de l'appli de débogage
-- (KPI iqle, même CAI, même ref_quarter, même exposure). Correspondance des colonnes :
--   fenetre = window, periode = label, volume = sales, moyenne_3_ans = sales_avg3,
--   retours = returns, ppm = ppm
--
-- Paramètres :
--   :cai          CAI contrôlé, ex. '753125'
--   :ref_quarter  trimestre de référence, ex. '2025Q4'
--   :exposure     'sales' (IQLE) ou 'production' (IQLP)
--
-- Règle de calcul (identique à qualikpi) :
--   mois de référence M = dernier mois du trimestre de référence
--   fenêtre k (k = 0 la plus récente) = les 12 mois ]M - 12(k+1) ; M - 12k]
--   retours_k = Σ ITEM_NB des retours dont la DATE DE RETOUR tombe dans la fenêtre k
--   moyenne_k = (volume_k + volume_k+1 + volume_k+2) / 3   (volume = ventes ou production)
--   ppm_k     = retours_k × 1 000 000 / moyenne_k
-- =============================================================================
WITH params AS (
    SELECT TRIM(:cai)                                                       AS cai,
           TO_NUMBER(SUBSTR(:ref_quarter, 1, 4)) * 12
         + TO_NUMBER(SUBSTR(:ref_quarter, 6, 1)) * 3                        AS ref_m,
           TO_NUMBER(SUBSTR(:ref_quarter, 1, 4))                            AS ref_annee,
           TO_NUMBER(SUBSTR(:ref_quarter, 6, 1))                            AS ref_trim,
           :exposure                                                        AS exposure
    FROM dual
),
fenetres AS (
    SELECT LEVEL - 1 AS k FROM dual CONNECT BY LEVEL <= 4
),
retours AS (
    SELECT FLOOR((p.ref_m - (EXTRACT(YEAR FROM r.RETURN_DT) * 12 + EXTRACT(MONTH FROM r.RETURN_DT))) / 12) AS k,
           SUM(r.ITEM_NB)                                                   AS qte
    FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
    CROSS JOIN params p
    WHERE TRIM(r.CAI) = p.cai
      AND EXTRACT(YEAR FROM r.RETURN_DT) * 12 + EXTRACT(MONTH FROM r.RETURN_DT) <= p.ref_m
    GROUP BY FLOOR((p.ref_m - (EXTRACT(YEAR FROM r.RETURN_DT) * 12 + EXTRACT(MONTH FROM r.RETURN_DT))) / 12)
),
volumes_mois AS (
    -- même règle que sql/ventes.sql et sql/production.sql
    SELECT TRUNC(s.YEAR_MONTH / 100) * 12 + MOD(s.YEAR_MONTH, 100)          AS m,
           NVL(s.SALES_FIRST_USE_QT, 0) + NVL(s.SALES_REPLACE_QT, 0)
         + NVL(s.SALES_PROVISIONING_QT, 0)                                  AS qte
    FROM BI1_DM.BI1_F_SALES s
    CROSS JOIN params p
    WHERE p.exposure = 'sales'
      AND TRIM(s.CAI) = p.cai
      AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
    UNION ALL
    SELECT TRUNC(pr.YEAR_MONTH / 100) * 12 + MOD(pr.YEAR_MONTH, 100),
           NVL(pr.RUNNING_PROD_QT, 0) + NVL(pr.INDUS_TESTING_PROD_QT, 0)
    FROM BI1_DM.BI1_F_PRODUCTION pr
    CROSS JOIN params p
    WHERE p.exposure = 'production'
      AND TRIM(pr.CAI) = p.cai
      AND MOD(pr.YEAR_MONTH, 100) BETWEEN 1 AND 12
),
volumes AS (
    SELECT FLOOR((p.ref_m - v.m) / 12) AS k, SUM(v.qte) AS qte
    FROM volumes_mois v
    CROSS JOIN params p
    WHERE v.m <= p.ref_m
    GROUP BY FLOOR((p.ref_m - v.m) / 12)
)
SELECT
    f.k                                                                     AS fenetre,
    (p.ref_annee - f.k - CASE WHEN p.ref_trim = 4 THEN 0 ELSE 1 END) || '-Q' || (MOD(p.ref_trim, 4) + 1)
        || ' -> ' || (p.ref_annee - f.k) || '-Q' || p.ref_trim               AS periode,
    NVL(v0.qte, 0)                                                          AS volume,
    (NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0)) / 3                  AS moyenne_3_ans,
    NVL(r.qte, 0)                                                           AS retours,
    CASE WHEN NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0) = 0 THEN NULL
         ELSE NVL(r.qte, 0) * 1000000 / ((NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0)) / 3)
    END                                                                     AS ppm
FROM fenetres f
CROSS JOIN params p
LEFT JOIN retours r ON r.k = f.k
LEFT JOIN volumes v0 ON v0.k = f.k
LEFT JOIN volumes v1 ON v1.k = f.k + 1
LEFT JOIN volumes v2 ON v2.k = f.k + 2
ORDER BY f.k
