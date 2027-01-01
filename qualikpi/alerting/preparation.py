"""Mise en forme des retours lus pour les alertes, juste après la requête.

Reprise à l'identique de ce que faisait bibeye après ``read_returns_for_alerts`` :

- ``CREATION_DT`` est retirée (elle ne servait qu'au regroupement SQL) ;
- ``ajouter_type_de_vie``  : bibeye.utils.add_kind ;
- ``zone_diese_av_ag_gc``  : bibeye.utils.change_zgeo_av_ag_gc ;
- ``controler``            : bibeye.utils.sanity_check.

Noms de colonnes : ceux d'Oracle, sans renommage.
"""
from __future__ import annotations

import pandas as pd

#: types de vie : condition sur RETREAD_RANK (comparé à 0) et code écrit dans LIFE_TYPE
#: N = neuf (RETREAD_RANK = 0), R = rechapé (> 0), C = carcasse (>= 0 : tous les pneus)
TYPES_DE_VIE = [("=", "N"), (">", "R"), (">=", "C")]

#: lignes produit gardées pour les types de vie R et C (les autres n'ont pas de rechapage)
LIGNES_RECHAPAGE = ["PL", "AV"]

#: lignes produit dont la zone géographique est remplacée par « # » (zone non pertinente)
LIGNES_SANS_ZONE = ["AV", "AG", "GC"]


def ajouter_type_de_vie(retours: pd.DataFrame, type_de_vie: str) -> pd.DataFrame:
    """Ajoute LIFE_TYPE ; pour R et C, ne garde que les lignes produit PL et AV (bibeye : add_kind)."""
    retours["LIFE_TYPE"] = type_de_vie
    a_retirer = retours[(retours["LIFE_TYPE"] != "N") & ~retours["PRODUCT_LINE_TB"].isin(LIGNES_RECHAPAGE)]
    return retours.drop(a_retirer.index)


def zone_diese_av_ag_gc(retours: pd.DataFrame) -> pd.DataFrame:
    """Lignes produit AV, AG, GC : GEOGRAPHIC_AREA_C = '#' (bibeye : change_zgeo_av_ag_gc)."""
    retours.loc[retours["PRODUCT_LINE_TB"].isin(LIGNES_SANS_ZONE), "GEOGRAPHIC_AREA_C"] = "#"
    return retours


def controler(retours: pd.DataFrame) -> pd.DataFrame:
    """Colonnes « MONTH » et N_RETURNS : vides retirés, négatifs retirés, entiers (bibeye : sanity_check)."""
    colonnes = [c for c in retours.columns if ("MONTH" in c or "N_RETURNS" in c) and c != "RETURN_MONTH"]
    retours = retours.dropna(subset=colonnes)
    for c in colonnes:
        retours = retours.drop(retours[retours[c] < 0].index)
    for c in colonnes:
        retours[c] = retours[c].astype(int)
    return retours


def preparer_projection(retours: pd.DataFrame, type_de_vie: str) -> pd.DataFrame:
    """Retours agrégés de PROJECTION (sql/v2/retours_projection_v2.sql) : type de vie, zone « # », âges et
    nombres invalides retirés."""
    r = retours.copy()
    r.columns = r.columns.str.upper()
    r = ajouter_type_de_vie(r, type_de_vie)
    r = zone_diese_av_ag_gc(r)
    for c in ("AGE_AN", "YEAR_NUM", "N_RETURNS"):
        r[c] = pd.to_numeric(r[c], errors="coerce")
    r = r.dropna(subset=["AGE_AN", "YEAR_NUM", "N_RETURNS"])
    r = r[(r["AGE_AN"] >= 0) & (r["N_RETURNS"] > 0)]
    r[["AGE_AN", "YEAR_NUM"]] = r[["AGE_AN", "YEAR_NUM"]].astype(int)
    return r


def preparer_usine(retours: pd.DataFrame) -> pd.DataFrame:
    """Retours agrégés par usine (sql/v2/retours_usine_v2.sql) : vie N, codes nettoyés, nombres invalides retirés."""
    r = retours.copy()
    r.columns = r.columns.str.upper()
    if r.empty:
        return r
    r = r.assign(LIFE_TYPE="N")
    r["PLANT_C"] = r["PLANT_C"].astype("string").str.strip()
    for c in ("FAB_Q", "AGE_Q", "N_RETURNS", "N_CHARGES"):
        r[c] = pd.to_numeric(r[c], errors="coerce")
    r = r.dropna(subset=["CAI", "PLANT_C", "RD_DAMAGE_GROUP_C", "FAB_Q", "AGE_Q", "N_RETURNS"])
    r = r[(r["AGE_Q"] >= 0) & (r["N_RETURNS"] > 0) & (r["PLANT_C"] != "")]
    r[["FAB_Q", "AGE_Q"]] = r[["FAB_Q", "AGE_Q"]].astype(int)
    r["N_CHARGES"] = r["N_CHARGES"].fillna(0.0)
    return r


def preparer_retours(retours: pd.DataFrame, type_de_vie: str, garder_chargement: bool = False) -> pd.DataFrame:
    """Enchaîne les étapes de bibeye après la requête des retours (dans le même ordre).

    ``garder_chargement`` (v2) : garde CREATION_DT (CUSUM et EMERGENCE rangent les retours par mois de
    chargement) ; bibeye la retirait.
    """
    retours = retours.copy()
    retours.columns = retours.columns.str.upper()
    if not garder_chargement:
        retours = retours.drop(columns="CREATION_DT")
    retours = ajouter_type_de_vie(retours, type_de_vie)
    retours = zone_diese_av_ag_gc(retours)
    return controler(retours)
