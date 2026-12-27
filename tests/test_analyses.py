"""Tests des analyses de diagnostic, du dive-in et du package d'analyse.

Chaque analyse est testée sur un scénario fictif construit pour elle : le défaut est placé volontairement
(on sait ce qu'elle doit trouver) et un scénario sans défaut vérifie qu'elle ne signale rien.
"""
import json

import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI, analyse_package
from qualikpi.datasets import make_synthetic

ROUTE = pd.date_range("2022-01-01", "2025-12-01", freq="MS")


# =========================================================================== générateurs de scénarios
def monthly_sales(groups, volume, months=ROUTE, col="reference"):
    rows = [{"period": m, col: g, "quantity": int(volume[g])} for m in months for g in groups]
    return pd.DataFrame(rows)


def returns_from_rates(rng, sales, rate, col="reference", extra=None):
    """Retours d'un mois = Poisson(volume × taux) ; ``rate(groupe, mois)`` en ppM."""
    rows = []
    for _, r in sales.iterrows():
        n = rng.poisson(r["quantity"] * rate(r[col], r["period"]) / 1e6)
        for _ in range(n):
            d = r["period"] + pd.Timedelta(days=int(rng.integers(0, 28)))
            row = {"return_date": d, col: r[col], "quantity": 1}
            if extra:
                row.update(extra(r, rng))
            rows.append(row)
    return pd.DataFrame(rows)


def cohort_data(rng, defect=lambda month: 1.0, months=ROUTE, volume=90_000, extraction="2025-12-31"):
    """Production mensuelle + retours selon l'âge (profil en cloche sur 12 trimestres)."""
    hazard = np.array([2, 8, 15, 22, 26, 24, 19, 14, 10, 7, 5, 3]) * 1e-6
    prod = pd.DataFrame({"prod_date": months, "quantity": rng.normal(volume, volume * 0.05, len(months)).round()})
    rows = []
    for m, q in zip(prod["prod_date"], prod["quantity"]):
        for age, h in enumerate(hazard):
            n = rng.poisson(q * h * defect(m))
            if n:
                pd_ = m + pd.to_timedelta(rng.integers(0, 28, n), unit="D")
                rd = pd_ + pd.DateOffset(months=3 * age) + pd.to_timedelta(rng.integers(0, 60, n), unit="D")
                rows.append(pd.DataFrame({"prod_date": pd_, "return_date": rd, "quantity": 1}))
    ret = pd.concat(rows, ignore_index=True)
    return ret[ret["return_date"] <= extraction], prod


# =========================================================================== 1. funnel
def test_funnel_flags_true_outliers_not_small_volumes():
    rng = np.random.default_rng(1)
    groups = [f"C{i:03d}" for i in range(60)]
    vol = {g: int(v) for g, v in zip(groups, np.exp(rng.uniform(np.log(300), np.log(200_000), 60)))}
    bad = {"C010", "C020"}
    vol.update({"C010": 150_000, "C020": 120_000})
    sales = monthly_sales(groups, vol)
    ret = returns_from_rates(rng, sales, lambda g, m: 150 if g in bad else 60)
    small = min(vol, key=vol.get)                                      # tout petit volume
    ret = pd.concat([ret, pd.DataFrame({"return_date": [pd.Timestamp("2025-11-05")], "reference": [small],
                                        "quantity": [1]})])
    res = QualityKPI(returns=ret, sales=sales).funnel(ref_quarter="2025Q4")
    t = res.table.set_index("reference")
    assert set(res.meta["outliers"]) == bad
    assert t.loc[small, "status"] in ("dans la norme", "au-dessus 95 %")
    assert t.loc["C010", "sigma"] > 3 and t.loc["C010", "ppm"] > t.loc["C010", "upper_998"]
    assert res.value == 2 and res.meta["headline"].startswith("2 reference")
    assert {"lower_95", "upper_95", "lower_998", "upper_998", "status"} <= set(t.columns)


def test_funnel_needs_group_in_exposure():
    rng = np.random.default_rng(0)
    sales = monthly_sales(["A"], {"A": 1000}).drop(columns="reference")
    ret = returns_from_rates(rng, monthly_sales(["A"], {"A": 1000}), lambda g, m: 1000)
    with pytest.raises(KeyError):
        QualityKPI(returns=ret, sales=sales).funnel(ref_quarter="2025Q4", exposure="sales")


