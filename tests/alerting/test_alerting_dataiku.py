"""qualikpi.alerting.dataiku_dss : lecture par une connexion Dataiku (SQL sans variables liées), entrées lues
dans des datasets, écriture en historique dans des datasets. L'API Dataiku est remplacée par des fonctions."""
from __future__ import annotations

import re

import pandas as pd
import pytest

from qualikpi.alerting import SourceMemoire
from qualikpi.alerting.dataiku_dss import (SourceDataiku, litteral_sql, parametres_v2_depuis_v1, rejouer_dataiku,
                                           remplacer_binds, run_alert_dataiku)
from qualikpi.alerting.stockage import historiser
from qualikpi.alerting.ecriture import COLONNES_REGLES_V2, COLONNES_TABLEAU_V2
from qualikpi.alerting.sources import filtres_sql, remplacements_clusters, texte_sql

JOUR = "15/12/2026"


class Datasets:
    """Faux stockage Dataiku : {nom: DataFrame}."""

    def __init__(self, **tables):
        self.tables = dict(tables)

    def lire(self, nom):
        return self.tables.get(nom, pd.DataFrame()).copy()        # jamais construit : vide

    def ecrire(self, nom, df):
        self.tables[nom] = df.copy()


def test_litteraux_et_binds():
    assert litteral_sql("A'B") == "'A''B'" and litteral_sql(None) == "NULL" and litteral_sql(3) == "3"
    assert litteral_sql(pd.Timestamp("2026-12-15 10:30")) == "DATE '2026-12-15'"
    sql = remplacer_binds("SELECT ':x' FROM t WHERE a = :x AND b <= :jusqu_au AND c = :x10", 
                          {"x": "FR", "x10": 5, "jusqu_au": None})
    assert sql == "SELECT ':x' FROM t WHERE a = 'FR' AND b <= NULL AND c = 5"
    with pytest.raises(KeyError):
        remplacer_binds("WHERE a = :absent", {})


def test_toutes_les_requetes_sans_variable_restante():
    filtres, binds = filtres_sql({"chargement_depuis": pd.Timestamp("2026-11-15"), "examen_exclu": "2",
                                  "reclamation_exclue": "DTC7", "rang_rechapage": ">", "cais": ["100001", "100002"],
                                  "pays": ["FR"], "grds": ["G1"]})
    sql = remplacer_binds(texte_sql("v2/retours_alertes_v2.sql", schema="BI1_DM", cai="CAI", fab="F", age="A",
                                    filtres=filtres, **remplacements_clusters(None, "BI1_DM")),
                          {"langue": "FRFR", **binds})
    hors_textes = re.sub(r"'(?:[^']|'')*'", "''", sql)
    assert not re.search(r"(?<![:\w]):\w", hors_textes) and "DATE '2026-11-15'" in sql and "'100002'" in sql
    for f in ("derniere_date_chargement.sql", "derniere_date_retour.sql"):
        assert ":" not in remplacer_binds(texte_sql(f, schema="S"), {"jusqu_au": None}).replace("'", "")


def test_source_dataiku_lit_les_datasets_et_oracle():
    requetes = []

    def executer(sql):
        requetes.append(sql)
        return pd.DataFrame({"param_id": [1], "rule": ["DELTA_N"]})
    d = Datasets(alert_param_v2=pd.DataFrame({"PARAM_ID": [7], "RULE": ["CUSUM"]}))
    s = SourceDataiku("ORACLE_BI1_PROD", schema="BI1_DM", datasets={"parametres_v2": "alert_param_v2",
                                                                   "perimetres_v2": "absent"},
                      executer=executer, lire_dataset=d.lire)
    assert s.parametres("v2")["PARAM_ID"].tolist() == [7] and not requetes          # dataset
    assert s.parametres("v1").columns.tolist() == ["PARAM_ID", "RULE"]               # Oracle, colonnes en majuscules
    assert "BI1_DM.BI1_R_ALERT_PARAM" in requetes[0]
    assert s.perimetres().empty                                                     # jamais construit : vide
    with pytest.raises(KeyError):
        SourceDataiku("X", datasets={"inconnu": "y"}, executer=executer)


