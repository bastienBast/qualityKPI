"""Alertes v2 rapportées aux ventes : FUNNEL et PROJECTION.

Même maille que les autres algorithmes (CAI × zone × groupe de dommage RD × type de vie) et même référence que
Delta N : le **cluster du CAI, sans le CAI** (sinon la catégorie TB × ligne produit), dans la même zone.

Les ventes sont celles de pneus neufs (BI1_F_SALES : premières montes + remplacement + provisioning) : ces
deux règles portent sur les types de vie N (neuf) et C (carcasse, toutes vies), pas sur R (rechapé seul).
Zone « # » pour les lignes produit AV, AG, GC, comme pour les retours.

FUNNEL (taux de retour compte tenu du volume)
    Sur les 18 derniers mois (la même fenêtre que Delta N) : x = retours du RD (date de retour), S = ventes du
    CAI dans la zone (mois de vente). Taux de la référence p = (retours du RD du cluster − x) / (ventes du cluster − S) ; attendu E = S·p.
    z = (x − E) / √(E·φ), φ = surdispersion entre CAI du cluster (au moins 1). C'est le funnel plot : les limites
    dépendent du volume, un petit CAI ne déclenche pas sur un ou deux retours.
    Alerte si taux du CAI / taux du cluster ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3), x ≥ MIN_RETURNS (5) et au
    moins un retour du RD chargé le dernier mois.
    Limite assumée : c'est un **taux brut** (retours d'aujourd'hui / ventes récentes). Les retours viennent de
    pneus vendus il y a 1 à 4 ans : un CAI en fin de vie (ventes en baisse) paraît plus haut qu'il n'est, un CAI
    en forte croissance plus bas. PROJECTION fait la comparaison juste (même cohorte, même âge) ; quand FUNNEL
    déclenche seul, regarder d'abord si le CAI est en fin de vie.

PROJECTION (cohortes récentes projetées à maturité)
    Cohorte = année de fabrication du pneu retourné, rapportée aux ventes de la même année (approximation
    usuelle de la TEV : on vend l'année où l'on fabrique). Pour les 3 dernières cohortes, le CAI est comparé au
    cluster **de la même cohorte** : même âge, donc pas d'extrapolation dans la décision. E = ventes de la
    cohorte du CAI × taux de la cohorte du cluster (sans le CAI) ; z comme FUNNEL.
    ppM projeté à maturité (5 ans) = ppM à maturité du cluster × (x / E), le ppM à maturité du cluster venant de
    sa courbe de vieillissement (taux par année d'âge, moyenné sur ses cohortes plus anciennes) : c'est un
    chain-ladder qui emprunte la courbe du cluster.
    Alerte (pire cohorte de la case) si x / E ≥ THRESHOLD (1,5), z > Z_THRESHOLD (3), x ≥ MIN_RETURNS (5) et au
    moins un retour du RD chargé le dernier mois.
    Lecture : PROJECTION_HISTORIQUE_ANS (6) ans de retours, **agrégés dans Oracle** par CAI × zone × RD × vie ×
    année de fabrication × année d'âge (sql/v2/retours_projection_v2.sql) : quelques dizaines de milliers de
    lignes au lieu de millions.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from .delta_n import EXCLUSIONS
from .journal import COUPE, INACTIF, decider
from .parametres import choisir_parametres, choisir_regles
from .preparation import LIGNES_SANS_ZONE

CLE = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
VIES = ("N", "C")
FUNNEL_MOIS = 18
PROJECTION_COHORTES = 3          # dernières années de fabrication testées
PROJECTION_HISTORIQUE_ANS = 6    # profondeur des retours lus (courbe de vieillissement du cluster)
PROJECTION_AGES = 5              # maturité : 5 années d'âge
MIN_CASES_PHI = 20


def _ym(date) -> int:
    d = pd.Timestamp(date)
    return d.year * 100 + d.month


def lire_ventes(source, depuis) -> pd.DataFrame | None:
    """Ventes par CAI × zone × mois (QTY), zone « # » pour AV/AG/GC ; None si la source n'a pas de ventes."""
    if not hasattr(source, "ventes_alertes"):
        return None
    v = source.ventes_alertes(_ym(depuis))
    if v is None or v.empty:
        return v
    v = v.copy()
    v.columns = [str(c).upper() for c in v.columns]
    v["CAI"] = v["CAI"].astype(str).str.strip()
    v["YEAR_MONTH"] = pd.to_numeric(v["YEAR_MONTH"], errors="coerce")
    v["QTY"] = pd.to_numeric(v["QTY"], errors="coerce").fillna(0.0)
    if "PRODUCT_LINE_TB" in v.columns:
        v.loc[v["PRODUCT_LINE_TB"].isin(LIGNES_SANS_ZONE), "GEOGRAPHIC_AREA_C"] = "#"
    return v.dropna(subset=["YEAR_MONTH", "GEOGRAPHIC_AREA_C"])


