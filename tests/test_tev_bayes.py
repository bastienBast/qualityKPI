"""Projection TEV bayésienne : modèle TEVModel (bibeye corrigé), méthode rapide, KPI tev_bayes et replis."""
import json

import numpy as np
import pandas as pd
import pytest

from qualikpi import QualityKPI
from qualikpi.bayes import (Cohorte, TEVModel, ajuster_weibull_commun, beta_fitter, bernard_cdf, lognormal_fitter,
                            prior_beta, projeter_rapide, weibull_cdf)
from qualikpi.datasets import make_synthetic

FORME, ECHELLE, P = 1.8, 8.0, 6e-3


def _cohortes(n_cohortes=17, derive=None, seed=3):
    """Cohortes simulées : la plus ancienne a ``n_cohortes`` périodes de recul, la plus récente 1."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n_cohortes):
        n = int(rng.integers(20000, 40000))
        p = P * (derive if (derive and i == n_cohortes - 3) else 1.0)
        counts = TEVModel.generate_returns(FORME, ECHELLE, p, 30, n, seed=seed * 100 + i)
        out.append(Cohorte(str(i), counts, n, n_cohortes - i))
    return out


def _attendu(c, p, horizon=20):
    """ppM à horizon : retours observés + retours encore attendus avec les vrais paramètres."""
    h = c.hindsight
    obs = c.counts[:min(h, horizon)].sum()
    if h >= horizon:
        return obs / c.n * 1e6
    return (obs + c.n * p * (weibull_cdf(horizon, ECHELLE, FORME) - weibull_cdf(h, ECHELLE, FORME))) / c.n * 1e6


# ------------------------------------------------------------------ outils repris de bibeye
def test_weibull_et_rangs_de_bernard():
    assert weibull_cdf(0, 8, 1.8) == 0
    assert weibull_cdf(8, 8, 1.8) == pytest.approx(1 - np.exp(-1))
    assert weibull_cdf(-1, 8, 1.8, shift=0) == 0                      # pas de valeur négative avant le décalage
    cdf = bernard_cdf([2, 0, 3])
    assert cdf[-1] == pytest.approx((5 - 0.3) / 5.4) and np.all(np.diff(cdf) >= 0)


def test_beta_fitter_garde_fous():
    a = beta_fitter(np.array([0.001, 0.001, 0.001]))                  # variance nulle : prior faible, pas d'erreur
    assert a["alpha"] > 0 and a["beta"] > 0
    assert a["alpha"] / (a["alpha"] + a["beta"]) == pytest.approx(0.001)
    b = beta_fitter(np.array([0.0, 0.9, 0.1, 1.0]))                   # trop dispersé : paramètres restent positifs
    assert b["alpha"] > 0 and b["beta"] > 0
    ln = lognormal_fitter(np.array([7.0, 8.0, 9.0]))
    assert set(ln) == {"mu", "sigma"} and ln["sigma"] > 0


def test_tevmodel_corrections_sans_pymc():
    m = TEVModel(TEVModel.generate_returns(FORME, ECHELLE, P, 20, 30000, seed=1), 30000, 12)
    forme, echelle, p = m.coarse_fit()
    assert np.isfinite([forme, echelle, p]).all() and 0 < p <= 1
    with pytest.raises(NotImplementedError):
        m.fit(approx=True)                                            # bibeye renvoyait l'erreur sans la lever
    with pytest.raises(RuntimeError):
        m.predict([1, 2])                                             # pas encore ajusté


def test_tevmodel_priors_sans_eval():
    pm = pytest.importorskip("pymc")
    m = TEVModel([5, 3], 1000, 2)
    with pytest.raises(ValueError):
        m._prior(pm, "shape", "pm.Uniform('shape', 0, 1)", ("Uniform", {}), 1.0)     # texte : refusé
    with pytest.raises(ValueError):
        m._prior(pm, "shape", ("Exec", {}), ("Uniform", {}), 1.0)                      # loi non autorisée
    assert m._prior(pm, "shape", 1.7, ("Uniform", {}), 1.0) == 1.7                     # valeur fixe


# ------------------------------------------------------------------ méthode rapide
def test_rapide_retrouve_la_loi_et_couvre_la_verite():
    cohortes = _cohortes()
    w = ajuster_weibull_commun(cohortes)
    assert w["shape"] == pytest.approx(FORME, rel=0.15) and w["scale"] == pytest.approx(ECHELLE, rel=0.15)
    pr = prior_beta(cohortes, w["shape"], w["scale"])
    assert pr["mean"] == pytest.approx(P, rel=0.15) and pr["force"] == "estimée"
    out = projeter_rapide(cohortes, 20, w, pr, confidence=0.95)
    dans = [o["ppm_lower"] <= _attendu(c, P) <= o["ppm_upper"] for c, o in zip(cohortes, out)]
    assert np.mean(dans) >= 0.8
    for o in out:
        assert o["ppm_lower"] <= o["ppm_median"] <= o["ppm_upper"]
        assert len(o["courbe"]["median"]) == 21


def test_rapide_cohorte_recente_ramenee_mais_pas_effacee():
    sans = projeter_rapide(*_args(_cohortes()))
    avec_c = _cohortes(derive=3.0)
    avec = projeter_rapide(*_args(avec_c))
    i = len(avec_c) - 3                                               # cohorte qui dérive (3 périodes de recul)
    assert avec[i]["ppm_median"] > 1.5 * sans[i]["ppm_median"]        # la dérive reste visible


def _args(cohortes):
    w = ajuster_weibull_commun(cohortes)
    return cohortes, 20, w, prior_beta(cohortes, w["shape"], w["scale"])


def test_rapide_impossible_sans_retours():
    vides = [Cohorte(str(i), np.zeros(5), 1000, 5) for i in range(3)]
    assert ajuster_weibull_commun(vides) is None


# ------------------------------------------------------------------ KPI
@pytest.fixture(scope="module")
def q():
    return QualityKPI(**make_synthetic(seed=0))


def test_kpi_tev_bayes(q):
    res = q.tev_bayes()
    t = res.table
    for col in ("cohort", "projected_ppm", "lower_ppm", "upper_ppm", "rate_ppm", "rate_lower_ppm",
                "return_probability_lower", "method", "level", "convergence", "reference_ppm",
                "reference_upper_ppm", "above_reference"):
        assert col in t.columns
    ok = t["projected_ppm"].notna()
    assert ok.all()
    assert (t["lower_ppm"] <= t["projected_ppm"] + 1e-9).all() and (t["projected_ppm"] <= t["upper_ppm"] + 1e-9).all()
    assert (t["projected_ppm"] >= t["observed_ppm"] - 1e-9).all()
    assert set(t["method"]) <= {"bayes empirique", "observé"}
    assert res.value == t["above_reference"].sum()
    assert len(res.meta["curves"]) == len(t) and res.meta["headline"]
    json.dumps(res.to_dict())
    json.dumps(res.to_plotly_dict())


@pytest.fixture(scope="module")
def q_petit():
    """Quelques références seulement : par référence et en mois, le calcul reste rapide."""
    d = make_synthetic(seed=0)
    refs = d["returns"]["reference"].value_counts().index[:8]
    return QualityKPI(returns=d["returns"][d["returns"]["reference"].isin(refs)],
                      production=d["production"][d["production"]["reference"].isin(refs)])


def test_kpi_mois_par_reference_et_niveau_ensemble(q_petit):
    q = q_petit
    res = q.tev_bayes(by="reference", unit="M", horizon=36, confidence=0.9)
    t = res.table
    assert t["cohort"].str.match(r"^\d{4}-\d{2}$").all()
    assert set(t["level"]) <= {"reference", "ensemble", "—"}
    assert any("absent des données" in w for w in res.warnings)       # SCULPTURE_C / CLUSTER_RESULT absents
    assert res.params["confidence"] == 0.9
    # un intervalle à 90 % est plus étroit qu'à 99 %
    large = q.tev_bayes(by="reference", unit="M", horizon=36, confidence=0.99).table
    assert (large["upper_ppm"] - large["lower_ppm"]).median() > (t["upper_ppm"] - t["lower_ppm"]).median()


def test_kpi_parametres_invalides(q):
    with pytest.raises(ValueError):
        q.tev_bayes(method="autre")
    with pytest.raises(ValueError):
        q.tev_bayes(unit="W")
    with pytest.raises(ValueError):
        q.tev_bayes(future_production={"2027-03": 10})                # mois avec une unité trimestre
    with pytest.raises(ValueError):
        q.tev_bayes(improvement={"2027": 120})


def test_niveau_ensemble_pour_un_groupe_trop_petit(q_petit):
    res = q_petit.tev_bayes(by="reference", min_returns=10 ** 6)       # aucun groupe n'a assez de retours…
    assert res.table["projected_ppm"].isna().all()                     # …ni l'ensemble : projection impossible
    assert any("projection impossible" in w for w in res.warnings)
    assert res.table["level_choice"].str.contains("refusé").all()


def test_projection_existante_inchangee(q):
    """Le KPI s'ajoute : chain_ladder donne toujours le même résultat."""
    avant = q.chain_ladder(n_boot=50).table
    q.tev_bayes()
    pd.testing.assert_frame_equal(avant, q.chain_ladder(n_boot=50).table)


