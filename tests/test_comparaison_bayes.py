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
    t = _commun(c, r.meta["maturity_quarters"] + 1)                # TEV : jusqu'à l'âge h inclus
    assert t["cohort"].tolist() == [str(d["cohort_year"]) for d in r.meta["projection"]]
    assert c["plot"] == {"view": "year"} and c["bayes"].params["exposure"] == r.params["exposure"]
    # même données, deux méthodes raisonnables : des écarts modérés sur ce jeu sans dérive
    assert t["gap_pct"].abs().max() < 30
    c["bayes"].to_plotly_dict(**c["plot"])


def test_chain_ladder(q):
    r = q.chain_ladder()
    c = comparer_bayes(r, q)
    t = _commun(c, r.params["horizon"])
    assert set(t["cohort"]) == set(r.table.loc[r.table["status"] != "mûre", "cohort"])
    recentes = t[t["status"] == "trop récente"]
    assert recentes["current_ppm"].isna().all()                  # la méthode actuelle ne projette pas…
    assert recentes["bayes_ppm"].notna().all()                   # … le bayésien, si
    assert t["gap_pct"].dropna().abs().median() < 10


def test_maturity_projection_par_groupe(q):
    r = q.maturity_projection(by="reference")
    c = comparer_bayes(r, q)
    t = _commun(c, 12)
    assert "reference" in t.columns and t["current_lower"].isna().all()
    assert not np.isinf(t["gap_pct"].dropna()).any()             # projection actuelle à 0 : pas d'écart infini
    assert any("pas d'intervalle" in n for n in c["notes"])


def test_refus(q):
    assert not comparable(q.tev()) and comparable(q.tev(projection=True))
    with pytest.raises(ValueError):
        comparer_bayes(q.tev(), q)