def references_des_cai(retours: pd.DataFrame, ventes: pd.DataFrame, source=None) -> pd.Series:
    """REFERENCE de chaque CAI vendu : son cluster (table des clusters, sinon celui vu dans les retours), sinon sa
    catégorie TB × ligne produit — comme :func:`qualikpi.alerting.v2.reference`."""
    cl = None
    if source is not None and hasattr(source, "carte_clusters") and getattr(source, "_source_clusters", None) is not None:
        cl = source.carte_clusters()
    if cl is None or len(cl) == 0:
        cl = retours.dropna(subset=["CLUSTER_RESULT"]).groupby("CAI")["CLUSTER_RESULT"].first() \
            if "CLUSTER_RESULT" in retours.columns else pd.Series(dtype=object)
    cat = ventes.groupby("CAI")[["CATEGORY_TB", "PRODUCT_LINE_TB"]].first() \
        if {"CATEGORY_TB", "PRODUCT_LINE_TB"} <= set(ventes.columns) else None
    vus = retours.groupby("CAI")["REFERENCE"].first()
    cais = pd.Index(ventes["CAI"].unique())
    ref = pd.Series(index=cais, dtype=object)
    c = cais.map(lambda k: cl.get(k) if k in cl.index else None)
    ref[:] = [f"cluster:{str(x).strip()}" if x is not None and pd.notna(x) and str(x).strip() else None for x in c]
    manque = ref.isna()
    if cat is not None:
        ref[manque] = [f"catégorie:{cat.loc[k, 'CATEGORY_TB']}|{cat.loc[k, 'PRODUCT_LINE_TB']}" if k in cat.index
                       else None for k in ref.index[manque]]
    manque = ref.isna()
    ref[manque] = ref.index[manque].map(lambda k: vus.get(k))
    return ref


def _phi(cases: pd.DataFrame, groupe: list[str]) -> pd.Series:
    d = cases[cases["EXPECTED"] >= 1].copy()
    d["_z0"] = (d["OBSERVED"] - d["EXPECTED"]) / np.sqrt(d["EXPECTED"])

    def phi(z):
        z = z.to_numpy()
        if len(z) < MIN_CASES_PHI:
            return 1.0
        return float(max(1.0, (1.4826 * np.median(np.abs(z - np.median(z)))) ** 2))
    return d.groupby(groupe)["_z0"].apply(phi).rename("PHI")


def _attributs(retours: pd.DataFrame) -> pd.DataFrame:
    return retours.groupby("CAI")[["CATEGORY_TB", "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT",
                                   "REFERENCE"]].first()


def _ard(retours: pd.DataFrame) -> pd.Series:
    return retours.groupby("RD_DAMAGE_GROUP_C")["ARD_DAMAGE_GROUP_C"].first()


def _comparer(c: pd.DataFrame, groupe_ref: list[str]) -> pd.DataFrame:
    """OBSERVED (x), S (ventes du CAI), X_REF, S_REF (cluster, CAI compris) -> P, EXPECTED, RATIO, Z."""
    c = c.copy()
    s_autres = c["S_REF"] - c["S"]
    with np.errstate(divide="ignore", invalid="ignore"):
        c["P"] = np.where(s_autres > 0, (c["X_REF"] - c["OBSERVED"]) / s_autres, np.nan)
    c = c[c["P"].notna() & (c["P"] > 0) & (c["S"] > 0)].copy()
    c["EXPECTED"] = c["S"] * c["P"]
    c = c.join(_phi(c, groupe_ref), on=groupe_ref)
    c["PHI"] = c["PHI"].fillna(1.0)
    c["Z"] = (c["OBSERVED"] - c["EXPECTED"]) / np.sqrt(c["EXPECTED"] * c["PHI"])
    c["RATIO"] = c["OBSERVED"] / c["EXPECTED"]
    return c


