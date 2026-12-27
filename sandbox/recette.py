"""Recette des KPI de la webapp ATB : qualikpi contre un calcul indépendant en SQL.

Pour chaque contrôle, le même périmètre (liste de CAI, période, trimestre de référence) est calculé
deux fois : par qualikpi, à partir des tables chargées par sql/retours.sql, ventes.sql, production.sql,
et directement dans Oracle par une requête de sandbox/sql/recette/. Les deux tableaux sont rapprochés
ligne à ligne.

Utilisé par l'onglet « Recette ATB » de app_banc.py ; utilisable seul dans un notebook :

    import recette
    rapport = recette.lancer(tables, ["753125", "552938"], "2025Q4", params_sql, oracle.read_sql)
"""
from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from qualikpi import QualityKPI

DOSSIER = pathlib.Path(__file__).parent / "sql" / "recette"
TOTAL = "TOTAL"


@dataclass
class Controle:
    """Résultat d'un contrôle : tableau rapproché, nombre d'écarts, requête et appel utilisés."""
    nom: str
    kpi: str
    appel: str
    sql: str
    params_sql: dict
    rapprochement: pd.DataFrame = field(default_factory=pd.DataFrame)
    lignes_lib: int = 0
    lignes_sql: int = 0
    ecarts: int = 0
    erreur: str | None = None
    colonnes: list[str] = field(default_factory=list)

    @property
    def statut(self) -> str:
        if self.erreur:
            return "❌ erreur"
        if self.lignes_lib == 0 and self.lignes_sql == 0:
            return "⚠️ vide"
        return "✅ identique" if self.ecarts == 0 else f"❌ {self.ecarts} écart(s)"


# ============================================================================ rapprochement
def rapprocher(lib: pd.DataFrame, sql: pd.DataFrame, cles: list[str], valeurs: list[str],
               tol_rel: float = 1e-9, tol_abs: float = 1e-6) -> tuple[pd.DataFrame, int]:
    """Jointure externe sur les clés ; pour chaque valeur, colonnes <v>_lib, <v>_sql et un indicateur d'écart.

    Deux vides sont égaux ; une ligne présente d'un seul côté est un écart.
    """
    m = lib[cles + valeurs].merge(sql[cles + valeurs], on=cles, how="outer", suffixes=("_lib", "_sql"),
                                  indicator=True)
    ecart_total = m["_merge"] != "both"
    for v in valeurs:
        a = pd.to_numeric(m[f"{v}_lib"], errors="coerce").astype(float)
        b = pd.to_numeric(m[f"{v}_sql"], errors="coerce").astype(float)
        deux_vides = a.isna() & b.isna()
        proches = np.isclose(a, b, rtol=tol_rel, atol=tol_abs)
        m[f"{v}_ok"] = deux_vides | proches
        ecart_total |= ~m[f"{v}_ok"]
    m["presence"] = m["_merge"].map({"both": "les deux", "left_only": "qualikpi seul", "right_only": "SQL seul"})
    m["ecart"] = ecart_total
    ordre = cles + ["presence", "ecart"] + [c for v in valeurs for c in (f"{v}_lib", f"{v}_sql", f"{v}_ok")]
    return m[ordre].sort_values(cles).reset_index(drop=True), int(ecart_total.sum())


def _params_utilises(sql: str, disponibles: dict) -> dict:
    sans_commentaires = re.sub(r"--[^\n]*", "", sql)
    noms = set(re.findall(r"(?<![:\w]):([a-zA-Z_]\w*)", sans_commentaires))
    manquants = noms - disponibles.keys()
    if manquants:
        raise KeyError(f"Paramètres manquants pour la requête : {sorted(manquants)}")
    return {k: disponibles[k] for k in noms}


def _sql(nom: str) -> str:
    return (DOSSIER / nom).read_text(encoding="utf-8")


def _executer(executer_sql, sql: str, params: dict) -> pd.DataFrame:
    """Exécute la requête (sans ses commentaires) et met les noms de colonnes en minuscules."""
    texte = "\n".join(re.sub(r"--.*$", "", l) for l in sql.splitlines()).strip()
    df = executer_sql(texte, params)
    df.columns = [c.lower() for c in df.columns]
    return df


# ============================================================================ contrôles
def _iqle(q, cais, ref, exposure, params, executer_sql) -> Controle:
    nom = "IQLE (ventes)" if exposure == "sales" else "IQLP (production)"
    appel = f"q.iqle(by='reference', ref_quarter={ref!r}, exposure={exposure!r})"
    sql = _sql("iqle.sql")
    p = _params_utilises(sql, {**params, "exposure": exposure})
    c = Controle(nom, "iqle", appel, sql, p)
    lib = q.iqle(by="reference", ref_quarter=ref, exposure=exposure).table
    lib = lib[lib["reference"] != TOTAL].rename(columns={"window": "fenetre", "sales": "ventes",
                                                       "sales_avg3": "moyenne_3", "returns": "retours"})
    res = _executer(executer_sql, sql, p)
    c.colonnes = ["ventes", "moyenne_3", "retours", "ppm"]
    c.rapprochement, c.ecarts = rapprocher(lib, res, ["reference", "fenetre"], c.colonnes)
    c.lignes_lib, c.lignes_sql = len(lib), len(res)
    return c


