# qualikpi

KPI de suivi des retours clients pour un service qualité industriel, avec beaucoup de références, des process multi-étapes et une production mondiale.

- **15 KPI** : des KPI de base (PPM, coût de non-qualité…) et des KPI innovants (exposition latente, projection à maturité, indice de silence, taux de récidive…).
- **Une entrée** : tes DataFrames, avec un *mapping* de colonnes. Tu n'as rien à renommer dans tes sources.
- **Plusieurs sorties pour chaque KPI** : `DataFrame`, graphe Plotly personnalisable, Markdown, JSON borné pour les agents.
- **Prêt pour Dataiku** : chargement des datasets, outil d'agent (`BaseAgentTool`) et outils LangChain.
- **Extensible** : un décorateur `@kpi` permet d'ajouter tes propres KPI, qui deviennent aussitôt visibles par les agents.


Pour un agent (GitHub Copilot, Claude…) : conventions, règles métier et sécurité dans
`.github/copilot-instructions.md`.

## Installation

```bash
pip install "qualikpi[plot] @ git+https://<ton-gitlab>/<groupe>/qualikpi.git@v0.1.0"
# en local, pour le développement
pip install -e ".[dev]" && pytest
# projection TEV bayésienne en MCMC (facultatif)
pip install -e ".[bayes]"
```

Dataiku : ajoute la ligne ci-dessus dans les *Requested packages* d'un code env. Autre option : *Libraries → Import from Git* dans le projet.

## Documentation et exemples

- **`docs/REFERENCE.md`** : pour chaque table, les colonnes attendues (obligatoires, types, exemples) ; pour chaque KPI, ses paramètres, un exemple d'appel, les colonnes de sortie et un extrait de la sortie JSON. Ce fichier est généré par `python tools/gen_reference.py` : relance ce script après l'ajout d'un KPI.
- **`examples/data/*.csv`** : un jeu de données d'exemple pour chacune des 6 tables.
- **`examples/exemple_appel.py`** : chargement des CSV, mapping des colonnes, appels, puis les différentes sorties écrites dans `examples/sorties/` (CSV, JSON, markdown, figure).
- **`examples/demo.py`** : tour rapide de tous les KPI.
- **`examples/dataiku_agent_tool.py`** : recette Dataiku, outil d'agent et outils LangChain.

## Voir les KPI sans données réelles

```bash
python -m qualikpi                 # -> qualikpi_gallery.html : chaque KPI en graphe + tableau + code
python -m qualikpi --offline       # embarque plotly.js (réseau d'entreprise sans accès CDN)
```

```python
import qualikpi
q = qualikpi.demo()                # QualityKPI sur données synthétiques
q.ppm(by="family", period="Q").plot()
qualikpi.build_gallery("mes_kpi.html", engine=QualityKPI(**mes_tables))   # même page sur tes données
from qualikpi.gallery import show; show()                                  # dans un notebook Jupyter / Dataiku
```

`res.to_plotly_dict()` renvoie la figure en JSON sans dépendre de plotly. C'est pratique pour Streamlit (`st.plotly_chart(go.Figure(d))`) ou pour un front.

## Démarrage rapide

```python
from qualikpi import QualityKPI

q = QualityKPI(
    returns=df_retours, production=df_prod, sales=df_ventes, actions=df_8d,
    mapping={"returns": {"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT"},
             "production": {"quantity": "QTE_PRODUITE"}},
)
q.catalog()            # liste des KPI, avec les tables requises
q.summary()            # valeur clé de tous les KPI calculables

res = q.ppm(by="family", period="M")
res.value              # PPM global
res.to_frame()         # tableau détaillé
res.plot()             # graphe par défaut
res.plot(kind="bar", color="family", barmode="group", height=500)   # tout est surchargeable
res.to_dict()          # JSON pour un agent ou une API
res.to_markdown()      # texte pour un LLM ou un mail
```

## Tables (noms canoniques)