def _decider(c, source, regle, defauts, perimetres, retours, diagnostic=None):
    c = c.join(_attributs(retours).drop(columns="REFERENCE"), on="CAI")
    c["ARD_DAMAGE_GROUP_C"] = c["RD_DAMAGE_GROUP_C"].map(_ard(retours))
    c, avert = choisir_parametres(c, source.parametres("v2"), regle, defauts)
    tourne, a2 = choisir_regles(c, perimetres, regle)
    alerte = etapes_taux(diagnostic, regle, c, tourne, "Z")
    return c, alerte, avert + a2


def etapes_taux(diagnostic, regle, c, tourne, score: str):
    """Décision commune des algorithmes « rapport + écart » (FUNNEL, PROJECTION, COHORTE, PROJECTION_USINE)."""
    return decider(diagnostic, regle, c, [
        (COUPE, tourne), (INACTIF, c["ACTIVE"] == 1),
        ("aucun retour du RD chargé le dernier mois", c["RETURNS_MONTH"] > 0),
        ("rapport au taux de référence sous le seuil", c["RATIO"] >= c["THRESHOLD"]),
        ("écart sous le seuil en écarts-types", c[score] > c["Z_THRESHOLD"], True),
        ("moins de MIN_RETURNS retours du RD", c["OBSERVED"] >= c["MIN_RETURNS"]),
    ], score=c[score], seuil=c["Z_THRESHOLD"])


def _derniers_retours(retours: pd.DataFrame, date_chargement, charges: pd.Series | None = None) -> pd.Series:
    """Retours du RD chargés le dernier mois (``charges`` si fourni, sinon d'après CREATION_DT)."""
    if charges is not None:
        return charges.rename("RETURNS_MONTH")
    debut = pd.Timestamp(date_chargement).normalize() - relativedelta(months=1)
    r = retours[pd.to_datetime(retours["CREATION_DT"]).dt.normalize() >= debut]
    return r.groupby(CLE)["N_RETURNS"].sum().rename("RETURNS_MONTH")


