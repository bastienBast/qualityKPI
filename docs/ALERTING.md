# qualikpi.alerting — run d'alerte (reprise de bibeye `run_alert`)

Détection hebdomadaire de dérives sur les retours chargés : deux règles (Delta N, CSBO+), le contexte des
retours, puis l'écriture dans Oracle. Reprise **à l'identique** de bibeye (branche master), rangée dans la
trame qualikpi : noms de colonnes Oracle, requêtes `.sql` lisibles, aucun identifiant dans le repo.

`import qualikpi` ne charge jamais `alerting` : les utilisateurs des KPI n'ont rien à installer de plus.

## Installation

```bash
pip install -e ".[alerting]"        # oracledb (mode thin : pas de client Oracle), python-dateutil
```

PyMC, openturns, matplotlib, six, SQLAlchemy et cx_Oracle ne sont **plus nécessaires** : `run_alert` ne
s'en servait pas (ils n'étaient chargés que par `bibeye/__init__.py`).

## Connexion

Aucun identifiant dans le code. Dans l'ordre :

1. variables `QUALIKPI_ORACLE_USER`, `QUALIKPI_ORACLE_DSN` (`hote:port/service`), `QUALIKPI_ORACLE_PASSWORD`,
   `QUALIKPI_ORACLE_SCHEMA` (facultative) ;