| Table | Obligatoire | Utile |
|---|---|---|
| `returns` | `return_date` | `prod_date`, `lot_id`, `site`, `reference`, `family`, `market`, `step`, `machine`, `root_cause`, `no_fault_found`, `cost`, `closed_date`, `detection_date`, `severity`, `quantity`, `cgl`, `macro_cgl` |
| `production` | `prod_date`, `quantity` | `lot_id`, `site`, `reference`, `family`, `step`, `machine`, `cgl` |
| `sales` | `quantity` | `period`, `market`, `family`, `reference`, `revenue` |
| `actions` | `action_id`, `root_cause`, `action_date` | périmètre : `site`, `reference`, `family`, `step`, `machine` (vide = toutes) |
| `deployments` | `action_id`, `site` | `deployment_date`, `target` |
| `alerts` | `alert_date` | `confirmed`, `source`, `site` |
| `cgl_production` | `prod_date`, `cgl`, `quantity` | `site`, `reference` (production par code CGL, ex. BI1_F_PROD_CGL) |
| `cgl_components` | `cgl`, `component`, `material` | `post` (nomenclature d'un CGL, ex. BI1_R_CGL_COMPONENT) |

Les dates sont converties automatiquement. Les booléens acceptent `1/0`, `OUI/NON`, `Y/N` et `True/False`. Le mapping peut être stocké en JSON, par exemple dans une variable de projet Dataiku `qualikpi_mapping`.

## Catalogue des KPI

| KPI | Ce qu'il mesure | Exemple |
|---|---|---|
| `ppm` | Retours par million d'unités. `parent=` active un **lissage bayésien** : une référence à faible volume emprunte l'information de sa famille | `q.ppm(by="reference", parent="family")` |
| `cost_of_poor_quality` | Coût des retours et part du CA | `q.cost_of_poor_quality(by="site")` |
| `closure_time` | Délai de clôture des dossiers (médiane, P90) et âge des dossiers ouverts | `q.closure_time(period="M")` |
| `detection_delay` | Temps entre la fabrication et la détection d'un lot | `q.detection_delay(by="site", min_returns=2)` |
| `latent_exposure` | Unités encore sur le terrain issues de groupes **statistiquement** suspects (test de Poisson), retours futurs attendus et coût à risque | `q.latent_exposure(level=["site","machine"], weibull="auto", unit_cost=120)` |
| `cohort_curves` | PPM cumulé selon l'âge, par cohorte de production | `q.cohort_curves(cohort_freq="Q", last_n_cohorts=8)` |
| `maturity_projection` | PPM final projeté de chaque cohorte (loi de Weibull) | `q.maturity_projection(maturity_quarters="auto")` |
| `causal_resolution_rate` | Part des retours rattachés à chaque niveau de traçabilité | `q.causal_resolution_rate(levels=["step","machine","lot_id"])` |
| `nff_rate` | Taux « sans défaut constaté » | `q.nff_rate(by="market")` |
| `recurrence_rate` | Récidive d'une cause sur des pièces fabriquées **après** l'action corrective | `q.recurrence_rate(window_days=180)` |
| `deployment_delay` | Délai de propagation d'une action aux autres sites, et couverture | `q.deployment_delay(by="site")` |
| `alert_precision` | Part des alertes confirmées | `q.alert_precision(by="source")` |
| `silence_index` | Marchés anormalement silencieux (observé vs attendu) | `q.silence_index(by="market", reference_level="family")` |
| `risk_priority` | Score gravité × volume récent × tendance, pour savoir où regarder en premier | `q.risk_priority(by=["site","machine"], top=10)` |
| `concentration` | Pareto et indice de Gini des causes | `q.concentration(by="step")` |
| `iqle` | **IQLE / IQLP** : retours des 12 derniers mois × 1e6 / moyenne des ventes (ou de la production) des 3 dernières années glissantes, sur 4 ans, avec ligne TOTAL et rang | `q.iqle(by="reference", ref_quarter="2025Q4")` |
| `law_l` | **Loi L** : distance de chaque groupe à la droite (retour moyen, ppM moyen), FctL = distance / σL et rang | `q.law_l(by="reference", sales_threshold=1000)` |
| `tev` | **TEV** : ppM cumulé par âge (trimestres) et année de fabrication, retours complets / incomplets ; option `drift=True` : bulle sur les années qui dérivent | `q.tev(ref_quarter="2025Q4", drift=True)` |
| `tev_compare` | Compare le TEV d'un périmètre A à celui d'une référence B (par défaut le reste) et signale les années où A est nettement plus haut | `q.tev_compare(by="reference", a="123456")` |
| `cgl_completion` | Remplissage des codes CGL / MACRO des retours et part des retours **exploitables** (code + usine retrouvés dans la production par CGL) | `q.cgl_completion(by="site")` |
| `cgl_production_check` | Production par CGL (PROD_CGL) comparée à la production classique (F_PRODUCTION), mois par mois ou par CAI × usine | `q.cgl_production_check(by=["reference", "site"])` |
| `cgl_materials` | ppM par matière, comparé aux autres matières du même composant (funnel) ; carte des matières et treemap | `q.cgl_materials(component="BANDE")` |
| `funnel` | Funnel plot : ppM de chaque groupe selon son volume, avec les limites 95 % / 99,8 % ; signale les vrais écarts sans fausse alerte sur les petits volumes | `q.funnel(by="reference")` |
| `mix_rate` | Décompose l'évolution du ppM global en effet mix (répartition des ventes) et effets taux par segment | `q.mix_rate(by="family")` |
| `production_changepoint` | Mois de fabrication à partir duquel le taux de retour (à âge égal) a changé | `q.production_changepoint(age_quarters=2)` |
| `cusum` | Détection précoce d'une hausse durable du taux (CUSUM de Poisson, seuil calibré par simulation) | `q.cusum(reference_ppm=95)` |
| `anomaly_matrix` | Cases ligne × colonne (CAI × zone) qui retournent plus que prévu par le niveau du CAI et de la zone | `q.anomaly_matrix(rows="reference", cols="market")` |
| `chain_ladder` | Projection du ppM final des cohortes récentes (triangle de développement, intervalle 90 %) | `q.chain_ladder(horizon=12)` |
| `tev_bayes` | Projection TEV bayésienne des cohortes (part qui reviendra × délai Weibull, censure), intervalle, loi de délai prise au bon niveau (CAI → sculpture → cluster), repli automatique | `q.tev_bayes(by="reference", unit="M", horizon="auto")` |
| `defect_emergence` | Codes défaut dont la part dans les retours augmente nettement (12 derniers mois contre les 12 précédents) | `q.defect_emergence(code="root_cause")` |
| `seasonality` | Profil saisonnier des retours et mois hors norme pour leur saison | `q.seasonality()` |
| `criteria_screening` | Dive-in : classe les critères des retours (pays, véhicule, kilométrage…) qui distinguent une cible de sa famille | `q.criteria_screening(by="reference", target="123456")` |
| `influential_strata` | Dive-in : combinaisons d'un ou deux critères qui concentrent les retours de la cible | `q.influential_strata(target="123456")` |
| `criteria_correlation` | Dive-in : critères redondants (V de Cramér) | `q.criteria_correlation()` |
| `returns_flow` | Dive-in : parcours des retours d'un critère à l'autre (Sankey), chemin principal mis en évidence | `q.returns_flow(target="123456", steps=["pays", "constructeur"])` |
| `constant_exposure` | ppM des retours d'âge ≤ e trimestres, par cohorte suffisamment mûre (comparaison à âge égal) | `q.constant_exposure(exposure="production", exposures=[1, 4, 8])` |

`maturity_projection(...).meta["weibull"]` peut être réutilisé : `latent_exposure(weibull=...)`.

### Taux de retour ATB (IQLE, loi L, TEV, exposition constante)

Ces quatre KPI reprennent les règles de calcul de la webapp ATB. Ils partagent trois paramètres :

- `ref_quarter` : trimestre de référence (`"2025Q4"`, `(2025, 4)`…). Par défaut, le dernier trimestre complet ;
- `exposure` : `"sales"` (table `sales`, colonne `period`) ou `"production"` (table `production`, colonne `prod_date`) ;
- l'âge d'un retour est compté en trimestres entre `prod_date` et `return_date` (requis pour `tev` et `constant_exposure`).

`law_l_scores(table)` applique la loi L à n'importe quel tableau `sales` / `returns` / `ppm` déjà calculé.

#### Détection de dérive sur le TEV

```python
res = q.tev(ref_quarter="2025Q4", drift=True)     # drift=False par défaut
res.meta["drift_headline"]   # "Dérive détectée sur 1 année de fabrication : 2024 (×2,6)."
drift_summary(res)           # une ligne par année : cohort_year, comment, ratio, first_age…
res.plot()                   # une bulle sur chaque année en dérive, aucune si les courbes se ressemblent
```

Exemple de `comment` : *« 2024 : 2,6 fois plus de retours que les autres années au même âge (141 ppM contre
55 ppM attendus à 4 trimestres). Dérive visible dès 1 trimestre. »* Sans dérive, `drift_summary` renvoie un
tableau vide et `drift_headline` vaut *« Aucune dérive détectée… »*.

Chaque année est comparée aux autres années **au même âge** : facteur = retours cumulés observés /
retours attendus si l'année suivait les autres. Une bulle s'affiche si, sur `drift_persistence` (2) âges
consécutifs, le facteur dépasse `drift_ratio` (×1,5) **et** un test exact de comparaison de taux de Poisson
est significatif (`drift_alpha` = 1 %). Seules les hausses sont signalées. Les années en dérive sont retirées
de la référence des autres. Si toutes les années dérivent ensemble, rien ne sort du lot : pas de bulle.
Sur l'année en cours (points en pointillé), le facteur affiché est un minimum. `tev_drift(table)` applique
la même règle à un tableau TEV existant.

Les graphes TEV (`res.plot()`, `res.to_plotly_dict()`) tracent les âges complets en trait plein et la suite en
pointillé.

#### Comparer deux TEV (A contre une référence B)

```python
tev_a = q_cai.tev(ref_quarter="2025Q4")        # ex. un CAI
tev_b = q_famille.tev(ref_quarter="2025Q4")    # ex. le reste de sa famille = la référence
cmp = compare_tev(tev_a, tev_b, labels=("CAI 123456", "Famille"),
                  ratio_threshold=1.5, layouts=["side_by_side", "overlay", "map"])
cmp.meta["gap_headline"]      # "CAI 123456 dépasse Famille (référence) sur 1 année de fabrication : 2024 (×1,9)…"
gap_summary(cmp)              # une ligne par année où A dépasse B : cohort_year, comment, ratio, first_age…
tev_compare_figures(cmp)      # {"side_by_side": …, "overlay": …, "map": …} selon layouts
cmp.plot(kind="tev_map")      # ou le graphe par défaut (premier de layouts) avec cmp.plot()
```

Pour chaque année de fabrication et chaque âge, on compare le ppM cumulé de A à celui de B (même année,
même âge, même trimestre de référence). Une année est signalée quand A dépasse B d'au moins `ratio_threshold`
(×1,5), de façon significative (`alpha` = 1 %), sur `persistence` (3) âges consécutifs. Seul le sens
« A plus haut que B » est signalé : B est la référence. Les deux TEV ayant la même date de référence, les
points en pointillé sont comparables. Trois graphes, à choisir avec `layouts` :

- `side_by_side` : les deux TEV côte à côte, même axe des ppM, bulle sur la courbe de A ;
- `overlay` : un seul graphe, A en trait épais, B en trait fin et pâle, bulle sur la courbe de A ;
- `map` : carte année × âge du rapport A / B (rouge : A plus haut, bleu : plus bas), écarts confirmés encadrés.

Directement depuis les tables (aussi utilisable par un agent) : `q.tev_compare(by="reference", a="123456")`
compare le CAI 123456 à toutes les autres références ; `b=[...]` choisit une référence précise.

Exemple complet : `examples/exemple_comparaison_tev.py`.
Exemple complet : `examples/taux_retour_atb.py`.

## Projection TEV bayésienne (`tev_bayes`)

Reprise du modèle TEV bayésien de bibeye (`TEVModel`) : une proportion `p` des pneus reviendra un jour, avec un
délai de retour Weibull ; les pneus pas encore revenus sont censurés. Le KPI `tev_bayes` **s'ajoute** à
`chain_ladder`, `maturity_projection` et `tev(projection=True)`, qui restent inchangés.

```python
res = q.tev_bayes(by="CAI")                                   # rapide (défaut), sans PyMC, jusqu'à l'âge 20 trimestres (comme la TEV)
res = q.tev_bayes(by="CAI", unit="M", horizon="auto")         # en mois, jusqu'à la maturité du dommage (T90)
res = q.tev_bayes(by="CAI", levels=["SCULPTURE_C", "PCP"])    # 3e niveau PCP au lieu du cluster
res = q.tev_bayes(by="CAI", method="mcmc")                    # MCMC : pip install qualikpi[bayes]
res.table[["CAI", "cohort", "projected_ppm", "lower_ppm", "upper_ppm", "level", "level_choice", "method"]]
```

**Deux paramètres, deux sources.** La **forme** de la courbe des délais (Weibull) demande du recul et des
retours : elle est prise au niveau le plus fin qui le permet. Le **niveau de retours** `p` reste toujours propre
à chaque cohorte du CAI : un CAI qui retourne deux fois plus que sa sculpture reste deux fois plus haut.

**Cascade des niveaux** (`by` → `levels` → ensemble ; défaut : CAI → `SCULPTURE_C` → `CLUSTER_RESULT` →
toutes les données chargées). On part du haut et on descend ; un niveau remplace la loi du niveau du dessus
seulement s'il remplit les trois conditions :

| Condition | Paramètre (défaut) | Signification |
|---|---|---|
| Recul | `recul_min` (0,5) | sa cohorte la plus ancienne a au moins la moitié du **T90** du niveau du dessus (T90 = âge auquel 90 % des retours sont arrivés ; il dépend du dommage) |
| Volume | `min_returns` (10) | au moins 10 retours ; à baisser pour les dommages rares |
| Précision | `precision_max` (0,2) | T90 connu à ± 20 % ; c'est le vrai garde-fou, il refuse un niveau trop pauvre quel que soit le volume |

Exemple : un CAI premier de sa sculpture, avec 3 trimestres de recul, prend la forme de son cluster et garde son
propre niveau de retours. Un niveau absent des données est ignoré (avertissement). Si même l'ensemble manque de
retours ou de précision, la cohorte n'est pas projetée (`method="aucune"`). Colonnes : `level` / `level_value`
(niveau retenu), `t90`, `level_choice` (détail des conditions niveau par niveau, à lire en cas de doute).

- **Unité** : `unit="Q"` (trimestre) ou `"M"` (mois), la même pour les cohortes de fabrication et les âges ;
  `horizon` dans cette unité, ou `"auto"` (T90 de la loi retenue). Le triangle est construit à partir de
  `returns` (`prod_date`, `return_date`) et de `production` (`prod_date`, `quantity`) ; les colonnes des
  `levels` doivent être dans l'une des deux tables. Charger le périmètre du niveau supérieur (la sculpture, le
  cluster) en plus du CAI, sinon il n'y a rien au-dessus du CAI.
