# %% [markdown]
# # Banc d'essai qualikpi
# Chaque cellule teste un KPI et affiche : **entrées** (tables, période, premières lignes),
# **paramètres**, **KPI** (valeur clé), **sorties** (tableau + meta) et le **graphe**.
# Pour certains KPI, la valeur est aussi **recalculée à la main** (✅ / ❌).
#
# Dans VS Code : clique sur « Run Cell » au-dessus de chaque `# %%`, ou Maj+Entrée.
# La dernière cellule donne le bilan de tous les KPI testés.

# %% Chargement des données
import importlib
import pathlib
import sys

ICI = pathlib.Path(__file__).parent if "__file__" in globals() else pathlib.Path.cwd()
sys.path.insert(0, str(ICI))  # pour trouver banc.py (dossier sandbox)

import banc
from qualikpi import QualityKPI
from qualikpi.datasets import make_synthetic

importlib.reload(banc)  # prend en compte tes modifications de banc.py sans redémarrer
from banc import (apercu_donnees, bilan, ctrl_cloture, ctrl_cout, ctrl_nff,
                  ctrl_ppm_production, tester)

SOURCE = "oracle"   # "synthetique" (données de démo) ou "oracle" (base de recette)

if SOURCE == "synthetique":
    # Données générées avec des anomalies connues, pour vérifier que les KPI les retrouvent :
    # - machine M3 du site FR-CLF : taux de défaut x6 sur les 12 derniers mois
    # - marché LATAM : sous-déclare ses retours (x0,3)
    # - cause SOUDURE : récidive après son action corrective
    tables = make_synthetic()
    mapping = {}
    reglages = {"BY": "family", "COMPARE_A": "D", "DIVEIN_BY": "site", "DIVEIN_TARGET": "FR-CLF",
                "PERIMETRE": {"family": "D"}, "WITHIN": None, "PAYS": "market"}
else:
    import donnees_sql  # requêtes dans sandbox/sql/, paramètres dans donnees_sql.PARAMS
    importlib.reload(donnees_sql)
    tables, mapping, reglages = donnees_sql.charger()

BY = reglages["BY"]                    # colonne de comparaison des KPI « par groupe »
COMPARE_A = reglages["COMPARE_A"]      # valeur comparée au reste (tev_compare)
DIVEIN_BY = reglages["DIVEIN_BY"]      # colonne de la cible du dive-in
DIVEIN_TARGET = reglages["DIVEIN_TARGET"]
PERIMETRE = reglages["PERIMETRE"]      # périmètre du bilan analyse_package
WITHIN = reglages["WITHIN"]
PAYS = reglages["PAYS"]                # colonne pays (COUNTRY_C en Oracle)

q = QualityKPI(**tables, mapping=mapping)
print("Réglages :", reglages)
print("KPI calculables avec ces tables :", len(q.available), "/", len(QualityKPI.catalog()))
apercu_donnees(q)

# %% [markdown]
# ## 1. Socle

# %% Taux de retour (ppm) — contrôle à la main
res = tester(q, "ppm", controle=ctrl_ppm_production)

# %% Taux de retour par groupe
res = tester(q, "ppm", by=BY)

# %% Taux de retour par groupe et par mois
res = tester(q, "ppm", by=BY, period="M")

# %% Coût de non-qualité (% du CA) — contrôle à la main
res = tester(q, "cost_of_poor_quality", controle=ctrl_cout)

# %% Délai de clôture — contrôle à la main
res = tester(q, "closure_time", controle=ctrl_cloture)

# %% Délai de détection
res = tester(q, "detection_delay")

# %% Exposition latente
res = tester(q, "latent_exposure")

# %% Courbes par cohorte
res = tester(q, "cohort_curves")

# %% Projection à maturité
res = tester(q, "maturity_projection")

# %% [markdown]
# ## 2. Processus qualité

# %% Résolution causale
res = tester(q, "causal_resolution_rate")

# %% Taux NFF — contrôle à la main
res = tester(q, "nff_rate", controle=ctrl_nff)

# %% Récidive après action corrective (SOUDURE doit ressortir)
res = tester(q, "recurrence_rate")

# %% Délai de déploiement des actions
res = tester(q, "deployment_delay")

# %% Précision des alertes
res = tester(q, "alert_precision")

# %% [markdown]
# ## 3. Taux de retour ATB

# %% IQLE (ventes au dénominateur)
res = tester(q, "iqle", by=BY)

# %% IQLP (production au dénominateur)
res = tester(q, "iqle", by="site", exposure="production")

