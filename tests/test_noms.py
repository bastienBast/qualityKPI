"""Noms de colonnes de l'utilisateur (Oracle) : mêmes résultats qu'avec les noms internes, affichés avec ses noms."""
import math

import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI
from qualikpi.datasets import make_synthetic
from qualikpi.schema import to_date

ROLES = {
    "returns": {"return_date": "RETURN_DT", "prod_date": "MANUFACT_YEAR_MONTH", "quantity": "ITEM_NB",
                "reference": "CAI", "family": "PCP", "market": "COUNTRY_C", "site": "MANUFACT_PLANT_C",
                "root_cause": "CTH_MAIN_TECH_LEVEL_C"},
    "sales": {"period": "YEAR_MONTH", "family": "PCP", "market": "COUNTRY_C",
              "quantity": ["SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT"]},
    "production": {"prod_date": "YEAR_MONTH", "reference": "CAI", "family": "PCP", "site": "PLANT_C",
                   "quantity": ["RUNNING_PROD_QT", "INDUS_TESTING_PROD_QT"]},
}


def _aaaamm(d):
    return d.dt.year * 100 + d.dt.month


@pytest.fixture(scope="module")
def deux_versions():
    t = make_synthetic(seed=0)
    r, s, p = t["returns"].copy(), t["sales"].copy(), t["production"].copy()
    # dates de fabrication au mois (comme MANUFACT_YEAR_MONTH), avec quelques mois invalides
    r["prod_date"] = r["prod_date"].dt.to_period("M").dt.to_timestamp()
    invalides = r.index[::50]
    r.loc[invalides, "prod_date"] = pd.NaT
    p["prod_date"] = p["prod_date"].dt.to_period("M").dt.to_timestamp()
    canon = QualityKPI(returns=r, sales=s, production=p)

    ro = r.rename(columns={"return_date": "RETURN_DT", "quantity": "ITEM_NB", "reference": "CAI", "family": "PCP",
                           "market": "COUNTRY_C", "site": "MANUFACT_PLANT_C",
                           "root_cause": "CTH_MAIN_TECH_LEVEL_C"}).drop(columns="prod_date")
    ro["MANUFACT_YEAR_MONTH"] = _aaaamm(r["prod_date"]).fillna(999912).astype(int)
    so = s.rename(columns={"family": "PCP", "market": "COUNTRY_C"}).drop(columns=["period", "quantity"])
    so["YEAR_MONTH"] = _aaaamm(s["period"])
    q = s["quantity"].astype(float)
    so["SALES_FIRST_USE_QT"], so["SALES_REPLACE_QT"], so["SALES_PROVISIONING_QT"] = q * .5, q * .3, q * .2
    po = p.rename(columns={"reference": "CAI", "family": "PCP", "site": "PLANT_C"}).drop(
        columns=["prod_date", "quantity"])
    po["YEAR_MONTH"] = _aaaamm(p["prod_date"])
    po["RUNNING_PROD_QT"], po["INDUS_TESTING_PROD_QT"] = p["quantity"] * .9, p["quantity"] * .1
    oracle = QualityKPI(returns=ro, sales=so, production=po, mapping=ROLES)
    return canon, oracle


def test_aaaamm_et_mois_invalides():
    d = to_date(pd.Series([202405, 999912, 202413, None, 201901]))
    assert d.iloc[0] == pd.Timestamp("2024-05-01") and d.iloc[4] == pd.Timestamp("2019-01-01")
    assert d.iloc[1:4].isna().all()
    assert to_date(pd.Series(["202405", "999912"])).iloc[0] == pd.Timestamp("2024-05-01")
    assert to_date(pd.Series(["2024-05-03"])).iloc[0] == pd.Timestamp("2024-05-03")


def test_somme_de_colonnes(deux_versions):
    canon, oracle = deux_versions
    assert oracle.tables["sales"]["quantity"].sum() == pytest.approx(canon.tables["sales"]["quantity"].sum())
    assert "SALES_REPLACE_QT" in oracle.tables["sales"].columns           # colonnes d'origine gardées


PARAMS = {  # (paramètres noms internes, mêmes paramètres noms Oracle)
    "law_l": ({"by": "family"}, {"by": "PCP"}),
    "mix_rate": ({"by": "family"}, {"by": "PCP"}),
    "tev_compare": ({"by": "family"}, {"by": "PCP"}),
    "ppm": ({"by": "family"}, {"by": "PCP"}),
    "iqle": ({"by": "family"}, {"by": "PCP"}),
    "funnel": ({"by": "reference"}, {"by": "CAI"}),
    "risk_priority": ({"by": "reference"}, {"by": "CAI"}),
    "criteria_screening": ({"by": "reference"}, {"by": "CAI"}),
}


def _egal(a, b):
    if a is None or b is None:
        return a is None and b is None
    return (math.isnan(a) and math.isnan(b)) or a == pytest.approx(b, rel=1e-9, abs=1e-9)


