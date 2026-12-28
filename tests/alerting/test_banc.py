"""Banc d'essai des algorithmes d'alerte : scénario fictif, cas injectés retrouvés, sauvegarde et rejeu."""
from __future__ import annotations

import pandas as pd
import pytest

from qualikpi.alerting import banc

FIN = "2026-12-15"


@pytest.fixture(scope="module")
def scenario():
    return banc.generer_scenario(fin=FIN, seed=0)


@pytest.fixture(scope="module")
def resultats(scenario):
    return banc.lancer(scenario)


def test_scenario_reproductible_et_codes_reels(scenario):
    autre = banc.generer_scenario(fin=FIN, seed=0)
    pd.testing.assert_frame_equal(scenario.retours, autre.retours)
    assert scenario.cais["CAI"].str.startswith("99").all() and len(scenario.cais) == 30
    assert set(scenario.retours["CAI"]) <= set(scenario.cais["CAI"])
    assert scenario.retours["CREATION_DT"].max() <= pd.Timestamp(FIN)
    assert len(scenario.cas) == len(banc.CAS)
    # chaque cas a son propre couple zone × RD
    assert not scenario.cas.duplicated(["GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C"]).any()
    with pytest.raises(ValueError, match="ARD"):
        banc.generer_scenario(banc.Codes(rds={"A": "1", "B": "1", "C": "1", "D": "1"}))


def test_chaque_algorithme_trouve_son_cas(scenario, resultats):
    assert list(resultats) == list(banc.ALGORITHMES)
    controle = banc.evaluer(scenario, resultats)
    r = banc.resume(controle).set_index("ALGORITHME")
    assert (r["TROUVES"] == r["CAS_ATTENDUS"]).all(), r
    v = controle.set_index(["ALGORITHME", "CAS"])
    assert v.loc[("CSBO+ v1", "CSBO"), "VALEUR"] == pytest.approx(30, abs=3)          # + quelques Q/L/Z habituels
    assert v.loc[("CSBO v2", "CSBO"), "VALEUR"] == v.loc[("CSBO+ v1", "CSBO"), "VALEUR"]
    assert v.loc[("FUNNEL v2", "FUNNEL"), "VALEUR"] == pytest.approx(v.loc[("FUNNEL v2", "FUNNEL"),
                                                                           "VALEUR_ATTENDUE"], rel=0.15)
    assert v.loc[("EMERGENCE v2", "NOUVEAU"), "VALEUR"] == 999
    # témoins : les algorithmes v2 restent presque muets
    tem = controle[(controle["CAS"] == "TÉMOINS") & controle["ALGORITHME"].str.endswith("v2")]
    assert tem["VALEUR"].sum() <= 6
    comp = banc.comparaison(controle)
    assert comp.loc["SAUT", "Delta N v2"] == "✅" and "TÉMOINS" in comp.index


def test_choix_des_algorithmes_et_inconnu(scenario):
    r = banc.lancer(scenario, ["CSBO+ v1", "CUSUM v2"])
    assert list(r) == ["CSBO+ v1", "CUSUM v2"]
    with pytest.raises(ValueError, match="inconnu"):
        banc.lancer(scenario, ["Delta N v9"])


def test_reglages_appliques(scenario):
    c = scenario.cas.set_index("CAS")
    sculpt = scenario.cais.set_index("CAI").loc[c.loc["DERIVE", "CAI"], "SCULPTURE_C"]
    p2 = pd.DataFrame({"PARAM_ID": [7], "RULE": ["CUSUM"], "SCULPTURE_C": [sculpt], "METHOD": ["STAT"],
                       "THRESHOLD": [3.0], "ACTIVE": [1]})
    scope = pd.DataFrame({"SCOPE_ID": [1], "CAI": [c.loc["SAUT", "CAI"]], "RULES": ["DELTA_N"]})
    t = banc.reglages_appliques(scenario, p2, scope, ["CUSUM v2", "Delta N v2"]).set_index(["ALGORITHME", "CAS"])
    assert t.loc[("CUSUM v2", "DERIVE"), "PARAM_ID"] == 7 and t.loc[("CUSUM v2", "DERIVE"), "THRESHOLD"] == 3
    assert not t.loc[("CUSUM v2", "SAUT"), "TOURNE"] and t.loc[("Delta N v2", "SAUT"), "TOURNE"]
    # la table de périmètres est appliquée au calcul : CUSUM ne tourne plus sur le CAI du saut
    r = banc.lancer(scenario, ["CUSUM v2"], parametres_v2=p2, perimetres_v2=scope)
    assert c.loc["SAUT", "CAI"] not in set(r["CUSUM v2"]["CAI"])