2. fichier `QUALIKPI_ALERTING_CFG`, sinon `~/.config/qualikpi_alerting.cfg`, sinon **`~/.config/bibeye.cfg`**
   (l'ancien fichier fonctionne tel quel : sections `[DATABASE]`, `[TABLE] @db_scheme`, `[SPEC] @deflang`).

```ini
[DATABASE]
host = …
port = 1521
sid = …              ; ou service = …
user = …
password = …         ; facultatif (sinon variable d'environnement, sinon demandé au clavier)

[ALERTING]
schema = BI1_DM
langue = FRFR
```

Le fichier contient un mot de passe : `chmod 600`, et jamais dans un repo.

**Sur ton poste, pour la recette** : sans fichier .cfg, `run_alert` reprend la connexion du banc d'essai,
`sandbox/oracle.py` (USER, DSN, SCHEMA ; le mot de passe est demandé au lancement s'il n'y est pas). Un autre
fichier : `run_alert --oracle-py chemin/vers/oracle.py`. Le schéma utilisé est rappelé au lancement.

## Lancer

```bash
run_alert                                   # calcul + écriture (run hebdo)
run_alert --sans-export                     # calcul seul, aperçu dans la console
run_alert --date-chargement 2026-12-01 --date-alerte 15/12/2026
run_alert --annuler ~/.qualikpi/journal_alerting/20261222_100000_alertes.json
```

Script hebdo (même forme que `scripts/user/run_alert.sh` de bibeye) :

```bash
#!/bin/bash
miniconda_dir=$(dirname $(readlink -f $0))
source activate $miniconda_dir/miniconda/qualikpi
run_alert
```

Code de sortie 0 si tout va bien, 1 sinon ; l'erreur est ajoutée à `~/python_log.log` (`--log` pour changer).

## Version 2 : référence cluster, seuils en écarts-types, plusieurs algorithmes, synthèse

`run_alert --version v2` (la v1, validée, reste la version par défaut et ne change pas).

| | v1 | v2 |
|---|---|---|
| Maille | CAI × zone × RD × vie | **identique**, sauf COHORTE et PROJECTION_USINE : CAI × **usine** × RD (vie N, zone « * ») |
| Référence Delta N | la catégorie TB × ligne produit, **CAI compris** | le **cluster** (CLUSTER_RESULT), **sans le CAI** ; sans cluster connu : la catégorie TB × ligne produit, sans le CAI |
| Seuil Delta N | en retours (THRESHOLD_DELTAN) | en **écarts-types** (STAT, 3 par défaut) + au moins 3 retours le dernier mois ; FIXE reste possible |
| Paramétrage | ligne produit × zone × ARD × vie, correspondance exacte | 10 filtres cumulables (CAI, ligne produit, catégorie, sculpture, cluster, zone, ARD, RD, vie, usine), vide ou `*` = tout, la ligne la plus précise s'applique |

### Vue d'ensemble

Schéma détaillé dans FigJam : « Alerting qualikpi - flux v1 et v2 ».

```mermaid
flowchart LR
  subgraph oracle["Oracle (lecture seule)"]
    retours18["Retours 18 mois, par mois de retour"]
    retoursProj["Retours 6 ans agrégés par fabrication x âge"]
    ventes["Ventes BI1_F_SALES"]
    retoursUsine["Retours neufs 6 ans par usine, fabrication x âge"]
    production["Production BI1_F_PRODUCTION"]
  end
  subgraph reglages["Réglages (datasets Dataiku ou CSV)"]
    param["alert_param_v2 : seuils"]
    scope["alert_scope_v2 : algorithmes par périmètre"]
    clusters["Clusters : CAI vers CLUSTER_RESULT"]
  end
  choix{"Algorithmes actifs sur le périmètre ?"}
  subgraph algos["Algorithmes par zone : CAI x zone x RD x vie"]
    deltaN["DELTA_N : part du RD vs cluster sans le CAI, z 6 trimestres et dernier mois > 3"]
    csbo["CSBO : retours Q/L/Z du dernier mois > seuil"]
    cusum["CUSUM : part du RD vs son propre passé, à âge égal, cumul > 5"]
    emergence["EMERGENCE : 3 derniers mois vs 12 précédents, à âge égal"]
    cohortePart["COHORTE_PART (sur demande) : part du RD d'un trimestre de fabrication vs les autres"]
    funnel["FUNNEL : taux retours / ventes 18 mois vs cluster (vies N et C)"]
    projection["PROJECTION : 3 dernières cohortes sur les ventes, projetées à 5 ans vs cluster (vies N et C)"]
  end
  subgraph algosUsine["Algorithmes par usine : CAI x PLANT_C x RD, vie N, zone *"]
    cohorte["COHORTE : ppM d'un trimestre de fabrication vs trimestres plus anciens, à âge égal"]
    projUsine["PROJECTION_USINE : 3 dernières cohortes sur la production vs cluster toutes usines"]
  end
  filtreCharge{"Retours du RD chargés le dernier mois ?"}
  filtreMois{"Déjà levée ce mois par cet algorithme ?"}
  ignore["Pas d'alerte"]
  subgraph sorties["Sorties v2 (datasets Dataiku, historisés par ALERT_DATE)"]
    rule["alert_rule_v2 : une ligne par algorithme déclenché, PLANT_C pour les alertes par usine"]
    board["alert_board_v2 : synthèse, tri par NB_RULES"]
    detail["alert_delta_n_v2 : détail Delta N par âge"]
  end
  futur["Plus tard : BI1_F_ALERT_BOARD, table unique"]

  retours18 --> choix
  retoursProj --> choix
  ventes --> choix
  retoursUsine --> choix
  production --> choix
  scope --> choix
  clusters --> choix
  choix --> deltaN
  choix --> csbo
  choix --> cusum
  choix --> emergence
  choix --> cohorte
  choix --> cohortePart
  choix --> projUsine
  choix --> funnel
  choix --> projection
  param -.->|"seuil de la ligne la plus précise"| algos
  param -.-> algosUsine
  deltaN --> filtreCharge
  csbo --> filtreCharge
  cusum --> filtreCharge
  emergence --> filtreCharge
  cohorte --> filtreCharge
  cohortePart --> filtreCharge
  projUsine --> filtreCharge
  funnel --> filtreCharge
  projection --> filtreCharge
  filtreCharge -->|"non"| ignore
  filtreCharge -->|"oui"| filtreMois
  filtreMois -->|"oui"| ignore
  filtreMois -->|"non"| rule
  rule --> board
  deltaN -.-> detail
  rule -.->|"relu au run suivant"| filtreMois
  board -.-> futur
```

Delta N et CSBO viennent de la v1 ; en v2, Delta N compare au cluster sans le CAI, avec un seuil en écarts-types. COHORTE et PROJECTION_USINE travaillent par usine (production), les autres par zone. Les seuils par défaut sont dans le tableau ci-dessous.

### Les algorithmes

| Algorithme | Compare | Maille | Déclenche si (réglage par défaut) |
|---|---|---|---|
| `DELTA_N` | la part du RD dans les retours du CAI à celle de son **cluster** (même zone, vie, âge), **sans le CAI** | zone | **STAT par défaut** : z 6 trimestres et z dernier mois > Z_THRESHOLD (3), ≥ MIN_RETURNS (3) retours le dernier mois ; FIXE (si demandé) : retours en trop > THRESHOLD (5) |
| `CSBO` | les retours Q/L/Z (ARD 3, 4, 9) du dernier mois à un seuil | zone | CS > THRESHOLD (5) |
| `CUSUM` | la part du RD dans les retours du CAI à **son propre passé** (mois 6 à 17), mois après mois, **à âge égal** | zone | cumul S > THRESHOLD (5), dernier mois au-dessus de l'attendu, ≥ MIN_RETURNS (3) retours du RD le dernier mois |
| `EMERGENCE` | les 3 derniers mois aux 12 précédents, **à âge égal** | zone | observé / attendu ≥ THRESHOLD (1,5), écart > Z_THRESHOLD (3), ≥ MIN_RETURNS (5) retours récents ; RD absent avant = « nouveau » (999) |
| `COHORTE` | le **ppM** d'un **trimestre de fabrication** (retours / **production**) aux trimestres plus anciens du même CAI × usine, **à âge égal** (âges que tous les pneus du trimestre ont atteints) ; test exact (binomial), qui tient compte des petits nombres et de l'incertitude de la référence | **usine**, vie N | ppM / ppM de référence ≥ THRESHOLD (1,5), écart > Z_THRESHOLD (3, corrigé des 8 trimestres testés), ≥ MIN_RETURNS (5) retours du RD dans le trimestre |
| `COHORTE_PART` | l'ancienne COHORTE : la **part** du RD d'un trimestre de fabrication à ses autres fabrications, à âge égal (tranches de 6 mois) ; retours seuls, sans production. **Sur demande** : ne tourne que là où `alert_scope_v2` la cite dans `RULES` | zone | observé / attendu ≥ THRESHOLD (1,5), écart > Z_THRESHOLD (3), ≥ MIN_RETURNS (5) retours du RD dans le trimestre |
| `FUNNEL` | le **taux brut** du RD (retours 18 mois / ventes 18 mois) à celui du cluster sans le CAI ; limites selon le volume. Biais assumé : un CAI en fin de vie paraît plus haut | zone, vies N et C | rapport ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3), ≥ MIN_RETURNS (5) retours du RD |
| `PROJECTION` | les **3 dernières cohortes** au cluster de la même cohorte (même âge), rapportées aux **ventes** ; ppM **projeté à maturité** (5 ans) avec la courbe du cluster : une dérive **dans la zone** | zone, vies N et C | rapport ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3), ≥ MIN_RETURNS (5) retours de la cohorte |
| `PROJECTION_USINE` | comme PROJECTION, rapportée à la **production** de l'année de fabrication ; référence : le cluster **toutes usines**, même année, sans ce CAI × usine : une dérive **de l'usine** | **usine**, vie N | rapport ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3), ≥ MIN_RETURNS (5) retours de la cohorte |

