# %% [markdown]
# # Exploration : variables de l'algorithme d'alerte appris sur les actions (P0)
#
# Une observation = un périmètre (CAI × zone × RD par défaut) à une fin de mois, avec **seulement ce qui était
# connu à cette date** : retours saisis (CREATION_DT), ventes et production publiées (un mois de décalage).
#
# Cellules `# %%` : s'exécute cellule par cellule dans VS Code (« Run Cell ») ou en entier :
#
#     python exploration_ml.py              # tables de la recette (requêtes de sql/, cache)
#     python exploration_ml.py --exemple    # données inventées, avec une dérive et des actions connues
#
# Dans Dataiku : notebook Python (code env avec qualikpi ≥ 0.21.0 et pyarrow), copier tout le fichier, remplir
# DATASETS_DATAIKU (noms des datasets retours, ventes, production : mêmes colonnes Oracle que sql/, CREATION_DT
# comprise) et DOSSIER_DATAIKU (dossier géré qui reçoit les résultats). Le script lit alors les datasets au lieu
# des requêtes de sql/.
#
# Résultats dans `sandbox/exploration_ml/` (ignoré par git : données internes), ou dans le dossier géré.

# %% Réglages
import pathlib
import sys
import time

import pandas as pd

ICI = pathlib.Path(__file__).resolve().parent if "__file__" in globals() else pathlib.Path.cwd()
sys.path.insert(0, str(ICI.parent))
sys.path.insert(0, str(ICI))

from qualikpi.apprentissage import (Colonnes, ajouter_etiquette, cible_hausse_iqle, construire_observations,
                                    delais_de_saisie, entrainer, paires_correlees, pouvoir_predictif,
                                    profil_variables, rapport_html)

#: Périmètre d'une observation. Trop fin (peu de retours par CAI) : remplacer CAI par SCULPTURE_C.
MAILLE = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C"]

#: Attributs des retours à explorer. None = presque tous : toutes les colonnes de texte de la requête des retours,
#: sauf la maille, les dates et les quantités. Pour en ajouter : les ajouter dans sql/retours.sql (et ici si la
#: liste est donnée). Un attribut qui n'a qu'une valeur par périmètre (sculpture, catégorie) devient une variable
#: fixe (fix_*), les autres une part des retours par modalité (part_*, evol_*).
ATTRIBUTS = None

#: Modalités suivies par attribut (les plus fréquentes)
TOP_MODALITES = 5

#: Dates d'observation (fins de mois). None : les 8 dernières années (3 ans d'historique chargés avant)
DEBUT, FIN = None, None

#: Minimum de retours connus sur les 12 derniers mois pour garder une observation
MIN_RETOURS = 3

#: Un mois de décalage : les ventes du mois M sont connues en M + 1
DELAI_VENTES, DELAI_PRODUCTION = 1, 1

#: Date de saisie : CREATION_DT. None si elle ne suit pas la date de retour (données de test insérées d'un coup,
#: reprise massive) : voir le tableau des délais de saisie ci-dessous avant de décider.
DATE_SAISIE = "CREATION_DT"

#: Niveau du dessus pour la position relative (IQLE du périmètre ÷ IQLE au niveau de la sculpture)
NIVEAUX_RELATIFS = ("SCULPTURE_C",)

#: Base d'actions (quand elle sera là) : fichier CSV avec une date de début et des colonnes de périmètre aux noms
#: des observations (CAI, GEOGRAPHIC_AREA_C, RD_DAMAGE_GROUP_C, SCULPTURE_C… ; vide = toutes les valeurs).
ACTIONS_CSV = None
DATE_ACTION = "START_DT"
HORIZON_MOIS = 6

#: Sans base d'actions : cible provisoire « l'IQLE aura augmenté de HAUSSE dans HORIZON_MOIS mois », sur les
#: périmètres d'au moins MIN_RETOURS_CIBLE retours sur 12 mois (en dessous, le taux est trop instable)
HAUSSE, MIN_RETOURS_CIBLE = 0.5, 10

#: Modèle : "sklearn" (toujours disponible) ou "lightgbm" (s'il est dans le code env). None : pas de modèle
MOTEUR = "sklearn"

