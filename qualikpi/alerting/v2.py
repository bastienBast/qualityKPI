"""Alerting v2 : même maille que la v1 (CAI × zone), référence = le cluster sans le CAI, seuils en écarts-types.

Différences avec la v1 (bibeye), qui reste disponible telle quelle :

- **maille** : inchangée, une alerte par CAI × zone × groupe de dommage (RD) × type de vie ;
- **référence Delta N** : le CAI est comparé à son **cluster** (CLUSTER_RESULT), **sans lui-même**, dans la
  même zone, le même type de vie et la même classe d'âge (v1 : sa catégorie TB, lui compris). Un CAI sans
  cluster connu est comparé à sa catégorie TB × ligne produit, sans lui-même ;
- **seuils** : en **écarts-types** (méthode STAT, par défaut) plutôt qu'en nombre de retours ; la méthode FIXE
  (seuil en retours, comme la v1) reste possible ligne par ligne ;
- **paramétrage** : :mod:`qualikpi.alerting.parametres` (filtres cumulables sur CAI, ligne produit,
  catégorie, sculpture, cluster, zone, ARD, type de vie ; vide ou « * » = toutes les valeurs ; la ligne la
  plus précise s'applique) ;
- **algorithmes en plus** : CUSUM, EMERGENCE et COHORTE (:mod:`qualikpi.alerting.historique` : le CAI contre
  son propre passé), FUNNEL et PROJECTION (:mod:`qualikpi.alerting.exposition` : rapportés aux ventes), choix des
  algorithmes par périmètre, synthèse.

Méthode STAT, pour une case CAI × zone × RD × type de vie
    Par classe d'âge : n = retours du CAI, p = part du RD dans la référence (le cluster sans le CAI),
    attendu = n·p, variance = n·p·(1−p). On somme sur les classes d'âge (observé O, attendu E, variance V),
    puis z = (O − E) / √(V·φ).
    φ (surdispersion) : les CAI d'un cluster ne sont pas des copies conformes ; φ mesure l'écart « normal »
    entre eux (écart robuste des z, par référence × type de vie ; au moins 1 ; 1 si moins de 20 cases). Sans φ,
    la variabilité naturelle entre CAI déclencherait trop d'alertes.
    Dernier mois : même calcul sur les retours chargés depuis un mois, avec la part attendue du CAI (E / n
    sur les 6 trimestres) : z_mois.
    Alerte si z > Z_THRESHOLD **et** z_mois > Z_THRESHOLD **et** retours du mois ≥ MIN_RETURNS (3 par défaut :
    sur un RD rare, un seul retour suffit à dépasser z = 3).

Méthode FIXE (Delta N), comme la v1 avec la nouvelle référence
    Par classe d'âge, DELTA_N = observé − attendu ; on garde les classes où DELTA_N > THRESHOLD ; alerte s'il en
    reste une **et** si les retours du mois > THRESHOLD **et** ≥ MIN_RETURNS. DELTA_N écrit = somme des classes
    gardées.

CSBO+ : comme la v1 (CAI × zone), seuil THRESHOLD de la v2 (méthode FIXE ; STAT pas encore disponible).

Sorties
- ``detail`` : détail Delta N par classe d'âge (alert_delta_n_v2) ;
- ``regles`` : une ligne par algorithme déclenché (alert_rule_v2) : RULE, VALUE, SCORE, seuil, INFO ;
- ``tableau`` : la **synthèse** (alert_board_v2), une ligne par CAI × zone × RD × vie :
  RULES_TRIGGERED (ex. « DELTA_N + CUSUM »), NB_RULES, valeur de chaque algorithme, retours du dernier mois et
  part Q/L/Z.

Pour toutes les règles : une alerte déjà levée le même mois calendaire par le même algorithme
(alert_rule_v2) n'est pas relevée.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from .csbo import ARDS, MANIFESTATIONS
from .delta_n import CLASSES_AGE, EXCLUSIONS, _classe_age
from .parametres import REGLES, choisir_parametres, choisir_regles
from .journal import COUPE, INACTIF, decider, marquer_deja_levees
from .preparation import TYPES_DE_VIE

CLE_ALERTE = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
CLE_ZONE = CLE_ALERTE
#: clé d'une alerte dans alert_rule_v2 / alert_board_v2 : PLANT_C vide pour les algorithmes par zone, zone « * »
#: pour les algorithmes par usine
CLE_REGLE = ["CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
COLONNES_REGLES = ["ALERT_DATE", "RULE", "CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE",
                   "VALUE", "SCORE", "THRESHOLD", "RETURNS_MONTH", "METHOD", "PARAM_ID", "INFO"]
COLONNES_SYNTHESE = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE",
                     "RULES_TRIGGERED", "NB_RULES", "DELTA_N", "Z_6Q", "CS", "CUSUM", "EMERGENCE", "FUNNEL",
                     "PROJECTION", "PROJECTION_USINE", "COHORTE", "COHORTE_PART", "RETURN_NB", "QLZ_PERCENTAGE"]
COLONNES_UTILES = ["CAI", "GEOGRAPHIC_AREA_C", "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "CATEGORY_TB",
                   "PRODUCT_LINE_TB", "LIFE_TYPE", "AGE_MONTH", "N_RETURNS"]
MIN_CASES_PHI = 20


def reference(retours: pd.DataFrame) -> pd.Series:
    """Groupe de référence de chaque ligne : « cluster:K » si le CAI a un cluster, sinon « catégorie:C|LP »."""
    cl = retours["CLUSTER_RESULT"].astype("string").str.strip() if "CLUSTER_RESULT" in retours.columns else None
    cat = ("catégorie:" + retours["CATEGORY_TB"].astype("string") + "|" + retours["PRODUCT_LINE_TB"].astype("string"))
    if cl is None:
        return cat
    return ("cluster:" + cl).where(cl.notna() & (cl != ""), cat)


def lire_retours_v2(source, conditions: dict) -> pd.DataFrame:
    """Retours v2 des trois types de vie (N, R, C), avec REFERENCE ; lignes sans valeur utile écartées."""
    r = pd.concat([source.retours_alertes(dict(conditions, rang_rechapage=op), type_de_vie=vie, version="v2")
                   for op, vie in TYPES_DE_VIE], ignore_index=True)
    for c in ("SCULPTURE_C", "CLUSTER_RESULT"):
        if c not in r.columns:
            r[c] = pd.NA
    r = r.dropna(subset=[c for c in COLONNES_UTILES if c in r.columns])
    return r.assign(REFERENCE=reference(r)) if not r.empty else r.assign(REFERENCE=pd.Series(dtype="string"))


def lire_six_trimestres(source) -> pd.DataFrame:
    """Retours des 18 derniers mois (date de retour), depuis la date du dernier retour : Delta N, CUSUM,
    EMERGENCE, COHORTE et FUNNEL partagent cette lecture."""
    return lire_retours_v2(source, {"retour_depuis": source.derniere_date_retour() - relativedelta(months=18),
                                    **EXCLUSIONS})


def lire_dernier_mois(source, date_chargement) -> pd.DataFrame:
    """Retours chargés depuis un mois (CREATION_DT) : dernier mois de Delta N et déclencheur de tous."""
    return lire_retours_v2(source, {"chargement_depuis": pd.Timestamp(date_chargement) - relativedelta(months=1),
                                    **EXCLUSIONS})


def surdispersion(cases: pd.DataFrame, groupe: list[str]) -> pd.Series:
    """φ par groupe : carré de l'écart robuste (1,4826 × MAD) des z sans correction ; au moins 1.

    Calculé sur les cases avec au moins 1 retour attendu ; 1 si moins de ``MIN_CASES_PHI`` cases.
    """
    d = cases[(cases["EXPECTED"] >= 1) & (cases["VARIANCE"] > 0)].copy()
    d["_z0"] = (d["OBSERVED"] - d["EXPECTED"]) / np.sqrt(d["VARIANCE"])

    def phi(z):
        if len(z) < MIN_CASES_PHI:
            return 1.0
        mad = 1.4826 * np.median(np.abs(z - np.median(z)))
        return float(max(1.0, mad ** 2))
    return d.groupby(groupe)["_z0"].apply(lambda z: phi(z.to_numpy())).rename("PHI")


def cases_delta_n(retours: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par CAI × zone × RD × type de vie × classe d'âge (toutes les combinaisons utiles, y compris
    celles où le CAI n'a aucun retour de ce RD) : OBSERVED, N, P, EXPECTED, VARIANCE, DELTA_N.

    Référence (P) : le groupe REFERENCE (cluster, sinon catégorie × ligne produit) dans la même zone × type de
    vie × classe d'âge, **sans le CAI**. Un CAI seul dans son groupe n'a pas de référence : écarté.
    """
    r = retours.copy()
    if "REFERENCE" not in r.columns:
        r["REFERENCE"] = reference(r)
    r["FAMILY_AGE"] = r["AGE_MONTH"].apply(_classe_age)
    grp = ["GEOGRAPHIC_AREA_C", "REFERENCE", "LIFE_TYPE", "FAMILY_AGE"]
    case = ["CAI"] + grp

    ref_grd = r.groupby(grp + ["RD_DAMAGE_GROUP_C", "ARD_DAMAGE_GROUP_C"])["N_RETURNS"].sum().rename("R_GRD")
    ref_tot = r.groupby(grp)["N_RETURNS"].sum().rename("R_TOT")
    cai_grd = r.groupby(case + ["RD_DAMAGE_GROUP_C"])["N_RETURNS"].sum().rename("C_GRD")
    n = r.groupby(case)["N_RETURNS"].sum().rename("N").reset_index()

    # toutes les combinaisons case × RD présent dans la référence
    d = n.merge(ref_grd.reset_index(), on=grp, how="inner")
    d = d.merge(cai_grd.reset_index(), on=case + ["RD_DAMAGE_GROUP_C"], how="left")
    d["C_GRD"] = d["C_GRD"].fillna(0.0)
    d["OBSERVED"] = d["C_GRD"]
    d = d.merge(ref_tot.reset_index(), on=grp, how="left")
    denominateur = d["R_TOT"] - d["N"]
    with np.errstate(divide="ignore", invalid="ignore"):
        d["P"] = np.where(denominateur > 0, (d["R_GRD"] - d["C_GRD"]) / denominateur, np.nan)
    d["EXPECTED"] = d["N"] * d["P"]
    d["VARIANCE"] = d["N"] * d["P"] * (1 - d["P"])
    d["DELTA_N"] = d["OBSERVED"] - d["EXPECTED"]
    return d.dropna(subset=["P"]).drop(columns=["R_GRD", "R_TOT", "C_GRD"])


