"""qualikpi.alerting v2 : maille CAI × zone, référence = cluster sans le CAI, paramétrage alert_param_v2,
choix des algorithmes, Delta N FIXE / STAT, CSBO+, CUSUM, EMERGENCE, synthèse."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from qualikpi.alerting import SourceMemoire, calculer_alertes
from qualikpi.alerting.ecriture import (COLONNES_DELTA_N_V2, COLONNES_REGLES_V2, COLONNES_TABLEAU_V2,
                                        lignes_a_ecrire)
from qualikpi.alerting.historique import executer_cusum, executer_emergence
from qualikpi.alerting.parametres import FILTRES, choisir_parametres, choisir_regles, lire_liste_regles
from qualikpi.alerting.sources import filtres_sql, remplacements_clusters, texte_sql
from qualikpi.alerting.v2 import cases_delta_n, reference, surdispersion, synthese

JOUR = "15/12/2026"


def _source(base, regles_v2=None, parametres_v2=None, perimetres_v2=None):
    return SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                         parametres_v2=base["parametres_v2"] if parametres_v2 is None else parametres_v2,
                         tableau_alertes_v2=regles_v2, perimetres_v2=perimetres_v2)


@pytest.fixture(scope="module")
def run_v2(base):
    return calculer_alertes(_source(base), date_alerte=JOUR, version="v2")


# --------------------------------------------------------------------------- paramètres
def _cases(**valeurs):
    ligne = {c: valeurs.get(c) for c in FILTRES}
    return pd.DataFrame([ligne])


def test_ligne_la_plus_precise_et_cumul_des_filtres():
    p = pd.DataFrame({"PARAM_ID": [1, 2, 3], "RULE": "DELTA_N",
                      "PRODUCT_LINE_TB": ["TC", "TC", "*"], "CATEGORY_TB": [None, "REC", None],
                      "CAI": [None, "*", "26706"], "METHOD": ["FIXE", "FIXE", "STAT"],      # Excel : zéro perdu
                      "THRESHOLD": [4, 6, None], "Z_THRESHOLD": [None, None, 2.5]})
    r, _ = choisir_parametres(pd.concat([_cases(PRODUCT_LINE_TB="TC", CATEGORY_TB="REC", CAI="026706"),
                                         _cases(PRODUCT_LINE_TB="TC", CATEGORY_TB="REC", CAI="044474"),
                                         _cases(PRODUCT_LINE_TB="TC", CATEGORY_TB="X", CAI="026706"),
                                         _cases(PRODUCT_LINE_TB="PL")], ignore_index=True), p, "DELTA_N")
    assert list(r["PARAM_ID"].fillna(0)) == [3, 2, 3, 0]          # la ligne du CAI l'emporte, même seule
    assert list(r["METHOD"]) == ["STAT", "FIXE", "STAT", "STAT"]                  # sans ligne : STAT par défaut
    assert r.loc[0, "Z_THRESHOLD"] == 2.5 and r.loc[1, "THRESHOLD"] == 6 and r.loc[3, "THRESHOLD"] == 5   # défaut


def test_une_ligne_sur_un_cai_l_emporte():
    p = pd.DataFrame({"PARAM_ID": [1, 2, 3], "RULE": "DELTA_N", "CAI": [None, None, "100014"],
                      "PRODUCT_LINE_TB": ["TC", "TC", None], "GEOGRAPHIC_AREA_C": [None, "EUR", None],
                      "LIFE_TYPE": [None, "N", None], "METHOD": "STAT", "Z_THRESHOLD": [3, 2.5, 5]})
    r, _ = choisir_parametres(pd.concat([_cases(CAI="100014", PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="EUR",
                                                LIFE_TYPE="N"),
                                         _cases(CAI="100015", PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="EUR",
                                                LIFE_TYPE="N"),
                                         _cases(CAI="100015", PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="NCA")],
                                        ignore_index=True), p, "DELTA_N")
    assert list(r["PARAM_ID"]) == [3, 2, 1] and list(r["Z_THRESHOLD"]) == [5, 2.5, 3]


def test_exclusion_egalite_et_regle():
    p = pd.DataFrame({"PARAM_ID": [5, 4, 9], "RULE": ["DELTA_N", "DELTA_N", "CSBO"],
                      "PRODUCT_LINE_TB": [None, None, "TC"], "GEOGRAPHIC_AREA_C": ["EUR", None, None],
                      "LIFE_TYPE": [None, "N", None], "METHOD": "FIXE", "THRESHOLD": [3, 7, 1],
                      "ACTIVE": [0, 1, 1]})
    r, avert = choisir_parametres(_cases(PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="EUR", LIFE_TYPE="N"), p,
                                  "DELTA_N")
    assert r.loc[0, "PARAM_ID"] == 4 and r.loc[0, "ACTIVE"] == 1 and avert       # égalité : plus petite PARAM_ID
    r, _ = choisir_parametres(_cases(PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="EUR", LIFE_TYPE="R"), p, "DELTA_N")
    assert r.loc[0, "PARAM_ID"] == 5 and r.loc[0, "ACTIVE"] == 0                 # exclusion
    r, _ = choisir_parametres(_cases(PRODUCT_LINE_TB="TC"), p, "CSBO")
    assert r.loc[0, "PARAM_ID"] == 9


def test_reglages_par_defaut_selon_l_algorithme():
    p = pd.DataFrame({"PARAM_ID": [1], "RULE": ["EMERGENCE"], "PRODUCT_LINE_TB": ["TC"]})
    r, _ = choisir_parametres(_cases(PRODUCT_LINE_TB="TC"), p, "EMERGENCE")
    assert r.loc[0, "PARAM_ID"] == 1 and r.loc[0, "THRESHOLD"] == 1.5 and r.loc[0, "MIN_RETURNS"] == 5
    r, _ = choisir_parametres(_cases(PRODUCT_LINE_TB="PL"), p, "CUSUM")
    assert r.loc[0, "THRESHOLD"] == 5 and r.loc[0, "MIN_RETURNS"] == 3


def test_choix_des_algorithmes():
    assert lire_liste_regles(" delta_n; Cusum,EMERGENCE ") == {"DELTA_N", "CUSUM", "EMERGENCE"}
    assert lire_liste_regles(None) == set()
    perim = pd.DataFrame({"SCOPE_ID": [1, 2, 3], "PRODUCT_LINE_TB": ["TC", "TC", None],
                          "GEOGRAPHIC_AREA_C": [None, "EUR", None], "LIFE_TYPE": [None, None, "R"],
                          "RULES": ["DELTA_N;CUSUM", "EMERGENCE", None]})
    cases = pd.concat([_cases(PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="NCA"),
                       _cases(PRODUCT_LINE_TB="TC", GEOGRAPHIC_AREA_C="EUR"),
                       _cases(PRODUCT_LINE_TB="PL", LIFE_TYPE="R"), _cases(PRODUCT_LINE_TB="PL")],
                      ignore_index=True)
    attendu = {"DELTA_N": [True, False, True, True], "CUSUM": [True, False, True, True],
               "EMERGENCE": [False, True, True, True], "CSBO": [False, False, True, True]}
    for regle, valeurs in attendu.items():
        tourne, _ = choisir_regles(cases, perim, regle)
        assert list(tourne) == valeurs, regle
    _, avert = choisir_regles(cases, perim.assign(RULES="DELTA_N;FOO"), "DELTA_N")
    assert avert and "FOO" in avert[0]


# --------------------------------------------------------------------------- Delta N
def test_reference_cluster_sans_le_cai():
    # A et B : même cluster K, catégories différentes ; C : même catégorie que A mais pas de cluster
    r = pd.DataFrame({"CAI": ["A"] * 2 + ["B"] * 2 + ["C"] * 2 + ["D"] * 2, "GEOGRAPHIC_AREA_C": "EUR",
                      "CATEGORY_TB": ["C1"] * 2 + ["C2"] * 2 + ["C1"] * 4, "PRODUCT_LINE_TB": "PL",
                      "CLUSTER_RESULT": ["K"] * 4 + [None] * 4, "LIFE_TYPE": "N", "AGE_MONTH": 5,
                      "RD_DAMAGE_GROUP_C": ["G1", "G2"] * 4, "ARD_DAMAGE_GROUP_C": "3",
                      "N_RETURNS": [90, 10, 10, 90, 50, 50, 30, 70]})
    assert list(reference(r).iloc[[0, 4]]) == ["cluster:K", "catégorie:C1|PL"]
    d = cases_delta_n(r).set_index(["CAI", "RD_DAMAGE_GROUP_C"])
    assert d.loc[("A", "G1"), "P"] == pytest.approx(0.1)          # référence de A = B seul (son cluster)
    assert d.loc[("A", "G1"), "EXPECTED"] == pytest.approx(10) and d.loc[("A", "G1"), "DELTA_N"] == pytest.approx(80)
    assert d.loc[("C", "G1"), "P"] == pytest.approx(0.3)          # sans cluster : sa catégorie (D), sans lui


def test_surdispersion_au_moins_1():
    rng = np.random.default_rng(0)
    e = np.full(200, 10.0)
    cases = pd.DataFrame({"G": "x", "EXPECTED": e, "VARIANCE": e, "OBSERVED": e + rng.normal(0, 2 * np.sqrt(e))})
    phi = surdispersion(cases, ["G"])["x"]
    assert 3 < phi < 5.5                                                # écart réel ≈ 2 écarts-types -> φ ≈ 4
    cases["OBSERVED"] = e
    assert surdispersion(cases, ["G"])["x"] == 1.0


def test_v2_fixe_et_stat(base, run_v2):
    detail, tableau, regles = run_v2
    dn = regles[regles["RULE"] == "DELTA_N"]
    assert "100001" in set(dn["CAI"])                                        # dérive G1
    assert "100002" in set(regles.loc[regles["RULE"] == "CSBO", "CAI"])      # CSBO+ (seuil 6 en v2)
    assert set(regles["GEOGRAPHIC_AREA_C"]) <= {"EU", "NA", "#"}             # maille zone
    assert "100014" not in set(dn["CAI"])                                    # ligne 4 : CAI exclu (ACTIVE = 0)
    assert dn["INFO"].str.contains("cluster:").all()
    assert set(detail.columns) >= set(COLONNES_DELTA_N_V2)

    _, _, stat = calculer_alertes(_source(base, parametres_v2=pd.DataFrame()), date_alerte=JOUR, version="v2")
    dn = stat[stat["RULE"] == "DELTA_N"]
    assert "100001" in set(dn["CAI"]) and (dn["SCORE"] > 3).all() and (dn["METHOD"] == "STAT").all()


# --------------------------------------------------------------------------- CUSUM / EMERGENCE
class _Params:
    """Source minimale pour appeler une règle directement (pas de paramètres)."""

    def parametres(self, version="v2"):
        return pd.DataFrame()


def _historique(seed=1, hausse=None, nouveau=False):
    """60 CAI × 24 mois, 2 RD (G1 20 %, G2 80 %) ; ``hausse`` : (CAI, part de G1 sur les mois 0 à 3)."""
    rng = np.random.default_rng(seed)
    lignes = []
    for i in range(60):
        cai = f"C{i}"
        for m in range(24):
            n = 60
            p1 = hausse[1] if hausse and cai == hausse[0] and m < 4 else 0.2
            x1 = rng.binomial(n, p1)
            lignes += [(cai, m, "G1", x1), (cai, m, "G2", n - x1)]
            if nouveau and cai == "C1" and m < 3:
                lignes.append((cai, m, "G9", 6))
    h = pd.DataFrame(lignes, columns=["CAI", "MOIS", "RD_DAMAGE_GROUP_C", "N_RETURNS"])
    return h.assign(GEOGRAPHIC_AREA_C="EU", LIFE_TYPE="N", CATEGORY_TB="C", PRODUCT_LINE_TB="PL",
                    SCULPTURE_C="S", CLUSTER_RESULT="K", REFERENCE="cluster:K", ARD_DAMAGE_GROUP_C="3",
                    N_RETURNS=lambda d: d["N_RETURNS"] * 1.0)


def test_cusum_detecte_une_hausse_durable():
    a, _ = executer_cusum(_Params(), _historique(hausse=("C7", 0.4)), JOUR)
    assert set(a["CAI"]) == {"C7"} and set(a["RD_DAMAGE_GROUP_C"]) == {"G1"}
    assert (a["CUSUM"] > 5).all() and a["INFO"].str.contains("depuis").all()
    calme, _ = executer_cusum(_Params(), _historique(), JOUR)
    assert len(calme) <= 1                                    # pas de dérive : (presque) aucune alerte


def test_emergence_detecte_un_rd_nouveau():
    a, _ = executer_emergence(_Params(), _historique(nouveau=True), JOUR)
    g9 = a[a["RD_DAMAGE_GROUP_C"] == "G9"]
    assert list(g9["CAI"]) == ["C1"] and g9["VALUE"].iloc[0] == 999 and g9["INFO"].iloc[0].startswith("nouveau")
    a, _ = executer_emergence(_Params(), _historique(hausse=("C7", 0.45)), JOUR)
    assert "C7" in set(a["CAI"])


def test_v2_quatre_algorithmes_et_synthese(run_v2):
    _, tableau, regles = run_v2
    assert set(regles["RULE"]) >= {"DELTA_N", "CSBO", "CUSUM", "EMERGENCE"}
    # 100001 G1 : dérive contre la catégorie ET contre son propre passé
    l = tableau[(tableau["CAI"] == "100001") & (tableau["RD_DAMAGE_GROUP_C"] == "G1")]
    assert (l["NB_RULES"] >= 2).any() and l["RULES_TRIGGERED"].str.contains("DELTA_N").any()
    assert list(tableau.columns) == COLONNES_TABLEAU_V2
    assert tableau["NB_RULES"].is_monotonic_decreasing                       # les plus solides en premier
    assert tableau.loc[tableau["RULES_TRIGGERED"].str.contains("CSBO"), "CS"].gt(0).all()
    r = pd.DataFrame({"ALERT_DATE": JOUR, "RULE": ["CUSUM", "DELTA_N", "CSBO"], "CAI": "A",
                      "GEOGRAPHIC_AREA_C": "EU", "RD_DAMAGE_GROUP_C": "G1",
                      "LIFE_TYPE": "N", "VALUE": [7.0, 4.0, 9.0], "SCORE": [7.0, 3.5, np.nan]})
    s = synthese(r).iloc[0]
    assert s["RULES_TRIGGERED"] == "DELTA_N + CSBO + CUSUM" and s["NB_RULES"] == 3
    assert s["DELTA_N"] == 4 and s["Z_6Q"] == 3.5 and s["CUSUM"] == 7 and s["CS"] == 9


def test_v2_choix_des_algorithmes_par_perimetre(base):
    perim = pd.DataFrame({"SCOPE_ID": [1], "RULES": ["CUSUM"]})
    _, _, regles = calculer_alertes(_source(base, perimetres_v2=perim), date_alerte=JOUR, version="v2")
    assert set(regles["RULE"]) == {"CUSUM"}


def test_v2_alerte_du_mois_non_relevee(base, run_v2):
    _, _, regles = run_v2
    deja = (regles.groupby("RULE").head(1).assign(ALERT_DATE=pd.Timestamp("2026-12-03")))
    _, _, ensuite = calculer_alertes(_source(base, regles_v2=deja), date_alerte=JOUR, version="v2")
    cles = ["RULE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
    k = lambda d: set(d[cles].astype("string").fillna("").apply(tuple, axis=1))  # noqa: E731
    assert not k(deja) & k(ensuite)
    assert len(ensuite) == len(regles) - len(deja)


def test_v2_lignes_ecrites_et_sql(run_v2):
    detail, tableau, regles = run_v2
    ligne = lignes_a_ecrire(tableau, COLONNES_TABLEAU_V2)[0]
    assert len(ligne) == 20 and ligne[0].day == 15
    assert len(lignes_a_ecrire(regles, COLONNES_REGLES_V2)[0]) == 14
    assert len(lignes_a_ecrire(detail, COLONNES_DELTA_N_V2)[0]) == 9
    assert all(np.isfinite(v) for l in lignes_a_ecrire(regles, COLONNES_REGLES_V2) for v in l
               if isinstance(v, float))                                        # pas d'infini vers Oracle
    filtres, _ = filtres_sql({"pays": ["FR", "DE"]})
    assert "(r.COUNTRY_C, 0) IN" in filtres
    sql = texte_sql("v2/retours_alertes_v2.sql", schema="BI1_DM", cai="CAI", fab="MANUFACT_YEAR_MONTH",
                    age="MANUFACT_AGE_MONTH", filtres=filtres, **remplacements_clusters("BI1_R_CAI_CLUSTER", "BI1_DM"))
    assert "BI1_DM.BI1_R_CAI_CLUSTER" in sql and "clu.CLUSTER_RESULT AS CLUSTER_RESULT" in sql and "{" not in sql
    sans = texte_sql("v2/retours_alertes_v2.sql", schema="BI1_DM", cai="CAI", fab="F", age="A", filtres="",
                     **remplacements_clusters(None, "BI1_DM"))
    assert "CAST(NULL AS VARCHAR2(100)) AS CLUSTER_RESULT" in sans and "clu." not in sans


def test_rejeu_v2_compare_a_la_production_v1(base):
    from qualikpi.alerting.rejeu import rejouer_et_comparer
    jour = pd.Timestamp.today().normalize()
    _, v1 = calculer_alertes(_source(base), date_alerte=f"{jour:%d/%m/%Y}")
    source = SourceMemoire(base["retours"], base["cais"], base["parametres"], v1.assign(ALERT_DATE=jour),
                           parametres_v2=base["parametres_v2"])
    res = rejouer_et_comparer(source, [jour - pd.Timedelta(days=7), jour], version="v2", version_base="v1")
    ecarts = res[jour]["ecarts_tableau"]
    assert set(ecarts["ECART"]) <= {"les deux", "seulement en base", "seulement au rejeu"}
    assert (ecarts["ECART"] == "les deux").any() and "RULES_TRIGGERED_REJEU" in ecarts.columns
    assert set(ecarts["RULES_BASE"].dropna()) <= {"DELTA_N", "CSBO", "DELTA_N + CSBO"}
    assert len(res["synthese"]) == 2 and "regles" in res[jour]


def test_csbo_v2_identique_a_la_v1_avec_les_seuils_repris(base):
    """Seuils v2 repris de la v1, pas d'historique : CSBO+ v2 = CSBO+ v1, alerte par alerte et valeur par valeur."""
    from qualikpi.alerting.stockage import parametres_v2_depuis_v1
    p = base["parametres"].copy()
    p.loc[len(p)] = {"PRODUCT_LINE_TB": "PL", "ARD_DAMAGE_GROUP_C": "4", "GEOGRAPHIC_AREA_C": "NA",
                     "LIFE_TYPE": "C", "THRESHOLD_DELTAN": None, "THRESHOLD_CSBO": 30.0, "THRESHOLD_START": 0.0}
    source = SourceMemoire(base["retours"], base["cais"], p, pd.DataFrame(),
                           parametres_v2=parametres_v2_depuis_v1(p))
    _, v1 = calculer_alertes(source, date_alerte=JOUR)
    _, _, regles = calculer_alertes(source, date_alerte=JOUR, version="v2")
    cles = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
    a = v1[v1["CS"] > 0].set_index(cles)["CS"].astype(float).sort_index()
    b = regles[regles["RULE"] == "CSBO"].set_index(cles)["VALUE"].astype(float).sort_index()
    assert len(a) > 0 and a.index.equals(b.index) and (a.values == b.values).all()


