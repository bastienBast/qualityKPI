"""Alertes v2 rapportées à la **production**, par usine : COHORTE et PROJECTION_USINE.

Maille : CAI × usine de fabrication (PLANT_C) × groupe de dommage RD, pneus neufs (vie N). Pas de zone : les
retours de toutes les zones comptent, la zone écrite vaut « * ». Un défaut qui vient de la fabrication se voit à
l'usine, pas dans la zone où le pneu est vendu (PROJECTION, sur les ventes, reste la version par zone).

Données (une seule lecture pour les deux algorithmes)
- retours des pneus neufs fabriqués depuis USINE_HISTORIQUE_ANS ans, **agrégés dans Oracle** par CAI × usine × RD
  × trimestre de fabrication × trimestre d'âge (``sql/v2/retours_usine_v2.sql``), avec les retours chargés le
  dernier mois (déclencheur) ;
- production par CAI × usine × trimestre de fabrication (``sql/v2/production_alertes_v2.sql``, BI1_F_PRODUCTION :
  RUNNING_PROD_QT + INDUS_TESTING_PROD_QT).

COHORTE (taux, par défaut) : un trimestre de fabrication à ppM anormal, à âge égal
    Pour chacun des COHORTE_TESTES derniers trimestres de fabrication q du CAI × usine : A = âge (en trimestres)
    que tous ses pneus ont atteint. x = retours du RD de q aux âges 0..A ; P = production de q. Référence = les
    trimestres plus anciens du même CAI × usine (COHORTE_PROFONDEUR trimestres au plus), aux mêmes âges 0..A :
    x_ref, P_ref. Attendu E = P × x_ref / P_ref. Test exact, qui tient compte des petits nombres et de
    l'incertitude de la référence : sous l'hypothèse d'un même taux, x suit une loi binomiale (x + x_ref,
    P / (P + P_ref)) ; p-valeur corrigée des COHORTE_TESTES trimestres testés (Bonferroni), exprimée en écarts-types
    (SCORE).
    Alerte (pire trimestre de la case) si x / E ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3), x ≥ MIN_RETURNS (5) et au
    moins un retour du RD chargé le dernier mois.
    L'ancienne version (part du RD dans les retours, sans production, par zone) reste disponible : COHORTE_PART,
    seulement là où alert_scope_v2 la demande.

PROJECTION_USINE : les cohortes récentes de l'usine projetées à maturité
    Comme PROJECTION (exposition.py), avec la production de l'année de fabrication au lieu des ventes, et une
    référence **toutes usines** : le cluster du CAI (sinon catégorie TB × ligne produit), même année de
    fabrication, sans ce CAI × usine. ppM projeté à 5 ans = ppM à maturité du cluster × (x / E).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta
from scipy.stats import binom, norm

from .delta_n import EXCLUSIONS
from .exposition import PROJECTION_AGES, PROJECTION_COHORTES, _comparer, etapes_taux, references_des_cai
from .parametres import choisir_parametres, choisir_regles

CLE_USINE = ["CAI", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
USINE_HISTORIQUE_ANS = 6        # profondeur de fabrication lue (courbe de maturité de PROJECTION_USINE)
COHORTE_TESTES = 8              # derniers trimestres de fabrication testés
COHORTE_PROFONDEUR = 12         # trimestres de fabrication gardés (testés + comparaison)
ZONE_USINE = "*"                # zone écrite pour les alertes par usine
ATTRIBUTS = ["CATEGORY_TB", "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT"]


def _indice(fab_q) -> pd.Series | int:
    """AAAA·10 + trimestre -> numéro de trimestre continu (AAAA·4 + trimestre − 1)."""
    return (fab_q // 10) * 4 + fab_q % 10 - 1


def _trimestre(date) -> int:
    d = pd.Timestamp(date)
    return d.year * 4 + (d.month - 1) // 3


def _nombre(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def _libelle(i: int) -> str:
    return f"{i // 4} T{i % 4 + 1}"


def lire_donnees_usine(source, fin, date_chargement) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """(retours agrégés par usine avec REFERENCE, production) ; vides si la source ne les a pas."""
    from .v2 import reference

    if not hasattr(source, "retours_usine") or not hasattr(source, "production_alertes"):
        return pd.DataFrame(), None
    debut = (pd.Timestamp(fin).year - USINE_HISTORIQUE_ANS) * 100 + 1
    charge_depuis = pd.Timestamp(date_chargement).normalize() - relativedelta(months=1)
    r = source.retours_usine(dict(EXCLUSIONS), debut, charge_depuis)
    p = source.production_alertes(debut)
    if r is None or r.empty:
        return pd.DataFrame(), p
    for c in ATTRIBUTS:
        if c not in r.columns:
            r[c] = pd.NA
    r = r.assign(REFERENCE=reference(r))
    if p is not None and not p.empty:
        p = p.copy()
        p.columns = [str(c).upper() for c in p.columns]
        p["PLANT_C"] = p["PLANT_C"].astype("string").str.strip()
        p["FAB_Q"] = pd.to_numeric(p["FAB_Q"]).astype(int)
        p["QTY"] = pd.to_numeric(p["QTY"], errors="coerce").fillna(0.0)
    return r, p


def _cases(retours: pd.DataFrame) -> pd.Series:
    """Retours du RD chargés le dernier mois, par CAI × usine × RD × vie (seules ces cases peuvent alerter)."""
    c = retours.groupby(CLE_USINE)["N_CHARGES"].sum().rename("RETURNS_MONTH")
    return c[c > 0]


def _decider(c: pd.DataFrame, source, regle: str, defauts, perimetres, retours: pd.DataFrame, score: str,
             diagnostic: dict | None = None):
    """Attributs du CAI, paramètres (filtre zone sans effet : la zone vaut « * ») et choix des algorithmes."""
    a = retours.groupby("CAI")[ATTRIBUTS].first()
    c = c.drop(columns=[x for x in ATTRIBUTS if x in c.columns]).join(a, on="CAI")
    c["ARD_DAMAGE_GROUP_C"] = c["RD_DAMAGE_GROUP_C"].map(retours.groupby("RD_DAMAGE_GROUP_C")[
        "ARD_DAMAGE_GROUP_C"].first())
    c["GEOGRAPHIC_AREA_C"] = ZONE_USINE
    c, avert = choisir_parametres(c, source.parametres("v2"), regle, defauts)
    tourne, a2 = choisir_regles(c, perimetres, regle)
    return c, etapes_taux(diagnostic, regle, c, tourne, score), avert + a2


# =========================================================================== COHORTE (taux)
def executer_cohorte_usine(source, retours: pd.DataFrame, production: pd.DataFrame | None, fin, date_alerte: str,
                           defauts: dict | None = None, perimetres: pd.DataFrame | None = None,
                           diagnostic: dict | None = None) -> tuple[pd.DataFrame, list[str]]:
    """COHORTE en taux : un trimestre de fabrication du CAI × usine à ppM anormal face aux trimestres plus
    anciens, à âge égal. ``fin`` : date du dernier retour. Renvoie (alertes, avertissements)."""
    print("# Alerte COHORTE (v2, taux par usine)")
    vide = pd.DataFrame(columns=CLE_USINE)
    if production is None or production.empty or retours.empty:
        print("## 0 alerte(s) COHORTE : pas de production ou pas de retours par usine")
        return vide, []
    cases = _cases(retours)
    if cases.empty:
        print("## 0 alerte(s) COHORTE : aucun retour chargé le dernier mois")
        return vide, []
    fin_i = _trimestre(fin)
    r = retours.assign(Q=_indice(retours["FAB_Q"]))
    r = r[(r["Q"] > fin_i - COHORTE_PROFONDEUR) & (r["Q"] <= fin_i)]
    p = production.assign(Q=_indice(production["FAB_Q"]))
    p = p[(p["Q"] > fin_i - COHORTE_PROFONDEUR) & (p["Q"] <= fin_i)]
    p = p.groupby(["CAI", "PLANT_C", "Q"])["QTY"].sum()
    base = cases.reset_index()
    morceaux = []
    for q in range(fin_i - COHORTE_TESTES, fin_i):
        age_max = fin_i - q - 1                   # âge (trimestres) atteint par tous les pneus du trimestre
        rr = r[r["AGE_Q"] <= age_max]
        x = rr[rr["Q"] == q].groupby(CLE_USINE)["N_RETURNS"].sum().rename("OBSERVED")
        x_ref = rr[rr["Q"] < q].groupby(CLE_USINE)["N_RETURNS"].sum().rename("X_REF")
        pq = p[p.index.get_level_values("Q") == q].droplevel("Q").rename("P")
        p_ref = p[p.index.get_level_values("Q") < q].groupby(level=["CAI", "PLANT_C"]).sum().rename("P_REF")
        g = base.join(x, on=CLE_USINE).join(x_ref, on=CLE_USINE).join(pq, on=["CAI", "PLANT_C"]).join(
            p_ref, on=["CAI", "PLANT_C"])
        g = g.fillna({"OBSERVED": 0.0, "X_REF": 0.0})
        g = g[(g["P"] > 0) & (g["P_REF"] > 0) & (g["OBSERVED"] > 0)]
        if g.empty:
            continue
        morceaux.append(g.assign(TRIMESTRE=q, AGE_MAX=age_max))
    if not morceaux:
        print("## 0 alerte(s) COHORTE : pas de trimestre comparable (production ou recul manquants)")
        return vide, []
    c = pd.concat(morceaux, ignore_index=True)
    c["EXPECTED"] = c["P"] * c["X_REF"] / c["P_REF"]
    c["RATIO"] = c["OBSERVED"] / c["EXPECTED"].clip(lower=c["P"] * 0.5 / c["P_REF"])   # x_ref = 0 : rapport fini
    p_val = binom.sf(c["OBSERVED"] - 1, c["OBSERVED"] + c["X_REF"], c["P"] / (c["P"] + c["P_REF"]))
    c["SIGMA"] = np.clip(norm.isf(np.clip(p_val * COHORTE_TESTES, 1e-300, 1.0)), -10, 40)
    c["PPM"] = c["OBSERVED"] / c["P"] * 1e6
    c["PPM_REF"] = c["X_REF"] / c["P_REF"] * 1e6
    if diagnostic is not None:                  # tous les trimestres testés (graphique « pourquoi cette alerte »)
        diagnostic["COHORTE_TRIMESTRES"] = c.assign(TRIMESTRE_L=c["TRIMESTRE"].map(_libelle)).reset_index(drop=True)
    c = c.sort_values("SIGMA", ascending=False).drop_duplicates(CLE_USINE)
    c, alerte, avert = _decider(c, source, "COHORTE", defauts, perimetres, retours, "SIGMA", diagnostic)
    a = c[alerte].copy()
    a["INFO"] = [f"usine {u}, fabrication {_libelle(int(q))} : {_nombre(ppm)} ppM du RD à {int(am) + 1} "
                 f"trimestre(s) d'âge contre {_nombre(ref)} pour les fabrications plus anciennes ({o:.0f} retours, "
                 f"{e:.1f} attendus)"
                 for u, q, am, ppm, ref, o, e in zip(a["PLANT_C"], a["TRIMESTRE"], a["AGE_MAX"], a["PPM"],
                                                      a["PPM_REF"], a["OBSERVED"], a["EXPECTED"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="COHORTE", VALUE=a["RATIO"], SCORE=a["SIGMA"])
    print(f"## {len(a)} alerte(s) COHORTE")
    return a.reset_index(drop=True), avert


# =========================================================================== PROJECTION_USINE
def maturite_usine(retours: pd.DataFrame, prod_an: pd.DataFrame, annee_courante: int) -> pd.Series:
    """ppM à maturité (somme des taux par année d'âge 0..PROJECTION_AGES−1) par REFERENCE × RD, toutes usines,
    sur les années de fabrication dont l'année d'âge est complètement observée."""
    r = retours[(retours["AGE_AN"] < PROJECTION_AGES) & (retours["YEAR_NUM"] + retours["AGE_AN"] + 1
                                                          <= annee_courante)]
    groupe = ["REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C"]
    x = r.groupby(groupe + ["YEAR_NUM", "AGE_AN"])["N_RETURNS"].sum().rename("X").reset_index()
    x = x.join(prod_an.groupby(["REFERENCE", "ANNEE"])["QTY"].sum().rename("S"), on=["REFERENCE", "YEAR_NUM"])
    x = x[x["S"] > 0]
    x["TAUX"] = x["X"] / x["S"]
    return x.groupby(groupe + ["AGE_AN"])["TAUX"].mean().groupby(groupe).sum().rename("PPM_MATURITE_REF") * 1e6


def executer_projection_usine(source, retours: pd.DataFrame, production: pd.DataFrame | None, fin,
                              date_alerte: str, defauts: dict | None = None,
                              perimetres: pd.DataFrame | None = None, diagnostic: dict | None = None
                              ) -> tuple[pd.DataFrame, list[str]]:
    """PROJECTION_USINE : les PROJECTION_COHORTES dernières années de fabrication du CAI × usine face au cluster
    (toutes usines, même année, sans ce CAI × usine), rapportées à la production. Renvoie (alertes, avertissements)."""
    print("# Alerte PROJECTION_USINE (v2)")
    vide = pd.DataFrame(columns=CLE_USINE)
    if production is None or production.empty or retours.empty:
        print("## 0 alerte(s) PROJECTION_USINE : pas de production ou pas de retours par usine")
        return vide, []
    cases = _cases(retours)
    if cases.empty:
        print("## 0 alerte(s) PROJECTION_USINE : aucun retour chargé le dernier mois")
        return vide, []
    annee = pd.Timestamp(fin).year
    r = retours.assign(YEAR_NUM=retours["FAB_Q"] // 10, AGE_AN=retours["AGE_Q"] // 4)
    pr = production.assign(ANNEE=production["FAB_Q"] // 10)
    pr["REFERENCE"] = pr["CAI"].map(references_des_cai(r, pr, source))
    maturite = maturite_usine(r, pr, annee)
    jeunes = list(range(annee - PROJECTION_COHORTES + 1, annee + 1))
    rj = r[r["YEAR_NUM"].isin(jeunes)]
    if rj.empty:
        print("## 0 alerte(s) PROJECTION_USINE : pas de retours des cohortes récentes")
        return vide, []
    s = pr.groupby(["CAI", "PLANT_C", "ANNEE"])["QTY"].sum().rename("S")
    s_ref = pr.groupby(["REFERENCE", "ANNEE"])["QTY"].sum().rename("S_REF")
    c = rj.groupby(CLE_USINE + ["REFERENCE", "YEAR_NUM"])["N_RETURNS"].sum().rename("OBSERVED").reset_index()
    groupe = ["REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C", "YEAR_NUM"]
    c = c.join(c.groupby(groupe)["OBSERVED"].sum().rename("X_REF"), on=groupe)
    c = c.join(s, on=["CAI", "PLANT_C", "YEAR_NUM"]).join(s_ref, on=["REFERENCE", "YEAR_NUM"])
    c[["S", "S_REF"]] = c[["S", "S_REF"]].fillna(0.0)
    c = _comparer(c, ["REFERENCE", "LIFE_TYPE"])
    c = c.join(maturite, on=["REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C"])
    c["PPM_PROJETE"] = c["PPM_MATURITE_REF"] * c["RATIO"]
    c = c.sort_values("Z", ascending=False).drop_duplicates(CLE_USINE)
    c = c.join(cases, on=CLE_USINE)
    c["RETURNS_MONTH"] = c["RETURNS_MONTH"].fillna(0.0)
    c, alerte, avert = _decider(c, source, "PROJECTION_USINE", defauts, perimetres, retours, "Z", diagnostic)
    a = c[alerte].copy()

    def info(u, y, ratio, proj, ref):
        if pd.notna(proj) and pd.notna(ref):
            return (f"usine {u}, cohorte {int(y)} : ppM projeté à {PROJECTION_AGES} ans {_nombre(proj)} contre "
                    f"{_nombre(ref)} pour le cluster toutes usines (×{ratio:.1f})")
        return f"usine {u}, cohorte {int(y)} : ×{ratio:.1f} le taux du cluster au même âge (pas de courbe de maturité)"
    a["INFO"] = [info(*t) for t in zip(a["PLANT_C"], a["YEAR_NUM"], a["RATIO"], a["PPM_PROJETE"],
                                       a["PPM_MATURITE_REF"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="PROJECTION_USINE", VALUE=a["PPM_PROJETE"], SCORE=a["Z"])
    print(f"## {len(a)} alerte(s) PROJECTION_USINE")
    return a.reset_index(drop=True), avert


__all__ = ["CLE_USINE", "executer_cohorte_usine", "executer_projection_usine", "lire_donnees_usine",
           "maturite_usine"]
