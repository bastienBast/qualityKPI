"""Rejeu des projections dans le temps : on coupe les données à une date passée, on projette, on compare."""
import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI
from qualikpi.datasets import make_synthetic
from qualikpi.rejeu_projections import _tronquer, rejouer_projections
from test_tev_bayes import _jeu_niveaux


@pytest.fixture(scope="module")
def stable():
    """3 CAI d'une même sculpture, 5-6 ans de production, délai Weibull stable : un cas où le bayésien doit
    bien faire (mêmes hypothèses que son modèle)."""
    d = _jeu_niveaux().tables
    garder = ["A1", "A2", "A3"]
    return QualityKPI(returns=d["returns"][d["returns"]["reference"].isin(garder)],
                      production=d["production"][d["production"]["reference"].isin(garder)])


@pytest.fixture(scope="module")
def rejeu(stable):
    return rejouer_projections(stable, horizon=8, methodes=("chain_ladder", "bayes", "tev", "bayes (année)"))


def test_structure(rejeu):
    d, s = rejeu["detail"], rejeu["synthese"]
    assert len(rejeu["coupures"]) == 3 and rejeu["fin_donnees"] == "2026Q3"
    assert {"chain_ladder", "bayes", "tev", "bayes (année)"} <= set(d["methode"])
    assert {"erreur_abs_mediane_pct", "biais_median_pct", "couverture_pct", "largeur_mediane_pct",
            "projetees_pct"} <= set(s.columns)
    assert ((s["tranche_recul"] == "toutes") & (s["base"] == "toutes")).sum() == 4
    assert set(s["base"]) == {"toutes", "communes"}
    # une cohorte jugée est jeune à la coupure (recul < horizon) et mûre à la fin des données
    t = d[d["maille"] == "trimestre"]
    assert t["recul"].between(1, 8).all()
    assert (t.apply(lambda r: pd.Period(r["cohort"], freq="Q") + 8 <= pd.Period("2026Q3", freq="Q") + 1,
                    axis=1)).all()


def test_realite_juste(stable, rejeu):
    """La réalité d'une cohorte = ses retours des âges 0 à horizon − 1, sur toute la production."""
    r, p = stable.tables["returns"], stable.tables["production"]
    k = rejeu["detail"].query("methode == 'chain_ladder'")["cohort"].iloc[0]
    c = pd.Period(k, freq="Q")
    age = (pd.to_datetime(r["return_date"]).dt.to_period("Q") - pd.to_datetime(r["prod_date"]).dt.to_period("Q")) \
        .map(lambda x: x.n)
    sel = (pd.to_datetime(r["prod_date"]).dt.to_period("Q") == c) & (age <= 7)
    n_ret = r.loc[sel, "quantity"].sum() if "quantity" in r.columns else sel.sum()
    n_prod = p.loc[pd.to_datetime(p["prod_date"]).dt.to_period("Q") == c, "quantity"].sum()
    reel = rejeu["detail"].query("methode == 'chain_ladder' and cohort == @k")["reel_ppm"].iloc[0]
    assert reel == pytest.approx(n_ret / n_prod * 1e6, rel=1e-6)


def test_bayes_sur_un_processus_stable(rejeu):
    """Données conformes au modèle : le bayésien projette, se trompe peu et son intervalle couvre."""
    s = rejeu["synthese"].query("base == 'toutes'").set_index(["methode", "tranche_recul"])
    b = s.loc[("bayes", "toutes")]
    assert b["projetees_pct"] >= 80 and b["erreur_abs_mediane_pct"] < 15 and b["couverture_pct"] >= 60


def test_aucune_information_future(stable):
    """Ce qui arrive après la coupure ne change pas les projections faites à cette coupure."""
    r = stable.tables["returns"]
    tard = r[pd.to_datetime(r["return_date"]) > pd.Timestamp("2025-03-31")]
    gonfle = QualityKPI(returns=pd.concat([r, tard, tard]), production=stable.tables["production"])
    a = rejouer_projections(stable, coupures=["2025Q1"], horizon=8, methodes=("chain_ladder", "bayes"))["detail"]
    b = rejouer_projections(gonfle, coupures=["2025Q1"], horizon=8, methodes=("chain_ladder", "bayes"))["detail"]
    m = a.merge(b, on=["methode", "cohort"])
    assert np.allclose(m["prevu_ppm_x"], m["prevu_ppm_y"], equal_nan=True, rtol=1e-9)
    assert (m["reel_ppm_y"] > m["reel_ppm_x"]).any()             # seule la réalité change
    t = _tronquer(gonfle, pd.Period("2025Q1"))
    assert pd.to_datetime(t.tables["returns"]["return_date"]).max() <= pd.Timestamp("2025-03-31")