def test_rejeu_v2_contre_v2_identique(base):
    from qualikpi.alerting.rejeu import rejouer_et_comparer
    jour = pd.Timestamp.today().normalize()
    _, _, regles = calculer_alertes(_source(base), date_alerte=f"{jour:%d/%m/%Y}", version="v2")
    source = _source(base, regles_v2=regles.assign(ALERT_DATE=jour))
    res = rejouer_et_comparer(source, [jour], version="v2", version_base="v2")
    ecarts = res[jour]["ecarts_tableau"]
    # en mémoire, la synthèse « en base » est déduite des lignes par algorithme (sans RETURN_NB) : on compare
    # qui est en alerte et quels algorithmes
    assert not ecarts["ECART"].isin(["seulement en base", "seulement au rejeu"]).any()
    assert (ecarts["RULES_TRIGGERED_BASE"] == ecarts["RULES_TRIGGERED_REJEU"]).all()


def test_forcer_methode_et_diagnostic(base):
    diag = {}
    _, _, regles = calculer_alertes(_source(base), date_alerte=JOUR, version="v2", diagnostic=diag,
                                    defauts={"DELTA_N": {"METHOD_FORCEE": "FIXE"}})
    d = diag["delta_n"]
    assert (d["METHOD"] == "FIXE").all() and d["Z_6Q"].dropna().is_monotonic_decreasing
    assert int(d["ALERTE"].sum()) == (regles["RULE"] == "DELTA_N").sum()
    assert (regles.loc[regles["RULE"] == "DELTA_N", "METHOD"] == "FIXE").all()


