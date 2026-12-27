-- =============================================================================
-- RECETTE IQLE / IQLP — calcul indépendant en SQL, à comparer à qualikpi (KPI iqle)
--
-- Paramètres :
--   :cais         CAI du périmètre, séparés par des virgules ('753125,552938')
--   :ref_quarter  trimestre de référence, ex. '2025Q4'
--   :exposure     'sales' (IQLE) ou 'production' (IQLP)
--   :date_debut / :date_fin   période des retours, 'AAAA-MM-JJ' (mêmes valeurs que sql/retours.sql)
--   :ym_debut     mois minimal des ventes / de la production, AAAAMM (même valeur que sql/ventes.sql)
--
-- Règle : fenêtre k (k = 0 la plus récente) = 12 mois ]M - 12(k+1) ; M - 12k], M = dernier mois de ref_quarter
--         retours_k = Σ ITEM_NB par date de retour ; moyenne_k = (volume_k + volume_k+1 + volume_k+2) / 3
--         ppm_k = retours_k × 1e6 / moyenne_k (vide si moyenne nulle)
--         CAI affichés = ceux qui ont des retours (fenêtres 0-3) OU un volume (fenêtres 0-5)  [how = outer]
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
    SELECT reference FROM retours_k WHERE k < 4
    UNION
    SELECT reference FROM volumes_k WHERE k < 6
),
fenetres AS (SELECT LEVEL - 1 AS k FROM dual CONNECT BY LEVEL <= 4)
SELECT c.reference,
       f.k                                                              AS fenetre,
       NVL(v0.qte, 0)                                                   AS ventes,
       (NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0)) / 3           AS moyenne_3,
       NVL(r.qte, 0)                                                    AS retours,
       CASE WHEN NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0) = 0 THEN NULL
            ELSE NVL(r.qte, 0) * 1000000 / ((NVL(v0.qte, 0) + NVL(v1.qte, 0) + NVL(v2.qte, 0)) / 3)
       END                                                              AS ppm
FROM cles c
CROSS JOIN fenetres f
LEFT JOIN retours_k r  ON r.reference = c.reference  AND r.k = f.k
LEFT JOIN volumes_k v0 ON v0.reference = c.reference AND v0.k = f.k
LEFT JOIN volumes_k v1 ON v1.reference = c.reference AND v1.k = f.k + 1
LEFT JOIN volumes_k v2 ON v2.reference = c.reference AND v2.k = f.k + 2
ORDER BY c.reference, f.k
