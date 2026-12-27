"""Alerte CSBO+ : trop de retours Q, L ou Z (ARD 3, 4, 9) sur le dernier mois.

Reprise à l'identique de bibeye.alert_csbo (version master), avec les noms de colonnes Oracle
(correspondances : voir :mod:`qualikpi.alerting.delta_n`).

Calcul
    1. Retours chargés depuis un mois (CREATION_DT), MANIFESTATION_C dans Q, L, Z et ARD_DAMAGE_GROUP_C dans
       3, 4, 9, sans les examens de type 2 ni les réclamations DTC7.
    2. ``CS`` = somme des retours par CAI × zone × groupe de dommage × ligne produit × ARD × type de vie.
    3. Alerte si ``CS`` > THRESHOLD_CSBO de BI1_R_ALERT_PARAM (sinon ``seuil_csbo``, 5).
    4. Une alerte déjà levée le même mois calendaire (CS non nul dans BI1_F_ALERT_BOARD) n'est pas relevée.
"""
from __future__ import annotations

import time

import pandas as pd
from dateutil.relativedelta import relativedelta

from .delta_n import CLES_SEUILS, EXCLUSIONS, filtrer_alertes_du_mois, lire_retours_tous_types

MANIFESTATIONS = ["Q", "L", "Z"]
ARDS = ["3", "4", "9"]


def executer_csbo(source, date_chargement=None, seuil_csbo: float = 5, date_alerte: str | None = None,
                  limite_chargement=None) -> pd.DataFrame:
    """bibeye : run_alert_csbo. Renvoie le tableau des alertes CSBO+.

    ``limite_chargement`` : ne garder que les retours chargés jusqu'à cette date (bibeye : limit_creation_dt).
    """
    print("# Alerte CSBO+")
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    debut = pd.Timestamp(date_chargement) - relativedelta(months=1)

    conditions = {"chargement_depuis": debut, "manifestations": MANIFESTATIONS, "ards": ARDS, **EXCLUSIONS}
    if limite_chargement is not None and not pd.isnull(limite_chargement):
        conditions["chargement_jusqu_au"] = limite_chargement
    retours = lire_retours_tous_types(source, conditions)

    if retours.empty:
        return pd.DataFrame(columns=["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"])

    parametres = source.parametres()
    parametres = parametres[CLES_SEUILS + ["THRESHOLD_CSBO"]]

    cles = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "PRODUCT_LINE_TB", "ARD_DAMAGE_GROUP_C", "LIFE_TYPE"]
    alertes = retours.groupby(by=cles)["N_RETURNS"].aggregate("sum").to_frame().reset_index()
    alertes = alertes.rename(columns={"N_RETURNS": "CS"})
    for col in CLES_SEUILS:
        alertes[col] = alertes[col].astype(parametres[col].dtype)
    alertes = alertes.merge(parametres, how="left", on=CLES_SEUILS)
    alertes["THRESHOLD_CSBO"] = alertes["THRESHOLD_CSBO"].fillna(seuil_csbo)
    alertes = alertes.drop(alertes[alertes["CS"] <= alertes["THRESHOLD_CSBO"]].index)
    alertes = alertes.merge(retours, on=cles, how="inner")
    alertes = alertes.drop(columns=["N_RETURNS", "THRESHOLD_CSBO", "AGE_MONTH", "ARD_DAMAGE_GROUP_C",
                                    "PRODUCT_LINE_TB", "YEAR_NUM"])
    alertes = alertes.drop_duplicates()
    alertes["ALERT_DATE"] = date_alerte or time.strftime("%d/%m/%Y")

    alertes = filtrer_alertes_du_mois(alertes, source.tableau_alertes(), "CS",
                                      "## Alertes déjà levées ce mois-ci : retirées")
    alertes = alertes.drop_duplicates()
    print(alertes)
    return alertes