def test_rd_plus_precis_que_l_ard():
    p = pd.DataFrame({"PARAM_ID": [1, 2], "RULE": "DELTA_N", "ARD_DAMAGE_GROUP_C": ["3", None],
                      "RD_DAMAGE_GROUP_C": [None, "3C1"], "METHOD": "STAT", "Z_THRESHOLD": [3, 4]})
    r, avert = choisir_parametres(pd.concat([_cases(ARD_DAMAGE_GROUP_C="3", RD_DAMAGE_GROUP_C="3C1"),
                                             _cases(ARD_DAMAGE_GROUP_C="3", RD_DAMAGE_GROUP_C="3C2")],
                                            ignore_index=True), p, "DELTA_N")
    assert list(r["PARAM_ID"]) == [2, 1] and not avert


def test_rejeu_contre_v1_recalculee_sans_historique(base):
    from qualikpi.alerting.rejeu import rejouer_et_comparer
    from qualikpi.alerting.stockage import parametres_v2_depuis_v1
    jour = pd.Timestamp.today().normalize()
    source = SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                           parametres_v2=parametres_v2_depuis_v1(base["parametres"]))
    res = rejouer_et_comparer(source, [jour], version="v2", version_base="v1-recalcul", sans_historique=True)
    e = res[jour]["ecarts_tableau"]
    assert (e["ECART"] == "les deux").any() and e["RULES_BASE"].notna().any()
    # CSBO+ : mêmes alertes des deux côtés
    cs_v1 = set(e.loc[e["RULES_BASE"].str.contains("CSBO", na=False), "CAI"])
    cs_v2 = set(e.loc[e["RULES_TRIGGERED_REJEU"].str.contains("CSBO", na=False), "CAI"])
    assert cs_v1 == cs_v2