- **Intervalles** (`confidence`, 95 % par défaut) : `lower_ppm` / `upper_ppm` pour le ppM projeté (retours encore à
  venir), `rate_lower_ppm` / `rate_upper_ppm` pour le taux sous-jacent de la cohorte, `return_probability_lower`
  / `_upper` pour `p`. `meta["curves"]` : ppM cumulé par âge avec son intervalle, cohorte par cohorte.
- **`method="rapide"`** (défaut, Bayes empirique) : loi de délai du niveau retenu, `p` de chaque cohorte ramené
  vers celui de son CAI (prior bêta estimé sur les cohortes avancées, borné par `dispersion_min`), loi a
  posteriori exacte sur une grille. Quelques secondes, jamais de non-convergence.
- **`method="mcmc"`** : `TEVModel` par cohorte. Repli automatique, indiqué dans `method` et `convergence` :
  non-convergence (R-hat, ESS, divergences) ou cohorte trop jeune (`mcmc_maturity_min`) → loi de délai du niveau
  retenu fixée, `p` tiré vers le CAI ; si cela échoue aussi → méthode rapide.
- **Alerte** : `above_reference` quand le taux d'une cohorte en cours dépasse la variabilité habituelle entre
  cohortes du même CAI (`reference_upper_ppm`) et que sa borne basse dépasse son niveau habituel
  (`reference_ppm`). Un CAI tout neuf n'a pas encore de niveau habituel propre : la comparaison avec sa sculpture
  reste celle des autres analyses (IQLE, loi L, funnel).
