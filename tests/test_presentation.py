"""Tableau IQLE / IQLP au format ATB (qualikpi.presentation)."""
import pandas as pd
import pytest

from qualikpi import QualityKPI
from qualikpi.datasets import make_synthetic
from qualikpi.presentation import TOTAL_LABEL, _teintes, COULEURS, iqle_html, iqle_pivot, iqle_style


@pytest.fixture(scope="module")
def q():
    return QualityKPI(**make_synthetic())


def test_structure_et_ordre(q):
    res = q.iqle(by="family", ref_quarter="2025Q4", exposure="production")
    pv = iqle_pivot(res)
    # blocs : volume, retours, taux nommé selon l'exposition ; 4 années glissantes, la plus récente à droite
    assert list(dict.fromkeys(pv.columns.get_level_values(0))) == ["PRODUCTION", "RETURNS", "IQLP"]
    labels = list(dict.fromkeys(pv.columns.get_level_values(1)))
    assert labels[-1] == "2025-Q1 → 2025-Q4" and len(labels) == 4
    # TOTAL en première ligne, puis le détail trié par taux récent décroissant
    assert pv.index[0] == TOTAL_LABEL
    assert pv.iloc[1:][("IQLP", labels[-1])].is_monotonic_decreasing


def test_nom_de_maille(q):
    res = q.iqle(by="family", ref_quarter="2025Q4")
    assert iqle_pivot(res).index.name == "family"            # par défaut : la colonne de calcul
    assert iqle_pivot(res, maille="Famille").index.name == "Famille"
    assert list(dict.fromkeys(iqle_pivot(res).columns.get_level_values(0))) == ["SALES", "RETURNS", "IQLE"]


def test_ordre_recent_a_gauche(q):
    res = q.iqle(by="family", ref_quarter="2025Q4")
    labels = list(dict.fromkeys(iqle_pivot(res, recent_first=True).columns.get_level_values(1)))
    assert labels[0] == "2025-Q1 → 2025-Q4"


def test_valeurs_identiques_au_tableau_long(q):
    res = q.iqle(by="family", ref_quarter="2025Q4")
    pv = iqle_pivot(res)
    for _, ligne in res.table.iterrows():
        assert pv.loc[ligne["family"], ("SALES", ligne["label"])] == ligne["sales"]
        assert pv.loc[ligne["family"], ("RETURNS", ligne["label"])] == ligne["returns"]
        attendu, obtenu = ligne["ppm"], pv.loc[ligne["family"], ("IQLE", ligne["label"])]
        assert (pd.isna(attendu) and pd.isna(obtenu)) or attendu == obtenu


def test_sans_total_et_tri_alphabetique(q):
    pv = iqle_pivot(q.iqle(by="family", ref_quarter="2025Q4"), include_total=False, sort="name")
    assert TOTAL_LABEL not in pv.index and list(pv.index) == sorted(pv.index)


def test_sans_by_une_seule_ligne_total(q):
    assert list(iqle_pivot(q.iqle(ref_quarter="2025Q4")).index) == [TOTAL_LABEL]


def test_teintes_par_colonne_independantes_des_valeurs(q):
    res = q.iqle(by="family", ref_quarter="2025Q4")
    pv = iqle_pivot(res)
    teintes = _teintes(pv, COULEURS)
    labels = list(dict.fromkeys(pv.columns.get_level_values(1)))
    # la plus récente (à droite) a la couleur pleine du bloc ; la plus ancienne est plus claire
    assert teintes[("SALES", labels[-1])].upper() == COULEURS["SALES"].upper()
    assert teintes[("SALES", labels[0])] != teintes[("SALES", labels[-1])]
    # même teinte quel que soit le contenu : on change les valeurs, les couleurs ne bougent pas
    pv2 = pv * 10
    pv2.attrs = pv.attrs
    assert _teintes(pv2, COULEURS) == teintes


def test_html(q):
    res = q.iqle(by="family", ref_quarter="2025Q4")
    html = iqle_html(res, maille="Famille")
    assert "ppM" in html and "Famille" in html and "#2b2b2b" in html.lower()


def test_couleurs_independantes_de_l_affichage(q):
    from qualikpi.presentation import iqle_couleurs

    pv = iqle_pivot(q.iqle(by="family", ref_quarter="2025Q4"))
    c = iqle_couleurs(pv)
    assert set(c["colonnes"]) == set(pv.columns)
    assert set(c["blocs"]) == {"SALES", "RETURNS", "IQLE"}
    assert all(v["fond"].startswith("#") and v["texte"] in ("#FFFFFF", "#111111") for v in c["colonnes"].values())


