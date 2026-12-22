"""qualikpi.alerting : règles Delta N / CSBO+, préparation, SQL généré, écriture, connexion.

La reprise de bibeye a été validée le 22/12/2026 sur la recette (mêmes alertes que bibeye master, requêtes
comprises) ; la copie de référence de bibeye et le script de comparaison sont dans l'historique Git.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest

from qualikpi.alerting import REGLES, SourceMemoire, calculer_alertes
from qualikpi.alerting.ecriture import COLONNES_DELTA_N, COLONNES_TABLEAU, lignes_a_ecrire
from qualikpi.alerting.preparation import preparer_retours
from qualikpi.alerting.sources import filtres_sql, texte_sql

def _source(base, tableau=True):
    return SourceMemoire(base["retours"], base["cais"], base["parametres"],
                         base["tableau_alertes"] if tableau else None)


def test_derives_injectees_detectees(base):
    detail, tableau = calculer_alertes(_source(base), date_alerte=time.strftime("%d/%m/%Y"))
    assert "100001" in set(tableau.loc[tableau["DELTA_N"] > 0, "CAI"])          # Delta N sur G1
    assert "100002" in set(tableau.loc[tableau["CS"] > 0, "CAI"])               # CSBO+ sur Q
    deja = tableau[(tableau["CAI"] == "100003") & (tableau["GEOGRAPHIC_AREA_C"] == "EU")
                   & (tableau["RD_DAMAGE_GROUP_C"] == "G2") & (tableau["LIFE_TYPE"] == "N")]
    assert deja.empty or (deja["DELTA_N"] == 0).all()        # déjà alerté ce mois-ci : pas relevé en Delta N
    assert (tableau["QLZ_PERCENTAGE"].between(0, 100)).all()
    assert set(tableau.columns) >= set(COLONNES_TABLEAU)


def test_alerte_du_mois_retiree_mais_pas_celle_d_il_y_a_deux_mois(base):
    sans = calculer_alertes(_source(base, tableau=False), date_alerte=time.strftime("%d/%m/%Y"))[1]
    avec = calculer_alertes(_source(base), date_alerte=time.strftime("%d/%m/%Y"))[1]
    cle = lambda t: set(map(tuple, t.loc[t["DELTA_N"] > 0, ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C",  # noqa: E731
                                                            "LIFE_TYPE"]].values))
    retirees = cle(sans) - cle(avec)
    assert retirees and all(c[0] == "100003" for c in retirees)
    assert retirees <= {("100003", "EU", "G2", "N"), ("100003", "NA", "G2", "N")}
    assert {c for c in cle(sans) if c[0] == "100001"} <= cle(avec)      # alerte d'il y a 2 mois : relevée


def test_preparation_comme_bibeye():
    brut = pd.DataFrame({"CREATION_DT": pd.Timestamp("2026-01-01"), "CAI": ["1", "2", "3", "4"],
                         "PRODUCT_LINE_TB": ["PL", "TC", "AG", "AV"], "GEOGRAPHIC_AREA_C": "EU",
                         "AGE_MONTH": [5.0, 6.0, -1.0, np.nan], "N_RETURNS": [1.0, 2.0, 3.0, 4.0]})
    n = preparer_retours(brut, "N")
    assert list(n["CAI"]) == ["1", "2"] and n["AGE_MONTH"].dtype.kind == "i" and "CREATION_DT" not in n
    r = preparer_retours(brut, "R")                    # rechapé : seulement PL et AV
    assert list(r["CAI"]) == ["1"]
    z = preparer_retours(brut.assign(AGE_MONTH=1.0), "N")
    assert z.set_index("CAI").loc["3", "GEOGRAPHIC_AREA_C"] == "#"        # AG : zone « # »


def test_sql_genere():
    filtres, binds = filtres_sql({"chargement_depuis": "2026-11-15 13:45", "manifestations": ["Q", "L"],
                                  "examen_exclu": "2", "reclamation_exclue": "DTC7", "rang_rechapage": ">="})
    assert "TRUNC(r.CREATION_DT, 'DD') >= :chargement_depuis" in filtres
    assert "(r.MANIFESTATION_C, 0) IN ((:man0, 0), (:man1, 0))" in filtres
    assert "r.RETREAD_RANK >= 0" in filtres and "OR r.CLAIM_TYPE IS NULL" in filtres
    assert binds["chargement_depuis"].hour == 0 and binds["man1"] == "L"
    sql = texte_sql("retours_alertes.sql", schema="BI1_DM", cai="RETREAD_CAI", fab="RETREAD_YEAR_MONTH",
                    age="RETREAD_AGE_MONTH", filtres=filtres)
    assert "BI1_DM.BI1_F_CLIENT_RETURN" in sql and "cai.CAI = r.RETREAD_CAI" in sql and "{" not in sql
    with pytest.raises(ValueError):
        filtres_sql({"rang_rechapage": "; DROP TABLE"})
    with pytest.raises(KeyError):
        filtres_sql({"inconnue": 1})


def test_lignes_ecrites_et_registre(base):
    detail, tableau = calculer_alertes(_source(base), date_alerte="15/12/2026")
    lignes = lignes_a_ecrire(tableau, COLONNES_TABLEAU)
    assert lignes and lignes[0][0].year == 2026 and lignes[0][0].month == 12 and lignes[0][0].day == 15
    assert all(not isinstance(v, (np.generic,)) for v in lignes[0])
    assert set(REGLES) == {"delta_n", "csbo", "cusum", "emergence"}


def test_import_qualikpi_ne_charge_pas_alerting():
    import subprocess
    import sys
    code = "import sys, qualikpi; print(any('alerting' in m for m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "False"


def test_connexion_depuis_oracle_py(tmp_path, monkeypatch):
    from qualikpi.alerting import connexion
    banc = tmp_path / "oracle.py"
    banc.write_text('USER = "U_TEST"\nDSN = "hote:1521/SERVICE"\nSCHEMA = "RECETTE"\n_password = None\n',
                    encoding="utf-8")
    for v in ("QUALIKPI_ORACLE_USER", "QUALIKPI_ORACLE_DSN", "QUALIKPI_ORACLE_PASSWORD", "QUALIKPI_ORACLE_SCHEMA",
              "QUALIKPI_ALERTING_CFG"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(connexion, "FICHIERS", [])
    monkeypatch.setenv("QUALIKPI_ORACLE_PY", str(banc))
    conf = connexion.configuration()
    assert (conf["user"], conf["dsn"], conf["schema"], conf["password"]) == ("U_TEST", "hote:1521/SERVICE",
                                                                            "RECETTE", None)
    monkeypatch.setenv("QUALIKPI_ORACLE_PY", str(tmp_path / "absent.py"))
    with pytest.raises(FileNotFoundError):
        connexion.configuration()


# --------------------------------------------------------------------------- rejeu
def test_rejeu_voit_la_base_telle_qu_elle_etait(base):
    """Rejouer au jour J = lancer le run sur les seuls retours chargés à J, avec les alertes d'avant J."""
    from qualikpi.alerting import SourceAuJour, rejouer
    from qualikpi.alerting.rejeu import lire_jour
    source = _source(base)
    jour = lire_jour(pd.Timestamp.today() - pd.Timedelta(days=12))
    r = base["retours"]
    tronquee = SourceMemoire(r[pd.to_datetime(r["CREATION_DT"]).dt.normalize() <= jour], base["cais"],
                             base["parametres"],
                             base["tableau_alertes"][base["tableau_alertes"]["ALERT_DATE"] < jour])
    attendu = calculer_alertes(tronquee, date_alerte=f"{jour:%d/%m/%Y}")
    obtenu = rejouer(source, f"{jour:%d/%m/%Y}")
    pd.testing.assert_frame_equal(obtenu[1].reset_index(drop=True), attendu[1].reset_index(drop=True))
    pd.testing.assert_frame_equal(obtenu[0].reset_index(drop=True), attendu[0].reset_index(drop=True))
    vue = SourceAuJour(source, jour)
    assert vue.derniere_date_chargement() <= jour + pd.Timedelta(days=1)
    assert (pd.to_datetime(vue.tableau_alertes()["ALERT_DATE"]) < jour).all()