- **Graphes** : `res.plot()` trace les **courbes TEV** (ppM cumulé par âge ; trait plein = observé, pointillé =
  projection, bande = intervalle ; étiquette de fin = projeté [bas – haut] ; titre : niveau de la loi de délai et
  T90). Les 8 cohortes en cours les plus récentes sont en couleur (`max_cohorts=…`, `cohorts=[…]`), les autres en
  gris. Avec plusieurs groupes : `res.plot(group="753125")`. Vue en barres de toutes les cohortes :
  `res.plot(kind="tev_bayes_barres")`.
- **Un CAI précis** : `by="CAI", target="753125"` projette ce CAI seulement, mais il faut charger tout le périmètre
  de sa sculpture ou de son cluster : les autres CAI servent aux niveaux du dessus de la cascade. Une colonne de
  `by` également dans `levels` en est retirée.
- **Unité** : `unit="Q"` (trimestre), `"M"` (mois) ou `"A"` (année : toutes les fabrications de l'année forment une
  cohorte ; une année entamée n'est pas prise).
- **Scénario de fabrication** : `future_production={"2027": 400000, "2027Q1": 50000}` (production à venir du
  périmètre ; une année est répartie à parts égales sur ses trimestres ou mois non saisis, la période la plus fine
  l'emporte ; non saisi = moyenne de la dernière année ; avec `by`, répartie au prorata de la production de la
  dernière année) et `improvement={"2027": 20}` (% de baisse du nombre de retours par rapport au niveau habituel,
  cohortes à venir seulement, non cumulatif). Ajoute une ligne `status = "à venir"` par période (`future_periods`,
  défaut deux ans).
- **Vues additionnées** : `meta["year_summary"]` (par année de fabrication), `meta["calendar"]` et
  `meta["calendar_year"]` (retours attendus par période à venir, cohortes existantes + à venir), en DataFrame avec
  `qualikpi.presentation.tev_bayes_tableaux(res)` ; graphe par année de fabrication : `res.plot(view="year")`.
  Intervalles par somme des simulations.
- Le modèle seul : `from qualikpi.bayes import TEVModel` (priors : nombre fixe ou `("Beta", {...})`, sans `eval`).

### Quelle méthode prévoit le mieux ? (`rejouer_projections`)

Le rejeu se place à des trimestres passés, ne garde que ce qui était connu, projette avec chaque méthode
(chain-ladder, Weibull unique, TEV, bayésien) et compare à ce qui s'est réellement passé depuis :

```python
from qualikpi import rejouer_projections

rj = rejouer_projections(q, by="CAI", max_groupes=30, horizon=12)
rj["synthese"]   # méthode × recul : erreur, biais, couverture des intervalles (vs 90 %), largeur, % projetées
rj["detail"]     # coupure, groupe, méthode, cohorte : réel, prévu [bas – haut]
```

Une couverture nettement sous 90 % signale un intervalle trop confiant. Les conclusions ne valent que sur de
vraies données avec un long historique (au moins `horizon` trimestres après la coupure la plus ancienne) : voir
`sandbox/rejeu_projections.py` (lecture seule, résultats ignorés par git) ou une recette Dataiku.

### Comparer avec la projection actuelle (`comparer_bayes`)

Pour juger le bayésien face aux méthodes actuelles (chain-ladder et Bornhuetter-Ferguson de la TEV et de
`chain_ladder`, Weibull unique de `maturity_projection`, IQLE à maturité), `comparer_bayes` refait la projection en bayésien dans
les **mêmes conditions** (périmètre, dénominateur, trimestre de référence, horizon, maille, intervalle à 90 %) :

```python
from qualikpi import comparer_bayes

res = q.chain_ladder()
cmp = comparer_bayes(res, q)
cmp["table"]                      # cohorte : observé, actuelle [bas – haut], bayésienne [bas – haut], écart %
cmp["bayes"].plot(**cmp["plot"])  # même graphe que tev_bayes (vue par année pour une TEV)
```

`cmp["meme_vue"].plot()` : le même graphique que la projection actuelle, avec les valeurs bayésiennes (ex. barres
chain-ladder, losanges de l'IQLE à maturité). IQLE (`projection="maturity"`) : une ligne par groupe et année
glissante, avec `tev_bayes(rolling_windows=n)` qui somme les cohortes des 3 années du dénominateur, tirage par
tirage. `disjoint` signale les cohortes dont les deux intervalles ne se recouvrent pas. Par défaut, la loi de délai est
apprise sur le même périmètre ; `by="CAI", target="753125", levels=[...]` avec des données plus larges (sculpture)
la fait emprunter au niveau du dessus. La webapp ATB affiche ce bloc sous chaque projection.

## Analyses de diagnostic

Huit analyses pour comprendre **où, quand et pourquoi** le taux de retour bouge. Toutes suivent les conventions des
KPI ATB : fenêtre de 12 mois finissant au trimestre `ref_quarter`, dénominateur `sales` ou `production`
(`exposure="auto"` choisit la table qui porte les colonnes utiles), écarts exprimés en **sigma** et phrase de synthèse
dans `meta["headline"]`. Chaque analyse a son graphe dédié (`res.plot()` ou `res.to_plotly_dict()`).

| Analyse | Question | Graphe |
|---|---|---|
| `funnel` | Quels CAI sont vraiment anormaux, compte tenu de leur volume ? | entonnoir volume × ppM |
| `mix_rate` | Le ppM monte parce qu'on vend plus de produits à risque, ou parce que des produits se dégradent ? | cascade |
| `production_changepoint` | À partir de quel mois de fabrication le taux a-t-il changé ? | points + niveaux avant / après |
| `cusum` | Une dérive lente commence-t-elle ? | ppM mensuel + statistique CUSUM et seuil |
| `anomaly_matrix` | Un CAI retourne-t-il anormalement dans une seule zone ? | carte CAI × zone, cases encadrées |
| `chain_ladder` | Combien de retours vont encore arriver sur les cohortes récentes ? | barres observé + projeté, intervalle 90 % |
| `tev_bayes` | Même question avec le modèle TEV bayésien : quelle cohorte finira au-dessus du niveau habituel ? | barres observé + projeté, intervalle au choix (95 % par défaut) |
| `defect_emergence` | Un type de défaut prend-il de la place dans les retours ? | pente « avant → maintenant » |
| `seasonality` | Le niveau de ce mois est-il normal pour la saison ? | profil saisonnier + carte année × mois |

Exemple complet : `examples/exemple_analyses.py`.

## Dive-in : où chercher parmi les critères des retours

La table des retours peut porter des centaines de critères (une colonne par critère : pays, constructeur, véhicule,
kilométrage, usage, client…). Ces critères ne sont connus que sur les retours : on compare donc la **composition** des
retours d'une cible (`by="reference"`, `target="123456"`) à celle de sa référence : par défaut tous les autres retours ;
avec `within="pcp"` (ou toute autre colonne de regroupement présente dans vos données), les autres références du même
groupe. La librairie n'impose aucun nom de maille : `by` et `within` acceptent n'importe quelle colonne.

```python
q.criteria_screening(target="123456")      # quels critères distinguent ses retours (corrigé pour le nombre de tests)
q.influential_strata(target="123456")      # quelles combinaisons concentrent le problème
q.criteria_correlation(by="reference", target="123456")   # quels critères sont redondants
q.returns_flow(target="123456")            # parcours des retours (Sankey), chemin principal en rouge
split_target(df_retours, "reference", "123456", "family")  # cible / témoin, utile pour ses propres analyses
```

Les critères numériques (kilométrage…) sont découpés en classes de même effectif, les critères à très nombreuses
modalités gardent les plus fréquentes. Exemple complet : `examples/exemple_dive_in.py`.

## Package d'analyse clé en main

```python
rapport = analyse_package(q, perimeter={"reference": "123456"}, within="family", ref_quarter="2025Q4")
rapport.headline           # "reference 123456 (réf. 2025Q4) : 2 point(s) à traiter, 1 à surveiller…"
rapport.summary()          # points clés triés par gravité : niveau, analyse, titre, sigma, phrase
rapport.to_html("rapport.html")   # synthèse en cartes cliquables, puis une section par analyse avec ses graphes
rapport.to_markdown()      # mail / Teams
rapport.to_dict()          # JSON pour une webapp ou un agent
```

Le package lance jusqu'à 14 analyses (IQLE, TEV comparé à la famille, dérive TEV, CUSUM, funnel, loi L, exposition
constante, chain-ladder, rupture de production, émergence de codes, saisonnalité, matrice d'anomalies, effet mix / taux,
dive-in) et compare le périmètre au **reste de sa famille**. Chaque écart est exprimé en **sigma** (écart-type d'une loi
normale équivalente, à partir de la p-value du test exact) : ≥ 3σ = **à traiter** (rouge), ≥ 2σ = **à surveiller**
(orange), sinon RAS (vert) ; le dive-in et l'effet mix / taux sont « pour comprendre » (bleu). Seuils réglables
(`sigma_red`, `sigma_orange`), analyses au choix (`analyses=[...]`). Une analyse impossible (table ou colonne manquante)
est listée dans `rapport.errors` sans bloquer les autres. `Insight` (un point clé) et `AnalysisReport` (le rapport) sont
exportés pour construire ses propres sorties. Exemple complet : `examples/exemple_package.py`.

## Fabrication : CGL, composants et matières

Avec les codes CGL des retours (`cgl`, sinon `macro_cgl` : mêmes codes), la production par CGL (`cgl_production`) et la
nomenclature (`cgl_components`), un appel enchaîne tous les calculs et graphes sur un périmètre :

```python
q = QualityKPI(returns=retours, production=prod, cgl_production=prod_cgl, cgl_components=nomenclature, mapping=ROLES)
rapport = analyse_cgl(q, perimeter={"CAI": "753125"}, plant="MANUFACT_PLANT_C")
rapport.to_html("cgl.html")
```

Sections : remplissage CGL / MACRO (part des retours utilisée), PROD_CGL contre F_PRODUCTION, IQLP et TEV calculés
avec PROD_CGL, funnel et loi L des CGL, carte des matières par composant (+ treemap), funnel et loi L par matière pour
les composants les plus parlants. Un retour est **exploitable** quand son code et son usine existent dans la
production par CGL ; les autres sont comptés dans le taux de remplissage mais exclus des ppM. Un retour compte pour
toutes les matières de son CGL : la vue matière montre une association, pas une cause (filtrer un groupe de dommage
avec `perimeter={"RD_DAMAGE_GROUP_C": "…"}` réduit ce biais). Pour réutiliser n'importe quel KPI au niveau CGL ou
matière : `cgl_tables(...)` et `material_tables(...)` préparent des tables `returns` / `production` (ex.
`QualityKPI(**cgl_tables(r, p)).tev(exposure="production")`) ; `cgl_returns(...)` ajoute aux retours le code retenu et
les indicateurs de rapprochement. Données fictives : `make_synthetic_cgl()` (rôles `ROLES_CGL`). Dans une webapp
Streamlit : `qualikpi.integrations.streamlit.afficher_rapport(rapport)`.

## Fonctions outils

| Fonction / objet | Rôle |
|---|---|
| `ColumnMapping` | correspondance entre tes noms de colonnes et les noms canoniques (argument `mapping=` de `QualityKPI`) |
| `CANONICAL` | liste des colonnes canoniques de chaque table |
| `REGISTRY`, `get_kpi(name)`, `list_kpis()` | registre des KPI : description, tables requises, paramètres (schéma JSON) |
| `eb_shrink(...)` | lissage bayésien empirique de taux sur petits volumes |
| `fit_weibull(...)`, `weibull_cdf(...)` | ajustement d'une loi de Weibull sur les délais de retour, fonction de répartition |
| `parse_quarter("2025Q4")` | convertit un trimestre (`"2025Q4"`, `(2025, 4)`…) en `pd.Period` |
| `tev_limits(année, ref, extra_age)` | âges limites du trait plein et du pointillé d'une année de fabrication dans le TEV |

## Ajouter un KPI

```python
from qualikpi import kpi, KPIResult

@kpi("severe_share", label="Part des retours graves", description="Part des retours de sévérité >= 3",
     requires=("returns",), params={"threshold": {"type": "integer", "default": 3}})
def severe_share(returns, threshold=3):
    v = float((returns["severity"] >= threshold).mean() * 100)
    return KPIResult("severe_share", returns.groupby("site")["severity"].mean().reset_index(), v, "%",
                     plot_defaults={"kind": "bar", "x": "site", "y": "severity"})

q.severe_share(threshold=4)   # disponible tout de suite, y compris pour les agents
```

### Check-list à chaque ajout

1. **Code** : fonction dans `qualikpi/kpis/…`, décorée par `@kpi` si elle part des tables canoniques
   (elle est alors visible des agents, de la galerie et de la doc de référence) ; export dans
   `qualikpi/kpis/__init__.py` (`import` + `__all__`).
2. **Tests** : cas nominal, cas limites, erreurs ; `pytest -q` doit passer.
3. **README** : ligne dans le catalogue (KPI) ou mention dans une section (fonction outil).
   `tests/test_docs.py` échoue si une fonction exportée ou un KPI n'y figure pas.
4. **Exemple** : script dans `examples/` si la fonction a un usage propre.
5. **Galerie** : une entrée dans `qualikpi/gallery.py` pour un nouveau KPI.
6. **Doc de référence** : `python tools/gen_reference.py` (le test vérifie que tous les KPI y sont).
7. **Dépendances** : toute nouvelle dépendance dans `pyproject.toml` ; les paquets lourds en option
   (`[project.optional-dependencies]`), importés dans la fonction.
8. **Version et historique** : version dans `pyproject.toml` et `qualikpi/__init__.py`, section dans `CHANGELOG.md`.

## Dataiku et agents

```python
from qualikpi.integrations.dataiku import kpi_from_datasets, QualityKPITool, tool_descriptor, handle_tool_call

res = kpi_from_datasets("ppm", {"returns": "RETOURS", "production": "PROD"}, params={"by": "family"})
```

- `QualityKPITool` : outil d'agent Dataiku. Les datasets sont mis en cache, et l'outil propose trois actions : `list`, `compute` et `summary`. Les erreurs sont renvoyées à l'agent pour qu'il se corrige.
- `tool_descriptor()` : description et `inputSchema` JSON générés depuis le registre.
- `handle_tool_call()` : logique pure, testable hors DSS.
- Action `package` de l'outil d'agent : `{"action": "package", "params": {"perimeter": {"reference": "123456"}}, "format": "markdown"}` renvoie le rapport complet d'un périmètre.
- Quand un résultat porte une phrase de synthèse (`meta["headline"]`, ex. dérive TEV ou comparaison de TEV), `to_markdown()` l'affiche sous le titre : l'agent sait tout de suite s'il y a un problème, et où.
- `examples/dataiku_agent_tool.py` : recette, outil d'agent et outils LangChain (un par KPI).

> Les API d'outils d'agent dépendent de la version de DSS. Vérifie `dataiku.llm.agent_tools.BaseAgentTool` et la signature d'`invoke` dans ta version.

## Données de démo

```python
from qualikpi.datasets import make_synthetic
q = QualityKPI(**make_synthetic())
```

Trois signaux sont injectés : une machine `FR-CLF/M3` qui dérive, le marché `LATAM` qui sous-déclare ses retours, et une cause `SOUDURE` qui récidive. Les tests vérifient que les KPI les retrouvent.


## Apprendre des actions passées (`qualikpi.apprentissage`)

Jeu d'observations pour l'algorithme d'alerte appris sur les actions : une ligne par périmètre (par défaut
CAI × zone × RD) et fin de mois, **avec seulement ce qui était connu à cette date** (retours saisis, ventes et
production publiées un mois plus tard). Tables aux noms Oracle des requêtes de `sandbox/sql`.