def executer_funnel(source, retours: pd.DataFrame, ventes: pd.DataFrame | None, date_chargement, date_alerte: str,
                    defauts: dict | None = None, perimetres: pd.DataFrame | None = None,
                    charges: pd.Series | None = None, diagnostic: dict | None = None
                    ) -> tuple[pd.DataFrame, list[str]]:
    """FUNNEL : ``retours`` = retours des 18 derniers mois (date de retour), types de vie N, R, C ;
    ``date_chargement`` : fin de la fenêtre des ventes ; ``charges`` : retours chargés le dernier mois."""
    print("# Alerte FUNNEL (v2)")
    vide = pd.DataFrame(columns=CLE)
    if ventes is None or ventes.empty:
        print("## 0 alerte(s) FUNNEL : pas de ventes")
        return vide, []
    r = retours[retours["LIFE_TYPE"].isin(VIES)]
    if r.empty:
        print("## 0 alerte(s) FUNNEL : pas de retours")
        return vide, []
    fin = pd.Timestamp(date_chargement)
    v = ventes[(ventes["YEAR_MONTH"] > _ym(fin - relativedelta(months=FUNNEL_MOIS)))
               & (ventes["YEAR_MONTH"] <= _ym(fin))].copy()
    v["REFERENCE"] = v["CAI"].map(references_des_cai(r, v, source))
    s = v.groupby(["CAI", "GEOGRAPHIC_AREA_C"])["QTY"].sum().rename("S")
    s_ref = v.groupby(["GEOGRAPHIC_AREA_C", "REFERENCE"])["QTY"].sum().rename("S_REF")
    c = r.groupby(CLE + ["REFERENCE"])["N_RETURNS"].sum().rename("OBSERVED").reset_index()
    groupe = ["GEOGRAPHIC_AREA_C", "REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C"]
    c = c.join(c.groupby(groupe)["OBSERVED"].sum().rename("X_REF"), on=groupe)
    c = c.join(s, on=["CAI", "GEOGRAPHIC_AREA_C"]).join(s_ref, on=["GEOGRAPHIC_AREA_C", "REFERENCE"])
    c[["S", "S_REF"]] = c[["S", "S_REF"]].fillna(0.0)
    c = _comparer(c, ["REFERENCE", "LIFE_TYPE"])
    c = c.join(_derniers_retours(r, fin, charges), on=CLE)
    c["RETURNS_MONTH"] = c["RETURNS_MONTH"].fillna(0.0)
    c, alerte, avert = _decider(c, source, "FUNNEL", defauts, perimetres, r, diagnostic)
    a = c[alerte].copy()
    a["INFO"] = [f"taux brut du RD {1e6 * x / s:,.0f} ppM sur {FUNNEL_MOIS} mois contre {1e6 * p:,.0f} ppM pour "
                 f"{ref} ({s:,.0f} vendus)".replace(",", " ")
                 for x, s, p, ref in zip(a["OBSERVED"], a["S"], a["P"], a["REFERENCE"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="FUNNEL", VALUE=a["RATIO"], SCORE=a["Z"])
    print(f"## {len(a)} alerte(s) FUNNEL")
    return a.reset_index(drop=True), avert


def maturite_reference(retours: pd.DataFrame, ventes_an: pd.DataFrame, annee_courante: int) -> pd.Series:
    """ppM à maturité (somme des taux par année d'âge 0..PROJECTION_AGES−1) par zone × REFERENCE × vie × RD,
    sur les cohortes du cluster dont l'année d'âge est complètement observée (CAI compris : c'est une forme
    de courbe, pas le niveau de référence)."""
    r = retours if "AGE_AN" in retours.columns else retours.assign(AGE_AN=(retours["AGE_MONTH"] // 12).astype(int))
    r = r[(r["AGE_AN"] < PROJECTION_AGES) & (r["YEAR_NUM"] + r["AGE_AN"] + 1 <= annee_courante)]
    groupe = ["GEOGRAPHIC_AREA_C", "REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C"]
    x = r.groupby(groupe + ["YEAR_NUM", "AGE_AN"])["N_RETURNS"].sum().rename("X").reset_index()
    x = x.join(ventes_an.groupby(["GEOGRAPHIC_AREA_C", "REFERENCE", "ANNEE"])["QTY"].sum().rename("S"),
               on=["GEOGRAPHIC_AREA_C", "REFERENCE", "YEAR_NUM"])
    x = x[x["S"] > 0]
    x["TAUX"] = x["X"] / x["S"]
    return x.groupby(groupe + ["AGE_AN"])["TAUX"].mean().groupby(groupe).sum().rename("PPM_MATURITE_REF") * 1e6


def executer_projection(source, retours: pd.DataFrame, ventes: pd.DataFrame | None, date_chargement,
                        date_alerte: str, defauts: dict | None = None, perimetres: pd.DataFrame | None = None,
                        charges: pd.Series | None = None, diagnostic: dict | None = None
                        ) -> tuple[pd.DataFrame, list[str]]:
    """PROJECTION : ``retours`` = retours des PROJECTION_HISTORIQUE_ANS dernières années (date de retour),
    agrégés (:func:`lire_retours_projection`) ; ``charges`` : retours chargés le dernier mois (déclencheur)."""
    print("# Alerte PROJECTION (v2)")
    vide = pd.DataFrame(columns=CLE)
    if ventes is None or ventes.empty:
        print("## 0 alerte(s) PROJECTION : pas de ventes")
        return vide, []
    r = retours[retours["LIFE_TYPE"].isin(VIES)].dropna(subset=["YEAR_NUM"]).copy()
    if r.empty:
        print("## 0 alerte(s) PROJECTION : pas de retours")
        return vide, []
    r["YEAR_NUM"] = r["YEAR_NUM"].astype(int)
    fin = pd.Timestamp(date_chargement)
    annee = fin.year
    v = ventes.assign(ANNEE=(ventes["YEAR_MONTH"] // 100).astype(int))
    v["REFERENCE"] = v["CAI"].map(references_des_cai(r, v, source))
    maturite = maturite_reference(r, v, annee)

    jeunes = list(range(annee - PROJECTION_COHORTES + 1, annee + 1))
    rj = r[r["YEAR_NUM"].isin(jeunes)]
    if rj.empty:
        print("## 0 alerte(s) PROJECTION : pas de retours des cohortes récentes")
        return vide, []
    s = v.groupby(["CAI", "GEOGRAPHIC_AREA_C", "ANNEE"])["QTY"].sum().rename("S")
    s_ref = v.groupby(["GEOGRAPHIC_AREA_C", "REFERENCE", "ANNEE"])["QTY"].sum().rename("S_REF")
    c = rj.groupby(CLE + ["REFERENCE", "YEAR_NUM"])["N_RETURNS"].sum().rename("OBSERVED").reset_index()
    groupe = ["GEOGRAPHIC_AREA_C", "REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C", "YEAR_NUM"]
    c = c.join(c.groupby(groupe)["OBSERVED"].sum().rename("X_REF"), on=groupe)
    c = c.join(s, on=["CAI", "GEOGRAPHIC_AREA_C", "YEAR_NUM"]).join(
        s_ref, on=["GEOGRAPHIC_AREA_C", "REFERENCE", "YEAR_NUM"])
    c[["S", "S_REF"]] = c[["S", "S_REF"]].fillna(0.0)
    c = _comparer(c, ["REFERENCE", "LIFE_TYPE"])
    c = c.join(maturite, on=["GEOGRAPHIC_AREA_C", "REFERENCE", "LIFE_TYPE", "RD_DAMAGE_GROUP_C"])
    c["PPM_PROJETE"] = c["PPM_MATURITE_REF"] * c["RATIO"]
    # pire cohorte de chaque case
    c = c.sort_values("Z", ascending=False).drop_duplicates(CLE)
    c = c.join(_derniers_retours(r, fin, charges), on=CLE)
    c["RETURNS_MONTH"] = c["RETURNS_MONTH"].fillna(0.0)
    c, alerte, avert = _decider(c, source, "PROJECTION", defauts, perimetres, r, diagnostic)
    a = c[alerte].copy()

    def info(y, ratio, proj, ref):
        if pd.notna(proj) and pd.notna(ref):
            return (f"cohorte {int(y)} : ppM projeté à {PROJECTION_AGES} ans {proj:,.0f} contre {ref:,.0f} pour "
                    f"le cluster (×{ratio:.1f})").replace(",", " ")
        return f"cohorte {int(y)} : ×{ratio:.1f} le taux du cluster au même âge (pas de courbe de maturité)"
    a["INFO"] = [info(*t) for t in zip(a["YEAR_NUM"], a["RATIO"], a["PPM_PROJETE"], a["PPM_MATURITE_REF"])]
    a = a.assign(ALERT_DATE=date_alerte, RULE="PROJECTION", VALUE=a["PPM_PROJETE"], SCORE=a["Z"])
    print(f"## {len(a)} alerte(s) PROJECTION")
    return a.reset_index(drop=True), avert


def lire_retours_projection(source, fin) -> pd.DataFrame:
    """Retours des PROJECTION_HISTORIQUE_ANS dernières années (date de retour), types de vie N et C, agrégés par
    CAI × zone × RD × vie × année de fabrication × année d'âge (AGE_AN), avec REFERENCE."""
    from .v2 import reference

    if not hasattr(source, "retours_projection"):
        return pd.DataFrame()
    debut = pd.Timestamp(fin).normalize() - relativedelta(years=PROJECTION_HISTORIQUE_ANS)
    ops = {"N": "=", "C": ">="}
    morceaux = [source.retours_projection({"retour_depuis": debut, "rang_rechapage": ops[v], **EXCLUSIONS}, v)
                for v in VIES]
    r = pd.concat([m for m in morceaux if m is not None and not m.empty], ignore_index=True) if any(
        m is not None and not m.empty for m in morceaux) else pd.DataFrame()
    if r.empty:
        return r
    for c in ("SCULPTURE_C", "CLUSTER_RESULT"):
        if c not in r.columns:
            r[c] = pd.NA
    r = r.dropna(subset=["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "YEAR_NUM", "AGE_AN", "N_RETURNS"])
    return r.assign(REFERENCE=reference(r))


__all__ = ["executer_funnel", "executer_projection", "lire_retours_projection", "lire_ventes", "maturite_reference",
           "references_des_cai"]
