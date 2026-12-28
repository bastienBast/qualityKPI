"""Tests des KPI de taux de retour : iqle, law_l, tev, constant_exposure."""
import json

import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI, law_l_scores, parse_quarter, tev_limits
from qualikpi.datasets import make_synthetic
from qualikpi.kpis.rates import default_ref_quarter


# ------------------------------------------------------------------ jeux de données à la main
@pytest.fixture
def small():
    """Ventes mensuelles constantes de 1 000 par famille de 2020 à 2025, retours connus."""
    months = pd.date_range("2020-01-01", "2025-12-01", freq="MS")
    sales = pd.DataFrame([{"period": m, "family": f, "quantity": 1000} for m in months for f in ("A", "B")])
    returns = pd.DataFrame({
        "return_date": pd.to_datetime(["2025-03-15", "2025-11-02", "2025-12-20", "2024-06-01", "2025-07-01"]),
        "prod_date": pd.to_datetime(["2024-12-01", "2025-01-10", "2025-02-01", "2023-05-01", "2024-02-01"]),
        "family": ["A", "A", "B", "A", "B"],
        "quantity": [2, 1, 3, 4, 5],
    })
    return returns, sales


@pytest.fixture(scope="module")
def synth():
    return QualityKPI(**make_synthetic(seed=0))


# ------------------------------------------------------------------ trimestre de référence
@pytest.mark.parametrize("raw", ["2025Q4", "2025-Q4", " 2025q4 ", (2025, 4), pd.Period("2025Q4")])
def test_parse_quarter(raw):
    assert parse_quarter(raw) == pd.Period("2025Q4", freq="Q-DEC")


def test_parse_quarter_invalid():
    with pytest.raises(ValueError):
        parse_quarter("2025-12")


def test_default_ref_quarter_is_last_complete():
    assert default_ref_quarter(pd.Timestamp("2026-11-30")) == pd.Period("2026Q3")
    assert default_ref_quarter(pd.Timestamp("2026-12-31")) == pd.Period("2026Q4")


# ------------------------------------------------------------------ IQLE
def test_iqle_matches_manual(small):
    returns, sales = small
    res = QualityKPI(returns=returns, sales=sales).iqle(ref_quarter="2025Q4")
    t = res.table.set_index("window")
    # fenêtre 0 = 2025 : retours 2 + 1 + 3 + 5 = 11 ; ventes 12 000 × 2 familles chaque année
    assert t.loc[0, "returns"] == 11 and t.loc[0, "sales"] == 24_000
    assert res.value == pytest.approx(11 * 1e6 / 24_000)
    assert t.loc[1, "ppm"] == pytest.approx(4 * 1e6 / 24_000)       # 2024 : un retour de 4
    assert t.loc[0, "label"] == "2025-Q1 → 2025-Q4"
    assert t.loc[3, "sales_avg3"] == pytest.approx(24_000)            # moyenne 2022, 2021, 2020
    assert t.loc[3, "ppm"] == 0


def test_iqle_rolling_window_not_calendar(small):
    returns, sales = small
    t = QualityKPI(returns=returns, sales=sales).iqle(ref_quarter="2025Q2").table.set_index("window")
    # 12 mois finissant en juin 2025 : retour de mars 2025 (2) + retour du 1er juillet exclu
    assert t.loc[0, "returns"] == 2


def test_iqle_by_total_rank(small):
    returns, sales = small
    res = QualityKPI(returns=returns, sales=sales).iqle(by="family", ref_quarter="2025Q4")
    w0 = res.table[res.table["window"] == 0].set_index("family")
    assert w0.loc["TOTAL", "returns"] == w0.loc["A", "returns"] + w0.loc["B", "returns"]
    assert pd.isna(w0.loc["TOTAL", "rank"])
    assert w0.loc["B", "rank"] == 1 and w0.loc["A", "rank"] == 2          # B : 8 retours, A : 3
    assert w0.loc["A", "ppm"] == pytest.approx(3 * 1e6 / 12_000)


def test_iqle_inner_vs_outer(small):
    returns, sales = small
    sales_a = sales[sales["family"] == "A"]
    q = QualityKPI(returns=returns, sales=sales_a)
    outer = q.iqle(by="family", ref_quarter="2025Q4", how="outer").table
    inner = q.iqle(by="family", ref_quarter="2025Q4", how="inner").table
    assert set(outer["family"]) == {"TOTAL", "A", "B"}
    assert set(inner["family"]) == {"TOTAL", "A"}
    tot = inner[(inner["family"] == "TOTAL") & (inner["window"] == 0)].iloc[0]
    assert tot["returns"] == 3                         # TOTAL limité au périmètre affiché


