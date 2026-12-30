"""Jeu d'observations pour l'algorithme appris sur les actions : rien du futur, définitions de qualikpi."""
import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI
from qualikpi.apprentissage import (Colonnes, ajouter_etiquette, construire_observations, delais_de_saisie,
                                    observations_du_mois, paires_correlees, pouvoir_predictif, preparer,
                                    profil_variables)
from qualikpi.apprentissage.exemple import exemple
from qualikpi.apprentissage.observations import mois_de

M = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C"]
ATTRIBUTS = ["MANIFESTATION_C", "EXAM_TYPE_C", "CLAIM_TYPE", "SCULPTURE_C", "CATEGORY_TB", "COUNTRY_C"]


@pytest.fixture(scope="module")
def e():
    return exemple(seed=1)


@pytest.fixture(scope="module")
def obs(e):
    return construire_observations(e["retours"], e["ventes"], e["production"], attributs=ATTRIBUTS,
                                   debut="2022-01", fin="2026-06")


def _ym(i):
    return i // 12 * 100 + i % 12 + 1


def test_rien_du_futur(e):
    """Les observations d'un mois D sont les mêmes avec toutes les données ou avec ce qui était connu à D :
    retours saisis avant la fin de D, ventes et production jusqu'à D − 1."""
    D = mois_de("2024-09")
    fin = pd.Timestamp("2024-09-30 23:59:59")
    r, v, p = e["retours"], e["ventes"], e["production"]
    connu = r[(pd.to_datetime(r["CREATION_DT"]) <= fin) & (pd.to_datetime(r["RETURN_DT"]) <= fin)]
    tout = observations_du_mois(preparer(r, v, p, M, attributs=[]), D)
    passe = observations_du_mois(preparer(connu, v[v["YEAR_MONTH"] <= _ym(D - 1)], p[p["YEAR_MONTH"] <= _ym(D - 1)],
                                          M, attributs=[]), D)
    assert len(tout) > 50
    pd.testing.assert_frame_equal(tout.sort_values(M).reset_index(drop=True),
                                  passe.sort_values(M).reset_index(drop=True), check_dtype=False)


def test_retour_connu_a_sa_saisie(e):
    """Un retour saisi 4 mois après son retour ne compte qu'à partir du mois de saisie."""
    r = e["retours"].copy()
    ligne = r.iloc[[0]].copy()
    ligne[M] = ["999999", "EUR", "Z9"]
    ligne["RETURN_DT"] = pd.Timestamp("2024-01-10")
    ligne["CREATION_DT"] = pd.Timestamp("2024-05-03")
    r = pd.concat([r, ligne] * 3, ignore_index=True)              # 3 retours : au-dessus de min_retours
    d = preparer(r, e["ventes"], e["production"], M, attributs=[])
    cle = (r["CAI"] == "999999")
    for mois, attendu in (("2024-04", 0), ("2024-05", 3)):
        o = observations_du_mois(d, mois_de(mois))
        assert int(o.loc[o["CAI"] == "999999", "ret_12m"].sum()) == attendu
    d2 = preparer(r, e["ventes"], e["production"], M, attributs=[], cols=Colonnes(date_saisie=None))
    o = observations_du_mois(d2, mois_de("2024-02"))
    assert int(o.loc[o["CAI"] == "999999", "ret_12m"].sum()) == 3 and cle.sum() == 3


def test_iqle_comme_qualikpi(e):
    """À une fin de trimestre, sans délai de saisie ni de publication des ventes : l'IQLE par CAI est celui de
    qualikpi."""
    obs, _ = construire_observations(e["retours"], e["ventes"], maille=["CAI"], attributs=[], debut="2025-06",
                                     fin="2025-06", delai_ventes=0, min_retours=1, niveaux_relatifs=(),
                                     cols=Colonnes(date_saisie=None))
    roles = {"returns": {"return_date": "RETURN_DT", "prod_date": "MANUFACT_YEAR_MONTH", "quantity": "ITEM_NB",
                         "reference": "CAI"},
             "sales": {"period": "YEAR_MONTH", "reference": "CAI",
                       "quantity": ["SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT"]}}
    q = QualityKPI(returns=e["retours"], sales=e["ventes"], mapping=roles)
    ref = q.compute("iqle", by="CAI", ref_quarter="2025Q2", include_total=False).table
    ref = ref[ref["window"] == 0].set_index("CAI")["ppm"]
    x = obs.set_index("CAI")["iqle"]
    assert np.allclose(x, ref.reindex(x.index), rtol=1e-4)