# =========================================================================== 2. mix / taux
def _mix_data(r_change=None, w_change=None):
    """Retours déterministes (pas de hasard) : volumes et ppM fixés par segment et par année."""
    segs = ["16", "17", "18", "19"]
    w0 = {"16": 0.4, "17": 0.3, "18": 0.2, "19": 0.1}
    r0 = {"16": 30, "17": 40, "18": 60, "19": 100}
    w1, r1 = dict(w_change or w0), dict(r0)
    r1.update(r_change or {})
    rows_s, rows_r = [], []
    for year, w, r in ((2024, w0, r0), (2025, w1, r1)):
        for s in segs:
            vol = 1_200_000 * w[s]
            rows_s.append({"period": pd.Timestamp(f"{year}-06-01"), "family": s, "quantity": vol})
            rows_r.append({"return_date": pd.Timestamp(f"{year}-07-01"), "family": s, "quantity": vol * r[s] / 1e6})
    return QualityKPI(returns=pd.DataFrame(rows_r), sales=pd.DataFrame(rows_s))


def test_mix_rate_effects_add_up_and_separate():
    q = _mix_data(r_change={"18": 90}, w_change={"16": 0.3, "17": 0.3, "18": 0.2, "19": 0.2})
    res = q.mix_rate(by="family", ref_quarter="2025Q4")
    m = res.meta
    assert m["mix_effect"] + m["rate_effect"] + m["interaction"] == pytest.approx(m["ppm_1"] - m["ppm_0"])
    assert res.value == pytest.approx(m["ppm_1"] - m["ppm_0"])
    t = res.table.set_index("family")
    assert t.loc["18", "rate_effect"] == pytest.approx(0.2 * 30)          # poids₀ × (90 − 60)
    assert t.drop("18")["rate_effect"].abs().max() == pytest.approx(0, abs=1e-9)
    assert m["mix_effect"] == pytest.approx(-0.1 * 30 + 0.1 * 100)        # 16 → 19


def test_mix_rate_pure_mix():
    q = _mix_data(w_change={"16": 0.1, "17": 0.3, "18": 0.2, "19": 0.4})
    m = q.mix_rate(by="family", ref_quarter="2025Q4").meta
    assert m["rate_effect"] == pytest.approx(0, abs=1e-9) and m["mix_effect"] > 0


# =========================================================================== 3. rupture de production
def test_changepoint_finds_the_month():
    rng = np.random.default_rng(7)
    ret, prod = cohort_data(rng, defect=lambda m: 2.0 if m >= pd.Timestamp("2024-03-01") else 1.0)
    res = QualityKPI(returns=ret, production=prod).production_changepoint(ref_quarter="2025Q4", age_quarters=4)
    m = res.meta
    assert m["detected"] and m["direction"] == "hausse"
    found = pd.Period(m["change_month"], freq="M")
    assert abs((found - pd.Period("2024-03", freq="M")).n) <= 1
    assert 1.5 < m["ratio"] < 2.7 and m["sigma"] > 3
    assert set(res.table["segment"]) == {"avant", "après"}
    # seuls les mois qui ont 12 mois de recul sont gardés
    assert res.table["month"].max() <= pd.Timestamp("2025-01-01")


def test_changepoint_none_without_change():
    rng = np.random.default_rng(8)
    ret, prod = cohort_data(rng)
    res = QualityKPI(returns=ret, production=prod).production_changepoint(ref_quarter="2025Q4")
    assert not res.meta["detected"] and res.value is None
    assert res.meta["headline"].startswith("Pas de rupture")


# =========================================================================== 4. CUSUM
def _cusum_data(seed, shift_from=None, factor=1.5):
    rng = np.random.default_rng(seed)
    months = pd.date_range("2023-01-01", "2025-12-01", freq="MS")
    sales = pd.DataFrame({"period": months, "quantity": rng.normal(100_000, 5_000, len(months)).round()})
    rate = lambda m: 50 * (factor if shift_from and m >= pd.Timestamp(shift_from) else 1.0)  # noqa: E731
    rows = []
    for m, q in zip(sales["period"], sales["quantity"]):
        for _ in range(rng.poisson(q * rate(m) / 1e6)):
            rows.append({"return_date": m + pd.Timedelta(days=int(rng.integers(0, 28))), "quantity": 1})
    return QualityKPI(returns=pd.DataFrame(rows), sales=sales)


