-- =============================================================================
-- RECETTE TEV — calcul indépendant en SQL, à comparer à qualikpi (KPI tev)
--
-- Paramètres : :cais, :ref_quarter, :exposure, :date_debut, :date_fin, :ym_debut (voir iqle.sql)
--              :extra_age   trimestres ajoutés en fin de courbe (1 par défaut)
--
-- Règle :
--   date de fabrication = MANUFACT_YEAR_MONTH (même contrôle de validité que sql/retours.sql)
--   âge = trimestre de retour − trimestre de fabrication (retours d'âge négatif ignorés)
--   retours gardés jusqu'au trimestre ref_quarter + extra_age ; années de fabrication ≤ année de ref_quarter
--   pour l'année y : âges 0 … (ref_annee − y) × 4 + ref_trim − 1 + extra_age  (pointillé)
--                    complet si âge ≤ (ref_annee − 1 − y) × 4 + ref_trim − 1 + extra_age  (trait plein)
--   années sans aucun retour retirées
--   cum_ppm = retours cumulés / volume total de l'année y (ventes ou production) × 1e6
-- =============================================================================
WITH params AS (
    SELECT TO_NUMBER(SUBSTR(:ref_quarter, 1, 4))                                  AS ref_annee,
           TO_NUMBER(SUBSTR(:ref_quarter, 6, 1))                                  AS ref_trim,
           TO_NUMBER(SUBSTR(:ref_quarter, 1, 4)) * 4 + TO_NUMBER(SUBSTR(:ref_quarter, 6, 1)) - 1
                                                                                  AS ref_idx,
           TO_NUMBER(:extra_age)                                                  AS extra
    FROM dual
),
retours AS (
    SELECT NVL(r.ITEM_NB, 0) AS qte,
           EXTRACT(YEAR FROM r.RETURN_DT) * 4 + FLOOR((EXTRACT(MONTH FROM r.RETURN_DT) - 1) / 3) AS ret_q,
           TRUNC(r.MANUFACT_YEAR_MONTH / 100) * 4 + FLOOR((MOD(r.MANUFACT_YEAR_MONTH, 100) - 1) / 3) AS fab_q,
           TRUNC(r.MANUFACT_YEAR_MONTH / 100)                                    AS annee_fab
    FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
    WHERE r.RETURN_DT >= TO_DATE(:date_debut, 'YYYY-MM-DD')
      AND r.RETURN_DT < TO_DATE(:date_fin, 'YYYY-MM-DD') + 1
      AND INSTR(',' || :cais || ',', ',' || TRIM(r.CAI) || ',') > 0
      AND r.MANUFACT_YEAR_MONTH BETWEEN 199001 AND TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND MOD(r.MANUFACT_YEAR_MONTH, 100) BETWEEN 1 AND 12
),
par_age AS (
    SELECT x.annee_fab, x.ret_q - x.fab_q AS age, SUM(x.qte) AS retours
    FROM retours x CROSS JOIN params p
    WHERE x.ret_q - x.fab_q >= 0
      AND x.ret_q <= p.ref_idx + p.extra
      AND x.annee_fab <= p.ref_annee
    GROUP BY x.annee_fab, x.ret_q - x.fab_q
),
annees AS (
    SELECT annee_fab FROM par_age GROUP BY annee_fab HAVING SUM(retours) > 0
),
volumes AS (
    SELECT TRUNC(s.YEAR_MONTH / 100) AS annee,
           NVL(s.SALES_FIRST_USE_QT, 0) + NVL(s.SALES_REPLACE_QT, 0) + NVL(s.SALES_PROVISIONING_QT, 0) AS qte
    FROM BI1_DM.BI1_F_SALES s
    WHERE :exposure = 'sales'
      AND s.YEAR_MONTH >= :ym_debut AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
      AND s.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND INSTR(',' || :cais || ',', ',' || TRIM(s.CAI) || ',') > 0
    UNION ALL
    SELECT TRUNC(p.YEAR_MONTH / 100), NVL(p.RUNNING_PROD_QT, 0) + NVL(p.INDUS_TESTING_PROD_QT, 0)
    FROM BI1_DM.BI1_F_PRODUCTION p
    WHERE :exposure = 'production'
      AND p.YEAR_MONTH >= :ym_debut AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
      AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0
),
volume_annee AS (SELECT annee, SUM(qte) AS volume FROM volumes GROUP BY annee),
ages AS (SELECT LEVEL - 1 AS age FROM dual CONNECT BY LEVEL <= 400),
grille AS (
    SELECT a.annee_fab, g.age,
           CASE WHEN g.age <= GREATEST(0, (p.ref_annee - 1 - a.annee_fab) * 4 + p.ref_trim - 1 + p.extra)
                THEN 1 ELSE 0 END                                                 AS complet
    FROM annees a CROSS JOIN ages g CROSS JOIN params p
    WHERE g.age <= GREATEST(0, (p.ref_annee - a.annee_fab) * 4 + p.ref_trim - 1 + p.extra)
)
SELECT g.annee_fab                                                                 AS annee_fab,
       g.age,
       g.complet,
       NVL(b.retours, 0)                                                           AS retours,
       SUM(NVL(b.retours, 0)) OVER (PARTITION BY g.annee_fab ORDER BY g.age)       AS retours_cumules,
       v.volume,
       CASE WHEN NVL(v.volume, 0) > 0
            THEN SUM(NVL(b.retours, 0)) OVER (PARTITION BY g.annee_fab ORDER BY g.age) * 1000000 / v.volume
       END                                                                         AS ppm_cumule
FROM grille g
LEFT JOIN par_age b ON b.annee_fab = g.annee_fab AND b.age = g.age
LEFT JOIN volume_annee v ON v.annee = g.annee_fab
ORDER BY g.annee_fab, g.age
