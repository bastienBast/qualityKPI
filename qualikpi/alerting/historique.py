"""Alertes v2 qui comparent un CAI à **son propre passé** : CUSUM et EMERGENCE.

Delta N compare un CAI à sa catégorie ; ces deux règles regardent si, pour un CAI, une zone et un type de vie,
la **part d'un groupe de dommage (RD)** dans ses retours est en train d'augmenter. Elles ne demandent que les
retours (pas de ventes) et voient donc une dérive même quand toute la catégorie dérive avec le CAI.

Maille : CAI × zone (GEOGRAPHIC_AREA_C) × groupe de dommage × type de vie, comme Delta N.

Mois glissants : les retours sont rangés par date de chargement (CREATION_DT) en mois glissants qui finissent
à la date de chargement du run : le mois 0 est le dernier mois chargé (les « nouveaux retours »), le mois 1
celui d'avant, etc. Une alerte n'est levée que si le dernier mois contient des retours de ce groupe de dommage
(au moins MIN_RETURNS pour CUSUM) : c'est l'arrivée de nouveaux retours qui déclenche l'alerte.

CUSUM (part du RD, test séquentiel)
    Référence : part p₀ du RD dans les retours du CAI (zone × vie) sur les mois 6 à 23.
    Chaque mois surveillé (5 à 0) : z = (x − n·p₀) / √(n·p₀·(1−p₀)·φ), x = retours du RD, n = retours du CAI.
    φ (surdispersion) : écart naturel des z de référence entre CAI d'une même catégorie × ligne produit × vie
    (même groupe de référence que Delta N : le cluster, sinon la catégorie ; au moins 1).
    S = max(0, S + z − 0,5) : S reste près de 0 tant que tout va bien et monte en cas de hausse durable,
    même faible (une hausse d'un écart-type par mois finit par la faire monter).
    Alerte si S du dernier mois > THRESHOLD (5 par défaut), si le dernier mois est au-dessus de l'attendu
    (z > 0) et si ses retours du RD ≥ MIN_RETURNS (3).
    Il faut au moins 20 retours du CAI sur la période de référence.

COHORTE (une période de fabrication qui dérive)
    Retours chargés sur les 24 derniers mois, rangés par trimestre de fabrication (FAB_YEAR_MONTH : mois de
    fabrication, ou de rechapage pour le type de vie R). Pour chacun des 8 derniers trimestres de fabrication
    du CAI : part du RD dans les retours de ce trimestre contre sa part dans les retours des autres trimestres du
    même CAI (zone × vie). Test exact (binomial), corrigé pour le nombre de trimestres testés.
    Alerte (pire trimestre de la case) si le rapport des parts ≥ THRESHOLD (1,5), l'écart > Z_THRESHOLD (3)
    écarts-types, au moins MIN_RETURNS (5) retours du RD dans ce trimestre et au moins un retour du RD chargé le
    dernier mois. Pas besoin de production : on compare le CAI à lui-même, fabrication contre fabrication.

EMERGENCE (part du RD, récent contre précédent)
    Part du RD dans les retours du CAI sur les 3 derniers mois (0 à 2) contre les 12 mois précédents (3 à 14).
    Test exact : sachant le nombre de retours du RD sur les deux périodes, la part tombée dans la période
    récente est-elle plus forte que pour l'ensemble des retours du CAI ? (comme le KPI ``defect_emergence``).
    Alerte si le rapport des parts ≥ THRESHOLD (1,5), si l'écart dépasse Z_THRESHOLD écarts-types (3), si le RD
    a au moins MIN_RETURNS retours récents (5) et au moins un retour le dernier mois. Un RD absent de la période
    précédente est « nouveau » (rapport infini) : c'est le cas que CUSUM ne sait pas traiter.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta
from scipy.stats import binom, norm

from .delta_n import EXCLUSIONS
from .parametres import choisir_parametres, choisir_regles

CELLULE = ["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE"]
CLE_ZONE = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
MOIS_HISTORIQUE = 24
CUSUM_SURVEILLES = 6          # mois 0 à 5
CUSUM_K = 0.5
CUSUM_MIN_REFERENCE = 20
EMERGENCE_RECENT = 3          # mois 0 à 2
EMERGENCE_PRECEDENT = 12      # mois 3 à 14
MIN_CASES_PHI = 20
JOURS_PAR_MOIS = 30.4375


def lire_historique(source, date_chargement, lire_retours) -> pd.DataFrame:
    """Retours des 24 derniers mois chargés, avec MOIS (0 = dernier mois chargé)."""
    fin = pd.Timestamp(date_chargement).normalize()
    r = lire_retours(source, {"chargement_depuis": fin - relativedelta(months=MOIS_HISTORIQUE), **EXCLUSIONS})
    if r.empty:
        return r.assign(MOIS=pd.Series(dtype=int))
    jours = (fin - pd.to_datetime(r["CREATION_DT"]).dt.normalize()).dt.days.clip(lower=0)
    r = r.assign(MOIS=(jours // JOURS_PAR_MOIS).astype(int))
    return r[r["MOIS"] < MOIS_HISTORIQUE]


def series_mensuelles(historique: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par CAI × zone × vie × RD × mois : X (retours du RD), N (retours du CAI), attributs."""
    h = historique
    n = h.groupby(CELLULE + ["MOIS"])["N_RETURNS"].sum().rename("N")
    x = h.groupby(CELLULE + ["RD_DAMAGE_GROUP_C", "MOIS"])["N_RETURNS"].sum().rename("X").reset_index()
    cases = x[CELLULE + ["RD_DAMAGE_GROUP_C"]].drop_duplicates()
    mois = pd.DataFrame({"MOIS": np.arange(MOIS_HISTORIQUE)})
    grille = cases.merge(mois, how="cross")
    d = grille.merge(x, on=CELLULE + ["RD_DAMAGE_GROUP_C", "MOIS"], how="left").join(n, on=CELLULE + ["MOIS"])
    d[["X", "N"]] = d[["X", "N"]].fillna(0.0)
    return d


