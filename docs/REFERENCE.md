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
| [`tev`](#tev) | returns | sales, production | TEV 2026Q3 — ppM cumulé de l'année 2025 (retours complets) (ppM) |
| [`constant_exposure`](#constant_exposure) | returns | sales, production | ppM à exposition constante (12 trimestres, dernière cohorte) — réf. 2026Q3 (ppM) |
| [`tev_compare`](#tev_compare) | returns | sales, production | TEV family = C comparé à autres valeurs de family (référence) — réf. 2026Q3 (×) |
| [`silence_index`](#silence_index) | returns, sales | — | Indice de silence (groupes silencieux) |
| [`risk_priority`](#risk_priority) | returns | — | Score de priorité (max) (score) |
| [`concentration`](#concentration) | returns | — | Concentration des causes (Gini) (Gini) |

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
| `maturity` | number / null | — | Horizon de maturité en mois (défaut 36). |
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
    "maturity": 36
  },
  "meta": {
    "method": "weibull",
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

**Courbes de retour par cohorte** : PPM cumulé selon l'âge (mois depuis fabrication) pour chaque cohorte de production. Une cohorte récente qui monte plus vite que les anciennes = dérive précoce.

- Tables requises : `returns, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string / array / null | — | Colonne(s) de regroupement, ex. 'family' ou ['site','family']. |
| `cohort_freq` | string | Q | Taille des cohortes ('M', 'Q', 'Y'). |
| `max_age` | integer / null | — | Âge maximum affiché (mois). |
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
  "n_rows": 100,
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
      "returns": 5,
      "cum_returns": 5,
      "cum_ppm": 5.1819
    },
    {
      "cohort": "2025Q1",
      "produced": 964897,
      "age": 1,
      "returns": 14,
      "cum_returns": 19,
      "cum_ppm": 19.6912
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
| `maturity` | number | 36 | Horizon de maturité en mois. |
| `cohort_freq` | string | Q |  |
| `max_factor` | number | 10 | Facteur d'extrapolation maximum (évite l'explosion des cohortes très jeunes). |
| `as_of` | string / null | — | Date de référence ISO (défaut : dernière date des données). |

**Appel**

```python
res = q.maturity_projection(cohort_freq='Q', maturity=36)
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
    "maturity": 36,
    "cohort_freq": "Q",
    "as_of": "2026-11-29"
  },
  "meta": {
    "weibull": {
      "shape": 1.5850528014274048,
      "scale": 10.543946805970144
    },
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
    "rank_by_abs": true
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
  "label": "TEV 2026Q3 — ppM cumulé de l'année 2025 (retours complets)",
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

**Comparaison de deux TEV (A contre la référence B)** : Calcule le TEV d'un périmètre A (ex. un CAI) et celui d'un périmètre de référence B (par défaut tout le reste), puis signale les années de fabrication où A a nettement plus de retours que B au même âge (facteur ≥ ratio_threshold, significatif, sur plusieurs âges consécutifs).

- Tables requises : `returns` ; optionnelles : `sales, production`

**Paramètres**

| Paramètre | Type | Défaut | Description |
|---|---|---|---|
| `by` | string | family | Colonne qui définit les périmètres A et B (présente dans returns et le dénominateur). |
| `a` | string / number / array / null | None | Valeur(s) de 'by' pour A. Défaut : la valeur qui a le plus de retours. |
| `b` | string / number / array / null | None | Valeur(s) de 'by' pour la référence B. Défaut : tout ce qui n'est pas A. |
| `ref_quarter` | string / null | — | Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet. |
| `exposure` | string | sales |  |
| `extra_age` | integer | 1 |  |
| `ratio_threshold` | number | 1.5 | Facteur minimum ppM A / ppM B pour signaler une année. |
| `alpha` | number | 0.01 |  |
| `persistence` | integer | 3 | Nombre d'âges consécutifs en écart avant de signaler. |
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
    "by": "family",
    "a": [
      "C"
    ],
    "b": null,
    "exposure": "sales",
    "extra_age": 1
  },
  "meta": {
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
    "gap_headline": "family = C dépasse autres valeurs de family (référence) sur 3 années de fabrication : 2024 (×1,6), 2025 (×1,7), 2026 (×2,2). Toutes années confondues, family = C est à ×1,68 de autres valeurs de family à âge égal (écart significatif).",
    "headline": "family = C dépasse autres valeurs de family (référence) sur 3 années de fabrication : 2024 (×1,6), 2025 (×1,7), 2026 (×2,2). Toutes années confondues, family = C est à ×1,68 de autres valeurs de family à âge égal (écart significatif).",
    "labels": [
      "family = C",
      "autres valeurs de family"
    ],
    "layouts": [
      "overlay"
    ],
    "ref_quarter": "2026Q3",
    "global_ratio": 1.6795952952435158,
    "global_p_value": 1.1299246248593296e-28
  },
  "warnings": [
    "family = C dépasse autres valeurs de family (référence) sur 3 années de fabrication : 2024 (×1,6), 2025 (×1,7), 2026 (×2,2). Toutes années confondues, family = C est à ×1,68 de autres valeurs de family à âge égal (écart significatif)."
  ],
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
