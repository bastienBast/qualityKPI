"""qualikpi.alerting.usine : COHORTE (taux par usine) et PROJECTION_USINE, rapportées à la production."""
from __future__ import annotations

import numpy as np
import pandas as pd

from qualikpi.alerting import SourceMemoire, calculer_alertes
from qualikpi.alerting.parametres import choisir_regles
from qualikpi.alerting.usine import executer_cohorte_usine, executer_projection_usine

FIN = "2026-12-15"
JOUR = "15/12/2026"


class _Params:
    def __init__(self, parametres=None):
        self._p = parametres if parametres is not None else pd.DataFrame()

    def parametres(self, version="v2"):
        return self._p


def _donnees(seed=3):
    """10 CAI × 2 usines, fabrications 2021 T1 à 2026 T4, 10 000 pneus par trimestre, RD G1 (1 ‰ par trimestre
    d'âge) et G2 (4 ‰). Anomalies : C3 / P1 fabriqué en 2026 T1 (G1 × 3, COHORTE) ; C5 / P2 fabriqué en 2025
    (G1 × 3, PROJECTION_USINE)."""
    rng = np.random.default_rng(seed)
    fin_i = 2026 * 4 + 3
    lignes, prod = [], []
    for i in range(10):
        for usine in ("P1", "P2"):
            for q in range(2021 * 4, fin_i + 1):
                annee, trim = q // 4, q % 4 + 1
                fab_q = annee * 10 + trim
                prod.append((f"C{i}", usine, fab_q, 10000.0))
                for age in range(0, fin_i - q + 1):
                    for rd, taux in (("G1", 0.001), ("G2", 0.004)):
                        if rd == "G1" and ((i == 3 and usine == "P1" and fab_q == 20261)
                                           or (i == 5 and usine == "P2" and annee == 2025)):
                            taux *= 3
                        n = rng.poisson(10000 * taux)
                        if n:
                            dernier = age == fin_i - q
                            lignes.append((f"C{i}", usine, rd, fab_q, age, float(n), float(n) if dernier else 0.0))
    r = pd.DataFrame(lignes, columns=["CAI", "PLANT_C", "RD_DAMAGE_GROUP_C", "FAB_Q", "AGE_Q", "N_RETURNS",
                                      "N_CHARGES"])
    r = r.assign(LIFE_TYPE="N", ARD_DAMAGE_GROUP_C="3", CATEGORY_TB="C1", PRODUCT_LINE_TB="PL", SCULPTURE_C="S",
                 CLUSTER_RESULT="K", REFERENCE="cluster:K")
    p = pd.DataFrame(prod, columns=["CAI", "PLANT_C", "FAB_Q", "QTY"]).assign(CATEGORY_TB="C1", PRODUCT_LINE_TB="PL")
    return r, p


def test_cohorte_en_taux_par_usine():
    r, p = _donnees()
    a, _ = executer_cohorte_usine(_Params(), r, p, FIN, JOUR)
    cles = set(zip(a["CAI"], a["PLANT_C"]))
    assert ("C3", "P1") in cles
    c3 = a[(a["CAI"] == "C3") & (a["PLANT_C"] == "P1")].iloc[0]
    assert c3["RD_DAMAGE_GROUP_C"] == "G1" and c3["GEOGRAPHIC_AREA_C"] == "*" and c3["RULE"] == "COHORTE"
    assert "fabrication 2026 T1" in c3["INFO"] and "ppM" in c3["INFO"]
    assert cles <= {("C3", "P1"), ("C5", "P2")}               # pas de fausse alerte sur les autres
    assert not (a["RD_DAMAGE_GROUP_C"] == "G2").any()


def test_cohorte_sans_production_ne_leve_rien():
    r, _ = _donnees()
    a, _ = executer_cohorte_usine(_Params(), r, None, FIN, JOUR)
    assert a.empty