# ------------------------------------------------------------------ TEV : retours par période
def test_tev_recap_mois_et_trimestre():
    from qualikpi.presentation import TEV_COL_FAB, TEV_COL_RETOUR, tev_recap

    r = pd.DataFrame({
        "return_date": pd.to_datetime(["2022-01-10", "2022-03-05", "2022-03-20", "2022-06-01"]),
        "prod_date": pd.to_datetime(["2021-11-01", "2022-01-01", None, "2022-03-01"]),
        "quantity": [1, 2, 3, 1],
    })
    m = tev_recap(r)
    assert list(m.columns) == [TEV_COL_RETOUR, TEV_COL_FAB]
    assert m.index[0] == "2021 11" and m.index[-1] == "2022 06" and len(m) == 8     # mois vides inclus
    assert m.loc["2022 03", TEV_COL_RETOUR] == 5 and m.loc["2022 03", TEV_COL_FAB] == 1
    assert m.loc["2022 02"].tolist() == [0, 0]
    assert m[TEV_COL_RETOUR].sum() == 7 and m[TEV_COL_FAB].sum() == 4                # sans date de fab : 1re colonne
    t = tev_recap(r, freq="Q")
    assert t.index.tolist() == ["2021 Q4", "2022 Q1", "2022 Q2"] and t.index.name == "Trimestre"
    assert t.loc["2022 Q1"].tolist() == [6, 3]
    b = tev_recap(r, freq="Q", start="2022-01-01", end="2022-12-31")
    assert b.index.tolist() == ["2022 Q1", "2022 Q2", "2022 Q3", "2022 Q4"]


def test_tev_compare_cai_contre_sa_sculpture_sans_lui_et_recap():
    from qualikpi.datasets import make_synthetic
    from qualikpi.presentation import TEV_COL_RETOUR, tev_compare_recap

    t = make_synthetic(seed=0)
    r, p = t["returns"].copy(), t["production"].copy()
    familles = r.groupby("reference")["family"].first()
    r["sculpture"], p["sculpture"] = r["family"], p["reference"].map(familles)
    q = QualityKPI(returns=r, production=p, sales=t["sales"])
    cai = r.groupby("reference")["quantity"].sum().idxmax()
    sculpt = familles[cai]
    res = q.tev_compare(by="reference", a=cai, b_by="sculpture", exposure="production", ref_quarter="2025Q4")
    assert res.params["b"] == [sculpt] and res.params["b_by"] == "sculpture"
    assert res.meta["labels"][1] == f"sculpture = {sculpt} sans {cai}"
    assert res.meta["drift"] is False and res.plot_spec()["gaps"] == []          # drift : option, éteinte par défaut
    rec = tev_compare_recap(res, r, freq="Q")
    a_col, b_col = rec.columns.get_level_values(0).unique()
    n_a = r.loc[r["reference"] == cai, "quantity"].sum()
    n_b = r.loc[(r["sculpture"] == sculpt) & (r["reference"] != cai), "quantity"].sum()
    assert rec[(a_col, TEV_COL_RETOUR)].sum() == n_a and rec[(b_col, TEV_COL_RETOUR)].sum() == n_b
    avec = q.tev_compare(by="reference", a=cai, b_by="sculpture", exposure="production", ref_quarter="2025Q4",
                         drift=True)
    assert avec.meta["drift"] is True


def test_iqle_pivot_avec_projections():
    from qualikpi import QualityKPI
    from qualikpi.datasets import make_synthetic
    from qualikpi.presentation import iqle_pivot, iqle_style
    q = QualityKPI(**make_synthetic(seed=0))
    p = iqle_pivot(q.iqle(by="family", projection=True))
    assert "IQLE À MATURITÉ" in p.columns.get_level_values(0)
    assert iqle_pivot(q.iqle(by="family", projection=True), projection=False).columns.get_level_values(0).nunique() == 3
    r = q.iqle(by="family", projection="next_year", forecast_years=2)
    p = iqle_pivot(r)
    prev = [c for c in p.columns if "(prévision)" in c[1]]
    assert len(prev) == 6 and list(p.columns)[-1][1].endswith("(prévision)")
    assert "ppM" in iqle_style(p).to_html()


def test_couleurs_valides_avec_previsions():
    import re
    from qualikpi import QualityKPI
    from qualikpi.datasets import make_synthetic
    from qualikpi.presentation import iqle_couleurs, iqle_pivot
    q = QualityKPI(**make_synthetic(seed=0))
    for proj in ({"projection": "next_year", "forecast_years": 3}, {"projection": True}):
        c = iqle_couleurs(iqle_pivot(q.iqle(by="family", **proj)))
        fonds = [v["fond"] for v in c["colonnes"].values()] + [v["fond"] for v in c["blocs"].values()]
        assert all(re.fullmatch(r"#[0-9a-f]{6}", f) for f in fonds), fonds
        recents = {k[0]: v["fond"] for k, v in c["colonnes"].items() if "2025-Q4" in k[1]}
        prev = {k: v["fond"] for k, v in c["colonnes"].items() if "(prévision)" in k[1]}
        assert all(f == recents[k[0]] for k, f in prev.items())   # prévision = teinte de l'année la plus récente