def attributs_cases(historique: pd.DataFrame) -> pd.DataFrame:
    """Colonnes de filtre du paramétrage, par CAI × zone × RD × vie (pas de pays : maille zone)."""
    a = historique.groupby("CAI")[["CATEGORY_TB", "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT",
                                   "REFERENCE"]].first()
    ard = historique.groupby("RD_DAMAGE_GROUP_C")["ARD_DAMAGE_GROUP_C"].first()
    return a, ard


def _completer(cases: pd.DataFrame, historique: pd.DataFrame) -> pd.DataFrame:
    a, ard = attributs_cases(historique)
    c = cases.join(a, on="CAI")
    c["ARD_DAMAGE_GROUP_C"] = c["RD_DAMAGE_GROUP_C"].map(ard)
    return c


def _phi(z: pd.DataFrame, groupe: list[str]) -> pd.Series:
    def phi(v):
        v = v.to_numpy()
        if len(v) < MIN_CASES_PHI:
            return 1.0
        mad = 1.4826 * np.median(np.abs(v - np.median(v)))
        return float(max(1.0, mad ** 2))
    return z.groupby(groupe)["_z0"].apply(phi).rename("PHI")


def _decider(cases, source, regle, defauts, perimetres):
    """Paramètres + choix des algorithmes. Renvoie (cases avec réglages, masque « tourne », avertissements)."""
    cases, avert = choisir_parametres(cases, source.parametres("v2"), regle, defauts)
    tourne, a2 = choisir_regles(cases, perimetres, regle)
    return cases, tourne & (cases["ACTIVE"] == 1), avert + a2