# --------------------------------------------------------------------------- FUNNEL / PROJECTION / COHORTE
def _retours_cluster(rng, n_cai=40, derive=None, annees=None, aujourd_hui=pd.Timestamp("2026-12-15")):
    """Retours synthétiques d'un cluster K (zone EU, vie N) : G1 ≈ 1 ‰ des ventes, G2 ≈ 4 ‰.
    ``derive`` : (CAI, facteur sur G1, années de fabrication concernées ou None)."""
    lignes = []
    annees = annees or [aujourd_hui.year]
    for i in range(n_cai):
        cai = f"C{i}"
        for an in annees:
            for rd, taux in (("G1", 1e-3), ("G2", 4e-3)):
                f = derive[1] if derive and cai == derive[0] and rd == "G1" and (derive[2] is None or an in derive[2]) \
                    else 1.0
                for k in range(0, min(4, aujourd_hui.year - an) + 1):        # une ligne par année d'âge atteinte
                    n = rng.poisson(10_000 * taux * f / 3)
                    if n:
                        lignes.append((cai, rd, an, 12 * k + 6, n))
    r = pd.DataFrame(lignes, columns=["CAI", "RD_DAMAGE_GROUP_C", "YEAR_NUM", "AGE_MONTH", "N_RETURNS"])
    return r.assign(GEOGRAPHIC_AREA_C="EU", LIFE_TYPE="N", CATEGORY_TB="C1", PRODUCT_LINE_TB="PL", SCULPTURE_C="S",
                    CLUSTER_RESULT="K", REFERENCE="cluster:K", ARD_DAMAGE_GROUP_C="3",
                    CREATION_DT=aujourd_hui - pd.Timedelta(days=5), N_RETURNS=lambda d: d["N_RETURNS"] * 1.0)


