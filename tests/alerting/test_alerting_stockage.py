"""qualikpi.alerting.stockage : tables v2 en CSV (dossier local, Azure simulé), run v2 lu dans Oracle (simulé
par la source mémoire) avec ses tables dans le stockage."""
from __future__ import annotations

import pandas as pd
import pytest

from qualikpi.alerting import SourceMemoire
from qualikpi.alerting.run import calculer_alertes, run_alert
from qualikpi.alerting.sources import SourceOracle
from qualikpi.alerting.stockage import (NOMS, SourceTables, StockageAzure, StockageDossier, csv_octets,
                                        effacer_jour, initialiser_tables_v2, lire_clusters, lire_csv_octets,
                                        ouvrir_stockage)

JOUR = "15/12/2026"


def test_csv_compatible_excel(tmp_path):
    df = pd.DataFrame({"ALERT_DATE": pd.to_datetime(["2026-12-05"]), "CAI": ["001"], "VALUE": [1.5]})
    octets = csv_octets(df)
    assert octets.startswith("\ufeff".encode()) and b"05/12/2026;001;1.5" in octets
    relu = lire_csv_octets(octets)
    assert relu.loc[0, "CAI"] == "001" and relu.loc[0, "ALERT_DATE"] == "05/12/2026"   # texte : zéros gardés
    assert lire_csv_octets("CAI,CLUSTER_RESULT\n1,K\n".encode()).columns.tolist() == ["CAI", "CLUSTER_RESULT"]
    s = StockageDossier(tmp_path / "v2")
    assert s.lire("absent").empty and not s.existe("t")
    s.ecrire("t", df)
    assert s.existe("t") and len(s.lire("t")) == 1


def test_ouvrir_stockage():
    a = ouvrir_stockage("azure://moncompte/conteneur/qualite/alerting_v2")
    assert isinstance(a, StockageAzure) and (a.compte, a.conteneur, a.dossier) == ("moncompte", "conteneur",
                                                                                  "qualite/alerting_v2")
    assert isinstance(ouvrir_stockage("C:/temp/v2"), StockageDossier)
    with pytest.raises(ValueError):
        ouvrir_stockage("azure://seulement")


class FauxDataLake:
    """Imite le FileSystemClient d'azure-storage-file-datalake."""

    def __init__(self):
        self.fichiers = {}

    def get_file_client(self, chemin):
        fs = self

        class Fichier:
            def exists(self):
                return chemin in fs.fichiers

            def download_file(self):
                return type("D", (), {"readall": lambda _s: fs.fichiers[chemin]})()

            def upload_data(self, data, overwrite=False):
                fs.fichiers[chemin] = bytes(data)
        return Fichier()

    def get_paths(self, path):
        return [type("P", (), {"name": k, "is_directory": False})() for k in self.fichiers if k.startswith(path)]


def test_azure_simule():
    lac = FauxDataLake()
    s = StockageAzure("c", "conteneur", "qualite/v2", systeme_fichiers=lac)
    s.ecrire("alert_rule_v2", pd.DataFrame({"RULE": ["CUSUM"]}))
    assert "qualite/v2/alert_rule_v2.csv" in lac.fichiers and s.lire("alert_rule_v2")["RULE"].tolist() == ["CUSUM"]
    lac.fichiers["qualite/clusters/a.csv"] = b"CAI;CLUSTER_RESULT\n100001;K1\n"
    lac.fichiers["qualite/clusters/b.csv"] = b"CAI;CLUSTER_RESULT\n100002.0;K2\n100001;K9\n"
    c = lire_clusters(StockageAzure("c", "conteneur", "qualite/clusters", systeme_fichiers=lac))
    assert dict(zip(c["CAI"], c["CLUSTER_RESULT"])) == {"100001": "K1", "100002": "K2"}


