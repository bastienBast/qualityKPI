"""qualikpi.alerting.explication et journal : comprendre un run v2."""
from __future__ import annotations

import pandas as pd
import pytest

from qualikpi.alerting import banc
from qualikpi.alerting.dataiku_dss import run_alert_dataiku
from qualikpi.alerting.explication import (bilan, expliquer, journal_complet, pourquoi, precision, quasi_alertes,
                                           rapport_html, recouvrements, sensibilite)
from qualikpi.alerting.journal import DEJA_LEVEE
from qualikpi.alerting.parametres import REGLES

CLES = ["CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]


@pytest.fixture(scope="module")
def scenario():
    return banc.generer_scenario(fin="2026-12-15", seed=0)


@pytest.fixture(scope="module")
def expl(scenario):
    tous = pd.DataFrame({"SCOPE_ID": [1], "RULES": [";".join(REGLES)]})      # COHORTE_PART comprise
    source = banc.source_du_scenario(scenario, perimetres_v2=tous)
    return expliquer(source, date_chargement=scenario.fin, date_alerte=scenario.date_alerte)


def _cle(d):
    d = d.reindex(columns=["RULE"] + CLES).astype("string").fillna("")
    return set(d.agg("|".join, axis=1))


def test_journal_et_alertes_coincident(expl):
    """Les alertes écrites sont exactement les cases « alerte » du journal, algorithme par algorithme."""
    assert expl.algorithmes() == list(REGLES)
    j = journal_complet(expl)
    assert _cle(j[j["ALERTE"]]) == _cle(expl.regles)
    assert j["RAISON"].notna().all() and (j.loc[j["ALERTE"], "RAISON"] == "alerte").all()
    b = bilan(expl).set_index("ALGORITHME")
    assert (b["ALERTES"] == expl.regles["RULE"].value_counts().reindex(b.index, fill_value=0)).all()


def test_pourquoi(expl, scenario):
    c = scenario.cas.set_index("CAS").loc["COHORTE"]
    p = pourquoi(expl, cai=c.CAI, rd=c.RD_DAMAGE_GROUP_C, zone=c.GEOGRAPHIC_AREA_C)
    alerte = p.groupby("RULE")["ALERTE"].any()
    assert alerte["COHORTE_PART"] and alerte["COHORTE"]
    assert set(p.loc[p["RULE"] == "COHORTE", "PLANT_C"]) == {scenario.cais.set_index("CAI").loc[c.CAI, "PLANT_C"]}
    temoin = scenario.temoins()[0]
    q = pourquoi(expl, cai=temoin, rd="G1").set_index("RULE")
    assert not q["ALERTE"].fillna(False).astype(bool).any() and q["RAISON"].notna().all()
    inconnu = pourquoi(expl, cai="000000", rd="G1")
    assert inconnu["RAISON"].str.startswith("case non évaluée").all()


def test_calibrage(expl):
    s = sensibilite(expl).set_index("ALGORITHME")
    assert (s["×0.7"] >= s["×1"]).all() and (s["×1"] >= s["×1.5"]).all()
    q = quasi_alertes(expl)
    assert not q["ALERTE"].any() and q["RAPPORT_AU_SEUIL"].between(0.8, 1).all()
    r = recouvrements(expl)
    assert (pd.Series(r.values.diagonal(), index=r.index) == expl.regles["RULE"].value_counts().reindex(r.index)).all()


def test_precision():
    h = pd.DataFrame({"ALERT_DATE": ["01/12/2026"] * 3, "RULE": ["DELTA_N", "CUSUM", "CUSUM"],
                      "CAI": ["1", "1", "2"], "GEOGRAPHIC_AREA_C": ["EU"] * 3, "RD_DAMAGE_GROUP_C": ["G1"] * 3,
                      "LIFE_TYPE": ["N"] * 3})
    s = pd.DataFrame({"ALERT_DATE": ["01/12/2026", "01/12/2026"], "CAI": ["1", "2"], "GEOGRAPHIC_AREA_C": ["EU", "EU"],
                      "RD_DAMAGE_GROUP_C": ["G1", "G1"], "LIFE_TYPE": ["N", "N"], "ALERT_STATUS": [3, 1],
                      "ALERT_RELEVANT": ["Y", "N"]})
    p = precision(h, s).set_index("ALGORITHME")
    assert p.loc["CUSUM", "ALERTES"] == 2 and p.loc["CUSUM", "PART_NIVEAU_3"] == 0.5
    assert p.loc["DELTA_N", "PART_PERTINENTES"] == 1.0
    assert precision(h, None).empty


def test_rapport_html(expl, scenario, tmp_path):
    temoin = scenario.temoins()[0]
    h = pd.concat([expl.regles.assign(ALERT_DATE="08/12/2026"), expl.regles])
    page = rapport_html(expl, tmp_path / "r.html", historique=h, cases=[{"cai": temoin, "rd": "G1"}], n_fiches=2)
    assert (tmp_path / "r.html").exists() and page.count("<h2 id=") == 6
    for texte in ("Pourquoi cette alerte", "Pourquoi pas d&#x27;alerte", "Alertes selon le seuil", "ppM par trimestre",
                  "Cumul des", f"Case demandée : cai={temoin}", "À venir"):
        assert texte in page, texte


def test_deja_levee_dans_le_journal(scenario):
    tous = pd.DataFrame({"SCOPE_ID": [1], "RULES": [";".join(REGLES)]})
    premier = expliquer(banc.source_du_scenario(scenario, perimetres_v2=tous), scenario.fin, scenario.date_alerte)
    source = banc.source_du_scenario(scenario, perimetres_v2=tous)
    source._tableau["v2"] = premier.regles                  # les mêmes alertes, déjà écrites ce mois-ci
    ensuite = expliquer(source, scenario.fin, scenario.date_alerte)
    j = journal_complet(ensuite)
    assert ensuite.regles.empty and (j["RAISON"] == DEJA_LEVEE).sum() == len(premier.regles)


def test_rapport_dans_dataiku(base):
    from qualikpi.alerting import SourceMemoire

    fichiers = {}
    memoire = SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                            parametres_v2=base["parametres_v2"])
    sorties = {"detail": "d", "regles": "r", "synthese": "s"}
    run_alert_dataiku("ORACLE", sorties, source=memoire, date_alerte="15/12/2026", ecrire=False,
                      ecrire_rapport=lambda nom, octets: fichiers.__setitem__(nom, octets))
    assert list(fichiers) == ["alerting_v2_20261215.html"]
    assert b"Pourquoi cette alerte" in fichiers["alerting_v2_20261215.html"]