def test_iqle_broadcasts_total_sales_when_group_missing(small):
    returns, sales = small
    returns = returns.assign(market=["EU", "EU", "NA", "EU", "NA"])
    res = QualityKPI(returns=returns, sales=sales).iqle(by="market", ref_quarter="2025Q4")
    assert res.warnings and "absentes du dénominateur" in res.warnings[0]
    w0 = res.table[res.table["window"] == 0].set_index("market")
    assert w0.loc["EU", "sales"] == w0.loc["NA", "sales"] == 24_000


def test_iqlp_uses_production(small):
    returns, _ = small
    prod = pd.DataFrame({"prod_date": pd.date_range("2022-01-01", "2025-12-01", freq="MS"), "quantity": 500})
    res = QualityKPI(returns=returns, production=prod).iqle(exposure="production", ref_quarter="2025Q4")
    assert res.meta["indicator"] == "IQLP"
    assert res.value == pytest.approx(11 * 1e6 / 6000)


def test_iqle_requires_denominator(small):
    returns, _ = small
    with pytest.raises(ValueError, match="sales"):
        QualityKPI(returns=returns).iqle()


# ------------------------------------------------------------------ loi L
def _law_table():
    return pd.DataFrame({"ref": list("ABCDE"), "sales": [10_000, 20_000, 5_000, 40_000, 500],
                         "returns": [5, 1, 10, 2, 3], "ppm": [500, 50, 2000, 50, 6000]})


def test_law_l_scores_matches_formula():
    t, p = law_l_scores(_law_table(), sales_threshold=1000, ddof=1)
    scope = t[t["in_scope"]]
    assert list(scope["ref"]) == list("ABCD")          # E sous le seuil
    mu_ret = (5 + 1 + 10 + 2) / 4
    mu_ppm = 1e6 * 18 / 75_000
    a, b = 1 / mu_ret, 1 / mu_ppm
    dist = 10 * (b * scope["ppm"] + a * scope["returns"] - 1) / np.sqrt(a ** 2 + b ** 2)
    assert p["mu_ret"] == pytest.approx(mu_ret) and p["mu_ppm"] == pytest.approx(mu_ppm)
    assert np.allclose(scope["distance"], dist)
    assert p["sigma_l"] == pytest.approx(dist.std(ddof=1))
    assert np.allclose(scope["fct_l"], dist / dist.std(ddof=1))
    assert t.loc[t["ref"] == "C", "rank"].iloc[0] == 1          # C : très au-dessus de la droite
    assert pd.isna(t.loc[t["ref"] == "E", "fct_l"].iloc[0])


def test_law_l_ddof_and_signed_rank():
    _, p1 = law_l_scores(_law_table(), ddof=1)
    _, p0 = law_l_scores(_law_table(), ddof=0)
    assert p0["sigma_l"] < p1["sigma_l"]
    t_abs, _ = law_l_scores(_law_table(), rank_by_abs=True)
    t_sig, _ = law_l_scores(_law_table(), rank_by_abs=False)
    sig = t_sig.dropna(subset=["fct_l"])
    abs_ = t_abs.dropna(subset=["fct_l"])
    assert list(sig.sort_values("rank")["ref"]) == list(sig.sort_values("fct_l", ascending=False)["ref"])
    assert list(abs_.sort_values("rank")["ref"]) == list(abs_.assign(a=abs_["fct_l"].abs())
                                                          .sort_values("a", ascending=False)["ref"])
    assert (sig["fct_l"] < 0).any()                    # des éléments sous la droite : les deux classements diffèrent
    assert list(sig.sort_values("rank")["ref"]) != list(abs_.sort_values("rank")["ref"])


def test_law_l_empty_and_zero():
    t, p = law_l_scores(_law_table(), sales_threshold=1e9)
    assert p["n_elements"] == 0 and t["fct_l"].isna().all()
    with pytest.raises(ValueError):
        law_l_scores(_law_table().assign(returns=0))


def test_law_l_kpi(synth):
    res = synth.law_l(by="family", ref_quarter="2026Q3")
    iq = synth.iqle(by="family", ref_quarter="2026Q3").table
    iq = iq[(iq["window"] == 0) & (iq["family"] != "TOTAL")].set_index("family")
    t = res.table.set_index("family")
    assert (t["returns"] == iq["returns"].round(0).astype("Int64").reindex(t.index)).all()
    assert res.meta["n_elements"] == 4 and res.value == pytest.approx(res.meta["mu_ppm"])
    assert list(res.table["rank"].dropna()) == sorted(res.table["rank"].dropna())
    with pytest.raises(ValueError):
        synth.law_l(by=None)