#: Variables écartées du modèle (noms ou préfixes avec *). Volumes absolus et attributs fixes laissent le modèle
#: reconnaître un périmètre (« ce CAI a déjà eu des actions ») au lieu d'apprendre ce qui annonce une dérive.
#: [] pour tout garder et comparer.
VARIABLES_EXCLUES = ["vol_12m", "vol_36m", "fix_*"]

#: Dataiku : noms des datasets (None : pas dans Dataiku, requêtes de sql/) et dossier géré des résultats
DATASETS_DATAIKU = None        # ex. {"retours": "QTB_RETOURS", "ventes": "QTB_VENTES", "production": "QTB_PROD"}
DOSSIER_DATAIKU = None         # ex. "exploration_ml" (nom ou identifiant du dossier géré)
ACTIONS_DATAIKU = None         # dataset de la base d'actions, quand elle sera là

SORTIE = ICI / "exploration_ml"
EXEMPLE = "--exemple" in sys.argv

# %% Données
if EXEMPLE:
    from qualikpi.apprentissage.exemple import exemple

    e = exemple(n_cai=150, derives_en_plus=40, action_sculpture=False)
    MIN_RETOURS_CIBLE = 5
    retours, ventes, production, actions = e["retours"], e["ventes"], e["production"], e["actions"]
    print(f"Données inventées. Dérive : {e['derive']}")
elif DATASETS_DATAIKU:
    import dataiku

    def lire(nom):
        return dataiku.Dataset(nom).get_dataframe() if nom else None

    retours = lire(DATASETS_DATAIKU["retours"])
    ventes, production = lire(DATASETS_DATAIKU.get("ventes")), lire(DATASETS_DATAIKU.get("production"))
    actions = lire(ACTIONS_DATAIKU)
    if actions is not None:
        actions[DATE_ACTION] = pd.to_datetime(actions[DATE_ACTION], errors="coerce")
else:
    import donnees_sql

    tables, _, _ = donnees_sql.charger()
    retours, ventes, production = tables["returns"], tables.get("sales"), tables.get("production")
    actions = pd.read_csv(ACTIONS_CSV, parse_dates=[DATE_ACTION], dtype=str) if ACTIONS_CSV else None
print(f"Retours : {len(retours):,} · ventes : {0 if ventes is None else len(ventes):,} · production : "
      f"{0 if production is None else len(production):,}".replace(",", " "))
SORTIE.mkdir(exist_ok=True)


def enregistrer(df: pd.DataFrame, nom: str) -> None:
    """Résultat dans sandbox/exploration_ml/ et, dans Dataiku, dans le dossier géré."""
    chemin = SORTIE / nom
    if nom.endswith(".parquet"):
        df.to_parquet(chemin, index=False)
    else:
        df.to_csv(chemin, index=False, sep=";", decimal=",", encoding="utf-8-sig")
    if DOSSIER_DATAIKU:
        import dataiku

        dataiku.Folder(DOSSIER_DATAIKU).upload_file(nom, str(chemin))
    print(f"→ {nom}")

# %% Délais de saisie : un retour est-il saisi longtemps après sa date de retour ?
delais = delais_de_saisie(retours)
print(delais.to_string(index=False) if len(delais) else "Pas de colonne CREATION_DT dans les retours.")
if len(delais) and (delais["mediane"] > 365).any():
    print("⚠️ Médiane de saisie au-delà d'un an sur certaines années : CREATION_DT ressemble à une date de "
          "chargement. Mettre DATE_SAISIE = None (données de test) ou vérifier la reprise.")

# %% Observations
cols = Colonnes(date_saisie=DATE_SAISIE)
t0 = time.time()


def avancement(fait, total):
    """Une ligne par trimestre calculé : mois faits, temps écoulé, temps restant estimé."""
    if fait % 3 == 0 or fait == total:
        ecoule = time.time() - t0
        reste = ecoule / fait * (total - fait)
        barre = "█" * int(30 * fait / total) + "·" * (30 - int(30 * fait / total))
        print(f"  {barre} {fait}/{total} mois · {ecoule:.0f} s écoulées · reste ≈ {reste:.0f} s", flush=True)


