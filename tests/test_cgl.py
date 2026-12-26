"""KPI fabrication : codes CGL / MACRO, production par CGL, matières, bilan analyse_cgl."""
import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI, analyse_cgl
from qualikpi.datasets import ROLES_CGL, make_synthetic_cgl
from qualikpi.kpis.cgl import cgl_returns, cgl_tables, material_tables, prepare_components


@pytest.fixture(scope="module")
def data():
    return make_synthetic_cgl()


@pytest.fixture(scope="module")
def q(data):
    return QualityKPI(**data, mapping=ROLES_CGL)


def test_code_retenu_cgl_puis_macro():
    r = pd.DataFrame({"return_date": pd.to_datetime(["2026-01-05"] * 5),
                      "prod_date": pd.to_datetime(["2025-06-01"] * 5),
                      "site": ["A", "A", "B", "A", "A"],
                      "cgl": [" c1 ", None, "#", "C9", None],
                      "macro_cgl": ["C2", "c2", None, None, None]})
    p = pd.DataFrame({"prod_date": pd.to_datetime(["2025-06-01", "2025-06-01", "2025-07-01"]),
                      "cgl": ["C1", "C2", "C9"], "site": ["A", "A", "A"], "quantity": [100, 100, 100]})
    out, warn = cgl_returns(r, p)
    assert list(out["cgl_key"].fillna("-")) == ["C1", "C2", "-", "C9", "-"]
    assert list(out["cgl_source"]) == ["CGL", "MACRO", "aucun", "CGL", "aucun"]
    assert list(out["cgl_found"]) == [True, True, False, True, False]
    assert list(out["cgl_found_month"]) == [True, True, False, False, False]   # C9 produit en juillet seulement
    assert not warn


def test_sans_colonne_cgl():
    with pytest.raises(KeyError, match="cgl"):
        cgl_returns(pd.DataFrame({"return_date": pd.to_datetime(["2026-01-01"])}))


def test_remplissage(q):
    r = q.cgl_completion()
    t = r.table
    assert np.allclose(t["pct_with_cgl"] + t["pct_macro_only"] + t["pct_no_code"], 100)
    assert 65 < r.value < 80                                     # 80 % codés, 3 % de codes inconnus
    assert r.meta["pct"]["with_cgl"] == pytest.approx(60, abs=3)
    assert "exploitables" in r.unit and "MACRO" in r.meta["headline"]
    par_usine = q.cgl_completion(by="MANUFACT_PLANT_C").table
    assert set(par_usine["MANUFACT_PLANT_C"]) == {"A1", "B2"}


def test_production_comparee(q):
    r = q.cgl_production_check()
    assert r.value < -5                                          # CAI 000119 absent de PROD_CGL
    g = q.cgl_production_check(by=["CAI", "PLANT_C"]).table
    st = dict(zip(g["CAI"] + "/" + g["MANUFACT_PLANT_C"], g["status"]))   # usine : nom affiché des retours
    assert st["000119/A1"] == "absent de PROD_CGL"
    assert st["000101/A1"].startswith("écart")
    assert g.loc[g["CAI"] == "000101", "gap_pct"].round().eq(30).all()
    assert st["000105/A1"] == "proche"
    assert 80 < r.meta["coverage_pct"] < 95


def test_matieres(q):
    r = q.cgl_materials()
    t = r.table
    hors = t[t["status"] == "au-dessus 99,8 %"]
    assert list(zip(hors["COMPONENT_TYPE"], hors["MATERIAL_C"])) == [("BANDE", "G4")]
    assert r.value == 1
    bande = t[t["COMPONENT_TYPE"] == "BANDE"]
    assert bande["share_volume"].sum() == pytest.approx(100)
    assert (t["n_cgl"] > 0).all()
    seul = q.cgl_materials(component="flanc").table
    assert set(seul["COMPONENT_TYPE"]) == {"FLANC"}


def test_tables_pour_les_kpi_existants(data):
    q = QualityKPI(**data, mapping=ROLES_CGL)
    t = cgl_tables(q.tables["returns"], q.tables["cgl_production"])
    assert t["returns"]["cgl"].notna().all()
    tev = QualityKPI(**t).tev(exposure="production", drift=True)
    assert len(tev.table) and tev.meta["drift"] == []
    m = material_tables(q.tables["returns"], q.tables["cgl_production"], q.tables["cgl_components"],
                        component="BANDE")
    assert set(m["production"]["component"]) == {"BANDE"}
    f = QualityKPI(**m).funnel(by="material", exposure="production")
    assert f.meta["outliers"] == ["G4"]


def test_nomenclature_une_ligne_par_matiere(data):
    c = prepare_components(data["cgl_components"].rename(columns={
        "CGL_C": "cgl", "COMPONENT_TYPE": "component", "MATERIAL_C": "material", "POST_C": "post"}))
    assert not c.duplicated(["cgl", "component", "material"]).any()
    assert c.loc[c["component"] == "BANDE", "n_posts"].eq(2).all()


@pytest.mark.parametrize("perimetre", [None, {"CAI": "000101"}, {"RD_DAMAGE_GROUP_C": "R2"}])
def test_bilan(q, perimetre):
    r = analyse_cgl(q, perimeter=perimetre, plant="MANUFACT_PLANT_C")
    assert not r.errors
    assert [s.analysis for s in r.sections] == ["cgl_completion", "cgl_production_check", "cgl_iqle", "cgl_tev",
                                                "cgl_compare", "cgl_materials", "cgl_material_detail"]
    mat = next(i for i in r.insights if i.analysis == "cgl_materials")
    assert mat.level == "rouge" and "G4" in mat.text
    for s in r.sections:                                         # tous les graphes se construisent
        for res, kinds in s.results:
            for k in kinds:
                fig = res.to_plotly_dict(kind=k) if k else res.to_plotly_dict()
                assert fig["data"]
    if perimetre and "RD_DAMAGE_GROUP_C" in perimetre:
        comp = next(i for i in r.insights if i.analysis == "cgl_completion")
        assert "retours seulement" in comp.text
    assert "<section" in r.to_html()


def test_bilan_noms_canoniques(data):
    q = QualityKPI(**data, mapping=ROLES_CGL)
    brut = QualityKPI(**{k: v for k, v in q.tables.items()})
    r = analyse_cgl(brut, analyses=["cgl_completion", "cgl_materials"])
    assert [s.analysis for s in r.sections] == ["cgl_completion", "cgl_materials"]
    assert "material" in r.sections[1].results[0][0].table.columns


def test_bilan_sans_production_classique(data):
    d = {k: v for k, v in data.items() if k != "production"}
    r = analyse_cgl(QualityKPI(**d, mapping={k: v for k, v in ROLES_CGL.items() if k != "production"}),
                    plant="MANUFACT_PLANT_C")
    assert "cgl_production_check" in r.errors
    assert "cgl_materials" in [s.analysis for s in r.sections]


def test_affichage_streamlit(q):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    def page():
        from qualikpi import QualityKPI, analyse_cgl
        from qualikpi.datasets import ROLES_CGL, make_synthetic_cgl
        from qualikpi.integrations.streamlit import afficher_rapport

        q = QualityKPI(**make_synthetic_cgl(months=24), mapping=ROLES_CGL)
        afficher_rapport(analyse_cgl(q, perimeter={"CAI": "000101"}, plant="MANUFACT_PLANT_C"))

    at = AppTest.from_function(page, default_timeout=120).run()
    assert not at.exception
    assert len(at.expander) == 7