def _deja_levees(alertes: pd.DataFrame, regles_passees: pd.DataFrame, regle: str, date_alerte: str
                 ) -> pd.DataFrame:
    """Retire les alertes déjà levées le même mois calendaire par le même algorithme (alert_rule_v2)."""
    if regles_passees is None or regles_passees.empty or alertes.empty:
        return alertes
    t = regles_passees.copy()
    t.columns = [str(c).upper() for c in t.columns]
    if "RULE" not in t.columns:
        return alertes
    t = t[t["RULE"].astype("string").str.strip().str.upper() == regle]
    mois = pd.to_datetime(date_alerte, dayfirst=True).to_period("M")
    t = t[pd.to_datetime(t["ALERT_DATE"], dayfirst=True).dt.to_period("M") == mois]
    if t.empty:
        return alertes

    def cles(d):
        return d.reindex(columns=CLE_REGLE).astype("string").apply(lambda c: c.str.strip()).fillna("")
    deja = cles(alertes).merge(cles(t).drop_duplicates().assign(_deja=True), on=CLE_REGLE, how="left")["_deja"]
    deja = deja.notna().to_numpy(dtype=bool)
    if deja.any():
        print(f"## {int(deja.sum())} alerte(s) {regle} déjà levée(s) ce mois-ci : retirée(s)")
    return alertes[~deja]