def test_cusum_alarms_after_shift():
    res = _cusum_data(4, shift_from="2025-01-01").cusum(ref_quarter="2025Q4", reference_ppm=50)
    a = res.meta["alarms"][0]
    assert a["in_alarm"] and "2025-01" <= a["first_alarm"] <= "2025-09"
    assert res.value == 1 and res.meta["headline"].startswith("Alerte CUSUM")
    assert (res.table["cusum"] >= 0).all()


def test_cusum_quiet_without_shift():
    res = _cusum_data(5).cusum(ref_quarter="2025Q4", reference_ppm=50)
    assert not res.meta["alarms"][0]["in_alarm"] and res.value == 0


def test_cusum_own_baseline_and_groups():
    q = _cusum_data(4, shift_from="2025-01-01")
    own = q.cusum(ref_quarter="2025Q4")                      # référence = 12 premiers mois
    assert not own.table["monitored"].iloc[:12].any()
    assert own.meta["alarms"][0]["first_alarm"] >= "2025-01"           # alerte après le début de la dérive
    with pytest.raises(ValueError):
        q.cusum(shift=1.0)
    with pytest.raises(KeyError):
        q.cusum(by="market")


# =========================================================================== 5. matrice d'anomalies
def _matrix_data(seed, local=None, zone_effect=None):
    rng = np.random.default_rng(seed)
    cais, zones = [f"CAI{i}" for i in range(12)], ["EU", "NA", "ASIA", "LATAM"]
    rows_s, rows_r = [], []
    for c in cais:
        lvl = rng.uniform(40, 80)
        for z in zones:
            vol = rng.uniform(800_000, 2_000_000)
            rate = lvl * (zone_effect or {}).get(z, 1.0) * ((local or {}).get((c, z), 1.0))
            rows_s.append({"period": pd.Timestamp("2025-06-01"), "reference": c, "market": z, "quantity": vol})
            n = rng.poisson(vol * rate / 1e6)
            rows_r += [{"return_date": pd.Timestamp("2025-08-01"), "reference": c, "market": z, "quantity": 1}] * n
    return QualityKPI(returns=pd.DataFrame(rows_r), sales=pd.DataFrame(rows_s))


def test_anomaly_matrix_flags_local_problem():
    res = _matrix_data(3, local={("CAI3", "ASIA"): 2.5}).anomaly_matrix(ref_quarter="2025Q4")
    fl = res.table[res.table["flagged"]]
    assert list(zip(fl["reference"], fl["market"])) == [("CAI3", "ASIA")]
    assert res.meta["model"] == "volumes" and fl["ratio"].iloc[0] > 1.7


def test_anomaly_matrix_ignores_zone_wide_effect():
    res = _matrix_data(4, zone_effect={"ASIA": 1.8}).anomaly_matrix(ref_quarter="2025Q4")
    assert res.value == 0
    assert res.meta["headline"].startswith("Aucune anomalie")


def test_anomaly_matrix_without_volumes():
    q = _matrix_data(3, local={("CAI3", "ASIA"): 2.5})
    res = q.anomaly_matrix(ref_quarter="2025Q4", exposure="none")
    assert res.meta["model"] == "retours seuls"
    with pytest.raises(ValueError):
        q.anomaly_matrix(rows="market", cols="market")


# =========================================================================== 6. chain-ladder
def test_chain_ladder_projects_recent_defect():
    rng = np.random.default_rng(5)
    ret, prod = cohort_data(rng, defect=lambda m: 1.6 if m >= pd.Timestamp("2024-07-01") else 1.0,
                            months=pd.date_range("2021-01-01", "2025-12-01", freq="MS"))
    res = QualityKPI(returns=ret, production=prod).chain_ladder(ref_quarter="2025Q4", n_boot=100)
    t = res.table.set_index("cohort")
    mature = t[t["status"] == "mûre"]
    assert len(mature) >= 2
    assert np.allclose(mature["projected_ppm"], mature["observed_ppm"])        # rien à projeter
    assert all(f is None or f >= 1 for f in res.meta["factors"])
    assert {"2024Q3", "2024Q4"} <= set(res.meta["above"])
    assert not any(c < "2024Q3" for c in res.meta["above"])
    assert (t["status"] == "trop récente").any()
    rec = t.loc["2025Q1"]
    assert rec["lower_ppm"] <= rec["projected_ppm"] <= rec["upper_ppm"]
    assert rec["observed_ppm"] < rec["projected_ppm"]


