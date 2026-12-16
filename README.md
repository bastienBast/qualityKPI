# qualikpi

KPI de suivi des retours clients pour un service qualité industriel, avec beaucoup de références, des process multi-étapes et une production mondiale.

- **15 KPI** : des KPI de base (PPM, coût de non-qualité…) et des KPI innovants (exposition latente, projection à maturité, indice de silence, taux de récidive…).
- **Une entrée** : tes DataFrames, avec un *mapping* de colonnes. Tu n'as rien à renommer dans tes sources.
- **Plusieurs sorties pour chaque KPI** : `DataFrame`, graphe Plotly personnalisable, Markdown, JSON borné pour les agents.
- **Prêt pour Dataiku** : chargement des datasets, outil d'agent (`BaseAgentTool`) et outils LangChain.
- **Extensible** : un décorateur `@kpi` permet d'ajouter tes propres KPI, qui deviennent aussitôt visibles par les agents.

## Installation

```bash
pip install "qualikpi[plot] @ git+https://<ton-gitlab>/<groupe>/qualikpi.git@v0.1.0"
# en local, pour le développement
pip install -e ".[dev]" && pytest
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
| `returns` | `return_date` | `prod_date`, `lot_id`, `site`, `reference`, `family`, `market`, `step`, `machine`, `root_cause`, `no_fault_found`, `cost`, `closed_date`, `detection_date`, `severity`, `quantity` |
| `production` | `prod_date`, `quantity` | `lot_id`, `site`, `reference`, `family`, `step`, `machine` |
| `sales` | `quantity` | `period`, `market`, `family`, `reference`, `revenue` |
| `actions` | `action_id`, `root_cause`, `action_date` | périmètre : `site`, `reference`, `family`, `step`, `machine` (vide = toutes) |
| `deployments` | `action_id`, `site` | `deployment_date`, `target` |
| `alerts` | `alert_date` | `confirmed`, `source`, `site` |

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
| `maturity_projection` | PPM final projeté de chaque cohorte (loi de Weibull) | `q.maturity_projection(maturity=36)` |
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
| `tev` | **TEV** : ppM cumulé par âge (trimestres) et année de fabrication, retours complets / incomplets | `q.tev(ref_quarter="2025Q4")` |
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

Exemple complet : `examples/exemple_comparaison_tev.py`.
Exemple complet : `examples/taux_retour_atb.py`.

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

## Dataiku et agents

```python
from qualikpi.integrations.dataiku import kpi_from_datasets, QualityKPITool, tool_descriptor, handle_tool_call

res = kpi_from_datasets("ppm", {"returns": "RETOURS", "production": "PROD"}, params={"by": "family"})
```

- `QualityKPITool` : outil d'agent Dataiku. Les datasets sont mis en cache, et l'outil propose trois actions : `list`, `compute` et `summary`. Les erreurs sont renvoyées à l'agent pour qu'il se corrige.
- `tool_descriptor()` : description et `inputSchema` JSON générés depuis le registre.
- `handle_tool_call()` : logique pure, testable hors DSS.
- `examples/dataiku_agent_tool.py` : recette, outil d'agent et outils LangChain (un par KPI).

> Les API d'outils d'agent dépendent de la version de DSS. Vérifie `dataiku.llm.agent_tools.BaseAgentTool` et la signature d'`invoke` dans ta version.

## Données de démo

```python
from qualikpi.datasets import make_synthetic
q = QualityKPI(**make_synthetic())
```

Trois signaux sont injectés : une machine `FR-CLF/M3` qui dérive, le marché `LATAM` qui sous-déclare ses retours, et une cause `SOUDURE` qui récidive. Les tests vérifient que les KPI les retrouvent.