@pytest.fixture()
def oracle_simule(base, monkeypatch):
    """Les lectures « Oracle » de SourceOracle servies par la source mémoire (retours, dates, paramètres v1)."""
    memoire = SourceMemoire(base["retours"], base["cais"], base["parametres"], base["tableau_alertes"],
                            ventes=base["ventes"])
    monkeypatch.setattr(SourceOracle, "ventes_alertes", lambda self, ym: memoire.ventes_alertes(ym))
    monkeypatch.setattr(SourceOracle, "retours_projection", lambda self, c, t: memoire.retours_projection(c, t))
    monkeypatch.setattr(SourceOracle, "retours_usine", lambda self, c, f, d: memoire.retours_usine(c, f, d))
    monkeypatch.setattr(SourceOracle, "production_alertes", lambda self, ym: memoire.production_alertes(ym))
    monkeypatch.setattr(SourceOracle, "retours_alertes", lambda self, c, t, v="v1": memoire.retours_alertes(c, t, v))
    monkeypatch.setattr(SourceOracle, "derniere_date_retour", lambda self, jusqu_au=None:
                        memoire.derniere_date_retour(jusqu_au))
    monkeypatch.setattr(SourceOracle, "derniere_date_chargement", lambda self, jusqu_au=None:
                        memoire.derniere_date_chargement(jusqu_au))
    monkeypatch.setattr(SourceOracle, "parametres", lambda self, v="v1": memoire.parametres(v))
    monkeypatch.setattr(SourceOracle, "alertes_ecrites", lambda self, j, v="v1": memoire.alertes_ecrites(j, v))
    return memoire


def test_run_v2_avec_tables_en_csv(base, oracle_simule, tmp_path):
    stockage = StockageDossier(tmp_path / "alerting_v2")
    assert initialiser_tables_v2(stockage, base["parametres"]) == [NOMS["parametres_v2"], NOMS["perimetres_v2"]]
    assert initialiser_tables_v2(stockage, base["parametres"]) == []              # déjà là : pas touché
    p = stockage.lire(NOMS["parametres_v2"])
    p.loc[0, "Z_THRESHOLD"] = "2,5"                                                # virgule saisie dans Excel
    stockage.ecrire(NOMS["parametres_v2"], p)

    pd.DataFrame({"CAI": [" 100001"], "CLUSTER_RESULT": ["K9"]}).to_csv(tmp_path / "clusters.csv", sep=";",
                                                                       index=False)
    source = SourceTables(connexion=None, stockage=stockage, clusters=str(tmp_path / "clusters.csv"))
    retours = source.retours_alertes({}, "N", "v2")
    assert set(retours.loc[retours["CAI"] == "100001", "CLUSTER_RESULT"]) == {"K9"}

    detail, synthese, _ = run_alert(source=source, connexion=None, date_alerte=JOUR, version="v2")
    regles = stockage.lire(NOMS["regles"])
    assert len(regles) > 0 and len(stockage.lire(NOMS["detail"])) == len(detail)
    assert len(stockage.lire(NOMS["synthese"])) == len(synthese)
    assert stockage.lire(NOMS["regles"])["ALERT_DATE"].eq(JOUR).all()

    # le run suivant du même mois relit alert_rule_v2 : rien n'est relevé
    _, _, encore = calculer_alertes(source, date_alerte="22/12/2026", version="v2")
    assert encore.empty
    # effacer le jour = annuler
    retirees = effacer_jour(stockage, JOUR)
    assert retirees[NOMS["regles"]] == len(regles) and stockage.lire(NOMS["regles"]).empty


def test_ligne_de_commande_tables_v2(base, oracle_simule, tmp_path, monkeypatch):
    from qualikpi.alerting import run as module_run
    monkeypatch.setattr("qualikpi.alerting.connexion.configuration", lambda: {
        "schema": "BI1_DM", "langue": "FRFR", "table_clusters": None, "tables_v2": None, "clusters": None})
    monkeypatch.setattr("qualikpi.alerting.connexion.ouvrir_connexion", lambda conf=None: None)
    dossier = str(tmp_path / "v2")
    assert module_run.main(["--version", "v2", "--tables-v2", dossier, "--initialiser-tables-v2"]) == 0
    assert module_run.main(["--version", "v2", "--tables-v2", dossier, "--date-alerte", JOUR]) == 0
    assert (tmp_path / "v2" / "alert_board_v2.csv").exists()
    assert module_run.main(["--version", "v2", "--tables-v2", dossier, "--effacer-jour", JOUR]) == 0
    assert StockageDossier(dossier).lire(NOMS["synthese"]).empty
