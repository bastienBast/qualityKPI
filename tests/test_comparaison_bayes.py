"""comparer_bayes : projection actuelle face à la projection bayésienne, dans les mêmes conditions."""
import numpy as np
import pytest

from qualikpi import QualityKPI, comparer_bayes
from qualikpi.comparaison_bayes import comparable
from qualikpi.datasets import make_synthetic


@pytest.fixture(scope="module")
def q():
    return QualityKPI(**make_synthetic(seed=0))


def _commun(c, horizon):
    t = c["table"]
    assert not t.empty and c["horizon"] == horizon
    assert {"current_ppm", "bayes_ppm", "gap_pct", "disjoint"} <= set(t.columns)
    ok = t.dropna(subset=["bayes_ppm"])
    assert (ok["bayes_lower"] <= ok["bayes_ppm"]).all() and (ok["bayes_ppm"] <= ok["bayes_upper"]).all()
    assert c["bayes"].params["confidence"] == 0.9 and c["bayes"].params["method"] == "rapide"
    return t


def test_tev(q):
    r = q.tev(projection=True)
    c = comparer_bayes(r, q)
    t = _commun(c, r.meta["maturity_quarters"])                    # même convention d'âge
    assert t["cohort"].tolist() == [str(d["cohort_year"]) for d in r.meta["projection"]]
    assert c["plot"] == {"view": "year"} and c["bayes"].params["exposure"] == r.params["exposure"]
    # même données, deux méthodes raisonnables : des écarts modérés sur ce jeu sans dérive
    assert t["gap_pct"].abs().max() < 30
    c["bayes"].to_plotly_dict(**c["plot"])


def test_chain_ladder(q):
    r = q.chain_ladder()
    c = comparer_bayes(r, q)
    t = _commun(c, r.params["horizon"] - 1)                       # âges 0 à horizon − 1
    assert set(t["cohort"]) == set(r.table.loc[r.table["status"] != "mûre", "cohort"])
    recentes = t[t["status"] == "trop récente"]
    assert recentes["current_ppm"].isna().all()                  # la méthode actuelle ne projette pas…
    assert recentes["bayes_ppm"].notna().all()                   # … le bayésien, si
    assert t["gap_pct"].dropna().abs().median() < 10


def test_maturity_projection_par_groupe(q):
    r = q.maturity_projection(by="reference")
    c = comparer_bayes(r, q)
    t = _commun(c, 11)                                            # 12 trimestres de vie
    assert "reference" in t.columns and t["current_lower"].isna().all()
    assert not np.isinf(t["gap_pct"].dropna()).any()             # projection actuelle à 0 : pas d'écart infini
    assert any("pas d'intervalle" in n for n in c["notes"])


def test_refus(q):
    assert not comparable(q.tev()) and comparable(q.tev(projection=True))
    with pytest.raises(ValueError):
        comparer_bayes(q.tev(), q)


def test_courbes_superposables_a_la_tev(q):
    """Même convention d'âge : à l'âge 0, la courbe bayésienne d'une année mûre vaut celle de la TEV."""
    r = q.tev(projection=True)
    c = comparer_bayes(r, q)
    an = min(int(y) for y in r.table["cohort_year"].unique())
    tev0 = r.table[(r.table["cohort_year"] == an) & (r.table["age"] == 0)]["cum_ppm"].iloc[0]
    bay = next(d for d in c["bayes"].meta["year_curves"] if d["cohort"] == str(an))
    assert bay["median"][0] == pytest.approx(tev0, rel=0.02)


def test_memes_couleurs_par_annee(q):
    """Une année a la même couleur dans la TEV et dans la vue par année de la TEV bayésienne."""
    from qualikpi.viz import couleur_annee
    r = q.tev(projection=True)
    c = comparer_bayes(r, q)

    def couleurs(d):
        return {t["name"]: t["line"]["color"] for t in d["data"] if t.get("mode", "").startswith("lines")
                and str(t.get("name", "")).isdigit() and "line" in t and "color" in t["line"]}
    tev, bay = couleurs(r.to_plotly_dict()), couleurs(c["bayes"].to_plotly_dict(**c["plot"]))
    communes = (set(tev) & set(bay)) - {a for a in bay if bay[a] in ("#dc2626", "#cbd5e1")}   # rouge, gris (mûre)
    assert communes and all(tev[a] == bay[a] == couleur_annee(a) for a in communes)
    assert "#ef4444" not in tev.values()


@pytest.mark.parametrize("nom", ["chain_ladder", "tev", "maturity_projection"])
def test_meme_vue_bayesienne(q, nom):
    """Même KPI, même graphique : la projection actuelle remplacée par la bayésienne, l'observé inchangé."""
    r = q.chain_ladder() if nom == "chain_ladder" else q.tev(projection=True) if nom == "tev" else \
        q.maturity_projection()
    c = comparer_bayes(r, q)
    v = c["meme_vue"]
    assert v.name == r.name and v.meta["projection_method"] == "bayes" and "bayésienne" in v.label
    assert r.meta.get("projection_method") is None                      # l'original n'est pas modifié
    t = c["table"].dropna(subset=["bayes_ppm"])
    if nom == "chain_ladder":
        x = v.table.set_index("cohort").loc[t["cohort"]]
        assert np.allclose(x["projected_ppm"], t["bayes_ppm"]) and (x["status"] == "projetée").all()
        assert v.table["observed_ppm"].equals(r.table["observed_ppm"])
        ref = r.meta["reference_ppm"]
        assert (v.table["above_reference"] == ((v.table["lower_ppm"] > ref) & (v.table["status"] == "projetée"))).all()
    elif nom == "tev":
        assert [d["projected_ppm"] for d in v.meta["projection"] if d.get("method") == "bayes"] == \
            pytest.approx(t["bayes_ppm"].tolist())
        assert v.table["cum_ppm"].equals(r.table["cum_ppm"])
    else:
        assert np.allclose(v.table.set_index("cohort").loc[t["cohort"], "projected_ppm"], t["bayes_ppm"])
    v.to_plotly_dict()