def test_repli_si_mcmc_impossible(q, monkeypatch):
    """MCMC qui échoue partout : chaque cohorte en cours retombe sur la méthode rapide, journal conservé."""
    def echec(self, *a, **k):
        raise RuntimeError("non convergé")
    monkeypatch.setattr(TEVModel, "fit", echec)
    t = q.tev_bayes(method="mcmc").table
    en_cours = t[t["status"] == "projetée"]
    assert (en_cours["method"] == "bayes empirique (repli)").all()
    assert en_cours["convergence"].str.contains("échec").all()
    assert en_cours["projected_ppm"].notna().all()


def test_mcmc_reel_une_cohorte():
    pytest.importorskip("pymc")
    m = TEVModel(TEVModel.generate_returns(FORME, ECHELLE, P, 20, 30000, seed=2), 30000, 10)
    m.fit(priors={"shape": FORME, "scale": ECHELLE}, draws=300, tune=300, chains=2, cores=1, random_seed=1)
    assert {"ok", "r_hat", "ess", "divergences"} <= set(m.convergence)
    s = m.summary(20)
    assert s["ppm_lower"] <= s["ppm_median"] <= s["ppm_upper"]
    assert s["shape"] == FORME and s["scale"] == ECHELLE                # paramètres fixés : repli niveau groupe