# ------------------------------------------------------------------ TEV
def test_tev_limits():
    ref = pd.Period("2026Q1")
    assert tev_limits(2024, ref, extra_age=0) == (4, 8)
    assert tev_limits(2024, ref, extra_age=1) == (5, 9)
    assert tev_limits(2026, ref, extra_age=0) == (0, 0)


def test_tev_small(small):
    returns, sales = small
    res = QualityKPI(returns=returns, sales=sales).tev(ref_quarter="2025Q4", extra_age=0)
    t = res.table
    assert set(t["cohort_year"]) == {2023, 2024, 2025}         # 2020-2022 : aucun retour
    c24 = t[t["cohort_year"] == 2024].set_index("age")
    # 2024-12 -> 2025-03 : âge 1 (2 retours) ; 2024-02 -> 2025-07 : âge 6 (5 retours)
    assert c24.loc[1, "returns"] == 2 and c24.loc[6, "returns"] == 5
    assert c24["cum_returns"].iloc[-1] == 7
    assert c24.loc[6, "cum_ppm"] == pytest.approx(7 * 1e6 / 24_000)
    assert c24.index.max() == tev_limits(2024, pd.Period("2025Q4"), 0)[1]
    assert c24.loc[3, "complete"] and not c24.loc[4, "complete"]


def test_tev_cutoff_and_extra_age(small):
    returns, sales = small
    q = QualityKPI(returns=returns, sales=sales)
    t0 = q.tev(ref_quarter="2025Q3", extra_age=0).table
    t1 = q.tev(ref_quarter="2025Q3", extra_age=1).table
    # retours de 2025Q4 (cohorte 2025, âge 3, 1 + 3 unités) : hors horizon à 2025Q3,
    # comptés avec un trimestre de plus
    assert 2025 not in set(t0["cohort_year"])
    assert t1.loc[(t1["cohort_year"] == 2025) & (t1["age"] == 3), "returns"].iloc[0] == 4
    assert len(t1) > len(t0)


def test_tev_curves_monotonic(synth):
    res = synth.tev()
    for _, g in res.table.groupby("cohort_year"):
        assert g["cum_ppm"].is_monotonic_increasing
        assert g["complete"].is_monotonic_decreasing
    assert res.meta["returns_until"] == "2026Q4"
    json.dumps(res.to_dict())


# ------------------------------------------------------------------ exposition constante
def test_constant_exposure_manual(small):
    returns, _ = small
    prod = pd.DataFrame({"prod_date": pd.date_range("2023-01-01", "2025-12-01", freq="MS"), "quantity": 1000})
    q = QualityKPI(returns=returns, production=prod)
    t = q.constant_exposure(exposure="production", ref_quarter="2025Q4", exposures=[1, 6]).table
    p = t.set_index(["period", "exposure_limit"])
    # cohorte 2024Q1 (production 3 000) : retour d'âge 6 (5 unités) compté seulement pour e = 6
    assert p.loc[(pd.Timestamp("2024-01-01"), 1), "returns"] == 0
    assert p.loc[(pd.Timestamp("2024-01-01"), 6), "ppm"] == pytest.approx(5 * 1e6 / 3000)
    # maturité : dernière cohorte = ref − e
    assert t.loc[t["exposure_limit"] == 6, "period"].max() == pd.Timestamp("2024-04-01")
    assert t.loc[t["exposure_limit"] == 1, "period"].max() == pd.Timestamp("2025-07-01")


def test_constant_exposure_increases_with_threshold(synth):
    t = synth.constant_exposure(exposure="production").table
    wide = t.pivot(index="period", columns="exposure_limit", values="ppm").dropna()
    assert (wide.diff(axis=1).iloc[:, 1:] >= -1e-9).all().all()


def test_constant_exposure_month_granularity(synth):
    q_ = synth.constant_exposure(granularity="quarter").table
    m_ = synth.constant_exposure(granularity="month").table
    assert len(m_) > len(q_)
    for e in (1, 3):
        assert m_.loc[m_["exposure_limit"] == e, "returns"].sum() == q_.loc[q_["exposure_limit"] == e, "returns"].sum()
    with pytest.raises(ValueError):
        synth.constant_exposure(granularity="week")


# ------------------------------------------------------------------ intégration
@pytest.mark.parametrize("name", ["iqle", "law_l", "tev", "constant_exposure"])
def test_registered_and_serializable(synth, name):
    assert name in synth.available
    res = synth.compute(name, **({"by": "reference"} if name == "law_l" else {}))
    json.dumps(res.to_dict())
    json.dumps(res.to_plotly_dict())
    assert res.plot_spec()["kind"] in ("bar", "line", "scatter", "tev", "law_l")