def _ventes_cluster(n_cai=40, annees=range(2019, 2027)):
    return pd.DataFrame([(f"C{i}", "EU", "PL", "C1", a * 100 + m, 10_000 / 12) for i in range(n_cai) for a in annees
                         for m in range(1, 13)],
                        columns=["CAI", "GEOGRAPHIC_AREA_C", "PRODUCT_LINE_TB", "CATEGORY_TB", "YEAR_MONTH", "QTY"])


def test_funnel_detecte_un_taux_anormal_compte_tenu_du_volume():
    from qualikpi.alerting.exposition import executer_funnel
    rng = np.random.default_rng(3)
    r = _retours_cluster(rng, derive=("C7", 5.0, None))
    a, _ = executer_funnel(_Params(), r, _ventes_cluster(), "2026-12-15", JOUR)
    assert set(a["CAI"]) == {"C7"} and set(a["RD_DAMAGE_GROUP_C"]) == {"G1"}
    assert (a["VALUE"] > 2).all() and a["INFO"].str.contains("ppM").all()
    a, _ = executer_funnel(_Params(), _retours_cluster(rng), _ventes_cluster(), "2026-12-15", JOUR)
    assert len(a) <= 1
    a, _ = executer_funnel(_Params(), r, None, "2026-12-15", JOUR)        # sans ventes : rien
    assert a.empty