def executer_cusum(source, historique: pd.DataFrame, date_alerte: str, defauts: dict | None = None,
                   perimetres: pd.DataFrame | None = None) -> tuple[pd.DataFrame, list[str]]:
    """CUSUM de la part de chaque RD. Renvoie (alertes, avertissements)."""
    print("# Alerte CUSUM (v2)")
    vide = pd.DataFrame(columns=CLE_ZONE)
    if historique.empty:
        print("## 0 alerte(s) CUSUM : aucun retour chargé sur 24 mois")
        return vide, []
    s = series_mensuelles(historique)
    ref = s[s["MOIS"] >= CUSUM_SURVEILLES].groupby(CELLULE + ["RD_DAMAGE_GROUP_C"])[["X", "N"]].sum()
    ref = ref[ref["N"] >= CUSUM_MIN_REFERENCE]
    p0 = ((ref["X"] + 0.5) / (ref["N"] + 1.0)).rename("P0")
    s = s.join(p0, on=CELLULE + ["RD_DAMAGE_GROUP_C"], how="inner")
    if s.empty:
        print(f"## 0 alerte(s) CUSUM : aucun CAI avec au moins {CUSUM_MIN_REFERENCE} retours chargés sur la "
              f"période de référence (mois {CUSUM_SURVEILLES} à {MOIS_HISTORIQUE - 1})")
        return vide, []
    s = _completer(s, historique)
    with np.errstate(divide="ignore", invalid="ignore"):
        var = s["N"] * s["P0"] * (1 - s["P0"])
        s["_z0"] = np.where(var > 0, (s["X"] - s["N"] * s["P0"]) / np.sqrt(var), 0.0)
    groupe = ["REFERENCE", "LIFE_TYPE"]
    base_phi = s[(s["MOIS"] >= CUSUM_SURVEILLES) & (s["N"] * s["P0"] >= 1)]
    s = s.join(_phi(base_phi, groupe), on=groupe)
    s["PHI"] = s["PHI"].fillna(1.0)
    s["Z"] = s["_z0"] / np.sqrt(s["PHI"])

    surv = s[s["MOIS"] < CUSUM_SURVEILLES].pivot_table(index=CLE_ZONE, columns="MOIS", values="Z", fill_value=0.0)
    surv = surv.reindex(columns=range(CUSUM_SURVEILLES), fill_value=0.0)
    chemin = np.zeros(len(surv))
    debut = np.full(len(surv), -1)
    for m in range(CUSUM_SURVEILLES - 1, -1, -1):       # du plus ancien au dernier mois
        avant = chemin
        chemin = np.maximum(0.0, chemin + surv[m].to_numpy() - CUSUM_K)
        debut = np.where(chemin == 0, -1, np.where(avant == 0, m, debut))
    dernier = s[s["MOIS"] == 0].set_index(CLE_ZONE)
    cases = pd.DataFrame({"CUSUM": chemin, "DEPUIS_MOIS": debut}, index=surv.index).join(
        dernier[["X", "N", "P0", "Z", "PHI"]]).reset_index()
    cases = cases.rename(columns={"X": "RETURNS_MONTH", "N": "N_MONTH", "Z": "Z_MONTH"})
    cases = _completer(cases, historique)

    cases, tourne, avert = _decider(cases, source, "CUSUM", defauts, perimetres)
    alerte = tourne & (cases["CUSUM"] > cases["THRESHOLD"]) & (cases["Z_MONTH"] > 0) & (
        cases["RETURNS_MONTH"] >= cases["MIN_RETURNS"]) & (cases["RETURNS_MONTH"] > 0)
    a = cases[alerte].copy()
    with np.errstate(divide="ignore", invalid="ignore"):
        part = np.where(a["N_MONTH"] > 0, a["RETURNS_MONTH"] / a["N_MONTH"], np.nan)
    a["INFO"] = [f"part du RD {100 * q:.1f} % le dernier mois contre {100 * r:.1f} % en référence, "
                 f"hausse depuis {int(d) + 1} mois" for q, r, d in zip(part, a["P0"], a["DEPUIS_MOIS"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="CUSUM", VALUE=a["CUSUM"], SCORE=a["CUSUM"])
    print(f"## {len(a)} alerte(s) CUSUM")
    return a.reset_index(drop=True), avert


def executer_emergence(source, historique: pd.DataFrame, date_alerte: str, defauts: dict | None = None,
                       perimetres: pd.DataFrame | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Émergence d'un RD dans les retours d'un CAI. Renvoie (alertes, avertissements)."""
    print("# Alerte EMERGENCE (v2)")
    vide = pd.DataFrame(columns=CLE_ZONE)
    if historique.empty:
        return vide, []
    h = historique
    recent = h[h["MOIS"] < EMERGENCE_RECENT]
    prec = h[(h["MOIS"] >= EMERGENCE_RECENT) & (h["MOIS"] < EMERGENCE_RECENT + EMERGENCE_PRECEDENT)]
    x_rec = recent.groupby(CLE_ZONE)["N_RETURNS"].sum().rename("X_RECENT")
    x_prec = prec.groupby(CLE_ZONE)["N_RETURNS"].sum().rename("X_PRECEDENT")
    x_mois = h[h["MOIS"] == 0].groupby(CLE_ZONE)["N_RETURNS"].sum().rename("RETURNS_MONTH")
    n_rec = recent.groupby(CELLULE)["N_RETURNS"].sum().rename("N_RECENT")
    n_prec = prec.groupby(CELLULE)["N_RETURNS"].sum().rename("N_PRECEDENT")
    c = pd.concat([x_rec, x_prec, x_mois], axis=1).fillna(0.0).reset_index()
    c = c[c["X_RECENT"] > 0].join(n_rec, on=CELLULE).join(n_prec, on=CELLULE)
    c = c[(c["N_PRECEDENT"] > 0) & (c["N_RECENT"] > 0)]
    if c.empty:
        print(f"## 0 alerte(s) EMERGENCE : aucun CAI avec des retours chargés à la fois sur les "
              f"{EMERGENCE_RECENT} derniers mois et sur les {EMERGENCE_PRECEDENT} mois précédents")
        return vide, []
    c["PART_RECENTE"] = c["X_RECENT"] / c["N_RECENT"]
    c["PART_PRECEDENTE"] = c["X_PRECEDENT"] / c["N_PRECEDENT"]
    with np.errstate(divide="ignore", invalid="ignore"):
        c["RATIO"] = np.where(c["PART_PRECEDENTE"] > 0, c["PART_RECENTE"] / c["PART_PRECEDENTE"], np.inf)
    part = c["N_RECENT"] / (c["N_RECENT"] + c["N_PRECEDENT"])
    p = binom.sf(c["X_RECENT"] - 1, c["X_RECENT"] + c["X_PRECEDENT"], part)
    c["SIGMA"] = np.clip(norm.isf(np.clip(p, 1e-300, 1.0)), -10, 40)
    c = _completer(c, historique)

    c, tourne, avert = _decider(c, source, "EMERGENCE", defauts, perimetres)
    alerte = tourne & (c["RATIO"] >= c["THRESHOLD"]) & (c["SIGMA"] > c["Z_THRESHOLD"]) & (
        c["X_RECENT"] >= c["MIN_RETURNS"]) & (c["RETURNS_MONTH"] > 0)
    a = c[alerte].copy()
    a["INFO"] = [("nouveau RD : " if np.isinf(r) else "") + f"part {100 * q:.1f} % sur 3 mois contre "
                 f"{100 * pp:.1f} % sur les 12 mois précédents"
                 for r, q, pp in zip(a["RATIO"], a["PART_RECENTE"], a["PART_PRECEDENTE"])]
    # un rapport infini ne s'écrit pas dans Oracle : 999 = « nouveau »
    a = a.assign(ALERT_DATE=date_alerte, RULE="EMERGENCE", VALUE=a["RATIO"].replace(np.inf, 999.0),
                 SCORE=a["SIGMA"])
    print(f"## {len(a)} alerte(s) EMERGENCE")
    return a.reset_index(drop=True), avert


COHORTE_TESTES = 8              # derniers trimestres de fabrication testés
COHORTE_PROFONDEUR = 12         # trimestres de fabrication gardés (testés + comparaison)


def executer_cohorte(source, historique: pd.DataFrame, date_alerte: str, defauts: dict | None = None,
                     perimetres: pd.DataFrame | None = None, date_chargement=None) -> tuple[pd.DataFrame, list[str]]:
    """Trimestre de fabrication dont la part d'un RD est anormale. Renvoie (alertes, avertissements)."""
    print("# Alerte COHORTE (v2)")
    vide = pd.DataFrame(columns=CLE_ZONE)
    if historique.empty or "FAB_YEAR_MONTH" not in historique.columns:
        print("## 0 alerte(s) COHORTE : pas de mois de fabrication dans les retours")
        return vide, []
    h = historique.copy()
    fab = pd.to_numeric(h["FAB_YEAR_MONTH"], errors="coerce")
    h = h[fab.notna() & (fab % 100).between(1, 12)]
    fab = fab[h.index].astype(int)
    h["TRIMESTRE"] = pd.PeriodIndex([f"{a}Q{t}" for a, t in zip(fab // 100, (fab % 100 - 1) // 3 + 1)], freq="Q")
    fin = pd.Period(pd.Timestamp(date_chargement) if date_chargement is not None else
                    pd.Timestamp.today(), freq="Q")
    h = h[(h["TRIMESTRE"] <= fin) & (h["TRIMESTRE"] > fin - COHORTE_PROFONDEUR)]
    if h.empty:
        print("## 0 alerte(s) COHORTE : pas de retours de fabrications récentes")
        return vide, []
    x = h.groupby(CLE_ZONE + ["TRIMESTRE"])["N_RETURNS"].sum().rename("X_Q").reset_index()
    n = h.groupby(CELLULE + ["TRIMESTRE"])["N_RETURNS"].sum().rename("N_Q")
    x_tot = h.groupby(CLE_ZONE)["N_RETURNS"].sum().rename("X_TOT")
    n_tot = h.groupby(CELLULE)["N_RETURNS"].sum().rename("N_TOT")
    c = x.join(n, on=CELLULE + ["TRIMESTRE"]).join(x_tot, on=CLE_ZONE).join(n_tot, on=CELLULE)
    c = c[c["TRIMESTRE"] > fin - COHORTE_TESTES]
    c["N_AUTRES"] = c["N_TOT"] - c["N_Q"]
    c = c[c["N_AUTRES"] > 0]
    if c.empty:
        print("## 0 alerte(s) COHORTE : pas d'autres trimestres de fabrication à comparer")
        return vide, []
    c["P_AUTRES"] = (c["X_TOT"] - c["X_Q"] + 0.5) / (c["N_AUTRES"] + 1.0)
    c["PART_Q"] = c["X_Q"] / c["N_Q"]
    c["RATIO"] = c["PART_Q"] / c["P_AUTRES"]
    p = binom.sf(c["X_Q"] - 1, c["N_Q"], c["P_AUTRES"]) * COHORTE_TESTES
    c["SIGMA"] = np.clip(norm.isf(np.clip(p, 1e-300, 1.0)), -10, 40)
    c = c.sort_values("SIGMA", ascending=False).drop_duplicates(CLE_ZONE)
    mois = historique[historique["MOIS"] == 0].groupby(CLE_ZONE)["N_RETURNS"].sum().rename("RETURNS_MONTH")
    c = c.join(mois, on=CLE_ZONE)
    c["RETURNS_MONTH"] = c["RETURNS_MONTH"].fillna(0.0)
    c = _completer(c, historique)
    c, tourne, avert = _decider(c, source, "COHORTE", defauts, perimetres)
    alerte = tourne & (c["RATIO"] >= c["THRESHOLD"]) & (c["SIGMA"] > c["Z_THRESHOLD"]) & (
        c["X_Q"] >= c["MIN_RETURNS"]) & (c["RETURNS_MONTH"] > 0)
    a = c[alerte].copy()
    a["INFO"] = [f"fabrication {str(t).replace('Q', ' T')} : part du RD {100 * q:.1f} % contre {100 * o:.1f} % "
                 "pour les autres fabrications du CAI"
                 for t, q, o in zip(a["TRIMESTRE"], a["PART_Q"], a["P_AUTRES"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="COHORTE", VALUE=a["RATIO"], SCORE=a["SIGMA"])
    print(f"## {len(a)} alerte(s) COHORTE")
    return a.reset_index(drop=True), avert


__all__ = ["executer_cohorte", "executer_cusum", "executer_emergence", "lire_historique", "series_mensuelles"]
