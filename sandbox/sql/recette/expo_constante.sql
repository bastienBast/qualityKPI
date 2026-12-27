-- =============================================================================
-- RECETTE EXPOSITION CONSTANTE — calcul indépendant en SQL, à comparer à qualikpi (KPI constant_exposure)
--
-- Paramètres : :cais, :ref_quarter, :exposure, :date_debut, :date_fin, :ym_debut (voir iqle.sql)
--              :limites   seuils d'âge en trimestres, séparés par des virgules ('1,3,5,7,12')
--
-- Règle (granularité trimestre) :
--   âge = trimestre de retour − trimestre de fabrication (retours sans date de fabrication valide ignorés)
--   cohorte = trimestre de RETOUR si exposure = 'sales' (règle ATB), trimestre de FABRICATION si 'production'
--   pour chaque seuil e et chaque trimestre T du dénominateur (ventes ou production) tel que T ≤ ref − e :
--     retours = Σ ITEM_NB des retours de la cohorte T d'âge ≤ e
--     ppm = retours / volume du trimestre T × 1e6 (vide si volume nul)
-- =============================================================================
WITH params AS (
    SELECT TO_NUMBER(SUBSTR(:ref_quarter, 1, 4)) * 4 + TO_NUMBER(SUBSTR(:ref_quarter, 6, 1)) - 1 AS ref_idx
    FROM dual
),
limites AS (
    SELECT TO_NUMBER(TRIM(REGEXP_SUBSTR(:limites, '[^,]+', 1, LEVEL))) AS e
    FROM dual
    CONNECT BY REGEXP_SUBSTR(:limites, '[^,]+', 1, LEVEL) IS NOT NULL
),
retours AS (
    SELECT NVL(r.ITEM_NB, 0) AS qte,
           EXTRACT(YEAR FROM r.RETURN_DT) * 4 + FLOOR((EXTRACT(MONTH FROM r.RETURN_DT) - 1) / 3) AS ret_q,
           TRUNC(r.MANUFACT_YEAR_MONTH / 100) * 4 + FLOOR((MOD(r.MANUFACT_YEAR_MONTH, 100) - 1) / 3) AS fab_q
    FROM BI1_DM.BI1_F_CLIENT_RETURN PARTITION (VALUE_OTHERS) r
    WHERE r.RETURN_DT >= TO_DATE(:date_debut, 'YYYY-MM-DD')
      AND r.RETURN_DT < TO_DATE(:date_fin, 'YYYY-MM-DD') + 1
      AND INSTR(',' || :cais || ',', ',' || TRIM(r.CAI) || ',') > 0
      AND r.MANUFACT_YEAR_MONTH BETWEEN 199001 AND TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND MOD(r.MANUFACT_YEAR_MONTH, 100) BETWEEN 1 AND 12
),
cohortes AS (
    SELECT CASE WHEN :exposure = 'sales' THEN ret_q ELSE fab_q END AS cohorte_q, ret_q - fab_q AS age, qte
    FROM retours
),
volumes AS (
    SELECT TRUNC(s.YEAR_MONTH / 100) * 4 + FLOOR((MOD(s.YEAR_MONTH, 100) - 1) / 3) AS q,
           NVL(s.SALES_FIRST_USE_QT, 0) + NVL(s.SALES_REPLACE_QT, 0) + NVL(s.SALES_PROVISIONING_QT, 0) AS qte
    FROM BI1_DM.BI1_F_SALES s
    WHERE :exposure = 'sales'
      AND s.YEAR_MONTH >= :ym_debut AND MOD(s.YEAR_MONTH, 100) BETWEEN 1 AND 12
      AND s.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND INSTR(',' || :cais || ',', ',' || TRIM(s.CAI) || ',') > 0
    UNION ALL
    SELECT TRUNC(p.YEAR_MONTH / 100) * 4 + FLOOR((MOD(p.YEAR_MONTH, 100) - 1) / 3),
           NVL(p.RUNNING_PROD_QT, 0) + NVL(p.INDUS_TESTING_PROD_QT, 0)
    FROM BI1_DM.BI1_F_PRODUCTION p
    WHERE :exposure = 'production'
      AND p.YEAR_MONTH >= :ym_debut AND MOD(p.YEAR_MONTH, 100) BETWEEN 1 AND 12
      AND p.YEAR_MONTH <= TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM'))
      AND INSTR(',' || :cais || ',', ',' || TRIM(p.CAI) || ',') > 0
),
denominateur AS (SELECT q, SUM(qte) AS volume FROM volumes GROUP BY q),
numerateur AS (
    SELECT l.e, c.cohorte_q, SUM(c.qte) AS retours
    FROM cohortes c JOIN limites l ON c.age <= l.e
    GROUP BY l.e, c.cohorte_q
)
SELECT TRUNC(d.q / 4) || 'Q' || (MOD(d.q, 4) + 1)                                  AS trimestre,
       l.e                                                                         AS seuil,
       NVL(n.retours, 0)                                                           AS retours,
       d.volume,
       CASE WHEN d.volume <> 0 THEN NVL(n.retours, 0) / d.volume * 1000000 END     AS ppm
FROM denominateur d
CROSS JOIN limites l
CROSS JOIN params p
LEFT JOIN numerateur n ON n.e = l.e AND n.cohorte_q = d.q
WHERE d.q <= p.ref_idx - l.e
ORDER BY d.q, l.e
