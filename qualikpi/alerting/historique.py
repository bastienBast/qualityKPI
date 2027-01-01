"""Alertes v2 qui comparent un CAI à **son propre passé**, à âge égal : CUSUM, EMERGENCE et COHORTE.

Delta N compare un CAI à son cluster ; ces trois règles regardent si, pour un CAI, une zone et un type de vie,
la **part d'un groupe de dommage (RD)** dans ses retours change : dans le temps (CUSUM, EMERGENCE) ou d'une
période de fabrication à l'autre (COHORTE). Elles ne demandent que les retours (pas de ventes ni de production).

Maille : CAI × zone (GEOGRAPHIC_AREA_C) × RD × type de vie, comme Delta N.

Fenêtre : les retours des 18 derniers mois **en date de retour** (la même lecture que Delta N), rangés par mois
de retour : MOIS = 0 pour le mois du dernier retour, 1 pour le mois d'avant, etc. Les derniers mois sont
incomplets (retours pas encore chargés), mais ces règles comparent des **parts** : le RD et le total sont
incomplets de la même façon.

Déclencheur : une alerte n'est levée que si des retours du RD ont été **chargés** le dernier mois (CREATION_DT),
comme pour Delta N et la v1 : c'est l'arrivée de nouveaux retours qui déclenche.

À âge égal : un RD tardif (usure…) pèse plus dans les retours de pneus âgés, un RD précoce dans ceux de pneus
jeunes. Comparer des parts brutes ferait déclencher l'âge, pas une dérive. Chaque règle calcule donc un
**attendu** : pour chaque tranche d'âge, nombre de retours de la période à cet âge × part de référence du RD
**au même âge** ; on somme, puis on compare l'observé à l'attendu (z = (observé − attendu) / √variance). La
variance tient compte du hasard de la période **et** de l'incertitude de la part de référence (estimée sur un
nombre fini de retours) : une référence mince ne fait pas déclencher.
Part de référence à un âge : celle du passé du CAI (ou de ses autres fabrications), **lissée** vers une part plus
large quand elle repose sur peu de retours (cluster sans le CAI au même âge pour CUSUM et EMERGENCE, le CAI
toutes tranches confondues pour COHORTE) : p = (x + K·p_large) / (n + K), K = ``LISSAGE`` retours. Une part
estimée sur 5 retours ne peut donc pas tomber à 0 et faire exploser le rapport observé / attendu.
Tranches d'âge : les classes de Delta N (0-1, 1-3, 3-5, 5 ans et plus) pour CUSUM et EMERGENCE ; des tranches de
6 mois pour COHORTE (ses fabrications ont moins de 3 ans : la classe 1-3 ans mélangerait 13 et 35 mois).

CUSUM (hausse durable de la part du RD)
    Référence : mois 6 à 17. Chaque mois surveillé (5 à 0) : z = (x − attendu) / √(variance × φ), φ =
    surdispersion entre CAI du même cluster × vie (au moins 1). S = max(0, S + z − 0,5).
    Alerte si S du dernier mois > THRESHOLD (5), si le dernier mois est au-dessus de l'attendu (z > 0) et si ses
    retours du RD ≥ MIN_RETURNS (3). Il faut au moins 20 retours du CAI sur la période de référence.

EMERGENCE (le RD prend de la place)
    Mois 0 à 2 contre mois 3 à 14. Alerte si observé / attendu ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3) et au moins
    MIN_RETURNS (5) retours récents du RD. Un RD absent de la période précédente est « nouveau » (VALUE = 999).

COHORTE (une période de fabrication qui dérive)
    Trimestre de fabrication (FAB_YEAR_MONTH : mois de fabrication, ou de rechapage pour R). Pour chacun des 8
    derniers trimestres : observé contre attendu, la référence au même âge étant les autres fabrications du même
    CAI (12 derniers trimestres). p-valeur corrigée du nombre de trimestres testés. Alerte (pire trimestre) si
    observé / attendu ≥ THRESHOLD (1,5), écart > Z_THRESHOLD (3) et au moins MIN_RETURNS (5) retours du RD dans
    ce trimestre.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import norm

from .delta_n import _classe_age
from .journal import COUPE, INACTIF, decider
from .parametres import choisir_parametres, choisir_regles

CELLULE = ["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE"]
CLE_ZONE = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
MOIS_HISTORIQUE = 18
CUSUM_SURVEILLES = 6          # mois 0 à 5 ; référence : mois 6 à 17
CUSUM_K = 0.5
CUSUM_MIN_REFERENCE = 20
EMERGENCE_RECENT = 3          # mois 0 à 2
EMERGENCE_PRECEDENT = 12      # mois 3 à 14
COHORTE_TESTES = 8            # derniers trimestres de fabrication testés
COHORTE_PROFONDEUR = 12       # trimestres de fabrication gardés (testés + comparaison)
COHORTE_TRANCHE_MOIS = 6
MIN_PAR_AGE = 10              # (repère) retours à partir desquels la part du CAI à un âge pèse plus que le lissage
LISSAGE = 20                  # K : poids, en retours, de la part plus large vers laquelle on lisse
MIN_CASES_PHI = 20


# =========================================================================== préparation
def preparer_historique(retours: pd.DataFrame, fin) -> pd.DataFrame:
    """Retours des 18 derniers mois (date de retour) -> + MOIS (0 = mois de ``fin``) et AGE (classe de Delta N)."""
    if retours is None or retours.empty or "RETURN_MONTH" not in retours.columns:
        return pd.DataFrame(columns=list(retours.columns if retours is not None else []) + ["MOIS", "AGE"])
    h = retours.copy()
    fin_m = pd.Timestamp(fin).to_period("M")
    mois = pd.to_datetime(h["RETURN_MONTH"]).dt.to_period("M")
    h["MOIS"] = [(fin_m - m).n if pd.notna(m) else -1 for m in mois]
    h = h[(h["MOIS"] >= 0) & (h["MOIS"] < MOIS_HISTORIQUE)]
    h["AGE"] = h["AGE_MONTH"].apply(_classe_age)
    return h


def _avec_age(h: pd.DataFrame) -> pd.DataFrame:
    """AGE (classe de Delta N) d'après AGE_MONTH s'il manque ; sans âge du tout : une seule classe."""
    if "AGE" in h.columns:
        return h
    if "AGE_MONTH" in h.columns:
        return h.assign(AGE=h["AGE_MONTH"].apply(_classe_age))
    return h.assign(AGE="tout")


def charges_du_mois(historique: pd.DataFrame) -> pd.Series:
    """Repli (essais) : retours du mois 0 comme « chargés le dernier mois »."""
    return historique[historique["MOIS"] == 0].groupby(CLE_ZONE)["N_RETURNS"].sum().rename("RETURNS_MONTH")


def _cases_declenchees(historique: pd.DataFrame, charges: pd.Series | None) -> pd.DataFrame:
    """Cases (CAI × zone × RD × vie) avec des retours du RD chargés le dernier mois : seules elles peuvent alerter."""
    c = (charges if charges is not None else charges_du_mois(historique)).rename("RETURNS_MONTH")
    c = c[c > 0].reset_index()
    return c


def attributs_cases(historique: pd.DataFrame):
    a = historique.groupby("CAI")[["CATEGORY_TB", "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT",
                                   "REFERENCE"]].first()
    ard = historique.groupby("RD_DAMAGE_GROUP_C")["ARD_DAMAGE_GROUP_C"].first()
    return a, ard


def _completer(cases: pd.DataFrame, historique: pd.DataFrame) -> pd.DataFrame:
    a, ard = attributs_cases(historique)
    c = cases.join(a, on="CAI") if "REFERENCE" not in cases.columns else cases.join(a.drop(columns="REFERENCE"),
                                                                                     on="CAI")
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
    """Paramètres + choix des algorithmes. Renvoie (cases avec réglages, masque « tourne » (périmètres seulement ;
    ACTIVE reste dans les cases), avertissements)."""
    cases, avert = choisir_parametres(cases, source.parametres("v2"), regle, defauts)
    tourne, a2 = choisir_regles(cases, perimetres, regle)
    return cases, tourne, avert + a2


def part_du_cluster(historique: pd.DataFrame, age: str) -> pd.Series:
    """Part du RD au même âge dans le cluster sans le CAI (toute la fenêtre), par CAI × zone × RD × vie × âge."""
    h = historique
    g = ["GEOGRAPHIC_AREA_C", "REFERENCE", "LIFE_TYPE", age]
    x_ref = h.groupby(g + ["RD_DAMAGE_GROUP_C"])["N_RETURNS"].sum().rename("XR")
    n_ref = h.groupby(g)["N_RETURNS"].sum().rename("NR")
    x_cai = h.groupby(CLE_ZONE + ["REFERENCE", age])["N_RETURNS"].sum().rename("XC").reset_index()
    n_cai = h.groupby(CELLULE + [age])["N_RETURNS"].sum().rename("NC")
    d = x_cai.join(x_ref, on=g + ["RD_DAMAGE_GROUP_C"]).join(n_ref, on=g).join(n_cai, on=CELLULE + [age])
    autres = d["NR"] - d["NC"]
    with np.errstate(divide="ignore", invalid="ignore"):
        d["P_CLUSTER"] = np.where(autres > 0, (d["XR"] - d["XC"] + 0.5) / (autres + 1.0), np.nan)
    d["N_CLUSTER"] = autres + 1.0
    return d.set_index(CLE_ZONE + [age])[["P_CLUSTER", "N_CLUSTER"]]


def _part_de_reference(x: pd.Series, n: pd.Series, p_large: pd.Series, n_cluster: pd.Series | None = None
                       ) -> tuple[pd.Series, pd.Series]:
    """Part du CAI à cet âge lissée vers ``p_large`` : (x + K·p_large) / (n + K) ; sans ``p_large`` :
    (x + 0,5) / (n + 1). Renvoie (part, nombre de retours sur lequel elle repose, pour la variance)."""
    lisse = (x + LISSAGE * p_large) / (n + LISSAGE)
    brute = (x + 0.5) / (n + 1.0)
    p = pd.Series(np.where(p_large.isna(), brute, lisse), index=x.index).clip(1e-6, 1 - 1e-6)
    return p, pd.Series(np.where(p_large.isna(), n + 1.0, n + LISSAGE), index=x.index)


def _attendu(grille: pd.DataFrame, cle: list[str], n_col: str, x_col: str) -> pd.DataFrame:
    """Somme par ``cle`` de l'observé, de l'attendu (n × p) et de la variance : n·p·(1−p) pour le hasard de la
    période, + n²·p·(1−p) / NREF pour l'incertitude de la part de référence (NREF retours)."""
    pq = grille["P"] * (1 - grille["P"])
    nref = grille["NREF"] if "NREF" in grille.columns else np.inf
    g = grille.assign(_E=grille[n_col] * grille["P"], _V=grille[n_col] * pq + grille[n_col] ** 2 * pq / nref)
    s = g.groupby(cle)[[x_col, "_E", "_V"]].sum()
    return s.rename(columns={x_col: "OBSERVED", "_E": "EXPECTED", "_V": "VARIANCE"})