# =========================================================================== 7. émergence de codes
def test_defect_emergence():
    rng = np.random.default_rng(2)
    codes = ["A", "B", "C", "D", "E"]
    before, after = [0.3, 0.3, 0.2, 0.17, 0.03], [0.27, 0.27, 0.18, 0.16, 0.12]
    rows = []
    for year, p in ((2024, before), (2025, after)):
        for c in rng.choice(codes, 1500, p=p):
            rows.append({"return_date": pd.Timestamp(f"{year}-0{rng.integers(1, 10)}-15"), "root_cause": c})
    rows += [{"return_date": pd.Timestamp("2025-05-02"), "root_cause": "NEW"}] * 30
    res = QualityKPI(returns=pd.DataFrame(rows)).defect_emergence(ref_quarter="2025Q4")
    t = res.table.set_index("code")
    assert set(res.meta["emerging"]) == {"E", "NEW"}
    assert t.loc["NEW", "new"] and t.loc["E", "ratio"] > 3
    assert not t.loc["A", "emerging"]
    with pytest.raises(KeyError):
        QualityKPI(returns=pd.DataFrame(rows)).defect_emergence(code="ct_code")


# =========================================================================== 8. saisonnalité
def test_seasonality_spots_off_season_month_not_winter():
    rng = np.random.default_rng(9)
    months = pd.date_range("2021-01-01", "2025-12-01", freq="MS")
    profile = np.array([1.35, 1.25, 1.05, 0.85, 0.8, 0.85, 0.95, 0.9, 0.85, 1.0, 1.15, 1.4])
    rows = []
    for m in months:
        mu = 300 * profile[m.month - 1] * (1.6 if m in (pd.Timestamp("2025-05-01"),) else 1.0)
        rows += [{"return_date": m + pd.Timedelta(days=3), "quantity": int(rng.poisson(mu))}]
    res = QualityKPI(returns=pd.DataFrame(rows)).seasonality(ref_quarter="2025Q4")
    idx = res.meta["seasonal_index"]
    assert res.meta["peak_month"] in (1, 12) and res.meta["trough_month"] in (4, 5, 6, 9)
    assert idx[0] > 1.2 and idx[4] < 0.9
    an = res.table[res.table["anomaly"]]
    assert list(an["month"].dt.strftime("%Y-%m")) == ["2025-05"]
    assert res.value == 1
    winter = res.table[res.table["month_num"].isin([1, 12]) & (res.table["year"] >= 2023)]
    assert not winter["anomaly"].any()


# =========================================================================== dive-in
def divein_returns(seed=3, n_target=420, n_ref=5000, problem_share=0.42, noise=20):
    """Retours d'un CAI (cible) et de sa famille. Une partie des retours de la cible vient d'un même problème :
    Brésil, constructeur B, SUV B2, faible kilométrage, décollement de bande, première monte."""
    rng = np.random.default_rng(seed)
    countries = ["France", "Allemagne", "Brésil", "Chine", "États-Unis"]
    oem = {"France": ["A", "C"], "Allemagne": ["D", "A"], "Brésil": ["B", "A"], "Chine": ["E", "D"],
           "États-Unis": ["F", "B"]}
    climate = {"France": "tempéré", "Allemagne": "tempéré", "Brésil": "tropical", "Chine": "continental",
               "États-Unis": "continental"}
    defects = ["usure", "coupure", "hernie", "décollement", "crevaison"]

    def one(target, problem):
        if problem:
            c, o, model, km, d, fit = "Brésil", "B", "SUV B2", rng.gamma(2, 3000), "décollement", "première monte"
        else:
            c = rng.choice(countries, p=[0.25, 0.25, 0.15, 0.2, 0.15])
            o = rng.choice(oem[c])
            model = f"{'SUV' if rng.random() < 0.4 else 'Berline'} {o}{rng.integers(1, 3)}"
            km, d = rng.gamma(2.2, 11000), rng.choice(defects, p=[0.35, 0.25, 0.15, 0.05, 0.2])
            fit = rng.choice(["première monte", "remplacement"], p=[0.3, 0.7])
        row = {"reference": "123456" if target else f"2000{rng.integers(10, 40)}", "family": "F1",
               "return_date": pd.Timestamp("2025-06-01"), "pays": c, "zone climatique": climate[c],
               "constructeur": o, "modèle véhicule": model, "kilométrage": round(km), "code défaut": d,
               "type de montage": fit, "type de client": rng.choice(["particulier", "flotte"])}
        for k in range(noise):
            row[f"bruit {k}"] = rng.choice(list("abcd"))
        return row

    rows = [one(True, i < int(n_target * problem_share)) for i in range(n_target)]
    rows += [one(False, False) for _ in range(n_ref)]
    other = [{**r, "family": "F2", "reference": "999999"} for r in rows[:200]]   # autre famille : hors témoin
    return pd.DataFrame(rows + other)