def test_projection_detecte_une_cohorte_recente_qui_finira_haut():
    from qualikpi.alerting.exposition import executer_projection
    rng = np.random.default_rng(4)
    annees = list(range(2020, 2027))
    r = _retours_cluster(rng, derive=("C7", 3.0, [2025]), annees=annees)
    a, _ = executer_projection(_Params(), r, _ventes_cluster(), "2026-12-15", JOUR)
    assert "C7" in set(a["CAI"]) and (a.loc[a["CAI"] == "C7", "RD_DAMAGE_GROUP_C"] == "G1").all()
    c7 = a[a["CAI"] == "C7"].iloc[0]
    assert "cohorte 2025" in c7["INFO"] and c7["VALUE"] > 0          # ppM projeté à maturité
    ok, _ = executer_projection(_Params(), _retours_cluster(rng, annees=annees), _ventes_cluster(), "2026-12-15", JOUR)
    assert len(ok) <= 1


def test_cohorte_part_detecte_un_trimestre_de_fabrication():
    """COHORTE_PART (part du RD par zone, sans production) : l'ancienne COHORTE, sur demande."""
    from qualikpi.alerting.historique import executer_cohorte
    rng = np.random.default_rng(5)
    lignes = []
    for i in range(20):
        for t in range(12):                                  # 12 trimestres de fabrication
            an, trim = 2024 + (t // 4), t % 4 + 1
            fab = an * 100 + 3 * trim
            p1 = 0.45 if (i == 3 and an == 2026 and trim == 2) else 0.15
            anciennete = max(0, (2026 - an) * 12 + 12 - 3 * trim)
            for age in range(max(0, anciennete - 12), anciennete + 1, 3):   # retours étalés sur 12 mois d'âge
                n = 20
                x1 = rng.binomial(n, p1)
                for rd, x in (("G1", x1), ("G2", n - x1)):
                    lignes.append((f"C{i}", rd, fab, 0, age, float(x)))
    h = pd.DataFrame(lignes, columns=["CAI", "RD_DAMAGE_GROUP_C", "FAB_YEAR_MONTH", "MOIS", "AGE_MONTH",
                                      "N_RETURNS"])
    h = h.assign(GEOGRAPHIC_AREA_C="EU", LIFE_TYPE="N", CATEGORY_TB="C1", PRODUCT_LINE_TB="PL", SCULPTURE_C="S",
                 CLUSTER_RESULT="K", REFERENCE="cluster:K", ARD_DAMAGE_GROUP_C="3")
    a, _ = executer_cohorte(_Params(), h, JOUR, fin="2026-12-15")
    assert a.empty                                           # sur demande : ne tourne pas sans ligne qui la cite
    a, _ = executer_cohorte(_Params(), h, JOUR, fin="2026-12-15", perimetres=pd.DataFrame({"RULES": ["COHORTE_PART"]}))
    assert list(a["CAI"]) == ["C3"] and a["INFO"].iloc[0].startswith("fabrication 2026 T2")
    assert set(a["RULE"]) == {"COHORTE_PART"}


def test_v2_sept_algorithmes_avec_ventes(base):
    source = SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                           parametres_v2=base["parametres_v2"], ventes=base["ventes"])
    _, tableau, regles = calculer_alertes(source, date_alerte=JOUR, version="v2")
    assert {"DELTA_N", "CSBO", "FUNNEL"} <= set(regles["RULE"])
    assert "100001" in set(regles.loc[regles["RULE"] == "FUNNEL", "CAI"])     # dérive G1 rapportée aux ventes
    assert {"FUNNEL", "PROJECTION", "COHORTE"} <= set(tableau.columns)
    assert (regles["VALUE"].dropna().abs() < 1e12).all()
    # coupés partout : FUNNEL et PROJECTION ne lisent même pas les ventes
    perim = pd.DataFrame({"SCOPE_ID": [1], "RULES": ["DELTA_N;CSBO"]})
    _, _, seuls = calculer_alertes(SourceMemoire(base["retours"], base["cais"], base["parametres"],
                                                 base["tableau_alertes"], parametres_v2=base["parametres_v2"],
                                                 perimetres_v2=perim), date_alerte=JOUR, version="v2")
    assert set(seuls["RULE"]) <= {"DELTA_N", "CSBO"}