# ------------------------------------------------------------------ cascade de niveaux pour la loi de délai
def _jeu_niveaux(seed=0):
    """Cluster K1 : sculpture S1 (3 CAI de 5-6 ans) et sculpture S2 (1 CAI de 3 trimestres, qui retourne 2× plus)."""
    rng = np.random.default_rng(seed)
    cais = {"A1": ("S1", 0.004, 24), "A2": ("S1", 0.005, 24), "A3": ("S1", 0.004, 20), "B1": ("S2", 0.008, 3)}
    ref = pd.Period("2026Q4")
    lignes_r, lignes_p = [], []
    for k, (cai, (sc, p, nq)) in enumerate(cais.items()):
        for i in range(nq):
            q = ref - i
            n = int(rng.integers(20000, 30000))
            counts = TEVModel.generate_returns(1.6, 10.0, p, i + 1, n, seed=1000 * k + i)
            base = {"reference": cai, "SCULPTURE_C": sc, "CLUSTER_RESULT": "K1"}
            lignes_p.append({"prod_date": q.start_time, "quantity": n, **base})
            for a, nb in enumerate(counts):
                if nb:
                    lignes_r.append({"prod_date": q.start_time, "quantity": int(nb), **base,
                                     "return_date": (q + a).start_time + pd.Timedelta(days=20)})
    return QualityKPI(returns=pd.DataFrame(lignes_r), production=pd.DataFrame(lignes_p))