def test_column_mapping_atb_names():
    """Noms Oracle de l'appli ATB branchés via ColumnMapping."""
    d = make_synthetic(seed=2)
    ret = d["returns"].rename(columns={"return_date": "DATE_RETURN", "prod_date": "DATE_MANUF",
                                       "reference": "CAI", "quantity": "QT_RETURN"})
    sal = d["sales"].rename(columns={"period": "MONTH_SALES", "quantity": "QT_SALES"})
    m = {"returns": {"return_date": "DATE_RETURN", "prod_date": "DATE_MANUF", "reference": "CAI",
                     "quantity": "QT_RETURN"},
         "sales": {"period": "MONTH_SALES", "quantity": "QT_SALES"}}
    a = QualityKPI(returns=ret, sales=sal, mapping=m).tev(ref_quarter="2026Q2")
    b = QualityKPI(**d).tev(ref_quarter="2026Q2")
    pd.testing.assert_frame_equal(a.table, b.table)


# ------------------------------------------------------------------ TEV : détection de dérive
def _drift_data(defects, seed=42, volume=1.0):
    """Ventes 2022-2025 et retours fictifs ; ``defects`` : {année: facteur ou fonction(âge) -> facteur}."""
    rng = np.random.default_rng(seed)
    months = pd.date_range("2022-01-01", "2025-12-01", freq="MS")
    sales = pd.DataFrame({"period": months,
                          "quantity": (np.linspace(80_000, 120_000, len(months)) * volume
                                       * rng.normal(1, 0.05, len(months))).round().astype(int)})
    hazard = np.array([2, 8, 15, 22, 26, 24, 19, 14, 10, 7, 5, 3]) * 1e-6
    rows = []
    for m, qm in zip(sales["period"], sales["quantity"]):
        for age, h in enumerate(hazard):
            d = defects.get(m.year, 1.0)
            n = rng.poisson(qm * h * (d(age) if callable(d) else d))
            if n:
                prod = m + pd.to_timedelta(rng.integers(0, 28, n), unit="D")
                ret = prod + pd.DateOffset(months=3 * age) + pd.to_timedelta(rng.integers(0, 60, n), unit="D")
                rows.append(pd.DataFrame({"prod_date": prod, "return_date": ret, "quantity": 1}))
    returns = pd.concat(rows, ignore_index=True)
    return QualityKPI(returns=returns[returns["return_date"] <= "2026-03-31"], sales=sales)


def _flagged(res):
    return sorted(b["cohort_year"] for b in res.meta["drift"])


def test_tev_drift_off_by_default():
    res = _drift_data({2024: 1.8}).tev(ref_quarter="2025Q4")
    assert "drift" not in res.meta and "ratio" not in res.table.columns
    assert "highlights" not in res.plot_spec()


def test_tev_drift_one_year():
    res = _drift_data({2024: 1.8}).tev(ref_quarter="2025Q4", drift=True)
    assert _flagged(res) == [2024]
    b = res.meta["drift"][0]
    assert b["ratio"] > 2 and not b["partial"] and b["first_age"] <= 2
    point = res.table[(res.table["cohort_year"] == 2024) & (res.table["age"] == b["age"])].iloc[0]
    assert point["complete"] and point["drift"] and point["cum_ppm"] == pytest.approx(b["cum_ppm"])
    assert {"ref_ppm", "expected", "ratio", "p_value", "drift"} <= set(res.table.columns)
    # les autres années restent proches de leur référence
    others = res.table[res.table["cohort_year"].isin([2022, 2023]) & res.table["complete"]]
    assert others["ratio"].dropna().between(0.5, 1.6).all()       # vide si aucune référence à cet âge
    assert any("Dérive détectée" in w for w in res.warnings)


def test_tev_drift_two_years():
    res = _drift_data({2023: 1.7, 2024: 2.0}, seed=11).tev(ref_quarter="2025Q4", drift=True)
    assert _flagged(res) == [2023, 2024]


def test_tev_drift_late():
    res = _drift_data({2022: lambda a: 3.0 if a >= 5 else 1.0}, seed=12).tev(ref_quarter="2025Q4", drift=True)
    assert _flagged(res) == [2022]
    assert res.meta["drift"][0]["first_age"] >= 5


def test_tev_drift_current_year_is_partial():
    res = _drift_data({2025: 2.5}, seed=13).tev(ref_quarter="2025Q4", drift=True)
    assert _flagged(res) == [2025]
    b = res.meta["drift"][0]
    assert b["partial"] and "année en cours" in res.plot_spec()["highlights"][0]["text"]