Pour tous : alerte seulement si des retours du RD ont été **chargés le dernier mois** (CREATION_DT).

**Fenêtres** : Delta N, CUSUM, EMERGENCE, COHORTE_PART et FUNNEL partagent **une seule lecture** : les retours des 18
derniers mois en **date de retour** (RETURN_DT), rangés par mois de retour. Les derniers mois sont incomplets
(retours pas encore chargés), mais ces règles comparent des parts ou des taux au cluster sur la même fenêtre.
PROJECTION lit 6 ans de retours **agrégés dans Oracle** par CAI × zone × RD × vie × année de fabrication × année
d'âge (`sql/v2/retours_projection_v2.sql`). COHORTE et PROJECTION_USINE partagent une lecture : les retours des
pneus neufs fabriqués depuis 6 ans, **agrégés dans Oracle** par CAI × usine de fabrication (`MANUFACT_PLANT_C`) × RD
× trimestre de fabrication × trimestre d'âge (`sql/v2/retours_usine_v2.sql`), et la production par CAI × usine ×
trimestre (`sql/v2/production_alertes_v2.sql`, BI1_F_PRODUCTION : RUNNING_PROD_QT + INDUS_TESTING_PROD_QT). Le run
affiche la **durée** de chaque étape.

**Par usine** (COHORTE, PROJECTION_USINE) : un défaut de fabrication se voit à l'usine, quelle que soit la zone de
vente. Les retours de toutes les zones comptent ; l'alerte porte `PLANT_C` et la zone `*`. Dans les tables de
paramètres et de périmètres, une ligne filtrée sur une zone ne s'applique pas à ces deux algorithmes (et une ligne
filtrée sur une usine ne s'applique qu'à eux). Vies C et R : pas encore (leur production est dans une autre table).