@pytest.fixture(scope="module")
def q_niv():
    return _jeu_niveaux()


def test_cai_recent_prend_la_loi_du_cluster(q_niv):
    t = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4").table
    b1 = t[t["reference"] == "B1"]
    assert (b1["level"] == "CLUSTER_RESULT").all() and (b1["level_value"] == "K1").all()
    choix = b1["level_choice"].iloc[0]
    assert "SCULPTURE_C S2 : refusé" in choix and "recul 3 <" in choix
    assert (t[t["reference"] != "B1"]["level"] == "reference").all()   # CAI anciens : leur propre loi
    # le niveau de retours reste celui du CAI : B1 (p = 0,8 %) au-dessus des A (0,4-0,5 %)
    assert b1["projected_ppm"].median() > 1.4 * t[t["reference"] != "B1"]["projected_ppm"].median()
    # et l'intervalle couvre la valeur vraie à 20 trimestres (0,8 % × F(20))
    vrai = 0.008 * weibull_cdf(21, 10.0, 1.6) * 1e6                       # horizon 20 = âges 0 à 20
    assert ((b1["lower_ppm"] <= vrai * 1.15) & (b1["upper_ppm"] >= vrai * 0.85)).all()


def test_conditions_reglables(q_niv):
    # recul exigé plus faible : la sculpture S2 (3 trimestres) reste refusée par la précision, pas par le recul
    t = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", recul_min=0.1).table
    choix = t[t["reference"] == "B1"]["level_choice"].iloc[0]
    assert "SCULPTURE_C S2 : refusé" in choix and "recul 3 <" not in choix and "T90 à" in choix
    # précision très exigeante : les CAI anciens remontent eux aussi
    t2 = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", precision_max=0.001).table
    assert (t2["level"] != "reference").all()
    # niveaux au choix : PCP absent → ignoré avec un avertissement, la sculpture reste utilisée
    r3 = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", levels=["SCULPTURE_C", "PCP"])
    assert any("PCP" in w for w in r3.warnings) and r3.params["levels"] == ["SCULPTURE_C"]


