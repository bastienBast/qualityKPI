"""Apprendre des actions passées : jeu d'observations, étiquette et exploration des variables (P0).

    from qualikpi.apprentissage import construire_observations, ajouter_etiquette, profil_variables

    obs, notes = construire_observations(retours, ventes, production, maille=("CAI", "GEOGRAPHIC_AREA_C",
                                         "RD_DAMAGE_GROUP_C"), debut="2018-01", fin="2026-11")
    profil_variables(obs, maille)                     # remplissage, stabilité : variables exploitables
    obs, notes = ajouter_etiquette(obs, actions, horizon=6)
    pouvoir_predictif(obs, "action", maille)          # variables les plus liées aux actions

Règle : à chaque date d'observation, seulement ce qui était connu (retours saisis, ventes publiées). Le script
``sandbox/exploration_ml.py`` enchaîne tout sur les tables de la recette ou de Dataiku.
"""
from .etiquettes import ajouter_etiquette
from .exploration import paires_correlees, pouvoir_predictif, profil_variables, variables
from .observations import (MAILLE_DEFAUT, Colonnes, construire_observations, delais_de_saisie,
                           observations_du_mois, preparer)

__all__ = ["construire_observations", "observations_du_mois", "preparer", "Colonnes", "MAILLE_DEFAUT",
           "delais_de_saisie", "ajouter_etiquette", "profil_variables", "paires_correlees", "pouvoir_predictif",
           "variables"]