**À âge égal** (CUSUM, EMERGENCE, COHORTE_PART) : un RD tardif pèse plus dans les retours de pneus âgés. Chaque règle
calcule l'attendu tranche d'âge par tranche d'âge (retours de la période à cet âge × part de référence du RD au même
âge, lissée vers le cluster ou le CAI toutes tranches confondues quand elle repose sur peu de retours) et compare
l'observé à cet attendu ; la variance compte aussi l'incertitude de la référence. Tranches : classes de Delta N
(0-1, 1-3, 3-5, 5+ ans) pour CUSUM et EMERGENCE, 6 mois pour COHORTE_PART.

Tous travaillent par **groupe de dommage (RD)** : une alerte dit quel RD dérive. CUSUM et EMERGENCE rangent les
retours par **mois glissants de chargement** (le mois 0 = le dernier mois chargé) : c'est l'arrivée de nouveaux
retours qui déclenche l'alerte. Détail des calculs : `qualikpi/alerting/v2.py` et `historique.py`.

### Le paramétrage

- **`alert_param_v2`** (seuils) : filtres `CAI`, `PRODUCT_LINE_TB`, `CATEGORY_TB`, `SCULPTURE_C`,
  `CLUSTER_RESULT`, `GEOGRAPHIC_AREA_C`, `ARD_DAMAGE_GROUP_C`, `RD_DAMAGE_GROUP_C`, `LIFE_TYPE` (vide ou `*` = toutes les valeurs,
  plusieurs remplis = cumul ; CAI : les zéros de tête retirés par Excel sont tolérés) ; `RULE` (DELTA_N, CSBO, CUSUM, EMERGENCE), `METHOD` (FIXE, STAT : Delta N seulement),
  `THRESHOLD`, `Z_THRESHOLD`, `MIN_RETURNS` (sens selon l'algorithme : tableau ci-dessus ; colonne vide = réglage
  par défaut de l'algorithme), `ACTIVE` (0 = pas d'alerte sur ce périmètre), `COMMENTS`. La ligne la plus précise
  s'applique : d'abord le niveau produit le plus fin rempli (CAI > sculpture > cluster > catégorie > ligne
  produit), puis le nombre de filtres remplis, puis le RD avant l'ARD ; à égalité, la plus petite `PARAM_ID`
  (avertissement). Une ligne
  sur un CAI précis l'emporte donc toujours.
- **`alert_scope_v2`** (choix des algorithmes) : mêmes filtres + `RULES`, la liste des algorithmes à faire
  tourner sur ce périmètre (`DELTA_N;CUSUM`). **Aucune ligne, ou RULES vide : tous les algorithmes tournent.**
  La ligne la plus précise décide. Table absente : tous tournent (avertissement).

Les filtres choisissent **quel réglage** s'applique ; ils ne changent ni la maille (toujours CAI × zone) ni la
référence (toujours le cluster sans le CAI).

### Ce qui est écrit

| Table | Contenu |
|---|---|
| `alert_board_v2` | **la synthèse** : une ligne par CAI × zone × usine × RD × vie (une alerte par usine a sa propre ligne : zone `*`, `PLANT_C` rempli) ; `RULES_TRIGGERED` (ex. `DELTA_N + CUSUM`), `NB_RULES`, la valeur de chaque algorithme (`DELTA_N`, `Z_6Q`, `CS`, `CUSUM`, `EMERGENCE`, `FUNNEL`, `PROJECTION`, `PROJECTION_USINE`, `COHORTE`, `COHORTE_PART`), `RETURN_NB` et `QLZ_PERCENTAGE` du dernier mois (lignes par zone seulement). Triée par `NB_RULES` décroissant : plusieurs algorithmes d'accord = alerte plus solide |
| `alert_rule_v2` | une ligne par algorithme déclenché : `RULE`, `PLANT_C` (algorithmes par usine), `VALUE`, `SCORE` (écarts-types), seuil appliqué, `PARAM_ID`, `INFO` (phrase lisible : « part du RD 27 % le dernier mois contre 8 % en référence, hausse depuis 5 mois »). Sert aussi à ne pas relever une alerte le même mois (par algorithme) |
| `alert_delta_n_v2` | détail Delta N par classe d'âge |

### Mise en place

**Pas de tables v2 dans Oracle** (décision du 31/12/2026) : une seule table d'alertes, `BI1_F_ALERT_BOARD`. Les
tables de la v2 (seuils, choix des algorithmes, résultats) sont des **datasets Dataiku**
(`qualikpi.alerting.dataiku_dss`, voir `examples/dataiku_alerting_v2.py`) ou des CSV (section suivante). Plus tard,
`BI1_F_ALERT_BOARD` évoluera pour recevoir les alertes v2. Seuls les retours, les ventes et la projection se lisent
dans Oracle.

