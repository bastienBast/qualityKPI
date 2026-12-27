"""KPI ``tev_bayes`` : projection TEV bayésienne des retours encore à venir, avec intervalles et repli.

S'ajoute aux projections existantes (``chain_ladder``, ``maturity_projection``) sans les modifier.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .._utils import as_list, qty
from ..bayes.rapide import Cohorte, ajuster_weibull_commun, prior_beta, projeter_rapide
from ..bayes.tev_model import weibull_cdf
from ..registry import AS_OF, kpi
from ..result import KPIResult
from ._stats import fr, ref_month
from .analyses import CATEGORY, REF_QUARTER
from .rates import _exposure_frame, _resolve_ref

METHODES = ("rapide", "mcmc")


def _index(dates: pd.Series, unit: str) -> pd.Series:
    if unit == "Q":
        return dates.dt.year * 4 + dates.dt.quarter - 1
    return dates.dt.year * 12 + dates.dt.month - 1


def _libelle(idx: int, unit: str) -> str:
    if unit == "Q":
        return str(pd.Period(year=int(idx) // 4, quarter=int(idx) % 4 + 1, freq="Q"))
    return f"{int(idx) // 12}-{int(idx) % 12 + 1:02d}"


def _mcmc_cohorte(c: Cohorte, horizon, weib, prior, confidence, draws, tune, chains, seed, seule=True):
    """MCMC d'une cohorte (TEVModel), puis repli : forme / échelle du groupe, puis Bayes empirique (None).

    ``seule=False`` : la cohorte est trop jeune pour estimer sa propre loi de délai, on passe directement au
    niveau du groupe."""
    from ..bayes.tev_model import TEVModel
    essais = [] if seule else ["cohorte : trop jeune pour sa propre loi de délai"]
    for niveau, priors in ((("cohorte", None),) if seule else ()) + (
                          ("groupe", {"shape": weib["shape"], "scale": weib["scale"],
                                       "return_probability": ("Beta", {"alpha": prior["alpha"],
                                                                       "beta": prior["beta"]})}),):
        try:
            m = TEVModel(c.counts, c.n, c.hindsight).fit(priors=priors, draws=draws, tune=tune, chains=chains,
                                                         random_seed=seed)
        except Exception as exc:                                  # échantillonnage impossible
            essais.append(f"{niveau} : échec ({type(exc).__name__})")
            continue
        s = m.summary(horizon, confidence)
        diag = f"R-hat {s['r_hat']:.3f}, ESS {s['ess']:.0f}, divergences {s['divergences']}"
        if s["ok"]:
            p = m.traces["return_probability"]
            a = (1 - confidence) / 2
            pred = m.predict(np.arange(horizon + 1), factor=1e6, cumulated=True)
            lo, med, hi = np.quantile(pred, [a, 0.5, 1 - a], axis=0)
            s.update({"return_probability_lower": float(np.quantile(p, a)),
                      "return_probability_upper": float(np.quantile(p, 1 - a)),
                      "courbe": {"median": med.round(3).tolist(), "lower": lo.round(3).tolist(),
                                 "upper": hi.round(3).tolist()}})
            methode = "mcmc" if niveau == "cohorte" else "mcmc (forme et échelle du groupe)"
            return s, methode, niveau, "; ".join(essais + [f"{niveau} : convergé ({diag})"])
        essais.append(f"{niveau} : non convergé ({diag})")
    return None, None, None, "; ".join(essais)


@kpi(
    "tev_bayes",
    label="Projection TEV bayésienne (retours encore à venir)",
    description="Projette le ppM cumulé de chaque cohorte de fabrication à un âge donné avec le modèle TEV "
                "bayésien (proportion de pneus qui reviendront × délai de retour Weibull, censure des pneus pas "
                "encore revenus), avec un intervalle de confiance. Méthode rapide par défaut (Bayes empirique : "
                "forme et échelle communes au groupe, cohortes récentes ramenées vers le groupe) ; méthode MCMC "
                "(TEVModel de bibeye) au choix, avec repli automatique si l'ajustement ne converge pas.",
    requires=("returns", "production"), category=CATEGORY,
    params={
        "by": {"type": ["string", "array", "null"], "default": None,
               "description": "Groupes projetés séparément (ex. CAI, sculpture). Défaut : tout le périmètre."},
        "unit": {"type": "string", "enum": ["Q", "M"], "default": "Q",
                 "description": "Unité des cohortes et des âges : trimestre (Q) ou mois (M)."},
        "horizon": {"type": "integer", "default": 20, "description": "Âge projeté, dans l'unité choisie."},
        "method": {"type": "string", "enum": list(METHODES), "default": "rapide",
                   "description": "rapide (Bayes empirique, sans MCMC) ou mcmc (TEVModel, PyMC requis)."},
        "confidence": {"type": "number", "default": 0.95, "description": "Niveau de l'intervalle."},
        "min_returns": {"type": "integer", "default": 20,
                        "description": "Retours minimum d'un groupe pour estimer sa propre loi de délai ; "
                                       "en dessous, la loi de l'ensemble est utilisée."},
        "dispersion_min": {"type": "number", "default": 0.3,
                           "description": "Écart relatif minimal supposé entre cohortes : limite le rapprochement "
                                          "d'une cohorte récente vers le niveau du groupe."},
        "band_min": {"type": "number", "default": 0.1,
                     "description": "Largeur relative minimale de la variabilité habituelle entre cohortes (haut "
                                    "du niveau habituel)."},
        "mcmc_maturity_min": {"type": "number", "default": 0.5,
                              "description": "MCMC : part minimale des retours déjà vue (loi du groupe) pour "
                                             "ajuster une cohorte seule ; en dessous, forme et échelle du groupe."},
        "draws": {"type": "integer", "default": 1000, "description": "MCMC : tirages par chaîne."},
        "tune": {"type": "integer", "default": 1000, "description": "MCMC : itérations de chauffe par chaîne."},
        "chains": {"type": "integer", "default": 4, "description": "MCMC : nombre de chaînes."},
        "seed": {"type": "integer", "default": 0},
        "ref_quarter": REF_QUARTER,
        "as_of": AS_OF,
    },
)
def tev_bayes(returns, production, by=None, unit="Q", horizon=20, method="rapide", confidence=0.95,
              min_returns=20, dispersion_min=0.3, band_min=0.1, mcmc_maturity_min=0.5, draws=1000, tune=1000, chains=4, seed=0, ref_quarter=None,
              as_of=None) -> KPIResult:
    """Projection TEV bayésienne : quel ppM chaque cohorte de fabrication atteindra-t-elle à ``horizon`` ?

    Ce que le KPI regarde
        Triangle cohorte de fabrication × âge (dans l'unité ``unit``) : retours de chaque cohorte à chaque âge,
        observés jusqu'à la période de référence, et production de la cohorte. Modèle (repris du TEVModel de
        bibeye) : une proportion ``p`` des pneus reviendra un jour, avec un délai de retour Weibull ; les pneus
        pas encore revenus sont censurés. Projection : retours observés + n · p · (F(horizon) − F(recul)).

        - ``method="rapide"`` (défaut) : forme et échelle Weibull communes aux cohortes du groupe (maximum de
          vraisemblance, incertitude par la courbure) ; ``p`` de chaque cohorte avec un prior bêta estimé sur les
          cohortes avancées du groupe (une cohorte récente est ramenée vers le groupe, une cohorte avancée garde sa
          valeur) ; loi a posteriori exacte sur une grille. Pas d'échantillonnage, donc pas de non-convergence.
        - ``method="mcmc"`` : TEVModel par cohorte (PyMC). Non-convergence (R-hat, ESS, divergences) : nouvel
          essai avec la forme et l'échelle du groupe fixées et ``p`` tiré vers le groupe ; puis repli sur la
          méthode rapide. Une cohorte trop jeune (moins de ``mcmc_maturity_min`` des retours déjà vus) passe
          directement au niveau du groupe : seule, sa loi de délai n'est pas identifiable. Colonne ``method`` :
          méthode réellement utilisée ; ``convergence`` : journal des essais (R-hat, ESS, divergences).
        - Groupe avec moins de ``min_returns`` retours : loi de délai de l'ensemble du périmètre (``level``).

        L'intervalle (``confidence``) reprend l'incertitude sur la loi de délai et sur ``p``. Niveau habituel :
        ppM à ``horizon`` d'une cohorte typique du groupe (``p`` moyen des cohortes avancées × F(horizon)) ; haut
        du niveau habituel
        (``reference_upper_ppm``) : quantile ``confidence`` de la variabilité entre cohortes du groupe (au moins
        ``band_min`` en relatif). La comparaison porte sur le taux sous-jacent de la cohorte (``rate_ppm`` =
        p × F(horizon), avec son intervalle), qui tient compte de l'aléa des retours déjà observés :
        ``above_reference`` = cohorte en cours dont le taux dépasse le haut du niveau habituel et dont la borne
        basse dépasse le niveau habituel ; ``finished_above`` : même règle pour une cohorte mûre.
        L'intervalle de ``projected_ppm`` porte, lui, sur les retours encore à venir (les retours déjà observés
        sont des faits), comme dans le TEVModel.

    Entrées
        - ``returns`` : ``return_date``, ``prod_date``, ``quantity`` (+ colonnes de ``by``).
        - ``production`` : ``prod_date``, ``quantity`` (+ colonnes de ``by``).

    Sortie (``table``, une ligne par groupe × cohorte)
        ``cohort``, ``production``, ``age_observed``, ``observed_returns``, ``observed_ppm``, ``projected_ppm``,
        ``lower_ppm`` / ``upper_ppm``, ``maturity_pct``, ``return_probability`` (+ ``_lower`` / ``_upper``),
        ``rate_ppm`` (+ ``rate_lower_ppm`` / ``rate_upper_ppm``),
        ``shape``, ``scale``, ``reference_ppm``, ``reference_upper_ppm``, ``method``, ``level``, ``convergence``, ``status``, ``above_reference``,
        ``finished_above``. ``value`` = nombre de cohortes nettement au-dessus. ``meta`` : ``reference_ppm``,
        ``curves`` (ppM cumulé par âge avec intervalle), ``weibull``, ``prior``, ``methods``, ``headline``.
    """
    if method not in METHODES:
        raise ValueError(f"tev_bayes : method doit valoir {' ou '.join(METHODES)}.")
    if unit not in ("Q", "M"):
        raise ValueError("tev_bayes : unit doit valoir 'Q' (trimestre) ou 'M' (mois).")
    if "prod_date" not in returns.columns:
        raise KeyError("tev_bayes : colonne 'prod_date' requise dans returns.")
    if not 0 < confidence < 1:
        raise ValueError("tev_bayes : confidence doit être entre 0 et 1.")
    by = as_list(by)
    for c in by:
        if c not in returns.columns or c not in production.columns:
            raise KeyError(f"tev_bayes : colonne '{c}' absente de returns ou de production.")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    ref_idx = ref.year * 4 + ref.quarter - 1 if unit == "Q" else ref_month(ref)
    nom_unite = "trimestres" if unit == "Q" else "mois"

    exp, _ = _exposure_frame("production", None, production, "tev_bayes")
    exp = exp.assign(_c=_index(exp["_date"], unit))
    vol = exp[exp["_c"] <= ref_idx].groupby(by + ["_c"])["_qty"].sum()
    vol = vol[vol > 0]
    r = returns.dropna(subset=["return_date", "prod_date"])
    r = r.assign(_c=_index(r["prod_date"], unit), _q=qty(r))
    r = r.assign(_a=_index(r["return_date"], unit) - r["_c"])
    r = r[(_index(r["return_date"], unit) <= ref_idx) & (r["_a"] >= 0)]
    comptes = r.groupby(by + ["_c", "_a"])["_q"].sum()
    if vol.empty:
        raise ValueError("tev_bayes : aucune cohorte avec de la production avant la période de référence.")

    # cohortes par groupe
    groupes: dict[tuple, list[Cohorte]] = {}
    for cle, n in vol.items():
        cle = cle if isinstance(cle, tuple) else (cle,)
        g, c = cle[:-1], int(cle[-1])
        h = ref_idx - c + 1
        counts = np.zeros(h)
        try:
            sous = comptes.loc[cle] if by else comptes.loc[c]
        except KeyError:
            sous = pd.Series(dtype=float)
        for a, v in sous.items():
            if 0 <= int(a) < h:
                counts[int(a)] = v
        groupes.setdefault(g, []).append(Cohorte(_libelle(c, unit), counts, float(n), h))

    toutes = [c for cs in groupes.values() for c in cs]
    weib_ensemble = None
    lignes, courbes, warnings = [], [], []
    infos_weib, infos_prior, references, cv_groupes, niveaux, fh_groupes = {}, {}, {}, {}, {}, {}
    for g, cohortes in groupes.items():
        etiquette = " / ".join(str(x) for x in g) if g else "périmètre"
        weib, niveau = ajuster_weibull_commun(cohortes, min_returns), ("groupe" if by else "périmètre")
        if weib is None:
            if weib_ensemble is None:
                weib_ensemble = ajuster_weibull_commun(toutes, min_returns) or {}
            weib, niveau = (weib_ensemble or None), "ensemble"
            if by:
                warnings.append(f"{etiquette} : trop peu de retours pour sa propre loi de délai, loi de "
                                f"l'ensemble utilisée.")
        if not weib:
            warnings.append(f"{etiquette} : projection impossible (moins de {min_returns} retours ou recul "
                            f"insuffisant).")
            for c in cohortes:
                lignes.append({**dict(zip(by, g)), "cohort": c.nom, "production": c.n, "age_observed": c.hindsight,
                               "observed_returns": c.retours, "method": "aucune", "level": "—",
                               "convergence": "données insuffisantes"})
            continue
        prior = prior_beta(cohortes, weib["shape"], weib["scale"], dispersion_min=dispersion_min)
        infos_weib[etiquette] = {"shape": weib["shape"], "scale": weib["scale"], "level": niveau,
                                 "uncertainty": weib["statut"]}
        infos_prior[etiquette] = {k: prior[k] for k in ("alpha", "beta", "mean", "force", "cohortes_avancees",
                                                         "cv_entre_cohortes")}
        cv = prior["cv_entre_cohortes"]
        cv_groupes[g] = max(cv if cv is not None else dispersion_min, band_min)
        fh_groupes[g] = float(weibull_cdf(float(horizon), weib["scale"], weib["shape"]))
        niveaux[g] = prior["mean"] * fh_groupes[g] * 1e6
        rapides = projeter_rapide(cohortes, horizon, weib, prior, confidence, seed=seed)
        for c, s in zip(cohortes, rapides):
            mure = c.hindsight >= horizon
            methode, niv, conv = "bayes empirique", niveau, (
                "sans échantillonnage" if weib["cov"] is not None else weib["statut"])
            if mure:
                methode, conv = "observé", "—"
            elif method == "mcmc":
                seule = float(weibull_cdf(float(c.hindsight), weib["scale"], weib["shape"])) >= mcmc_maturity_min
                res, m_mcmc, niv_mcmc, journal = _mcmc_cohorte(c, horizon, weib, prior, confidence, draws, tune,
                                                               chains, seed, seule=seule)
                if res is not None:
                    s, methode, niv, conv = res, m_mcmc, niv_mcmc, journal
                else:
                    methode, conv = "bayes empirique (repli)", journal
            obs_h = min(c.hindsight, horizon)
            obs = float(np.asarray(c.counts)[:obs_h].sum())
            lignes.append({
                **dict(zip(by, g)), "cohort": c.nom, "production": c.n, "age_observed": c.hindsight,
                "observed_returns": obs, "observed_ppm": obs / c.n * 1e6,
                "projected_ppm": s["ppm_median"], "lower_ppm": s["ppm_lower"], "upper_ppm": s["ppm_upper"],
                "return_probability": s["return_probability"],
                "return_probability_lower": s.get("return_probability_lower"),
                "return_probability_upper": s.get("return_probability_upper"),
                "shape": s["shape"], "scale": s["scale"], "method": methode, "level": niv, "convergence": conv,
                "status": "mûre" if mure else "projetée",
            })
            courbes.append({**{str(k): str(v) for k, v in zip(by, g)}, "cohort": c.nom, **s["courbe"]})

    t = pd.DataFrame(lignes)
    for col in ("observed_ppm", "projected_ppm", "lower_ppm", "upper_ppm", "return_probability",
                "return_probability_lower", "return_probability_upper", "shape", "scale"):
        if col not in t.columns:
            t[col] = np.nan
        t[col] = pd.to_numeric(t[col], errors="coerce")
    if "status" not in t.columns:
        t["status"] = "non projetée"
    t["status"] = t["status"].fillna("non projetée")
    with np.errstate(divide="ignore", invalid="ignore"):
        t["maturity_pct"] = np.where(t["projected_ppm"] > 0, t["observed_ppm"] / t["projected_ppm"] * 100, np.nan)

    # niveau habituel par groupe : médiane des cohortes mûres (à défaut, des plus avancées)
    from scipy.stats import norm
    z = float(norm.ppf(0.5 + confidence / 2))
    t["reference_ppm"] = np.nan
    t["reference_upper_ppm"] = np.nan
    for g, sous in (t.groupby(by, sort=False) if by else [((), t)]):
        g = g if isinstance(g, tuple) else (g,)
        ref_ppm = float(niveaux.get(g, np.nan))
        t.loc[sous.index, "reference_ppm"] = ref_ppm
        t.loc[sous.index, "reference_upper_ppm"] = ref_ppm * (1 + z * cv_groupes.get(g, dispersion_min))
        references[" / ".join(str(x) for x in g) if by else "périmètre"] = ref_ppm
    # comparaison sur le taux sous-jacent (p × F(horizon)) : l'aléa des retours déjà observés est pris en compte
    fh = pd.Series([fh_groupes.get(tuple(k) if by else (), np.nan) for k in
                    (t[by].itertuples(index=False) if by else [()] * len(t))], index=t.index) * 1e6
    t["rate_ppm"] = t["return_probability"] * fh
    t["rate_lower_ppm"] = t["return_probability_lower"] * fh
    t["rate_upper_ppm"] = t["return_probability_upper"] * fh
    au_dessus = (t["rate_ppm"] > t["reference_upper_ppm"]) & (t["rate_lower_ppm"] > t["reference_ppm"])
    t["above_reference"] = au_dessus & (t["status"] == "projetée")
    t["finished_above"] = au_dessus & (t["status"] == "mûre")
    cols = by + ["cohort", "production", "age_observed", "observed_returns", "observed_ppm", "projected_ppm",
                 "lower_ppm", "upper_ppm", "maturity_pct", "return_probability", "return_probability_lower",
                 "return_probability_upper", "rate_ppm", "rate_lower_ppm", "rate_upper_ppm", "shape", "scale",
                 "reference_ppm", "reference_upper_ppm", "method", "level", "convergence",
                 "status", "above_reference", "finished_above"]
    t = t[cols]

    above = t[t["above_reference"]]
    methodes = t["method"].value_counts().to_dict()
    pct = int(round(confidence * 100))
    if len(above):
        lst = ", ".join(f"{' / '.join(str(x) for x in row[:-2])} {row[-2]} ({fr(row[-1], 0)} ppM)".strip()
                        for row in above[by + ["cohort", "projected_ppm"]].head(4).itertuples(index=False))
        head = (f"{len(above)} cohorte(s) en cours ont un taux de retour nettement au-dessus du niveau habituel "
                f"(au-delà de la variabilité habituelle entre cohortes, intervalle {pct} %) ; ppM projeté à "
                f"{horizon} {nom_unite} : {lst}{'…' if len(above) > 4 else ''}.")
    else:
        ref_txt = fr(next(iter(references.values()), float("nan")), 0) if len(references) == 1 else "par groupe"
        head = (f"Aucune cohorte en cours ne se projette nettement au-dessus du niveau habituel ({ref_txt} ppM à "
                f"{horizon} {nom_unite}).")
    replis = int(sum(v for k, v in methodes.items() if "repli" in k or "groupe" in k))
    if replis:
        head += f" {replis} projection(s) par méthode de repli (voir la colonne method)."
    reference = next(iter(references.values())) if len(references) == 1 else None
    return KPIResult(
        "tev_bayes", t, float(len(above)), "cohortes",
        f"Projection TEV bayésienne à {horizon} {nom_unite} — réf. {ref}", "",
        dict(by=by or None, unit=unit, horizon=horizon, method=method, confidence=confidence,
             min_returns=min_returns, dispersion_min=dispersion_min, band_min=band_min,
             mcmc_maturity_min=mcmc_maturity_min, ref_quarter=str(ref)),
        meta={"reference_ppm": reference if reference is not None else references, "curves": courbes,
              "weibull": infos_weib, "prior": infos_prior, "methods": methodes, "unit": unit,
              "confidence": confidence, "above": above["cohort"].tolist(), "headline": head},
        plot_defaults={"kind": "tev_bayes", "reference_ppm": reference, "horizon": horizon, "unit": unit,
                       "confidence": confidence, "by": by},
        warnings=warnings)