@pytest.fixture(scope="module")
def dq():
    return QualityKPI(returns=divein_returns())


def test_split_target_uses_family(dq):
    from qualikpi import split_target
    T, R, info = split_target(dq.tables["returns"], "reference", "123456", "family")
    assert (T["reference"] == "123456").all() and (R["family"] == "F1").all() and "999999" not in set(R["reference"])
    assert info["within_values"] == ["F1"]
    _, R2, _ = split_target(dq.tables["returns"], "reference", "123456", None)
    assert "999999" in set(R2["reference"])
    with pytest.raises(ValueError):
        split_target(dq.tables["returns"], "reference", "nope", "family")


def test_criteria_screening(dq):
    res = dq.criteria_screening(target="123456", within="family")
    t = res.table.set_index("criterion")
    sig = set(res.meta["significant"])
    assert {"modèle véhicule", "pays", "constructeur", "code défaut", "kilométrage", "type de montage"} <= sig
    assert not any(c.startswith("bruit") for c in sig)                        # aucun faux positif
    assert "type de client" not in sig
    assert t.loc["modèle véhicule", "top_modality"] == "SUV B2"
    assert t.loc["pays", "top_modality"] == "Brésil" and t.loc["pays", "lift"] > 2
    assert t.loc["kilométrage", "top_modality"].startswith("<")               # faible kilométrage
    assert list(res.table["cramer_v"]) == sorted(res.table["cramer_v"], reverse=True)
    assert "reference" not in t.index and "family" not in t.index and "return_date" not in t.index


def test_criteria_screening_explicit_list(dq):
    res = dq.criteria_screening(target="123456", criteria=["pays", "type de client"])
    assert list(res.table["criterion"]) == ["pays", "type de client"]
    with pytest.raises(KeyError):
        dq.criteria_screening(target="123456", criteria=["n'existe pas"])


def test_influential_strata(dq):
    res = dq.influential_strata(target="123456")
    best = res.table.iloc[0]
    assert "SUV B2" in best["strata"] or "Brésil" in best["strata"]
    assert best["lift"] > 5 and best["share_target"] > 0.25
    # un seul critère du groupe pays / climat / constructeur / modèle est combiné
    group = {"pays", "zone climatique", "constructeur", "modèle véhicule"}
    assert len(group & set(res.meta["criteria"])) == 1
    assert set(res.meta["represented"]) & group
    assert (res.table["lift"] >= 1.5).all()


def test_criteria_correlation(dq):
    res = dq.criteria_correlation(criteria=["pays", "zone climatique", "constructeur", "type de client",
                                            "kilométrage"])
    groups = [set(g) for g in res.meta["groups"]]
    assert any({"pays", "zone climatique"} <= g for g in groups)
    assert not any("type de client" in g for g in groups)
    t = res.table
    v = t[(t["criterion_a"] == "pays") & (t["criterion_b"] == "zone climatique")]["cramer_v"].iloc[0]
    assert v > 0.9
    with pytest.raises(ValueError):
        dq.criteria_correlation(criteria=["pays"])


def test_returns_flow(dq):
    res = dq.returns_flow(target="123456")
    assert len(res.meta["steps"]) >= 3
    assert any(v in ("SUV B2", "Brésil", "B") for v in res.meta["main_path"])
    assert res.table["highlighted"].any()
    custom = dq.returns_flow(target="123456", steps=["pays", "code défaut"])
    assert custom.meta["steps"] == ["pays", "code défaut"]
    assert custom.meta["main_path"] == ["Brésil", "décollement"]
    assert custom.table["returns"].sum() == pytest.approx(420)


