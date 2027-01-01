"""Banc d'essai des algorithmes d'alerte : un scénario fictif aux anomalies connues, les mêmes données pour tous
les algorithmes, le résultat attendu calculé à l'avance, et une sauvegarde pour rejouer plus tard.

Tout se passe en mémoire (:class:`~qualikpi.alerting.sources.SourceMemoire`) : rien n'est lu ni écrit en base
pendant le calcul. Les CAI sont fictifs (990001…), mais rattachés à des **codes réels** (sculptures, clusters,
lignes produit, catégories, zones, pays, RD, ARD) pour que les vraies tables de paramètres s'appliquent. La
sculpture et le cluster ne contiennent que les CAI du scénario : les références des algorithmes sont donc
connues, et le résultat attendu ne dépend d'aucune vraie donnée.

Utilisation ::

    from qualikpi.alerting import banc
    sc = banc.generer_scenario()                                   # codes par défaut, ou banc.Codes(...)
    res = banc.lancer(sc, banc.ALGORITHMES)                         # {algorithme: alertes}
    controle = banc.evaluer(sc, res)                                # une ligne par cas × algorithme, ✅ / ❌
    banc.enregistrer(sc, res, "sandbox/scenarios/essai_1")          # rejouer : banc.rejouer("…/essai_1")

Cas injectés (``CAS``) : un saut le dernier mois (Delta N), des manifestations Q/L/Z (CSBO+), une dérive lente
sur 6 mois (CUSUM), un RD nouveau (EMERGENCE), un trimestre de fabrication (COHORTE), une année de fabrication
(PROJECTION), un taux élevé sur 12 mois (FUNNEL). Les autres CAI sont des témoins : aucune alerte attendue.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .csbo import ARDS, MANIFESTATIONS
from .parametres import FILTRES, choisir_parametres, choisir_regles
from .sources import SourceMemoire

#: algorithmes proposés : nom affiché -> (version, règle)
ALGORITHMES = {
    "Delta N v1": ("v1", "DELTA_N"),
    "CSBO+ v1": ("v1", "CSBO"),
    "Delta N v2": ("v2", "DELTA_N"),
    "CSBO v2": ("v2", "CSBO"),
    "CUSUM v2": ("v2", "CUSUM"),
    "EMERGENCE v2": ("v2", "EMERGENCE"),
    "FUNNEL v2": ("v2", "FUNNEL"),
    "PROJECTION v2": ("v2", "PROJECTION"),
    "PROJECTION_USINE v2": ("v2", "PROJECTION_USINE"),
    "COHORTE v2": ("v2", "COHORTE"),
    "COHORTE_PART v2": ("v2", "COHORTE_PART"),
}
#: usines du scénario : les CAI y sont répartis en alternance (un CAI = une usine)
USINES = ("U1", "U2")
CLE = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C"]
COLONNES_ALERTES = ["ALGORITHME", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "VALUE", "SCORE",
                    "THRESHOLD", "METHOD", "PARAM_ID", "INFO"]
#: taux de retour sur la vie du pneu par rôle de RD (r1, r2, r3) ; le 4e RD n'apparaît que dans le cas EMERGENCE
TAUX_RD = (1.0e-3, 2.0e-3, 0.6e-3)
FORME, ECHELLE = 1.8, 24.0          # délai de retour (Weibull, en mois)
PART_QLZ = 0.03                     # part des retours avec une manifestation Q / L / Z (hors cas CSBO+)
MOIS_HISTORIQUE = 84                # 7 ans de fabrication (PROJECTION a besoin de cohortes mûres à 5 ans)
FORMAT_DATE_ALERTE = "%d/%m/%Y"


# ============================================================================ codes du scénario
@dataclass
class Codes:
    """Codes réels sur lesquels on pose les CAI fictifs.

    ``sculptures`` : {sculpture: (cluster, ligne produit, catégorie)} ; les CAI sont répartis à parts égales.
    ``zones`` : {zone: [pays]}. ``rds`` : {RD: ARD}, dans l'ordre r1, r2, r3, r4 (r4 = RD « nouveau ») ; le RD du
    cas CSBO+ (r3) doit avoir un ARD suivi par CSBO+ (3, 4 ou 9).
    """

    sculptures: dict = field(default_factory=lambda: {"S01": ("K1", "PL", "C1"), "S02": ("K1", "PL", "C1"),
                                                      "S03": ("K2", "PL", "C2")})
    zones: dict = field(default_factory=lambda: {"EU": ["FR", "DE"], "NA": ["US", "CA"]})
    rds: dict = field(default_factory=lambda: {"G1": "3", "G2": "3", "G3": "4", "G9": "9"})
    cai_depart: int = 990001
    n_cai: int = 30
    ventes_mensuelles: float = 4000.0     # pneus vendus par CAI × pays × mois

    def verifier(self) -> list[str]:
        """Problèmes bloquants (liste vide = codes utilisables)."""
        p = []
        if len(self.sculptures) < 2:
            p.append("Il faut au moins 2 sculptures.")
        if len(self.zones) < 1 or any(not v for v in self.zones.values()):
            p.append("Il faut au moins une zone, chacune avec au moins un pays.")
        if len(self.rds) < 4:
            p.append("Il faut 4 RD : r1, r2, r3 (CSBO+) et r4 (RD nouveau, EMERGENCE).")
        elif str(list(self.rds.values())[2]) not in ARDS:
            p.append(f"Le 3e RD (cas CSBO+) doit avoir un ARD parmi {ARDS} : CSBO+ ne regarde que ceux-là.")
        if self.n_cai < 3 * len(self.sculptures) or self.n_cai < len(CAS) + 6:
            p.append(f"Trop peu de CAI : au moins 3 par sculpture et {len(CAS) + 6} au total.")
        return p

    def zone(self, rang: int) -> str:
        """Zone du cas : 1re zone (rang 0) ou 2e zone (rang 1, la 1re s'il n'y en a qu'une)."""
        zs = list(self.zones)
        return zs[min(rang, len(zs) - 1)]


def proposer_codes(parametres_v2: pd.DataFrame | None = None, referentiel_cai: pd.DataFrame | None = None,
                   rd_ard: pd.DataFrame | None = None, pays: pd.DataFrame | None = None) -> Codes:
    """Codes par défaut tirés des tables de l'utilisateur : les sculptures, clusters, zones et RD les plus
    présents dans la table de paramètres v2, complétés par le référentiel. Sans table : :class:`Codes` par défaut.

    ``referentiel_cai`` : CAI, SCULPTURE_C, PRODUCT_LINE_TB, CATEGORY_TB, CLUSTER_RESULT ; ``rd_ard`` :
    RD_DAMAGE_GROUP_C, ARD_DAMAGE_GROUP_C ; ``pays`` : COUNTRY_C, GEOGRAPHIC_AREA_C.
    """
    defaut = Codes()
    p = parametres_v2 if parametres_v2 is not None else pd.DataFrame()
    p = p.rename(columns=str.upper)

    def frequents(col, n, exclure=("", "*", "#")):
        if col not in p.columns:
            return []
        s = p[col].dropna().astype(str).str.strip()
        return [v for v in s[~s.isin(exclure)].value_counts().index][:n]

    # sculptures : celles de la table de paramètres, sinon les plus grosses des clusters les plus paramétrés
    sculptures = {}
    ref = referentiel_cai.rename(columns=str.upper) if referentiel_cai is not None else pd.DataFrame()
    if not ref.empty and {"SCULPTURE_C", "PRODUCT_LINE_TB", "CATEGORY_TB"} <= set(ref.columns):
        ref = ref.dropna(subset=["SCULPTURE_C"]).astype({"SCULPTURE_C": str})
        if "CLUSTER_RESULT" not in ref.columns:
            ref["CLUSTER_RESULT"] = None
        par_sculpt = (ref.groupby("SCULPTURE_C")
                      .agg(CLUSTER_RESULT=("CLUSTER_RESULT", lambda s: s.mode().iloc[0] if s.notna().any() else None),
                           PRODUCT_LINE_TB=("PRODUCT_LINE_TB", lambda s: s.mode().iloc[0] if s.notna().any() else None),
                           CATEGORY_TB=("CATEGORY_TB", lambda s: s.mode().iloc[0] if s.notna().any() else None),
                           N=("SCULPTURE_C", "size")))
        candidates = [s for s in frequents("SCULPTURE_C", 10) if s in par_sculpt.index]
        clusters = [c for c in frequents("CLUSTER_RESULT", 5)] or \
            list(par_sculpt["CLUSTER_RESULT"].dropna().value_counts().index[:2])
        for c in clusters[:2]:
            dans = par_sculpt[par_sculpt["CLUSTER_RESULT"] == c].sort_values("N", ascending=False)
            candidates += [s for s in dans.index[:2] if s not in candidates]
        if len(candidates) < 3:
            candidates += [s for s in par_sculpt.sort_values("N", ascending=False).index if s not in candidates]
        for s in candidates[:3]:
            r = par_sculpt.loc[s]
            sculptures[s] = (r["CLUSTER_RESULT"] or "K_" + s, r["PRODUCT_LINE_TB"] or "PL", r["CATEGORY_TB"] or "C1")
    if len(sculptures) < 2:
        sculptures = defaut.sculptures

    zones = {}
    pays = pays.rename(columns=str.upper) if pays is not None else pd.DataFrame()
    zz = frequents("GEOGRAPHIC_AREA_C", 2)
    if not pays.empty:
        pays = pays.dropna().astype(str).drop_duplicates()
        zz = [z for z in zz if z in set(pays["GEOGRAPHIC_AREA_C"])] or \
            list(pays["GEOGRAPHIC_AREA_C"].value_counts().index[:2])
        for z in zz[:2]:
            zones[z] = sorted(pays.loc[pays["GEOGRAPHIC_AREA_C"] == z, "COUNTRY_C"].unique())[:2]
    if not zones:
        zones = defaut.zones

    rds = {}
    rd_ard = rd_ard.rename(columns=str.upper) if rd_ard is not None else pd.DataFrame()
    if not rd_ard.empty:
        ard_de = dict(zip(rd_ard["RD_DAMAGE_GROUP_C"].astype(str), rd_ard["ARD_DAMAGE_GROUP_C"].astype(str)))
        cand = [r for r in frequents("RD_DAMAGE_GROUP_C", 20) if r in ard_de] + list(ard_de)
        cand = list(dict.fromkeys(cand))
        csbo = next((r for r in cand if ard_de[r] in ARDS), None)
        autres = [r for r in cand if r != csbo]
        if csbo and len(autres) >= 3:
            for r in (autres[0], autres[1], csbo, autres[2]):
                rds[r] = ard_de[r]
    if len(rds) < 4:
        rds = defaut.rds
    return Codes(sculptures=sculptures, zones=zones, rds=rds)


# ============================================================================ cas injectés
#: un cas = une anomalie sur (CAI, zone, RD) ; ``attendus`` : les algorithmes qui doivent alerter ; les autres
#: sont « indifférents » sur ce cas (ils peuvent réagir ou non sans erreur). Chaque cas a son propre couple zone ×
#: RD : une anomalie ne déforme pas la référence (cluster sans le CAI) d'un autre cas.
CAS = [
    {"CAS": "SAUT", "rang": 0, "zone": 0, "rd": 0, "titre": "Saut le dernier mois : +15 fois le mois habituel (au moins 60)",
     "attendus": ["Delta N v1", "Delta N v2"], "mesure": "Delta N ≈ retours ajoutés le dernier mois"},
    {"CAS": "CSBO", "rang": 1, "zone": 0, "rd": 2, "titre": "30 retours Q / L / Z le dernier mois",
     "attendus": ["CSBO+ v1", "CSBO v2"], "mesure": "retours Q/L/Z du mois"},
    {"CAS": "DERIVE", "rang": 2, "zone": 0, "rd": 1, "titre": "Dérive lente : ×2,2 depuis 6 mois",
     "attendus": ["CUSUM v2"], "mesure": "statistique CUSUM au-dessus du seuil (5 par défaut)"},
    {"CAS": "NOUVEAU", "rang": 3, "zone": 0, "rd": 3, "titre": "RD nouveau : 8 retours par mois depuis 3 mois",
     "attendus": ["EMERGENCE v2"], "mesure": "RD absent avant : rapport élevé (999 s'il n'a jamais été vu)"},
    {"CAS": "COHORTE", "rang": 4, "zone": 1, "rd": 2, "titre": "Trimestre de fabrication ×4 (il y a 6 trimestres), toutes zones",
     "attendus": ["COHORTE v2", "COHORTE_PART v2"],
     "mesure": "COHORTE : rapport des ppM du trimestre / trimestres plus anciens (usine) ; COHORTE_PART : rapport "
               "des parts du RD, ce trimestre / les autres (zone)"},
    {"CAS": "PROJECTION", "rang": 5, "zone": 1, "rd": 0, "titre": "Année de fabrication précédente ×3",
     "attendus": ["PROJECTION v2"], "mesure": "ppM projeté à 5 ans ≈ 3 × celui du cluster"},
    {"CAS": "FUNNEL", "rang": 6, "zone": 1, "rd": 1, "titre": "Taux ×5 sur les 12 derniers mois",
     "attendus": ["FUNNEL v2"], "mesure": "rapport des taux CAI / cluster sur 18 mois ((12 × 5 + 6) / 18)"},
]


@dataclass
class Scenario:
    """Données d'un scénario : retours (format de :class:`SourceMemoire`), ventes, production, référentiel CAI,
    cas injectés (une ligne par cas, avec la valeur attendue) et date de chargement."""

    retours: pd.DataFrame
    ventes: pd.DataFrame
    production: pd.DataFrame
    cais: pd.DataFrame
    cas: pd.DataFrame
    fin: pd.Timestamp
    codes: Codes
    seed: int = 0

    @property
    def date_alerte(self) -> str:
        return self.fin.strftime(FORMAT_DATE_ALERTE)

    def temoins(self) -> list[str]:
        return sorted(set(self.cais["CAI"]) - set(self.cas["CAI"]))


def _ym(i: int) -> int:
    return (i // 12) * 100 + i % 12 + 1


def generer_scenario(codes: Codes | None = None, fin=None, seed: int = 0) -> Scenario:
    """Scénario fictif : ventes constantes par CAI × pays × mois, retours Poisson (taux par RD × délai Weibull),
    puis les cas de ``CAS``. ``fin`` : date de chargement (défaut : aujourd'hui). Même ``seed`` = mêmes données."""
    codes = codes or Codes()
    pb = codes.verifier()
    if pb:
        raise ValueError("Codes du scénario : " + " ".join(pb))
    rng = np.random.default_rng(seed)
    fin = pd.Timestamp(fin if fin is not None else dt.date.today()).normalize()
    m_fin = fin.year * 12 + fin.month - 1
    m0 = m_fin - MOIS_HISTORIQUE + 1

    # référentiel : CAI répartis sur les sculptures, les cas en premier sur des sculptures différentes
    sculpts = list(codes.sculptures)
    cais = pd.DataFrame({"CAI": [str(codes.cai_depart + i) for i in range(codes.n_cai)]})
    cais["SCULPTURE_C"] = [sculpts[i % len(sculpts)] for i in range(codes.n_cai)]
    cais["CLUSTER_RESULT"] = cais["SCULPTURE_C"].map(lambda s: codes.sculptures[s][0])
    cais["PRODUCT_LINE_TB"] = cais["SCULPTURE_C"].map(lambda s: codes.sculptures[s][1])
    cais["CATEGORY_TB"] = cais["SCULPTURE_C"].map(lambda s: codes.sculptures[s][2])
    cais["PLANT_C"] = [USINES[i % len(USINES)] for i in range(codes.n_cai)]
    zone_de = {p: z for z, ps in codes.zones.items() for p in ps}
    pays = list(zone_de)
    rds = list(codes.rds)
    ard_de = {r: str(a) for r, a in codes.rds.items()}

    # ventes : volume propre à chaque CAI (±20 %), constant dans le temps
    vol_cai = codes.ventes_mensuelles * rng.uniform(0.8, 1.2, codes.n_cai)
    mois = np.arange(m0, m_fin + 1)
    ventes = pd.DataFrame([(c, p, zone_de[p], _ym(m), round(v)) for c, v in zip(cais["CAI"], vol_cai)
                           for p in pays for m in mois],
                          columns=["CAI", "COUNTRY_C", "GEOGRAPHIC_AREA_C", "YEAR_MONTH", "QTY"])
    ventes["QTY"] = ventes["QTY"].astype(float)
    production = (ventes.groupby(["CAI", "YEAR_MONTH"], as_index=False)["QTY"].sum()
                  .rename(columns={"YEAR_MONTH": "MANUFACT_YEAR_MONTH"}))

    # cas : CAI, zone principale, RD
    cas = pd.DataFrame([{**{k: v for k, v in c.items() if k not in ("rang", "rd", "zone")},
                         "CAI": cais["CAI"].iloc[c["rang"]], "GEOGRAPHIC_AREA_C": codes.zone(c["zone"]),
                         "RD_DAMAGE_GROUP_C": rds[c["rd"]], "ARD_DAMAGE_GROUP_C": ard_de[rds[c["rd"]]]} for c in CAS])
    cas_de = {r.CAS: r for r in cas.itertuples(index=False)}

    # grille CAI × pays × mois de fabrication × âge × RD (r1..r3), λ = ventes × taux × délai
    ages = np.arange(MOIS_HISTORIQUE)
    pmf = np.diff(1 - np.exp(-(np.arange(MOIS_HISTORIQUE + 1) / ECHELLE) ** FORME))
    i_c, i_p, f, a, i_r = np.meshgrid(np.arange(codes.n_cai), np.arange(len(pays)), mois, ages, np.arange(3),
                                      indexing="ij")
    i_c, i_p, f, a, i_r = (x.ravel() for x in (i_c, i_p, f, a, i_r))
    garde = f + a <= m_fin
    i_c, i_p, f, a, i_r = (x[garde] for x in (i_c, i_p, f, a, i_r))
    lam = vol_cai[i_c] * np.asarray(TAUX_RD)[i_r] * pmf[a]
    cai_arr = cais["CAI"].to_numpy()[i_c]
    zone_arr = np.array([zone_de[p] for p in pays])[i_p]
    retour_m = f + a

    def masque(nom):
        c = cas_de[nom]
        return (cai_arr == c.CAI) & (zone_arr == c.GEOGRAPHIC_AREA_C) & (i_r == rds.index(c.RD_DAMAGE_GROUP_C))

    facteurs = np.ones_like(lam)
    m = masque("DERIVE") & (retour_m >= m_fin - 5)
    facteurs[m] *= 2.2
    q_fin = (m_fin // 3) - 6                                         # trimestre de fabrication visé
    c_co = cas_de["COHORTE"]                                         # défaut de fabrication : toutes les zones
    m = (cai_arr == c_co.CAI) & (i_r == rds.index(c_co.RD_DAMAGE_GROUP_C)) & (f // 3 == q_fin)
    facteurs[m] *= 4.0
    m = masque("PROJECTION") & (f // 12 == fin.year - 1)
    facteurs[m] *= 3.0
    m = masque("FUNNEL") & (retour_m >= m_fin - 11)
    facteurs[m] *= 5.0
    n = rng.poisson(lam * facteurs)
    nz = n > 0
    base = pd.DataFrame({"CAI": cai_arr[nz], "COUNTRY_C": np.asarray(pays)[i_p[nz]], "FAB": f[nz], "AGE": a[nz],
                         "RD_DAMAGE_GROUP_C": np.asarray(rds[:3])[i_r[nz]], "ITEM_NB": n[nz].astype(float)})
    base["MANIFESTATION_C"] = np.where(rng.random(len(base)) < PART_QLZ, rng.choice(MANIFESTATIONS, len(base)),
                                       rng.choice(["A", "B", "C"], len(base)))

    # valeurs attendues des cas « taux »
    def lam_case(nom, condition):
        mk = masque(nom) & condition
        return float(lam[mk].sum())

    sup = []
    c = cas_de["SAUT"]                                               # saut : 6 fois le mois habituel en plus
    habituel = lam_case("SAUT", retour_m == m_fin)
    k_saut = int(max(60, round(15 * habituel)))
    sup.append(_retours_supplementaires(rng, c, k_saut, fin, pays_de_zone=codes.zones[c.GEOGRAPHIC_AREA_C],
                                        jours=25, pmf=pmf, m_fin=m_fin, ages=(13, 35)))
    c = cas_de["CSBO"]
    sup.append(_retours_supplementaires(rng, c, 30, fin, pays_de_zone=codes.zones[c.GEOGRAPHIC_AREA_C], jours=25,
                                        pmf=pmf, m_fin=m_fin, manifestations=MANIFESTATIONS))
    c = cas_de["NOUVEAU"]
    for k in range(3):                                               # 8 retours par mois de retour, 3 derniers mois
        mr = m_fin - k
        debut_m = pd.Timestamp(year=mr // 12, month=mr % 12 + 1, day=1)
        n_j = fin.day if k == 0 else debut_m.days_in_month
        retour = pd.Series(debut_m + pd.to_timedelta(rng.integers(0, n_j, 8), unit="D"))
        age = rng.integers(6, 40, 8)
        sup.append(pd.DataFrame({
            "CAI": c.CAI, "COUNTRY_C": rng.choice(codes.zones[c.GEOGRAPHIC_AREA_C], 8),
            "RD_DAMAGE_GROUP_C": c.RD_DAMAGE_GROUP_C, "ITEM_NB": 1.0, "MANIFESTATION_C": rng.choice(["A", "B", "C"], 8),
            "RETURN_DT": retour, "CREATION_DT": (retour + pd.to_timedelta(rng.integers(0, 4, 8), unit="D")).clip(upper=fin),
            "MANUFACT_YEAR_MONTH": [_ym(mr - a) for a in age], "MANUFACT_AGE_MONTH": age.astype(float)}))
    t1, t2, t3 = TAUX_RD
    part = t3 / (t1 + t2 + t3)
    attendues = {"SAUT": float(k_saut), "CSBO": 30.0, "DERIVE": np.nan, "NOUVEAU": np.nan,
                 "COHORTE": (4 * t3 / (t1 + t2 + 4 * t3)) / part,
                 "PROJECTION": 3 * t1 * (1 - np.exp(-(60 / ECHELLE) ** FORME)) * 1e6,
                 "FUNNEL": (12 * 5 + 6) / 18}
    cas["VALEUR_ATTENDUE"] = cas["CAS"].map(attendues)

    # dates : retour dans le mois (jusqu'à la date de fin pour le mois en cours), chargement 0 à 10 jours après
    retour_m = base["FAB"] + base["AGE"]
    debut_mois = pd.to_datetime({"year": retour_m // 12, "month": retour_m % 12 + 1, "day": 1})
    jours_mois = debut_mois.dt.days_in_month.to_numpy()
    jours_max = np.where(retour_m == m_fin, fin.day, jours_mois)
    retour = debut_mois + pd.to_timedelta(rng.integers(0, jours_max), unit="D")
    base["RETURN_DT"] = retour
    base["CREATION_DT"] = (retour + pd.to_timedelta(rng.integers(0, 11, len(base)), unit="D")).clip(upper=fin)
    base["MANUFACT_YEAR_MONTH"] = [_ym(x) for x in base["FAB"]]
    base["MANUFACT_AGE_MONTH"] = base["AGE"].astype(float)
    retours = pd.concat([base.drop(columns=["FAB", "AGE"])] + sup, ignore_index=True)
    retours["GEOGRAPHIC_AREA_C"] = retours["COUNTRY_C"].map(zone_de)
    retours["MANUFACT_PLANT_C"] = retours["CAI"].map(dict(zip(cais["CAI"], cais["PLANT_C"])))
    retours["ARD_DAMAGE_GROUP_C"] = retours["RD_DAMAGE_GROUP_C"].map(ard_de)
    retours = retours.assign(RETREAD_CAI=retours["CAI"], RETREAD_YEAR_MONTH=retours["MANUFACT_YEAR_MONTH"],
                             RETREAD_AGE_MONTH=retours["MANUFACT_AGE_MONTH"], RETREAD_RANK=0.0, EXAM_TYPE_C="1",
                             CLAIM_TYPE="DTC1")
    colonnes = ["CREATION_DT", "RETURN_DT", "CAI", "MANUFACT_YEAR_MONTH", "MANUFACT_AGE_MONTH", "RETREAD_CAI",
                "RETREAD_YEAR_MONTH", "RETREAD_AGE_MONTH", "RETREAD_RANK", "GEOGRAPHIC_AREA_C", "COUNTRY_C",
                "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "MANIFESTATION_C", "EXAM_TYPE_C", "CLAIM_TYPE", "ITEM_NB",
                "MANUFACT_PLANT_C"]
    retours = retours[colonnes].sort_values(["CREATION_DT", "CAI"]).reset_index(drop=True)
    return Scenario(retours=retours, ventes=ventes, production=production, cais=cais, cas=cas, fin=fin,
                    codes=codes, seed=seed)


def _retours_supplementaires(rng, c, n: int, fin: pd.Timestamp, pays_de_zone: list[str], jours: int, pmf,
                             m_fin: int, manifestations=None, ages: tuple | None = None) -> pd.DataFrame:
    """``n`` retours du cas ``c`` chargés dans les ``jours`` jours avant ``fin`` ; âges tirés selon le délai, ou
    uniformément dans ``ages`` (mois, bornes comprises)."""
    creation = fin - pd.to_timedelta(rng.integers(0, max(jours, 1), n), unit="D")
    retour = creation - pd.to_timedelta(rng.integers(0, 6, n), unit="D")
    m_ret = retour.year * 12 + retour.month - 1
    age = rng.integers(ages[0], ages[1] + 1, n) if ages else rng.choice(len(pmf), n, p=pmf / pmf.sum())
    age = np.minimum(age, np.asarray(m_ret) - (m_fin - MOIS_HISTORIQUE + 1))
    fab = np.asarray(m_ret) - age
    return pd.DataFrame({
        "CAI": c.CAI, "COUNTRY_C": rng.choice(pays_de_zone, n), "RD_DAMAGE_GROUP_C": c.RD_DAMAGE_GROUP_C,
        "ITEM_NB": 1.0, "MANIFESTATION_C": rng.choice(manifestations or ["A", "B", "C"], n),
        "RETURN_DT": retour, "CREATION_DT": creation, "MANUFACT_YEAR_MONTH": [_ym(x) for x in fab],
        "MANUFACT_AGE_MONTH": age.astype(float),
    })


# ============================================================================ paramètres
def parametres_v1_defaut(codes: Codes) -> pd.DataFrame:
    """Table v1 minimale (BI1_R_ALERT_PARAM) : seuil 5 partout, si la vraie table n'est pas chargée."""
    lignes = [(pl, z, ard, "N", 5.0, 5.0) for pl in {v[1] for v in codes.sculptures.values()}
              for z in codes.zones for ard in set(codes.rds.values())]
    return pd.DataFrame(lignes, columns=["PRODUCT_LINE_TB", "GEOGRAPHIC_AREA_C", "ARD_DAMAGE_GROUP_C", "LIFE_TYPE",
                                         "THRESHOLD_DELTAN", "THRESHOLD_CSBO"])


def cases_du_scenario(sc: Scenario) -> pd.DataFrame:
    """Toutes les cases CAI × zone × RD du scénario, avec les colonnes de filtre des tables de paramètres v2."""
    z = pd.DataFrame({"GEOGRAPHIC_AREA_C": list(sc.codes.zones)})
    r = pd.DataFrame({"RD_DAMAGE_GROUP_C": list(sc.codes.rds), "ARD_DAMAGE_GROUP_C": list(sc.codes.rds.values())})
    c = sc.cais.merge(z, how="cross").merge(r, how="cross").assign(LIFE_TYPE="N")
    return c


def reglages_appliques(sc: Scenario, parametres_v2: pd.DataFrame | None, perimetres_v2: pd.DataFrame | None,
                       algorithmes=None, defauts: dict | None = None, seulement_cas: bool = True) -> pd.DataFrame:
    """Pour chaque cas (ou chaque case) et chaque algorithme v2 : la ligne de paramètres qui s'applique
    (PARAM_ID vide = réglage par défaut) et si la table des périmètres laisse tourner l'algorithme."""
    noms = [a for a in (algorithmes or ALGORITHMES) if ALGORITHMES[a][0] == "v2"]
    cases = cases_du_scenario(sc)
    if seulement_cas:
        cases = cases.merge(sc.cas[CLE + ["CAS"]], on=CLE, how="inner")
    sortie = []
    for nom in noms:
        regle = ALGORITHMES[nom][1]
        p, _ = choisir_parametres(cases, parametres_v2 if parametres_v2 is not None else pd.DataFrame(), regle,
                                  (defauts or {}).get(regle))
        tourne, _ = choisir_regles(cases, perimetres_v2, regle)
        p = p.assign(ALGORITHME=nom, TOURNE=tourne.to_numpy())
        sortie.append(p)
    if not sortie:
        return pd.DataFrame()
    t = pd.concat(sortie, ignore_index=True)
    garder = ["ALGORITHME"] + (["CAS"] if seulement_cas else []) + CLE + \
        ["SCULPTURE_C", "CLUSTER_RESULT", "TOURNE", "PARAM_ID", "METHOD", "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS",
         "ACTIVE"]
    return t[[c for c in garder if c in t.columns]]


# ============================================================================ calcul
def production_par_usine(sc: Scenario) -> pd.DataFrame:
    """Production du scénario au format de :class:`SourceMemoire` : CAI, PLANT_C, YEAR_MONTH, QTY."""
    usine = dict(zip(sc.cais["CAI"], sc.cais["PLANT_C"])) if "PLANT_C" in sc.cais.columns else {}
    p = sc.production.rename(columns={"MANUFACT_YEAR_MONTH": "YEAR_MONTH"})
    return p.assign(PLANT_C=p["CAI"].map(usine).fillna(USINES[0]))


def source_du_scenario(sc: Scenario, parametres_v1=None, parametres_v2=None, perimetres_v2=None) -> SourceMemoire:
    return SourceMemoire(sc.retours, sc.cais, parametres_v1 if parametres_v1 is not None else
                         parametres_v1_defaut(sc.codes), parametres_v2=parametres_v2, perimetres_v2=perimetres_v2,
                         ventes=sc.ventes, production=production_par_usine(sc))


def _normaliser(df: pd.DataFrame, nom: str, **colonnes) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=COLONNES_ALERTES)
    d = df.copy()
    for cible, src in colonnes.items():
        d[cible] = d[src] if src in d.columns else np.nan
    d["ALGORITHME"] = nom
    for c in COLONNES_ALERTES:
        if c not in d.columns:
            d[c] = np.nan
    d["CAI"] = d["CAI"].astype(str)
    return d[COLONNES_ALERTES].reset_index(drop=True)


def lancer(sc: Scenario, algorithmes=None, parametres_v1=None, parametres_v2=None, perimetres_v2=None,
           defauts: dict | None = None) -> dict[str, pd.DataFrame]:
    """Calcule les alertes des algorithmes choisis sur le scénario. Renvoie {algorithme: alertes}, colonnes
    ``COLONNES_ALERTES`` (VALUE = valeur de l'algorithme : Delta N, CS, CUSUM, rapport…)."""
    from .run import calculer_alertes

    choisis = list(algorithmes or ALGORITHMES)
    inconnus = [a for a in choisis if a not in ALGORITHMES]
    if inconnus:
        raise ValueError(f"Algorithme(s) inconnu(s) : {inconnus} (connus : {list(ALGORITHMES)}).")
    if "COHORTE_PART v2" in choisis and (perimetres_v2 is None or perimetres_v2.empty):
        # COHORTE_PART ne tourne que si une ligne la cite : une ligne générale avec tous les algorithmes
        from .parametres import REGLES
        perimetres_v2 = pd.DataFrame({"SCOPE_ID": [1], "RULES": [";".join(REGLES)]})
    source = source_du_scenario(sc, parametres_v1, parametres_v2, perimetres_v2)
    res: dict[str, pd.DataFrame] = {}
    if any(ALGORITHMES[a][0] == "v1" for a in choisis):
        _, tableau = calculer_alertes(source, date_chargement=sc.fin, date_alerte=sc.date_alerte, version="v1")
        if "Delta N v1" in choisis:
            t = tableau[tableau.get("DELTA_N", pd.Series(0, index=tableau.index)) > 0] if len(tableau) else tableau
            res["Delta N v1"] = _normaliser(t, "Delta N v1", VALUE="DELTA_N")
        if "CSBO+ v1" in choisis:
            t = tableau[tableau.get("CS", pd.Series(0, index=tableau.index)) > 0] if len(tableau) else tableau
            res["CSBO+ v1"] = _normaliser(t, "CSBO+ v1", VALUE="CS")
    v2 = [a for a in choisis if ALGORITHMES[a][0] == "v2"]
    if v2:
        _, _, regles = calculer_alertes(source, date_chargement=sc.fin, date_alerte=sc.date_alerte, version="v2",
                                        defauts=defauts)
        for a in v2:
            r = regles[regles["RULE"] == ALGORITHMES[a][1]] if len(regles) else regles
            res[a] = _normaliser(r, a)
    return {a: res[a] for a in choisis}


# ============================================================================ contrôle
def evaluer(sc: Scenario, resultats: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Une ligne par cas × algorithme lancé : attendu (oui / indifférent), trouvé, valeur obtenue / attendue, et
    verdict ✅ / ❌ / « — » (indifférent). Une ligne « TÉMOINS » par algorithme : alertes sur les CAI témoins
    (attendu : aucune)."""
    lignes = []
    temoins = set(sc.temoins())
    for a, al in resultats.items():
        al = al if al is not None else pd.DataFrame(columns=COLONNES_ALERTES)
        for c in sc.cas.itertuples(index=False):
            # alertes par usine (zone « * ») : toutes zones confondues, le cas compte sur son CAI × RD
            zone_ok = (al["GEOGRAPHIC_AREA_C"] == c.GEOGRAPHIC_AREA_C) | (al["GEOGRAPHIC_AREA_C"] == "*")
            ici = al[(al["CAI"] == c.CAI) & zone_ok & (al["RD_DAMAGE_GROUP_C"] == c.RD_DAMAGE_GROUP_C)]
            attendu = a in c.attendus
            trouve = len(ici) > 0
            valeur = float(ici["VALUE"].max()) if trouve and ici["VALUE"].notna().any() else np.nan
            autres = al[(al["CAI"] == c.CAI) & ~al.index.isin(ici.index)].drop_duplicates(CLE)
            lignes.append({
                "ALGORITHME": a, "CAS": c.CAS, "CAI": c.CAI, "GEOGRAPHIC_AREA_C": c.GEOGRAPHIC_AREA_C,
                "RD_DAMAGE_GROUP_C": c.RD_DAMAGE_GROUP_C, "ATTENDU": "alerte" if attendu else "indifférent",
                "TROUVE": trouve, "VALEUR": valeur,
                "VALEUR_ATTENDUE": c.VALEUR_ATTENDUE if attendu else np.nan,
                "MESURE": c.mesure if attendu else "",
                "VERDICT": ("✅" if trouve else "❌") if attendu else "—",
                "INFO": "; ".join(str(x) for x in ici["INFO"].dropna().unique())[:200],
                "AUTRES_ALERTES_DU_CAI": len(autres),
            })
        faux = al[al["CAI"].isin(temoins)].drop_duplicates(CLE)          # une case = CAI × zone × RD
        lignes.append({
            "ALGORITHME": a, "CAS": "TÉMOINS", "CAI": f"{len(temoins)} CAI", "GEOGRAPHIC_AREA_C": "",
            "RD_DAMAGE_GROUP_C": "", "ATTENDU": "aucune alerte", "TROUVE": len(faux) > 0, "VALEUR": float(len(faux)),
            "VALEUR_ATTENDUE": 0.0, "MESURE": "fausses alertes", "VERDICT": "✅" if faux.empty else "⚠️",
            "INFO": ", ".join(sorted(faux["CAI"].unique()))[:200], "AUTRES_ALERTES_DU_CAI": 0,
        })
    return pd.DataFrame(lignes)


def resume(controle: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par algorithme : cas attendus trouvés, fausses alertes sur les témoins."""
    if controle.empty:
        return pd.DataFrame()
    lignes = []
    for a, d in controle.groupby("ALGORITHME", sort=False):
        att = d[d["ATTENDU"] == "alerte"]
        tem = d[d["CAS"] == "TÉMOINS"]
        trouves = int(att["TROUVE"].sum())
        faux = int(tem["VALEUR"].sum())
        lignes.append({"ALGORITHME": a, "CAS_ATTENDUS": len(att), "TROUVES": trouves,
                       "MANQUES": ", ".join(att.loc[~att["TROUVE"], "CAS"]),
                       "FAUSSES_ALERTES_TEMOINS": faux,
                       "VERDICT": "✅" if trouves == len(att) and faux == 0 else ("⚠️" if trouves == len(att) else "❌")})
    return pd.DataFrame(lignes)


def comparaison(controle: pd.DataFrame) -> pd.DataFrame:
    """Tableau cas × algorithmes : ✅ / ❌ (attendu), ● trouvé sans être attendu, · rien (indifférent)."""
    if controle.empty:
        return pd.DataFrame()
    def marque(r):
        if r["CAS"] == "TÉMOINS":
            return "✅" if r["VALEUR"] == 0 else f"⚠️ {int(r['VALEUR'])}"
        if r["ATTENDU"] == "alerte":
            return r["VERDICT"]
        return "●" if r["TROUVE"] else "·"
    c = controle.assign(_M=controle.apply(marque, axis=1))
    return c.pivot_table(index="CAS", columns="ALGORITHME", values="_M", aggfunc="first", sort=False)


# ============================================================================ sauvegarde et rejeu
_FICHIERS = ("retours", "ventes", "production", "cais", "cas")


def _csv(df: pd.DataFrame, chemin: pathlib.Path) -> None:
    df.to_csv(chemin, index=False, sep=";", encoding="utf-8-sig")


def _lire_csv(chemin: pathlib.Path) -> pd.DataFrame:
    try:
        d = pd.read_csv(chemin, sep=";", encoding="utf-8-sig", dtype=str, keep_default_na=False, na_values=[""])
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    for c in d.columns:
        if c.endswith("_DT"):
            d[c] = pd.to_datetime(d[c], errors="coerce")
        elif c in ("ITEM_NB", "QTY", "VALUE", "SCORE", "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS", "PARAM_ID",
                   "MANUFACT_AGE_MONTH", "RETREAD_AGE_MONTH", "RETREAD_RANK", "VALEUR_ATTENDUE", "THRESHOLD_DELTAN",
                   "THRESHOLD_CSBO", "THRESHOLD_START", "ACTIVE", "SCOPE_ID"):
            d[c] = pd.to_numeric(d[c], errors="coerce")
        elif c in ("MANUFACT_YEAR_MONTH", "RETREAD_YEAR_MONTH", "YEAR_MONTH"):
            d[c] = pd.to_numeric(d[c], errors="coerce").astype("Int64")
    if "attendus" in d.columns:
        d["attendus"] = d["attendus"].map(lambda s: json.loads(s) if isinstance(s, str) else [])
    return d


def enregistrer(sc: Scenario, resultats: dict[str, pd.DataFrame], dossier, parametres_v1=None, parametres_v2=None,
                perimetres_v2=None, defauts: dict | None = None, commentaire: str = "") -> pathlib.Path:
    """Sauvegarde du scénario : données, paramètres utilisés, alertes obtenues et contrôle, en CSV (« ; »)."""
    from .. import __version__

    d = pathlib.Path(dossier)
    d.mkdir(parents=True, exist_ok=True)
    for nom in _FICHIERS:
        df = getattr(sc, nom)
        if nom == "cas":
            df = df.assign(attendus=df["attendus"].map(json.dumps))
        _csv(df, d / f"{nom}.csv")
    for nom, df in (("parametres_v1", parametres_v1), ("parametres_v2", parametres_v2),
                    ("perimetres_v2", perimetres_v2)):
        if df is not None and len(df.columns):
            _csv(df, d / f"{nom}.csv")
    alertes = pd.concat(list(resultats.values()), ignore_index=True) if resultats else \
        pd.DataFrame(columns=COLONNES_ALERTES)
    _csv(alertes, d / "alertes.csv")
    _csv(evaluer(sc, resultats), d / "controle.csv")
    info = {"fin": sc.fin.strftime("%Y-%m-%d"), "seed": sc.seed, "codes": asdict(sc.codes),
            "algorithmes": list(resultats), "defauts": defauts or {}, "qualikpi": __version__,
            "enregistre_le": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "commentaire": commentaire}
    (d / "scenario.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return d


def charger(dossier) -> dict:
    """Relit une sauvegarde : {"scenario", "parametres_v1", "parametres_v2", "perimetres_v2", "alertes",
    "algorithmes", "defauts", "info"}."""
    d = pathlib.Path(dossier)
    info = json.loads((d / "scenario.json").read_text(encoding="utf-8"))
    codes = Codes(**{**info["codes"], "sculptures": {k: tuple(v) for k, v in info["codes"]["sculptures"].items()}})
    t = {nom: _lire_csv(d / f"{nom}.csv") for nom in _FICHIERS}
    sc = Scenario(**t, fin=pd.Timestamp(info["fin"]), codes=codes, seed=int(info["seed"]))
    autres = {nom: (_lire_csv(d / f"{nom}.csv") if (d / f"{nom}.csv").exists() else None)
              for nom in ("parametres_v1", "parametres_v2", "perimetres_v2", "alertes")}
    return {"scenario": sc, **autres, "algorithmes": info["algorithmes"], "defauts": info.get("defauts") or {},
            "info": info}


def ecarts(avant: pd.DataFrame, apres: pd.DataFrame, tolerance: float = 1e-6) -> pd.DataFrame:
    """Alertes nouvelles, disparues ou de valeur changée entre deux calculs (clé : algorithme, CAI, zone, RD,
    type de vie)."""
    cle = ["ALGORITHME", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]

    def prep(df):
        df = (df if df is not None else pd.DataFrame(columns=COLONNES_ALERTES)).copy()
        for c in cle:
            df[c] = df[c].astype(str)
        df["VALUE"] = pd.to_numeric(df["VALUE"], errors="coerce")
        return df.groupby(cle, as_index=False)["VALUE"].max()

    m = prep(avant).merge(prep(apres), on=cle, how="outer", suffixes=("_AVANT", "_APRES"), indicator=True)
    m["ECART"] = np.select(
        [m["_merge"] == "left_only", m["_merge"] == "right_only",
         (m["VALUE_AVANT"] - m["VALUE_APRES"]).abs() > tolerance],
        ["disparue", "nouvelle", "valeur changée"], "identique")
    return m.drop(columns="_merge").sort_values(["ECART", *cle]).reset_index(drop=True)


def rejouer(dossier, algorithmes=None) -> dict:
    """Relance les algorithmes d'une sauvegarde avec le code actuel. Renvoie {"resultats", "controle",
    "ecarts" (avec les alertes enregistrées), "sauvegarde"}."""
    s = charger(dossier)
    algos = list(algorithmes or s["algorithmes"])
    res = lancer(s["scenario"], algos, s["parametres_v1"], s["parametres_v2"], s["perimetres_v2"], s["defauts"])
    avant = s["alertes"]
    if avant is not None and len(avant):
        avant = avant[avant["ALGORITHME"].isin(algos)]
    apres = pd.concat(list(res.values()), ignore_index=True) if res else pd.DataFrame(columns=COLONNES_ALERTES)
    return {"resultats": res, "controle": evaluer(s["scenario"], res), "ecarts": ecarts(avant, apres),
            "sauvegarde": s}