def test_horizon_auto_et_texte(q_niv):
    res = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", horizon="auto")
    t = res.table
    assert (t["horizon"] == np.ceil(t["t90"]) - 1).all() and "maturité" in res.label   # dernier âge compris
    assert (q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", horizon="12").table["horizon"] == 12).all()
    with pytest.raises(ValueError):
        q_niv.tev_bayes(horizon="bientôt")


def test_graphes_courbes_et_barres(q_niv):
    res = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4")
    d = res.to_plotly_dict(group="B1")                                # courbes TEV par défaut
    textes = " ".join(a.get("text", "") for a in d["layout"]["annotations"])
    assert "Loi de délai : CLUSTER_RESULT K1" in textes and "[" in textes   # niveau et bornes affichés
    assert any(t.get("fill") == "toself" for t in d["data"])          # bande d'intervalle
    json.dumps(d)
    d2 = res.to_plotly_dict(group="A1", max_cohorts=2)
    assert "en gris" in " ".join(a.get("text", "") for a in d2["layout"]["annotations"])
    b = res.to_plotly_dict(kind="tev_bayes_barres")
    assert b["layout"]["barmode"] == "stack"
    fig = res.plot(group="A2")                                        # option transmise par plot()
    assert "reference A2" in " ".join(a.text or "" for a in fig.layout.annotations)


def test_saisie_par_periode():
    from qualikpi.kpis.tev_bayes import _paires, _repartir
    w = []
    # année répartie à parts égales sur les trimestres non saisis, après déduction du trimestre saisi
    r = _repartir(_paires({"2027": 100, "2027T1": 10}), "Q", True, "prod", w)
    assert r[2027 * 4] == 10 and r[2027 * 4 + 1] == pytest.approx(30) and len(r) == 4 and not w
    # % : même valeur pour chaque sous-période, la plus fine l'emporte
    r = _repartir(_paires(pd.DataFrame({"période": ["2027", "2027Q2"], "valeur": ["20", "50"]})), "M", False, "%", w)
    assert r[2027 * 12] == 20 and r[2027 * 12 + 4] == 50 and len(r) == 12
    assert _repartir(_paires({"2027": 12}), "A", True, "prod", w) == {2027: 12}
    assert _paires({"2027": None, "2028": ""}) == []                   # cases vides ignorées


def test_cohortes_a_venir_et_vues_additionnees(q_niv):
    base = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4")
    assert not (base.table["status"] == "à venir").any()              # sans saisie : rien d'ajouté
    assert len(base.meta["calendar"]) and not base.meta["future"]["active"]
    res = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", future_production={"2027": 400000},
                          improvement={"2027": 50})
    t = res.table
    fut = t[t["status"] == "à venir"]
    assert len(fut) == 8 * t["reference"].nunique()                   # 8 trimestres par défaut
    assert fut[fut["cohort"].str.startswith("2027")]["production"].sum() == pytest.approx(400000)
    assert sum(res.meta["future"]["shares"].values()) == pytest.approx(1)
    a1 = fut[fut["reference"] == "A1"].set_index("cohort")["return_probability"]
    assert a1["2027Q1"] / a1["2028Q1"] == pytest.approx(0.5, rel=0.2)  # -50 % en 2027, rien en 2028
    assert (fut["production_source"].str.startswith("moyenne") == fut["cohort"].str.startswith("2028")).all()
    cal = pd.DataFrame(res.meta["calendar"])
    tot = cal[cal["reference"] == "TOTAL"]
    assert len(tot) == 8 and (tot["returns_future_cohorts"] > 0).all()
    assert (tot["returns_lower"] <= tot["returns"]).all() and (tot["returns"] <= tot["returns_upper"]).all()
    an = pd.DataFrame(res.meta["year_summary"])
    assert {"TOTAL", "A1"} <= set(an["reference"]) and (an.query("year == 2028")["future_cohorts"] > 0).all()
    from qualikpi.presentation import tev_bayes_tableaux
    assert set(tev_bayes_tableaux(res)) == {"par_annee", "calendrier", "calendrier_par_annee", "futur"}
    d = res.to_plotly_dict(group="A1", view="year")
    assert "Vue par année" in " ".join(a.get("text", "") for a in d["layout"]["annotations"])
    json.dumps(d)
    json.dumps(res.to_dict())


def test_unite_annee(q_niv):
    res = q_niv.tev_bayes(by="reference", ref_quarter="2026Q3", unit="A", horizon=5)
    assert any("pas complète" in w for w in res.warnings)
    assert res.table["cohort"].str.fullmatch(r"\d{4}").all() and res.table["cohort"].max() == "2025"


def test_by_deja_dans_les_niveaux_et_cible(q_niv):
    res = q_niv.tev_bayes(by="SCULPTURE_C", ref_quarter="2026Q4")          # SCULPTURE_C est aussi un niveau par défaut
    assert any("déjà le groupe projeté" in w for w in res.warnings)
    assert set(res.table["level"]) <= {"SCULPTURE_C", "CLUSTER_RESULT", "ensemble"}
    tout = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4")
    cible = q_niv.tev_bayes(by="reference", target="B1", ref_quarter="2026Q4")
    assert set(cible.table["reference"]) == {"B1"}
    pd.testing.assert_frame_equal(cible.table.reset_index(drop=True),
                                  tout.table[tout.table["reference"] == "B1"].reset_index(drop=True))
    assert cible.table["level"].iloc[0] == "CLUSTER_RESULT"               # la cascade monte grâce aux autres CAI
    with pytest.raises(ValueError, match="introuvable"):
        q_niv.tev_bayes(by="reference", target="ZZ")
    sans_by = q_niv.tev_bayes(target="B1", ref_quarter="2026Q4")          # target sans by : ignoré, signalé
    assert any("target = B1 ignoré" in w for w in sans_by.warnings) and sans_by.table["level"].iloc[0] == "périmètre"


