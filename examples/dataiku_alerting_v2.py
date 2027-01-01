"""Alerting v2 dans Dataiku : trois recettes Python à copier dans le projet.

Pré-requis : un code env avec qualikpi (pandas, numpy, scipy, python-dateutil ; oracledb inutile), une
connexion Oracle déclarée dans Dataiku (ici ORACLE_BI1_PROD), une connexion PostgreSQL pour les datasets.
Remplacer les noms ci-dessous par les vôtres.
"""

CONNEXION_ORACLE = "ORACLE_BI1_PROD"      # nom de la connexion Oracle dans Dataiku
SCHEMA = "BI1_DM"


# --------------------------------------------------------------------------- recette 1 (une fois) : paramètres
# Sortie : dataset alert_param_v2 (PostgreSQL). Reprend BI1_R_ALERT_PARAM de la production au format v2
# (méthode FIXE, mêmes seuils). Ensuite, modifier ce dataset (ou le remplacer par un dataset éditable) pour
# ajouter des lignes STAT, CUSUM, EMERGENCE…
def recette_parametres():
    import dataiku

    from qualikpi.alerting.dataiku_dss import SourceDataiku, parametres_v2_depuis_v1

    source = SourceDataiku(CONNEXION_ORACLE, schema=SCHEMA)
    dataiku.Dataset("alert_param_v2").write_with_schema(parametres_v2_depuis_v1(source))


# --------------------------------------------------------------------------- recette 2 (hebdo) : run v2
# Entrées : alert_param_v2, alert_scope_v2 (facultatif : choix des algorithmes, colonnes de
# alert_scope_v2), clusters (CAI, CLUSTER_RESULT).
# Sorties : alert_delta_n_v2, alert_rule_v2, alert_board_v2 (PostgreSQL), écrites en historique.
# Les 7 algorithmes tournent (Delta N, CSBO+, CUSUM, EMERGENCE, COHORTE, FUNNEL, PROJECTION) sauf ce que
# alert_scope_v2 coupe ; FUNNEL et PROJECTION lisent les ventes (BI1_F_SALES) par la même connexion Oracle.
def recette_run():
    from qualikpi.alerting.dataiku_dss import run_alert_dataiku

    run_alert_dataiku(
        connexion_oracle=CONNEXION_ORACLE, schema=SCHEMA,
        datasets={"parametres_v2": "alert_param_v2", "perimetres_v2": "alert_scope_v2", "clusters": "clusters"},
        sorties={"detail": "alert_delta_n_v2", "regles": "alert_rule_v2", "synthese": "alert_board_v2"},
        journal=True,                      # datasets alert_journal_*_v2 : page « Algorithmes d'alerte » de la webapp
        # dossier_rapport="ID_DU_DOSSIER", # dossier géré : alerting_v2_AAAAMMJJ.html (même contenu, hors webapp)
        # defauts={"DELTA_N": {"METHOD": "FIXE", "THRESHOLD": 5}},   # seuil fixe là où rien n'est paramétré
    )


# --------------------------------------------------------------------------- recette 3 : comparaison à la prod
# Rejoue la v2 aux dates des runs de production et compare au tableau de production (BI1_F_ALERT_BOARD lu dans
# Oracle). Sorties : alert_ecarts_v2 (une ligne par alerte et par jour, colonne ECART) et alert_rejeu_synthese.
def recette_comparaison():
    from qualikpi.alerting.dataiku_dss import rejouer_dataiku

    rejouer_dataiku(
        connexion_oracle=CONNEXION_ORACLE, schema=SCHEMA,
        jours="01/12/2026,08/12/2026,15/12/2026",
        datasets={"parametres_v2": "alert_param_v2", "perimetres_v2": "alert_scope_v2", "clusters": "clusters"},
        sorties={"ecarts": "alert_ecarts_v2", "synthese_rejeu": "alert_rejeu_synthese"},
    )


# --------------------------------------------------------------------------- recette 4 : v1 rejouée (contrôle)
# La v1 recalculée dans Dataiku doit redonner exactement les alertes de production de la date.
def recette_controle_v1():
    from qualikpi.alerting.dataiku_dss import rejouer_dataiku

    rejouer_dataiku(
        connexion_oracle=CONNEXION_ORACLE, schema=SCHEMA,
        jours="15/12/2026",
        version="v1", version_base="v1",
        sorties={"ecarts": "t1_ecarts", "synthese_rejeu": "t1_synthese"},
    )
