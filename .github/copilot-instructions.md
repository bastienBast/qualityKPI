# Instructions pour l'agent (GitHub Copilot, Claude, autres) — qualikpi

Lis ce fichier en entier avant de toucher au code. Il remplace la mémoire du projet : chaque session repart de zéro.

## Le projet

- **qualikpi** : librairie Python de KPI de suivi des retours clients (pneus Michelin, service qualité DCAQ/TB).
  Utilisée par la webapp ATB (repo `webapp_ATB`), par des agents Dataiku et en Python direct.
- Dépôts : GitHub `bastienBast/qualityKPI` (remote `origin`) et GitLab interne
  `dord-analytics/atb/atb_qtb/qualityKPI` (remote `gitlab`). Les deux `main` ont le même historique.
  Cycle : `git pull` (GitHub) puis `git push gitlab main`. Ne crée pas de branche sauf demande : on publie sur `main`.
- Priorités et idées validées : **`BACKLOG.md`** (section « Priorités » en tête). Historique des versions :
  `CHANGELOG.md`. Doc utilisateur : `README.md`. Référence générée : `docs/REFERENCE.md`.

## Façon de travailler (préférences du propriétaire)

- **Répondre en français.** Commentaires, docstrings, messages et noms de colonnes de sortie en français ; noms
  techniques internes (paramètres, colonnes canoniques) en anglais comme l'existant.
- **Discuter avant de coder** quand le besoin est flou ou qu'un choix métier est en jeu : proposer, attendre la
  validation. Ne pas inventer de règle métier.
- **Ne rien casser** : une nouvelle méthode s'**ajoute** à côté des méthodes existantes, activée par un paramètre ;
  la valeur par défaut ne change qu'après comparaison et validation. Tests de non-régression inchangés.
- Quand le propriétaire demande une correction de code, donner **le code complet** du fichier ou de la fonction,
  pas un extrait « remplace cette partie ».
- Avant de dire « fini » : lancer les tests et le dire honnêtement s'ils échouent.

## Données et conventions métier

- **Garder les noms de colonnes Oracle** dans les données, les paramètres et les affichages (`CAI`, `SCULPTURE_C`,
  `CLUSTER_RESULT`, `PCP`, `RD_DAMAGE_GROUP_C`, `MANUFACT_YEAR_MONTH`…). En interne, `qualikpi/noms.py` les
  traduit vers des noms canoniques (`reference`, `family`, `return_date`, `prod_date`, `quantity`…) et retraduit
  les résultats. Pas d'attribut « famille » implicite : la maille de calcul vient des colonnes de la requête.
- **Le CAI est un texte de 6 caractères avec les zéros devant**, jamais un nombre ; `COUNTRY_C` : 3 caractères.
  Attention au format dans les requêtes et les écritures.
- Tables Oracle (schéma `BI1_DM`) : faits `BI1_F_*` (`BI1_F_CLIENT_RETURN`, `BI1_F_SALES`, `BI1_F_PRODUCTION`,
  `BI1_F_PROD_CGL`, `BI1_F_ALERT_*`), référentiels `BI1_R_*` joints en `LANGUAGE = 'ENEN'`.
- Règles décidées : réclamations **DTC7 exclues** partout ; examen type 2 exclu dans l'alerting ;
  `SALES_PROVISIONING_QT` compté dans les ventes ; B2C → référence = sculpture (`SCULPTURE_C`), B2B → catégorie TB.
- **IQLE / IQLP** = retours de la dernière année glissante ÷ moyenne des volumes des 3 années glissantes × 1e6.
- Requêtes SQL dans des **fichiers `.sql`** (pas dans le Python), lisibles et copiables dans DBeaver / SQL Developer.

## Sécurité (non négociable)

- **Aucun mot de passe, jeton ou clé** dans le code ou le repo. Mot de passe demandé à l'exécution ou dans un
  fichier de configuration hors du repo.
- Ne jamais committer : `sandbox/oracle.py`, `sandbox/azure_config.py`, `sandbox/cache/`, `sandbox/journal/`,
  `sandbox/bilan*.html`, `comparaison/`, `rejeu_fixe/`, `rejeu_stat/` (déjà dans `.gitignore`). Données internes
  (résultats de recette, extractions) : jamais sur GitHub.
- Écritures Oracle : une seule transaction + journal (`--annuler`) ; tester d'abord avec `--sans-export`. SQL de test
  **uniquement en recette**, `COMMIT` en commentaire, avec l'étape d'annulation.

## Architecture

- `qualikpi/core.py` : `QualityKPI(returns=…, sales=…, production=…, …)`, `q.compute(nom, **params)` ou `q.<nom>(…)`.
- `qualikpi/registry.py` : décorateur `@kpi(nom, label, description, requires, params, category)` ; `KPIResult`
  (`table`, `value`, `unit`, `label`, `params`, `meta["headline"]`, `plot_defaults`, `warnings`) dans `result.py`.
- `qualikpi/kpis/*.py` : les KPI (taux, TEV, IQLE, loi L, funnel, CUSUM, chain-ladder, CGL, `tev_bayes`…).
- `qualikpi/figures.py` : graphes Plotly, `@register_figure("kind")`, choisis par `plot_defaults["kind"]`.
- `qualikpi/report.py` / `report_cgl.py` : bilans (`analyse_package`, `analyse_cgl`) en sections et points clés.
- `qualikpi/alerting/` : run d'alerte hebdomadaire (Delta N v1 repris de bibeye, v2 dans `v2.py` : STAT / FIXE,
  `alert_param_v2`, `alert_scope_v2`, CUSUM, émergence, cohorte, funnel, projection).
- `qualikpi/bayes/` : `TEVModel` (TEV bayésien de bibeye, PyMC, facultatif `qualikpi[bayes]`) et méthode rapide
  en Bayes empirique ; exposés par le KPI `tev_bayes`.
- `qualikpi/explications.py` : explication en langage simple de chaque KPI (affichée dans les apps, < 1 600 car.).
- `qualikpi/integrations/` : Streamlit (`afficher_rapport`) et outil d'agent Dataiku (`QualityKPITool`).
- `sandbox/` : banc d'essai sur la recette Oracle (`banc_essai.py`, `app_banc.py` = app de test Streamlit,
  requêtes dans `sandbox/sql/`).

## Ajouter ou modifier un KPI

1. Fonction décorée `@kpi` : docstring complète (ce que le KPI regarde, entrées, sortie), `description` et
   description de **chaque paramètre** claires : les agents Dataiku ne lisent que cela.
2. `meta["headline"]` : une phrase de synthèse en français.
3. Explication dans `qualikpi/explications.py`, ligne dans le catalogue du `README.md`, entrée dans `CHANGELOG.md`
   (version dans `pyproject.toml` et `qualikpi/__init__.py`), éventuellement une entrée de `gallery.py`.
4. Tests dans `tests/` ; puis `python tools/gen_reference.py` pour régénérer `docs/REFERENCE.md`.

## Commandes

```bat
.venv\Scripts\activate
pytest -q                         :: toute la suite (environ 250 tests)
pytest -q tests\test_tev_bayes.py :: un fichier
python tools\gen_reference.py     :: doc de référence
streamlit run sandbox\app_banc.py :: app de test sur la recette
```