def test_tev_drift_threshold_parameter():
    q = _drift_data({2024: 1.45}, seed=36)
    assert _flagged(q.tev(ref_quarter="2025Q4", drift=True)) == []
    assert _flagged(q.tev(ref_quarter="2025Q4", drift=True, drift_ratio=1.3)) == [2024]


@pytest.mark.parametrize("defects", [{}, {y: 2.0 for y in range(2022, 2026)}])
def test_tev_drift_none_when_curves_alike(defects):
    res = _drift_data(defects, seed=15).tev(ref_quarter="2025Q4", drift=True)
    assert res.meta["drift"] == []
    assert "highlights" not in res.plot_spec()
    fig = res.to_plotly_dict()
    assert "annotations" not in fig["layout"]                  # pas de bulle, rien d'autre
    assert all(tr.get("name") != "dérive" for tr in fig["data"])


def test_tev_drift_no_false_alarm_on_noise():
    false = sum(bool(_drift_data({}, seed=100 + s).tev(ref_quarter="2025Q4", drift=True).meta["drift"])
                for s in range(15))
    assert false <= 1


def test_tev_drift_figure_has_bubbles():
    res = _drift_data({2023: 1.7, 2024: 2.0}, seed=11).tev(ref_quarter="2025Q4", drift=True)
    fig = res.to_plotly_dict()
    notes = fig["layout"]["annotations"]
    assert len(notes) == 2 and all("dérive dès" in a["text"] for a in notes)
    line_colors = {tr["name"]: tr["line"]["color"] for tr in fig["data"] if tr.get("mode") == "lines+markers"}
    assert {a["bordercolor"] for a in notes} == {line_colors["2023"], line_colors["2024"]}
    json.dumps(res.to_dict())


def test_tev_drift_invalid_params():
    from qualikpi import tev_drift
    curve = _drift_data({}).tev(ref_quarter="2025Q4").table
    with pytest.raises(ValueError):
        tev_drift(curve, ratio_threshold=1.0)


def test_tev_drift_plotly_figure():
    pytest.importorskip("plotly")
    res = _drift_data({2024: 1.8}).tev(ref_quarter="2025Q4", drift=True)
    fig = res.plot()
    assert len(fig.layout.annotations) == 1 and "2024" in fig.layout.annotations[0].text
    line_2024 = next(tr for tr in fig.data if tr.name == "2024")
    assert fig.layout.annotations[0].bordercolor == line_2024.line.color
    quiet = _drift_data({}, seed=15).tev(ref_quarter="2025Q4", drift=True).plot()
    assert len(quiet.layout.annotations) == 0


def test_tev_drift_summary_and_comments():
    from qualikpi import drift_summary
    res = _drift_data({2023: 1.7, 2024: 2.0}, seed=11).tev(ref_quarter="2025Q4", drift=True)
    summary = drift_summary(res)
    assert list(summary["cohort_year"]) == [2023, 2024]
    assert all(c.startswith(str(y)) and "plus de retours" in c and "ppM attendus" in c
               for y, c in zip(summary["cohort_year"], summary["comment"]))
    assert res.meta["drift_headline"].startswith("Dérive détectée sur 2 années")
    assert res.meta["drift_headline"] in res.warnings
    b = res.meta["drift"][1]
    assert b["cum_ppm"] / b["ref_ppm"] == pytest.approx(b["ratio"], rel=1e-6)


def test_tev_drift_summary_partial_and_empty():
    from qualikpi import drift_summary
    cur = _drift_data({2025: 2.5}, seed=13).tev(ref_quarter="2025Q4", drift=True)
    c = drift_summary(cur)["comment"].iloc[0]
    assert "année en cours" in c and "au moins" in c and "incomplets" in c
    quiet = _drift_data({}, seed=15).tev(ref_quarter="2025Q4", drift=True)
    empty = drift_summary(quiet)
    assert empty.empty and "comment" in empty.columns
    assert quiet.meta["drift_headline"].startswith("Aucune dérive")
    assert quiet.warnings == []
    with pytest.raises(ValueError):
        drift_summary(_drift_data({}, seed=15).tev(ref_quarter="2025Q4"))



# ------------------------------------------------------------------ comparaison de deux TEV
def _pair(defects_a, defects_b, seeds=(11, 61), ref="2025Q4"):
    a = _drift_data(defects_a, seed=seeds[0], volume=0.25).tev(ref_quarter=ref)
    b = _drift_data(defects_b, seed=seeds[1]).tev(ref_quarter=ref)
    return a, b