def test_projection_usine():
    r, p = _donnees()
    a, _ = executer_projection_usine(_Params(), r, p, FIN, JOUR)
    cles = set(zip(a["CAI"], a["PLANT_C"]))
    assert ("C5", "P2") in cles and cles <= {("C5", "P2"), ("C3", "P1")}
    c5 = a[(a["CAI"] == "C5") & (a["PLANT_C"] == "P2")].iloc[0]
    assert c5["RULE"] == "PROJECTION_USINE" and "cluster toutes usines" in c5["INFO"] and c5["RATIO"] > 2


def test_filtres_usine_et_zone():
    """Une ligne filtrée sur une zone ne s'applique pas à une alerte par usine ; PLANT_C filtre les usines."""
    r, p = _donnees()
    coupe = pd.DataFrame({"PARAM_ID": [1], "RULE": ["COHORTE"], "PLANT_C": ["P1"], "ACTIVE": [0]})
    a, _ = executer_cohorte_usine(_Params(coupe), r, p, FIN, JOUR)
    assert "P1" not in set(a["PLANT_C"])
    zone = pd.DataFrame({"PARAM_ID": [1], "RULE": ["COHORTE"], "GEOGRAPHIC_AREA_C": ["EU"], "ACTIVE": [0]})
    a, _ = executer_cohorte_usine(_Params(zone), r, p, FIN, JOUR)
    assert ("C3", "P1") in set(zip(a["CAI"], a["PLANT_C"]))


def test_cohorte_part_sur_demande():
    cases = pd.DataFrame({"CAI": ["C1"], "GEOGRAPHIC_AREA_C": ["EU"]})
    assert not choisir_regles(cases, None, "COHORTE_PART")[0].any()
    assert not choisir_regles(cases, pd.DataFrame({"RULES": [""]}), "COHORTE_PART")[0].any()
    assert choisir_regles(cases, pd.DataFrame({"RULES": ["COHORTE_PART"]}), "COHORTE_PART")[0].all()
    assert choisir_regles(cases, None, "COHORTE")[0].all()


def test_run_v2_avec_production(base):
    """Bout en bout en mémoire : retours avec usine de fabrication + production -> lignes par usine dans la
    synthèse (zone « * », PLANT_C rempli), à côté des alertes par zone."""
    retours = base["retours"].copy()
    rng = np.random.default_rng(0)
    retours["MANUFACT_PLANT_C"] = rng.choice(["P1", "P2"], len(retours))
    fab = pd.to_numeric(retours["MANUFACT_YEAR_MONTH"], errors="coerce").dropna().astype(int)
    prod = (pd.DataFrame({"CAI": retours.loc[fab.index, "CAI"], "PLANT_C": retours.loc[fab.index, "MANUFACT_PLANT_C"],
                          "YEAR_MONTH": fab}).drop_duplicates().assign(QTY=1000.0))
    source = SourceMemoire(retours, base["cais"], base["parametres"], base["tableau_alertes"],
                           parametres_v2=base["parametres_v2"], ventes=base["ventes"], production=prod)
    lus = source.retours_usine({}, 200001, "2026-11-15")
    assert {"PLANT_C", "FAB_Q", "AGE_Q", "N_CHARGES"} <= set(lus.columns) and set(lus["LIFE_TYPE"]) == {"N"}
    _, tableau, regles = calculer_alertes(source, date_alerte=JOUR, version="v2")
    assert {"PLANT_C", "PROJECTION_USINE", "COHORTE", "COHORTE_PART"} <= set(tableau.columns)
    par_usine = regles[regles["RULE"].isin(["COHORTE", "PROJECTION_USINE"])]
    assert par_usine["PLANT_C"].notna().all() and (par_usine["GEOGRAPHIC_AREA_C"] == "*").all()
    assert regles.loc[~regles["RULE"].isin(["COHORTE", "PROJECTION_USINE"]), "PLANT_C"].isna().all()
    assert "COHORTE_PART" not in set(regles["RULE"])
