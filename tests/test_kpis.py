import json

import numpy as np
import pandas as pd
import pytest

from qualikpi import REGISTRY, ColumnMapping, KPIResult, QualityKPI, eb_shrink, kpi
from qualikpi.datasets import make_synthetic
from qualikpi.integrations.dataiku import handle_tool_call, tool_descriptor


@pytest.fixture(scope="module")
def data():
    return make_synthetic(seed=0)


@pytest.fixture(scope="module")
def q(data):
    return QualityKPI(**data)


#: KPI qui comparent des groupes : la maille est obligatoire (pas de valeur par défaut cachée)
MAILLE = {"law_l": {"by": "family"}, "mix_rate": {"by": "family"}, "tev_compare": {"by": "family"}}


# ------------------------------------------------------------------ socle
def test_all_kpis_run_and_serialize(q):
    for name in q.available:
        res = q.compute(name, **MAILLE.get(name, {}))
        assert isinstance(res, KPIResult)
        payload = json.dumps(res.to_dict())          # doit être sérialisable (agents)
        assert name in payload
        assert isinstance(res.to_markdown(), str)
        spec = res.plot_spec()
        assert spec["kind"]


def test_summary_has_no_errors(q):
    s = q.summary(params=MAILLE)
    assert (s["error"] == "").all(), s[s["error"] != ""]


def test_maille_obligatoire_sans_defaut_cache(q):
    """Aucun KPI ne suppose une colonne « family » : la maille de comparaison doit être donnée."""
    for name in MAILLE:
        with pytest.raises(ValueError, match="obligatoire"):
            q.compute(name)
    # le dive-in compare par défaut à tous les autres retours (within=None)
    res = q.criteria_screening(by="reference")
    assert res.meta["reference_label"] == "autres reference"


def test_ppm_matches_manual(q, data):
    res = q.ppm()
    manual = data["returns"]["quantity"].sum() / data["production"]["quantity"].sum() * 1e6
    assert res.value == pytest.approx(manual)


def test_ppm_by_period_and_shrinkage(q):
    res = q.ppm(by="reference", parent="family")
    assert {"ppm_smoothed", "ppm_upper95", "prior_ppm"} <= set(res.table.columns)
    res2 = q.ppm(by="family", period="Q")
    assert "period" in res2.table.columns and res2.plot_spec()["kind"] == "line"


def test_eb_shrink_pulls_small_groups_to_parent():
    t = pd.DataFrame({"parent": ["P"] * 4, "returns": [1, 30, 28, 32], "volume": [50, 100_000, 100_000, 100_000]})
    out = eb_shrink(t, ["parent"])
    raw_small = 1 / 50 * 1e6
    assert out.loc[0, "ppm_smoothed"] < raw_small / 10       # 20 000 PPM brut -> proche de ~300
    assert out.loc[0, "ppm_upper95"] > out.loc[0, "ppm_smoothed"]


# ------------------------------------------------------------------ signaux injectés
def test_silence_index_finds_latam(q):
    res = q.silence_index(by="market", reference_level="family")
    silent = res.table.loc[res.table["silent"], "market"].tolist()
    assert silent == ["LATAM"]


def test_latent_exposure_flags_bad_machine(q):
    res = q.latent_exposure(level=["site", "machine"], weibull="auto", unit_cost=100)
    top = res.table.iloc[0]
    assert (top["site"], top["machine"]) == ("FR-CLF", "M3")
    assert res.meta["method"] == "weibull" and res.meta["cost_at_risk_total"] > 0


def test_recurrence_only_soudure(q):
    t = q.recurrence_rate(window_days=180).table.set_index("action_id")
    assert bool(t.loc["A-002", "recurred"]) and not bool(t.loc["A-001", "recurred"])
    assert t.loc["A-004", "status"] == "en observation"


def test_risk_priority_top(q):
    res = q.risk_priority(by=["site", "machine"])
    assert tuple(res.table.iloc[0][["site", "machine"]]) == ("FR-CLF", "M3")


def test_maturity_projection_increases_young_cohorts(q):
    t = q.maturity_projection(cohort_freq="Q").table
    young = t.iloc[-2]
    assert young["projected_ppm"] > young["obs_ppm"]
    assert (t["factor"] >= 1).all()


def test_cohort_curves_monotonic(q):
    t = q.cohort_curves(cohort_freq="Q").table
    for _, g in t.groupby("cohort"):
        assert g["cum_ppm"].is_monotonic_increasing


def test_concentration_gini_bounds(q):
    res = q.concentration(by="root_cause")
    assert 0 <= res.value <= 1
    assert res.table["cum_share_pct"].iloc[-1] == pytest.approx(100)


def test_resolution_rate_cumulative_decreases(q):
    t = q.causal_resolution_rate().table.sort_values("depth")
    assert t["cumulative_rate_pct"].is_monotonic_decreasing