def _loi_l(q, cais, ref, exposure, params, executer_sql, seuil) -> Controle:
    appel = f"q.law_l(by='reference', ref_quarter={ref!r}, exposure={exposure!r}, sales_threshold={seuil})"
    sql = _sql("loi_l.sql")
    p = _params_utilises(sql, {**params, "exposure": exposure, "seuil_ventes": seuil})
    c = Controle(f"Loi L ({'ventes' if exposure == 'sales' else 'production'})", "law_l", appel, sql, p)
    lib = q.law_l(by="reference", ref_quarter=ref, exposure=exposure, sales_threshold=seuil).table
    lib = lib.rename(columns={"sales": "ventes", "returns": "retours", "rank": "rang"})
    lib["dans_perimetre"] = lib["in_scope"].astype(int)
    res = _executer(executer_sql, sql, p)
    c.colonnes = ["ventes", "retours", "ppm", "dans_perimetre", "distance", "fct_l", "rang"]
    c.rapprochement, c.ecarts = rapprocher(lib, res, ["reference"], c.colonnes)
    c.lignes_lib, c.lignes_sql = len(lib), len(res)
    return c


def _tev(q, cais, ref, exposure, params, executer_sql, extra_age) -> Controle:
    appel = f"q.tev(ref_quarter={ref!r}, exposure={exposure!r}, extra_age={extra_age})"
    sql = _sql("tev.sql")
    p = _params_utilises(sql, {**params, "exposure": exposure, "extra_age": extra_age})
    c = Controle(f"TEV ({'ventes' if exposure == 'sales' else 'production'})", "tev", appel, sql, p)
    lib = q.tev(ref_quarter=ref, exposure=exposure, extra_age=extra_age).table.rename(columns={
        "cohort_year": "annee_fab", "complete": "complet", "returns": "retours", "cum_returns": "retours_cumules",
        "exposure": "volume", "cum_ppm": "ppm_cumule"})
    lib["complet"] = lib["complet"].astype(int)
    res = _executer(executer_sql, sql, p)
    c.colonnes = ["complet", "retours", "retours_cumules", "volume", "ppm_cumule"]
    c.rapprochement, c.ecarts = rapprocher(lib, res, ["annee_fab", "age"], c.colonnes)
    c.lignes_lib, c.lignes_sql = len(lib), len(res)
    return c


def _expo(q, cais, ref, exposure, params, executer_sql, limites) -> Controle:
    appel = f"q.constant_exposure(ref_quarter={ref!r}, exposure={exposure!r}, exposures={list(limites)})"
    sql = _sql("expo_constante.sql")
    p = _params_utilises(sql, {**params, "exposure": exposure, "limites": ",".join(map(str, limites))})
    c = Controle(f"Exposition constante ({'ventes' if exposure == 'sales' else 'production'})",
                 "constant_exposure", appel, sql, p)
    lib = q.constant_exposure(ref_quarter=ref, exposure=exposure, exposures=list(limites)).table
    lib = lib.rename(columns={"exposure_limit": "seuil", "returns": "retours", "exposure": "volume"})
    lib["trimestre"] = pd.to_datetime(lib["period"]).dt.to_period("Q").astype(str)
    res = _executer(executer_sql, sql, p)
    c.colonnes = ["retours", "volume", "ppm"]
    c.rapprochement, c.ecarts = rapprocher(lib, res, ["trimestre", "seuil"], c.colonnes)
    c.lignes_lib, c.lignes_sql = len(lib), len(res)
    return c


def lancer(tables: dict, cais: list[str], ref_quarter: str, params_sql: dict, executer_sql,
           seuil_ventes: float = 1000, extra_age: int = 1, limites=(1, 3, 5, 7, 12),
           expositions=("sales", "production")) -> list[Controle]:
    """Lance tous les contrôles sur le périmètre `cais`.

    tables : tables chargées par donnees_sql (returns, sales, production) ; elles sont restreintes à `cais`.
    params_sql : paramètres des requêtes de chargement (date_debut, date_fin, ym_debut) : les requêtes de
    recette appliquent exactement le même périmètre.
    executer_sql : fonction (sql, params) -> DataFrame, par exemple oracle.read_sql.
    """
    cais = [str(c).strip() for c in cais]
    if not cais:
        raise ValueError("Choisis au moins un CAI.")
    perimetre = {n: t[t["reference"].isin(cais)] for n, t in tables.items() if "reference" in t.columns}
    perimetre = {n: t for n, t in perimetre.items() if not t.empty}
    if "returns" not in perimetre:
        raise ValueError("Aucun retour pour ces CAI dans les données chargées.")
    q = QualityKPI(**perimetre)
    ref = str(ref_quarter).strip().upper().replace("-", "")
    params = {"cais": ",".join(cais), "ref_quarter": ref,
              "date_debut": params_sql.get("date_debut") or "1900-01-01",
              "date_fin": params_sql.get("date_fin") or "2999-12-31",
              "ym_debut": int(params_sql.get("ym_debut") or 190001)}

    resultats = []
    for exposure in expositions:
        if exposure not in perimetre:
            continue
        for fonction, extra in ((_iqle, {}), (_loi_l, {"seuil": seuil_ventes}), (_tev, {"extra_age": extra_age}),
                                (_expo, {"limites": limites})):
            try:
                resultats.append(fonction(q, cais, ref, exposure, params, executer_sql, **extra))
            except Exception as exc:  # noqa: BLE001
                nom = {"_iqle": "IQLE / IQLP", "_loi_l": "Loi L", "_tev": "TEV",
                       "_expo": "Exposition constante"}[fonction.__name__]
                resultats.append(Controle(f"{nom} ({exposure})", "", "", "", {},
                                          erreur=f"{type(exc).__name__} : {exc}"))
    return resultats


def synthese(resultats: list[Controle]) -> pd.DataFrame:
    """Une ligne par contrôle : statut, lignes de chaque côté, écarts."""
    return pd.DataFrame([{"contrôle": c.nom, "statut": c.statut, "lignes qualikpi": c.lignes_lib,
                          "lignes SQL": c.lignes_sql, "écarts": c.ecarts, "erreur": c.erreur or ""}
                         for c in resultats])