def test_noms_de_colonnes_de_l_utilisateur(q_niv):
    """Colonnes aux noms Oracle (mapping) : les courbes du groupe choisi s'affichent, tableaux aux noms Oracle."""
    ren_r = {"reference": "CAI", "prod_date": "PROD", "return_date": "RET", "quantity": "ITEM_NB"}
    ren_p = {"reference": "CAI", "prod_date": "PROD", "quantity": "QT"}
    q = QualityKPI(returns=q_niv.tables["returns"].rename(columns=ren_r),
                   production=q_niv.tables["production"].rename(columns=ren_p),
                   mapping={"returns": ren_r, "production": ren_p})
    res = q.tev_bayes(by="CAI", target="A2", ref_quarter="2026Q4")
    assert len(res.to_plotly_dict(group="A2")["data"]) > 10                 # les courbes sont là
    assert len(res.to_plotly_dict(group="A2", view="year")["data"]) > 5
    from qualikpi.presentation import tev_bayes_tableaux
    assert tev_bayes_tableaux(res)["par_annee"].columns[0] == "CAI"


def test_niveau_de_loi_impose(q_niv):
    """law_level : le CAI n'est pas testé, la loi vient du niveau imposé ; p reste celui du CAI."""
    auto = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4").table
    res = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", law_level="CLUSTER_RESULT")
    t = res.table
    assert (t["level"] == "CLUSTER_RESULT").all() and res.params["law_level"] == "CLUSTER_RESULT"
    a1 = t[t["reference"] != "B1"]["level_choice"].iloc[0]
    assert "écarté (niveau imposé : CLUSTER_RESULT)" in a1 and "reference" in a1
    # le niveau de retours reste propre à chaque CAI : B1 toujours au-dessus des A
    assert t[t["reference"] == "B1"]["projected_ppm"].median() > 1.4 * t[t["reference"] != "B1"]["projected_ppm"].median()
    assert not (auto["level"] == "CLUSTER_RESULT").all()
    # niveau imposé refusé (S2 manque de recul pour B1) : remontée au cluster, avec un avertissement
    r2 = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", law_level="SCULPTURE_C")
    b1 = r2.table[r2.table["reference"] == "B1"]
    assert (b1["level"] == "CLUSTER_RESULT").all() and any("niveau imposé SCULPTURE_C refusé" in w for w in r2.warnings)
    # automatique et by lui-même : cascade normale
    for v in (None, "auto", "reference"):
        assert (q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", law_level=v).table["level"]
                .tolist() == auto["level"].tolist())
    with pytest.raises(ValueError):
        q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", law_level="PAYS")


def test_exposition_ventes():
    """exposure="sales" : mêmes calculs avec les ventes comme volumes (ici égales à la production)."""
    d = _jeu_niveaux().tables
    p = d["production"]
    ventes = p.assign(period=p["prod_date"]).drop(columns="prod_date")
    q = QualityKPI(returns=d["returns"], production=p, sales=ventes)
    a = q.tev_bayes(by="reference", ref_quarter="2026Q4").table
    b_res = q.tev_bayes(by="reference", ref_quarter="2026Q4", exposure="sales")
    b = b_res.table
    assert b_res.params["exposure"] == "sales"
    assert a["projected_ppm"].round(6).tolist() == b["projected_ppm"].round(6).tolist()
    assert a["level"].tolist() == b["level"].tolist()
    # ventes seules : le KPI tourne sans la production
    seules = QualityKPI(returns=d["returns"], sales=ventes)
    assert "tev_bayes" in seules.available
    assert not seules.tev_bayes(by="reference", ref_quarter="2026Q4", exposure="sales").table.empty
    with pytest.raises(ValueError):
        seules.tev_bayes(by="reference", ref_quarter="2026Q4")       # production demandée, absente


