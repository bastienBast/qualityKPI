# Référence qualikpi : entrées et sorties

_Fichier généré par `python tools/gen_reference.py`. Ne pas éditer à la main._

## 1. Principe

```python
from qualikpi import QualityKPI
q = QualityKPI(returns=df_ret, production=df_prod, sales=df_ventes,   # DataFrames pandas
               mapping={"returns": {"return_date": "DATE_RETOUR"}})  # tes noms -> noms canoniques
res = q.<kpi>(**params)      # ou q.compute("<kpi>", **params)
```

Chaque appel renvoie un objet `KPIResult` :

| Attribut / méthode | Type | Contenu |
|---|---|---|
| `res.value` | float ou None | valeur clé (PPM global, médiane…) |
| `res.unit` | str | unité de `value` |
| `res.table` / `res.to_frame()` | DataFrame | détail (une ligne par groupe / période / cohorte) |
| `res.meta` | dict | informations complémentaires (paramètres estimés, totaux…) |
| `res.warnings` | list[str] | alertes sur la qualité des données |
| `res.plot(kind, x, y, color, **plotly)` | figure Plotly | graphe (`bar`, `line`, `scatter`, `area`, `table`, `heatmap`, `pareto`) |
| `res.to_plotly_dict()` | dict | même figure en JSON, sans le paquet plotly |
| `res.to_dict(max_rows)` / `res.to_json()` | dict / str | sortie JSON bornée pour agents et API |
| `res.to_markdown(max_rows)` | str | tableau lisible par un LLM ou dans un mail |

Données d'exemple prêtes à l'emploi : `examples/data/*.csv` (séparateur `;`, dates `AAAA-MM-JJ`), chargées par `examples/exemple_appel.py`.

## 2. Tables d'entrée

### `returns`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `return_id` | non | texte | identifiant du retour |
| `return_date` | **oui** | date | date de réception du retour |
| `prod_date` | non | date | date de fabrication de la pièce / du lot |
| `lot_id` | non | texte | lot de fabrication |
| `site` | non | texte | usine |
| `reference` | non | texte | référence produit (CAI…) |
| `family` | non | texte | famille / gamme |
| `market` | non | texte | marché ou zone de vente |
| `customer` | non | texte | client |
| `step` | non | texte | étape process en cause |
| `machine` | non | texte | machine / ligne en cause |
| `root_cause` | non | texte | code cause racine |
| `no_fault_found` | non | booléen | expertise sans défaut constaté |
| `cost` | non | nombre | coût du retour (€) |
| `closed_date` | non | date | date de clôture du dossier |
| `detection_date` | non | date | date d'alerte (si différente du retour) |
| `severity` | non | nombre (1 = faible) | gravité |
| `quantity` | non | nombre | quantité (1 par défaut dans returns) |
| `cgl` | non | texte | code CGL (fabrication) ; dans les retours, le plus précis |
| `macro_cgl` | non | texte | code CGL plus large (mêmes codes) |

Exemple :

| return_id | return_date | prod_date | lot_id | site | reference | family | market | step | machine | root_cause | no_fault_found | severity | cost | quantity | closed_date | detection_date |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R0000000 | 2024-02-07 | 2023-12-07 | L000123 | CN-SHY | D006 | D | NA | Contrôle | M4 | NON-DETECTE | False | 2 | 90.46 | 1 | 2024-02-16 |  |
| R0000001 | 2024-03-10 | 2024-01-12 | L000073 | ES-VIT | D009 | D | EUROPE | Assemblage | M1 |  | True | 1 | 262.87 | 1 | 2024-04-12 |  |
| R0000002 | 2024-03-16 | 2023-12-07 | L000123 | CN-SHY | D006 | D | AFRICA | Cuisson | M4 | BULLE | False | 2 | 70.25 | 1 | 2024-04-16 |  |

### `production`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `lot_id` | non | texte | lot de fabrication |
| `prod_date` | **oui** | date | date de fabrication de la pièce / du lot |
| `site` | non | texte | usine |
| `reference` | non | texte | référence produit (CAI…) |
| `family` | non | texte | famille / gamme |
| `step` | non | texte | étape process en cause |
| `machine` | non | texte | machine / ligne en cause |
| `cgl` | non | texte | code CGL (fabrication) ; dans les retours, le plus précis |
| `quantity` | **oui** | nombre | quantité (1 par défaut dans returns) |

Exemple :

| lot_id | prod_date | site | reference | family | machine | quantity |
|---|---|---|---|---|---|---|
| L000187 | 2023-12-06 | FR-CLF | B019 | B | M4 | 4524 |
| L000123 | 2023-12-07 | CN-SHY | D006 | D | M4 | 9416 |
| L000040 | 2023-12-21 | FR-CLF | B027 | B | M2 | 11187 |

### `sales`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `period` | non | date | mois / période de vente |
| `market` | non | texte | marché ou zone de vente |
| `customer` | non | texte | client |
| `reference` | non | texte | référence produit (CAI…) |
| `family` | non | texte | famille / gamme |
| `site` | non | texte | usine |
| `quantity` | **oui** | nombre | quantité (1 par défaut dans returns) |
| `revenue` | non | nombre | chiffre d'affaires |

Exemple :

| period | market | family | quantity | revenue |
|---|---|---|---|---|
| 2023-12-01 | EUROPE | B | 6535 | 784200 |
| 2023-12-01 | NA | B | 4966 | 595920 |
| 2023-12-01 | CHINA | B | 3853 | 462360 |

### `actions`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `action_id` | **oui** | texte | identifiant action |
| `root_cause` | **oui** | texte | code cause racine |
| `action_date` | **oui** | date | date de mise en place de l'action |
| `site` | non | texte | usine |
| `reference` | non | texte | référence produit (CAI…) |
| `family` | non | texte | famille / gamme |
| `step` | non | texte | étape process en cause |
| `machine` | non | texte | machine / ligne en cause |

Exemple :

| action_id | root_cause | action_date | site |
|---|---|---|---|
| A-001 | DOSAGE | 2025-03-30 |  |
| A-002 | SOUDURE | 2025-12-30 | FR-CLF |
| A-003 | BULLE | 2025-07-30 |  |

### `deployments`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `action_id` | **oui** | texte | identifiant action |
| `site` | **oui** | texte | usine |
| `deployment_date` | non | date | date de déploiement sur le site |
| `target` | non | booléen | le site est concerné par l'action |

Exemple :

| action_id | site | deployment_date | target |
|---|---|---|---|
| A-001 | FR-CLF | 2025-03-30 | True |
| A-001 | ES-VIT | 2025-07-17 | True |
| A-001 | US-GVL | 2025-06-06 | True |

### `alerts`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `alert_id` | non | texte | identifiant alerte |
| `alert_date` | **oui** | date | date de l'alerte |
| `confirmed` | non | booléen | alerte confirmée (vide = pas encore qualifiée) |
| `source` | non | texte | origine de l'alerte (SPC, ML…) |
| `site` | non | texte | usine |
| `family` | non | texte | famille / gamme |

Exemple :

| alert_id | alert_date | source | site | confirmed |
|---|---|---|---|---|
| AL0000 | 2024-03-14 | Terrain | ES-VIT | False |
| AL0001 | 2025-07-16 | SPC | CN-SHY | False |
| AL0002 | 2025-07-15 | SPC | ES-VIT | False |

### `cgl_production`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `prod_date` | **oui** | date | date de fabrication de la pièce / du lot |
| `cgl` | **oui** | texte | code CGL (fabrication) ; dans les retours, le plus précis |
| `site` | non | texte | usine |
| `reference` | non | texte | référence produit (CAI…) |
| `quantity` | **oui** | nombre | quantité (1 par défaut dans returns) |

Exemple :

| prod_date | reference | site | cgl | quantity |
|---|---|---|---|---|
| 2023-12-01 | 000100 | A1 | CGL0001 | 6915 |
| 2024-01-01 | 000100 | A1 | CGL0001 | 6888 |
| 2024-02-01 | 000100 | A1 | CGL0001 | 6830 |

### `cgl_components`

| Colonne canonique | Obligatoire | Type | Description |
|---|---|---|---|
| `cgl` | **oui** | texte | code CGL (fabrication) ; dans les retours, le plus précis |
| `component` | **oui** | texte | type de composant du poste |
| `material` | **oui** | texte | matière du poste |
| `post` | non | texte | poste de la nomenclature |

Exemple :

| cgl | post | component | material |
|---|---|---|---|
| CGL0001 | BAP1 | BANDE | G3 |
| CGL0001 | BAP2 | BANDE | G3 |
| CGL0001 | FLP1 | FLANC | F2 |

## 3. KPI