def test_derive_visible(e, obs):
    """La dérive inventée (CAI × zone × RD) se voit dans les variables : IQLE, retours récents, part de la
    manifestation, position face à la sculpture."""
    o, _ = obs
    c = e["derive"]["maille"]
    x = o[(o["CAI"] == c[0]) & (o["GEOGRAPHIC_AREA_C"] == c[1]) & (o["RD_DAMAGE_GROUP_C"] == c[2])] \
        .set_index("date_observation")
    avant, apres = x.loc[:"2023-12"], x.loc["2024-12":"2025-06"]
    assert apres["iqle"].median() > 3 * avant["iqle"].median()
    assert apres["rel_iqle_SCULPTURE_C"].median() > 2 * avant["rel_iqle_SCULPTURE_C"].median()
    assert apres["part_MANIFESTATION_C=M4"].median() > 0.4 > avant["part_MANIFESTATION_C=M4"].median()
    # z : fort quand la dérive démarre (les 3 derniers mois au-dessus du rythme des 12 d'avant), puis il retombe
    assert x.loc["2024-06":"2024-12", "z_3m_vs_12m"].median() > 2 > avant["z_3m_vs_12m"].median()


def test_structure(obs):
    o, notes = obs
    assert o.columns[:5].tolist() == [*M, "date_observation", "mois"]
    assert not o.duplicated([*M, "mois"]).any() and (o["ret_12m"] >= 3).all()
    assert {"fix_SCULPTURE_C", "fix_CATEGORY_TB"} <= set(o.columns)            # une valeur par CAI : fixes
    assert any(c.startswith("part_COUNTRY_C=") for c in o.columns)             # varie dans la zone : mix
    parts = o[[c for c in o.columns if c.startswith("part_EXAM_TYPE_C=")]].sum(axis=1)
    assert (parts <= 1 + 1e-5).all()
    assert any("RD_DAMAGE_GROUP_C" in n and "Ventes" in n for n in notes)       # volume pris au CAI × zone


def test_etiquette(e, obs):
    o, _ = obs
    out, notes = ajouter_etiquette(o, e["actions"], horizon=6)
    c = e["derive"]["maille"]
    debut = mois_de(e["derive"]["action"][:7])
    x = out[(out["CAI"] == c[0]) & (out["GEOGRAPHIC_AREA_C"] == c[1]) & (out["RD_DAMAGE_GROUP_C"] == c[2])]
    positifs = x.loc[x["action"] == 1, "mois"]
    assert set(positifs) == set(range(debut - 6, debut)) & set(x["mois"])        # les 6 mois d'avant, pas le mois
    # action à la sculpture : toutes les observations de la sculpture, par l'attribut fixe
    s = e["actions"][e["actions"]["ORIGINE"] == "sculpture"].iloc[0]
    m_s = mois_de(str(s["START_DT"])[:7])
    dans = out[(out["fix_SCULPTURE_C"] == "S5") & (out["mois"] == m_s - 1)]
    hors = out[(out["fix_SCULPTURE_C"] != "S5") & (out["mois"] == m_s - 1)]
    assert len(dans) and (dans["action"] == 1).all()
    assert (hors["action_dans_mois"] == 1).mean() < 0.2              # hors sculpture : seulement d'autres actions
    # censure : les 6 derniers mois de la base d'actions ne sont pas étiquetables
    fin = mois_de(str(e["actions"]["START_DT"].max())[:7])
    assert out.loc[out["mois"] > fin - 6, "action"].isna().all()
    assert any("non étiquetables" in n for n in notes)
    # une action sans périmètre ne vaut pas pour tout le monde
    vide = pd.DataFrame([{"CAI": None, "START_DT": pd.Timestamp("2024-06-01")}])
    out2, notes2 = ajouter_etiquette(o, vide, horizon=6, fin_actions="2026-06")
    assert out2["action"].fillna(0).sum() == 0 and any("sans périmètre" in n for n in notes2)


