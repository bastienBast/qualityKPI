# Historique des versions

Format : une section par version, la plus récente en haut. Chaque ajout de fonction ou de KPI
complète la section « Non publié » ; elle prend un numéro de version au moment de la fusion.

## 0.8.0 — 2026-12-16

### Ajouté
- **Analyses de diagnostic** (`qualikpi/kpis/analyses.py`), chacune avec son graphe et sa phrase de synthèse :
  `funnel` (funnel plot), `mix_rate` (effet mix / effet taux), `production_changepoint` (rupture par mois de
  fabrication), `cusum` (détection précoce, seuil calibré par simulation), `anomaly_matrix` (problème local
  CAI × zone), `chain_ladder` (projection des retours à venir, intervalle 90 %), `defect_emergence` (codes défaut en
  émergence), `seasonality` (profil saisonnier et mois hors norme).
- **Dive-in** (`qualikpi/kpis/divein.py`) sur les colonnes de critères de la table des retours :
  `criteria_screening`, `influential_strata`, `criteria_correlation`, `returns_flow` (Sankey), `split_target`.
- **Package d'analyse** (`qualikpi/report.py`) : `analyse_package(q, perimeter=…)` lance jusqu'à 14 analyses,
  compare le périmètre au reste de sa famille, classe les points clés en sigma (rouge ≥ 3σ, orange ≥ 2σ) et produit
  un rapport HTML, markdown ou JSON (`AnalysisReport`, `Insight`). Action `package` dans l'outil d'agent Dataiku.
- Graphes spécifiques (`qualikpi/figures.py`) déclarés par `@register_figure` : funnel, cascade, rupture, CUSUM,
  matrice, chain-ladder, pente, saisonnalité, classement des critères, strates, corrélations, Sankey.
- Outils statistiques partagés (`qualikpi/kpis/_stats.py`) : conversion p-value → sigma, tests de Poisson,
  comparaison de deux taux, V de Cramér.
- La loi L a maintenant une phrase de synthèse (`meta["headline"]`).
- Exemples `exemple_analyses.py`, `exemple_dive_in.py`, `exemple_package.py` ; 12 vignettes dans la galerie ; tests.

## 0.7.0 — 2026-12-16

### Ajouté
- KPI `tev_compare` : comparaison de deux TEV directement à partir des tables (`by`, `a`, `b` ; B = tout le reste
  par défaut). Disponible pour les agents Dataiku et dans `docs/REFERENCE.md` et la galerie.
- `CHANGELOG.md` ; check-list « Ajouter un KPI » dans le README.
- Test `tests/test_docs.py` : chaque fonction exportée et chaque KPI doivent être documentés dans le README,
  et `docs/REFERENCE.md` doit couvrir tous les KPI.

- `meta["headline"]` : phrase de synthèse affichée sous le titre dans `to_markdown()` (donc lue par les agents),
  renseignée par `tev(drift=True)` et la comparaison de TEV, même sans dérive ni écart.
- README : section « Fonctions outils » pour les fonctions exportées qui n'étaient pas documentées.

### Modifié
- README : la ligne `tev` du catalogue mentionne l'option de dérive ; nouvelle ligne `tev_compare`.

## 0.6.0 — 2026-12-16

### Ajouté
- `compare_tev(a, b, labels, ratio_threshold, alpha, persistence, layouts)` : compare un TEV A à un TEV de
  référence B (seul le sens « A plus haut que B » est signalé). `gap_summary(cmp)` (année + commentaire),
  `meta["gap_headline"]`, `tev_compare_figures(cmp)`.
- Trois graphes de comparaison au choix via `layouts` : côte à côte, superposé, carte des écarts.
- Graphe Plotly `kind="tev"` : trait plein sur les âges complets, pointillé ensuite.

## 0.5.1 — 2026-12-16

### Ajouté
- Résumé des dérives TEV : `drift_summary(res)` (une ligne par année avec commentaire) et
  `meta["drift_headline"]` (phrase de synthèse).

## 0.5.0 — 2026-12-16

### Ajouté
- Détection de dérive sur le TEV : `tev(drift=True, drift_ratio=1.5, drift_alpha=0.01, drift_persistence=2,
  drift_min_returns=5)` et `tev_drift(table)`. Bulle sur les années en dérive, aucune sinon.
- Bulles (`highlights`) gérées par `to_plotly_dict()` et `plot()`.

### Modifié
- CI GitHub : image `ubuntu-22.04` pour continuer à tester Python 3.9.

## 0.4.0 — 2026-12-15

### Ajouté
- KPI de taux de retour ATB : `iqle` (IQLE / IQLP), `law_l` (+ `law_l_scores`), `tev`, `constant_exposure`,
  et les outils `parse_quarter`, `tev_limits`.
- Exemple `examples/taux_retour_atb.py`.

## 0.3.0

Version de départ du dépôt GitHub.