def test_compare_tev_flags_only_a_above_reference():
    from qualikpi import compare_tev, gap_summary
    a, b = _pair({2024: 2.0}, {2022: 1.6})
    cmp = compare_tev(a, b, labels=("CAI 123456", "Famille"))
    # 2024 : A au-dessus de B ; 2022 : B au-dessus de A, non signalé car B est la référence
    assert [g["cohort_year"] for g in cmp.meta["gaps"]] == [2024]
    g = cmp.meta["gaps"][0]
    assert g["ratio"] > 1.5 and g["cum_ppm_a"] / g["cum_ppm_b"] == pytest.approx(g["ratio"])
    summary = gap_summary(cmp)
    assert list(summary["cohort_year"]) == [2024]
    assert summary["comment"].iloc[0].startswith("2024 : CAI 123456 a ") and "Famille (référence)" in \
        summary["comment"].iloc[0]
    assert cmp.meta["gap_headline"].startswith("CAI 123456 dépasse Famille (référence) sur 1 année")
    assert cmp.meta["gap_headline"] in cmp.warnings
    t = cmp.table
    assert {"ratio", "p_value", "gap", "signalled", "cum_ppm_a", "cum_ppm_b"} <= set(t.columns)
    assert set(t.loc[t["signalled"], "cohort_year"]) == {2024}
    assert cmp.value == pytest.approx(cmp.meta["global_ratio"])
    json.dumps(cmp.to_dict())


def test_compare_tev_reference_direction():
    from qualikpi import compare_tev
    a, b = _pair({2024: 2.0}, {2022: 1.6})
    swapped = compare_tev(b, a, labels=("Famille", "CAI 123456"))
    assert 2022 in [g["cohort_year"] for g in swapped.meta["gaps"]]
    assert 2024 not in [g["cohort_year"] for g in swapped.meta["gaps"]]


def test_compare_tev_no_gap():
    from qualikpi import compare_tev, gap_summary, tev_compare_figures
    a, b = _pair({}, {}, seeds=(21, 22))
    cmp = compare_tev(a, b, labels=("CAI", "Famille"))
    assert cmp.meta["gaps"] == [] and gap_summary(cmp).empty
    assert cmp.meta["gap_headline"].startswith("Aucun écart")
    assert cmp.warnings == []
    figs = tev_compare_figures(cmp)
    assert "annotations" not in figs["overlay"]["layout"]
    assert all("▲" not in a_["text"] for a_ in figs["side_by_side"]["layout"]["annotations"])
    assert figs["map"]["layout"]["shapes"] == []


def test_compare_tev_false_alarms():
    from qualikpi import compare_tev
    flagged = 0
    for s in range(8):
        a, b = _pair({}, {}, seeds=(300 + s, 400 + s))
        flagged += bool(compare_tev(a, b).meta["gaps"])
    assert flagged <= 1


def test_compare_tev_layouts_parameter():
    from qualikpi import compare_tev, tev_compare_figures
    a, b = _pair({2024: 2.0}, {})
    every = compare_tev(a, b)
    assert list(tev_compare_figures(every)) == ["side_by_side", "overlay", "map"]
    assert every.plot_spec()["kind"] == "tev_side_by_side"
    some = compare_tev(a, b, layouts=["overlay", "map"])
    assert list(tev_compare_figures(some)) == ["overlay", "map"]
    assert some.plot_spec()["kind"] == "tev_overlay"
    one = compare_tev(a, b, layouts="map")
    assert list(tev_compare_figures(one)) == ["map"]
    with pytest.raises(ValueError):
        compare_tev(a, b, layouts=["pie"])
    with pytest.raises(ValueError):
        compare_tev(a, b, layouts=[])


def test_compare_tev_invalid_inputs():
    from qualikpi import compare_tev
    a, b = _pair({}, {})
    other_ref = _drift_data({}, seed=61).tev(ref_quarter="2025Q3")
    with pytest.raises(ValueError, match="ref_quarter"):
        compare_tev(a, other_ref)
    with pytest.raises(TypeError):
        compare_tev(a, b.table)
    with pytest.raises(ValueError):
        compare_tev(a, b, labels=("X", "X"))
    with pytest.raises(ValueError):
        compare_tev(a, b, ratio_threshold=0.9)


def test_compare_tev_figures_structure():
    from qualikpi import compare_tev, tev_compare_figures
    a, b = _pair({2024: 2.0}, {2022: 1.6})
    cmp = compare_tev(a, b, labels=("CAI", "Famille"))
    figs = tev_compare_figures(cmp)
    side = figs["side_by_side"]
    assert side["layout"]["yaxis2"]["matches"] == "y" and "xaxis2" in side["layout"]
    assert {t.get("line", {}).get("dash") for t in side["data"] if t.get("line")} >= {"solid", "dash"}
    assert any(t.get("xaxis") == "x2" for t in side["data"])
    bubbles = [x for x in side["layout"]["annotations"] if "▲" in x["text"]]
    assert len(bubbles) == 1 and "2024" in bubbles[0]["text"]
    over = figs["overlay"]
    names = {t["name"] for t in over["data"]}
    assert {"CAI", "Famille (référence)"} <= names
    heat = figs["map"]
    assert heat["data"][0]["type"] == "heatmap"
    assert len(heat["layout"]["shapes"]) == int(cmp.table["signalled"].sum()) > 0
    for f in figs.values():
        json.dumps(f)