def test_memes_resultats_avec_les_noms_oracle(deux_versions):
    canon, oracle = deux_versions
    assert set(canon.available) == set(oracle.available)
    for nom in canon.available:
        pc, po = PARAMS.get(nom, ({}, {}))
        rc, ro = canon.compute(nom, **pc), oracle.compute(nom, **po)
        assert _egal(rc.value, ro.value), nom
        assert rc.table.shape == ro.table.shape, nom
        # aucun nom interne visible à la place d'un nom Oracle
        for interne, oracle_nom in (("reference", "CAI"), ("family", "PCP"), ("market", "COUNTRY_C")):
            if interne in rc.table.columns:
                assert oracle_nom in ro.table.columns and interne not in ro.table.columns, (nom, interne)


def test_parametres_graphe_et_textes_en_noms_oracle(deux_versions):
    _, oracle = deux_versions
    res = oracle.law_l(by="PCP", exposure="production", sales_threshold=0)
    assert res.params["by"] in ("PCP", ["PCP"]) and "PCP" in res.table.columns
    fig = res.to_plotly_dict(highlight=str(res.table["PCP"].iloc[0]))
    assert fig["data"][0]["name"].startswith("PCP")
    mix = oracle.mix_rate(by="CTH_MAIN_TECH_LEVEL_C")
    assert "CTH_MAIN_TECH_LEVEL_C" in mix.label and "root_cause" not in mix.meta["headline"]
    cmp_ = oracle.tev_compare(by="CAI", b_by="PCP", exposure="production")
    assert cmp_.params["b_by"] == "PCP" and " sans " in cmp_.meta["labels"][1]
    from qualikpi.presentation import tev_compare_recap
    rec = tev_compare_recap(cmp_, oracle.tables["returns"], freq="Q")
    assert len(rec) and rec.shape[1] == 4


def test_graphes_valides_avec_les_noms_oracle(deux_versions):
    go = pytest.importorskip("plotly.graph_objects")
    _, oracle = deux_versions
    for nom in oracle.available:
        res = oracle.compute(nom, **PARAMS.get(nom, ({}, {}))[1])
        go.Figure(res.to_plotly_dict())
        res.plot()


def test_bilan_avec_les_noms_oracle(deux_versions):
    from qualikpi import analyse_package
    canon, oracle = deux_versions
    rc = analyse_package(canon, perimeter={"family": "D"})
    ro = analyse_package(oracle, perimeter={"PCP": "D"})
    assert ro.counts == rc.counts
    assert ro.headline.startswith("PCP D") and "family" not in ro.summary()["text"].str.cat(sep=" ")


def test_messages_d_erreur_en_noms_oracle(deux_versions):
    canon, _ = deux_versions
    r = canon.tables["returns"]
    cai = r["reference"].iloc[0]
    seul = r[r["reference"] == cai].rename(columns={"reference": "CAI", "family": "PCP"})
    q = QualityKPI(returns=seul, mapping={"returns": {"reference": "CAI", "family": "PCP"}})
    with pytest.raises(ValueError) as e:
        q.criteria_screening(by="CAI", target=cai)          # un seul CAI chargé : aucun témoin
    assert "CAI" in str(e.value) and "reference" not in str(e.value)


def test_colonnes_utilisees_suivent_les_parametres(deux_versions):
    from qualikpi.traceur import colonnes_utilisees
    _, oracle = deux_versions
    res, u = colonnes_utilisees(oracle, "law_l", by="PCP")
    assert type(res).__name__ == "KPIResult"
    assert {"PCP", "RETURN_DT", "ITEM_NB"} <= set(u["returns"]) and "COUNTRY_C" not in u["returns"]
    assert {"SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT", "YEAR_MONTH"} <= set(u["sales"])
    assert u["production"] == []                                   # exposition = ventes : production non lue
    _, u2 = colonnes_utilisees(oracle, "mix_rate", by="CTH_MAIN_TECH_LEVEL_C")
    assert "CTH_MAIN_TECH_LEVEL_C" in u2["returns"] and "PCP" not in u2["returns"]
    _, u3 = colonnes_utilisees(oracle, "tev", exposure="production")
    assert "MANUFACT_YEAR_MONTH" in u3["returns"] and "YEAR_MONTH" in u3["production"] and u3["sales"] == []
    # même résultat qu'un calcul normal, et pandas remis en état
    assert res.value == oracle.law_l(by="PCP").value
    import pandas as pd
    assert pd.DataFrame.__getitem__.__module__.startswith("pandas")
    err, _ = colonnes_utilisees(oracle, "law_l")                  # by manquant : l'erreur est renvoyée
    assert isinstance(err, ValueError)


def test_mois_aaaamm_jamais_lus_en_1970():
    import pandas as pd
    from qualikpi.schema import to_date
    d = to_date(pd.Series([202312, 202401, 0, 999912, None], dtype="Int64"))
    assert d.iloc[0] == pd.Timestamp("2023-12-01") and d.iloc[2:].isna().all()
    assert (to_date(pd.Series([202312.0, 5.0])).dropna().dt.year == 2023).all()