def test_enregistrer_et_rejouer(scenario, tmp_path):
    choisis = ["Delta N v2", "COHORTE v2", "CSBO+ v1"]
    res = banc.lancer(scenario, choisis)
    d = banc.enregistrer(scenario, res, tmp_path / "essai", commentaire="test")
    assert {"retours.csv", "alertes.csv", "controle.csv", "scenario.json"} <= {p.name for p in d.iterdir()}
    s = banc.charger(d)
    pd.testing.assert_frame_equal(s["scenario"].cas.drop(columns="attendus"), scenario.cas.drop(columns="attendus"),
                                  check_dtype=False)
    r = banc.rejouer(d)
    assert set(r["ecarts"]["ECART"]) == {"identique"}
    assert list(r["resultats"]) == choisis


def test_ecarts():
    a = pd.DataFrame({"ALGORITHME": ["X", "X"], "CAI": ["1", "2"], "GEOGRAPHIC_AREA_C": "EU",
                      "RD_DAMAGE_GROUP_C": "G1", "LIFE_TYPE": "N", "VALUE": [5.0, 6.0]})
    b = pd.DataFrame({"ALGORITHME": ["X", "X"], "CAI": ["2", "3"], "GEOGRAPHIC_AREA_C": "EU",
                      "RD_DAMAGE_GROUP_C": "G1", "LIFE_TYPE": "N", "VALUE": [7.0, 1.0]})
    e = banc.ecarts(a, b).set_index("CAI")["ECART"]
    assert e.to_dict() == {"1": "disparue", "2": "valeur changée", "3": "nouvelle"}


def test_proposer_codes():
    p2 = pd.DataFrame({"SCULPTURE_C": ["SA", "SA", "SB", None], "GEOGRAPHIC_AREA_C": ["E2A", "E2A", "EUR", None],
                       "RD_DAMAGE_GROUP_C": ["R7", "R7", None, None], "CLUSTER_RESULT": [None, None, None, "KX"]})
    ref = pd.DataFrame({"CAI": list("123456"), "SCULPTURE_C": ["SA", "SA", "SB", "SC", "SC", "SC"],
                        "PRODUCT_LINE_TB": "TC", "CATEGORY_TB": "C9", "CLUSTER_RESULT": ["KX"] * 3 + ["KY"] * 3})
    rd = pd.DataFrame({"RD_DAMAGE_GROUP_C": ["R1", "R2", "R7", "R9"], "ARD_DAMAGE_GROUP_C": ["1", "1", "1", "4"]})
    pays = pd.DataFrame({"COUNTRY_C": ["FR", "DE", "ID", "TH"], "GEOGRAPHIC_AREA_C": ["EUR", "EUR", "E2A", "E2A"]})
    c = banc.proposer_codes(p2, ref, rd, pays)
    assert list(c.sculptures)[:2] == ["SA", "SB"] and c.sculptures["SA"] == ("KX", "TC", "C9")
    assert list(c.zones) == ["E2A", "EUR"] and c.zones["E2A"] == ["ID", "TH"]
    assert list(c.rds)[0] == "R7" and list(c.rds.values())[2] == "4" and not c.verifier()
    assert banc.proposer_codes().sculptures == banc.Codes().sculptures       # sans table : codes par défaut