# =========================================================================== graphes
NEW_KPIS = ["funnel", "mix_rate", "production_changepoint", "cusum", "anomaly_matrix", "chain_ladder",
            "defect_emergence", "seasonality", "criteria_screening", "influential_strata", "criteria_correlation",
            "returns_flow"]


@pytest.fixture(scope="module")
def synth():
    return QualityKPI(**make_synthetic(seed=0))


@pytest.mark.parametrize("name", NEW_KPIS)
def test_new_kpis_on_synthetic(synth, name):
    res = synth.compute(name, **({"by": "family"} if name == "mix_rate" else {}))
    assert res.meta.get("headline")
    assert res.meta["headline"] in res.to_markdown()
    fig = res.to_plotly_dict()
    assert fig["data"] and json.dumps(fig) and json.dumps(res.to_dict())
    assert res.plot_spec()["kind"] not in ("bar", "line", "table")       # graphe spécifique


def test_figures_structure(dq):
    fig = dq.returns_flow(target="123456").to_plotly_dict()
    assert fig["data"][0]["type"] == "sankey"
    node_red = [l for l, c in zip(fig["data"][0]["node"]["label"], fig["data"][0]["node"]["color"]) if c == "#dc2626"]
    assert "SUV B2" in node_red or "Brésil" in node_red
    q = _matrix_data(3, local={("CAI3", "ASIA"): 2.5})
    heat = q.anomaly_matrix(ref_quarter="2025Q4").to_plotly_dict()
    assert heat["data"][0]["type"] == "heatmap" and len(heat["layout"]["shapes"]) == 1
    wf = _mix_data(r_change={"18": 90}).mix_rate(by="family", ref_quarter="2025Q4").to_plotly_dict()
    assert wf["data"][0]["type"] == "waterfall" and wf["data"][0]["measure"][0] == "absolute"
    cs = _cusum_data(4, shift_from="2025-01-01").cusum(ref_quarter="2025Q4", reference_ppm=50).to_plotly_dict()
    assert cs["layout"]["yaxis2"]["domain"] == [0, 0.42]
    assert cs["layout"]["shapes"][0]["y0"] == pytest.approx(float(cs_table_threshold()))


def cs_table_threshold():
    return _cusum_data(4, shift_from="2025-01-01").cusum(ref_quarter="2025Q4", reference_ppm=50).table["threshold"].iloc[0]


def test_cusum_auto_threshold_false_alarm_rate():
    """Sur 30 séries sans dérive, le seuil automatique (5 % de risque) ne doit presque jamais alerter."""
    alarms = sum(bool(_cusum_data(100 + s).cusum(ref_quarter="2025Q4", reference_ppm=50).meta["alarms"][0]
                      ["first_alarm"]) for s in range(30))
    assert alarms <= 4
    fixed = _cusum_data(5).cusum(ref_quarter="2025Q4", reference_ppm=50, threshold=2.0)
    assert fixed.table["threshold"].iloc[0] == 2.0


def test_new_figures_valid_for_plotly(synth, dq):
    go = pytest.importorskip("plotly.graph_objects")
    maille = {"mix_rate": {"by": "family"}}                          # KPI sans maille par défaut
    for name in NEW_KPIS:
        res = synth.compute(name, **maille.get(name, {}))
        go.Figure(res.to_plotly_dict())                              # plotly valide chaque propriété
        res.plot()
    go.Figure(dq.returns_flow(target="123456").to_plotly_dict())


# =========================================================================== package d'analyse
@pytest.fixture(scope="module")
def report(synth):
    return analyse_package(synth, perimeter={"family": "D"})


def test_package_summary(report):
    s = report.summary()
    assert list(s.columns) == ["level", "analysis", "title", "sigma", "text"]
    order = [{"rouge": 0, "orange": 1, "vert": 2, "info": 3}[x] for x in s["level"]]
    assert order == sorted(order)
    assert report.counts["rouge"] >= 1                                  # la famille D retourne plus que les autres
    iq = s[s["analysis"] == "iqle"].iloc[0]
    assert iq["level"] == "rouge" and iq["sigma"] >= 3
    assert report.headline.startswith("family D")
    assert report.reference_label == "autres family"