def test_par_groupe_et_niveaux(stable):
    rj = rejouer_projections(stable, horizon=8, by="reference", max_groupes=2, methodes=("chain_ladder", "bayes"))
    assert set(rj["detail"]["groupe"]) <= {"A1", "A2", "A3"} and rj["detail"]["groupe"].nunique() == 2
    # le bayésien apprend sur toutes les données (cascade), ne projette que le groupe
    rj2 = rejouer_projections(stable, horizon=8, by="reference", groupes=["A3"], methodes=("bayes",),
                              bayes_levels=["SCULPTURE_C"])
    assert rj2["detail"]["prevu_ppm"].notna().any()


def test_donnees_courtes_et_erreurs():
    q = QualityKPI(**make_synthetic(seed=0))
    rj = rejouer_projections(q, horizon=8)
    assert not rj["detail"].empty                                  # tourne, même sans recul pour le bayésien
    with pytest.raises(ValueError):
        rejouer_projections(q, coupures=["2026Q3"], horizon=8)       # pas avant la fin des données


def test_confronter_au_reel(stable):
    from qualikpi.rejeu_projections import ajouter_reel, confronter_au_reel
    r = stable.tev_bayes(by="reference", target="A1", ref_quarter="2025Q1", horizon=8)
    c = confronter_au_reel(r, stable)
    assert c["reference"] == "2025Q1" and c["fin"] == "2026Q3"
    t = c["table"]
    assert len(t) and (t["age_reel"] > t["age_reference"]).all() and (t["reference"] == "A1").all()
    assert c["resume"]["cohortes"] == len(t) and 0 <= c["resume"]["couverture_pct"] <= 100
    # réalité = partie observée du même calcul à la fin des données
    plein = stable.tev_bayes(by="reference", target="A1", ref_quarter="2026Q3", horizon=8)
    k = t.iloc[0]
    courbe = next(d for d in plein.meta["curves"] if d["cohort"] == k["cohort"] and d["_groupe"] == "A1")
    assert k["reel_ppm"] == pytest.approx(courbe["median"][int(k["age_reel"])])
    f = ajouter_reel(r.to_plotly_dict(group="A1"), c)
    assert any(str(d.get("name", "")).endswith(" réel") for d in f["data"])
    assert any(d.get("name") == "réel depuis 2025Q1" for d in f["data"])
    assert c["table_annee"]["dans_intervalle"].notna().all()
    # référence à la fin des données : rien à comparer
    assert confronter_au_reel(plein, stable) is None



def test_code_couleur_de_l_ecart(stable):
    from qualikpi.rejeu_projections import confronter_au_reel, niveau_ecart
    # 1re année : 20 / 30 % ; 2e : 25 / 35 % ; 3e : 30 / 40 %
    assert [niveau_ecart(e, 1) for e in (19, -20, 25, -30, 31)] == ["vert", "vert", "orange", "orange", "rouge"]
    assert [niveau_ecart(e, 2) for e in (24, 26, 35, 36)] == ["vert", "orange", "orange", "rouge"]
    assert [niveau_ecart(e, 3) for e in (30, 39, 41)] == ["vert", "orange", "rouge"]
    assert niveau_ecart(float("nan"), 1) is None
    c = confronter_au_reel(stable.tev_bayes(by="reference", target="A1", ref_quarter="2025Q1", horizon=8), stable)
    t = c["table"]
    assert set(t["niveau"]) <= {"vert", "orange", "rouge"} and t["annees_apres"].min() >= 1
    # 2025Q1 → réalité jusqu'en 2026Q3 : au plus 6 trimestres de plus, donc 1re ou 2e année
    assert t["annees_apres"].max() <= 2
    assert sum(c["resume"][f"n_{n}"] for n in ("vert", "orange", "rouge")) == len(t)