# =========================================================================== CUSUM
def executer_cusum(source, historique: pd.DataFrame, date_alerte: str, defauts: dict | None = None,
                   perimetres: pd.DataFrame | None = None, charges: pd.Series | None = None,
                   diagnostic: dict | None = None) -> tuple[pd.DataFrame, list[str]]:
    """CUSUM de la part de chaque RD, à âge égal. Renvoie (alertes, avertissements). ``diagnostic`` : journal
    des cases (:mod:`.journal`), avec la série des z des mois surveillés (Z_M0 … Z_M5)."""
    print("# Alerte CUSUM (v2)")
    vide = pd.DataFrame(columns=CLE_ZONE)
    historique = _avec_age(historique)
    if historique.empty:
        print("## 0 alerte(s) CUSUM : aucun retour sur 18 mois")
        return vide, []
    h = historique
    cases = _cases_declenchees(h, charges)
    ref = h[h["MOIS"] >= CUSUM_SURVEILLES]
    n_base = ref.groupby(CELLULE)["N_RETURNS"].sum().rename("N_BASE")
    cases = cases.join(n_base, on=CELLULE)
    cases = cases[cases["N_BASE"] >= CUSUM_MIN_REFERENCE].drop(columns="N_BASE")
    if cases.empty:
        print(f"## 0 alerte(s) CUSUM : aucun CAI avec au moins {CUSUM_MIN_REFERENCE} retours sur la période de "
              f"référence (mois {CUSUM_SURVEILLES} à {MOIS_HISTORIQUE - 1})")
        return vide, []
    # part de référence du RD par âge (passé du CAI, sinon cluster)
    xb = ref.groupby(CLE_ZONE + ["AGE"])["N_RETURNS"].sum().rename("XB")
    nb = ref.groupby(CELLULE + ["AGE"])["N_RETURNS"].sum().rename("NB")
    pc = part_du_cluster(h, "AGE")
    # grille case × mois × âge (retours de la cellule à cet âge ce mois-là)
    nm = h.groupby(CELLULE + ["MOIS", "AGE"])["N_RETURNS"].sum().rename("N").reset_index()
    xm = h.groupby(CLE_ZONE + ["MOIS", "AGE"])["N_RETURNS"].sum().rename("X")
    g = cases[CLE_ZONE].merge(nm, on=CELLULE, how="inner")
    g = g.join(xm, on=CLE_ZONE + ["MOIS", "AGE"]).join(xb, on=CLE_ZONE + ["AGE"]).join(nb, on=CELLULE + ["AGE"])
    g = g.join(pc, on=CLE_ZONE + ["AGE"])
    g[["X", "XB", "NB"]] = g[["X", "XB", "NB"]].fillna(0.0)
    g["P"], g["NREF"] = _part_de_reference(g["XB"], g["NB"], g["P_CLUSTER"].astype(float), g["N_CLUSTER"])
    m = _attendu(g, CLE_ZONE + ["MOIS"], "N", "X").reset_index()
    with np.errstate(divide="ignore", invalid="ignore"):
        m["_z0"] = np.where(m["VARIANCE"] > 0, (m["OBSERVED"] - m["EXPECTED"]) / np.sqrt(m["VARIANCE"]), 0.0)
    a_ref, _ = attributs_cases(h)
    m = m.join(a_ref[["REFERENCE"]], on="CAI")
    groupe = ["REFERENCE", "LIFE_TYPE"]
    m = m.join(_phi(m[(m["MOIS"] >= CUSUM_SURVEILLES) & (m["EXPECTED"] >= 1)], groupe), on=groupe)
    m["PHI"] = m["PHI"].fillna(1.0)
    m["Z"] = m["_z0"] / np.sqrt(m["PHI"])

    surv = m[m["MOIS"] < CUSUM_SURVEILLES].pivot_table(index=CLE_ZONE, columns="MOIS", values="Z", fill_value=0.0)
    surv = surv.reindex(columns=range(CUSUM_SURVEILLES), fill_value=0.0)
    chemin = np.zeros(len(surv))
    debut = np.full(len(surv), -1)
    for k in range(CUSUM_SURVEILLES - 1, -1, -1):         # du plus ancien au dernier mois
        avant = chemin
        chemin = np.maximum(0.0, chemin + surv[k].to_numpy() - CUSUM_K)
        debut = np.where(chemin == 0, -1, np.where(avant == 0, k, debut))
    dernier = m[m["MOIS"] == 0].set_index(CLE_ZONE)[["OBSERVED", "EXPECTED", "Z"]]
    c = pd.DataFrame({"CUSUM": chemin, "DEPUIS_MOIS": debut}, index=surv.index).join(dernier).join(
        surv.add_prefix("Z_M")).reset_index()
    c = c.rename(columns={"Z": "Z_MONTH"}).fillna({"OBSERVED": 0.0, "EXPECTED": 0.0, "Z_MONTH": 0.0})
    c = c.merge(cases, on=CLE_ZONE, how="inner")
    c = _completer(c, h)
    c, tourne, avert = _decider(c, source, "CUSUM", defauts, perimetres)
    alerte = decider(diagnostic, "CUSUM", c, [
        (COUPE, tourne), (INACTIF, c["ACTIVE"] == 1),
        ("cumul CUSUM sous le seuil", c["CUSUM"] > c["THRESHOLD"], True),
        ("dernier mois pas au-dessus de l'attendu", c["Z_MONTH"] > 0),
        ("moins de MIN_RETURNS retours du RD le dernier mois", c["OBSERVED"] >= c["MIN_RETURNS"]),
    ], score=c["CUSUM"], seuil=c["THRESHOLD"])
    a = c[alerte].copy()
    a["INFO"] = [f"retours du RD le dernier mois {o:.0f} contre {e:.1f} attendus à âge égal, "
                 f"hausse depuis {int(d) + 1} mois" for o, e, d in zip(a["OBSERVED"], a["EXPECTED"], a["DEPUIS_MOIS"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="CUSUM", VALUE=a["CUSUM"], SCORE=a["CUSUM"])
    print(f"## {len(a)} alerte(s) CUSUM")
    return a.reset_index(drop=True), avert


# =========================================================================== EMERGENCE
def executer_emergence(source, historique: pd.DataFrame, date_alerte: str, defauts: dict | None = None,
                       perimetres: pd.DataFrame | None = None, charges: pd.Series | None = None,
                       diagnostic: dict | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Émergence d'un RD dans les retours d'un CAI (3 mois contre 12), à âge égal."""
    print("# Alerte EMERGENCE (v2)")
    vide = pd.DataFrame(columns=CLE_ZONE)
    historique = _avec_age(historique)
    if historique.empty:
        print("## 0 alerte(s) EMERGENCE : aucun retour sur 18 mois")
        return vide, []
    h = historique
    recent = h[h["MOIS"] < EMERGENCE_RECENT]
    prec = h[(h["MOIS"] >= EMERGENCE_RECENT) & (h["MOIS"] < EMERGENCE_RECENT + EMERGENCE_PRECEDENT)]
    cases = _cases_declenchees(h, charges)
    x_prec_tot = prec.groupby(CLE_ZONE)["N_RETURNS"].sum().rename("X_PRECEDENT")
    n_prec_tot = prec.groupby(CELLULE)["N_RETURNS"].sum().rename("N_PRECEDENT")
    cases = cases.join(x_prec_tot, on=CLE_ZONE).join(n_prec_tot, on=CELLULE)
    cases = cases[cases["N_PRECEDENT"] > 0].fillna({"X_PRECEDENT": 0.0})
    if cases.empty or recent.empty:
        print(f"## 0 alerte(s) EMERGENCE : aucun CAI avec des retours à la fois sur les {EMERGENCE_RECENT} "
              f"derniers mois et sur les {EMERGENCE_PRECEDENT} mois précédents")
        return vide, []
    xp = prec.groupby(CLE_ZONE + ["AGE"])["N_RETURNS"].sum().rename("XP")
    np_ = prec.groupby(CELLULE + ["AGE"])["N_RETURNS"].sum().rename("NP")
    nr = recent.groupby(CELLULE + ["AGE"])["N_RETURNS"].sum().rename("N").reset_index()
    xr = recent.groupby(CLE_ZONE + ["AGE"])["N_RETURNS"].sum().rename("X")
    g = cases[CLE_ZONE].merge(nr, on=CELLULE, how="inner")
    g = g.join(xr, on=CLE_ZONE + ["AGE"]).join(xp, on=CLE_ZONE + ["AGE"]).join(np_, on=CELLULE + ["AGE"])
    g = g.join(part_du_cluster(h, "AGE"), on=CLE_ZONE + ["AGE"])
    g[["X", "XP", "NP"]] = g[["X", "XP", "NP"]].fillna(0.0)
    g["P"], g["NREF"] = _part_de_reference(g["XP"], g["NP"], g["P_CLUSTER"].astype(float), g["N_CLUSTER"])
    c = _attendu(g, CLE_ZONE, "N", "X").reset_index().merge(cases, on=CLE_ZONE, how="inner")
    c = c[c["OBSERVED"] > 0]
    if c.empty:
        print("## 0 alerte(s) EMERGENCE")
        return vide, []
    c["RATIO"] = c["OBSERVED"] / c["EXPECTED"]
    with np.errstate(divide="ignore", invalid="ignore"):
        c["SIGMA"] = np.clip((c["OBSERVED"] - c["EXPECTED"]) / np.sqrt(c["VARIANCE"]), -10, 40)
    c["NOUVEAU"] = c["X_PRECEDENT"] == 0
    c = _completer(c, h)
    c, tourne, avert = _decider(c, source, "EMERGENCE", defauts, perimetres)
    alerte = decider(diagnostic, "EMERGENCE", c, [
        (COUPE, tourne), (INACTIF, c["ACTIVE"] == 1),
        ("rapport observé / attendu sous le seuil", c["RATIO"] >= c["THRESHOLD"]),
        ("écart sous le seuil en écarts-types", c["SIGMA"] > c["Z_THRESHOLD"], True),
        ("moins de MIN_RETURNS retours récents du RD", c["OBSERVED"] >= c["MIN_RETURNS"]),
    ], score=c["SIGMA"], seuil=c["Z_THRESHOLD"])
    a = c[alerte].copy()
    a["INFO"] = [("nouveau RD : " if nv else "") + f"{o:.0f} retours sur {EMERGENCE_RECENT} mois contre {e:.1f} "
                 f"attendus à âge égal d'après les {EMERGENCE_PRECEDENT} mois précédents"
                 for nv, o, e in zip(a["NOUVEAU"], a["OBSERVED"], a["EXPECTED"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="EMERGENCE", VALUE=np.where(a["NOUVEAU"], 999.0, a["RATIO"]),
                 SCORE=a["SIGMA"])
    print(f"## {len(a)} alerte(s) EMERGENCE")
    return a.reset_index(drop=True), avert


# =========================================================================== COHORTE
def executer_cohorte(source, historique: pd.DataFrame, date_alerte: str, defauts: dict | None = None,
                     perimetres: pd.DataFrame | None = None, fin=None, charges: pd.Series | None = None,
                     regle: str = "COHORTE_PART", diagnostic: dict | None = None) -> tuple[pd.DataFrame, list[str]]:
    """COHORTE_PART : trimestre de fabrication dont la **part** d'un RD est anormale à âge égal, par zone, sans
    production (l'ancienne COHORTE ; la COHORTE par défaut est en taux par usine, voir :mod:`.usine`). Ne tourne
    que là où alert_scope_v2 la demande. Renvoie (alertes, avertissements)."""
    print(f"# Alerte {regle} (v2, part du RD par zone)")
    vide = pd.DataFrame(columns=CLE_ZONE)
    if historique.empty or "FAB_YEAR_MONTH" not in historique.columns:
        print("## 0 alerte(s) COHORTE : pas de mois de fabrication dans les retours")
        return vide, []
    h = historique.copy()
    fab = pd.to_numeric(h["FAB_YEAR_MONTH"], errors="coerce")
    h = h[fab.notna() & (fab % 100).between(1, 12)]
    fab = fab[h.index].astype(int)
    h["TRIMESTRE"] = pd.PeriodIndex([f"{a}Q{t}" for a, t in zip(fab // 100, (fab % 100 - 1) // 3 + 1)], freq="Q")
    h["TRANCHE"] = (pd.to_numeric(h["AGE_MONTH"]) // COHORTE_TRANCHE_MOIS).astype(int)
    fin_q = pd.Period(pd.Timestamp(fin) if fin is not None else pd.Timestamp.today(), freq="Q")
    h = h[(h["TRIMESTRE"] <= fin_q) & (h["TRIMESTRE"] > fin_q - COHORTE_PROFONDEUR)]
    cases = _cases_declenchees(historique, charges)
    if h.empty or cases.empty:
        print("## 0 alerte(s) COHORTE : pas de retours de fabrications récentes")
        return vide, []
    xq = h.groupby(CLE_ZONE + ["TRIMESTRE", "TRANCHE"])["N_RETURNS"].sum().rename("X")
    nq = h.groupby(CELLULE + ["TRIMESTRE", "TRANCHE"])["N_RETURNS"].sum().rename("N").reset_index()
    xt = h.groupby(CLE_ZONE + ["TRANCHE"])["N_RETURNS"].sum().rename("XT")
    nt = h.groupby(CELLULE + ["TRANCHE"])["N_RETURNS"].sum().rename("NT")
    # repli quand une tranche d'âge n'a pas assez d'autres fabrications : la part toutes tranches confondues
    x_tot = h.groupby(CLE_ZONE)["N_RETURNS"].sum().rename("X_TOT")
    n_tot = h.groupby(CELLULE)["N_RETURNS"].sum().rename("N_TOT")
    xq_tot = h.groupby(CLE_ZONE + ["TRIMESTRE"])["N_RETURNS"].sum().rename("XQ_TOT")
    nq_tot = h.groupby(CELLULE + ["TRIMESTRE"])["N_RETURNS"].sum().rename("NQ_TOT")
    g = cases[CLE_ZONE].merge(nq[nq["TRIMESTRE"] > fin_q - COHORTE_TESTES], on=CELLULE, how="inner")
    g = g.join(xq, on=CLE_ZONE + ["TRIMESTRE", "TRANCHE"]).join(xt, on=CLE_ZONE + ["TRANCHE"]).join(
        nt, on=CELLULE + ["TRANCHE"]).join(x_tot, on=CLE_ZONE).join(n_tot, on=CELLULE).join(
        xq_tot, on=CLE_ZONE + ["TRIMESTRE"]).join(nq_tot, on=CELLULE + ["TRIMESTRE"])
    g = g.fillna({"X": 0.0, "XT": 0.0, "XQ_TOT": 0.0, "X_TOT": 0.0})
    n_autres = g["NT"] - g["N"]
    n_autres_global = g["N_TOT"] - g["NQ_TOT"]
    p_global = (g["X_TOT"] - g["XQ_TOT"] + 0.5) / (n_autres_global + 1.0)
    g["P"], g["NREF"] = _part_de_reference(g["XT"] - g["X"], n_autres, p_global)
    g = g[(g["N_TOT"] - g["NQ_TOT"]) > 0]
    if g.empty:
        print("## 0 alerte(s) COHORTE : pas d'autres trimestres de fabrication à comparer")
        return vide, []
    c = _attendu(g, CLE_ZONE + ["TRIMESTRE"], "N", "X").reset_index()
    c = c[c["OBSERVED"] > 0]
    c["RATIO"] = c["OBSERVED"] / c["EXPECTED"]
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (c["OBSERVED"] - c["EXPECTED"]) / np.sqrt(c["VARIANCE"])
    p = np.clip(norm.sf(z) * COHORTE_TESTES, 1e-300, 1.0)
    c["SIGMA"] = np.clip(norm.isf(p), -10, 40)
    c = c.sort_values("SIGMA", ascending=False).drop_duplicates(CLE_ZONE)
    c = c.merge(cases, on=CLE_ZONE, how="inner")
    c = _completer(c, historique)
    c, tourne, avert = _decider(c, source, regle, defauts, perimetres)
    alerte = decider(diagnostic, regle, c, [
        (COUPE, tourne), (INACTIF, c["ACTIVE"] == 1),
        ("rapport observé / attendu sous le seuil", c["RATIO"] >= c["THRESHOLD"]),
        ("écart sous le seuil en écarts-types", c["SIGMA"] > c["Z_THRESHOLD"], True),
        ("moins de MIN_RETURNS retours du RD dans le trimestre", c["OBSERVED"] >= c["MIN_RETURNS"]),
    ], score=c["SIGMA"], seuil=c["Z_THRESHOLD"])
    a = c[alerte].copy()
    a["INFO"] = [f"fabrication {str(t).replace('Q', ' T')} : {o:.0f} retours du RD contre {e:.1f} attendus à âge "
                 "égal d'après les autres fabrications du CAI"
                 for t, o, e in zip(a["TRIMESTRE"], a["OBSERVED"], a["EXPECTED"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE=regle, VALUE=a["RATIO"], SCORE=a["SIGMA"])
    print(f"## {len(a)} alerte(s) {regle}")
    return a.reset_index(drop=True), avert


__all__ = ["charges_du_mois", "executer_cohorte", "executer_cusum", "executer_emergence", "part_du_cluster",
           "preparer_historique"]
