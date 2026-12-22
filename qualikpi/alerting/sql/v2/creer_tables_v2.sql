-- =============================================================================
-- Alerting v2 : tables de TEST, à côté de celles de bibeye (qui restent utilisées par la production).
-- À lancer une fois dans SQL Developer (schéma BI1_DM, ou le schéma de recette), par toi ou un DBA.
-- Tailles des VARCHAR2 : larges par prudence, à ajuster aux colonnes sources si besoin.
-- =============================================================================

-- 1. Paramétrage : une ligne = filtres (vide = toutes les valeurs, plusieurs colonnes remplies = cumul)
--    + règle + méthode. La ligne la plus précise s'applique : niveau produit le plus fin (CAI > sculpture >
--    cluster > catégorie > ligne produit), puis nombre de filtres remplis, puis RD avant ARD ; à égalité, la
--    plus petite PARAM_ID. Vide ou * = toutes les valeurs. ACTIVE = 0 sur la ligne choisie : pas d'alerte.
CREATE TABLE BI1_DM.BI1_R_ALERT_PARAM_V2 (
    PARAM_ID            NUMBER(10)      NOT NULL,
    RULE                VARCHAR2(20)    NOT NULL,      -- DELTA_N, CSBO, CUSUM, EMERGENCE
    CAI                 VARCHAR2(50),                  -- un CAI précis (vide ou * = tous)
    PRODUCT_LINE_TB     VARCHAR2(50),
    CATEGORY_TB         VARCHAR2(100),
    SCULPTURE_C         VARCHAR2(50),
    CLUSTER_RESULT      VARCHAR2(100),
    GEOGRAPHIC_AREA_C   VARCHAR2(50),
    ARD_DAMAGE_GROUP_C  VARCHAR2(50),
    RD_DAMAGE_GROUP_C   VARCHAR2(50),                  -- plus précis que l'ARD
    LIFE_TYPE           VARCHAR2(5),                   -- N, R ou C
    METHOD              VARCHAR2(4),                   -- FIXE ou STAT ; vide = défaut (Delta N : STAT)
    THRESHOLD           NUMBER,    -- DELTA_N FIXE / CSBO : retours ; CUSUM : seuil h (5) ; EMERGENCE : rapport (1,5)
    Z_THRESHOLD         NUMBER,    -- DELTA_N STAT, EMERGENCE : nombre d'écarts-types (3)
    MIN_RETURNS         NUMBER,    -- retours minimum (dernier mois ; EMERGENCE : 3 derniers mois)
    ACTIVE              NUMBER(1)       DEFAULT 1 NOT NULL,
    COMMENTS            VARCHAR2(400),
    UPDATED_BY          VARCHAR2(50),
    UPDATED_DT          DATE            DEFAULT SYSDATE,
    CONSTRAINT PK_ALERT_PARAM_V2 PRIMARY KEY (PARAM_ID),
    CONSTRAINT CK_ALERT_PARAM_V2_RULE CHECK (RULE IN ('DELTA_N', 'CSBO', 'CUSUM', 'EMERGENCE', 'FUNNEL',
                                                      'PROJECTION', 'COHORTE')),
    CONSTRAINT CK_ALERT_PARAM_V2_METHOD CHECK (METHOD IN ('FIXE', 'STAT')),
    CONSTRAINT CK_ALERT_PARAM_V2_ACTIVE CHECK (ACTIVE IN (0, 1))
);

-- Reprise de l'ancien paramétrage, point de départ du test :
-- - Delta N : méthode STAT (3 écarts-types, 3 retours le dernier mois) ; l'ancien seuil est gardé dans
--   THRESHOLD : il resservira si l'on remet la ligne en FIXE (UPDATE … SET METHOD = 'FIXE') ;
-- - CSBO+ : méthode FIXE, mêmes seuils.
INSERT INTO BI1_DM.BI1_R_ALERT_PARAM_V2
       (PARAM_ID, RULE, PRODUCT_LINE_TB, GEOGRAPHIC_AREA_C, ARD_DAMAGE_GROUP_C, LIFE_TYPE, METHOD, THRESHOLD,
        Z_THRESHOLD, MIN_RETURNS, COMMENTS, UPDATED_BY)
SELECT ROWNUM, 'DELTA_N', PRODUCT_LINE_TB, GEOGRAPHIC_AREA_C, ARD_DAMAGE_GROUP_C, LIFE_TYPE, 'STAT',
       THRESHOLD_DELTAN, 3, 3, 'repris de BI1_R_ALERT_PARAM (seuil v1 dans THRESHOLD)', USER
FROM BI1_DM.BI1_R_ALERT_PARAM
WHERE THRESHOLD_DELTAN IS NOT NULL;

INSERT INTO BI1_DM.BI1_R_ALERT_PARAM_V2
       (PARAM_ID, RULE, PRODUCT_LINE_TB, GEOGRAPHIC_AREA_C, ARD_DAMAGE_GROUP_C, LIFE_TYPE, METHOD, THRESHOLD,
        COMMENTS, UPDATED_BY)
SELECT 100000 + ROWNUM, 'CSBO', PRODUCT_LINE_TB, GEOGRAPHIC_AREA_C, ARD_DAMAGE_GROUP_C, LIFE_TYPE, 'FIXE',
       THRESHOLD_CSBO, 'repris de BI1_R_ALERT_PARAM', USER
FROM BI1_DM.BI1_R_ALERT_PARAM
WHERE THRESHOLD_CSBO IS NOT NULL;