def test_comparaison_avec_la_base(base, tmp_path):
    from qualikpi.alerting.rejeu import comparer, rejouer_et_comparer, resume
    detail, tableau = calculer_alertes(_source(base, tableau=False), date_alerte="15/12/2026")
    identique = comparer(detail, tableau, detail, tableau)
    assert (identique["tableau"]["ECART"] == "identique").all() and "IDENTIQUE" in resume(identique)

    base_modifiee = tableau.copy()
    base_modifiee.loc[base_modifiee.index[0], "DELTA_N"] += 1          # valeur différente
    base_modifiee = base_modifiee.drop(base_modifiee.index[1])          # alerte perdue en base
    ecarts = comparer(detail, base_modifiee, detail, tableau)
    compte = ecarts["tableau"]["ECART"].value_counts()
    assert compte["valeurs différentes"] == 1 and compte["seulement au rejeu"] == 1
    assert "DIFFÉRENCES" in resume(ecarts)

    # bout en bout : alertes « écrites » un jour = celles du tableau de la source à ce jour
    jour = pd.Timestamp.today().normalize()
    ecrites = tableau.assign(ALERT_DATE=jour, TEV_PERCENTAGE=None, TEV_ESP=None)
    source = SourceMemoire(base["retours"], base["cais"], base["parametres"], ecrites)
    res = rejouer_et_comparer(source, jour, sortie=tmp_path)
    assert (res[jour]["ecarts_tableau"]["ECART"] == "identique").all()
    assert any(f.name.startswith("ecarts_tableau") for f in tmp_path.iterdir())
    assert (tmp_path / "synthese.csv").exists()