def test_historique_remplace_le_meme_jour():
    d = Datasets()
    r1 = pd.DataFrame({"ALERT_DATE": ["08/12/2026", "08/12/2026"], "RULE": "CUSUM", "CAI": ["A", "B"]})
    r2 = pd.DataFrame({"ALERT_DATE": ["15/12/2026"], "RULE": "CUSUM", "CAI": ["C"]})
    for r in (r1, r2, r2):                                      # relancé deux fois le 15 : pas de doublon
        historiser(d, "alert_rule_v2", r, COLONNES_REGLES_V2)
    t = d.tables["alert_rule_v2"]
    assert list(t.columns[:len(COLONNES_REGLES_V2)]) == COLONNES_REGLES_V2 and sorted(t["CAI"]) == ["A", "B", "C"]
    historiser(d, "vide", pd.DataFrame(), COLONNES_TABLEAU_V2)
    assert list(d.tables["vide"].columns) == COLONNES_TABLEAU_V2 and d.tables["vide"].empty   # schéma stable


def test_run_dataiku_ecrit_et_relit_les_alertes_deja_levees(base):
    d = Datasets()
    memoire = SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                            parametres_v2=base["parametres_v2"])
    sorties = {"detail": "alert_delta_n_v2", "regles": "alert_rule_v2", "synthese": "alert_board_v2"}
    _, synthese, regles = run_alert_dataiku("ORACLE", sorties, source=memoire, date_alerte=JOUR,
                                            ecrire_dataset=d.ecrire)
    assert len(d.tables["alert_rule_v2"]) == len(regles) and len(d.tables["alert_board_v2"]) == len(synthese)
    assert pd.api.types.is_datetime64_any_dtype(d.tables["alert_rule_v2"]["ALERT_DATE"])

    class Relue(SourceMemoire):                 # la semaine suivante, même mois : alertes lues dans le dataset
        def tableau_alertes(self, version="v1"):
            return d.lire("alert_rule_v2") if version == "v2" else super().tableau_alertes(version)
    ensuite = Relue(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                    parametres_v2=base["parametres_v2"])
    _, _, regles2 = run_alert_dataiku("ORACLE", sorties, source=ensuite, date_alerte="22/12/2026", ecrire=False)
    assert regles2.empty


def test_clusters_depuis_un_dataset(base):
    memoire = SourceMemoire(base["retours"], base["cais"].drop(columns="CLUSTER_RESULT"), base["parametres"])
    d = Datasets(clusters=pd.DataFrame({"cai": [" 100001 "], "cluster_result": ["K9"]}))
    s = SourceDataiku("X", datasets={"clusters": "clusters"}, executer=lambda sql: None, lire_dataset=d.lire)
    s._lire = lambda *a, **k: None
    # retours lus « dans Oracle » : on prend ceux de la source mémoire
    import qualikpi.alerting.sources as sources
    r = sources.SourceOracle.retours_alertes
    try:
        sources.SourceOracle.retours_alertes = lambda self, c, t, v="v1": memoire.retours_alertes(c, t, v)
        out = s.retours_alertes({}, "N", "v2")
    finally:
        sources.SourceOracle.retours_alertes = r
    assert set(out.loc[out["CAI"] == "100001", "CLUSTER_RESULT"]) == {"K9"}
    assert out.loc[out["CAI"] != "100001", "CLUSTER_RESULT"].isna().all()


def test_parametres_v2_depuis_v1(base):
    p = parametres_v2_depuis_v1(base["parametres"])
    assert set(p["RULE"]) == {"DELTA_N", "CSBO"}
    assert (p.loc[p["RULE"] == "DELTA_N", "METHOD"] == "STAT").all() and (p.loc[p["RULE"] == "CSBO", "METHOD"] == "FIXE").all()
    assert len(p[p["RULE"] == "CSBO"]) == base["parametres"]["THRESHOLD_CSBO"].notna().sum()
    assert p["PARAM_ID"].is_unique


def test_rejeu_dataiku_ecrit_les_ecarts(base):
    from qualikpi.alerting import calculer_alertes
    jour = pd.Timestamp.today().normalize()
    memoire = SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                            parametres_v2=base["parametres_v2"])
    _, v1 = calculer_alertes(memoire, date_alerte=f"{jour:%d/%m/%Y}")
    source = SourceMemoire(base["retours"], base["cais"], base["parametres"], v1.assign(ALERT_DATE=jour),
                           parametres_v2=base["parametres_v2"])
    d = Datasets()
    rejouer_dataiku("ORACLE", [jour], sorties={"ecarts": "ecarts", "synthese_rejeu": "synth"}, source=source,
                    ecrire_dataset=d.ecrire)
    assert {"JOUR", "ECART", "RULES_TRIGGERED_REJEU"} <= set(d.tables["ecarts"].columns)
    assert len(d.tables["synth"]) == 1