-- Exemple : revenir à l'ancienne méthode (seuil fixe en retours) sur la ligne produit TC
-- INSERT INTO BI1_DM.BI1_R_ALERT_PARAM_V2 (PARAM_ID, RULE, PRODUCT_LINE_TB, METHOD, THRESHOLD, COMMENTS)
-- VALUES (900001, 'DELTA_N', 'TC', 'FIXE', 5, 'TC en seuil fixe');

-- 2. Choix des algorithmes : une ligne = filtres (comme les paramètres) + RULES = liste des algorithmes à
--    faire tourner sur ce périmètre, séparés par ; (ex. 'DELTA_N;CUSUM'). RULES vide, ou aucune ligne : tous.
--    La ligne la plus précise s'applique (précision égale : la plus petite SCOPE_ID).
CREATE TABLE BI1_DM.BI1_R_ALERT_SCOPE_V2 (
    SCOPE_ID            NUMBER(10)      NOT NULL,
    CAI                 VARCHAR2(50),
    PRODUCT_LINE_TB     VARCHAR2(50),
    CATEGORY_TB         VARCHAR2(100),
    SCULPTURE_C         VARCHAR2(50),
    CLUSTER_RESULT      VARCHAR2(100),
    GEOGRAPHIC_AREA_C   VARCHAR2(50),
    ARD_DAMAGE_GROUP_C  VARCHAR2(50),
    RD_DAMAGE_GROUP_C   VARCHAR2(50),
    LIFE_TYPE           VARCHAR2(5),
    RULES               VARCHAR2(200),
    COMMENTS            VARCHAR2(400),
    UPDATED_BY          VARCHAR2(50),
    UPDATED_DT          DATE            DEFAULT SYSDATE,
    CONSTRAINT PK_ALERT_SCOPE_V2 PRIMARY KEY (SCOPE_ID)
);
-- Exemple : sur la ligne produit TC, seulement Delta N et CUSUM
-- INSERT INTO BI1_DM.BI1_R_ALERT_SCOPE_V2 (SCOPE_ID, PRODUCT_LINE_TB, RULES, COMMENTS)
-- VALUES (1, 'TC', 'DELTA_N;CUSUM', 'test');

-- 3. Une ligne par algorithme déclenché (sert aussi à ne pas relever une alerte le même mois)
CREATE TABLE BI1_DM.BI1_F_ALERT_RULE_V2 (
    ALERT_DATE          DATE            NOT NULL,
    RULE                VARCHAR2(20)    NOT NULL,
    CAI                 VARCHAR2(50)    NOT NULL,
    GEOGRAPHIC_AREA_C   VARCHAR2(50),
    RD_DAMAGE_GROUP_C   VARCHAR2(50)    NOT NULL,
    LIFE_TYPE           VARCHAR2(5),
    VALUE               NUMBER,          -- DELTA_N : retours en trop (observés − attendus) ; CSBO : retours Q/L/Z ; CUSUM : S ;
                                         -- EMERGENCE : rapport des parts (999 = RD nouveau) ;
                                         -- FUNNEL : taux CAI / taux cluster ; PROJECTION : ppM projeté ;
                                         -- COHORTE : rapport des parts trimestre / autres fabrications
    SCORE               NUMBER,          -- écarts-types (z) de l'algorithme
    THRESHOLD           NUMBER,          -- seuil appliqué
    RETURNS_MONTH       NUMBER,          -- retours du dernier mois (RD)
    METHOD              VARCHAR2(4),
    PARAM_ID            NUMBER(10),
    INFO                VARCHAR2(400)    -- phrase lisible : ce qui a déclenché
);

-- 4. Synthèse des alertes v2 : une ligne par CAI × zone × groupe de dommage × type de vie
CREATE TABLE BI1_DM.BI1_F_ALERT_BOARD_V2 (
    ALERT_DATE          DATE            NOT NULL,
    CAI                 VARCHAR2(50)    NOT NULL,
    GEOGRAPHIC_AREA_C   VARCHAR2(50),
    RD_DAMAGE_GROUP_C   VARCHAR2(50)    NOT NULL,
    LIFE_TYPE           VARCHAR2(5),
    RULES_TRIGGERED     VARCHAR2(200),   -- ex. 'DELTA_N + CUSUM'
    NB_RULES            NUMBER(2),
    DELTA_N             NUMBER,
    Z_6Q                NUMBER,
    CS                  NUMBER,
    CUSUM               NUMBER,
    EMERGENCE           NUMBER,
    FUNNEL              NUMBER,          -- taux du CAI / taux du cluster (12 mois, rapporté aux ventes)
    PROJECTION          NUMBER,          -- ppM projeté à maturité de la pire cohorte récente
    COHORTE             NUMBER,          -- rapport des parts : trimestre de fabrication / autres fabrications
    RETURN_NB           NUMBER,          -- retours du dernier mois (CAI × zone × RD × vie)
    QLZ_PERCENTAGE      NUMBER,
    ALERT_STATUS        VARCHAR2(50),
    ALERT_COMMENT       VARCHAR2(400)
);

-- 5. Détail Delta N v2 (une ligne par classe d'âge)
CREATE TABLE BI1_DM.BI1_F_ALERT_DELTA_N_V2 (
    ALERT_DATE          DATE            NOT NULL,
    CAI                 VARCHAR2(50)    NOT NULL,
    GEOGRAPHIC_AREA_C   VARCHAR2(50),
    RD_DAMAGE_GROUP_C   VARCHAR2(50)    NOT NULL,
    LIFE_TYPE           VARCHAR2(5),
    FAMILY_AGE          VARCHAR2(10),
    OBSERVED            NUMBER,
    EXPECTED            NUMBER,
    DELTA_N             NUMBER
);