```python
from qualikpi.apprentissage import (construire_observations, ajouter_etiquette, profil_variables,
                                    paires_correlees, pouvoir_predictif)

obs, notes = construire_observations(retours, ventes, production, debut="2018-01", fin="2026-11")
profil_variables(obs, ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C"])   # remplissage, stabilité
obs, notes = ajouter_etiquette(obs, actions, horizon=6)                     # action dans les 6 mois
pouvoir_predictif(obs[obs["action"].notna()], "action")                    # AUC de chaque variable
```

Variables : retours bruts sur 1 à 12 mois et évolution, volumes et âge du parc, IQLE et écart sur un an (même
définition que le KPI), z des 3 derniers mois face aux 12 d'avant, ppM des pneus jeunes face à ceux d'un an avant
au même âge, IQLE face à celui de la sculpture, part des retours par modalité de presque tous les attributs des
retours (et son évolution), attributs fixes du périmètre. `ajouter_etiquette` accepte des actions à n'importe
quelle maille (une sculpture vaut pour tous ses CAI) et laisse vides les mois pas encore étiquetables.
`pouvoir_predictif` donne aussi l'AUC à date égale, qui écarte les variables qui ne font que suivre le calendrier.
Premier modèle : `entrainer(obs, "action", maille)` (découpé dans le temps, importance par permutation, SHAP) et
`rapport_html(...)` (une page HTML avec tous les graphiques). Sans base d'actions, `cible_hausse_iqle` donne une
cible provisoire (IQLE + 50 % dans 6 mois).
Script complet : `python sandbox/exploration_ml.py` (recette ou datasets Dataiku) ou `--exemple` (données inventées
avec des dérives et leurs actions).

## Alerting (run hebdomadaire)

`qualikpi.alerting` reprend le run d'alerte de bibeye (règles Delta N et CSBO+) : commande `run_alert`,
installation `pip install -e ".[alerting]"`. Voir [docs/ALERTING.md](docs/ALERTING.md).

**Banc des algorithmes** : un scénario fictif aux anomalies connues pour vérifier et comparer les algorithmes sur
les mêmes données (`qualikpi.alerting.banc`, page « Banc des algorithmes » de `streamlit run sandbox/app.py`).