Seuils de départ : `parametres_v2_depuis_v1` (Dataiku) ou `run_alert --version v2 --initialiser-tables-v2` (CSV)
recopient l'ancien paramétrage : Delta N en STAT (l'ancien seuil reste dans THRESHOLD pour repasser en FIXE), CSBO+
en FIXE avec les mêmes seuils. Sans table des seuils : seuils par défaut (avertissement).

Table des clusters : `[ALERTING] table_clusters = …` dans le .cfg, `QUALIKPI_TABLE_CLUSTERS` ou
`--table-clusters` (colonnes CAI et CLUSTER_RESULT) ; sans elle, CLUSTER_RESULT est vide et une ligne de
paramètres qui filtre sur un cluster ne s'applique à rien.

Tester sans rien écrire (avec `--tables-v2`, ou `[ALERTING] tables_v2` dans le .cfg) :
```bash
run_alert --version v2 --sans-export
run_alert --version v2 --forcer-methode FIXE --sans-export           # seuil fixe partout, lignes comprises
run_alert --version v2 --sans-export --diagnostic diag_delta_n.csv   # toutes les cases Delta N, triées par z
run_alert --version v2 --rejouer 01/12/2026,08/12/2026,15/12/2026 --sortie rejeu_v2
```
Le rejeu de la v2 se compare par défaut à la production (v1) : la synthèse v2 est à la même maille que le tableau
v1 ; on compare **qui** est en alerte (« les deux », « seulement en base », « seulement au rejeu ») avec, pour
chaque alerte, les algorithmes qui l'ont levée de chaque côté (`RULES_BASE` : DELTA_N / CSBO de la v1 ;
`RULES_TRIGGERED_REJEU` : algorithmes v2). `--base v1-recalcul` compare à la v1 recalculée le même jour (utile quand la base n'a rien ce jour-là), et
`--sans-historique` fait partir les deux versions de zéro (sans les alertes déjà levées dans le mois). `--base v2` compare aux
tables v2 (datasets ou CSV), valeurs comprises. Plusieurs dates : rejouées dans l'ordre, les alertes d'une semaine rejouée
comptent comme déjà levées pour les suivantes ; `synthese.csv` résume semaine par semaine.

FUNNEL et PROJECTION lisent les ventes (`sql/v2/ventes_alertes_v2.sql` : BI1_F_SALES, premières montes +
remplacement + provisioning, par CAI × zone × mois) ; ce sont des ventes de pneus neufs, donc ces deux règles
portent sur les types de vie N et C. Un algorithme coupé partout dans `alert_scope_v2` ne lit pas ses données.

## Tables v2 en CSV (Azure ou dossier local), hors Dataiku

Les **retours** restent lus dans Oracle ; les tables propres à la v2 sont des CSV (`qualikpi/alerting/stockage.py`) :
`alert_param_v2.csv` (seuils), `alert_scope_v2.csv` (choix des algorithmes), et, écrits par le run,
`alert_rule_v2.csv`, `alert_board_v2.csv`, `alert_delta_n_v2.csv`. Séparateur « ; », dates JJ/MM/AAAA : ils
s'ouvrent et se modifient dans Excel (virgule décimale acceptée).

Emplacement : `--tables-v2` ou, une fois pour toutes, dans le .cfg :
```ini
[ALERTING]
tables_v2 = azure://COMPTE/CONTENEUR/dossier/alerting_v2     ; ou un dossier local : C:\Users\moi\alerting_v2
clusters  = azure://COMPTE/CONTENEUR/dossier/clusters.csv    ; fichier ou dossier de .csv (CAI, CLUSTER_RESULT)
```
Azure : même connexion que les clusters du banc (ton compte, `pip install azure-identity
azure-storage-file-datalake`) ; il faut le **droit d'écrire** dans le dossier, sinon utiliser un dossier local.

```bat
run_alert --version v2 --tables-v2 azure://… --initialiser-tables-v2   :: crée alert_param_v2 (repris de la v1) et alert_scope_v2
run_alert --version v2 --tables-v2 azure://… --clusters azure://… --sans-export
run_alert --version v2 --tables-v2 azure://… --clusters azure://…      :: écrit les 3 tables (historique)
run_alert --version v2 --tables-v2 azure://… --effacer-jour 22/12/2026 :: annule le run du jour
run_alert --version v2 --tables-v2 azure://… --rejouer 08/12/2026,15/12/2026 --sortie rejeu_v2
```

## Dans Dataiku (tester sur les données de production sans toucher à la production)

`qualikpi.alerting.dataiku_dss` : le run v2 lit Oracle **par une connexion Dataiku** (son nom, aucun mot de
passe dans le code) et écrit ses résultats dans des **datasets du projet** (PostgreSQL ou autre). Rien n'est
écrit dans Oracle. Trois recettes prêtes à copier : `examples/dataiku_alerting_v2.py`.

| Recette | Ce qu'elle fait |
|---|---|
| paramètres (une fois) | `parametres_v2_depuis_v1` : reprend BI1_R_ALERT_PARAM de la production au format v2 dans un dataset (`alert_param_v2`), à compléter ensuite |
| run hebdo | `run_alert_dataiku(connexion_oracle=…, datasets={…}, sorties={…})` : écrit `alert_delta_n_v2`, `alert_rule_v2`, `alert_board_v2` **en historique** (relancer le même jour remplace les lignes de ce jour) |
| comparaison | `rejouer_dataiku(connexion_oracle=…, jours=…)` : rejoue la v2 aux dates des runs de production et compare au tableau de production (BI1_F_ALERT_BOARD, lu dans Oracle) ; écrit les écarts dans un dataset |

- `datasets` : tables d'entrée lues dans Dataiku plutôt que dans Oracle (`parametres_v2`, `perimetres_v2`,
  `clusters`, …) : les tables v2 ne sont pas dans Oracle. Une table v2 non citée : seuils par défaut, aucune alerte déjà levée.
