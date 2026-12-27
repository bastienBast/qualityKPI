"""Indicateurs et séries agrégées sur les tables de recette (retours, ventes, production).

Tout est calculé en SQL dans Oracle (agrégations), seuls les résultats agrégés remontent : on peut
explorer les 400 000 retours sans les charger. Les noms de colonnes sont contrôlés contre la
structure réelle de la table, les valeurs de filtre passent en variables liées.

Utilisé par l'onglet « Explorer » de app_donnees_test.py.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

import oracle
from donnees_test import metadonnees, source_sql

#: Libellé utilisé pour sélectionner les cellules vides dans un filtre
VIDE = "(vide)"

#: Pour chaque table : expression de quantité et axes de temps possibles (expression SQL d'un mois)
CONFIG = {
    "retours": {
        "quantite": "t.ITEM_NB",
        "axes": {
            "Date de retour": ("TRUNC(t.RETURN_DT, 'MM')", "t.RETURN_DT IS NOT NULL"),
            "Mois de fabrication": (
                "TO_DATE(TO_CHAR(t.MANUFACT_YEAR_MONTH), 'YYYYMM')",
                "t.MANUFACT_YEAR_MONTH BETWEEN 199001 AND TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM')) "
                "AND MOD(t.MANUFACT_YEAR_MONTH, 100) BETWEEN 1 AND 12"),
        },
    },
    "ventes": {
        "quantite": "(NVL(t.SALES_FIRST_USE_QT, 0) + NVL(t.SALES_REPLACE_QT, 0) + NVL(t.SALES_PROVISIONING_QT, 0))",
        "axes": {"Mois de vente": (
            "TO_DATE(TO_CHAR(t.YEAR_MONTH), 'YYYYMM')",
            "t.YEAR_MONTH BETWEEN 199001 AND TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM')) "
            "AND MOD(t.YEAR_MONTH, 100) BETWEEN 1 AND 12")},
    },
    "production": {
        "quantite": "(NVL(t.RUNNING_PROD_QT, 0) + NVL(t.INDUS_TESTING_PROD_QT, 0))",
        "axes": {"Mois de fabrication": (
            "TO_DATE(TO_CHAR(t.YEAR_MONTH), 'YYYYMM')",
            "t.YEAR_MONTH BETWEEN 199001 AND TO_NUMBER(TO_CHAR(SYSDATE, 'YYYYMM')) "
            "AND MOD(t.YEAR_MONTH, 100) BETWEEN 1 AND 12")},
    },
}

_COLONNES: dict[str, set] = {}


def colonnes(table: str) -> list[str]:
    """Colonnes réelles de la table (dans l'ordre de la table)."""
    meta = metadonnees(table)
    _COLONNES[table] = set(meta["colonnes"]["COLUMN_NAME"])
    return meta["colonnes"]["COLUMN_NAME"].tolist()


def _verifier(table: str, col: str) -> str:
    if table not in _COLONNES:
        colonnes(table)
    if col not in _COLONNES[table]:
        raise ValueError(f"Colonne inconnue dans {table} : {col}")
    return f"t.{col}"


def _expr_colonne(table: str, col: str) -> str:
    """Valeur d'une colonne en texte (pour grouper / filtrer de la même façon quel que soit son type)."""
    c = _verifier(table, col)
    return f"TRIM(TO_CHAR({c}))"


def clause_where(table: str, filtres: dict[str, list[str]], axe: str,
                 debut: dt.date | None, fin: dt.date | None) -> tuple[str, dict]:
    """WHERE commun à toutes les requêtes : validité de l'axe de temps, période et filtres."""
    expr_mois, validite = CONFIG[table]["axes"][axe]
    conditions, params = [validite], {}
    if debut:
        conditions.append(f"{expr_mois} >= :debut")
        params["debut"] = dt.datetime(debut.year, debut.month, 1)
    if fin:
        conditions.append(f"{expr_mois} <= :fin")
        params["fin"] = dt.datetime(fin.year, fin.month, 1)
    for i, (col, valeurs) in enumerate(filtres.items()):
        if not valeurs:
            continue
        expr = _expr_colonne(table, col)
        morceaux = []
        pleines = [v for v in valeurs if v != VIDE]
        if pleines:
            noms = [f":f{i}_{j}" for j in range(len(pleines))]
            morceaux.append(f"{expr} IN ({', '.join(noms)})")
            params.update({n[1:]: v for n, v in zip(noms, pleines)})
        if VIDE in valeurs:
            morceaux.append(f"{expr} IS NULL")
        conditions.append("(" + " OR ".join(morceaux) + ")")
    return " WHERE " + " AND ".join(conditions), params


def valeurs_distinctes(table: str, col: str, limite: int = 300) -> pd.DataFrame:
    """Valeurs d'une colonne, les plus fréquentes d'abord (pour remplir les filtres)."""
    expr = _expr_colonne(table, col)
    q = CONFIG[table]["quantite"]
    sql = (f"SELECT {expr} AS valeur, SUM({q}) AS quantite, COUNT(*) AS lignes FROM {source_sql(table)} t "
           f"GROUP BY {expr} ORDER BY 2 DESC NULLS LAST FETCH FIRST {int(limite)} ROWS ONLY")
    df = oracle.read_sql(sql)
    df["VALEUR"] = df["VALEUR"].fillna(VIDE)
    return df


def resume(table: str, filtres: dict, axe: str, debut=None, fin=None) -> tuple[dict, str]:
    """Indicateurs globaux du périmètre filtré."""
    where, params = clause_where(table, filtres, axe, debut, fin)
    expr_mois = CONFIG[table]["axes"][axe][0]
    q = CONFIG[table]["quantite"]
    sql = (f"SELECT COUNT(*) AS lignes, SUM({q}) AS quantite, COUNT(DISTINCT TRIM(t.CAI)) AS cai, "
           f"MIN({expr_mois}) AS premier_mois, MAX({expr_mois}) AS dernier_mois "
           f"FROM {source_sql(table)} t{where}")
    ligne = oracle.read_sql(sql, params).iloc[0]
    return {k.lower(): ligne[k] for k in ligne.index}, sql


def top_valeurs(table: str, col: str, filtres: dict, axe: str, debut=None, fin=None,
                limite: int = 20) -> tuple[pd.DataFrame, str]:
    """Quantité et nombre de lignes par valeur d'une colonne, sur le périmètre filtré."""
    where, params = clause_where(table, filtres, axe, debut, fin)
    expr = _expr_colonne(table, col)
    q = CONFIG[table]["quantite"]
    sql = (f"SELECT {expr} AS valeur, SUM({q}) AS quantite, COUNT(*) AS lignes, "
           f"COUNT(DISTINCT TRIM(t.CAI)) AS cai FROM {source_sql(table)} t{where} "
           f"GROUP BY {expr} ORDER BY 2 DESC NULLS LAST FETCH FIRST {int(limite)} ROWS ONLY")
    df = oracle.read_sql(sql, params)
    df["VALEUR"] = df["VALEUR"].fillna(VIDE)
    total = resume(table, filtres, axe, debut, fin)[0]["quantite"] or 0
    df["PART_%"] = (df["QUANTITE"] / total * 100).round(1) if total else None
    return df, sql


def serie_mensuelle(table: str, filtres: dict, axe: str, debut=None, fin=None, groupe: str | None = None,
                    top: int = 8) -> tuple[pd.DataFrame, str]:
    """Quantité par mois (index = mois), une colonne par valeur de `groupe` (les `top` premières + Autres)."""
    where, params = clause_where(table, filtres, axe, debut, fin)
    expr_mois = CONFIG[table]["axes"][axe][0]
    q = CONFIG[table]["quantite"]
    sql_total = (f"SELECT {expr_mois} AS mois, SUM({q}) AS quantite FROM {source_sql(table)} t{where} "
                 f"GROUP BY {expr_mois} ORDER BY 1")
    total = oracle.read_sql(sql_total, params)
    if total.empty:
        return pd.DataFrame(), sql_total
    total["MOIS"] = pd.to_datetime(total["MOIS"])
    serie = total.set_index("MOIS")["QUANTITE"].astype(float).rename("Total").to_frame()
    if not groupe:
        return serie, sql_total

    valeurs = top_valeurs(table, groupe, filtres, axe, debut, fin, limite=top)[0]["VALEUR"].tolist()
    expr = _expr_colonne(table, groupe)
    cas = " ".join(f"WHEN {expr} = :g{i} THEN :g{i}" for i, v in enumerate(valeurs) if v != VIDE)
    if VIDE in valeurs:
        cas += f" WHEN {expr} IS NULL THEN '{VIDE}'"
    params_g = dict(params, **{f"g{i}": v for i, v in enumerate(valeurs) if v != VIDE})
    # sous-requête : Oracle refuse parfois un GROUP BY sur une expression qui contient des variables liées
    sql = (f"SELECT mois, groupe, SUM(quantite) AS quantite FROM ("
           f"SELECT {expr_mois} AS mois, CASE {cas} ELSE 'Autres' END AS groupe, {q} AS quantite "
           f"FROM {source_sql(table)} t{where}) GROUP BY mois, groupe ORDER BY 1")
    df = oracle.read_sql(sql, params_g)
    df["MOIS"] = pd.to_datetime(df["MOIS"])
    large = df.pivot_table(index="MOIS", columns="GROUPE", values="QUANTITE", aggfunc="sum").fillna(0)
    ordre = [v for v in valeurs if v in large.columns] + (["Autres"] if "Autres" in large.columns else [])
    return large[ordre], sql
