"""Alerte Delta N : un CAI a plus de retours d'un groupe de dommage que sa catégorie ne le laisse attendre.

Reprise à l'identique de bibeye.alert_deltan (version master), avec les noms de colonnes Oracle :

=====================  =================================
bibeye                 Oracle (ici)
=====================  =================================
ZGEO                   GEOGRAPHIC_AREA_C
CATEG                  CATEGORY_TB
ARD                    ARD_DAMAGE_GROUP_C
GRD                    RD_DAMAGE_GROUP_C
LP                     PRODUCT_LINE_TB
KIND                   LIFE_TYPE
AAFAB                  YEAR_NUM
AGE                    AGE_MONTH
AGE_CLASS              FAMILY_AGE (nom de la colonne écrite dans BI1_F_ALERT_DELTA_N)
=====================  =================================

Calcul
    1. Sur les 6 derniers trimestres (depuis la date du dernier retour, sur RETURN_DT), par zone × catégorie ×
       ligne produit × type de vie × classe d'âge : part de chaque groupe de dommage dans la catégorie ;
       retours attendus du CAI = cette part × retours du CAI ; ``DELTA_N`` = observés − attendus, mis à 0
       sous le seuil.
    2. Sur le dernier mois (depuis la date de chargement, sur CREATION_DT) : retours du CAI par groupe de
       dommage (``RD_CAI``).
    3. Alerte si ``DELTA_N`` > seuil ET ``RD_CAI`` > seuil. Seuil : THRESHOLD_DELTAN de BI1_R_ALERT_PARAM
       (ligne produit × ARD × zone × type de vie), sinon ``seuil_delta_n`` (5).
    4. Une alerte déjà levée le même mois calendaire (même CAI × zone × groupe de dommage × type de vie,
       DELTA_N non nul dans BI1_F_ALERT_BOARD) n'est pas relevée.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from .preparation import TYPES_DE_VIE

#: classes d'âge (mois) -> libellé écrit dans FAMILY_AGE
CLASSES_AGE = {"0-1": [0, 12], "1-3": [12, 36], "3-5": [36, 60], "5-+": [60, np.inf]}

#: exclusions communes à toutes les lectures de retours (bibeye : @exam_type, @claim_type)
EXCLUSIONS = {"examen_exclu": "2", "reclamation_exclue": "DTC7"}

#: colonnes des seuils (bibeye : ZGEO, ARD, LP, KIND)
CLES_SEUILS = ["PRODUCT_LINE_TB", "GEOGRAPHIC_AREA_C", "ARD_DAMAGE_GROUP_C", "LIFE_TYPE"]


def lire_retours_tous_types(source, conditions: dict) -> pd.DataFrame:
    """Retours des trois types de vie (N, R, C) mis bout à bout (bibeye : boucle sur TB_CASE_DICT)."""
    return pd.concat([source.retours_alertes(dict(conditions, rang_rechapage=op), type_de_vie=vie)
                      for op, vie in TYPES_DE_VIE], ignore_index=True)


def _classe_age(age) -> str:
    return [k for k, v in CLASSES_AGE.items() if np.logical_and(age >= v[0], age < v[1])][0]


def calculer_delta_n(retours: pd.DataFrame, seuil_delta_n: float, parametres: pd.DataFrame,
                     dernier_mois: bool) -> pd.DataFrame:
    """bibeye : compute_delta_n. ``dernier_mois`` False = 6 derniers trimestres, True = dernier mois."""
    retours = retours.dropna().copy()

    if not dernier_mois:
        retours["FAMILY_AGE"] = retours["AGE_MONTH"].apply(_classe_age)
        retours = retours.drop(columns="AGE_MONTH")

        retours["ZZ_CATEG"] = retours.groupby(
            by=["GEOGRAPHIC_AREA_C", "CATEGORY_TB", "PRODUCT_LINE_TB", "LIFE_TYPE", "FAMILY_AGE"]
        )["N_RETURNS"].transform("sum")
        retours["RD_CATEG"] = retours.groupby(
            by=["GEOGRAPHIC_AREA_C", "CATEGORY_TB", "PRODUCT_LINE_TB", "LIFE_TYPE", "FAMILY_AGE",
                "RD_DAMAGE_GROUP_C"]
        )["N_RETURNS"].transform("sum")
        retours["%_RD_CATEG"] = retours["RD_CATEG"] / retours["ZZ_CATEG"]
        retours["ZZ_CAI"] = retours.groupby(
            by=["GEOGRAPHIC_AREA_C", "CAI", "CATEGORY_TB", "PRODUCT_LINE_TB", "LIFE_TYPE", "FAMILY_AGE"]
        )["N_RETURNS"].transform("sum")
        retours["RD_CAI"] = retours.groupby(
            by=["GEOGRAPHIC_AREA_C", "CAI", "CATEGORY_TB", "PRODUCT_LINE_TB", "LIFE_TYPE", "FAMILY_AGE",
                "RD_DAMAGE_GROUP_C"]
        )["N_RETURNS"].transform("sum")
        retours["EXP_RD_CAI"] = retours["%_RD_CATEG"] * retours["ZZ_CAI"]
        retours["DELTA_N"] = retours["RD_CAI"] - retours["EXP_RD_CAI"]

        for col in CLES_SEUILS:
            retours[col] = retours[col].astype(parametres[col].dtype)
        retours = retours.merge(parametres, how="left", on=CLES_SEUILS)
        retours["THRESHOLD_DELTAN"] = retours["THRESHOLD_DELTAN"].fillna(seuil_delta_n)
        retours.loc[retours["DELTA_N"] < retours["THRESHOLD_DELTAN"], "DELTA_N"] = 0

        retours = retours.drop(columns=["N_RETURNS", "YEAR_NUM", "ZZ_CATEG", "RD_CATEG", "%_RD_CATEG",
                                        "ZZ_CAI", "RD_CAI", "EXP_RD_CAI", "THRESHOLD_DELTAN"])
    else:
        retours["RD_CAI"] = retours.groupby(
            by=["GEOGRAPHIC_AREA_C", "CAI", "CATEGORY_TB", "PRODUCT_LINE_TB", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
        )["N_RETURNS"].transform("sum")
        retours = retours.drop(columns=["N_RETURNS", "YEAR_NUM", "AGE_MONTH"])

    return retours.drop_duplicates()


def filtrer_alertes_du_mois(alertes: pd.DataFrame, tableau: pd.DataFrame, colonne_alerte: str,
                            message: str, groupe_affichage: list | None = None) -> pd.DataFrame:
    """Retire les alertes déjà levées le même mois calendaire (bibeye : bloc « alert_board » des deux règles).

    ``colonne_alerte`` : DELTA_N ou CS — seules les lignes du tableau où elle est non nulle comptent.
    """
    if tableau.empty:
        return alertes
    cles = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
    tableau = tableau.rename(columns={"ALERT_DATE": "LAST_ALERT_DATE"})
    tableau["LAST_ALERT_DATE"] = pd.to_datetime(tableau["LAST_ALERT_DATE"])
    tableau = tableau[tableau[colonne_alerte] != 0]
    tableau = pd.merge(tableau, tableau.groupby(cles)["LAST_ALERT_DATE"].agg("max").reset_index(),
                       on=cles + ["LAST_ALERT_DATE"], how="inner")

    alertes = alertes.merge(tableau[["LAST_ALERT_DATE"] + cles], on=cles, how="left")
    alertes.loc[:, "TS_ALERT_DATE"] = pd.to_datetime(alertes["ALERT_DATE"], dayfirst=True)
    alertes["diff_date"] = (alertes["TS_ALERT_DATE"].dt.to_period("M")
                            - alertes["LAST_ALERT_DATE"].dt.to_period("M")
                            ).apply(lambda x: x.n if not pd.isnull(x) else np.nan)
    alertes["diff_date"] = alertes["diff_date"].fillna(2)

    recentes = alertes[alertes["diff_date"].astype(int) < 1]
    if not recentes.empty:
        print(message)
        apercu = recentes.drop(columns=["LAST_ALERT_DATE", "TS_ALERT_DATE", "diff_date"])
        if groupe_affichage:
            apercu = apercu.groupby(by=groupe_affichage).aggregate("sum").reset_index().drop(
                columns=["PRODUCT_LINE_TB"])
        print(apercu)
    alertes = alertes[alertes["diff_date"].astype(int) >= 1]
    return alertes.drop(columns=["TS_ALERT_DATE", "diff_date", "LAST_ALERT_DATE"])


def executer_delta_n(source, date_chargement=None, seuil_delta_n: float = 5,
                     date_alerte: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """bibeye : run_alert_delta_n. Renvoie (détail des alertes, tableau des alertes Delta N).

    ``date_alerte`` : ALERT_DATE au format JJ/MM/AAAA (défaut : aujourd'hui, comme bibeye).
    """
    print("# Alerte Delta N")
    parametres = source.parametres()
    parametres = parametres[CLES_SEUILS + ["THRESHOLD_DELTAN"]]

    dernier_retour = source.derniere_date_retour()
    debut = dernier_retour - relativedelta(months=3 * 6)
    conditions = {"retour_depuis": debut, **EXCLUSIONS}

    print("## Delta N sur les 6 derniers trimestres")
    six_trimestres = calculer_delta_n(lire_retours_tous_types(source, conditions), seuil_delta_n, parametres,
                                      dernier_mois=False)
    print(six_trimestres)
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()

    debut = pd.Timestamp(date_chargement) - relativedelta(months=1)
    conditions = {"chargement_depuis": debut, **EXCLUSIONS}

    print("## Retours du dernier mois")
    dernier_mois = calculer_delta_n(lire_retours_tous_types(source, conditions), seuil_delta_n, parametres,
                                    dernier_mois=True)
    print(dernier_mois)

    retours = pd.merge(dernier_mois, six_trimestres, how="left",
                       on=["CAI", "GEOGRAPHIC_AREA_C", "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "CATEGORY_TB",
                           "PRODUCT_LINE_TB", "LIFE_TYPE"]).dropna()

    print("## Recherche des alertes")
    for col in CLES_SEUILS:
        retours[col] = retours[col].astype(parametres[col].dtype)
    retours = retours.merge(parametres, how="left", on=CLES_SEUILS)
    retours["THRESHOLD_DELTAN"] = retours["THRESHOLD_DELTAN"].fillna(seuil_delta_n)

    retours["alert_6_q"] = retours["DELTA_N"] > retours["THRESHOLD_DELTAN"]
    retours = retours.drop(retours[retours["alert_6_q"] == False].index)  # noqa: E712
    retours["alert_1_m"] = retours["RD_CAI"] > retours["THRESHOLD_DELTAN"]
    retours = retours.drop(retours[retours["alert_1_m"] == False].index)  # noqa: E712

    detail = retours.drop(columns=["alert_1_m", "alert_6_q", "RD_CAI", "CATEGORY_TB", "ARD_DAMAGE_GROUP_C",
                                   "THRESHOLD_DELTAN"])
    detail["ALERT_DATE"] = date_alerte or time.strftime("%d/%m/%Y")

    groupe = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "PRODUCT_LINE_TB"]
    detail = filtrer_alertes_du_mois(detail, source.tableau_alertes(), "DELTA_N",
                                     "## Alertes déjà levées ce mois-ci : retirées", groupe_affichage=groupe)

    tableau = (detail.groupby(by=groupe).aggregate("sum").reset_index().drop(columns=["PRODUCT_LINE_TB"]))
    tableau = tableau.drop_duplicates()
    print(tableau)
    return detail, tableau