def _cellule(**valeurs):
    return dict(GEOGRAPHIC_AREA_C="EU", LIFE_TYPE="N", CATEGORY_TB="C1", PRODUCT_LINE_TB="PL", SCULPTURE_C="S",
                CLUSTER_RESULT="K", REFERENCE="cluster:K", ARD_DAMAGE_GROUP_C="6", **valeurs)


def test_un_rd_tardif_ne_declenche_pas_cohorte():
    """Usure (U) d'autant plus fréquente que le pneu est vieux, aucune dérive de fabrication : à âge égal, les
    fabrications anciennes (vues plus vieilles) ne doivent pas lever d'alerte."""
    from qualikpi.alerting.historique import executer_cohorte
    rng = np.random.default_rng(7)
    lignes = []
    for i in range(20):
        for t in range(12):
            an, trim = 2024 + t // 4, t % 4 + 1
            anciennete = max(0, (2026 - an) * 12 + 12 - 3 * trim)
            for age in range(max(0, anciennete - 12), anciennete + 1, 3):
                p_usure = 0.05 + 0.35 * min(age, 36) / 36             # 5 % à 0 mois, 40 % à 3 ans
                x = rng.binomial(20, p_usure)
                lignes += [(f"C{i}", "U", an * 100 + 3 * trim, 0, age, float(x)),
                           (f"C{i}", "A", an * 100 + 3 * trim, 0, age, float(20 - x))]
    h = pd.DataFrame(lignes, columns=["CAI", "RD_DAMAGE_GROUP_C", "FAB_YEAR_MONTH", "MOIS", "AGE_MONTH",
                                      "N_RETURNS"]).assign(**_cellule())
    a, _ = executer_cohorte(_Params(), h, JOUR, fin="2026-12-15")
    assert len(a) <= 1                                   # (avant : une alerte par CAI sur les vieilles fabrications)