def test_groupes_sans_volume_ecartes(stable):
    """Un CAI qui a des retours mais aucune production n'est pas choisi (sinon rien ne se calcule)."""
    r = stable.tables["returns"]
    fantome = r[r["reference"] == "A1"].assign(reference="SANS_VOLUME")
    q = QualityKPI(returns=pd.concat([r, fantome, fantome]), production=stable.tables["production"])
    rj = rejouer_projections(q, horizon=8, by="reference", max_groupes=2, methodes=("chain_ladder",))
    assert "SANS_VOLUME" not in set(rj["detail"]["groupe"]) and not rj["detail"].empty
    assert any("sans volume" in n for n in rj["notes"])
    rj2 = rejouer_projections(q, horizon=8, by="reference", groupes=["SANS_VOLUME", "A2"], methodes=("chain_ladder",))
    assert set(rj2["detail"]["groupe"]) == {"A2"} and any("demandé(s) sans volume" in n for n in rj2["notes"])



def test_cohortes_communes(rejeu):
    """Base « communes » : les mêmes cohortes pour toutes les méthodes d'une maille, toutes projetées."""
    s = rejeu["synthese"]
    c = s[(s["base"] == "communes") & (s["tranche_recul"] == "toutes")]
    for maille, g in c.groupby("maille"):
        assert g["cohortes"].nunique() == 1 and (g["projetees_pct"] == 100).all()
    t = s[(s["base"] == "toutes") & (s["tranche_recul"] == "toutes")]
    assert (c.set_index(["maille", "methode"])["cohortes"]
            <= t.set_index(["maille", "methode"])["cohortes"]).all()



def test_intervalle_de_prediction_couvre_mieux(stable):
    """Données conformes au modèle : l'intervalle de prédiction (aléa des retours à venir compris) couvre la
    réalité nettement mieux que l'ancien, sur la seule espérance."""
    rj = rejouer_projections(stable, horizon=8, by="reference",
                             methodes=("bayes", "bayes (intervalle moyenne)"))
    s = rj["synthese"].query("base == 'communes' and tranche_recul == 'toutes'").set_index("methode")
    assert s.loc["bayes", "couverture_pct"] >= 75
    assert s.loc["bayes", "couverture_pct"] > s.loc["bayes (intervalle moyenne)", "couverture_pct"] + 10
    assert s.loc["bayes", "largeur_mediane_pct"] > s.loc["bayes (intervalle moyenne)", "largeur_mediane_pct"]


def test_bayes_levels_ne_charge_que_les_niveaux_du_groupe():
    """Avec bayes_levels, le bayésien ne voit que la sculpture (et les niveaux) du groupe : même résultat que
    sur toutes les données, beaucoup plus vite."""
    from qualikpi.rejeu_projections import _filtrer, _niveaux_du_groupe
    q = _jeu_niveaux()
    qn = _niveaux_du_groupe(q, _filtrer(q, "reference", "A1"), ["SCULPTURE_C"])
    assert set(qn.tables["returns"]["reference"]) == {"A1", "A2", "A3"}          # S1 seulement, pas B1
    a = rejouer_projections(q, horizon=8, by="reference", groupes=["A1"], methodes=("bayes",),
                            bayes_levels=["SCULPTURE_C"])["detail"]
    assert a["prevu_ppm"].notna().any()


def test_couverture_tolere_les_arrondis():
    """Une réalité égale à une borne arrondie au millième (cohorte déjà mûre) est dans l'intervalle."""
    from qualikpi.rejeu_projections import dans_intervalle
    reel = pd.Series([774.060377, 1479.099678, 900.0])
    bas = pd.Series([774.060, 1479.100, 800.0])
    haut = pd.Series([774.060, 1500.5, 850.0])
    assert dans_intervalle(reel, bas, haut).tolist() == [True, True, False]


def test_annees_bayes_avec_niveaux():
    """Avec bayes_levels, le bayésien par année voit les mêmes données que par trimestre (le groupe et sa
    sculpture). Avant la correction, il ne voyait que le groupe : à cette coupure, aucune année projetée."""
    from qualikpi.rejeu_projections import _filtrer, _niveaux_du_groupe, _prev_annees, _tronquer
    q = _jeu_niveaux()
    qg = _filtrer(q, "reference", "A3")
    qn = _niveaux_du_groupe(q, qg, ["SCULPTURE_C"])
    c = pd.Period("2025Q2", "Q")
    options = {"by": "reference", "target": "A3", "levels": ["SCULPTURE_C"]}
    seul = _prev_annees(_tronquer(qg, c), c, 8, "production", options)[1]
    avec = _prev_annees(_tronquer(qg, c), c, 8, "production", options, qc_bayes=_tronquer(qn, c))[1]
    assert seul["prevu"].notna().sum() == 0 and avec["prevu"].notna().sum() == len(avec) > 0
