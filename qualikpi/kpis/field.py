"""KPI « terrain » : délai de détection, exposition latente, cohortes et projection à maturité."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .._utils import (add_period, as_list, as_of_date, drop_total, first_x, keys, months_between, qty,
                      safe_div)
from ..registry import AS_OF, BY, PERIOD, kpi
from ..result import KPIResult


# --------------------------------------------------------------------------- Weibull
def weibull_cdf(t, shape: float, scale: float):
    t = np.clip(np.asarray(t, dtype=float), 0, None)
    return 1.0 - np.exp(-((t / scale) ** shape))


def fit_weibull(times: pd.Series) -> tuple[float, float] | None:
    """Ajuste une loi de Weibull (shape, scale) sur des délais > 0. None si trop peu de points."""
    t = pd.to_numeric(times, errors="coerce").dropna()
    t = t[t > 0]
    if len(t) < 5:
        return None
    from scipy.stats import weibull_min
    shape, _, scale = weibull_min.fit(t.to_numpy(), floc=0)
    return float(shape), float(scale)


def _time_to_return_months(returns: pd.DataFrame) -> pd.Series:
    m = months_between(returns["prod_date"], returns["return_date"])
    return m.clip(lower=0) + 0.5 / 30.4375  # évite les zéros (retour le jour même)


# --------------------------------------------------------------------------- délai de détection
@kpi(
    "detection_delay",
    label="Délai de détection",
    description="Temps entre la fabrication d'un lot et sa détection (n-ième retour ou date d'alerte). "
                "Mesure la vigilance du système qualité.",
    requires=("returns",),
    optional=("production",),
    category="Réactivité",
    params={
        "by": BY, "period": PERIOD,
        "level": {"type": "string", "default": "lot_id", "description": "Granularité détectée (lot_id, machine...)."},
        "min_returns": {"type": "integer", "default": 1,
                        "description": "Nombre de retours à partir duquel un lot est considéré détecté."},
        "detail": {"type": "boolean", "default": False, "description": "Retourner le détail par lot."},
    },
)
def detection_delay(returns: pd.DataFrame, production: pd.DataFrame | None = None, by=None,
                    period: str | None = None, level: str = "lot_id", min_returns: int = 1,
                    detail: bool = False) -> KPIResult:
    by = as_list(by)
    if level not in returns.columns:
        raise KeyError(f"detection_delay : colonne '{level}' requise dans returns.")
    r = returns[returns[level].notna()].copy()
    r["_det"] = r["detection_date"].fillna(r["return_date"]) if "detection_date" in r else r["return_date"]
    r["_q"] = qty(r)

    if "prod_date" in r.columns and r["prod_date"].notna().any():
        prod = r.groupby(level)["prod_date"].min()
    elif production is not None and level in production.columns:
        prod = production.groupby(level)["prod_date"].min()
    else:
        raise KeyError("detection_delay : il faut 'prod_date' dans returns ou une table production avec le même niveau.")

    r = r.sort_values("_det")
    r["_cum"] = r.groupby(level)["_q"].cumsum()
    hit = r[r["_cum"] >= min_returns].groupby(level).first()
    lots = pd.DataFrame({"detection_date": hit["_det"]})
    lots["prod_date"] = prod.reindex(lots.index)
    for c in by:
        lots[c] = hit[c] if c in hit.columns else np.nan
    lots["delay_days"] = (lots["detection_date"] - lots["prod_date"]).dt.days
    lots = lots.reset_index()

    if detail:
        t = lots
    else:
        lt, k = keys(add_period(lots, "prod_date", period), by + (["period"] if period else []))
        t = lt.groupby(k, dropna=False)["delay_days"].agg(
            n_detected="count", median_days="median", mean_days="mean",
            p90_days=lambda s: s.quantile(0.9)).reset_index()
        t = drop_total(t)
    value = float(lots["delay_days"].median()) if len(lots) else None
    plot = ({"kind": "line", "x": "period", "y": "median_days", "color": first_x(by)} if period and not detail
            else {"kind": "bar", "x": first_x(by), "y": "median_days"} if by and not detail
            else {"kind": "scatter", "x": "prod_date", "y": "delay_days"} if detail else {"kind": "table"})
    return KPIResult("detection_delay", t, value, "jours", "Délai de détection (médiane)", "",
                     dict(by=by, period=period, level=level, min_returns=min_returns), plot_defaults=plot)


# --------------------------------------------------------------------------- exposition latente
@kpi(
    "latent_exposure",
    label="Exposition latente",
    description="Unités encore sur le terrain issues des mêmes lots / étapes / machines que des retours "
                "constatés, et retours futurs attendus (projection Weibull si fournie).",
    requires=("returns", "production"),
    category="Risque",
    params={
        "level": {"type": ["string", "array"], "items": {"type": "string"}, "default": "lot_id",
                  "description": "Niveau de suspicion, ex. 'lot_id' ou ['site','machine']."},
        "min_returns": {"type": "integer", "default": 2, "description": "Retours minimum pour qu'un groupe soit suspect."},
        "alpha": {"type": "number", "default": 0.01,
                  "description": "Seuil du test de Poisson (excès de retours vs taux global)."},
        "min_ppm": {"type": ["number", "null"], "description": "PPM projeté minimum pour qu'un groupe soit suspect."},
        "unit_cost": {"type": ["number", "null"], "description": "Coût moyen d'un retour pour estimer le coût à risque."},
        "only_suspect": {"type": "boolean", "default": True},
        "weibull": {"type": ["string", "null"], "enum": ["auto", None],
                    "description": "'auto' = projection Weibull des retours futurs (recommandé)."},
        "maturity_quarters": {"type": ["integer", "string", "null"], "default": 12,
                              "description": "Horizon de maturité en trimestres, ou 'auto' : âge auquel 90 % des "
                                             "retours sont arrivés (mesuré sur les données)."},
        "maturity_share": {"type": "number", "default": 0.9,
                           "description": "Avec maturity_quarters='auto' : part des retours arrivés qui définit la "
                                          "maturité (0.9 = 90 %)."},
        "as_of": AS_OF,
    },
)
def latent_exposure(returns: pd.DataFrame, production: pd.DataFrame, level="lot_id", min_returns: int = 2,
                    alpha: float = 0.01, min_ppm: float | None = None, weibull: dict | tuple | str | None = None,
                    maturity_quarters=12, maturity_share: float = 0.9, unit_cost: float | None = None,
                    only_suspect: bool = True, as_of=None) -> KPIResult:
    """Exposition latente.

    1. Pour chaque groupe (``level``), on compare les retours observés aux retours attendus avec le taux
       global (ajusté de l'âge des pièces si Weibull) ; un groupe est *suspect* si l'excès est
       statistiquement significatif (test de Poisson, ``alpha``) et ``returned >= min_returns``.
    2. Pour les groupes suspects : unités encore sur le terrain et retours futurs attendus.
       Avec Weibull, chaque ligne de production est vieillie individuellement (âges mélangés gérés).
    """
    from scipy.stats import poisson

    level = as_list(level)
    for df, name in ((returns, "returns"), (production, "production")):
        miss = [c for c in level if c not in df.columns]
        if miss:
            raise KeyError(f"latent_exposure : colonnes {miss} absentes de {name}.")
    ref = as_of_date(returns["return_date"], as_of=as_of)
    from ..maturite import resoudre_maturite

    mat_q, mat_info, mat_avert = resoudre_maturite(maturity_quarters, returns, pd.Period(ref, "Q"),
                                                   part=maturity_share)
    maturity = mat_q * 3                       # les délais Weibull sont exprimés en mois
    if isinstance(weibull, str):
        if weibull != "auto":
            raise ValueError("weibull doit être 'auto', un dict {'shape','scale'} ou un tuple (shape, scale).")
        weibull = maturity_projection(returns, production, maturity_quarters=mat_q, as_of=ref).meta["weibull"]

    p = production.assign(_q=qty(production))
    p["_age"] = months_between(p["prod_date"], ref).clip(lower=0)
    if weibull:
        shape, scale = (weibull["shape"], weibull["scale"]) if isinstance(weibull, dict) else weibull
        f_mat = float(weibull_cdf(maturity, shape, scale)) if maturity else 1.0
        p["_compl"] = np.minimum(weibull_cdf(np.minimum(p["_age"], maturity or np.inf), shape, scale) / f_mat, 1)
        method = "weibull"
    else:
        p["_compl"] = 1.0
        method = "taux observé prolongé (passer weibull='auto' pour une vraie projection)"
    p["_eq"] = p["_q"] * p["_compl"]          # unités « équivalent maturité » déjà écoulées
    p["_rem"] = p["_q"] * (1 - p["_compl"])   # part de vie restant à courir

    g = p.groupby(level, dropna=False).agg(produced=("_q", "sum"), eq_units=("_eq", "sum"),
                                           remaining_units=("_rem", "sum"),
                                           median_prod_date=("prod_date", "median"))
    rr = returns.assign(_q=qty(returns)).groupby(level, dropna=False)["_q"].sum().rename("returned")
    t = g.join(rr, how="left").fillna({"returned": 0}).reset_index()
    warnings = list(mat_avert)
    orphan = float(rr.sum() - t["returned"].sum())
    if orphan > 0:
        warnings.append(f"{orphan:.0f} retours non rattachés à un groupe de production "
                        f"(niveau {level} inconnu ou absent de la table production) : exclus.")

    global_rate = t["returned"].sum() / t["eq_units"].sum() if t["eq_units"].sum() else 0.0
    t["expected_to_date"] = t["eq_units"] * global_rate
    t["ratio_vs_expected"] = safe_div(t["returned"], t["expected_to_date"])
    t["p_value_high"] = poisson.sf(t["returned"] - 1, t["expected_to_date"].clip(lower=1e-9))
    t["obs_ppm"] = safe_div(t["returned"], t["produced"]) * 1e6
    t["projected_ppm"] = safe_div(t["returned"], t["eq_units"]) * 1e6
    t["completion_pct"] = safe_div(t["eq_units"], t["produced"]) * 100
    t["low_confidence"] = t["completion_pct"] < 20
    t["suspect"] = (t["returned"] >= min_returns) & (t["p_value_high"] < alpha)
    if min_ppm is not None:
        t["suspect"] &= t["projected_ppm"] >= min_ppm
    t["in_field"] = (t["produced"] - t["returned"]).clip(lower=0)
    if weibull:
        t["expected_future_returns"] = t["remaining_units"] * t["projected_ppm"].fillna(0) / 1e6
    else:
        t["expected_future_returns"] = t["in_field"] * t["obs_ppm"].fillna(0) / 1e6
    # part des retours futurs attribuable à l'excès (au-delà du taux normal)
    t["excess_future_returns"] = (t["expected_future_returns"] *
                                  (1 - 1 / t["ratio_vs_expected"].where(t["ratio_vs_expected"] > 1, 1))).fillna(0)
    if unit_cost:
        t["cost_at_risk"] = t["expected_future_returns"] * unit_cost
    t = t.drop(columns=["eq_units", "remaining_units"])

    sus = t[t["suspect"]]
    out = (sus if only_suspect else t).sort_values(["suspect", "expected_future_returns"],
                                                   ascending=False).reset_index(drop=True)
    meta = {"method": method, "maturity_quarters": mat_q, "maturity": mat_info,
            "global_projected_ppm": float(global_rate * 1e6), "n_groups": int(len(t)),
            "n_suspect_groups": int(len(sus)),
            "expected_future_returns_total": float(sus["expected_future_returns"].sum()),
            "excess_future_returns_total": float(sus["excess_future_returns"].sum()),
            "as_of": str(ref.date())}
    if weibull:
        meta["weibull"] = {"shape": shape, "scale": scale}
    if unit_cost:
        meta["cost_at_risk_total"] = float(sus["cost_at_risk"].sum())
    if len(level) == 1:
        plot = {"kind": "bar", "x": level[0], "y": "expected_future_returns"}
    else:
        out = out.assign(group=out[level].astype(str).agg(" / ".join, axis=1)) if len(out) else out
        plot = {"kind": "bar", "x": "group", "y": "expected_future_returns"}
    return KPIResult("latent_exposure", out, float(sus["in_field"].sum()), "unités", "Exposition latente",
                     latent_exposure.__doc__ or "",
                     dict(level=level, min_returns=min_returns, alpha=alpha, min_ppm=min_ppm,
                          maturity_quarters=maturity_quarters),
                     meta=meta, plot_defaults=plot, warnings=warnings)


# --------------------------------------------------------------------------- cohortes
@kpi(
    "cohort_curves",
    label="Courbes de retour par cohorte",
    description="PPM cumulé selon l'âge (trimestres depuis la fabrication) pour chaque cohorte de production. "
                "Une cohorte récente qui monte plus vite que les anciennes = dérive précoce.",
    requires=("returns", "production"),
    category="Risque",
    params={"by": BY,
            "cohort_freq": {"type": "string", "default": "Q", "description": "Taille des cohortes ('M', 'Q', 'Y')."},
            "max_age": {"type": ["integer", "null"], "description": "Âge maximum affiché (trimestres)."},
            "last_n_cohorts": {"type": ["integer", "null"], "description": "Ne garder que les N dernières cohortes."},
            "as_of": AS_OF},
)
def cohort_curves(returns: pd.DataFrame, production: pd.DataFrame, by=None, cohort_freq: str = "Q",
                  max_age: int | None = None, last_n_cohorts: int | None = None, as_of=None) -> KPIResult:
    if "prod_date" not in returns.columns:
        raise KeyError("cohort_curves : colonne 'prod_date' requise dans returns.")
    by = as_list(by)
    ref = as_of_date(returns["return_date"], as_of=as_of)
    r = add_period(returns.dropna(subset=["prod_date"]), "prod_date", cohort_freq, "cohort")
    p = add_period(production, "prod_date", cohort_freq, "cohort")
    r, k = keys(r, by + ["cohort"])
    p, _ = keys(p, by + ["cohort"])
    from ..maturite import _age_trimestres

    r["age"] = _age_trimestres(r["prod_date"], r["return_date"]).clip(lower=0).astype(int)
    prod = p.assign(_q=qty(p)).groupby(k, dropna=False)["_q"].sum().rename("produced").reset_index()
    if last_n_cohorts:
        keep = sorted(prod["cohort"].unique())[-last_n_cohorts:]
        prod = prod[prod["cohort"].isin(keep)]
    prod["max_age"] = _age_trimestres(prod["cohort"], pd.Series(ref, index=prod.index)).astype(int).clip(lower=0)
    if max_age is not None:
        prod["max_age"] = prod["max_age"].clip(upper=max_age)
    grid = prod.loc[prod.index.repeat(prod["max_age"] + 1)].copy()
    grid["age"] = grid.groupby(k, dropna=False).cumcount()
    cnt = r.assign(_q=qty(r)).groupby(k + ["age"], dropna=False)["_q"].sum().rename("returns").reset_index()
    t = grid.merge(cnt, on=k + ["age"], how="left").fillna({"returns": 0})
    t = t.sort_values(k + ["age"])
    t["cum_returns"] = t.groupby(k, dropna=False)["returns"].cumsum()
    t["cum_ppm"] = safe_div(t["cum_returns"], t["produced"]) * 1e6
    t["cohort"] = t["cohort"].dt.to_period(cohort_freq).astype(str)
    t = drop_total(t.drop(columns=["max_age"])).reset_index(drop=True)
    plot = {"kind": "line", "x": "age", "y": "cum_ppm", "color": "cohort",
            "labels": {"age": "Âge (trimestres depuis la fabrication)", "cum_ppm": "ppM cumulé"},
            "px_kwargs": {"facet_col": by[0]} if by else {}}
    return KPIResult("cohort_curves", t, None, "", "Courbes de retour par cohorte", "",
                     dict(by=by, cohort_freq=cohort_freq, as_of=str(ref.date())), plot_defaults=plot)


@kpi(
    "maturity_projection",
    label="Taux de retour projeté à maturité",
    description="Projette le PPM final de chaque cohorte (loi de Weibull ajustée sur les délais de retour). "
                "Permet de comparer une cohorte de 3 mois à une cohorte de 3 ans.",
    requires=("returns", "production"),
    category="Risque",
    params={"by": BY,
            "maturity_quarters": {"type": ["integer", "string", "null"], "default": 12,
                                  "description": "Horizon de maturité en trimestres, ou 'auto' : âge auquel 90 % des "
                                                 "retours sont arrivés (mesuré sur les données)."},
            "maturity_share": {"type": "number", "default": 0.9,
                               "description": "Avec maturity_quarters='auto' : part des retours arrivés qui définit la "
                                              "maturité (0.9 = 90 %)."},
            "cohort_freq": {"type": "string", "default": "Q"},
            "max_factor": {"type": "number", "default": 10,
                           "description": "Facteur d'extrapolation maximum (évite l'explosion des cohortes très jeunes)."},
            "as_of": AS_OF},
)
def maturity_projection(returns: pd.DataFrame, production: pd.DataFrame, by=None, maturity_quarters=12,
                        cohort_freq: str = "Q", max_factor: float = 10, maturity_share: float = 0.9,
                        as_of=None) -> KPIResult:
    """PPM final projeté de chaque cohorte. ``maturity_quarters`` : horizon en trimestres ou ``'auto'``
    (âge auquel 90 % des retours sont arrivés, voir :func:`qualikpi.maturite.maturite_auto`)."""
    if "prod_date" not in returns.columns:
        raise KeyError("maturity_projection : colonne 'prod_date' requise dans returns.")
    by = as_list(by)
    ref = as_of_date(returns["return_date"], as_of=as_of)
    r = returns.dropna(subset=["prod_date"])
    from ..maturite import resoudre_maturite

    mat_q, mat_info, warnings = resoudre_maturite(maturity_quarters, returns, pd.Period(ref, "Q"),
                                                  part=maturity_share)
    maturity = mat_q * 3                       # les délais Weibull sont exprimés en mois
    mature = r[r["prod_date"] <= ref - pd.DateOffset(months=int(maturity))]
    fit_src = mature if len(mature) >= 30 else r
    if fit_src is r:
        warnings.append("Moins de 30 retours sur des cohortes matures : Weibull ajustée sur toutes les cohortes "
                        "(biais vers les délais courts, projection probablement sous-estimée).")
    params = fit_weibull(_time_to_return_months(fit_src))
    if params is None:
        raise ValueError("maturity_projection : pas assez de retours datés pour ajuster une loi de Weibull.")
    shape, scale = params

    rc = add_period(r, "prod_date", cohort_freq, "cohort")
    pc = add_period(production, "prod_date", cohort_freq, "cohort")
    rc, k = keys(rc, by + ["cohort"])
    pc, _ = keys(pc, by + ["cohort"])
    t = pc.assign(_q=qty(pc)).groupby(k, dropna=False).agg(produced=("_q", "sum"),
                                                           median_prod_date=("prod_date", "median"))
    t = t.join(rc.assign(_q=qty(rc)).groupby(k, dropna=False)["_q"].sum().rename("returned"), how="left")
    t = t.fillna({"returned": 0}).reset_index()
    t["age_months"] = months_between(t["median_prod_date"], ref).clip(lower=0)
    f_mat = float(weibull_cdf(maturity, shape, scale))
    f_age = np.maximum(weibull_cdf(np.minimum(t["age_months"], maturity), shape, scale), 1e-6)
    raw_factor = f_mat / f_age
    t["completion_pct"] = np.minimum(f_age / f_mat, 1) * 100
    t["factor"] = np.clip(raw_factor, 1, max_factor)
    t["obs_ppm"] = safe_div(t["returned"], t["produced"]) * 1e6
    t["projected_ppm"] = t["obs_ppm"] * t["factor"]
    t["low_confidence"] = (t["completion_pct"] < 20) | (raw_factor > max_factor)
    t["cohort"] = t["cohort"].dt.to_period(cohort_freq).astype(str)
    t = drop_total(t.drop(columns=["median_prod_date"])).reset_index(drop=True)
    value = float((t["projected_ppm"] * t["produced"]).sum() / t["produced"].sum()) if t["produced"].sum() else None
    meta = {"weibull": {"shape": shape, "scale": scale}, "maturity_quarters": mat_q, "maturity": mat_info,
            "maturity_months": maturity,
            "share_returned_by_12m_pct": float(weibull_cdf(12, shape, scale) / f_mat * 100)}
    plot = {"kind": "bar", "x": "cohort", "y": ["obs_ppm", "projected_ppm"], "barmode": "group",
            "px_kwargs": {"facet_row": by[0]} if by else {}}
    return KPIResult("maturity_projection", t, value, "PPM", "Taux de retour projeté à maturité", "",
                     dict(by=by, maturity_quarters=maturity_quarters, cohort_freq=cohort_freq,
                          as_of=str(ref.date())),
                     meta=meta, plot_defaults=plot, warnings=warnings)