def test_tev_plot_solid_and_dashed():
    res = _drift_data({}, seed=15).tev(ref_quarter="2025Q4")
    fig = res.to_plotly_dict()
    by_year = {}
    for t in fig["data"]:
        by_year.setdefault(t["name"], set()).add(t["line"]["dash"])
    assert by_year["2022"] == {"solid", "dash"}
    assert by_year["2025"] == {"solid", "dash"}            # âge 0 complet, puis pointillé
    legend = [t["name"] for t in fig["data"] if t["showlegend"]]
    assert legend == sorted(set(legend))                     # une entrée de légende par année


def test_tev_compare_plotly_objects():
    go = pytest.importorskip("plotly.graph_objects")
    from qualikpi import compare_tev, tev_compare_figures
    a, b = _pair({2024: 2.0}, {2022: 1.6})
    cmp = compare_tev(a, b, labels=("CAI", "Famille"))
    figs = tev_compare_figures(cmp, plotly=True)
    assert all(isinstance(f, go.Figure) for f in figs.values())
    for kind in ("tev_side_by_side", "tev_overlay", "tev_map"):
        go.Figure(cmp.to_plotly_dict(kind=kind))            # valide chaque propriété avec plotly
    single = _drift_data({2024: 1.8}).tev(ref_quarter="2025Q4", drift=True).plot()
    assert {tr.line.dash for tr in single.data if tr.name == "2024"} >= {"solid", "dash"}


def test_headline_reaches_agents():
    from qualikpi import compare_tev
    a, b = _pair({}, {}, seeds=(21, 22))
    quiet = compare_tev(a, b, labels=("CAI", "Famille"))
    assert "Aucun écart" in quiet.to_markdown()
    drift = _drift_data({2024: 1.8}).tev(ref_quarter="2025Q4", drift=True)
    assert drift.to_markdown().count("Dérive détectée") >= 1
    assert "headline" not in _drift_data({}).tev(ref_quarter="2025Q4").meta


def test_compare_tev_global_ignores_years_without_volume():
    """Des retours d'années de fabrication sans volume (avant le début des ventes) ne faussent pas l'écart global."""
    from qualikpi import compare_tev
    a, b = _pair({}, {}, seeds=(21, 22))
    base = compare_tev(a, b).meta["global_ratio"]
    a2 = a.table.copy()
    extra = a2[a2["cohort_year"] == a2["cohort_year"].min()].assign(cohort_year=2019, exposure=np.nan,
                                                                    cum_ppm=np.nan, cum_returns=500.0)
    a.table = pd.concat([extra, a2], ignore_index=True)
    b2 = b.table.copy()
    b.table = pd.concat([b2[b2["cohort_year"] == b2["cohort_year"].min()].assign(cohort_year=2019, exposure=np.nan,
                                                                               cum_ppm=np.nan), b2])
    assert compare_tev(a, b).meta["global_ratio"] == pytest.approx(base)


# ------------------------------------------------------------------ graphe loi L (format ATB)
def test_law_l_graphe_log_log_et_surlignage(synth):
    res = synth.law_l(by="reference", ref_quarter="2025Q4", exposure="production", sales_threshold=0)
    fig = res.to_plotly_dict()
    points, moyenne, trois_sigma = fig["data"][:3]
    assert [t["name"] for t in fig["data"][3:]] == [points["name"]]   # légende : pas d'entrée jaune par défaut
    assert fig["layout"]["xaxis"]["type"] == "log" and fig["layout"]["yaxis"]["type"] == "log"
    assert fig["layout"]["xaxis"]["title"]["text"] == "IQLP (ppM)"
    assert moyenne["name"] == "Droite des moyennes" and trois_sigma["line"]["dash"] == "dash"
    # une bulle par élément du périmètre (retours et ppM > 0), numérotée par son rang
    t = res.table
    affiches = t[t["in_scope"] & (t["returns"] > 0) & (t["ppm"] > 0)]
    assert len(points["x"]) == len(affiches)
    assert sorted(int(v) for v in points["text"]) == sorted(int(r) for r in affiches["rank"])
    assert set(points["marker"]["color"]) == {"#1F4B99"}            # personne en jaune par défaut
    # surlignage au tracé, ou dès le calcul avec le paramètre highlight
    cible = str(affiches["reference"].iloc[0])
    for f in (res.to_plotly_dict(highlight=cible),
              synth.law_l(by="reference", ref_quarter="2025Q4", exposure="production", sales_threshold=0,
                          highlight=cible).to_plotly_dict()):
        couleurs = dict(zip(f["data"][0]["hovertext"], f["data"][0]["marker"]["color"]))
        assert couleurs[cible] == "#F5C400"
        assert sum(c == "#F5C400" for c in couleurs.values()) == 1
        assert f["data"][-1]["name"] == f"Analysé : {cible}"
    json.dumps(fig)