def test_cohortes_mures_en_couleur(q_niv):
    """show_mature=True : les cohortes mûres ont leur entrée de légende, comme les autres."""
    res = q_niv.tev_bayes(by="reference", target="A1", ref_quarter="2026Q4")
    mures = res.table.loc[res.table["status"] == "mûre", "cohort"].astype(str).tolist()
    assert mures
    def legende(d):
        return {t["name"] for t in d["data"] if t.get("showlegend", True) and t.get("legendgroup") not in ("contexte",)}
    assert not set(mures) & legende(res.to_plotly_dict())
    assert set(mures) <= legende(res.to_plotly_dict(show_mature=True))


def test_suivi_de_l_avancement(q_niv):
    """suivi : une étape par cohorte projetée, jusqu'à total ; rien sans suivi actif."""
    from qualikpi.suivi import signaler, suivi
    etapes = []
    with suivi(lambda fait, total, texte: etapes.append((fait, total, texte))):
        res = q_niv.tev_bayes(by="reference", target="B1", ref_quarter="2026Q4")
    total = etapes[0][1]
    assert total == len(res.table[res.table["status"] != "à venir"])
    assert etapes[-1][:2] == (total, total) and [f for f, _, _ in etapes] == sorted(f for f, _, _ in etapes)
    signaler(1, 2, "hors suivi")                                  # sans suivi : sans effet
    with suivi(lambda *a: 1 / 0):                                  # une erreur du suivi ne casse pas le calcul
        q_niv.tev_bayes(by="reference", target="B1", ref_quarter="2026Q4")


def test_convention_d_age_de_la_tev(q_niv):
    """Comme la TEV : le point à l'âge a compte les retours des âges 0 à a ; horizon = dernier âge compris."""
    res = q_niv.tev_bayes(by="reference", target="A1", ref_quarter="2026Q4", horizon=12)
    t = res.table
    assert (t["horizon"] == 12).all()
    c = next(c for c in res.meta["curves"] if c["cohort"] == t.loc[t["status"] == "mûre", "cohort"].iloc[0])
    assert len(c["median"]) >= 13 and c["median"][0] > 0          # âge 0 : ses propres retours, pas 0
    m = t[t["status"] == "mûre"].iloc[0]
    assert c["median"][12] == pytest.approx(m["projected_ppm"], rel=1e-6)   # valeur à l'horizon = point à l'âge 12


def test_niveaux_ordre_inverse_signale_sans_reordonner():
    """levels dans le désordre : l'ordre saisi est gardé (les données sont souvent un extrait), avec un
    avertissement quand les données montrent l'inversion."""
    d = _jeu_niveaux().tables
    r, p = d["returns"].copy(), d["production"].copy()
    for t in (r, p):                       # ici le « cluster » est plus fin : K1 et K2 dans S1, K3 dans S2
        t["CLUSTER_RESULT"] = t["reference"].map({"A1": "K1", "A2": "K1", "A3": "K2", "B1": "K3"})
    q = QualityKPI(returns=r, production=p)
    inv = q.tev_bayes(by="reference", ref_quarter="2026Q4", levels=["SCULPTURE_C", "CLUSTER_RESULT"])
    assert inv.params["levels"] == ["SCULPTURE_C", "CLUSTER_RESULT"]            # ordre saisi gardé
    assert any("paraît plus fin" in w for w in inv.warnings)
    bon = q.tev_bayes(by="reference", ref_quarter="2026Q4", levels=["CLUSTER_RESULT", "SCULPTURE_C"])
    assert not any("Niveaux :" in w or "n'est pas inclus" in w for w in bon.warnings)