def test_package_levels_follow_sigma(synth):
    rep = analyse_package(synth, perimeter={"family": "D"}, analyses=["iqle"], sigma_red=100, sigma_orange=99)
    assert rep.insights[0].level == "vert"


def test_package_outputs(report, tmp_path):
    md = report.to_markdown()
    assert md.startswith("## Rapport qualité — family D") and "🔴" in md
    d = report.to_dict()
    json.dumps(d)
    assert d["counts"] == report.counts and d["insights"][0]["level"] == "rouge"
    page = report.to_html(str(tmp_path / "r.html"))
    assert (tmp_path / "r.html").exists() and page.count("Plotly.newPlot") >= 10
    for s in report.sections:
        assert f"id='{s.analysis}'" in page


def test_package_cai_falls_back_to_production(synth):
    rep = analyse_package(synth, perimeter={"reference": "D004"}, within="family")
    assert "cusum" in rep.errors                       # ventes sans CAI : pas de CUSUM mensuel
    assert "iqle" in {s.analysis for s in rep.sections}  # taux calculés sur la production
    assert rep.reference_label == "autres reference de family D"
    assert any(i.analysis == "divein" for i in rep.insights)


def test_package_without_perimeter_and_errors(synth):
    rep = analyse_package(synth, analyses=["iqle", "funnel", "tev_compare"])
    assert "tev_compare" in rep.errors and rep.perimeter_label == "ensemble du périmètre"
    with pytest.raises(ValueError):
        analyse_package(synth, analyses=["inconnue"])
    with pytest.raises(ValueError):
        analyse_package(synth, perimeter={"reference": "nope"})


def test_package_agent_action(synth):
    from qualikpi.integrations.dataiku import handle_tool_call
    out = handle_tool_call({"action": "package", "params": {"perimeter": {"family": "D"}, "analyses": ["iqle"]},
                            "format": "markdown"}, synth)
    assert "markdown" in out and out["headline"].startswith("family D")


def test_mix_rate_par_cause_contribution():
    """by présent seulement dans les retours (root_cause) : contribution de chaque cause, sans effet mix."""
    from qualikpi.datasets import make_synthetic
    t = make_synthetic(seed=0)
    r = t["returns"].copy()
    r.loc[r.index[:7], "root_cause"] = None
    q = QualityKPI(returns=r, production=t["production"])
    res = q.mix_rate(by="root_cause", ref_quarter="2025Q4")
    tb = res.table
    assert res.meta["mode"] == "contribution"
    assert (tb["mix_effect"] == 0).all() and (tb["interaction"] == 0).all()
    assert tb["rate_effect"].sum() == pytest.approx(res.value)
    # ppM global = retours / volume total, sur chaque période
    assert res.meta["ppm_1"] == pytest.approx(tb["returns_1"].sum() / tb["exposure_1"].iloc[0] * 1e6)
    assert "Contribution" in res.label and "n'existe que dans les retours" in res.meta["headline"]
    # une maille présente dans le dénominateur garde la décomposition mix / taux
    assert q.mix_rate(by="reference", ref_quarter="2025Q4").meta["mode"] == "mix_rate"


def test_mix_rate_cascade_contribution():
    """La cascade démarre et finit aux vrais ppM globaux, et tout son chemin est dans l'axe."""
    from qualikpi.datasets import make_synthetic
    t = make_synthetic(seed=0)
    q = QualityKPI(returns=t["returns"], production=t["production"])
    res = q.mix_rate(by="root_cause", ref_quarter="2025Q4")
    fig = res.to_plotly_dict()
    tr = fig["data"][0]
    assert tr["y"][0] == pytest.approx(res.meta["ppm_0"], rel=1e-6)
    assert tr["y"][-1] == pytest.approx(res.meta["ppm_1"], rel=1e-6)
    assert "Effet mix" not in tr["x"] and "Interaction" not in tr["x"]
    lo, hi = fig["layout"]["yaxis"]["range"]
    chemin = np.cumsum(tr["y"][:-1])
    assert lo <= min(chemin.min(), tr["y"][-1]) and hi >= max(chemin.max(), tr["y"][-1])
    assert "sans effet mix" in fig["layout"]["annotations"][0]["text"]
    # mode habituel inchangé
    tr2 = q.mix_rate(by="reference", ref_quarter="2025Q4").to_plotly_dict()["data"][0]
    assert "Effet mix" in tr2["x"] and "Interaction" in tr2["x"]