# %% Loi L
res = tester(q, "law_l", by=BY)

# %% TEV
res = tester(q, "tev")

# %% TEV avec détection de dérive
res = tester(q, "tev", drift=True)

# %% Exposition constante (paramètres par défaut : seuils jusqu'à 12 trimestres)
res = tester(q, "constant_exposure", exposure="production")

# %% Exposition constante limitée à 7 trimestres (36 mois d'historique seulement)
res = tester(q, "constant_exposure", exposure="production", exposures=[1, 3, 5, 7])

# %% Comparaison de deux TEV (COMPARE_A contre les autres)
res = tester(q, "tev_compare", by=BY, a=COMPARE_A)

# %% [markdown]
# ## 4. Détection d'anomalies

# %% Indice de silence (LATAM doit ressortir)
res = tester(q, "silence_index", by="market")

# %% Score de priorité
res = tester(q, "risk_priority")

# %% Concentration des causes
res = tester(q, "concentration")

# %% Funnel plot
res = tester(q, "funnel", by=BY)

# %% Effet mix / effet taux
res = tester(q, "mix_rate", by=BY)

# %% Rupture de production
res = tester(q, "production_changepoint")

# %% CUSUM
res = tester(q, "cusum", by=BY)

# %% Matrice d'anomalies
res = tester(q, "anomaly_matrix", rows=BY, cols=PAYS)

# %% Chain-ladder
res = tester(q, "chain_ladder")

# %% Émergence de codes défaut
res = tester(q, "defect_emergence")

# %% Saisonnalité
res = tester(q, "seasonality")

# %% [markdown]
# ## 5. Dive-in sur DIVEIN_TARGET (en synthétique : la machine M3 doit ressortir pour FR-CLF)

# %% Critères discriminants
res = tester(q, "criteria_screening", by=DIVEIN_BY, target=DIVEIN_TARGET)

# %% Strates influentes
res = tester(q, "influential_strata", by=DIVEIN_BY, target=DIVEIN_TARGET)

# %% Corrélations entre critères
res = tester(q, "criteria_correlation")

# %% Parcours des retours
res = tester(q, "returns_flow", by=DIVEIN_BY, target=DIVEIN_TARGET)

# %% [markdown]
# ## 6. Bilan d'analyse complet (analyse_package)

# %% Bilan sur le périmètre PERIMETRE
from qualikpi.report import analyse_package

rapport = analyse_package(q, perimeter=PERIMETRE, within=WITHIN)
print(rapport.headline)
display(rapport.summary())  # noqa: F821 (fourni par la fenêtre interactive)
if getattr(rapport, "errors", None):
    print("Analyses impossibles :", rapport.errors)
rapport.to_html(str(ICI / "bilan.html"))
print("Rapport HTML : sandbox/bilan.html (ouvre-le dans ton navigateur)")

# %% [markdown]
# ## 7. Fabrication : CGL, composants et matières (analyse_cgl)
# Nécessite les tables cgl_production (sql/prod_cgl.sql) et cgl_components (sql/cgl_composants.sql).

# %% KPI CGL un par un
if "cgl_production" in q.tables:
    res = tester(q, "cgl_completion", plant="MANUFACT_PLANT_C" if SOURCE == "oracle" else "site")
    if "production" in q.tables:
        res = tester(q, "cgl_production_check")
        res = tester(q, "cgl_production_check", by=["CAI", "PLANT_C"] if SOURCE == "oracle" else ["reference", "site"])
    if "cgl_components" in q.tables:
        res = tester(q, "cgl_materials", plant="MANUFACT_PLANT_C" if SOURCE == "oracle" else "site")
else:
    print("Tables CGL non chargées : section ignorée.")

# %% Bilan CGL sur le périmètre PERIMETRE
if "cgl_production" in q.tables:
    from qualikpi import analyse_cgl

    rapport_cgl = analyse_cgl(q, perimeter=PERIMETRE, plant="MANUFACT_PLANT_C" if SOURCE == "oracle" else "site")
    print(rapport_cgl.headline)
    display(rapport_cgl.summary())  # noqa: F821
    if rapport_cgl.errors:
        print("Analyses impossibles :", rapport_cgl.errors)
    rapport_cgl.to_html(str(ICI / "bilan_cgl.html"))
    print("Rapport HTML : sandbox/bilan_cgl.html")

# %% [markdown]
# ## Bilan de la session

# %% Récapitulatif
display(bilan())  # noqa: F821
