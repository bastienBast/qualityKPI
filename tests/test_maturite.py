"""Maturité en trimestres (dont 'auto') et projection de la TEV."""
import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI
from qualikpi.datasets import make_synthetic
from qualikpi.maturite import maturite_auto, resoudre_maturite


def _retours_weibull(forme=1.6, echelle_q=9.0, depuis="2015-01-01", n=400, ref="2025Q4", seed=0):
    rng = np.random.default_rng(seed)
    lignes = []
    debut = pd.Timestamp(depuis)
    for c in range(int((pd.Period(ref, "Q").start_time - debut).days // 91)):
        p = debut + pd.DateOffset(months=3 * c)
        for d in rng.weibull(forme, n) * echelle_q * 91:
            lignes.append((p, p + pd.Timedelta(days=float(d))))
    df = pd.DataFrame(lignes, columns=["prod_date", "return_date"])
    return df[df["return_date"] <= pd.Period(ref, "Q").end_time]


def test_maturite_auto_retrouve_la_vraie_valeur():
    vrai = 9 * (-np.log(0.1)) ** (1 / 1.6)                              # ≈ 15,2 trimestres
    info = maturite_auto(_retours_weibull(), pd.Period("2025Q4", "Q"))
    assert abs(info["quarters"] - vrai) <= 1.5
    # historique court : la troncature est corrigée (sans elle on trouverait ~7) et le texte le signale
    court = maturite_auto(_retours_weibull(depuis="2023-01-01"), pd.Period("2025Q4", "Q"))
    assert court["quarters"] >= 11 and "extrapolée" in court["texte"]


def test_resoudre_maturite():
    ret = _retours_weibull()
    assert resoudre_maturite(8, ret, pd.Period("2025Q4", "Q"))[0] == 8
    assert resoudre_maturite(None, ret, pd.Period("2025Q4", "Q"))[0] == 12
    n, info, _ = resoudre_maturite("auto", ret, pd.Period("2025Q4", "Q"))
    assert n == info["quarters"]
    with pytest.raises(ValueError):
        resoudre_maturite("douze", ret, pd.Period("2025Q4", "Q"))
    # pas assez d'historique : valeur par défaut + avertissement
    peu = ret[ret["prod_date"] >= "2025-07-01"]
    n, _, avert = resoudre_maturite("auto", peu, pd.Period("2025Q4", "Q"))
    assert n == 12 and avert


@pytest.fixture(scope="module")
def q():
    return QualityKPI(**make_synthetic(seed=0))


def test_tev_projection(q):
    sans = q.tev(exposure="production")
    res = q.tev(exposure="production", projection=True)
    assert "proj_ppm" not in sans.table.columns and res.value == sans.value
    t = res.table
    p = t[t["projected"]]
    assert len(p) and (p["proj_low"] <= p["proj_ppm"] + 1e-9).all() and (p["proj_ppm"] <= p["proj_high"] + 1e-9).all()
    horizon = res.meta["maturity_quarters"]
    for d in res.meta["projection"]:
        g = p[p["cohort_year"] == d["cohort_year"]]
        assert g["age"].max() == horizon
        depart = g.iloc[0]
        assert depart["proj_low"] == depart["proj_ppm"] == depart["proj_high"]      # part de l'observé
        assert d["projected_ppm"] >= d["observed_ppm"] and d["low_ppm"] <= d["projected_ppm"] <= d["high_ppm"]
    # les courbes observées ne changent pas
    obs = t[t["cum_ppm"].notna()][["cohort_year", "age", "cum_ppm"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(obs, sans.table[["cohort_year", "age", "cum_ppm"]].reset_index(drop=True))
    assert res.meta["projection_headline"].startswith(f"Projection à {horizon} trimestres")


def test_tev_projection_annee_sans_retour_pas_projetee_a_zero(q):
    res = q.tev(exposure="production", projection=True, maturity_quarters=8)
    jeune = min(res.meta["projection"], key=lambda d: d["observed_age"])
    assert jeune["method"] == "BF" and jeune["projected_ppm"] > 3 * max(jeune["observed_ppm"], 1)


def test_tev_projection_graphe(q):
    go = pytest.importorskip("plotly.graph_objects")
    res = q.tev(exposure="production", projection=True)
    fig = res.to_plotly_dict()
    go.Figure(fig)
    bandes = [t for t in fig["data"] if t.get("fill") == "toself"]
    assert len(bandes) == len(res.meta["projection"])
    assert any("maturité" in a["text"] for a in fig["layout"]["annotations"])
    res.plot()


def test_autres_kpi_en_trimestres(q):
    mp = q.maturity_projection(maturity_quarters=12)
    assert mp.meta["maturity_quarters"] == 12 and mp.meta["maturity_months"] == 36
    auto = q.maturity_projection(maturity_quarters="auto")
    assert auto.meta["maturity"]["quarters"] == auto.meta["maturity_quarters"]
    with pytest.raises(TypeError):
        q.maturity_projection(maturity=36)                       # ancien nom refusé (unité ambiguë)
    cc = q.cohort_curves(max_age=6)
    assert cc.table["age"].max() <= 6
    le = q.latent_exposure(weibull="auto", maturity_quarters="auto")
    assert le.meta["maturity_quarters"] >= 1


def test_iqle_projection_a_maturite(q):
    base = q.iqle(exposure="production", by="family")
    res = q.iqle(exposure="production", by="family", projection=True)
    assert res.value == base.value and res.params["projection"] == "maturity"
    t = res.table
    ok = t["ppm_proj"].notna()
    assert ok.any()
    assert (t.loc[ok, "ppm_proj_low"] <= t.loc[ok, "ppm_proj"] + 1e-9).all()
    assert (t.loc[ok, "ppm_proj"] <= t.loc[ok, "ppm_proj_high"] + 1e-9).all()
    # en régime établi, l'IQLE à maturité du total recoupe la TEV projetée (même ordre de grandeur)
    tev = q.tev(exposure="production", projection=True)
    tot = t[(t["family"] == "TOTAL") & (t["window"] == 0)]["ppm_proj"].iloc[0]
    finals = [d["projected_ppm"] for d in tev.meta["projection"]]
    assert 0.7 * min(finals) <= tot <= 1.3 * max(finals)
    assert "vaudrait" in res.meta["headline"]


def test_iqle_prevision_annee_suivante(q):
    res = q.iqle(exposure="production", by="family", projection="next_year")
    prev = res.table[res.table["window"] == -1]
    assert len(prev) == res.table["family"].nunique() and prev["forecast"].all()
    assert prev["label"].str.contains("prévision").all()
    assert (prev["ppm_proj_low"] <= prev["ppm_proj"]).all() and (prev["ppm_proj"] <= prev["ppm_proj_high"]).all()
    # tableau ATB : une colonne de prévision par bloc, masquable
    from qualikpi.presentation import iqle_pivot
    base = iqle_pivot(q.iqle(exposure="production", by="family")).shape
    assert iqle_pivot(res).shape == (base[0], base[1] + 3)
    assert iqle_pivot(res, projection=False).shape == base
    with pytest.raises(ValueError):
        q.iqle(exposure="production", projection="demain")


def test_iqle_projection_graphes(q):
    go = pytest.importorskip("plotly.graph_objects")
    for mode in ("maturity", "next_year"):
        res = q.iqle(exposure="production", by="family", projection=mode)
        go.Figure(res.to_plotly_dict())
        res.plot()


# --------------------------------------------------------------------------- scénarios
def test_volumes_futurs_formats():
    from qualikpi.maturite import volumes_futurs
    ref = pd.Period("2026Q4", "Q")
    passe = pd.Series({2026 * 4 + i: 100.0 for i in range(4)})
    assert set(volumes_futurs(None, ref, 4, passe).values()) == {100.0}
    assert volumes_futurs(800, ref, 4, passe)[2027 * 4] == 200
    v = volumes_futurs("+10%", ref, 8, passe)
    assert v[2027 * 4] == pytest.approx(110) and v[2028 * 4] == pytest.approx(121)
    v = volumes_futurs("2027: 1200; 2028Q2: 50", ref, 8, passe)
    assert v[2027 * 4] == 300 and v[2028 * 4] == 300 and v[2028 * 4 + 1] == 50
    assert volumes_futurs({"2027": 400}, ref, 4, passe)[2027 * 4 + 3] == 100


def test_amelioration_uniquement_sur_le_futur():
    from qualikpi.maturite import facteur_amelioration
    m, debut, avert = facteur_amelioration(20, "2025Q1", pd.Period("2026Q3", "Q"))
    assert m == pytest.approx(0.8) and debut == 2026 * 4 + 3 and avert     # ramené au trimestre suivant
    assert facteur_amelioration(None, None, pd.Period("2026Q3", "Q"))[0] == 1.0
    with pytest.raises(ValueError):
        facteur_amelioration(150, None, pd.Period("2026Q3", "Q"))


def test_iqle_prevision_plusieurs_annees_et_amelioration(q):
    base = q.iqle(exposure="production", projection="next_year", forecast_years=3)
    f = base.table[base.table["forecast"].astype(bool)]
    assert sorted(f["window"].unique()) == [-3, -2, -1]
    mieux = q.iqle(exposure="production", forecast_years=3, improvement_pct=20, improvement_from="2027Q1")
    assert mieux.params["projection"] == "next_year"                      # le scénario active la prévision
    b = base.table.set_index("window")["ppm_proj"]
    m = mieux.table.set_index("window")["ppm_proj"]
    assert m[-1] < b[-1] and m[-3] < b[-3]
    assert m[-3] == pytest.approx(0.8 * b[-3], rel=0.08)                    # quasi tout le volume est amélioré
    assert "20 % de retours en moins" in mieux.meta["headline"]
    # l'existant ne change pas : valeur à maturité identique
    a = q.iqle(exposure="production", projection=True)
    assert a.table["ppm_proj"].equals(q.iqle(exposure="production", projection=True, improvement_pct=20)
                                      .table["ppm_proj"])
    mieux.plot()


def test_iqle_prevision_par_groupe_volume_reparti(q):
    r = q.iqle(by="family", exposure="production", future_volume=2_000_000, forecast_years=2)
    f = r.table[r.table["forecast"].astype(bool)]
    tot = f[f["family"] == "TOTAL"].set_index("window")["sales"]
    corps = f[f["family"] != "TOTAL"].groupby("window")["sales"].sum()
    assert tot[-1] == pytest.approx(2_000_000) and corps[-1] == pytest.approx(2_000_000, rel=1e-6)


def test_tev_scenario_annees_futures(q):
    t = q.tev(exposure="production", improvement_pct=30, improvement_from="2027Q3", forecast_years=2)
    sc = t.table[t.table["scenario"]]
    assert sorted(sc["cohort_year"].unique()) == [2027, 2028] and sc["cum_ppm"].isna().all()
    fin = {d["cohort_year"]: d for d in t.meta["projection"]}
    hab = t.meta["projection_info"]["ppm_habituel"]
    assert fin[2028]["projected_ppm"] == pytest.approx(0.7 * hab, rel=1e-6)          # toute l'année améliorée
    assert 0.7 * hab < fin[2027]["projected_ppm"] < hab                            # à moitié
    assert fin[2028]["low_ppm"] <= fin[2028]["projected_ppm"] <= fin[2028]["high_ppm"]
    assert "(scénario)" in t.meta["projection_headline"]
    fig = t.to_plotly_dict()
    assert any("scénario" in str(tr.get("name", "")) for tr in fig["data"])


def test_maturity_share(q):
    n90 = q.iqle(exposure="production", projection=True).meta["projection"]["maturity_quarters"]
    n99 = q.iqle(exposure="production", projection=True, maturity_share=0.99).meta["projection"]["maturity_quarters"]
    assert n99 > n90
    with pytest.raises(ValueError):
        q.tev(exposure="production", projection=True, maturity_share=1.5)


def test_tirage_poisson_ne_plante_pas():
    import numpy as np
    from qualikpi.maturite import tirage_poisson
    r = tirage_poisson(np.random.default_rng(0), [0, 5, 1e12, np.inf, np.nan, -3])
    assert np.isfinite(r).all() and r[0] == 0 and r[-1] == 0 and r[2] > 1e11


def test_facteurs_bootstrap_stables():
    import numpy as np
    from qualikpi.maturite import _facteurs
    cum = {2020: np.array([1.0, 400, 500, 520]), 2021: np.array([50.0, 300, 380, 400])}
    sol = {2020: 3, 2021: 3}
    ref = _facteurs(cum, sol, [2020, 2021], 3)
    boot = _facteurs(cum, sol, [2020, 2020], 3, repli=ref)       # échantillon : 1 retour -> 400
    assert boot[0] == ref[0] and ref[0] < 20