def test_un_rd_tardif_ne_declenche_pas_emergence_quand_le_parc_vieillit():
    """CAI dont le parc vieillit : les retours récents sont plus âgés, donc plus d'usure. À âge égal, pas
    d'émergence."""
    from qualikpi.alerting.historique import executer_emergence
    rng = np.random.default_rng(8)
    parts = {"0-1": 0.05, "1-3": 0.15, "3-5": 0.40}
    lignes = []
    for i in range(30):
        for mois in range(15):
            # plus le mois est récent (0), plus les retours viennent de pneus âgés
            melange = {"0-1": 0.15 + 0.02 * mois, "1-3": 0.4, "3-5": 0.45 - 0.02 * mois}
            for age, w in melange.items():
                n = int(round(60 * w))
                x = rng.binomial(n, parts[age])
                lignes += [(f"C{i}", "U", mois, age, float(x)), (f"C{i}", "A", mois, age, float(n - x))]
    h = pd.DataFrame(lignes, columns=["CAI", "RD_DAMAGE_GROUP_C", "MOIS", "AGE", "N_RETURNS"]).assign(**_cellule())
    a, _ = executer_emergence(_Params(), h, JOUR)
    assert len(a) <= 1



def test_v2_jamais_dans_oracle():
    """Une seule table d'alertes (BI1_F_ALERT_BOARD) : la v2 n'écrit ni ne lit de table v2 dans Oracle."""
    from qualikpi.alerting.ecriture import ecrire_alertes
    from qualikpi.alerting.run import source_depuis_configuration
    from qualikpi.alerting.sources import SourceOracle

    with pytest.raises(ValueError, match="BI1_F_ALERT_BOARD"):
        ecrire_alertes(None, "BI1_DM", pd.DataFrame({"a": [1]}), pd.DataFrame({"a": [1]}), version="v2")
    oracle = SourceOracle(connexion=None)
    for lecture in (lambda: oracle.parametres("v2"), lambda: oracle.tableau_alertes("v2"),
                    lambda: oracle.alertes_ecrites("01/12/2026", "v2")):
        with pytest.raises(ValueError, match="hors d'Oracle"):
            lecture()
    assert oracle.perimetres().empty
    conf = {"schema": "BI1_DM", "langue": "FRFR", "tables_v2": None, "clusters": None, "table_clusters": None}
    with pytest.raises(ValueError, match="tables-v2"):
        source_depuis_configuration(conf, None, version="v2")