def test_dive_in_cible_donnee_en_nombre():
    """target=753125 (nombre) retrouve le code texte '753125' au lieu de planter."""
    t = make_synthetic(seed=0)
    r = t["returns"].copy()
    codes = r["reference"].unique()[:3]
    r["reference"] = r["reference"].map({c: str(100001 + i) for i, c in enumerate(codes)}).fillna("999999")
    q = QualityKPI(returns=r)
    texte = q.criteria_screening(by="reference", target="100001")
    nombre = q.criteria_screening(by="reference", target=100001)
    assert nombre.table.equals(texte.table)
    q.influential_strata(by="reference", target=100001)
    from qualikpi._utils import as_list
    assert as_list(753125) == [753125] and as_list("a") == ["a"] and as_list(["a", "b"]) == ["a", "b"]


def test_simulation_loi_l_et_funnel():
    import pytest
    from qualikpi import QualityKPI
    from qualikpi.datasets import make_synthetic
    q = QualityKPI(**make_synthetic(seed=0))
    base = q.law_l(by="reference")
    top = base.table["reference"].iloc[0]
    s = q.law_l(by="reference", improve=f"{top}: 50")
    ligne = s.table[s.table["reference"] == top].iloc[0]
    assert ligne["improved"] and ligne["ppm_sim"] <= ligne["ppm"] / 2 + 1 and ligne["rank_sim"] > ligne["rank"]
    assert "Simulation" in s.meta["headline"] and s.meta["simulation"]["elements"][0]["rank"] == 1
    assert s.table.loc[s.table["reference"] != top, "ppm_sim"].astype(float).equals(
        s.table.loc[s.table["reference"] != top, "ppm"].astype(float))
    fig = s.to_plotly_dict()
    assert any("Position actuelle" in t.get("name", "") for t in fig["data"])
    with pytest.raises(ValueError):
        q.law_l(by="reference", improve=top)                 # % manquant
    assert "absent" in " ".join(q.law_l(by="reference", improve="XXX", improvement_pct=10).warnings)
    f = q.funnel(by="family", exposure="production", improve=["D"], improvement_pct=40)
    d = f.table[f.table["family"] == "D"].iloc[0]
    assert d["improved"] and d["ppm"] == pytest.approx(d["ppm_before"] * 0.6)
    f.plot()


def test_chain_ladder_cohortes_finies_au_dessus_en_orange():
    from qualikpi import QualityKPI
    from qualikpi.datasets import make_synthetic
    q = QualityKPI(**make_synthetic(seed=0))
    r = q.chain_ladder(exposure="production")
    assert "finished_above" in r.table.columns and "finished_above" in r.meta
    t = r.table.copy()
    t.loc[t["status"] == "mûre", "finished_above"] = True
    from qualikpi.figures import chain_ladder_figure, ORANGE
    d = chain_ladder_figure(t, r.plot_defaults, {"xaxis": {}, "yaxis": {}, "margin": {}, "height": 500})
    assert ORANGE in d["data"][0]["marker"]["color"]


def test_mix_rate_definition_iqle():
    """rate='iqle' : barres de début et de fin = IQLE du périmètre (volumes moyens des 3 dernières années)."""
    q = QualityKPI(**{k: v for k, v in make_synthetic(seed=3).items() if k in ("returns", "sales")})
    res = q.mix_rate(by="reference", ref_quarter="2024Q4", rate="iqle")
    iq = q.iqle(ref_quarter="2024Q4").table.set_index("window")
    assert res.meta["ppm_1"] == pytest.approx(iq.at[0, "ppm"])
    assert res.meta["ppm_0"] == pytest.approx(iq.at[1, "ppm"])
    m = res.meta
    assert m["mix_effect"] + m["rate_effect"] + m["interaction"] == pytest.approx(m["ppm_1"] - m["ppm_0"])
    assert res.meta["rate_label"] == "IQLE" and "IQLE global" in res.meta["headline"]
    assert res.to_plotly_dict()["data"][0]["x"][0] == "IQLE avant"
    simple = q.mix_rate(by="reference", ref_quarter="2024Q4")
    assert simple.meta["rate_label"] == "ppM" and simple.meta["ppm_1"] != pytest.approx(m["ppm_1"])