def test_extrait_d_une_sculpture_pas_d_avertissement(q_niv):
    """Une seule sculpture chargée : elle a une valeur, rien à conclure sur l'ordre."""
    d = q_niv.tables
    r = d["returns"][d["returns"]["SCULPTURE_C"] == "S1"]
    p = d["production"][d["production"]["SCULPTURE_C"] == "S1"]
    res = QualityKPI(returns=r, production=p).tev_bayes(by="reference", ref_quarter="2026Q4",
                                                        levels=["SCULPTURE_C", "CLUSTER_RESULT"])
    assert res.params["levels"] == ["SCULPTURE_C", "CLUSTER_RESULT"]
    assert not any("Niveaux" in w or "inclus" in w for w in res.warnings)


def test_niveaux_non_emboites():
    d = _jeu_niveaux().tables
    r, p = d["returns"].copy(), d["production"].copy()
    # A1 et B1 passent dans le cluster K2 : la sculpture de A1 est à cheval sur K1 et K2
    for t in (r, p):
        t.loc[t["reference"].isin(["A1", "B1"]), "CLUSTER_RESULT"] = "K2"
    res = QualityKPI(returns=r, production=p).tev_bayes(by="reference", ref_quarter="2026Q4",
                                                        levels=["SCULPTURE_C", "CLUSTER_RESULT"])
    assert any("n'est pas inclus dans" in w for w in res.warnings)


def test_rien_de_projete_message_clair(q_niv):
    res = q_niv.tev_bayes(by="reference", ref_quarter="2026Q4", min_returns=10**9)
    assert res.meta["headline"].startswith("Aucune projection") and "ppM" not in res.meta["headline"]
    d = res.to_plotly_dict()
    assert not d["data"] and "Aucune projection" in d["layout"]["annotations"][0]["text"]


@pytest.mark.parametrize("vue", [None, "year"])
def test_legende_des_cohortes_projetees(q_niv, vue):
    """Chaque cohorte mise en avant a son entrée de légende sur une trace qui a des points, même sans
    observation (année incomplète, cohorte à venir)."""
    res = q_niv.tev_bayes(by="reference", target="A1", ref_quarter="2026Q4", future_periods=4)
    d = res.to_plotly_dict(**({"view": vue} if vue else {}))
    legende = [t for t in d["data"] if t.get("showlegend", True) and t.get("legendgroup") not in ("contexte", None)
               and t.get("name") not in ("niveau habituel",)]
    groupes = {t["legendgroup"] for t in d["data"] if t.get("legendgroup") not in ("contexte", None)}
    assert all(len(t["x"]) for t in legende)                       # pas d'entrée sur une trace vide
    noms = {t["name"] for t in legende}
    assert {g for g in groupes if g != "niveau habituel"} <= noms | {"niveau habituel"}



def test_intervalle_moyenne_en_option(q_niv):
    """interval="moyenne" : l'ancien intervalle (plus étroit), même médiane à peu près."""
    a = q_niv.tev_bayes(by="reference", target="A1", ref_quarter="2026Q4").table
    b = q_niv.tev_bayes(by="reference", target="A1", ref_quarter="2026Q4", interval="moyenne").table
    p = a["status"] == "projetée"
    larg_a = (a.loc[p, "upper_ppm"] - a.loc[p, "lower_ppm"]).median()
    larg_b = (b.loc[p, "upper_ppm"] - b.loc[p, "lower_ppm"]).median()
    assert larg_a > larg_b
    assert np.allclose(a.loc[p, "projected_ppm"], b.loc[p, "projected_ppm"], rtol=0.05)
    with pytest.raises(ValueError):
        q_niv.tev_bayes(by="reference", target="A1", ref_quarter="2026Q4", interval="autre")