def test_journal_enregistre_puis_relu(expl, tmp_path):
    """Écrit en CSV (comme un dataset), relu : mêmes alertes, mêmes raisons, mêmes graphiques possibles."""
    from qualikpi.alerting.explication import (depuis_tables, ecrire_journal, figure_case, lire_journal,
                                               runs_disponibles)
    from qualikpi.alerting.stockage import StockageDossier

    st = StockageDossier(tmp_path / "v2")
    ecrire_journal(st, expl)
    tables = lire_journal(st)
    assert runs_disponibles(tables) == [pd.Timestamp(2026, 12, 15)]
    relu = depuis_tables(tables)
    a, b = journal_complet(expl), journal_complet(relu)
    assert len(a) == len(b) and _cle(a[a["ALERTE"]]) == _cle(b[b["ALERTE"]])
    assert (a.groupby("RULE")["RAISON"].value_counts().sort_index()
            == b.groupby("RULE")["RAISON"].value_counts().sort_index()).all()
    assert (bilan(expl)["ALERTES"].to_numpy() == bilan(relu)["ALERTES"].to_numpy()).all()
    for r in ("DELTA_N", "CUSUM", "COHORTE", "FUNNEL", "PROJECTION"):
        ligne = b[(b["RULE"] == r) & b["ALERTE"]].iloc[0]
        assert figure_case(relu, ligne).layout.title.text not in ("Valeur face au seuil",), r
    ecrire_journal(st, expl)                                     # relancé le même jour : remplacé, pas doublé
    assert len(lire_journal(st)["journal"]) == len(a)
