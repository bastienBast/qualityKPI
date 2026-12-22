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