obs, notes = construire_observations(retours, ventes, production, maille=MAILLE, debut=DEBUT, fin=FIN,
                                     attributs=ATTRIBUTS, min_retours=MIN_RETOURS, delai_ventes=DELAI_VENTES,
                                     delai_production=DELAI_PRODUCTION, top_modalites=TOP_MODALITES,
                                     niveaux_relatifs=NIVEAUX_RELATIFS, cols=cols, progression=avancement)
for n in notes:
    print("·", n)
print(f"{obs.shape[0]:,} lignes × {obs.shape[1]} colonnes".replace(",", " "))
enregistrer(obs, "observations.parquet")

# %% Combien de périmètres par date ? (trop peu : maille trop fine, passer à la sculpture)
par_mois = obs.groupby("date_observation").size()
print(par_mois.describe().round(0).to_string())

# %% Profil des variables : remplissage, stabilité dans le temps
profil = profil_variables(obs, MAILLE)
enregistrer(profil, "profil_variables.csv")
print(profil.groupby("famille").agg(variables=("variable", "size"), remplissage=("remplissage", "median"))
      .to_string())
print("\nÀ regarder :")
print(profil[profil["avis"] != ""][["variable", "remplissage", "distinctes", "psi_stabilite", "avis"]]
      .to_string(index=False))

# %% Variables redondantes (|corrélation de Spearman| ≥ 0,95)
paires = paires_correlees(obs, MAILLE)
enregistrer(paires, "paires_correlees.csv")
print(paires.head(30).to_string(index=False))

# %% Cible : les actions si la base est là, sinon la cible provisoire (hausse de l'IQLE)
if actions is not None:
    etiq, notes_e = ajouter_etiquette(obs, actions, horizon=HORIZON_MOIS, date_debut=DATE_ACTION)
    CIBLE = "action"
else:
    etiq, notes_e = cible_hausse_iqle(obs, MAILLE, horizon=HORIZON_MOIS, hausse=HAUSSE,
                                      min_retours=MIN_RETOURS_CIBLE)
    CIBLE = "hausse_iqle"
notes += notes_e
for n in notes_e:
    print("·", n)
etiquetees = etiq[etiq[CIBLE].notna()]

# %% Pouvoir prédictif de chaque variable seule
pp = pouvoir_predictif(etiquetees, CIBLE, MAILLE)
enregistrer(pp, "pouvoir_predictif.csv")
print(pp.head(25)[["variable", "auc", "auc_meme_mois", "sens", "renseignee"]].to_string(index=False))

# %% Modèle : découpé dans le temps, importance par permutation, SHAP
modele = None
if MOTEUR:
    t0 = time.time()
    try:
        modele = entrainer(etiq, CIBLE, MAILLE, moteur=MOTEUR, ecart=HORIZON_MOIS, exclure=VARIABLES_EXCLUES)
    except (ValueError, ImportError) as exc:
        print(f"Modèle non entraîné : {exc}")
if modele is not None:
    for n in modele["notes"]:
        print("·", n)
    mm = modele["mesures"]
    print(f"AUC test {mm['auc']:.3f} · PR-AUC {mm['pr_auc']:.3f} (hasard {mm['taux_positifs_test']:.3f}) · "
          f"précision des 5 % les plus probables {mm['precision_top_5pct']:.0%} · {time.time() - t0:.0f} s")
    enregistrer(modele["importance"], "importance_variables.csv")
    enregistrer(modele["test"], "predictions_test.csv")
    if modele["shap"] is not None:
        enregistrer(modele["shap"]["moyenne_abs"].rename("shap_moyen_abs").reset_index()
                    .rename(columns={"index": "variable"}), "shap_moyen.csv")
    print(modele["importance"].head(15).to_string(index=False))

# %% Rapport HTML : tous les graphiques dans un fichier
page = rapport_html(obs, MAILLE, profil, paires, modele=modele, predictif=pp, notes=notes)
(SORTIE / "rapport_exploration.html").write_text(page, encoding="utf-8")
if DOSSIER_DATAIKU:
    import dataiku

    dataiku.Folder(DOSSIER_DATAIKU).upload_file("rapport_exploration.html", str(SORTIE / "rapport_exploration.html"))
print("→ rapport_exploration.html : à ouvrir dans le navigateur")
if actions is not None:
    enregistrer(etiq, "observations_etiquetees.parquet")