def test_exploration(e, obs):
    o, _ = obs
    p = profil_variables(o, M)
    assert {"variable", "remplissage", "psi_stabilite", "avis"} <= set(p.columns)
    assert p.loc[p["variable"] == "ret_12m", "remplissage"].iloc[0] == 1
    paires = paires_correlees(o, M, seuil=0.9)
    assert ((paires["correlation"].abs() >= 0.9)).all()
    out, _ = ajouter_etiquette(o, e["actions"], horizon=6)
    out = out[out["action"].notna()].copy()
    out["parfaite"] = out["action"]                                              # la cible elle-même
    out["calendrier"] = out["mois"].astype(float)                                # ne suit que le temps
    pp = pouvoir_predictif(out, "action", M).set_index("variable")
    assert pp.loc["parfaite", "auc"] == pytest.approx(1.0)
    assert pp.loc["calendrier", "auc_meme_mois"] != pp.loc["calendrier", "auc_meme_mois"] or \
        abs(pp.loc["calendrier", "auc_meme_mois"] - 0.5) < 1e-9                  # aucune info à date égale


def test_delais_de_saisie(e):
    t = delais_de_saisie(e["retours"])
    assert {"annee_retour", "mediane", "p90", "part_plus_3_mois"} <= set(t.columns)
    assert t["part_plus_3_mois"].between(0.03, 0.2).all()                        # 10 % saisis 2 à 6 mois après


@pytest.fixture(scope="module")
def plusieurs_derives():
    e = exemple(seed=3, n_cai=60, derives_en_plus=25, action_sculpture=False)
    obs, _ = construire_observations(e["retours"], e["ventes"], e["production"], attributs=ATTRIBUTS,
                                     debut="2019-01")
    etiq, _ = ajouter_etiquette(obs, e["actions"], horizon=6)
    return e, etiq


def test_action_en_cours_ecartee(plusieurs_derives):
    """Après le début d'une action, le périmètre n'a pas d'étiquette pendant 12 mois (dérive déjà traitée)."""
    e, etiq = plusieurs_derives
    d = e["derives"][0]
    m_a = mois_de(d["action"])
    x = etiq[(etiq["CAI"] == d["maille"][0]) & (etiq["GEOGRAPHIC_AREA_C"] == d["maille"][1])
             & (etiq["RD_DAMAGE_GROUP_C"] == d["maille"][2])]
    assert x.loc[(x["mois"] >= m_a) & (x["mois"] < m_a + 12), "action"].isna().all()


def test_modele_et_rapport(plusieurs_derives):
    pytest.importorskip("sklearn")                       # pip install qualikpi[ml]
    from qualikpi.apprentissage import entrainer, rapport_html

    e, etiq = plusieurs_derives
    r = entrainer(etiq, "action", M, exclure=["vol_12m", "vol_36m", "fix_*"])
    assert not any(v.startswith("fix_") or v in ("vol_12m", "vol_36m") for v in r["variables"])
    assert r["mesures"]["auc"] > 0.6                        # les dérives inventées s'apprennent
    assert r["test"]["mois"].min() > etiq.loc[etiq["action"].notna(), "mois"].max() - 40
    assert r["shap"] is not None and r["shap"]["valeurs"].shape[1] == len(r["variables"])
    imp = r["importance"]
    assert set(imp["variable"]) == set(r["variables"])
    page = rapport_html(etiq, M, profil_variables(etiq, M), paires_correlees(etiq, M), modele=r,
                        predictif=pouvoir_predictif(etiq[etiq["action"].notna()], "action", M), notes=["essai"])
    for titre in ("Synthèse", "Qualité des variables", "Variables redondantes", "Modèle", "SHAP",
                  "Variable par variable"):
        assert titre in page
    assert page.count("plotly.js v") <= 2                    # bibliothèque incluse une seule fois


def test_cible_provisoire(obs):
    from qualikpi.apprentissage import cible_hausse_iqle

    o, _ = obs
    c, notes = cible_hausse_iqle(o, M, horizon=6, hausse=0.5, min_retours=5)
    assert c["hausse_iqle"].dropna().isin([0, 1]).all()
    assert c.loc[c["mois"] > o["mois"].max() - 6, "hausse_iqle"].isna().all()       # avenir inconnu
    assert c.loc[c["ret_12m"] < 5, "hausse_iqle"].isna().all()
    ligne = c[c["hausse_iqle"] == 1].iloc[0]
    futur = o[(o[M] == ligne[M]).all(axis=1) & (o["mois"] == ligne["mois"] + 6)]
    assert float(futur["iqle"].iloc[0]) >= 1.5 * float(ligne["iqle"])