# ------------------------------------------------------------------ mapping / personnalisation
def test_column_mapping(data):
    ret = data["returns"].rename(columns={"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT"})
    ret["DATE_RETOUR"] = ret["DATE_RETOUR"].dt.strftime("%d/%m/%Y")
    ret["no_fault_found"] = np.where(ret["no_fault_found"], "OUI", "NON")
    prod = data["production"].rename(columns={"quantity": "QTE", "lot_id": "NUM_LOT"})
    m = {"returns": {"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT"},
         "production": {"quantity": "QTE", "lot_id": "NUM_LOT"}}
    q2 = QualityKPI(returns=ret, production=prod, mapping=m)
    assert pd.api.types.is_datetime64_any_dtype(q2.tables["returns"]["return_date"])
    assert q2.nff_rate().value == pytest.approx(QualityKPI(**data).nff_rate().value)
    assert q2.detection_delay().value is not None


def test_missing_required_column_raises(data):
    with pytest.raises(KeyError):
        QualityKPI(returns=data["returns"].drop(columns=["return_date"]))


def test_defaults_and_unknown_params(q):
    q.set_defaults("concentration", by="step")
    assert q.concentration().params["by"] == ["step"]
    with pytest.raises(TypeError):
        q.compute("ppm", nope=1)
    q.defaults.clear()


def test_custom_kpi_registration(data):
    @kpi("severe_share", label="Part des retours graves", description="Part sévérité >= 3",
         requires=("returns",))
    def severe_share(returns):
        v = float((returns["severity"] >= 3).mean() * 100)
        return KPIResult("severe_share", pd.DataFrame({"pct": [v]}), v, "%")

    q2 = QualityKPI(**data)
    assert "severe_share" in q2.available
    assert 0 < q2.severe_share().value < 100
    REGISTRY.pop("severe_share")


# ------------------------------------------------------------------ agents
def test_agent_tool(q):
    desc = tool_descriptor(available_tables=list(q.tables))
    assert "inputSchema" in desc and "ppm" in desc["inputSchema"]["properties"]["kpi"]["enum"]
    assert "kpis" in handle_tool_call({"action": "list"}, q)
    out = handle_tool_call({"action": "compute", "kpi": "ppm", "params": {"by": "family"}}, q)
    assert out["kpi"] == "ppm" and len(out["rows"]) == 4
    out = handle_tool_call({"action": "compute", "kpi": "ppm", "params": '{"by": "site"}', "format": "markdown"}, q)
    assert "| site" in out["markdown"]
    err = handle_tool_call({"action": "compute", "kpi": "ppm", "params": {"by": "colonne_absente"}}, q)
    assert "error" in err
    json.dumps(handle_tool_call({"action": "summary"}, q))


# ------------------------------------------------------------------ graphes (si plotly installé)
def test_plot_if_plotly(q):
    pytest.importorskip("plotly")
    for name in q.available:
        res = q.compute(name, **MAILLE.get(name, {}))
        fig = res.plot()
        assert fig is not None
        q.ppm(by="family").plot(kind="table")


# ------------------------------------------------------------------ galerie / figures sans plotly
def test_plotly_dict_for_all(q):
    for name in q.available:
        d = q.compute(name, **MAILLE.get(name, {})).to_plotly_dict()
        assert d["data"] and "layout" in d
        json.dumps(d)


def test_gallery(tmp_path):
    from qualikpi import build_gallery
    from qualikpi.gallery import DEFAULT_ENTRIES
    out = tmp_path / "g.html"
    page = build_gallery(str(out))
    assert out.exists() and "Plotly.newPlot" in page
    assert page.count("<section") == len(DEFAULT_ENTRIES)
    import re
    sections = re.findall(r"<section.*?</section>", page, flags=re.S)
    assert not [x for x in sections if "class='err'" in x]


def test_codes_cai_en_chiffres_restent_des_categories():
    """CAI '753125' : axe en catégories (une barre par code), pas un axe numérique 600k…900k."""
    from qualikpi.datasets import make_synthetic
    from qualikpi.viz import axes_codes_en_categories

    t = make_synthetic(seed=0)
    r = t["returns"].copy()
    codes = {c: str(600000 + 1000 * i) for i, c in enumerate(sorted(r["reference"].unique()))}
    r["reference"] = r["reference"].map(codes)
    res = QualityKPI(returns=r).risk_priority(by="reference")
    fig = res.to_plotly_dict()
    assert fig["layout"]["xaxis"]["type"] == "category"
    # un axe déjà typé (log, date) n'est pas touché ; des dates ou des nombres ne deviennent pas des catégories
    f = axes_codes_en_categories({"data": [{"type": "scatter", "x": ["2024-01-01", "2024-02-01"], "y": [1, 2]},
                                           {"type": "bar", "x": ["001", "400"], "y": [3, 4], "xaxis": "x2"}],
                                  "layout": {"yaxis": {"type": "log"}}})
    assert "type" not in f["layout"].get("xaxis", {}) and f["layout"]["xaxis2"]["type"] == "category"
    assert f["layout"]["yaxis"]["type"] == "log"