| KPI | Tables requises | Tables optionnelles | Valeur clé |
|---|---|---|---|
| [`ppm`](#ppm) | returns | production, sales | Taux de retour (PPM) (PPM) |
| [`cost_of_poor_quality`](#cost_of_poor_quality) | returns | sales | Coût de non-qualité (% CA) |
| [`closure_time`](#closure_time) | returns | — | Délai de clôture (médiane) (jours) |
| [`detection_delay`](#detection_delay) | returns | production | Délai de détection (médiane) (jours) |
| [`latent_exposure`](#latent_exposure) | returns, production | — | Exposition latente (unités) |
| [`cohort_curves`](#cohort_curves) | returns, production | — | Courbes de retour par cohorte (—) |
| [`maturity_projection`](#maturity_projection) | returns, production | — | Taux de retour projeté à maturité (PPM) |
| [`causal_resolution_rate`](#causal_resolution_rate) | returns | — | Taux de résolution causale (profondeur max) (%) |
| [`nff_rate`](#nff_rate) | returns | — | Taux NFF (%) |
| [`recurrence_rate`](#recurrence_rate) | returns, actions | — | Taux de récidive (%) |
| [`deployment_delay`](#deployment_delay) | deployments | actions | Délai de propagation (médiane) (jours) |
| [`alert_precision`](#alert_precision) | alerts | — | Précision des alertes (%) |
| [`iqle`](#iqle) | returns | sales, production | IQLE 2026Q3 (ppM 12 mois glissants) (ppM) |
| [`law_l`](#law_l) | returns | sales, production | Loi L 2026Q3 — ppM moyen de la population (ppM) |
| [`tev`](#tev) | returns | sales, production | TEV - ref 2026Q3 (ppM) |
| [`constant_exposure`](#constant_exposure) | returns | sales, production | ppM à exposition constante (12 trimestres, dernière cohorte) — réf. 2026Q3 (ppM) |
| [`tev_compare`](#tev_compare) | returns | sales, production | TEV family = C comparé à autres valeurs de family (référence) — réf. 2026Q3 (×) |
| [`silence_index`](#silence_index) | returns, sales | — | Indice de silence (groupes silencieux) |
| [`risk_priority`](#risk_priority) | returns | — | Score de priorité (max) (score) |
| [`concentration`](#concentration) | returns | — | Concentration des causes (Gini) (Gini) |
| [`funnel`](#funnel) | returns | sales, production | Funnel plot par reference — 10/2025 → 09/2026 (groupes) |
| [`mix_rate`](#mix_rate) | returns | sales, production | Effet mix / effet taux (ppM) par family — 10/2025 → 09/2026 contre 10/2024 → 09/2025 (ppM) |
| [`production_changepoint`](#production_changepoint) | returns | production, sales | Rupture de production — ppM à 2 trimestres d'âge par mois de fabrication (×) |
| [`cusum`](#cusum) | returns | sales, production | CUSUM (détection d'une hausse ×1,5) (groupes en alerte) |
| [`anomaly_matrix`](#anomaly_matrix) | returns | sales, production | Matrice d'anomalies reference × market — 10/2025 → 09/2026 (cases) |
| [`chain_ladder`](#chain_ladder) | returns | production, sales | Projection chain-ladder à 12 trimestres — réf. 2026Q3 (cohortes) |
| [`defect_emergence`](#defect_emergence) | returns | — | Émergence de codes défaut (root_cause) — 10/2025 → 09/2026 (codes) |
| [`seasonality`](#seasonality) | returns | sales, production | Saisonnalité des retours (mois) |
| [`criteria_screening`](#criteria_screening) | returns | — | Dive-in — critères qui distinguent reference D004 (critères) |
| [`influential_strata`](#influential_strata) | returns | — | Dive-in — strates influentes de reference D004 (strates) |
| [`criteria_correlation`](#criteria_correlation) | returns | — | Dive-in — corrélations entre critères (groupes) |
| [`returns_flow`](#returns_flow) | returns | — | Dive-in — parcours des retours de reference D004 (%) |
| [`tev_bayes`](#tev_bayes) | returns | production, sales | Cohortes en dérive — TEV bayésienne à l'âge 20 (trimestres) (cohorte(s) au-dessus du niveau habituel) |
| [`cgl_completion`](#cgl_completion) | returns, cgl_production | — | Remplissage des codes CGL / MACRO (% exploitables) |
| [`cgl_production_check`](#cgl_production_check) | cgl_production, production | — | PROD_CGL comparée à F_PRODUCTION (%) |
| [`cgl_materials`](#cgl_materials) | returns, cgl_production, cgl_components | — | ppM par matière et composant — 12 mois à fin 2026Q3 (matières) |

### ppm

**Taux de retour (PPM)** : Retours par million d'unités produites (ou vendues). Option 'parent' : lissage bayésien des petites séries (ex. référence lissée vers sa famille).

- Tables requises : `returns` ; optionnelles : `production, sales`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string / null | — | Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage. |
| `denominator` | string | auto | Base du taux : production (cohorte de fabrication) ou ventes. |
| `parent` | string / null | — | Niveau parent pour le lissage bayésien, ex. 'family'. |
| `min_volume` | number | 0 | Volume minimum pour afficher un groupe. |

**Appel**

```python
res = q.ppm(by='family', period='Q')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `family` | texte |
| `period` | date |
| `returns` | nombre |
| `volume` | nombre |
| `ppm` | nombre |

Valeur clé sur les données d'exemple : `321.4` PPM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "ppm",
  "label": "Taux de retour (PPM)",
  "value": 321.4156,
  "unit": "PPM",
  "description": "",
  "params": {
    "by": [
      "family"
    ],
    "period": "Q",
    "denominator": "production",
    "parent": null
  },
  "meta": {},
  "warnings": [],
  "n_rows": 52,
  "truncated": true,
  "columns": [
    "family",
    "period",
    "returns",
    "volume",
    "ppm"
  ],
  "rows": [
    {
      "family": "A",
      "period": "2023-10-01T00:00:00.000",
      "returns": 41,
      "volume": 126457,
      "ppm": 324.2209
    },
    {
      "family": "C",
      "period": "2023-10-01T00:00:00.000",
      "returns": 28,
      "volume": 37371,
      "ppm": 749.2441
    }
  ]
}
```

### cost_of_poor_quality

**Coût de non-qualité** : Somme des coûts de retour, et part du chiffre d'affaires si 'sales.revenue' est fourni.

- Tables requises : `returns` ; optionnelles : `sales`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string / null | — | Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage. |

**Appel**

```python
res = q.cost_of_poor_quality(by='site')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `site` | texte |
| `returns` | nombre |
| `cost` | nombre |
| `cost_per_return` | nombre |

Valeur clé sur les données d'exemple : `0.03083` % CA

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "cost_of_poor_quality",
  "label": "Coût de non-qualité",
  "value": 0.0308,
  "unit": "% CA",
  "description": "",
  "params": {
    "by": [
      "site"
    ],
    "period": null
  },
  "meta": {
    "total_cost": 403019.9538115519,
    "copq_pct_revenue": 0.030825504678517905
  },
  "warnings": [
    "Le CA n'a pas toutes les colonnes de regroupement : seul le ratio global est calculé."
  ],
  "n_rows": 5,
  "truncated": true,
  "columns": [
    "site",
    "returns",
    "cost",
    "cost_per_return"
  ],
  "rows": [
    {
      "site": "FR-CLF",
      "returns": 1167,
      "cost": 138479.8972,
      "cost_per_return": 118.6632
    },
    {
      "site": "ES-VIT",
      "returns": 773,
      "cost": 89854.5156,
      "cost_per_return": 116.2413
    }
  ]
}
```

### closure_time

**Délai de clôture des dossiers** : Délai entre réception du retour et clôture du dossier (médiane, P90) + âge des dossiers ouverts.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string / null | — | Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.closure_time(period='M')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `period` | date |
| `n` | nombre |
| `n_open` | nombre |
| `median_days` | nombre |
| `mean_days` | nombre |
| `p90_days` | nombre |
| `median_open_age_days` | nombre |
| `pct_open` | nombre |

Valeur clé sur les données d'exemple : `19` jours

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "closure_time",
  "label": "Délai de clôture (médiane)",
  "value": 19.0,
  "unit": "jours",
  "description": "",
  "params": {
    "by": [],
    "period": "M",
    "as_of": "2026-11-29"
  },
  "meta": {},
  "warnings": [],
  "n_rows": 35,
  "truncated": true,
  "columns": [
    "period",
    "n",
    "n_open",
    "median_days",
    "mean_days",
    "p90_days",
    "median_open_age_days",
    "pct_open"
  ],
  "rows": [
    {
      "period": "2024-01-01T00:00:00.000",
      "n": 5,
      "n_open": 0,
      "median_days": 24.0,
      "mean_days": 26.0,
      "p90_days": 41.6,
      "median_open_age_days": null,
      "pct_open": 0.0
    },
    {
      "period": "2024-02-01T00:00:00.000",
      "n": 8,
      "n_open": 0,
      "median_days": 16.5,
      "mean_days": 22.75,
      "p90_days": 43.3,
      "median_open_age_days": null,
      "pct_open": 0.0
    }
  ]
}
```

### detection_delay

**Délai de détection** : Temps entre la fabrication d'un lot et sa détection (n-ième retour ou date d'alerte). Mesure la vigilance du système qualité.

- Tables requises : `returns` ; optionnelles : `production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string / null | — | Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage. |
| `level` | string | lot_id | Granularité détectée (lot_id, machine...). |
| `min_returns` | integer | 1 | Nombre de retours à partir duquel un lot est considéré détecté. |
| `detail` | boolean | False | Retourner le détail par lot. |

**Appel**

```python
res = q.detection_delay(by='site')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `site` | texte |
| `n_detected` | nombre |
| `median_days` | nombre |
| `mean_days` | nombre |
| `p90_days` | nombre |

Valeur clé sur les données d'exemple : `139` jours

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "detection_delay",
  "label": "Délai de détection (médiane)",
  "value": 139.0,
  "unit": "jours",
  "description": "",
  "params": {
    "by": [
      "site"
    ],
    "period": null,
    "level": "lot_id",
    "min_returns": 1
  },
  "meta": {},
  "warnings": [],
  "n_rows": 5,
  "truncated": true,
  "columns": [
    "site",
    "n_detected",
    "median_days",
    "mean_days",
    "p90_days"
  ],
  "rows": [
    {
      "site": "BR-RES",
      "n_detected": 89,
      "median_days": 153.0,
      "mean_days": 172.7753,
      "p90_days": 344.6
    },
    {
      "site": "CN-SHY",
      "n_detected": 187,
      "median_days": 144.0,
      "mean_days": 176.7219,
      "p90_days": 345.2
    }
  ]
}
```

### latent_exposure

**Exposition latente** : Unités encore sur le terrain issues des mêmes lots / étapes / machines que des retours constatés, et retours futurs attendus (projection Weibull si fournie).

- Tables requises : `returns, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `level` | string / array | lot_id | Niveau de suspicion, ex. 'lot_id' ou ['site','machine']. |
| `min_returns` | integer | 2 | Retours minimum pour qu'un groupe soit suspect. |
| `alpha` | number | 0.01 | Seuil du test de Poisson (excès de retours vs taux global). |
| `min_ppm` | number / null | — | PPM projeté minimum pour qu'un groupe soit suspect. |
| `unit_cost` | number / null | — | Coût moyen d'un retour pour estimer le coût à risque. |
| `only_suspect` | boolean | True |  |
| `weibull` | string / null | — | 'auto' = projection Weibull des retours futurs (recommandé). |
| `maturity_quarters` | integer / string / null | 12 | Horizon de maturité en trimestres, ou 'auto' : âge auquel 90 % des retours sont arrivés (mesuré sur les données). |
| `maturity_share` | number | 0.9 | Avec maturity_quarters='auto' : part des retours arrivés qui définit la maturité (0.9 = 90 %). |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.latent_exposure(level=['site', 'machine'], weibull='auto', unit_cost=120)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `site` | texte |
| `machine` | texte |
| `produced` | nombre |
| `median_prod_date` | date |
| `returned` | nombre |
| `expected_to_date` | nombre |
| `ratio_vs_expected` | nombre |
| `p_value_high` | nombre |
| `obs_ppm` | nombre |
| `projected_ppm` | nombre |
| `completion_pct` | nombre |
| `low_confidence` | booléen |
| `suspect` | booléen |
| `in_field` | nombre |
| `expected_future_returns` | nombre |
| `excess_future_returns` | nombre |
| `cost_at_risk` | nombre |
| `group` | texte |

Valeur clé sur les données d'exemple : `1.257e+06` unités

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "latent_exposure",
  "label": "Exposition latente",
  "value": 1257173.0,
  "unit": "unités",
  "description": "Exposition latente.\n\n1. Pour chaque groupe (``level``), on compare les retours observés aux retours attendus avec le taux\n   global (ajusté de l'âge des pièces si Weibull) ; un groupe est *suspect* si l'excès est\n   statistiquement significatif (test de Poisson, ``alpha``) et ``returned >= min_returns``.\n2. Pour les groupes suspects : unités encore sur le terrain et retours futurs attendus.\n   Avec Weibull, chaque ligne de production est vieillie individuellement (âges mélangés gérés).\n",
  "params": {
    "level": [
      "site",
      "machine"
    ],
    "min_returns": 2,
    "alpha": 0.01,
    "min_ppm": null,
    "maturity_quarters": 12
  },
  "meta": {
    "method": "weibull",
    "maturity_quarters": 12,
    "maturity": null,
    "global_projected_ppm": 333.8365778907427,
    "n_groups": 20,
    "n_suspect_groups": 2,
    "expected_future_returns_total": 158.0436946580046,
    "excess_future_returns_total": 54.7231534878179,
    "as_of": "2026-11-29",
    "weibull": {
      "shape": 1.5850528014274048,
      "scale": 10.543946805970144
    },
    "cost_at_risk_total": 18965.24335896055
  },
  "warnings": [
    "828 retours non rattachés à un groupe de production (niveau ['site', 'machine'] inconnu ou absent de la table production) : exclus."
  ],
  "n_rows": 2,
  "truncated": false,
  "columns": [
    "site",
    "machine",
    "produced",
    "median_prod_date",
    "returned",
    "expected_to_date",
    "ratio_vs_expected",
    "p_value_high",
    "obs_ppm",
    "projected_ppm",
    "completion_pct",
    "low_confidence",
    "suspect",
    "in_field",
    "expected_future_returns",
    "excess_future_returns",
    "cost_at_risk",
    "group"
  ],
  "rows": [
    {
      "site": "FR-CLF",
      "machine": "M3",
      "produced": 726663,
      "median_prod_date": "2025-03-25T12:00:00.000",
      "returned": 311,
      "expected_to_date": 180.2975,
      "ratio_vs_expected": 1.7249,
      "p_value_high": 0.0,
      "obs_ppm": 427.9838,
      "projected_ppm": 575.8437,
      "completion_pct": 74.3229,
      "low_confidence": false,
      "suspect": true,
      "in_field": 726352,
      "expected_future_returns": 107.4443,
      "excess_future_returns": 45.1551,
      "cost_at_risk": 12893.3163,
      "group": "FR-CLF / M3"
    },
    {
      "site": "CN-SHY",
      "machine": "M3",
      "produced": 530989,
      "median_prod_date": "2025-05-29T12:00:00.000",
      "returned": 168,
      "expected_to_date": 136.2322,
      "ratio_vs_expected": 1.2332,
      "p_value_high": 0.0047,
      "obs_ppm": 316.3907,
      "projected_ppm": 411.6835,
      "completion_pct": 76.8529,
      "low_confidence": false,
      "suspect": true,
      "in_field": 530821,
      "expected_future_returns": 50.5994,
      "excess_future_returns": 9.568,
      "cost_at_risk": 6071.9271,
      "group": "CN-SHY / M3"
    }
  ]
}
```

### cohort_curves

**Courbes de retour par cohorte** : PPM cumulé selon l'âge (trimestres depuis la fabrication) pour chaque cohorte de production. Une cohorte récente qui monte plus vite que les anciennes = dérive précoce.

- Tables requises : `returns, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `cohort_freq` | string | Q | Taille des cohortes ('M', 'Q', 'Y'). |
| `max_age` | integer / null | — | Âge maximum affiché (trimestres). |
| `last_n_cohorts` | integer / null | — | Ne garder que les N dernières cohortes. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.cohort_curves(cohort_freq='Q', last_n_cohorts=8)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `cohort` | texte |
| `produced` | nombre |
| `age` | nombre |
| `returns` | nombre |
| `cum_returns` | nombre |
| `cum_ppm` | nombre |

Valeur clé sur les données d'exemple : `None` 

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "cohort_curves",
  "label": "Courbes de retour par cohorte",
  "value": null,
  "unit": "",
  "description": "",
  "params": {
    "by": [],
    "cohort_freq": "Q",
    "as_of": "2026-11-29"
  },
  "meta": {},
  "warnings": [],
  "n_rows": 36,
  "truncated": true,
  "columns": [
    "cohort",
    "produced",
    "age",
    "returns",
    "cum_returns",
    "cum_ppm"
  ],
  "rows": [
    {
      "cohort": "2025Q1",
      "produced": 964897,
      "age": 0,
      "returns": 12,
      "cum_returns": 12,
      "cum_ppm": 12.4366
    },
    {
      "cohort": "2025Q1",
      "produced": 964897,
      "age": 1,
      "returns": 62,
      "cum_returns": 74,
      "cum_ppm": 76.6921
    }
  ]
}
```

### maturity_projection

**Taux de retour projeté à maturité** : Projette le PPM final de chaque cohorte (loi de Weibull ajustée sur les délais de retour). Permet de comparer une cohorte de 3 mois à une cohorte de 3 ans.

- Tables requises : `returns, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `maturity_quarters` | integer / string / null | 12 | Horizon de maturité en trimestres, ou 'auto' : âge auquel 90 % des retours sont arrivés (mesuré sur les données). |
| `maturity_share` | number | 0.9 | Avec maturity_quarters='auto' : part des retours arrivés qui définit la maturité (0.9 = 90 %). |
| `cohort_freq` | string | Q |  |
| `max_factor` | number | 10 | Facteur d'extrapolation maximum (évite l'explosion des cohortes très jeunes). |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.maturity_projection(cohort_freq='Q', maturity_quarters=12)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `cohort` | texte |
| `produced` | nombre |
| `returned` | nombre |
| `age_months` | nombre |
| `completion_pct` | nombre |
| `factor` | nombre |
| `obs_ppm` | nombre |
| `projected_ppm` | nombre |
| `low_confidence` | booléen |

Valeur clé sur les données d'exemple : `417.7` PPM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "maturity_projection",
  "label": "Taux de retour projeté à maturité",
  "value": 417.7344,
  "unit": "PPM",
  "description": "",
  "params": {
    "by": [],
    "maturity_quarters": 12,
    "cohort_freq": "Q",
    "as_of": "2026-11-29"
  },
  "meta": {
    "weibull": {
      "shape": 1.5850528014274048,
      "scale": 10.543946805970144
    },
    "maturity_quarters": 12,
    "maturity": null,
    "maturity_months": 36,
    "share_returned_by_12m_pct": 70.76384778083259
  },
  "warnings": [
    "Moins de 30 retours sur des cohortes matures : Weibull ajustée sur toutes les cohortes (biais vers les délais courts, projection probablement sous-estimée)."
  ],
  "n_rows": 13,
  "truncated": true,
  "columns": [
    "cohort",
    "produced",
    "returned",
    "age_months",
    "completion_pct",
    "factor",
    "obs_ppm",
    "projected_ppm",
    "low_confidence"
  ],
  "rows": [
    {
      "cohort": "2023Q4",
      "produced": 284384,
      "returned": 137,
      "age_months": 35.4825,
      "completion_pct": 99.9843,
      "factor": 1.0002,
      "obs_ppm": 481.743,
      "projected_ppm": 481.8185,
      "low_confidence": false
    },
    {
      "cohort": "2024Q1",
      "produced": 700684,
      "returned": 332,
      "age_months": 33.3963,
      "completion_pct": 99.8914,
      "factor": 1.0011,
      "obs_ppm": 473.8227,
      "projected_ppm": 474.3379,
      "low_confidence": false
    }
  ]
}
```

### causal_resolution_rate

**Taux de résolution causale** : Part des retours rattachés à chaque niveau de traçabilité (étape, machine, lot...). Profondeur cumulée : rattaché à TOUS les niveaux jusqu'à celui-ci.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `levels` | array | ['root_cause', 'step', 'machine', 'lot_id'] | Niveaux de traçabilité, du plus large au plus fin. |

**Appel**

```python
res = q.causal_resolution_rate()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `total` | nombre |
| `known` | nombre |
| `known_cum` | nombre |
| `level` | texte |
| `depth` | nombre |
| `rate_pct` | nombre |
| `cumulative_rate_pct` | nombre |

Valeur clé sur les données d'exemple : `63.93` %

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "causal_resolution_rate",
  "label": "Taux de résolution causale (profondeur max)",
  "value": 63.9349,
  "unit": "%",
  "description": "",
  "params": {
    "by": [],
    "levels": [
      "root_cause",
      "step",
      "machine",
      "lot_id"
    ]
  },
  "meta": {},
  "warnings": [],
  "n_rows": 4,
  "truncated": true,
  "columns": [
    "total",
    "known",
    "known_cum",
    "level",
    "depth",
    "rate_pct",
    "cumulative_rate_pct"
  ],
  "rows": [
    {
      "total": 3380,
      "known": 2740,
      "known_cum": 2740,
      "level": "root_cause",
      "depth": 1,
      "rate_pct": 81.0651,
      "cumulative_rate_pct": 81.0651
    },
    {
      "total": 3380,
      "known": 3116,
      "known_cum": 2659,
      "level": "step",
      "depth": 2,
      "rate_pct": 92.1893,
      "cumulative_rate_pct": 78.6686
    }
  ]
}
```

### nff_rate

**Taux « sans défaut constaté » (NFF)** : Part des retours expertisés sans défaut trouvé : signale mauvais usage, notice peu claire ou politique commerciale trop souple.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string / null | — | Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage. |

**Appel**

```python
res = q.nff_rate(by='market')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `market` | texte |
| `evaluated` | nombre |
| `nff` | nombre |
| `nff_pct` | nombre |

Valeur clé sur les données d'exemple : `14.85` %

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "nff_rate",
  "label": "Taux NFF",
  "value": 14.8521,
  "unit": "%",
  "description": "",
  "params": {
    "by": [
      "market"
    ],
    "period": null
  },
  "meta": {},
  "warnings": [],
  "n_rows": 5,
  "truncated": true,
  "columns": [
    "market",
    "evaluated",
    "nff",
    "nff_pct"
  ],
  "rows": [
    {
      "market": "NA",
      "evaluated": 939,
      "nff": 220,
      "nff_pct": 23.4292
    },
    {
      "market": "AFRICA",
      "evaluated": 258,
      "nff": 33,
      "nff_pct": 12.7907
    }
  ]
}
```

### recurrence_rate

**Taux de récidive après action corrective** : Part des actions correctives dont la cause réapparaît sur des pièces fabriquées APRÈS l'action, dans la fenêtre d'observation. Mesure l'efficacité réelle des 8D.

- Tables requises : `returns, actions`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `window_days` | integer | 180 | Fenêtre d'observation (jours). |
| `date_basis` | string | prod_date | prod_date = pièces fabriquées après l'action (recommandé). |
| `by` | string / array / null | — | Agrégation optionnelle sur des colonnes de la table actions. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.recurrence_rate(window_days=180)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `action_id` | texte |
| `root_cause` | texte |
| `action_date` | date |
| `site` | texte |
| `n_recurrences` | nombre |
| `recurred` | booléen |
| `status` | texte |

Valeur clé sur les données d'exemple : `33.33` %

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "recurrence_rate",
  "label": "Taux de récidive",
  "value": 33.3333,
  "unit": "%",
  "description": "",
  "params": {
    "window_days": 180,
    "date_basis": "prod_date",
    "by": [],
    "as_of": "2026-11-29"
  },
  "meta": {
    "n_actions": 4,
    "n_evaluated": 3,
    "scope_columns": [
      "site"
    ]
  },
  "warnings": [],
  "n_rows": 4,
  "truncated": true,
  "columns": [
    "action_id",
    "root_cause",
    "action_date",
    "site",
    "n_recurrences",
    "recurred",
    "status"
  ],
  "rows": [
    {
      "action_id": "A-001",
      "root_cause": "DOSAGE",
      "action_date": "2025-03-30T00:00:00.000",
      "site": null,
      "n_recurrences": 0.0,
      "recurred": false,
      "status": "évaluée"
    },
    {
      "action_id": "A-002",
      "root_cause": "SOUDURE",
      "action_date": "2025-12-30T00:00:00.000",
      "site": "FR-CLF",
      "n_recurrences": 42.0,
      "recurred": true,
      "status": "évaluée"
    }
  ]
}
```

### deployment_delay

**Délai de propagation horizontale** : Temps pour déployer une action corrective sur tous les sites concernés après sa première mise en place, et taux de couverture.

- Tables requises : `deployments` ; optionnelles : `actions`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Agrégation (ex. 'site' pour voir les sites lents). |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.deployment_delay(by='site')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `site` | texte |
| `n_targets` | nombre |
| `n_deployed` | nombre |
| `median_delay_days` | nombre |
| `max_delay_days` | nombre |
| `max_pending_days` | nombre |
| `coverage_pct` | nombre |

Valeur clé sur les données d'exemple : `40` jours

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "deployment_delay",
  "label": "Délai de propagation (médiane)",
  "value": 40.0,
  "unit": "jours",
  "description": "",
  "params": {
    "by": [
      "site"
    ],
    "as_of": "2026-11-19"
  },
  "meta": {
    "coverage_pct_total": 95.0,
    "n_pending": 1
  },
  "warnings": [],
  "n_rows": 5,
  "truncated": true,
  "columns": [
    "site",
    "n_targets",
    "n_deployed",
    "median_delay_days",
    "max_delay_days",
    "max_pending_days",
    "coverage_pct"
  ],
  "rows": [
    {
      "site": "CN-SHY",
      "n_targets": 4,
      "n_deployed": 4,
      "median_delay_days": 69.0,
      "max_delay_days": 128.0,
      "max_pending_days": null,
      "coverage_pct": 100.0
    },
    {
      "site": "ES-VIT",
      "n_targets": 4,
      "n_deployed": 4,
      "median_delay_days": 47.0,
      "max_delay_days": 72.0,
      "max_pending_days": null,
      "coverage_pct": 100.0
    }
  ]
}
```

### alert_precision

**Précision des alertes** : Part des alertes automatiques confirmées comme vrais problèmes (les alertes non encore qualifiées sont exclues). Évite la fatigue d'alerte.

- Tables requises : `alerts`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string / null | — | Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage. |

**Appel**

```python
res = q.alert_precision(by='source')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `source` | texte |
| `n_alerts` | nombre |
| `n_evaluated` | nombre |
| `n_confirmed` | nombre |
| `precision_pct` | nombre |
| `n_pending` | nombre |

Valeur clé sur les données d'exemple : `51.75` %

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "alert_precision",
  "label": "Précision des alertes",
  "value": 51.7544,
  "unit": "%",
  "description": "",
  "params": {
    "by": [
      "source"
    ],
    "period": null
  },
  "meta": {},
  "warnings": [],
  "n_rows": 3,
  "truncated": true,
  "columns": [
    "source",
    "n_alerts",
    "n_evaluated",
    "n_confirmed",
    "precision_pct",
    "n_pending"
  ],
  "rows": [
    {
      "source": "ML",
      "n_alerts": 50,
      "n_evaluated": 46,
      "n_confirmed": 23,
      "precision_pct": 50.0,
      "n_pending": 4
    },
    {
      "source": "SPC",
      "n_alerts": 33,
      "n_evaluated": 32,
      "n_confirmed": 8,
      "precision_pct": 25.0,
      "n_pending": 1
    }
  ]
}
```

### iqle

**IQLE / IQLP (ppM glissant 12 mois)** : Retours des 12 derniers mois × 1e6 / moyenne des ventes (IQLE) ou de la production (IQLP) des 3 dernières fenêtres de 12 mois, pour les 4 dernières années glissantes à fin de trimestre de référence. Une ligne TOTAL est ajoutée et les groupes sont classés.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet à as_of. |
| `exposure` | string | sales | Dénominateur : ventes (IQLE) ou production (IQLP). |
| `n_windows` | integer | 4 | Nombre d'années glissantes affichées. |
| `how` | string | outer | inner = groupes présents dans les retours ET le dénominateur. |
| `multiplier` | number | 1000000 | 1e6 = ppM. |
| `include_total` | boolean | True |  |
| `projection` | boolean / string | False | Valeur projetée : 'maturity' (ou True) = IQLE une fois tous les retours des ventes du dénominateur arrivés ; 'next_year' = prévision de l'année glissante suivante. |
| `maturity_quarters` | integer / string / null | None | Âge de maturité des retours, en trimestres, ou 'auto' (défaut). |
| `maturity_share` | number | 0.9 | Avec maturity_quarters='auto' : part des retours arrivés qui définit la maturité (0.9 = 90 %, 0.99 = presque tous). |
| `future_volume` | number / string / object / null | None | Scénario : volume à venir. Vide = celui des 12 derniers mois ; un nombre = volume annuel ; '+5%' = évolution par an ; {'2027': 1200000, '2028Q1': 300000} = par année ou trimestre. |
| `improvement_pct` | number / null | None | Scénario : % de retours en moins (20 = −20 %) sur ce qui sera fabriqué ou vendu à partir de improvement_from (jamais sur l'existant). |
| `improvement_from` | string / null | None | Trimestre de début de l'amélioration (ex. '2027Q1'). Défaut : le trimestre qui suit la référence. |
| `forecast_years` | integer | 1 | Avec projection='next_year' : nombre d'années glissantes prévues (1 à 3). |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.iqle(by='family')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `family` | texte |
| `window` | nombre |
| `period_end` | texte |
| `label` | texte |
| `sales` | nombre |
| `sales_avg3` | nombre |
| `returns` | nombre |
| `ppm` | nombre |
| `rank` | nombre |

Valeur clé sur les données d'exemple : `492.9` ppM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "iqle",
  "label": "IQLE 2026Q3 (ppM 12 mois glissants)",
  "value": 492.8824,
  "unit": "ppM",
  "description": "",
  "params": {
    "by": [
      "family"
    ],
    "ref_quarter": "2026Q3",
    "exposure": "sales",
    "n_windows": 4,
    "how": "outer"
  },
  "meta": {
    "ref_quarter": "2026Q3",
    "indicator": "IQLE"
  },
  "warnings": [],
  "n_rows": 20,
  "truncated": true,
  "columns": [
    "family",
    "window",
    "period_end",
    "label",
    "sales",
    "sales_avg3",
    "returns",
    "ppm",
    "rank"
  ],
  "rows": [
    {
      "family": "TOTAL",
      "window": 0,
      "period_end": "2026Q3",
      "label": "2025-Q4 → 2026-Q3",
      "sales": 3484338.0,
      "sales_avg3": 3284759.3333,
      "returns": 1619.0,
      "ppm": 492.8824,
      "rank": null
    },
    {
      "family": "TOTAL",
      "window": 1,
      "period_end": "2025Q3",
      "label": "2024-Q4 → 2025-Q3",
      "sales": 3630700.0,
      "sales_avg3": 2123313.3333,
      "returns": 1154.0,
      "ppm": 543.4902,
      "rank": null
    }
  ]
}
```

### law_l

**Loi L (écart à la droite des moyennes)** : Classe les groupes selon leur distance à la droite qui joint le retour moyen et le ppM moyen (retours et ppM IQLE de la dernière année glissante). FctL = distance / σL : plus elle est grande, plus le groupe s'écarte de la population.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Groupes à positionner (obligatoire), ex. 'reference'. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet à as_of. |
| `exposure` | string | sales | Dénominateur : ventes (IQLE) ou production (IQLP). |
| `sales_threshold` | number | 1000 | Volume minimum pour entrer dans le calcul. |
| `ddof` | integer | 1 | ddof de l'écart-type σL. |
| `rank_by_abs` | boolean | True | Classer sur |FctL| (True) ou sur FctL (False). |
| `how` | string | outer |  |
| `highlight` | string / number / array / null | None | Élément(s) de 'by' mis en évidence (bulle jaune) sur le graphe. |
| `improve` | string / number / array / object / null | None | Simulation : élément(s) de 'by' à améliorer. '753125' ou '753125, 552938' (avec improvement_pct), ou un % par élément : '753125: 30; 552938: 50'. |
| `improvement_pct` | number / null | None | Simulation : % de retours en moins pour les éléments de improve. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.law_l(by='family')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `family` | texte |
| `sales` | nombre |
| `returns` | nombre |
| `ppm` | nombre |
| `in_scope` | booléen |
| `distance` | nombre |
| `fct_l` | nombre |
| `rank` | nombre |

Valeur clé sur les données d'exemple : `492.9` ppM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "law_l",
  "label": "Loi L 2026Q3 — ppM moyen de la population",
  "value": 492.8823,
  "unit": "ppM",
  "description": "",
  "params": {
    "by": [
      "family"
    ],
    "ref_quarter": "2026Q3",
    "exposure": "sales",
    "sales_threshold": 1000,
    "ddof": 1,
    "rank_by_abs": true
  },
  "meta": {
    "ref_quarter": "2026Q3",
    "n_elements": 4,
    "sales_threshold": 1000,
    "mu_ret": 404.75,
    "mu_ppm": 492.8822805927983,
    "A": 0.0024706609017912293,
    "B": 0.002028882025941939,
    "D": 0.0031969559844999616,
    "sigma_l": 2527.6155743280187,
    "sigma_ppm": 398.28218859160575,
    "sigma_ret": 327.0653504495407,
    "ddof": 1,
    "rank_by_abs": true,
    "headline": "2 family à plus de 2 σL au-dessus de la droite des moyennes : D (FctL 2,5), C (FctL 2,3)."
  },
  "warnings": [],
  "n_rows": 4,
  "truncated": true,
  "columns": [
    "family",
    "sales",
    "returns",
    "ppm",
    "in_scope",
    "distance",
    "fct_l",
    "rank"
  ],
  "rows": [
    {
      "family": "D",
      "sales": 345910,
      "returns": 364,
      "ppm": 1052.0,
      "in_scope": true,
      "distance": 6361.3777,
      "fct_l": 2.5168,
      "rank": 1
    },
    {
      "family": "C",
      "sales": 686779,
      "returns": 525,
      "ppm": 764.0,
      "in_scope": true,
      "distance": 5777.8801,
      "fct_l": 2.2859,
      "rank": 2
    }
  ]
}
```

### tev

**TEV (ppM cumulé par âge et année de fabrication)** : Courbes de retours cumulés par âge (trimestres) pour chaque année de fabrication, rapportés aux ventes (ou à la production) de l'année. Retours complets jusqu'à ref_quarter − 1 an, incomplets jusqu'à ref_quarter (+ extra_age).

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet à as_of. |
| `exposure` | string | sales | Dénominateur : ventes (IQLE) ou production (IQLP). |
| `extra_age` | integer | 1 | Trimestres d'âge ajoutés en fin de courbe (0 = règle d'origine). |
| `multiplier` | number | 1000000 |  |
| `drift` | boolean | False | Détecte les années qui dérivent vers le haut par rapport aux autres et affiche une bulle sur leur courbe. |
| `drift_ratio` | number | 1.5 | Facteur minimum (retours observés / attendus) pour signaler une dérive. |
| `drift_alpha` | number | 0.01 | Seuil de significativité du test statistique. |
| `drift_persistence` | integer | 2 | Nombre d'âges consécutifs en dérive avant de signaler. |
| `drift_min_returns` | number | 5 | Retours cumulés minimum pour qu'un point compte. |
| `projection` | boolean | False | Prolonge les années incomplètes jusqu'à la maturité (pointillés + bande d'incertitude à 90 %). |
| `maturity_quarters` | integer / string / null | None | Âge final de la projection, en trimestres, ou 'auto' : âge auquel 90 % des retours sont arrivés. Défaut : 'auto'. |
| `maturity_share` | number | 0.9 | Avec maturity_quarters='auto' : part des retours arrivés qui définit la maturité (0.9 = 90 %, 0.99 = presque tous). |
| `future_volume` | number / string / object / null | None | Scénario : volume à venir. Vide = celui des 12 derniers mois ; un nombre = volume annuel ; '+5%' = évolution par an ; {'2027': 1200000, '2028Q1': 300000} = par année ou trimestre. |
| `improvement_pct` | number / null | None | Scénario : % de retours en moins (20 = −20 %) sur ce qui sera fabriqué ou vendu à partir de improvement_from (jamais sur l'existant). |
| `improvement_from` | string / null | None | Trimestre de début de l'amélioration (ex. '2027Q1'). Défaut : le trimestre qui suit la référence. |
| `forecast_years` | integer | 0 | Années de fabrication futures ajoutées en projection (0 à 3) ; 1 dès qu'un scénario est donné. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.tev(drift=True)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `cohort_year` | nombre |
| `age` | nombre |
| `complete` | booléen |
| `returns` | nombre |
| `cum_returns` | nombre |
| `exposure` | nombre |
| `cum_ppm` | nombre |
| `ref_ppm` | nombre |
| `expected` | nombre |
| `ratio` | nombre |
| `p_value` | nombre |
| `drift` | booléen |

Valeur clé sur les données d'exemple : `224.4` ppM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "tev",
  "label": "TEV - ref 2026Q3",
  "value": 224.4103,
  "unit": "ppM",
  "description": "",
  "params": {
    "ref_quarter": "2026Q3",
    "exposure": "sales",
    "extra_age": 1,
    "drift": true,
    "drift_ratio": 1.5,
    "drift_alpha": 0.01,
    "drift_persistence": 2,
    "drift_min_returns": 5
  },
  "meta": {
    "ref_quarter": "2026Q3",
    "complete_until": "2025Q4",
    "returns_until": "2026Q4",
    "limits": {
      "2023": {
        "solid": 11,
        "dash": 15
      },
      "2024": {
        "solid": 7,
        "dash": 11
      },
      "2025": {
        "solid": 3,
        "dash": 7
      },
      "2026": {
        "solid": 0,
        "dash": 3
      }
    },
    "quarters": [
      {
        "quarter": "2023Q4",
        "exposure": 281847.0,
        "returns_by_manuf_quarter": 137.0
      },
      {
        "quarter": "2024Q1",
        "exposure": 706751.0,
        "returns_by_manuf_quarter": 332.0
      },
      {
        "quarter": "2024Q2",
        "exposure": 916839.0,
        "returns_by_manuf_quarter": 460.0
      },
      {
        "quarter": "2024Q3",
        "exposure": 833803.0,
        "returns_by_manuf_quarter": 382.0
      },
      {
        "quarter": "2024Q4",
        "exposure": 804511.0,
        "returns_by_manuf_quarter": 327.0
      },
      {
        "quarter": "2025Q1",
        "exposure": 965827.0,
        "returns_by_manuf_quarter": 385.0
      },
      {
        "quarter": "2025Q2",
        "exposure": 917362.0,
        "returns_by_manuf_quarter": 375.0
      },
      {
        "quarter": "2025Q3",
        "exposure": 943000.0,
        "returns_by_manuf_quarter": 282.0
      },
      {
        "quarter": "2025Q4",
        "exposure": 850113.0,
        "returns_by_manuf_quarter": 241.0
      },
      {
        "quarter": "2026Q1",
        "exposure": 884414.0,
        "returns_by_manuf_quarter": 243.0
      },
      {
        "quarter": "2026Q2",
        "exposure": 890202.0,
        "returns_by_manuf_quarter": 160.0
      },
      {
        "quarter": "2026Q3",
        "exposure": 859609.0,
        "returns_by_manuf_quarter": 49.0
      },
      {
        "quarter": "2026Q4",
        "exposure": 688935.0,
        "returns_by_manuf_quarter": 7.0
      }
    ],
    "drift": [],
    "drift_headline": "Aucune dérive détectée : les années de fabrication suivent le même profil.",
    "headline": "Aucune dérive détectée : les années de fabrication suivent le même profil."
  },
  "warnings": [],
  "n_rows": 40,
  "truncated": true,
  "columns": [
    "cohort_year",
    "age",
    "complete",
    "returns",
    "cum_returns",
    "exposure",
    "cum_ppm",
    "ref_ppm",
    "expected",
    "ratio",
    "p_value",
    "drift"
  ],
  "rows": [
    {
      "cohort_year": 2023,
      "age": 0,
      "complete": true,
      "returns": 0.0,
      "cum_returns": 0.0,
      "exposure": 281847.0,
      "cum_ppm": 0.0,
      "ref_ppm": 16.4695,
      "expected": 4.6419,
      "ratio": 0.0,
      "p_value": 1.0,
      "drift": false
    },
    {
      "cohort_year": 2023,
      "age": 1,
      "complete": true,
      "returns": 16.0,
      "cum_returns": 16.0,
      "exposure": 281847.0,
      "cum_ppm": 56.7684,
      "ref_ppm": 76.3886,
      "expected": 21.5299,
      "ratio": 0.7432,
      "p_value": 0.9053,
      "drift": false
    }
  ]
}
```

### constant_exposure

**ppM à exposition constante** : Pour chaque seuil d'âge e (trimestres), ppM des retours d'âge ≤ e rapportés à l'exposition de la cohorte. Seules les cohortes ayant au moins e trimestres de recul à ref_quarter sont gardées : les courbes sont comparables d'une cohorte à l'autre.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet à as_of. |
| `exposure` | string | sales | sales : cohorte = période de retour, dénominateur = ventes de la période (règle ATB). production : cohorte = période de fabrication. |
| `exposures` | array | [1, 3, 5, 7, 12] | Seuils d'âge en trimestres. |
| `granularity` | string | quarter |  |
| `multiplier` | number | 1000000 |  |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.constant_exposure(exposure='production')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `period` | date |
| `exposure_limit` | nombre |
| `returns` | nombre |
| `exposure` | nombre |
| `ppm` | nombre |

Valeur clé sur les données d'exemple : `None` ppM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "constant_exposure",
  "label": "ppM à exposition constante (12 trimestres, dernière cohorte) — réf. 2026Q3",
  "value": null,
  "unit": "ppM",
  "description": "",
  "params": {
    "ref_quarter": "2026Q3",
    "exposure": "production",
    "exposures": [
      1,
      3,
      5,
      7,
      12
    ],
    "granularity": "quarter"
  },
  "meta": {
    "ref_quarter": "2026Q3",
    "last_cohort_by_exposure": {
      "1": "2026Q2",
      "3": "2025Q4",
      "5": "2025Q2",
      "7": "2024Q4",
      "12": "2023Q3"
    }
  },
  "warnings": [],
  "n_rows": 32,
  "truncated": true,
  "columns": [
    "period",
    "exposure_limit",
    "returns",
    "exposure",
    "ppm"
  ],
  "rows": [
    {
      "period": "2023-10-01T00:00:00.000",
      "exposure_limit": 1,
      "returns": 16.0,
      "exposure": 284384.0,
      "ppm": 56.262
    },
    {
      "period": "2023-10-01T00:00:00.000",
      "exposure_limit": 3,
      "returns": 69.0,
      "exposure": 284384.0,
      "ppm": 242.6297
    }
  ]
}
```

### tev_compare

**Comparaison de deux TEV (A contre la référence B)** : Calcule le TEV d'un périmètre A (ex. un CAI) et celui d'un périmètre de référence B (par défaut tout le reste ; ou la sculpture du CAI sans ce CAI avec b_by='sculpture'). Option drift : signale les années de fabrication où A a nettement plus de retours que B au même âge (facteur ≥ ratio_threshold, significatif, sur plusieurs âges consécutifs).

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / null | None | Colonne qui définit les périmètres A et B, obligatoire (ex. 'reference', 'pcp'), présente dans returns et le dénominateur. |
| `a` | string / number / array / null | None | Valeur(s) de 'by' pour A. Défaut : la valeur qui a le plus de retours. |
| `b` | string / number / array / null | None | Valeur(s) de 'b_by' pour la référence B, sans A. Défaut : tout ce qui n'est pas A (b_by = by), ou la valeur de b_by de A (ex. sa sculpture). |
| `b_by` | string / null | None | Colonne qui définit B, si elle diffère de 'by' (ex. by='reference', a='753125', b_by='sculpture' : le CAI contre sa sculpture, sans lui). Défaut : 'by'. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `exposure` | string | sales |  |
| `extra_age` | integer | 1 |  |
| `ratio_threshold` | number | 1.5 | Facteur minimum ppM A / ppM B pour signaler une année. |
| `alpha` | number | 0.01 |  |
| `persistence` | integer | 3 | Nombre d'âges consécutifs en écart avant de signaler. |
| `drift` | boolean | False | Détecter et afficher les années où A dépasse B (bulles, encadrés, alerte). |
| `common_years` | boolean | False | Aligner A et B : ne tracer que les années de fabrication présentes des deux côtés. Sinon, une année d'un seul côté est tracée en trait fin dans son graphe, sans être comparée. |
| `layouts` | array | ['side_by_side', 'overlay', 'map'] | Graphes proposés : side_by_side, overlay, map. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.tev_compare(by='family', layouts=['overlay'])
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `cohort_year` | nombre |
| `age` | nombre |
| `complete_a` | booléen |
| `cum_returns_a` | nombre |
| `exposure_a` | nombre |
| `cum_ppm_a` | nombre |
| `complete_b` | booléen |
| `cum_returns_b` | nombre |
| `exposure_b` | nombre |
| `cum_ppm_b` | nombre |
| `complete` | booléen |
| `ratio` | nombre |
| `p_value` | nombre |
| `gap` | booléen |
| `signalled` | booléen |

Valeur clé sur les données d'exemple : `1.68` ×

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "tev_compare",
  "label": "TEV family = C comparé à autres valeurs de family (référence) — réf. 2026Q3",
  "value": 1.6796,
  "unit": "×",
  "description": "",
  "params": {
    "labels": [
      "family = C",
      "autres valeurs de family"
    ],
    "ratio_threshold": 1.5,
    "alpha": 0.01,
    "min_returns": 5,
    "persistence": 3,
    "layouts": [
      "overlay"
    ],
    "ref_quarter": "2026Q3",
    "drift": false,
    "common_years": false,
    "by": "family",
    "a": [
      "C"
    ],
    "b": null,
    "b_by": "family",
    "exposure": "sales",
    "extra_age": 1
  },
  "meta": {
    "drift": false,
    "gaps": [
      {
        "cohort_year": 2024,
        "age": 11,
        "ratio": 1.5936245595877878,
        "first_age": 1,
        "cum_ppm_a": 655.6148730916924,
        "cum_ppm_b": 411.39857512065197,
        "p_value": 2.4074823827078915e-15,
        "comment": "2024 : family = C a 1,6 fois plus de retours que autres valeurs de family (référence) au même âge (656 ppM contre 411 ppM à 11 trimestres). Écart visible dès 1 trimestre."
      },
      {
        "cohort_year": 2025,
        "age": 7,
        "ratio": 1.6637835585443461,
        "first_age": 1,
        "cum_ppm_a": 512.7575720383478,
        "cum_ppm_b": 308.1876662412522,
        "p_value": 8.555129027165545e-16,
        "comment": "2025 : family = C a 1,7 fois plus de retours que autres valeurs de family (référence) au même âge (513 ppM contre 308 ppM à 7 trimestres). Écart visible dès 1 trimestre."
      },
      {
        "cohort_year": 2026,
        "age": 3,
        "ratio": 2.16699178163449,
        "first_age": 0,
        "cum_ppm_a": 237.15129046477634,
        "cum_ppm_b": 109.43802024292913,
        "p_value": 6.330876534259229e-15,
        "comment": "2026 : family = C a 2,2 fois plus de retours que autres valeurs de family (référence) au même âge (237 ppM contre 109 ppM à 3 trimestres). Écart visible dès le trimestre de fabrication."
      }
    ],
    "gap_headline": "Toutes années confondues, family = C est à ×1,68 de autres valeurs de family à âge égal (écart significatif).",
    "headline": "Toutes années confondues, family = C est à ×1,68 de autres valeurs de family à âge égal (écart significatif).",
    "labels": [
      "family = C",
      "autres valeurs de family"
    ],
    "layouts": [
      "overlay"
    ],
    "ref_quarter": "2026Q3",
    "global_ratio": 1.6795952952435158,
    "years_only_a": [],
    "years_only_b": [],
    "global_p_value": 1.1299246248593296e-28
  },
  "warnings": [],
  "n_rows": 40,
  "truncated": true,
  "columns": [
    "cohort_year",
    "age",
    "complete_a",
    "cum_returns_a",
    "exposure_a",
    "cum_ppm_a",
    "complete_b",
    "cum_returns_b",
    "exposure_b",
    "cum_ppm_b",
    "complete",
    "ratio",
    "p_value",
    "gap",
    "signalled"
  ],
  "rows": [
    {
      "cohort_year": 2023,
      "age": 0,
      "complete_a": true,
      "cum_returns_a": 0.0,
      "exposure_a": 37857.0,
      "cum_ppm_a": 0.0,
      "complete_b": true,
      "cum_returns_b": 0.0,
      "exposure_b": 243990.0,
      "cum_ppm_b": 0.0,
      "complete": true,
      "ratio": null,
      "p_value": 1.0,
      "gap": false,
      "signalled": false
    },
    {
      "cohort_year": 2023,
      "age": 1,
      "complete_a": true,
      "cum_returns_a": 0.0,
      "exposure_a": 37857.0,
      "cum_ppm_a": 0.0,
      "complete_b": true,
      "cum_returns_b": 16.0,
      "exposure_b": 243990.0,
      "cum_ppm_b": 65.5765,
      "complete": true,
      "ratio": null,
      "p_value": 1.0,
      "gap": false,
      "signalled": false
    }
  ]
}
```

### silence_index

**Indice de silence** : Compare les retours observés aux retours attendus (ventes × taux de référence). Un marché anormalement silencieux = remontées perdues, pas meilleure qualité.

- Tables requises : `returns, sales`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | market | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `reference_level` | string / null | — | Taux de référence calculé par ce niveau (ex. 'family'), sinon global. |
| `alpha` | number | 0.05 | Seuil de significativité (Poisson). |

**Appel**

```python
res = q.silence_index(by='market', reference_level='family')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `market` | texte |
| `observed` | nombre |
| `expected` | nombre |
| `sold` | nombre |
| `ratio` | nombre |
| `p_value_low` | nombre |
| `silent` | booléen |

Valeur clé sur les données d'exemple : `1` groupes silencieux

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "silence_index",
  "label": "Indice de silence",
  "value": 1.0,
  "unit": "groupes silencieux",
  "description": "",
  "params": {
    "by": [
      "market"
    ],
    "reference_level": "family",
    "alpha": 0.05
  },
  "meta": {
    "silent_groups": [
      "LATAM"
    ]
  },
  "warnings": [],
  "n_rows": 5,
  "truncated": true,
  "columns": [
    "market",
    "observed",
    "expected",
    "sold",
    "ratio",
    "p_value_low",
    "silent"
  ],
  "rows": [
    {
      "market": "LATAM",
      "observed": 138,
      "expected": 403.0489,
      "sold": 1261188,
      "ratio": 0.3424,
      "p_value_low": 0.0,
      "silent": true
    },
    {
      "market": "AFRICA",
      "observed": 258,
      "expected": 270.622,
      "sold": 845121,
      "ratio": 0.9534,
      "p_value_low": 0.232,
      "silent": false
    }
  ]
}
```

### risk_priority

**Score de priorité** : Classe les groupes à traiter : gravité × volume récent × tendance. Sert à décider où l'équipe qualité regarde en premier.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | reference | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `period` | string | M | Pas de temps de la tendance. |
| `n_periods` | integer | 6 | Nombre de périodes récentes analysées. |
| `top` | integer / null | 20 |  |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.risk_priority(by=['site', 'machine'], top=10)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `rank` | nombre |
| `site` | texte |
| `machine` | texte |
| `recent_returns` | nombre |
| `last_period_returns` | nombre |
| `trend_rel_per_period` | nombre |
| `gravity` | nombre |
| `score` | nombre |

Valeur clé sur les données d'exemple : `363` score

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "risk_priority",
  "label": "Score de priorité (max)",
  "value": 362.9874,
  "unit": "score",
  "description": "",
  "params": {
    "by": [
      "site",
      "machine"
    ],
    "period": "M",
    "n_periods": 6,
    "weights": {
      "gravity": 1.0,
      "volume": 1.0,
      "trend": 1.0
    },
    "as_of": "2026-11-29"
  },
  "meta": {},
  "warnings": [],
  "n_rows": 10,
  "truncated": true,
  "columns": [
    "rank",
    "site",
    "machine",
    "recent_returns",
    "last_period_returns",
    "trend_rel_per_period",
    "gravity",
    "score"
  ],
  "rows": [
    {
      "rank": 1,
      "site": "FR-CLF",
      "machine": "M3",
      "recent_returns": 143,
      "last_period_returns": 26,
      "trend_rel_per_period": 0.0803,
      "gravity": 2.3497,
      "score": 362.9874
    },
    {
      "rank": 2,
      "site": "FR-CLF",
      "machine": null,
      "recent_returns": 82,
      "last_period_returns": 13,
      "trend_rel_per_period": 0.0,
      "gravity": 1.8171,
      "score": 149.0
    }
  ]
}
```

### concentration

**Concentration des causes (Pareto / Gini)** : Pareto des retours par cause, étape ou machine + indice de Gini (0 = réparti, 1 = concentré) et nombre d'éléments expliquant 80 % des retours.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | root_cause | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `threshold` | number | 80 | Seuil Pareto en %. |

**Appel**

```python
res = q.concentration(by='root_cause')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `root_cause` | texte |
| `returns` | nombre |
| `share_pct` | nombre |
| `cum_share_pct` | nombre |

Valeur clé sur les données d'exemple : `0.2234` Gini

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "concentration",
  "label": "Concentration des causes (Gini)",
  "value": 0.2234,
  "unit": "Gini",
  "description": "",
  "params": {
    "by": [
      "root_cause"
    ],
    "threshold": 80
  },
  "meta": {
    "n_items_for_80pct": 7,
    "n_items": 10,
    "share_items_for_80pct": 70.0
  },
  "warnings": [],
  "n_rows": 10,
  "truncated": true,
  "columns": [
    "root_cause",
    "returns",
    "share_pct",
    "cum_share_pct"
  ],
  "rows": [
    {
      "root_cause": "EPAISSEUR",
      "returns": 532,
      "share_pct": 15.7396,
      "cum_share_pct": 15.7396
    },
    {
      "root_cause": "NON-DETECTE",
      "returns": 502,
      "share_pct": 14.8521,
      "cum_share_pct": 30.5917
    }
  ]
}
```

### funnel

**Funnel plot (taux anormal compte tenu du volume)** : Place chaque groupe (CAI, famille…) selon son volume et son ppM sur 12 mois, avec les limites de contrôle 95 % et 99,8 % autour du ppM moyen. Les limites s'écartent pour les petits volumes : un petit CAI au ppM élevé n'est signalé que si l'écart ne peut pas venir du hasard.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string | reference | Colonne des groupes à comparer. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `months` | integer | 12 | Longueur de la fenêtre, en mois. |
| `exposure` | string | auto |  |
| `min_volume` | number | 0 | Volume minimum pour être placé. |
| `improve` | string / number / array / object / null | None | Simulation : élément(s) de 'by' à améliorer. '753125' ou '753125, 552938' (avec improvement_pct), ou un % par élément : '753125: 30; 552938: 50'. |
| `improvement_pct` | number / null | None | Simulation : % de retours en moins pour les éléments de improve. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |
| `highlight` | string / number / array / null | None | Élément(s) mis en évidence sur le graphe (ex. le CAI analysé). |

**Appel**

```python
res = q.funnel(by='reference')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `reference` | texte |
| `volume` | nombre |
| `returns` | nombre |
| `ppm` | nombre |
| `expected` | nombre |
| `sigma` | nombre |
| `p_value` | nombre |
| `lower_95` | nombre |
| `upper_95` | nombre |
| `lower_998` | nombre |
| `upper_998` | nombre |
| `status` | texte |

Valeur clé sur les données d'exemple : `9` groupes

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "funnel",
  "label": "Funnel plot par reference — 10/2025 → 09/2026",
  "value": 9.0,
  "unit": "groupes",
  "description": "",
  "params": {
    "by": "reference",
    "ref_quarter": "2026Q3",
    "months": 12,
    "exposure": "production"
  },
  "meta": {
    "mean_ppm": 462.02666315959044,
    "outliers": [
      "D007",
      "D001",
      "C015",
      "B026",
      "D004",
      "D002",
      "C019",
      "B011",
      "D009"
    ],
    "headline": "9 reference sur 98 au-dessus de la limite 99,8 % (ppM moyen 462) : D007 (1 796 ppM, 8,0σ), D001 (1 411 ppM, 6,8σ), C015 (1 722 ppM, 6,6σ)…."
  },
  "warnings": [],
  "n_rows": 98,
  "truncated": true,
  "columns": [
    "reference",
    "volume",
    "returns",
    "ppm",
    "expected",
    "sigma",
    "p_value",
    "lower_95",
    "upper_95",
    "lower_998",
    "upper_998",
    "status"
  ],
  "rows": [
    {
      "reference": "D007",
      "volume": 35643.0,
      "returns": 64,
      "ppm": 1795.584,
      "expected": 16.468,
      "sigma": 8.0,
      "p_value": 0.0,
      "lower_95": 252.504,
      "upper_95": 701.4,
      "lower_998": 168.336,
      "upper_998": 841.68,
      "status": "au-dessus 99,8 %"
    },
    {
      "reference": "D001",
      "volume": 37555.0,
      "returns": 53,
      "ppm": 1411.2635,
      "expected": 17.3514,
      "sigma": 6.8112,
      "p_value": 0.0,
      "lower_95": 266.2761,
      "upper_95": 692.3179,
      "lower_998": 159.7657,
      "upper_998": 852.0836,
      "status": "au-dessus 99,8 %"
    }
  ]
}
```

### mix_rate

**Effet mix / effet taux (pourquoi le ppM a bougé)** : Décompose l'évolution du ppM global entre deux fenêtres de 12 mois en effet mix (la répartition des ventes a changé vers des segments plus ou moins retournés), effets taux par segment (le ppM d'un segment a changé) et interaction. Avec une colonne propre aux retours (ex. root_cause), donne la contribution de chaque valeur à l'évolution du ppM.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / null | None | Colonne des segments, obligatoire. Présente aussi dans le dénominateur (ex. 'reference', 'pcp') : effet mix + effet taux. Seulement dans les retours (ex. 'root_cause') : contribution de chaque valeur à l'évolution du ppM. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `months` | integer | 12 | Longueur de la fenêtre, en mois. |
| `exposure` | string | auto |  |
| `rate` | string | ppm | 'ppm' : retours ÷ volume des mêmes mois. 'iqle' : retours ÷ moyenne des volumes des 3 dernières fenêtres (définition de l'IQLE / IQLP), comme la KPI iqle. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.mix_rate(by='family')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `family` | texte |
| `exposure_0` | nombre |
| `returns_0` | nombre |
| `exposure_1` | nombre |
| `returns_1` | nombre |
| `ppm_0` | nombre |
| `ppm_1` | nombre |
| `weight_0` | nombre |
| `weight_1` | nombre |
| `mix_effect` | nombre |
| `rate_effect` | nombre |
| `interaction` | nombre |
| `sigma` | nombre |

Valeur clé sur les données d'exemple : `146.8` ppM

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "mix_rate",
  "label": "Effet mix / effet taux (ppM) par family — 10/2025 → 09/2026 contre 10/2024 → 09/2025",
  "value": 146.8056,
  "unit": "ppM",
  "description": "",
  "params": {
    "by": "family",
    "ref_quarter": "2026Q3",
    "months": 12,
    "exposure": "sales",
    "rate": 147.7644756164061
  },
  "meta": {
    "mode": "mix_rate",
    "rate_label": "ppM",
    "ppm_0": 317.84504365549344,
    "ppm_1": 464.65067395872614,
    "mix_effect": 4.410037010085787,
    "rate_effect": 147.7644756164061,
    "interaction": -5.368882323259149,
    "period_0": "10/2024 → 09/2025",
    "period_1": "10/2025 → 09/2026",
    "headline": "ppM global 317,8 → 464,7 (+146,8) : effet taux +147,8 (surtout D +59,3, 7,4σ), effet mix +4,4, interaction -5,4."
  },
  "warnings": [],
  "n_rows": 4,
  "truncated": true,
  "columns": [
    "family",
    "exposure_0",
    "returns_0",
    "exposure_1",
    "returns_1",
    "ppm_0",
    "ppm_1",
    "weight_0",
    "weight_1",
    "mix_effect",
    "rate_effect",
    "interaction",
    "sigma"
  ],
  "rows": [
    {
      "family": "D",
      "exposure_0": 452478.0,
      "returns_0": 265,
      "exposure_1": 342898.0,
      "returns_1": 364,
      "ppm_0": 585.6638,
      "ppm_1": 1061.5402,
      "weight_0": 0.1246,
      "weight_1": 0.0984,
      "mix_effect": -15.3528,
      "rate_effect": 59.3064,
      "interaction": -12.4748,
      "sigma": 7.3874
    },
    {
      "family": "A",
      "exposure_0": 1479269.0,
      "returns_0": 235,
      "exposure_1": 1315437.0,
      "returns_1": 337,
      "ppm_0": 158.8622,
      "ppm_1": 256.1886,
      "weight_0": 0.4074,
      "weight_1": 0.3775,
      "mix_effect": -4.7508,
      "rate_effect": 39.654,
      "interaction": -2.9105,
      "sigma": 5.6349
    }
  ]
}
```

### production_changepoint

**Rupture de production (à partir de quand le taux a changé)** : Calcule, pour chaque mois de fabrication, le ppM des retours survenus dans les N premiers mois d'âge (même âge pour tous les mois, donc comparables), puis cherche le mois où le niveau change le plus nettement (rupture unique, test du rapport de vraisemblance).

- Tables requises : `returns` ; optionnelles : `production, sales`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `exposure` | string | production |  |
| `age_quarters` | integer | 2 | Âge (trimestres depuis la fabrication) auquel on compare les mois de fabrication. |
| `min_segment` | integer | 3 | Nombre minimum de mois de chaque côté. |
| `alpha` | number | 0.01 |  |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.production_changepoint(age_quarters=2)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `month` | date |
| `exposure` | nombre |
| `returns` | nombre |
| `ppm` | nombre |
| `segment` | texte |
| `fitted_ppm` | nombre |

Valeur clé sur les données d'exemple : `None` ×

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "production_changepoint",
  "label": "Rupture de production — ppM à 2 trimestres d'âge par mois de fabrication",
  "value": null,
  "unit": "×",
  "description": "",
  "params": {
    "ref_quarter": "2026Q3",
    "exposure": "production",
    "age_quarters": 2,
    "min_segment": 3,
    "alpha": 0.01
  },
  "meta": {
    "detected": false,
    "change_month": null,
    "ppm_before": 130.25955182975977,
    "ppm_after": 103.14809293630033,
    "ratio": 0.791865866935484,
    "p_value": 0.8042160459600871,
    "sigma": -0.8567774180090267,
    "direction": null,
    "headline": "Pas de rupture nette du taux de retour à 2 trimestres d'âge selon le mois de fabrication."
  },
  "warnings": [],
  "n_rows": 30,
  "truncated": true,
  "columns": [
    "month",
    "exposure",
    "returns",
    "ppm",
    "segment",
    "fitted_ppm"
  ],
  "rows": [
    {
      "month": "2023-11-01T00:00:00.000",
      "exposure": 9439,
      "returns": 2.0,
      "ppm": 211.8869,
      "segment": "",
      "fitted_ppm": 105.6549
    },
    {
      "month": "2023-12-01T00:00:00.000",
      "exposure": 274945,
      "returns": 36.0,
      "ppm": 130.9353,
      "segment": "",
      "fitted_ppm": 105.6549
    }
  ]
}
```

### cusum

**Détection précoce CUSUM** : Cumule mois après mois les retours en excès par rapport au taux de référence. Une dérive lente, invisible mois par mois, fait monter la statistique jusqu'au seuil : l'alerte tombe bien avant qu'un mois isolé ne dépasse un seuil fixe.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / null | None | Un CUSUM par groupe (optionnel). |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `exposure` | string | sales |  |
| `reference_ppm` | number / null | None | Taux de référence (ex. ppM de la famille). Défaut : les premiers mois. |
| `baseline_months` | integer | 12 | Mois servant de référence quand reference_ppm n'est pas donné. |
| `shift` | number | 1.5 | Hausse que l'on veut détecter (×1,5 = +50 %). |
| `threshold` | number / string | auto | Seuil d'alerte de la statistique CUSUM ; 'auto' : calibré par simulation pour un risque de fausse alerte de false_alarm sur toute la série. |
| `false_alarm` | number | 0.05 | Risque de fausse alerte sur toute la série (seuil 'auto'). |
| `seasonal` | boolean | True | Tenir compte de la saison (dès 24 mois d'historique) : le pic d'hiver habituel ne déclenche pas d'alerte. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.cusum()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `month` | date |
| `exposure` | nombre |
| `returns` | nombre |
| `ppm` | nombre |
| `reference_ppm` | nombre |
| `seasonal_index` | nombre |
| `expected` | nombre |
| `monitored` | booléen |
| `cusum` | nombre |
| `threshold` | nombre |
| `alarm` | booléen |

Valeur clé sur les données d'exemple : `1` groupes en alerte

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "cusum",
  "label": "CUSUM (détection d'une hausse ×1,5)",
  "value": 1.0,
  "unit": "groupes en alerte",
  "description": "",
  "params": {
    "by": null,
    "ref_quarter": "2026Q3",
    "exposure": "sales",
    "reference_ppm": null,
    "shift": 1.5,
    "threshold": "auto"
  },
  "meta": {
    "alarms": [
      {
        "group": [],
        "first_alarm": "2025-04",
        "in_alarm": true,
        "cusum_last": 1501.6697975509046,
        "reference_ppm": 140.6261478650704,
        "threshold": 114.00134497249182
      }
    ],
    "threshold": "auto",
    "headline": "Alerte CUSUM depuis 04/2025 : le taux dépasse durablement la référence (141 ppM)."
  },
  "warnings": [],
  "n_rows": 33,
  "truncated": true,
  "columns": [
    "month",
    "exposure",
    "returns",
    "ppm",
    "reference_ppm",
    "seasonal_index",
    "expected",
    "monitored",
    "cusum",
    "threshold",
    "alarm"
  ],
  "rows": [
    {
      "month": "2024-01-01T00:00:00.000",
      "exposure": 206655,
      "returns": 5.0,
      "ppm": 24.1949,
      "reference_ppm": 140.6261,
      "seasonal_index": 0.9955,
      "expected": 28.9309,
      "monitored": false,
      "cusum": 0.0,
      "threshold": 114.0013,
      "alarm": false
    },
    {
      "month": "2024-02-01T00:00:00.000",
      "exposure": 292163,
      "returns": 8.0,
      "ppm": 27.382,
      "reference_ppm": 140.6261,
      "seasonal_index": 0.8368,
      "expected": 34.3793,
      "monitored": false,
      "cusum": 0.0,
      "threshold": 114.0013,
      "alarm": false
    }
  ]
}
```

### anomaly_matrix

**Matrice d'anomalies (problème local CAI × zone)** : Croise deux dimensions (par défaut CAI × marché) et compare les retours de chaque case à ce qu'on attendrait avec le niveau propre du CAI ET celui de la zone. Une zone qui retourne plus pour tous les CAI ne crée pas d'alerte ; un CAI qui ne dérive que dans une zone, si.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `rows` | string | reference |  |
| `cols` | string | market |  |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `months` | integer | 12 | Longueur de la fenêtre, en mois. |
| `exposure` | string | auto | Table de volumes par case ; 'none' ou colonnes absentes : retours seuls. |
| `top_rows` | integer | 25 | Lignes affichées (les plus retournées). |
| `min_ratio` | number | 1.5 |  |
| `alpha` | number | 0.01 |  |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.anomaly_matrix(rows='reference', cols='market', top_rows=15)
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `reference` | texte |
| `market` | texte |
| `returns` | nombre |
| `expected` | nombre |
| `ratio` | nombre |
| `sigma` | nombre |
| `p_value` | nombre |
| `flagged` | booléen |

Valeur clé sur les données d'exemple : `0` cases

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "anomaly_matrix",
  "label": "Matrice d'anomalies reference × market — 10/2025 → 09/2026",
  "value": 0.0,
  "unit": "cases",
  "description": "",
  "params": {
    "rows": "reference",
    "cols": "market",
    "ref_quarter": "2026Q3",
    "months": 12,
    "min_ratio": 1.5,
    "alpha": 0.01
  },
  "meta": {
    "flagged": [],
    "model": "retours seuls",
    "headline": "Aucune anomalie locale reference × market : les écarts s'expliquent par le niveau de chaque reference et de chaque market."
  },
  "warnings": [
    "Pas de volume par reference × market : comparaison de la répartition des retours seuls."
  ],
  "n_rows": 75,
  "truncated": true,
  "columns": [
    "reference",
    "market",
    "returns",
    "expected",
    "ratio",
    "sigma",
    "p_value",
    "flagged"
  ],
  "rows": [
    {
      "reference": "D007",
      "market": "AFRICA",
      "returns": 0.0,
      "expected": 4.8623,
      "ratio": 0.0,
      "sigma": -8.0,
      "p_value": 1.0,
      "flagged": false
    },
    {
      "reference": "D007",
      "market": "CHINA",
      "returns": 11.0,
      "expected": 13.8752,
      "ratio": 0.7928,
      "sigma": -0.8999,
      "p_value": 0.8159,
      "flagged": false
    }
  ]
}
```

### chain_ladder

**Projection chain-ladder (retours encore à venir)** : Projette le ppM final de chaque trimestre de fabrication à partir du profil de développement des trimestres anciens (sans hypothèse de loi), avec un intervalle 90 % par bootstrap. Révèle les cohortes récentes dont le ppM observé paraît faible mais qui finiront haut.

- Tables requises : `returns` ; optionnelles : `production, sales`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `exposure` | string | production |  |
| `horizon` | integer | 12 | Âge final projeté, en trimestres. |
| `min_age` | integer | 2 | Trimestres de recul minimum pour projeter une cohorte. |
| `n_boot` | integer | 200 | Tirages bootstrap pour l'intervalle. |
| `seed` | integer | 0 |  |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.chain_ladder()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `cohort` | texte |
| `exposure` | nombre |
| `age_observed` | nombre |
| `observed_returns` | nombre |
| `observed_ppm` | nombre |
| `projected_ppm` | nombre |
| `lower_ppm` | nombre |
| `upper_ppm` | nombre |
| `maturity_pct` | nombre |
| `status` | texte |
| `sigma` | nombre |
| `above_reference` | booléen |
| `finished_above` | booléen |

Valeur clé sur les données d'exemple : `1` cohortes

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "chain_ladder",
  "label": "Projection chain-ladder à 12 trimestres — réf. 2026Q3",
  "value": 1.0,
  "unit": "cohortes",
  "description": "",
  "params": {
    "ref_quarter": "2026Q3",
    "exposure": "production",
    "horizon": 12,
    "min_age": 2,
    "n_boot": 200
  },
  "meta": {
    "reference_ppm": 478.7644483570485,
    "factors": [
      4.79054054054054,
      2.0365659777424483,
      1.5009140767824498,
      1.2860096485182633,
      1.1954236239950526,
      1.1162060301507537,
      1.0735502121640736,
      1.0500834724540902,
      1.0260475651189127,
      1.024229074889868,
      1.0073529411764706
    ],
    "above": [
      "2026Q1"
    ],
    "finished_above": [],
    "headline": "1 cohorte(s) finiraient nettement au-dessus du niveau habituel (479 ppM à 12 trimestres) : 2026Q1 (648 ppM)."
  },
  "warnings": [],
  "n_rows": 12,
  "truncated": true,
  "columns": [
    "cohort",
    "exposure",
    "age_observed",
    "observed_returns",
    "observed_ppm",
    "projected_ppm",
    "lower_ppm",
    "upper_ppm",
    "maturity_pct",
    "status",
    "sigma",
    "above_reference",
    "finished_above"
  ],
  "rows": [
    {
      "cohort": "2023Q4",
      "exposure": 284384.0,
      "age_observed": 12,
      "observed_returns": 137.0,
      "observed_ppm": 481.743,
      "projected_ppm": 481.743,
      "lower_ppm": 411.2397,
      "upper_ppm": 545.2135,
      "maturity_pct": 100.0,
      "status": "mûre",
      "sigma": 0.0736,
      "above_reference": false,
      "finished_above": false
    },
    {
      "cohort": "2024Q1",
      "exposure": 700684.0,
      "age_observed": 11,
      "observed_returns": 329.0,
      "observed_ppm": 469.5412,
      "projected_ppm": 472.9937,
      "lower_ppm": 428.0817,
      "upper_ppm": 518.2079,
      "maturity_pct": 99.2701,
      "status": "projetée",
      "sigma": -0.2091,
      "above_reference": false,
      "finished_above": false
    }
  ]
}
```

### defect_emergence

**Émergence de codes défaut** : Compare la part de chaque code défaut (CT, cause racine…) dans les retours des 12 derniers mois à sa part sur les 12 mois précédents. Repère un nouveau mode de défaillance qui prend de la place, même si le ppM global ne bouge pas.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `code` | string | root_cause | Colonne du code défaut. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `months` | integer | 12 | Longueur de la fenêtre, en mois. |
| `min_ratio` | number | 1.5 |  |
| `alpha` | number | 0.01 |  |
| `min_returns` | integer | 10 |  |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.defect_emergence(code='root_cause')
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `code` | texte |
| `returns_previous` | nombre |
| `returns_recent` | nombre |
| `share_previous` | nombre |
| `share_recent` | nombre |
| `ratio` | nombre |
| `sigma` | nombre |
| `p_value` | nombre |
| `emerging` | booléen |
| `new` | booléen |

Valeur clé sur les données d'exemple : `2` codes

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "defect_emergence",
  "label": "Émergence de codes défaut (root_cause) — 10/2025 → 09/2026",
  "value": 2.0,
  "unit": "codes",
  "description": "",
  "params": {
    "code": "root_cause",
    "ref_quarter": "2026Q3",
    "months": 12,
    "min_ratio": 1.5,
    "alpha": 0.01
  },
  "meta": {
    "emerging": [
      "CONTAMINATION",
      "SOUS-CUISSON"
    ],
    "period_previous": "10/2024 → 09/2025",
    "period_recent": "10/2025 → 09/2026",
    "headline": "2 code(s) défaut en émergence : CONTAMINATION (12,5 % contre 7,1 %, 4,4σ), SOUS-CUISSON (11,6 % contre 7,5 %, 3,3σ)."
  },
  "warnings": [],
  "n_rows": 10,
  "truncated": true,
  "columns": [
    "code",
    "returns_previous",
    "returns_recent",
    "share_previous",
    "share_recent",
    "ratio",
    "sigma",
    "p_value",
    "emerging",
    "new"
  ],
  "rows": [
    {
      "code": "CONTAMINATION",
      "returns_previous": 82,
      "returns_recent": 203,
      "share_previous": 0.0711,
      "share_recent": 0.1254,
      "ratio": 1.7646,
      "sigma": 4.4265,
      "p_value": 0.0,
      "emerging": true,
      "new": false
    },
    {
      "code": "SOUS-CUISSON",
      "returns_previous": 87,
      "returns_recent": 188,
      "share_previous": 0.0754,
      "share_recent": 0.1161,
      "ratio": 1.5403,
      "sigma": 3.3417,
      "p_value": 0.0004,
      "emerging": true,
      "new": false
    }
  ]
}
```

### seasonality

**Saisonnalité des retours** : Estime le profil saisonnier mensuel des retours (ou du ppM) sur l'historique, puis compare chaque mois à ce qu'on attendait compte tenu de la saison et du niveau récent. Le pic hivernal habituel ne déclenche plus d'alerte ; un écart hors saison, si.

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `exposure` | string | none | 'none' : nombre de retours ; sinon ppM. |
| `sigma_alert` | number | 3.0 | Écart (en sigma) pour signaler un mois. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.seasonality()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `month` | date |
| `year` | nombre |
| `month_num` | nombre |
| `returns` | nombre |
| `value` | nombre |
| `seasonal_index` | nombre |
| `expected` | nombre |
| `ratio` | nombre |
| `sigma` | nombre |
| `anomaly` | booléen |

Valeur clé sur les données d'exemple : `1` mois

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "seasonality",
  "label": "Saisonnalité des retours",
  "value": 1.0,
  "unit": "mois",
  "description": "",
  "params": {
    "ref_quarter": "2026Q3",
    "exposure": "none",
    "sigma_alert": 3.0
  },
  "meta": {
    "seasonal_index": [
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0,
      1.0
    ],
    "peak_month": 1,
    "trough_month": 1,
    "amplitude": 1.0,
    "anomalies": [
      {
        "month": "2025-01",
        "ratio": 2.6431718061674006,
        "sigma": 8.0
      },
      {
        "month": "2025-03",
        "ratio": 2.016474464579901,
        "sigma": 6.308991648461135
      },
      {
        "month": "2025-04",
        "ratio": 1.7784172661870505,
        "sigma": 5.297953673120784
      },
      {
        "month": "2025-05",
        "ratio": 2.0362694300518136,
        "sigma": 7.248112858577125
      },
      {
        "month": "2025-06",
        "ratio": 1.6705336426914155,
        "sigma": 5.147292805091556
      },
      {
        "month": "2025-08",
        "ratio": 1.3823237338629593,
        "sigma": 3.276891633982214
      },
      {
        "month": "2025-09",
        "ratio": 1.3444444444444446,
        "sigma": 3.071786875530316
      },
      {
        "month": "2026-09",
        "ratio": 1.3078393881453154,
        "sigma": 3.333242867574254
      }
    ],
    "headline": "Saisonnalité faible : pic en janvier (×1,00), creux en janvier (×1,00). 1 mois hors norme pour la saison sur les 12 derniers : 09/2026 (×1,3, 3,3σ)."
  },
  "warnings": [],
  "n_rows": 33,
  "truncated": true,
  "columns": [
    "month",
    "year",
    "month_num",
    "returns",
    "value",
    "seasonal_index",
    "expected",
    "ratio",
    "sigma",
    "anomaly"
  ],
  "rows": [
    {
      "month": "2024-01-01T00:00:00.000",
      "year": 2024,
      "month_num": 1,
      "returns": 5,
      "value": 5,
      "seasonal_index": 1.0,
      "expected": null,
      "ratio": null,
      "sigma": null,
      "anomaly": false
    },
    {
      "month": "2024-02-01T00:00:00.000",
      "year": 2024,
      "month_num": 2,
      "returns": 8,
      "value": 8,
      "seasonal_index": 1.0,
      "expected": null,
      "ratio": null,
      "sigma": null,
      "anomaly": false
    }
  ]
}
```

### criteria_screening

**Dive-in : classement des critères** : Teste chaque critère des retours (pays, véhicule, kilométrage…) : sa répartition diffère-t-elle entre les retours du périmètre étudié et ceux de la référence ? Classe les critères par force d'écart et donne pour chacun la modalité qui ressort.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string | reference | Colonne qui définit la cible (ex. CAI). |
| `target` | string / number / array / null | None | Valeur(s) de 'by' étudiée(s). Défaut : la plus retournée. |
| `within` | string / null | None | Colonne de regroupement (ex. 'pcp') : témoin = autres valeurs de 'by' du même groupe. null (défaut) : tous les autres retours. |
| `criteria` | array / null | None | Critères à étudier. Défaut : toutes les colonnes utiles de la table des retours. |
| `max_levels` | integer | 30 | Modalités gardées par critère. |
| `bins` | integer | 5 | Classes pour les critères numériques. |
| `alpha` | number | 0.01 | Seuil, corrigé par le nombre de critères testés. |

**Appel**

```python
res = q.criteria_screening()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `criterion` | texte |
| `cramer_v` | nombre |
| `p_value` | nombre |
| `significant` | booléen |
| `top_modality` | texte |
| `share_target` | nombre |
| `share_reference` | nombre |
| `lift` | nombre |
| `sigma` | nombre |
| `n_levels` | nombre |

Valeur clé sur les données d'exemple : `2` critères

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "criteria_screening",
  "label": "Dive-in — critères qui distinguent reference D004",
  "value": 2.0,
  "unit": "critères",
  "description": "",
  "params": {
    "by": "reference",
    "target": [
      "D004"
    ],
    "within": null,
    "alpha": 0.01,
    "bins": 5,
    "max_levels": 30
  },
  "meta": {
    "target": [
      "D004"
    ],
    "target_label": "reference D004",
    "reference_label": "autres reference",
    "within_values": null,
    "n_target": 116.0,
    "n_reference": 3264.0,
    "significant": [
      "family",
      "site"
    ],
    "headline": "2 critère(s) sur 9 distinguent les retours de reference D004 de ceux des autres reference : family (D : 100 % contre 21 %); site (US-GVL : 32 % contre 15 %)."
  },
  "warnings": [],
  "n_rows": 9,
  "truncated": true,
  "columns": [
    "criterion",
    "cramer_v",
    "p_value",
    "significant",
    "top_modality",
    "share_target",
    "share_reference",
    "lift",
    "sigma",
    "n_levels"
  ],
  "rows": [
    {
      "criterion": "family",
      "cramer_v": 0.3425,
      "p_value": 0.0,
      "significant": true,
      "top_modality": "D",
      "share_target": 1.0,
      "share_reference": 0.2053,
      "lift": 4.8716,
      "sigma": 8.0,
      "n_levels": 4
    },
    {
      "criterion": "site",
      "cramer_v": 0.1052,
      "p_value": 0.0,
      "significant": true,
      "top_modality": "US-GVL",
      "share_target": 0.319,
      "share_reference": 0.1501,
      "lift": 2.1247,
      "sigma": 3.9188,
      "n_levels": 5
    }
  ]
}
```

### influential_strata

**Dive-in : strates influentes** : Cherche les combinaisons d'un ou deux critères (ex. modèle véhicule × code défaut) qui concentrent les retours du périmètre étudié alors qu'elles sont rares dans la référence.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string | reference | Colonne qui définit la cible (ex. CAI). |
| `target` | string / number / array / null | None | Valeur(s) de 'by' étudiée(s). Défaut : la plus retournée. |
| `within` | string / null | None | Colonne de regroupement (ex. 'pcp') : témoin = autres valeurs de 'by' du même groupe. null (défaut) : tous les autres retours. |
| `criteria` | array / null | None | Critères à étudier. Défaut : toutes les colonnes utiles de la table des retours. |
| `max_levels` | integer | 30 | Modalités gardées par critère. |
| `bins` | integer | 5 | Classes pour les critères numériques. |
| `max_criteria` | integer | 6 | Critères combinés (les plus forts). |
| `redundancy` | number | 0.6 | Au-delà de ce V de Cramér, deux critères sont redondants. |
| `min_share` | number | 0.1 | Part minimum des retours de la cible dans la strate. |
| `min_lift` | number | 1.5 | Sur-représentation minimum. |
| `top` | integer | 10 |  |

**Appel**

```python
res = q.influential_strata()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `strata` | texte |
| `criterion_1` | texte |
| `value_1` | texte |
| `criterion_2` | texte |
| `value_2` | texte |
| `n_target` | nombre |
| `share_target` | nombre |
| `share_reference` | nombre |
| `lift` | nombre |
| `sigma` | nombre |
| `score` | nombre |

Valeur clé sur les données d'exemple : `6` strates

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "influential_strata",
  "label": "Dive-in — strates influentes de reference D004",
  "value": 6.0,
  "unit": "strates",
  "description": "",
  "params": {
    "by": "reference",
    "target": [
      "D004"
    ],
    "within": null,
    "max_criteria": 6,
    "redundancy": 0.6,
    "min_share": 0.1,
    "min_lift": 1.5
  },
  "meta": {
    "target": [
      "D004"
    ],
    "target_label": "reference D004",
    "reference_label": "autres reference",
    "within_values": null,
    "criteria": [
      "family",
      "site"
    ],
    "represented": {},
    "headline": "« family = D » concentre 100 % des retours de reference D004 contre 20,5 % pour les autres reference (×4,9)."
  },
  "warnings": [],
  "n_rows": 6,
  "truncated": true,
  "columns": [
    "strata",
    "criterion_1",
    "value_1",
    "criterion_2",
    "value_2",
    "n_target",
    "share_target",
    "share_reference",
    "lift",
    "sigma",
    "score"
  ],
  "rows": [
    {
      "strata": "family = D",
      "criterion_1": "family",
      "value_1": "D",
      "criterion_2": null,
      "value_2": null,
      "n_target": 116.0,
      "share_target": 1.0,
      "share_reference": 0.2053,
      "lift": 4.8716,
      "sigma": 8.0,
      "score": 1.5834
    },
    {
      "strata": "family = D × site = US-GVL",
      "criterion_1": "family",
      "value_1": "D",
      "criterion_2": "site",
      "value_2": "US-GVL",
      "n_target": 37.0,
      "share_target": 0.319,
      "share_reference": 0.0273,
      "lift": 11.6978,
      "sigma": 8.0,
      "score": 0.7845
    }
  ]
}
```

### criteria_correlation

**Dive-in : corrélations entre critères** : Mesure le lien entre chaque paire de critères des retours (V de Cramér) et regroupe ceux qui disent la même chose (pays / climat / réseau, constructeur / modèle…), pour ne pas conclure trois fois au même effet.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `criteria` | array / null | None | Critères à étudier. Défaut : toutes les colonnes utiles de la table des retours. |
| `by` | string / null | None | Avec 'target' : limite aux critères qui distinguent la cible. |
| `target` | string / number / array / null | None | Valeur(s) de 'by' étudiée(s). Défaut : la plus retournée. |
| `within` | string / null | None | Colonne de regroupement (ex. 'pcp') : témoin = autres valeurs de 'by' du même groupe. null (défaut) : tous les autres retours. |
| `max_criteria` | integer | 20 |  |
| `threshold` | number | 0.6 | V au-delà duquel deux critères sont liés. |
| `max_levels` | integer | 30 | Modalités gardées par critère. |
| `bins` | integer | 5 | Classes pour les critères numériques. |

**Appel**

```python
res = q.criteria_correlation()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `criterion_a` | texte |
| `criterion_b` | texte |
| `cramer_v` | nombre |
| `linked` | booléen |

Valeur clé sur les données d'exemple : `2` groupes

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "criteria_correlation",
  "label": "Dive-in — corrélations entre critères",
  "value": 2.0,
  "unit": "groupes",
  "description": "",
  "params": {
    "criteria": [
      "site",
      "reference",
      "family",
      "market",
      "step",
      "machine",
      "root_cause",
      "no_fault_found",
      "severity",
      "cost"
    ],
    "threshold": 0.6
  },
  "meta": {
    "criteria": [
      "step",
      "root_cause",
      "no_fault_found",
      "reference",
      "family",
      "site",
      "market",
      "machine",
      "severity",
      "cost"
    ],
    "groups": [
      [
        "reference",
        "family"
      ],
      [
        "step",
        "root_cause",
        "no_fault_found"
      ]
    ],
    "headline": "2 groupe(s) de critères liés (V > 0,6) : reference / family ; step / root_cause / no_fault_found. Un seul critère par groupe suffit pour conclure."
  },
  "warnings": [],
  "n_rows": 45,
  "truncated": true,
  "columns": [
    "criterion_a",
    "criterion_b",
    "cramer_v",
    "linked"
  ],
  "rows": [
    {
      "criterion_a": "root_cause",
      "criterion_b": "no_fault_found",
      "cramer_v": 1.0,
      "linked": true
    },
    {
      "criterion_a": "step",
      "criterion_b": "root_cause",
      "cramer_v": 0.8741,
      "linked": true
    }
  ]
}
```

### returns_flow

**Dive-in : parcours des retours (Sankey)** : Suit les retours du périmètre étudié d'un critère à l'autre (ex. pays → constructeur → kilométrage → défaut) et met en évidence le chemin sur-représenté par rapport à la référence.

- Tables requises : `returns`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string | reference | Colonne qui définit la cible (ex. CAI). |
| `target` | string / number / array / null | None | Valeur(s) de 'by' étudiée(s). Défaut : la plus retournée. |
| `within` | string / null | None | Colonne de regroupement (ex. 'pcp') : témoin = autres valeurs de 'by' du même groupe. null (défaut) : tous les autres retours. |
| `criteria` | array / null | None | Critères à étudier. Défaut : toutes les colonnes utiles de la table des retours. |
| `max_levels` | integer | 30 | Modalités gardées par critère. |
| `bins` | integer | 5 | Classes pour les critères numériques. |
| `steps` | array / null | None | Critères du parcours, dans l'ordre. Défaut : les 4 plus discriminants. |
| `top` | integer | 5 | Modalités gardées par étape (le reste : autres). |
| `min_lift` | number | 1.5 | Sur-représentation à partir de laquelle une modalité est mise en évidence. |

**Appel**

```python
res = q.returns_flow()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `step_from` | texte |
| `value_from` | texte |
| `step_to` | texte |
| `value_to` | texte |
| `returns` | nombre |
| `highlighted` | booléen |

Valeur clé sur les données d'exemple : `12.07` %

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "returns_flow",
  "label": "Dive-in — parcours des retours de reference D004",
  "value": 12.069,
  "unit": "%",
  "description": "",
  "params": {
    "by": "reference",
    "target": [
      "D004"
    ],
    "within": null,
    "steps": [
      "family",
      "site",
      "machine",
      "severity"
    ],
    "top": 5,
    "min_lift": 1.5
  },
  "meta": {
    "target": [
      "D004"
    ],
    "target_label": "reference D004",
    "reference_label": "autres reference",
    "within_values": null,
    "steps": [
      "family",
      "site",
      "machine",
      "severity"
    ],
    "lifts": {
      "family": {
        "D": 4.871641791044777,
        "autres": 0.0
      },
      "site": {
        "BR-RES": 0.49020785774360204,
        "CN-SHY": 1.0822281167108754,
        "ES-VIT": 1.2547996272134203,
        "FR-CLF": 0.44080309714594396,
        "US-GVL": 2.1247009148486984
      },
      "machine": {
        "(non renseigné)": 1.1679895901106052,
        "M1": 0.4299514079971899,
        "M2": 1.0187871581450654,
        "M3": 1.3380809595202399,
        "M4": 0.8980190755685987
      },
      "severity": {
        "1": 1.1156007899134133,
        "2": 0.7852445870088213,
        "3": 1.1127995324371713,
        "autres": 0.0
      }
    },
    "main_path": [
      "D",
      "CN-SHY",
      "M3",
      "1"
    ],
    "headline": "Chemin principal des retours de reference D004 : D → CN-SHY → M3 → 1 (12 % des retours)."
  },
  "warnings": [],
  "n_rows": 38,
  "truncated": true,
  "columns": [
    "step_from",
    "value_from",
    "step_to",
    "value_to",
    "returns",
    "highlighted"
  ],
  "rows": [
    {
      "step_from": "family",
      "value_from": "D",
      "step_to": "site",
      "value_to": "US-GVL",
      "returns": 37.0,
      "highlighted": true
    },
    {
      "step_from": "family",
      "value_from": "D",
      "step_to": "site",
      "value_to": "ES-VIT",
      "returns": 33.0,
      "highlighted": false
    }
  ]
}
```

### tev_bayes

**Projection TEV bayésienne (retours encore à venir)** : Projette le ppM cumulé de chaque cohorte de fabrication à un âge donné (ou à maturité) avec le modèle TEV bayésien : proportion de pneus qui reviendront × délai de retour Weibull, censure des pneus pas encore revenus, intervalle de confiance. La forme de la courbe des délais vient du niveau le plus fin qui a assez de recul, de retours et de précision (CAI → sculpture → cluster → ensemble, réglable) ; le niveau de retours reste propre à chaque CAI. Méthode rapide par défaut (Bayes empirique, sans MCMC) ; méthode MCMC (TEVModel de bibeye) au choix, avec repli automatique.

- Tables requises : `returns` ; optionnelles : `production, sales`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `exposure` | string | production | Volumes des cohortes : production (défaut, cohorte = mois de fabrication) ou ventes (cohorte = mois de vente, comme la TEV). Avec un filtre de pays ou de zone, seules les ventes sont filtrées : la production reste celle de toutes les zones et le ppM est alors sous-estimé. |
| `by` | string / array / null | None | Groupe projeté (niveau le plus fin), ex. CAI. Défaut : tout le périmètre d'un bloc. |
| `target` | string / number / array / null | None | Groupe(s) de by à projeter, ex. un CAI. Les autres groupes chargés ne sont pas projetés (calcul plus court) mais servent aux niveaux du dessus (sculpture, cluster) : charger le périmètre de la sculpture ou du cluster, pas seulement le CAI. Plusieurs colonnes dans by : « valeur1 / valeur2 ». |
| `interval` | string | prediction | Méthode rapide : « prediction » (défaut) = incertitude sur le taux de retours et la loi de délai, plus l'aléa des retours à venir (Poisson) — l'intervalle qui se compare à la réalité ; « moyenne » = ancien intervalle, sur la seule espérance (plus étroit, trop confiant face aux retours constatés). |
| `rolling_windows` | integer / null | None | Nombre d'années glissantes à résumer comme l'IQLE à maturité : pour chacune, les cohortes des 3 années qui finissent à la référence (moins k ans), leurs retours à l'horizon et leur ppM (meta rolling_summary). Sert à comparer l'IQLE projeté au bayésien. |
| `levels` | array / null | ['SCULPTURE_C', 'CLUSTER_RESULT'] | Niveaux supérieurs pour la loi de délai, du plus fin au plus large, après « by » et avant l'ensemble des données. Défaut : sculpture puis cluster (SCULPTURE_C, CLUSTER_RESULT) ; ex. ["SCULPTURE_C", "PCP"]. Un niveau absent des données est ignoré (avertissement). L'ordre compte (lu du plus fin au plus large) : un avertissement signale un ordre qui paraît inversé ou deux niveaux qui ne s'emboîtent pas. Ces niveaux ne contiennent que les données fournies : pour emprunter à toute la sculpture, la fournir (ex. webapp : « Données utilisées pour la loi de délai »). |
| `law_level` | string / null | None | Niveau de la loi de délai imposé (ex. SCULPTURE_C, un des levels, ou « ensemble ») : la forme des délais est apprise sur tous les retours de ce niveau (CAI compris) ; les niveaux plus fins (dont by, le CAI seul) ne sont pas testés. S'il ne remplit pas lui-même les conditions, la cascade remonte au niveau du dessus (avertissement). Seul le taux de retours p reste propre à chaque groupe. Défaut (vide) : automatique, le niveau le plus fin qui remplit les conditions. |
| `unit` | string | Q | Unité des cohortes et des âges : trimestre (Q), mois (M) ou année (A : toutes les fabrications d'une année forment une cohorte ; année de référence entamée exclue). |
| `horizon` | integer / string | 20 | Dernier âge compris dans la projection, dans l'unité choisie (comme la maturité de la TEV : 20 = retours des âges 0 à 20), ou "auto" : âge de maturité (T90, âge auquel 90 % des retours sont arrivés) de la loi de délai retenue. |
| `future_periods` | integer / null | None | Nombre de périodes à venir (dans l'unité) : retours attendus par période calendaire et, si renseigné, cohortes à fabriquer. Défaut : deux ans (8 trimestres, 24 mois, 2 ans), étendu aux périodes saisies. |
| `future_production` | object / null | None | Production à venir du périmètre : {période: quantité}, période = 2027, 2027Q1 (ou 2027T1) ou 2027-03. Une année (ou un trimestre en mois) est répartie à parts égales sur ses sous-périodes non saisies ; période non saisie = production moyenne de la dernière année. Avec by, répartie entre les groupes au prorata de leur production de la dernière année. Renseigner cette saisie, improvement ou future_periods ajoute les cohortes à venir. |
| `improvement` | object / null | None | Amélioration attendue des cohortes à venir, en % de baisse du nombre de retours par rapport au niveau habituel : {période: %}, ex. {"2027": 20} = -20 % pour chaque période de 2027 (non cumulatif). Le délai de retour ne change pas. Négatif = dégradation. Défaut : 0. |
| `method` | string | rapide | rapide (Bayes empirique, sans MCMC) ou mcmc (TEVModel, PyMC requis). |
| `confidence` | number | 0.95 | Niveau des intervalles. |
| `min_returns` | integer | 10 | Condition de volume : retours minimum d'un niveau pour fournir la loi de délai. À baisser pour les dommages rares (la condition de précision reste le vrai garde-fou). |
| `recul_min` | number | 0.5 | Condition de recul : la cohorte la plus ancienne d'un niveau doit avoir au moins cette fraction du T90 du niveau du dessus (0,5 = la moitié de l'âge de maturité ; 0,33 = un tiers). |
| `precision_max` | number | 0.2 | Condition de précision : incertitude relative maximale sur le T90 du niveau (0,2 = âge de maturité connu à ± 20 %). |
| `dispersion_min` | number | 0.3 | Écart relatif minimal supposé entre cohortes : limite le rapprochement d'une cohorte récente vers le niveau habituel de son groupe. |
| `band_min` | number | 0.1 | Largeur relative minimale de la variabilité habituelle entre cohortes (haut du niveau habituel). |
| `mcmc_maturity_min` | number | 0.5 | MCMC : part minimale des retours déjà vue pour ajuster une cohorte seule ; en dessous, loi de délai du niveau retenu. |
| `draws` | integer | 1000 | MCMC : tirages par chaîne. |
| `tune` | integer | 1000 | MCMC : itérations de chauffe par chaîne. |
| `chains` | integer | 4 | MCMC : nombre de chaînes. |
| `seed` | integer | 0 |  |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.tev_bayes()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `cohort` | texte |
| `production` | nombre |
| `age_observed` | nombre |
| `observed_returns` | nombre |
| `observed_ppm` | nombre |
| `horizon` | nombre |
| `projected_ppm` | nombre |
| `lower_ppm` | nombre |
| `upper_ppm` | nombre |
| `projected_returns` | nombre |
| `projected_returns_lower` | nombre |
| `projected_returns_upper` | nombre |
| `maturity_pct` | nombre |
| `return_probability` | nombre |
| `return_probability_lower` | nombre |
| `return_probability_upper` | nombre |
| `rate_ppm` | nombre |
| `rate_lower_ppm` | nombre |
| `rate_upper_ppm` | nombre |
| `shape` | nombre |
| `scale` | nombre |
| `t90` | nombre |
| `level` | texte |
| `level_value` | texte |
| `level_choice` | texte |
| `reference_ppm` | nombre |
| `reference_upper_ppm` | nombre |
| `method` | texte |
| `convergence` | texte |
| `status` | texte |
| `above_reference` | booléen |
| `finished_above` | booléen |
| `production_source` | texte |
| `improvement_pct` | nombre |

Valeur clé sur les données d'exemple : `1` cohorte(s) au-dessus du niveau habituel

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "tev_bayes",
  "label": "Cohortes en dérive — TEV bayésienne à l'âge 20 (trimestres)",
  "value": 1.0,
  "unit": "cohorte(s) au-dessus du niveau habituel",
  "description": "",
  "params": {
    "by": null,
    "target": null,
    "levels": null,
    "law_level": null,
    "exposure": "production",
    "interval": "prediction",
    "rolling_windows": null,
    "unit": "Q",
    "horizon": 20,
    "method": "rapide",
    "confidence": 0.95,
    "min_returns": 10,
    "recul_min": 0.5,
    "precision_max": 0.2,
    "dispersion_min": 0.3,
    "band_min": 0.1,
    "mcmc_maturity_min": 0.5,
    "future_periods": null,
    "future_production": null,
    "improvement": null,
    "ref_quarter": "2026Q3"
  },
  "meta": {
    "reference_ppm": 463.4665076826304,
    "curves": [
      {
        "_groupe": "",
        "cohort": "2023Q4",
        "horizon": 20,
        "median": [
          0.0,
          56.262,
          154.72,
          242.63,
          302.408,
          365.703,
          386.801,
          418.448,
          443.063,
          457.128,
          478.227,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743
        ],
        "lower": [
          0.0,
          56.262,
          154.72,
          242.63,
          302.408,
          365.703,
          386.801,
          418.448,
          443.063,
          457.128,
          478.227,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743
        ],
        "upper": [
          0.0,
          56.262,
          154.72,
          242.63,
          302.408,
          365.703,
          386.801,
          418.448,
          443.063,
          457.128,
          478.227,
          481.743,
          488.776,
          488.776,
          492.292,
          492.292,
          492.292,
          492.292,
          492.292,
          492.292,
          492.292
        ]
      },
      {
        "_groupe": "",
        "cohort": "2024Q1",
        "horizon": 20,
        "median": [
          15.699,
          89.912,
          161.271,
          228.348,
          299.707,
          376.775,
          418.163,
          438.143,
          452.415,
          462.405,
          469.541,
          472.396,
          473.823,
          473.823,
          473.823,
          473.823,
          473.823,
          473.823,
          473.823,
          473.823,
          473.823
        ],
        "lower": [
          15.699,
          89.912,
          161.271,
          228.348,
          299.707,
          376.775,
          418.163,
          438.143,
          452.415,
          462.405,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541,
          469.541
        ],
        "upper": [
          15.699,
          89.912,
          161.271,
          228.348,
          299.707,
          376.775,
          418.163,
          438.143,
          452.415,
          462.405,
          469.541,
          476.677,
          479.531,
          479.531,
          480.959,
          480.959,
          480.959,
          480.959,
          480.959,
          480.959,
          480.959
        ]
      },
      {
        "_groupe": "",
        "cohort": "2024Q2",
        "horizon": 20,
        "median": [
          21.759,
          79.42,
          158.84,
          246.963,
          318.768,
          376.429,
          425.386,
          453.673,
          478.695,
          491.751,
          497.19,
          500.454,
          501.542,
          502.63,
          502.63,
          502.63,
          502.63,
          502.63,
          502.63,
          502.63,
          502.63
        ],
        "lower": [
          21.759,
          79.42,
          158.84,
          246.963,
          318.768,
          376.429,
          425.386,
          453.673,
          478.695,
          491.751,
          493.927,
          495.014,
          496.102,
          496.102,
          496.102,
          496.102,
          496.102,
          496.102,
          496.102,
          496.102,
          496.102
        ],
        "upper": [
          21.759,
          79.42,
          158.84,
          246.963,
          318.768,
          376.429,
          425.386,
          453.673,
          478.695,
          491.751,
          503.718,
          508.07,
          510.246,
          511.334,
          511.334,
          511.334,
          511.334,
          511.334,
          511.334,
          511.334,
          511.334
        ]
      },
      {
        "_groupe": "",
        "cohort": "2024Q3",
        "horizon": 20,
        "median": [
          12.06,
          59.094,
          136.277,
          231.55,
          302.704,
          361.798,
          397.977,
          428.127,
          452.247,
          463.101,
          467.925,
          471.543,
          472.749,
          472.749,
          472.749,
          473.955,
          473.955,
          473.955,
          473.955,
          473.955,
          473.955
        ],
        "lower": [
          12.06,
          59.094,
          136.277,
          231.55,
          302.704,
          361.798,
          397.977,
          428.127,
          452.247,
          455.865,
          459.483,
          461.895,
          463.101,
          463.101,
          463.101,
          463.101,
          463.101,
          463.101,
          463.101,
          463.101,
          463.101
        ],
        "upper": [
          12.06,
          59.094,
          136.277,
          231.55,
          302.704,
          361.798,
          397.977,
          428.127,
          452.247,
          470.337,
          478.779,
          482.397,
          483.633,
          484.809,
          484.809,
          484.809,
          484.839,
          484.839,
          484.839,
          484.839,
          484.839
        ]
      },
      {
        "_groupe": "",
        "cohort": "2024Q4",
        "horizon": 20,
        "median": [
          16.19,
          69.74,
          151.933,
          210.464,
          281.449,
          321.301,
          361.152,
          398.513,
          414.702,
          424.665,
          429.646,
          432.137,
          433.382,
          434.628,
          434.628,
          434.628,
          434.628,
          434.628,
          434.628,
          434.628,
          434.628
        ],
        "lower": [
          16.19,
          69.74,
          151.933,
          210.464,
          281.449,
          321.301,
          361.152,
          398.513,
          407.23,
          413.457,
          417.193,
          419.684,
          419.684,
          420.929,
          420.929,
          420.929,
          420.929,
          420.929,
          420.929,
          420.929,
          420.929
        ],
        "upper": [
          16.19,
          69.74,
          151.933,
          210.464,
          281.449,
          321.301,
          361.152,
          398.513,
          425.91,
          439.609,
          445.836,
          449.572,
          452.063,
          452.063,
          452.063,
          453.308,
          453.308,
          453.308,
          453.308,
          453.308,
          453.308
        ]
      },
      {
        "_groupe": "",
        "cohort": "2025Q1",
        "horizon": 20,
        "median": [
          12.437,
          76.692,
          145.093,
          216.603,
          275.677,
          331.642,
          376.206,
          404.188,
          421.807,
          431.134,
          436.316,
          438.389,
          440.462,
          440.462,
          440.462,
          440.462,
          440.462,
          440.462,
          440.462,
          440.462,
          440.462
        ],
        "lower": [
          12.437,
          76.692,
          145.093,
          216.603,
          275.677,
          331.642,
          376.206,
          393.824,
          407.297,
          415.588,
          419.734,
          421.807,
          422.843,
          422.843,
          422.843,
          422.843,
          423.854,
          423.854,
          423.854,
          423.854,
          423.854
        ],
        "upper": [
          12.437,
          76.692,
          145.093,
          216.603,
          275.677,
          331.642,
          376.206,
          415.588,
          436.342,
          450.825,
          457.044,
          460.179,
          462.226,
          463.262,
          463.262,
          463.262,
          463.288,
          463.288,
          463.288,
          463.288,
          463.288
        ]
      },
      {
        "_groupe": "",
        "cohort": "2025Q2",
        "horizon": 20,
        "median": [
          22.944,
          93.962,
          171.536,
          252.387,
          311.387,
          372.571,
          419.552,
          450.145,
          469.811,
          480.737,
          486.2,
          489.478,
          490.57,
          491.663,
          491.663,
          491.663,
          491.663,
          491.663,
          491.663,
          491.663,
          491.663
        ],
        "lower": [
          22.944,
          93.962,
          171.536,
          252.387,
          311.387,
          372.571,
          404.256,
          431.571,
          447.96,
          456.673,
          459.978,
          462.163,
          463.256,
          464.348,
          464.348,
          464.348,
          464.348,
          464.348,
          464.348,
          464.348,
          464.348
        ],
        "upper": [
          22.944,
          93.962,
          171.536,
          252.387,
          311.387,
          372.571,
          433.756,
          471.997,
          494.941,
          506.959,
          513.542,
          518.978,
          520.07,
          520.07,
          520.07,
          520.07,
          520.07,
          520.07,
          520.07,
          520.07,
          520.07
        ]
      },
      {
        "_groupe": "",
        "cohort": "2025Q3",
        "horizon": 20,
        "median": [
          16.017,
          71.543,
          139.883,
          207.155,
          265.884,
          319.274,
          357.715,
          385.478,
          401.495,
          411.106,
          415.377,
          418.58,
          419.648,
          419.648,
          420.716,
          420.716,
          420.716,
          420.716,
          420.716,
          420.716,
          420.716
        ],
        "lower": [
          16.017,
          71.543,
          139.883,
          207.155,
          265.884,
          303.257,
          337.427,
          358.783,
          373.732,
          380.139,
          384.41,
          386.546,
          387.587,
          388.655,
          388.655,
          388.655,
          388.655,
          388.655,
          388.655,
          388.655,
          388.655
        ],
        "upper": [
          16.017,
          71.543,
          139.883,
          207.155,
          265.884,
          335.291,
          382.302,
          412.173,
          430.326,
          443.167,
          449.573,
          452.75,
          453.818,
          454.886,
          454.912,
          455.954,
          455.954,
          455.954,
          455.954,
          455.954,
          455.954
        ]
      },
      {
        "_groupe": "",
        "cohort": "2025Q4",
        "horizon": 20,
        "median": [
          13.031,
          73.448,
          151.635,
          226.268,
          299.716,
          358.356,
          402.781,
          433.581,
          451.351,
          462.013,
          467.936,
          470.898,
          472.083,
          472.675,
          472.675,
          472.675,
          472.675,
          472.675,
          472.675,
          472.675,
          472.675
        ],
        "lower": [
          13.031,
          73.448,
          151.635,
          226.268,
          279.548,
          329.332,
          364.872,
          390.934,
          403.965,
          413.442,
          418.181,
          420.55,
          420.55,
          422.89,
          422.89,
          422.89,
          422.89,
          422.89,
          422.89,
          422.89,
          422.89
        ],
        "upper": [
          13.031,
          73.448,
          151.635,
          226.268,
          319.885,
          392.119,
          444.273,
          478.598,
          502.291,
          514.167,
          521.245,
          525.984,
          527.169,
          528.353,
          529.538,
          529.538,
          529.538,
          529.538,
          529.538,
          529.538,
          529.538
        ]
      },
      {
        "_groupe": "",
        "cohort": "2026Q1",
        "horizon": 20,
        "median": [
          21.411,
          93.533,
          210.731,
          320.041,
          420.336,
          503.727,
          565.143,
          607.402,
          634.448,
          649.097,
          656.986,
          661.493,
          662.62,
          663.747,
          664.874,
          664.874,
          664.874,
          664.874,
          664.874,
          664.874,
          664.874
        ],
        "lower": [
          21.411,
          93.533,
          210.731,
          295.221,
          378.612,
          450.734,
          500.318,
          533.026,
          555.564,
          566.833,
          573.595,
          578.046,
          578.074,
          579.201,
          579.201,
          579.201,
          579.201,
          579.201,
          579.201,
          579.201,
          579.201
        ],
        "upper": [
          21.411,
          93.533,
          210.731,
          345.96,
          465.44,
          564.58,
          636.702,
          684.06,
          714.458,
          729.108,
          737.024,
          741.588,
          744.913,
          746.011,
          746.011,
          746.011,
          746.011,
          746.011,
          746.011,
          746.011,
          746.011
        ]
      },
      {
        "_groupe": "",
        "cohort": "2026Q2",
        "horizon": 20,
        "median": [
          17.889,
          89.443,
          175.532,
          268.329,
          354.418,
          422.619,
          475.167,
          509.826,
          532.187,
          545.603,
          551.193,
          554.547,
          556.784,
          556.784,
          556.784,
          556.784,
          556.784,
          556.784,
          556.784,
          556.784,
          556.784
        ],
        "lower": [
          17.889,
          89.443,
          148.699,
          222.462,
          290.69,
          347.654,
          386.842,
          415.911,
          435.979,
          446.042,
          450.57,
          452.778,
          453.924,
          455.014,
          455.014,
          455.014,
          455.014,
          455.014,
          455.014,
          455.014,
          455.014
        ],
        "upper": [
          17.889,
          89.443,
          202.365,
          317.523,
          420.383,
          506.5,
          571.346,
          616.068,
          642.928,
          659.643,
          667.497,
          674.178,
          676.414,
          676.414,
          676.442,
          676.442,
          676.442,
          676.442,
          676.442,
          676.442,
          676.442
        ]
      },
      {
        "_groupe": "",
        "cohort": "2026Q3",
        "horizon": 20,
        "median": [
          16.345,
          61.877,
          123.753,
          192.635,
          253.344,
          303.546,
          340.906,
          366.59,
          382.935,
          391.107,
          395.777,
          398.112,
          399.28,
          399.28,
          399.28,
          399.28,
          399.28,
          399.28,
          399.28,
          399.28,
          399.28
        ],
        "lower": [
          16.345,
          42.0,
          84.03,
          129.591,
          170.453,
          204.31,
          227.66,
          245.143,
          256.788,
          261.458,
          262.684,
          266.128,
          267.325,
          267.325,
          267.325,
          267.325,
          267.325,
          267.325,
          267.325,
          267.325,
          267.325
        ],
        "upper": [
          16.345,
          88.729,
          177.487,
          277.861,
          370.122,
          443.674,
          498.516,
          534.767,
          554.585,
          567.456,
          573.323,
          577.993,
          580.298,
          581.437,
          581.437,
          581.437,
          582.575,
          582.575,
          582.575,
          582.575,
          582.575
        ]
      }
    ],
    "weibull": {
      "périmètre": {
        "shape": 1.9263974185843362,
        "scale": 5.0016088598304185,
        "t90": 7.711470910233994,
        "level": "périmètre",
        "level_value": "",
        "uncertainty_t90": 0.03838950073763141,
        "choice": "périmètre : retenu (T90 7.7 trimestres à ± 4 %, recul 12, 3038 retours)"
      }
    },
    "prior": {
      "périmètre": {
        "alpha": 11.105498016015112,
        "beta": 23950.70489640373,
        "mean": 0.0004634665675595769,
        "force": "estimée",
        "cohortes_avancees": 8,
        "cv_entre_cohortes": 0.017237037841673783
      }
    },
    "methods": {
      "bayes empirique": 12
    },
    "levels_used": {},
    "unit": "Q",
    "confidence": 0.95,
    "above": [
      "2026Q1"
    ],
    "headline": "1 cohorte(s) en cours ont un taux de retour nettement au-dessus du niveau habituel (au-delà de la variabilité habituelle entre cohortes, intervalle 95 %) ; ppM projeté à l'âge 20 (trimestres) : 2026Q1 (665 ppM). Loi de délai apprise sur les cohortes du périmètre (T90 7,7 trimestres) ; préciser by (ex. CAI) pour la cascade CAI → sculpture → cluster. Retours attendus sur les 8 prochains trimestres (2026Q4 → 2028Q3) : 1 706 [1 496 – 1 946].",
    "future": {
      "active": false,
      "periods": [
        "2026Q4",
        "2027Q1",
        "2027Q2",
        "2027Q3",
        "2027Q4",
        "2028Q1",
        "2028Q2",
        "2028Q3"
      ],
      "production": [],
      "shares": {
        "périmètre": 1.0
      },
      "share_window": "2025Q4 → 2026Q3"
    },
    "year_summary": [
      {
        "year": 2023,
        "cohorts": 1,
        "future_cohorts": 0,
        "production": 284384.0,
        "observed_returns": 137.0,
        "horizon": 20,
        "projected_returns": 137.0,
        "projected_returns_lower": 137.0,
        "projected_returns_upper": 140.0,
        "projected_ppm": 481.743,
        "projected_ppm_lower": 481.743,
        "projected_ppm_upper": 492.292
      },
      {
        "year": 2024,
        "cohorts": 4,
        "future_cohorts": 0,
        "production": 3252028.0,
        "observed_returns": 1476.0,
        "horizon": 20,
        "projected_returns": 1536.5,
        "projected_returns_lower": 1517.975,
        "projected_returns_upper": 1559.0,
        "projected_ppm": 472.474,
        "projected_ppm_lower": 466.778,
        "projected_ppm_upper": 479.393
      },
      {
        "year": 2025,
        "cohorts": 4,
        "future_cohorts": 0,
        "production": 3660789.0,
        "observed_returns": 1144.0,
        "horizon": 20,
        "projected_returns": 1670.0,
        "projected_returns_lower": 1595.975,
        "projected_returns_upper": 1745.0,
        "projected_ppm": 456.186,
        "projected_ppm_lower": 435.965,
        "projected_ppm_upper": 476.673
      },
      {
        "year": 2026,
        "cohorts": 3,
        "future_cohorts": 0,
        "production": 2638351.0,
        "observed_returns": 281.0,
        "horizon": 20,
        "projected_returns": 1434.5,
        "projected_returns_lower": 1251.975,
        "projected_returns_upper": 1640.025,
        "projected_ppm": 543.711,
        "projected_ppm_lower": 474.529,
        "projected_ppm_upper": 621.61
      }
    ],
    "calendar": [
      {
        "period": "2026Q4",
        "returns_existing": 424.0,
        "returns_future_cohorts": 0.0,
        "returns": 424.0,
        "returns_lower": 372.975,
        "returns_upper": 479.025
      },
      {
        "period": "2027Q1",
        "returns_existing": 375.0,
        "returns_future_cohorts": 0.0,
        "returns": 375.0,
        "returns_lower": 325.0,
        "returns_upper": 434.0
      },
      {
        "period": "2027Q2",
        "returns_existing": 306.5,
        "returns_future_cohorts": 0.0,
        "returns": 306.5,
        "returns_lower": 259.0,
        "returns_upper": 360.0
      },
      {
        "period": "2027Q3",
        "returns_existing": 230.0,
        "returns_future_cohorts": 0.0,
        "returns": 230.0,
        "returns_lower": 190.0,
        "returns_upper": 283.0
      },
      {
        "period": "2027Q4",
        "returns_existing": 161.0,
        "returns_future_cohorts": 0.0,
        "returns": 161.0,
        "returns_lower": 129.0,
        "returns_upper": 200.0
      },
      {
        "period": "2028Q1",
        "returns_existing": 105.0,
        "returns_future_cohorts": 0.0,
        "returns": 105.0,
        "returns_lower": 77.975,
        "returns_upper": 134.025
      },
      {
        "period": "2028Q2",
        "returns_existing": 64.0,
        "returns_future_cohorts": 0.0,
        "returns": 64.0,
        "returns_lower": 43.0,
        "returns_upper": 89.0
      },
      {
        "period": "2028Q3",
        "returns_existing": 36.0,
        "returns_future_cohorts": 0.0,
        "returns": 36.0,
        "returns_lower": 22.0,
        "returns_upper": 52.0
      }
    ],
    "calendar_year": [
      {
        "year": 2026,
        "periods": "1 / 4",
        "returns_existing": 424.0,
        "returns_future_cohorts": 0.0,
        "returns": 424.0,
        "returns_lower": 372.975,
        "returns_upper": 479.025
      },
      {
        "year": 2027,
        "periods": "4 / 4",
        "returns_existing": 1076.0,
        "returns_future_cohorts": 0.0,
        "returns": 1076.0,
        "returns_lower": 933.0,
        "returns_upper": 1235.125
      },
      {
        "year": 2028,
        "periods": "3 / 4",
        "returns_existing": 205.0,
        "returns_future_cohorts": 0.0,
        "returns": 205.0,
        "returns_lower": 159.0,
        "returns_upper": 261.0
      }
    ],
    "year_curves": [
      {
        "_groupe": "",
        "cohort": "2023",
        "horizon": 20,
        "age_observed": 12,
        "status": "projetée",
        "production": 284384.0,
        "level": "périmètre",
        "level_value": "",
        "t90": 7.711470910233994,
        "median": [
          0.0,
          56.262,
          154.72,
          242.63,
          302.408,
          365.703,
          386.801,
          418.448,
          443.063,
          457.128,
          478.227,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743
        ],
        "lower": [
          0.0,
          56.262,
          154.72,
          242.63,
          302.408,
          365.703,
          386.801,
          418.448,
          443.063,
          457.128,
          478.227,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743,
          481.743
        ],
        "upper": [
          0.0,
          56.262,
          154.72,
          242.63,
          302.408,
          365.703,
          386.801,
          418.448,
          443.063,
          457.128,
          478.227,
          481.743,
          488.776,
          488.776,
          492.292,
          492.292,
          492.292,
          492.292,
          492.292,
          492.292,
          492.292
        ]
      },
      {
        "_groupe": "",
        "cohort": "2024",
        "horizon": 20,
        "age_observed": 8,
        "status": "projetée",
        "production": 3252028.0,
        "level": "périmètre",
        "level_value": "",
        "t90": 7.711470910233994,
        "median": [
          16.605,
          74.108,
          151.905,
          230.01,
          301.35,
          359.16,
          400.981,
          430.193,
          450.488,
          461.558,
          467.401,
          470.476,
          471.706,
          472.013,
          472.321,
          472.321,
          472.321,
          472.321,
          472.321,
          472.474,
          472.474
        ],
        "lower": [
          16.605,
          74.108,
          151.905,
          230.01,
          301.35,
          359.16,
          400.981,
          430.193,
          448.643,
          458.176,
          463.096,
          465.248,
          466.171,
          466.478,
          466.478,
          466.478,
          466.778,
          466.778,
          466.778,
          466.778,
          466.778
        ],
        "upper": [
          16.605,
          74.108,
          151.905,
          230.01,
          301.35,
          359.16,
          400.981,
          430.193,
          453.256,
          465.563,
          472.321,
          476.011,
          477.863,
          479.086,
          479.093,
          479.393,
          479.393,
          479.393,
          479.393,
          479.393,
          479.393
        ]
      },
      {
        "_groupe": "",
        "cohort": "2025",
        "horizon": 20,
        "age_observed": 4,
        "status": "projetée",
        "production": 3660789.0,
        "level": "périmètre",
        "level_value": "",
        "t90": 7.711470910233994,
        "median": [
          16.117,
          78.945,
          151.88,
          225.361,
          287.643,
          344.734,
          388.714,
          417.396,
          435.425,
          445.806,
          451.542,
          454.0,
          455.366,
          455.913,
          456.186,
          456.186,
          456.186,
          456.186,
          456.186,
          456.186,
          456.186
        ],
        "lower": [
          16.117,
          78.945,
          151.88,
          225.361,
          282.992,
          336.813,
          377.507,
          403.731,
          419.029,
          426.95,
          431.601,
          434.326,
          435.425,
          435.692,
          435.965,
          435.965,
          435.965,
          435.965,
          435.965,
          435.965,
          435.965
        ],
        "upper": [
          16.117,
          78.945,
          151.88,
          225.361,
          292.294,
          354.029,
          400.46,
          431.874,
          452.095,
          463.568,
          470.124,
          473.668,
          475.587,
          476.127,
          476.4,
          476.407,
          476.673,
          476.673,
          476.673,
          476.673,
          476.673
        ]
      },
      {
        "_groupe": "",
        "cohort": "2026",
        "horizon": 20,
        "age_observed": 1,
        "status": "projetée",
        "production": 2638351.0,
        "level": "périmètre",
        "level_value": "",
        "t90": 7.711470910233994,
        "median": [
          18.572,
          81.869,
          170.94,
          261.148,
          343.396,
          412.0,
          462.789,
          497.47,
          518.885,
          531.014,
          537.836,
          541.247,
          542.384,
          543.142,
          543.521,
          543.521,
          543.521,
          543.521,
          543.711,
          543.711,
          543.711
        ],
        "lower": [
          18.572,
          75.416,
          155.021,
          232.712,
          303.978,
          363.096,
          406.295,
          435.84,
          453.683,
          463.917,
          468.844,
          472.246,
          473.392,
          474.141,
          474.52,
          474.529,
          474.529,
          474.529,
          474.529,
          474.529,
          474.529
        ],
        "upper": [
          18.572,
          90.587,
          189.522,
          294.502,
          392.3,
          471.886,
          531.023,
          570.821,
          594.718,
          607.624,
          615.915,
          618.568,
          619.734,
          620.492,
          620.861,
          621.61,
          621.61,
          621.61,
          621.61,
          621.61,
          621.61
        ]
      }
    ],
    "rolling_summary": []
  },
  "warnings": [],
  "n_rows": 12,
  "truncated": true,
  "columns": [
    "cohort",
    "production",
    "age_observed",
    "observed_returns",
    "observed_ppm",
    "horizon",
    "projected_ppm",
    "lower_ppm",
    "upper_ppm",
    "projected_returns",
    "projected_returns_lower",
    "projected_returns_upper",
    "maturity_pct",
    "return_probability",
    "return_probability_lower",
    "return_probability_upper",
    "rate_ppm",
    "rate_lower_ppm",
    "rate_upper_ppm",
    "shape",
    "scale",
    "t90",
    "level",
    "level_value",
    "level_choice",
    "reference_ppm",
    "reference_upper_ppm",
    "method",
    "convergence",
    "status",
    "above_reference",
    "finished_above",
    "production_source",
    "improvement_pct"
  ],
  "rows": [
    {
      "cohort": "2023Q4",
      "production": 284384.0,
      "age_observed": 12,
      "observed_returns": 137.0,
      "observed_ppm": 481.743,
      "horizon": 20,
      "projected_ppm": 481.743,
      "lower_ppm": 481.743,
      "upper_ppm": 492.2921,
      "projected_returns": 137.0,
      "projected_returns_lower": 137.0,
      "projected_returns_upper": 140.0,
      "maturity_pct": 100.0,
      "return_probability": 0.0005,
      "return_probability_lower": 0.0004,
      "return_probability_upper": 0.0006,
      "rate_ppm": 480.8804,
      "rate_lower_ppm": 411.2202,
      "rate_upper_ppm": 561.0523,
      "shape": 1.9266,
      "scale": 5.0,
      "t90": 7.7115,
      "level": "périmètre",
      "level_value": "",
      "level_choice": "périmètre : retenu (T90 7.7 trimestres à ± 4 %, recul 12, 3038 retours)",
      "reference_ppm": 463.4665,
      "reference_upper_ppm": 554.3043,
      "method": "bayes empirique",
      "convergence": "sans échantillonnage",
      "status": "projetée",
      "above_reference": false,
      "finished_above": false,
      "production_source": "",
      "improvement_pct": null
    },
    {
      "cohort": "2024Q1",
      "production": 700684.0,
      "age_observed": 11,
      "observed_returns": 329.0,
      "observed_ppm": 469.5412,
      "horizon": 20,
      "projected_ppm": 473.8227,
      "lower_ppm": 469.5412,
      "upper_ppm": 480.9586,
      "projected_returns": 332.0,
      "projected_returns_lower": 329.0,
      "projected_returns_upper": 337.0,
      "maturity_pct": 99.0964,
      "return_probability": 0.0005,
      "return_probability_lower": 0.0004,
      "return_probability_upper": 0.0005,
      "rate_ppm": 476.2722,
      "rate_lower_ppm": 427.6466,
      "rate_upper_ppm": 526.2086,
      "shape": 1.9266,
      "scale": 5.0,
      "t90": 7.7115,
      "level": "périmètre",
      "level_value": "",
      "level_choice": "périmètre : retenu (T90 7.7 trimestres à ± 4 %, recul 12, 3038 retours)",
      "reference_ppm": 463.4665,
      "reference_upper_ppm": 554.3043,
      "method": "bayes empirique",
      "convergence": "sans échantillonnage",
      "status": "projetée",
      "above_reference": false,
      "finished_above": false,
      "production_source": "",
      "improvement_pct": null
    }
  ]
}
```

### cgl_completion

**Remplissage des codes CGL / MACRO** : Part des retours qui ont un code CGL, seulement un code MACRO, ou aucun ; et part des retours retrouvés dans la production par CGL (code + usine). Seuls ces retours exploitables entrent dans les ppM par CGL et par matière.

- Tables requises : `returns, cgl_production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / null | None | Colonne de regroupement (ex. 'site'). Défaut : par période de retour. |
| `freq` | string | Q | Période de retour quand by est vide (M, Q, Y). |
| `plant` | string | site | Colonne des retours qui porte l'usine de fabrication (rapprochée de l'usine de cgl_production). |

**Appel**

```python
res = q.cgl_completion()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `period` | texte |
| `returns` | nombre |
| `with_cgl` | nombre |
| `macro_only` | nombre |
| `no_code` | nombre |
| `found` | nombre |
| `found_month` | nombre |
| `pct_with_cgl` | nombre |
| `pct_macro_only` | nombre |
| `pct_no_code` | nombre |
| `pct_found` | nombre |
| `pct_found_month` | nombre |

Valeur clé sur les données d'exemple : `72.37` % exploitables

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "cgl_completion",
  "label": "Remplissage des codes CGL / MACRO",
  "value": 72.3677,
  "unit": "% exploitables",
  "description": "",
  "params": {
    "by": null,
    "freq": "Q",
    "plant": "site"
  },
  "meta": {
    "totals": {
      "returns": 7180.0,
      "with_cgl": 4237.0,
      "macro_only": 1502.0,
      "no_code": 1441.0,
      "found": 5196.0,
      "found_month": 5196.0
    },
    "pct": {
      "with_cgl": 59.01114206128134,
      "macro_only": 20.919220055710305,
      "no_code": 20.069637883008358,
      "found": 72.36768802228413,
      "found_month": 72.36768802228413
    },
    "headline": "Sur 7 180 retours : 59 % ont un CGL, 21 % seulement un MACRO, 20 % aucun code. 72 % sont retrouvés dans la production par CGL (code + usine) : les ppM par CGL et par matière portent sur ces 72 % des retours."
  },
  "warnings": [],
  "n_rows": 13,
  "truncated": true,
  "columns": [
    "period",
    "returns",
    "with_cgl",
    "macro_only",
    "no_code",
    "found",
    "found_month",
    "pct_with_cgl",
    "pct_macro_only",
    "pct_no_code",
    "pct_found",
    "pct_found_month"
  ],
  "rows": [
    {
      "period": "2023Q4",
      "returns": 24,
      "with_cgl": 13,
      "macro_only": 4,
      "no_code": 7,
      "found": 13,
      "found_month": 13,
      "pct_with_cgl": 54.1667,
      "pct_macro_only": 16.6667,
      "pct_no_code": 29.1667,
      "pct_found": 54.1667,
      "pct_found_month": 54.1667
    },
    {
      "period": "2024Q1",
      "returns": 202,
      "with_cgl": 125,
      "macro_only": 43,
      "no_code": 34,
      "found": 153,
      "found_month": 153,
      "pct_with_cgl": 61.8812,
      "pct_macro_only": 21.2871,
      "pct_no_code": 16.8317,
      "pct_found": 75.7426,
      "pct_found_month": 75.7426
    }
  ]
}
```

### cgl_production_check

**Production par CGL comparée à la production classique** : Compare la production par CGL (PROD_CGL) à la production classique (F_PRODUCTION), sommées par CAI × usine × mois : écart mois par mois, ou par CAI × usine. Montre si les deux dénominateurs sont proches ou s'il y a de vrais écarts (CAI absent d'une table, volumes différents).

- Tables requises : `cgl_production, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | None | Null : écart mois par mois. Sinon colonnes de regroupement, ex. ['reference', 'site'] (écart total sur la fenêtre par CAI × usine). |
| `months` | integer | 36 | Fenêtre, en mois. |
| `tolerance_pct` | number | 10 | Écart (en %) au-delà duquel un groupe est signalé. |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.cgl_production_check()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `month` | date |
| `prod_cgl` | nombre |
| `production` | nombre |
| `gap` | nombre |
| `gap_pct` | nombre |

Valeur clé sur les données d'exemple : `-11.13` %

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "cgl_production_check",
  "label": "PROD_CGL comparée à F_PRODUCTION",
  "value": -11.1297,
  "unit": "%",
  "description": "",
  "params": {
    "by": null,
    "months": 36,
    "tolerance_pct": 10
  },
  "meta": {
    "gap_pct": -11.129675407006948,
    "prod_cgl": 16149231.0,
    "production": 18171680.0,
    "coverage_pct": 87.90929072050575,
    "cgl_only_pct": 0.0,
    "top_gaps": [
      {
        "reference": "000119",
        "site": "B2",
        "prod_cgl": 0.0,
        "production": 1174902.0,
        "gap_pct": -100.0
      },
      {
        "reference": "000119",
        "site": "A1",
        "prod_cgl": 0.0,
        "production": 1022183.0,
        "gap_pct": -100.0
      },
      {
        "reference": "000101",
        "site": "A1",
        "prod_cgl": 407928.0,
        "production": 313793.0,
        "gap_pct": 29.999075823871152
      },
      {
        "reference": "000101",
        "site": "B2",
        "prod_cgl": 340342.0,
        "production": 261803.0,
        "gap_pct": 29.99927426347292
      },
      {
        "reference": "000107",
        "site": "B2",
        "prod_cgl": 392853.0,
        "production": 389721.0,
        "gap_pct": 0.8036518432417037
      }
    ],
    "keys": [
      "reference",
      "site"
    ],
    "window": "2023-12 → 2026-11",
    "headline": "Sur 36 mois à fin 2026-11, PROD_CGL = 16 149 231 pneus contre 18 171 680 pour F_PRODUCTION (-11,1 %). 88 % du volume F_PRODUCTION a son reference × site dans PROD_CGL ; 0 % du volume PROD_CGL n'existe pas dans F_PRODUCTION."
  },
  "warnings": [],
  "n_rows": 36,
  "truncated": true,
  "columns": [
    "month",
    "prod_cgl",
    "production",
    "gap",
    "gap_pct"
  ],
  "rows": [
    {
      "month": "2023-12-01T00:00:00.000",
      "prod_cgl": 448515.0,
      "production": 504555.0,
      "gap": -56040.0,
      "gap_pct": -11.1068
    },
    {
      "month": "2024-01-01T00:00:00.000",
      "prod_cgl": 448469.0,
      "production": 504794.0,
      "gap": -56325.0,
      "gap_pct": -11.158
    }
  ]
}
```

### cgl_materials

**ppM par matière, comparé aux autres matières du composant** : Pour chaque type de composant, compare les matières utilisées : retours des CGL qui utilisent la matière ÷ leur production (PROD_CGL) sur 12 mois, contre le ppM de toutes les matières du même composant (funnel, test exact de Poisson). Association, pas cause : un retour compte pour toutes les matières de son CGL.

- Tables requises : `returns, cgl_production, cgl_components`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `component` | string / array / null | None | Type(s) de composant à garder. Défaut : tous. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. |
| `months` | integer | 12 | Fenêtre, en mois. |
| `min_volume` | number | 0 | Production minimale d'une matière. |
| `plant` | string | site | Colonne des retours qui porte l'usine de fabrication (rapprochée de l'usine de cgl_production). |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.cgl_materials()
```

**Sortie** : `res.table`

| Colonne | Type |
|---|---|
| `component` | texte |
| `material` | texte |
| `n_cgl` | nombre |
| `volume` | nombre |
| `share_volume` | nombre |
| `returns` | nombre |
| `ppm` | nombre |
| `component_ppm` | nombre |
| `ratio` | nombre |
| `expected` | nombre |
| `sigma` | nombre |
| `p_value` | nombre |
| `lower_95` | nombre |
| `upper_95` | nombre |
| `lower_998` | nombre |
| `upper_998` | nombre |
| `status` | texte |

Valeur clé sur les données d'exemple : `2` matières

Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :

```json
{
  "kpi": "cgl_materials",
  "label": "ppM par matière et composant — 12 mois à fin 2026Q3",
  "value": 2.0,
  "unit": "matières",
  "description": "",
  "params": {
    "component": null,
    "ref_quarter": "2026Q3",
    "months": 12,
    "plant": "site"
  },
  "meta": {
    "used_pct": 72.36768802228413,
    "flagged": [
      {
        "component": "BANDE",
        "material": "G4"
      },
      {
        "component": "FLANC",
        "material": "F1"
      }
    ],
    "n_components": 4,
    "headline": "2 matière(s) au-dessus de la limite 99,8 % de leur composant : G4 dans BANDE (×2,1, 8,0σ), F1 dans FLANC (×1,1, 3,4σ). Calcul sur 72 % des retours (code CGL ou MACRO retrouvé dans la production) ; une matière est associée aux retours, pas forcément leur cause."
  },
  "warnings": [],
  "n_rows": 10,
  "truncated": true,
  "columns": [
    "component",
    "material",
    "n_cgl",
    "volume",
    "share_volume",
    "returns",
    "ppm",
    "component_ppm",
    "ratio",
    "expected",
    "sigma",
    "p_value",
    "lower_95",
    "upper_95",
    "lower_998",
    "upper_998",
    "status"
  ],
  "rows": [
    {
      "component": "BANDE",
      "material": "G4",
      "n_cgl": 27,
      "volume": 1510177,
      "share_volume": 28.0504,
      "returns": 1295,
      "ppm": 857.5154,
      "component_ppm": 399.5324,
      "ratio": 2.1463,
      "expected": 603.3646,
      "sigma": 8.0,
      "p_value": 0.0,
      "lower_95": 368.1688,
      "upper_95": 431.7375,
      "lower_998": 350.2901,
      "upper_998": 450.9405,
      "status": "au-dessus 99,8 %"
    },
    {
      "component": "BANDE",
      "material": "G1",
      "n_cgl": 23,
      "volume": 1254981,
      "share_volume": 23.3103,
      "returns": 289,
      "ppm": 230.2824,
      "component_ppm": 399.5324,
      "ratio": 0.5764,
      "expected": 501.4055,
      "sigma": -8.0,
      "p_value": 1.0,
      "lower_95": 364.9458,
      "upper_95": 435.0663,
      "lower_998": 345.822,
      "upper_998": 455.7838,
      "status": "en dessous"
    }
  ]
}
```