- Les alertes déjà levées dans le mois sont relues dans le dataset de sortie `regles`.
- Les requêtes sont celles du dossier `sql/` ; comme `SQLExecutor2` ne prend pas de variables liées, les valeurs
  (dates, listes de CAI) y sont écrites en littéraux SQL. Elles viennent des données, jamais d'une saisie.
- Code env : qualikpi + pandas, numpy, scipy, python-dateutil (oracledb n'est pas nécessaire).

## Comprendre un run : rapport HTML

Pour ceux qui règlent et surveillent les algorithmes (l'écran des alertes de la webapp sert à les traiter). Une page
HTML autonome (Plotly inclus, s'ouvre sans Internet), tirée du **journal** du run : pour chaque algorithme, toutes
les cases évaluées, alerte ou non, avec la **première condition manquée** (`qualikpi/alerting/journal.py`).

| Section | Contenu |
|---|---|
| 1. Bilan du run | alertes par algorithme, cases évaluées, déjà levées, quasi-alertes, coupées, inactives ; alertes communes à deux algorithmes ; évolution run après run (historique de `alert_rule_v2`) |
| 2. Les algorithmes | principe, ligne de paramètres appliquée (défaut = aucune ligne), issue des cases (où elles s'arrêtent), distance au seuil (critère principal / seuil) |
| 3. Pourquoi cette alerte | les alertes les plus nettes de chaque algorithme : valeurs, ligne de paramètres, graphique du calcul (classes d'âge Delta N, cumul CUSUM, ppM par trimestre COHORTE, funnel plot, ppM projeté) |
| 4. Pourquoi pas d'alerte | combien de cases s'arrêtent à chaque condition, cases les plus proches du seuil, cases demandées |
| 5. Calibrage | quasi-alertes (80 à 100 % du seuil, autres conditions remplies), alertes selon le seuil × 0,7 … × 1,5 |
| 6. Précision | part des alertes de chaque algorithme classées niveau 3, niveau 2 ou 3, pertinentes — dès que les alertes v2 seront qualifiées (argument `statuts`) |

Dans Dataiku, avec le run : `run_alert_dataiku(..., dossier_rapport="ID_DU_DOSSIER")` écrit
`alerting_v2_AAAAMMJJ.html` dans le dossier géré (même calcul, rien de plus à lancer). Ailleurs :
```bash
run_alert --version v2 --tables-v2 … --explication rapport_alerting.html      # rien n'est écrit dans les tables
```
En Python, pour une case précise :
```python
from qualikpi.alerting.explication import expliquer, pourquoi, rapport_html
expl = expliquer(source)                                   # calcule sans écrire
pourquoi(expl, cai="012345", rd="27", zone="EU")           # une ligne par algorithme : alerte, ou la raison
rapport_html(expl, "rapport.html", cases=[{"cai": "012345", "rd": "27", "usine": "U1"}])
```
Une case absente du journal n'a pas été évaluée : aucun retour du RD chargé le dernier mois, pas assez d'historique,
ou pas de ventes / production.

**Dans la webapp ATB** (page réservée « Algorithmes d'alerte ») : les mêmes contenus, lus dans le journal enregistré
à chaque run. Dans Dataiku : `run_alert_dataiku(..., journal=True)` écrit les datasets `alert_journal_v2`,
`alert_journal_classes_v2`, `alert_journal_trimestres_v2`, `alert_journal_runs_v2` (à créer dans le projet, comme
les autres tables v2 ; 26 derniers runs gardés). En recette : `run_alert --version v2 --tables-v2 <dossier>` les
écrit en CSV dans le dossier, que la webapp lit par la variable `ATB_JOURNAL_V2`.

## Rejouer un run passé et comparer à la production

```bash
run_alert --rejouer 15/12/2026                  # rejeu + comparaison, rien n'est écrit
run_alert --rejouer 15/12/2026 --sortie rejeu   # + les tables en CSV (rejeu, base, écarts)
```

Le rejeu voit la base telle qu'elle était ce jour-là : seulement les retours déjà chargés à cette date
(`TRUNC(CREATION_DT) <= jour`), dates de dernier retour / chargement calculées sur eux, alertes déjà levées
**avant** ce jour, `ALERT_DATE` = ce jour. Il compare ensuite aux lignes écrites en base avec cette
`ALERT_DATE` (`BI1_F_ALERT_BOARD`, `BI1_F_ALERT_DELTA_N`) : pour chaque alerte, « identique »,
« valeurs différentes », « seulement en base » ou « seulement au rejeu ».

En Python : `rejouer(source, "15/12/2026")` (alertes seules) ou `rejouer_et_comparer(source, jour, sortie=…)`.

À savoir pour lire les écarts :
- la base a pu changer depuis ce jour-là (retours corrigés ou supprimés, référentiels, table de
  paramètres) : le rejeu utilise les données d'aujourd'hui, filtrées à la date ;
- la production tourne encore avec une version de bibeye antérieure à master : un écart peut venir de cette
  version, pas de qualikpi.

## Banc des algorithmes : un scénario fictif aux anomalies connues

Pour vérifier que chaque algorithme trouve ce qu'il doit trouver, et les comparer sur les mêmes données :
`streamlit run sandbox/app.py`, page **Banc des algorithmes** (ou `sandbox/app_algos.py` seule). En Python :
`qualikpi.alerting.banc`.

- **Usines** : les CAI du scénario sont répartis en alternance sur deux usines (U1, U2), production = ventes de
  toutes les zones. PROJECTION_USINE n'a pas de cas dédié (indifférente sur les cas).
- **Scénario en mémoire** : 30 CAI fictifs (990001…) posés sur de vrais codes (sculptures, clusters, lignes produit,
  catégories, zones, pays, RD, ARD), proposés d'après ta table de paramètres v2 et modifiables. Ventes constantes,
  retours Poisson (taux par RD × délai Weibull). Rien n'est lu ni écrit en base pendant le calcul ; la sculpture et
  le cluster ne contiennent que les CAI du scénario, donc les références sont connues.
- **Cas injectés**, chacun sur son couple zone × RD :

  | cas | anomalie | doit alerter |
  |---|---|---|
  | SAUT | +15 fois le mois habituel le dernier mois (au moins 60 retours) | Delta N v1, Delta N v2 |
  | CSBO | 30 retours Q / L / Z le dernier mois (ARD 3, 4 ou 9) | CSBO+ v1, CSBO v2 |
  | DERIVE | ×2,2 depuis 6 mois | CUSUM v2 |
  | NOUVEAU | RD jamais vu : 8 retours par mois depuis 3 mois | EMERGENCE v2 |
  | COHORTE | un trimestre de fabrication ×4 (il y a 6 trimestres), RD minoritaire, toutes zones (défaut de fabrication) | COHORTE v2, COHORTE_PART v2 |
  | PROJECTION | l'année de fabrication précédente ×3 | PROJECTION v2 |
  | FUNNEL | taux ×5 sur les 12 derniers mois | FUNNEL v2 |

  Les autres CAI sont des **témoins** : une alerte sur un témoin est une fausse alerte. Sur un cas, un algorithme
  qui n'est pas attendu est « indifférent » (il peut réagir sans erreur).
- **Paramètres** : tes tables (paramètres et périmètres v2 sur Azure, `BI1_R_ALERT_PARAM` en recette), modifiables
  à l'écran sur une copie ; l'écran montre la ligne appliquée à chaque cas.
- **Résultats** par algorithme : résumé (cas trouvés, fausses alertes), contrôle cas par cas (valeur obtenue et
  valeur attendue calculée à la main quand elle est comparable), tableau complet des alertes ; tableau de
  comparaison cas × algorithmes.
- **Enregistrer / rejouer** : `sandbox/scenarios/<nom>/` (ignoré par Git : contient tes paramètres) garde les
  données, les paramètres, les alertes et le contrôle. Rejouer relance le code actuel et liste les écarts (alertes
  nouvelles, disparues, de valeur changée).

Avec les réglages par défaut, les neuf algorithmes trouvent leur cas sur les graines 0 à 7 ; Delta N v1 (seuil
FIXE de 5 retours) lève aussi des alertes sur des témoins, les algorithmes v2 presque aucune.

## Les règles

| Règle | Fichier | En bref |
|---|---|---|
| Delta N | `delta_n.py` | un CAI a plus de retours d'un groupe de dommage que sa catégorie ne le laisse attendre (6 derniers trimestres) **et** ce mois-ci |
| CSBO+ | `csbo.py` | trop de retours Q / L / Z (ARD 3, 4, 9) chargés sur le dernier mois |
| Contexte | `contexte.py` | retours du dernier mois (total, part Q/L/Z) des CAI en alerte |
| Enchaînement | `run.py` | Delta N + CSBO+, assemblage, contexte, écriture |

Seuils : `BI1_R_ALERT_PARAM` (ligne produit × ARD × zone × type de vie), 5 par défaut. Une alerte déjà levée
le même mois calendaire n'est pas relevée. Types de vie : N (neuf, `RETREAD_RANK = 0`), R (rechapé, `> 0`),
C (carcasse, `>= 0`). Langue des référentiels : `FRFR` (comme bibeye ; qualikpi utilise `ENEN`).

Correspondance des noms (bibeye → Oracle) : ZGEO → GEOGRAPHIC_AREA_C, GRD → RD_DAMAGE_GROUP_C,
ARD → ARD_DAMAGE_GROUP_C, LP → PRODUCT_LINE_TB, CATEG → CATEGORY_TB, KIND → LIFE_TYPE, AAFAB → YEAR_NUM,
AGE → AGE_MONTH, AGE_CLASS → FAMILY_AGE.

## Ce qui change par rapport à bibeye master (sans changer les alertes)

| bibeye master | qualikpi.alerting | Pourquoi |
|---|---|---|
| SQL construit par morceaux, valeurs collées dans le texte | `sql/*.sql` lisibles + binds | lisible, copiable dans SQL Developer, pas d'injection |
| `cx_Oracle` + appels SQLAlchemy (`connect.engine`, `connect.execute`) | `oracledb` | le code master **plantait sur Oracle** (ces appels n'existent pas sur une connexion cx_Oracle) |
| tableau des alertes avec `TEV_PERCENTAGE`, `TEV_ESP` | colonnes laissées vides (NULL) | l'alerte TEV n'existe plus : master plantait à l'écriture |
| deux écritures validées séparément | une transaction + journal (`--annuler`) | tout ou rien |
| `setup.py` : `bibeye.alerts:run_alert` | `qualikpi.alerting.run:main` | le module `alerts.py` n'existe plus |
| mode test PostgreSQL, `pdb` | validation sur la recette Oracle, `--sans-export` | |
| `df["col"].fillna(…, inplace=True)` | `df["col"] = df["col"].fillna(…)` | sans effet avec pandas 3 |

Non repris (hors `run_alert`) : `set_priors`, `run-msy-projection`, `hierarchical.py`, `likelihood.py`,
`tev_model.py`, les lectures / écritures de projections, `read_sales_for_alerts`.

## Vérifications

- `pytest tests/alerting` : règles sur des données d'essai (dérives injectées détectées, alerte du mois non
  relevée), mise en forme des retours, SQL généré, lignes écrites, connexion.
- **Reprise validée le 22/12/2026 sur la recette** : bibeye master (son propre SQL) et qualikpi.alerting,
  lancés sur la même base, écrivaient exactement les mêmes lignes (15 dans BI1_F_ALERT_DELTA_N, 21 dans
  BI1_F_ALERT_BOARD) ; écriture, relance du même mois (aucune alerte relevée) et annulation contrôlées. La
  copie de référence de bibeye et le script `comparer_recette.py` ont ensuite été retirés : ils restent dans
  l'historique Git (commit de la reprise) si une comparaison doit être refaite.
- Avant chaque modification d'une règle : `run_alert --sans-export` avant / après sur la recette.