def test_law_l_graphe_non_calculable_ne_plante_pas(synth):
    res = synth.law_l(by="reference", ref_quarter="2025Q4", sales_threshold=1e12)   # personne au-dessus du seuil
    fig = res.to_plotly_dict()
    assert fig["data"] == [] and "non affichable" in fig["layout"]["annotations"][0]["text"]


def test_law_l_graphe_un_seul_element(synth):
    t = {k: v.copy() for k, v in synth.tables.items()}
    res0 = synth.law_l(by="reference", ref_quarter="2025Q4", exposure="production", sales_threshold=0)
    seul = res0.table.sort_values("sales")["reference"].iloc[-1]
    t["production"] = t["production"][t["production"]["reference"] == seul]
    from qualikpi import QualityKPI
    fig = QualityKPI(**t).law_l(by="reference", ref_quarter="2025Q4", exposure="production",
                                sales_threshold=0).to_plotly_dict()
    noms = [t["name"] for t in fig["data"]]
    assert len(fig["data"][0]["x"]) == 1 and "Droite des moyennes" in noms and "+3 sigma" not in noms
    assert "Un seul élément" in fig["layout"]["annotations"][0]["text"]


def test_law_l_sans_retour_sur_la_fenetre_ne_plante_pas(synth):
    t = {k: v.copy() for k, v in synth.tables.items()}
    r = t["returns"]
    t["returns"] = r[r["return_date"] < "2024-01-01"]          # rien sur la dernière année glissante
    res = QualityKPI(**t).law_l(by="reference", ref_quarter="2025Q4", exposure="production")
    assert res.table["fct_l"].isna().all() and res.meta["mu_ret"] is None
    assert any("Aucun retour sur la dernière année glissante (2025-01 → 2025-12)" in w for w in res.warnings)
    assert "non calculable" in res.meta["headline"]
    assert res.to_plotly_dict()["data"] == []


def test_tev_titre_du_graphe(synth):
    res = synth.tev(ref_quarter="2025Q2")
    assert res.plot_spec()["title"] == "TEV - ref 2025Q2"
    assert res.to_plotly_dict()["layout"]["title"]["text"].startswith("TEV - ref 2025Q2")


def test_compare_tev_annees_d_un_seul_cote():
    """Un CAI plus jeune que sa référence : ses années absentes sont tracées côté référence, sans être comparées."""
    from dataclasses import replace

    from qualikpi import compare_tev
    a, b = _pair({}, {})
    jeune = replace(a, table=a.table[a.table["cohort_year"] >= 2024])
    cmp = compare_tev(jeune, b, labels=("CAI", "Famille"))
    assert set(cmp.table["cohort_year"]) == {2024, 2025}                       # comparaison : années communes
    assert cmp.meta["years_only_b"] == [2022, 2023] and not cmp.meta["years_only_a"]
    assert any("Famille seule : 2022, 2023" in w and "trait fin" in w for w in cmp.warnings)
    for kind in ("tev_side_by_side", "tev_overlay"):
        d = cmp.to_plotly_dict(kind=kind)
        seules = [t for t in d["data"] if "(non comparée)" in t.get("name", "")]
        assert {t["name"][:4] for t in seules} == {"2022", "2023"}
        assert all(t["line"]["width"] < 2 for t in seules)
        if kind == "tev_side_by_side":
            assert all(t["xaxis"] == "x2" for t in seules)                     # dans le graphe de la référence
    alignee = compare_tev(jeune, b, labels=("CAI", "Famille"), common_years=True)
    assert not [t for t in alignee.to_plotly_dict(kind="tev_side_by_side")["data"]
                if "(non comparée)" in t.get("name", "")]
    assert any("masquées" in w for w in alignee.warnings)
    assert alignee.value == pytest.approx(cmp.value)                            # même calcul
    from qualikpi import tev_compare_figures                                    # alignées au tracé, sans recalcul
    d = tev_compare_figures(cmp, common_years=True)["side_by_side"]
    assert not [t for t in d["data"] if "(non comparée)" in t.get("name", "")]
