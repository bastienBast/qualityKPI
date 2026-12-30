"""Apprendre des actions passées : jeu d'observations, étiquette et exploration des variables (P0).

    from qualikpi.apprentissage import construire_observations, ajouter_etiquette, profil_variables

    obs, notes = construire_observations(retours, ventes, production, maille=("CAI", "GEOGRAPHIC_AREA_C",
                                         "RD_DAMAGE_GROUP_C"), debut="2018-01", fin="2026-11")
    profil_variables(obs, maille)                     # remplissage, stabilité : variables exploitables
    obs, notes = ajouter_etiquette(obs, actions, horizon=6)
    pouvoir_predictif(obs, "action", maille)          # variables les plus liées aux actions
    modele = entrainer(obs, "action", maille)         # découpé dans le temps ; importance, SHAP
    open("rapport.html", "w").write(rapport_html(obs, maille, profil, modele=modele))

Sans base d'actions, cible provisoire : ``cible_hausse_iqle`` (IQLE + 50 % dans 6 mois).

Règle : à chaque date d'observation, seulement ce qui était connu (retours saisis, ventes publiées). Le script
``sandbox/exploration_ml.py`` enchaîne tout sur les tables de la recette ou de Dataiku.
"""
from .etiquettes import ajouter_etiquette
from .exploration import paires_correlees, pouvoir_predictif, profil_variables, variables
from .modele import cible_hausse_iqle, entrainer
from .observations import (MAILLE_DEFAUT, Colonnes, construire_observations, delais_de_saisie,
                           observations_du_mois, preparer)

__all__ = ["construire_observations", "observations_du_mois", "preparer", "Colonnes", "MAILLE_DEFAUT",
           "delais_de_saisie", "ajouter_etiquette", "profil_variables", "paires_correlees", "pouvoir_predictif",
           "variables", "cible_hausse_iqle", "entrainer", "rapport_html"]


def rapport_html(*args, **kwargs):
    """Voir :func:`qualikpi.apprentissage.rapport.rapport_html` (Plotly importé seulement ici)."""
    from .rapport import rapport_html as _r

    return _r(*args, **kwargs)