def _attributs(retours: pd.DataFrame) -> pd.DataFrame:
    """Colonnes de filtre du paramétrage liées au CAI (une valeur par CAI)."""
    return retours.groupby("CAI")[["CATEGORY_TB", "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT",
                                   "REFERENCE"]].first()


def executer_delta_n_v2(source, date_chargement=None, date_alerte: str | None = None,
                        defauts: dict | None = None, perimetres: pd.DataFrame | None = None,
                        diagnostic: dict | None = None, six: pd.DataFrame | None = None,
                        mois: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Delta N v2. Renvoie (détail par classe d'âge, alertes par case, avertissements).

    ``diagnostic`` (dict) : reçoit ``diagnostic["delta_n"]`` = toutes les cases, alerte ou non (z, retours,
    réglage appliqué, ALERTE), triées par Z_6Q décroissant : pour voir à quelle distance du seuil elles sont.
    ``six`` / ``mois`` : retours des 18 derniers mois (date de retour) et du dernier mois chargé, s'ils sont
    déjà lus (:func:`calculer_alertes_v2` les lit une fois pour tous les algorithmes).
    """
    print("# Alerte Delta N (v2)")
    date_alerte = date_alerte or time.strftime("%d/%m/%Y")
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    if six is None:
        six = lire_six_trimestres(source)
    if mois is None:
        mois = lire_dernier_mois(source, date_chargement)
    vide = pd.DataFrame(columns=CLE_ALERTE)
    if six.empty or mois.empty:
        return vide, vide, ["Delta N v2 : pas de retours sur la période."]
    n_cluster = six.loc[six["REFERENCE"].str.startswith("cluster:"), "CAI"].nunique()
    print(f"## Référence : {n_cluster} CAI comparés à leur cluster, "
          f"{six['CAI'].nunique() - n_cluster} à leur catégorie TB (pas de cluster connu)")

    detail = cases_delta_n(six)
    if diagnostic is not None:                  # classes d'âge de toutes les cases (« pourquoi cette alerte »)
        diagnostic["DELTA_N_CLASSES"] = detail.copy()
    # agrégation par case d'alerte (somme des classes d'âge)
    cle_case = CLE_ALERTE + ["REFERENCE", "ARD_DAMAGE_GROUP_C"]
    cases = detail.groupby(cle_case, dropna=False)[["OBSERVED", "EXPECTED", "VARIANCE", "DELTA_N"]].sum().reset_index()
    n_total = detail.groupby(["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE", "FAMILY_AGE"])["N"].first().groupby(
        ["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE"]).sum().rename("N_6Q").reset_index()
    cases = cases.merge(n_total, on=["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE"], how="left")
    cases = cases.join(_attributs(six).drop(columns="REFERENCE"), on="CAI")
    phi = surdispersion(cases, ["REFERENCE", "LIFE_TYPE"])
    cases = cases.join(phi, on=["REFERENCE", "LIFE_TYPE"])
    cases["PHI"] = cases["PHI"].fillna(1.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        cases["Z_6Q"] = np.where(cases["VARIANCE"] > 0,
                                 (cases["OBSERVED"] - cases["EXPECTED"]) / np.sqrt(cases["VARIANCE"] * cases["PHI"]),
                                 np.nan)

    # dernier mois
    x_m = mois.groupby(CLE_ALERTE)["N_RETURNS"].sum().rename("RETURNS_MONTH")
    n_m = mois.groupby(["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE"])["N_RETURNS"].sum().rename("N_MONTH")
    cases = cases.join(x_m, on=CLE_ALERTE).join(n_m, on=["CAI", "GEOGRAPHIC_AREA_C", "LIFE_TYPE"])
    cases[["RETURNS_MONTH", "N_MONTH"]] = cases[["RETURNS_MONTH", "N_MONTH"]].fillna(0.0)
    p_m = cases["EXPECTED"] / cases["N_6Q"]
    var_m = cases["N_MONTH"] * p_m * (1 - p_m) * cases["PHI"]
    with np.errstate(divide="ignore", invalid="ignore"):
        cases["Z_MONTH"] = np.where(var_m > 0, (cases["RETURNS_MONTH"] - cases["N_MONTH"] * p_m) / np.sqrt(var_m),
                                    np.nan)

    # paramètres et décision
    cases, avert = choisir_parametres(cases, source.parametres("v2"), "DELTA_N", defauts)
    tourne, a2 = choisir_regles(cases, perimetres, "DELTA_N")
    avert += a2
    actif = (cases["ACTIVE"] == 1) & tourne
    stat = cases["METHOD"] == "STAT"
    alerte_stat = (stat & (cases["Z_6Q"] > cases["Z_THRESHOLD"]) & (cases["Z_MONTH"] > cases["Z_THRESHOLD"])
                   & (cases["RETURNS_MONTH"] >= cases["MIN_RETURNS"]))

    # FIXE : classes d'âge au-dessus du seuil (même logique que la v1)
    d = detail.merge(cases[cle_case + ["THRESHOLD"]], on=cle_case, how="left")
    gardees = d[d["DELTA_N"] > d["THRESHOLD"]]
    somme_fixe = gardees.groupby(cle_case, dropna=False)["DELTA_N"].sum().rename("DELTA_N_FIXE")
    cases = cases.join(somme_fixe, on=cle_case)
    alerte_fixe = (~stat & cases["DELTA_N_FIXE"].notna() & (cases["RETURNS_MONTH"] > cases["THRESHOLD"])
                   & (cases["RETURNS_MONTH"] >= cases["MIN_RETURNS"]))

    cases["ALERT_DATE"] = date_alerte
    cases["METHOD_DELTA_N"] = cases["METHOD"]
    cases["PARAM_ID_DELTA_N"] = cases["PARAM_ID"]
    cases.loc[~stat, "DELTA_N"] = cases.loc[~stat, "DELTA_N_FIXE"]
    cases["TOURNE"] = tourne.to_numpy()
    en_alerte = decider(diagnostic, "DELTA_N", cases, [
        (COUPE, tourne), (INACTIF, cases["ACTIVE"] == 1),
        ("z sur 6 trimestres sous le seuil (STAT)", ~stat | (cases["Z_6Q"] > cases["Z_THRESHOLD"]), True),
        ("z du dernier mois sous le seuil (STAT)", ~stat | (cases["Z_MONTH"] > cases["Z_THRESHOLD"]), True),
        ("aucune classe d'âge au-dessus du seuil (FIXE)", stat | cases["DELTA_N_FIXE"].notna()),
        ("retours du dernier mois sous le seuil (FIXE)", stat | (cases["RETURNS_MONTH"] > cases["THRESHOLD"]), True),
        ("moins de MIN_RETURNS retours du RD le dernier mois", cases["RETURNS_MONTH"] >= cases["MIN_RETURNS"]),
    ], score=np.where(stat, np.fmin(cases["Z_6Q"], cases["Z_MONTH"]), cases["RETURNS_MONTH"]),
        seuil=np.where(stat, cases["Z_THRESHOLD"], cases["THRESHOLD"]))
    assert bool((en_alerte == (actif & (alerte_stat | alerte_fixe))).all())
    if diagnostic is not None:
        diagnostic["delta_n"] = diagnostic["DELTA_N"].sort_values("Z_6Q", ascending=False).reset_index(drop=True)
    alertes = cases[en_alerte].copy()
    avant = alertes
    alertes = _deja_levees(alertes, source.tableau_alertes("v2"), "DELTA_N", date_alerte)
    marquer_deja_levees(diagnostic, "DELTA_N", avant, alertes, CLE_REGLE)

    # détail : classes d'âge des alertes (FIXE : seulement les classes gardées)
    det = d.merge(alertes[cle_case + ["METHOD"]], on=cle_case, how="inner")
    det = det[(det["METHOD"] == "STAT") | (det["DELTA_N"] > det["THRESHOLD"])]
    det = det.assign(ALERT_DATE=date_alerte)[["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C",
                                              "LIFE_TYPE", "FAMILY_AGE", "OBSERVED", "EXPECTED", "DELTA_N"]]
    ordre = {k: i for i, k in enumerate(CLASSES_AGE)}
    det = det.sort_values(CLE_ALERTE + ["FAMILY_AGE"],
                          key=lambda s: s.map(ordre) if s.name == "FAMILY_AGE" else s).reset_index(drop=True)
    garde = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "REFERENCE",
             "CATEGORY_TB", "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT", "ARD_DAMAGE_GROUP_C", "OBSERVED",
             "EXPECTED", "DELTA_N", "Z_6Q", "RETURNS_MONTH", "Z_MONTH", "PHI", "METHOD_DELTA_N", "PARAM_ID_DELTA_N",
             "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS"]
    print(f"## {len(alertes)} alerte(s) Delta N")
    return det, alertes[garde].reset_index(drop=True), avert


def executer_csbo_v2(source, date_chargement=None, date_alerte: str | None = None,
                     defauts: dict | None = None, perimetres: pd.DataFrame | None = None,
                     diagnostic: dict | None = None) -> tuple[pd.DataFrame, list[str]]:
    """CSBO+ v2 (CAI × zone, seuil de alert_param_v2). Renvoie (alertes, avertissements)."""
    print("# Alerte CSBO+ (v2)")
    date_alerte = date_alerte or time.strftime("%d/%m/%Y")
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    r = lire_retours_v2(source, {"chargement_depuis": pd.Timestamp(date_chargement) - relativedelta(months=1),
                                 "manifestations": MANIFESTATIONS, "ards": ARDS, **EXCLUSIONS})
    if r.empty:
        print("## 0 alerte(s) CSBO+")
        return pd.DataFrame(columns=CLE_ALERTE + ["CS"]), []
    cs = r.groupby(CLE_ALERTE + ["ARD_DAMAGE_GROUP_C"], dropna=False)["N_RETURNS"].sum().rename("CS").reset_index()
    cs = cs.join(_attributs(r), on="CAI")
    cs, avert = choisir_parametres(cs, source.parametres("v2"), "CSBO", defauts)
    if (cs["METHOD"] == "STAT").any():
        avert.append("CSBO+ : méthode STAT pas encore disponible, seuil FIXE appliqué.")
    tourne, a2 = choisir_regles(cs, perimetres, "CSBO")
    avert += a2
    cs["PARAM_ID_CSBO"] = cs["PARAM_ID"]
    alerte = decider(diagnostic, "CSBO", cs, [
        (COUPE, tourne), (INACTIF, cs["ACTIVE"] == 1),
        ("retours Q/L/Z du mois sous le seuil", cs["CS"] > cs["THRESHOLD"], True),
        ("retours Q/L/Z sous MIN_RETURNS", cs["CS"] >= cs["MIN_RETURNS"]),
    ], score=cs["CS"], seuil=cs["THRESHOLD"])
    alertes = cs[alerte].copy()
    alertes["ALERT_DATE"] = date_alerte
    avant = alertes
    alertes = _deja_levees(alertes, source.tableau_alertes("v2"), "CSBO", date_alerte)
    marquer_deja_levees(diagnostic, "CSBO", avant, alertes, CLE_REGLE)
    print(f"## {len(alertes)} alerte(s) CSBO+")
    return alertes[["ALERT_DATE"] + CLE_ALERTE + ["CS", "PARAM_ID_CSBO", "THRESHOLD", "METHOD"]].reset_index(
        drop=True), avert


class Chrono:
    """Affiche la durée de chaque étape du run (pour repérer ce qui coûte, sur la recette ou dans Dataiku)."""

    def __init__(self):
        self.t = self.t0 = time.perf_counter()

    def etape(self, nom: str) -> None:
        maintenant = time.perf_counter()
        print(f"## durée {nom} : {maintenant - self.t:.1f} s (total {maintenant - self.t0:.1f} s)")
        self.t = maintenant


def _peut_tourner(perimetres: pd.DataFrame | None, regle: str) -> bool:
    """False seulement si l'algorithme est coupé partout (aucune ligne du choix ne le laisse tourner) ; un
    algorithme sur demande (COHORTE_PART) ne tourne que si une ligne le cite."""
    from .parametres import FILTRES, SUR_DEMANDE, lire_liste_regles
    if regle in SUR_DEMANDE:
        if perimetres is None or perimetres.empty or "RULES" not in perimetres.columns.str.upper():
            return False
        p = perimetres.copy()
        p.columns = [str(c).upper() for c in p.columns]
        return any(regle in r for r in p["RULES"].map(lire_liste_regles))
    if perimetres is None or perimetres.empty:
        return True
    p = perimetres.copy()
    p.columns = [str(c).upper() for c in p.columns]
    regles = p["RULES"].map(lire_liste_regles) if "RULES" in p.columns else pd.Series([set()] * len(p))
    filtres = p.reindex(columns=FILTRES).astype("string").apply(lambda s: s.str.strip()).replace({"": pd.NA, "*": pd.NA})
    generale = filtres.isna().all(axis=1)
    if not generale.any():                      # des périmètres sans règle : tout tourne
        return True
    # une ligne générale qui exclut l'algorithme, et aucune ligne qui l'autorise ailleurs
    return any((not r) or regle in r for r in regles)


def _vers_regles(df: pd.DataFrame, regle: str, **colonnes) -> pd.DataFrame:
    """Alertes d'un algorithme -> lignes de alert_rule_v2.

    ``colonnes`` : colonne cible = nom d'une colonne de ``df`` (texte) ou valeur constante (autre).
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=COLONNES_REGLES)
    d = df.copy()
    nouvelles = {cible: (d[origine] if isinstance(origine, str) else origine) for cible, origine in colonnes.items()}
    for cible, v in nouvelles.items():
        d[cible] = v
    d["RULE"] = regle
    return d.reindex(columns=COLONNES_REGLES)


def synthese(regles: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par CAI × zone × usine × RD × vie : algorithmes déclenchés et valeur de chacun (une alerte par
    usine a sa propre ligne, zone « * »)."""
    if regles.empty:
        return pd.DataFrame(columns=[c for c in COLONNES_SYNTHESE if c not in ("RETURN_NB", "QLZ_PERCENTAGE")])
    r = regles.copy()
    r.columns = [str(c).upper() for c in r.columns]
    for c in ("VALUE", "SCORE"):
        r[c] = pd.to_numeric(r[c], errors="coerce")
    if "PLANT_C" not in r.columns:
        r["PLANT_C"] = pd.NA
    r["PLANT_C"] = r["PLANT_C"].astype("string")
    ordre = {k: i for i, k in enumerate(REGLES)}
    cles = ["ALERT_DATE"] + CLE_REGLE

    def liste_regles(v):
        return " + ".join(sorted(set(v), key=lambda x: ordre.get(x, 99)))
    t = r.groupby(cles, dropna=False).agg(RULES_TRIGGERED=("RULE", liste_regles),
                                         NB_RULES=("RULE", "nunique")).reset_index()
    # colonne de la synthèse : (algorithme, valeur lue)
    valeurs = {"DELTA_N": ("DELTA_N", "VALUE"), "Z_6Q": ("DELTA_N", "SCORE"), "CS": ("CSBO", "VALUE"),
               "CUSUM": ("CUSUM", "VALUE"), "EMERGENCE": ("EMERGENCE", "VALUE"), "FUNNEL": ("FUNNEL", "VALUE"),
               "PROJECTION": ("PROJECTION", "VALUE"), "PROJECTION_USINE": ("PROJECTION_USINE", "VALUE"),
               "COHORTE": ("COHORTE", "VALUE"), "COHORTE_PART": ("COHORTE_PART", "VALUE")}
    for col, (regle, quoi) in valeurs.items():
        v = r[r["RULE"] == regle].groupby(cles, dropna=False)[quoi].max().rename(col)
        t = t.join(v, on=cles)
    return t


def calculer_alertes_v2(source, date_chargement=None, date_alerte: str | None = None,
                        defauts: dict | None = None, diagnostic: dict | None = None
                        ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Alertes v2 sans rien écrire. Renvoie (détail Delta N, synthèse, une ligne par algorithme déclenché).

    ``defauts`` : {algorithme: {...}} — réglage des cases sans ligne de paramètres, par exemple
    ``{"DELTA_N": {"METHOD": "FIXE", "THRESHOLD": 5}}``.

    Un algorithme coupé partout (alert_scope_v2) ne lit pas ses données.
    """
    from .exposition import executer_funnel, executer_projection, lire_retours_projection, lire_ventes
    from .exposition import PROJECTION_HISTORIQUE_ANS
    from .historique import executer_cohorte, executer_cusum, executer_emergence, preparer_historique
    from .usine import executer_cohorte_usine, executer_projection_usine, lire_donnees_usine

    defauts = defauts or {}
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    date_alerte = date_alerte or time.strftime("%d/%m/%Y")
    perimetres = source.perimetres() if hasattr(source, "perimetres") else None
    chrono = Chrono()
    avert = []

    # lectures partagées : 18 mois en date de retour, dernier mois chargé
    fin_retour = source.derniere_date_retour()
    six = lire_six_trimestres(source)
    mois = lire_dernier_mois(source, date_chargement)
    charges = mois.groupby(CLE_ALERTE)["N_RETURNS"].sum().rename("RETURNS_MONTH") if not mois.empty else \
        pd.Series(dtype=float, name="RETURNS_MONTH")
    chrono.etape("lecture des retours (18 mois + dernier mois)")

    detail, dn, a = executer_delta_n_v2(source, date_chargement, date_alerte, defauts.get("DELTA_N"), perimetres,
                                        diagnostic, six=six, mois=mois)
    avert += a
    chrono.etape("DELTA_N")
    cs, a = executer_csbo_v2(source, date_chargement, date_alerte, defauts.get("CSBO"), perimetres, diagnostic)
    avert += a
    chrono.etape("CSBO")

    historique = preparer_historique(six, fin_retour)
    deja = source.tableau_alertes("v2")
    resultats = {}
    for regle, fonction, extra in (("CUSUM", executer_cusum, {}), ("EMERGENCE", executer_emergence, {}),
                                   ("COHORTE_PART", executer_cohorte, {"fin": fin_retour})):
        if _peut_tourner(perimetres, regle):
            res, a = fonction(source, historique, date_alerte, defauts.get(regle), perimetres, charges=charges,
                              diagnostic=diagnostic, **extra)
            avert += a
            resultats[regle] = _deja_levees(res, deja, regle, date_alerte)
            marquer_deja_levees(diagnostic, regle, res, resultats[regle], CLE_REGLE)
            chrono.etape(regle)

    ventes = None
    if _peut_tourner(perimetres, "FUNNEL") or _peut_tourner(perimetres, "PROJECTION"):
        ventes = lire_ventes(source, pd.Timestamp(fin_retour) - relativedelta(years=PROJECTION_HISTORIQUE_ANS + 1))
        chrono.etape("lecture des ventes")
    if _peut_tourner(perimetres, "FUNNEL"):
        res, a = executer_funnel(source, six, ventes, fin_retour, date_alerte, defauts.get("FUNNEL"), perimetres,
                                 charges=charges, diagnostic=diagnostic)
        avert += a
        resultats["FUNNEL"] = _deja_levees(res, deja, "FUNNEL", date_alerte)
        marquer_deja_levees(diagnostic, "FUNNEL", res, resultats["FUNNEL"], CLE_REGLE)
        chrono.etape("FUNNEL")
    if _peut_tourner(perimetres, "PROJECTION"):
        rproj = lire_retours_projection(source, fin_retour) if ventes is not None and not ventes.empty else \
            pd.DataFrame()
        chrono.etape("lecture des retours agrégés (projection, 6 ans)")
        res, a = executer_projection(source, rproj, ventes, fin_retour, date_alerte, defauts.get("PROJECTION"),
                                     perimetres, charges=charges, diagnostic=diagnostic)
        avert += a
        resultats["PROJECTION"] = _deja_levees(res, deja, "PROJECTION", date_alerte)
        marquer_deja_levees(diagnostic, "PROJECTION", res, resultats["PROJECTION"], CLE_REGLE)
        chrono.etape("PROJECTION")
    # algorithmes par usine : production et retours par CAI × usine, lus une fois
    if _peut_tourner(perimetres, "COHORTE") or _peut_tourner(perimetres, "PROJECTION_USINE"):
        rusine, production = lire_donnees_usine(source, fin_retour, date_chargement)
        chrono.etape("lecture des retours par usine et de la production")
        for regle, fonction in (("COHORTE", executer_cohorte_usine), ("PROJECTION_USINE", executer_projection_usine)):
            if _peut_tourner(perimetres, regle):
                res, a = fonction(source, rusine, production, fin_retour, date_alerte, defauts.get(regle), perimetres,
                                  diagnostic=diagnostic)
                avert += a
                resultats[regle] = _deja_levees(res, deja, regle, date_alerte)
                marquer_deja_levees(diagnostic, regle, res, resultats[regle], CLE_REGLE)
                chrono.etape(regle)
    cu, em, cp, fu, pr = (resultats.get(k, pd.DataFrame()) for k in ("CUSUM", "EMERGENCE", "COHORTE_PART", "FUNNEL",
                                                                    "PROJECTION"))
    co, pu = (resultats.get(k, pd.DataFrame()) for k in ("COHORTE", "PROJECTION_USINE"))
    for x in dict.fromkeys(avert):
        print("⚠️", x)

    if not dn.empty:
        dn = dn.assign(_SEUIL=np.where(dn["METHOD_DELTA_N"] == "STAT", dn["Z_THRESHOLD"], dn["THRESHOLD"]),
                       _INFO=[f"z dernier mois {z:.1f} ; référence {ref}" if m == "STAT" else f"référence {ref}"
                              for z, m, ref in zip(dn["Z_MONTH"], dn["METHOD_DELTA_N"], dn["REFERENCE"])])
    regles = pd.concat([
        _vers_regles(dn, "DELTA_N", VALUE="DELTA_N", SCORE="Z_6Q", THRESHOLD="_SEUIL",
                     METHOD="METHOD_DELTA_N", PARAM_ID="PARAM_ID_DELTA_N", INFO="_INFO"),
        _vers_regles(cs, "CSBO", VALUE="CS", SCORE=np.nan, RETURNS_MONTH="CS", PARAM_ID="PARAM_ID_CSBO"),
        _vers_regles(cu, "CUSUM"),
        _vers_regles(em, "EMERGENCE"),
        _vers_regles(co, "COHORTE"),
        _vers_regles(cp, "COHORTE_PART"),
        _vers_regles(fu, "FUNNEL"),
        _vers_regles(pr, "PROJECTION"),
        _vers_regles(pu, "PROJECTION_USINE"),
    ], ignore_index=True)
    regles["ALERT_DATE"] = date_alerte
    for c in ("VALUE", "SCORE", "THRESHOLD", "RETURNS_MONTH", "PARAM_ID"):
        regles[c] = pd.to_numeric(regles[c], errors="coerce").astype(float)
    regles = regles.sort_values(CLE_REGLE + ["RULE"]).reset_index(drop=True)

    tableau = synthese(regles)
    if not tableau.empty:
        debut = pd.Timestamp(date_chargement) - relativedelta(months=1)
        conditions = {"cais": tableau["CAI"].unique().tolist(), "grds": tableau["RD_DAMAGE_GROUP_C"].unique().tolist(),
                      "chargement_depuis": debut, **EXCLUSIONS}
        total = lire_retours_v2(source, conditions).groupby(CLE_ALERTE)["N_RETURNS"].sum().rename("RETURN_NB")
        qlz = lire_retours_v2(source, dict(conditions, manifestations=MANIFESTATIONS)).groupby(CLE_ALERTE)[
            "N_RETURNS"].sum().rename("QLZ")
        tableau = tableau.join(total, on=CLE_ALERTE).join(qlz, on=CLE_ALERTE)
        par_zone = tableau["PLANT_C"].isna() | (tableau["PLANT_C"].astype("string").str.strip() == "")
        tableau.loc[par_zone, "RETURN_NB"] = tableau.loc[par_zone, "RETURN_NB"].fillna(0.0)
        with np.errstate(divide="ignore", invalid="ignore"):
            tableau["QLZ_PERCENTAGE"] = np.where(tableau["RETURN_NB"] > 0,
                                                 tableau["QLZ"].fillna(0.0) * 100 / tableau["RETURN_NB"], 0.0)
        tableau.loc[~par_zone, ["RETURN_NB", "QLZ_PERCENTAGE"]] = np.nan   # par usine : pas de total par zone
        tableau = tableau.drop(columns="QLZ")
    tableau = tableau.reindex(columns=COLONNES_SYNTHESE)
    tableau = tableau.sort_values(["NB_RULES"] + CLE_REGLE, ascending=[False] + [True] * len(CLE_REGLE),
                                  na_position="first").reset_index(drop=True)
    return detail, tableau, regles


__all__ = ["calculer_alertes_v2", "cases_delta_n", "executer_csbo_v2", "executer_delta_n_v2", "reference",
           "surdispersion", "synthese"]
