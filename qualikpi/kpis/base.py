"""KPI « socle » : PPM (avec lissage bayésien), coût de non-qualité, délai de clôture."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .._utils import add_period, as_list, as_of_date, drop_total, first_x, keys, qty, safe_div
from ..registry import AS_OF, BY, PERIOD, kpi
from ..result import KPIResult


# --------------------------------------------------------------------------- lissage bayésien
def eb_shrink(t: pd.DataFrame, group_cols: list[str], r: str = "returns", n: str = "volume",
              credibility: float = 0.95) -> pd.DataFrame:
    """Lissage bêta-binomial empirique (empirical Bayes) au sein de chaque groupe parent.

    Les références à faible volume « empruntent » l'information de leur famille :
    une référence avec 1 retour sur 50 pièces n'est plus affichée à 20 000 PPM.
    """
    from scipy.stats import beta as beta_dist

    parts = []
    groups = t.groupby(group_cols, dropna=False) if group_cols else [(None, t)]
    for _, g in groups:
        g = g.copy()
        valid = g[n] > 0
        R, N = g.loc[valid, r].sum(), g.loc[valid, n].sum()
        pbar = R / N if N > 0 else 0.0
        if pbar <= 0:
            a, b = 0.5, 0.5 + (N / max(int(valid.sum()), 1))
        else:
            p = g.loc[valid, r] / g.loc[valid, n]
            w = g.loc[valid, n]
            var_obs = float((w * (p - pbar) ** 2).sum() / w.sum()) if valid.sum() > 1 else 0.0
            var_bin = float(pbar * (1 - pbar) * (1 / g.loc[valid, n]).mean())
            tau2 = var_obs - var_bin
            m = 1e7 if tau2 <= 0 else float(np.clip(pbar * (1 - pbar) / tau2 - 1, 1, 1e7))
            a, b = pbar * m, (1 - pbar) * m
        post_a = a + g[r].clip(lower=0)
        post_b = b + (g[n] - g[r]).clip(lower=0)
        g["ppm_smoothed"] = post_a / (post_a + post_b) * 1e6
        g[f"ppm_upper{int(credibility * 100)}"] = beta_dist.ppf(credibility, post_a, post_b) * 1e6
        g["prior_ppm"] = pbar * 1e6
        g["prior_strength"] = a + b
        parts.append(g)
    return pd.concat(parts, ignore_index=True) if parts else t


@kpi(
    "ppm",
    label="Taux de retour (PPM)",
    description="Retours par million d'unités produites (ou vendues). Option 'parent' : lissage "
                "bayésien des petites séries (ex. référence lissée vers sa famille).",
    requires=("returns",),
    optional=("production", "sales"),
    category="Socle",
    params={
        "by": BY, "period": PERIOD,
        "denominator": {"type": "string", "enum": ["auto", "production", "sales"], "default": "auto",
                        "description": "Base du taux : production (cohorte de fabrication) ou ventes."},
        "parent": {"type": ["string", "null"],
                   "description": "Niveau parent pour le lissage bayésien, ex. 'family'."},
        "min_volume": {"type": "number", "default": 0, "description": "Volume minimum pour afficher un groupe."},
    },
)
def ppm(returns: pd.DataFrame, production: pd.DataFrame | None = None, sales: pd.DataFrame | None = None,
        by=None, period: str | None = None, denominator: str = "auto", parent: str | None = None,
        min_volume: float = 0, credibility: float = 0.95) -> KPIResult:
    by = as_list(by)
    if denominator == "auto":
        denominator = "production" if production is not None else "sales"
    den = production if denominator == "production" else sales
    if den is None:
        raise ValueError("ppm : il faut une table 'production' ou 'sales' comme dénominateur.")
    r_date = "prod_date" if denominator == "production" else "return_date"
    d_date = "prod_date" if denominator == "production" else "period"
    if period and (r_date not in returns.columns or d_date not in den.columns):
        raise KeyError(f"ppm par période : colonnes '{r_date}' (returns) et '{d_date}' ({denominator}) requises.")

    grp = by + ([parent] if parent and parent not in by else [])
    k_cols = grp + (["period"] if period else [])
    r = add_period(returns, r_date, period)
    d = add_period(den, d_date, period)
    r, k = keys(r, k_cols)
    d, _ = keys(d, k_cols)
    rr = r.assign(_q=qty(r)).groupby(k, dropna=False)["_q"].sum().rename("returns")
    dd = d.assign(_q=qty(d)).groupby(k, dropna=False)["_q"].sum().rename("volume")
    t = pd.concat([rr, dd], axis=1).reset_index()
    t[["returns", "volume"]] = t[["returns", "volume"]].fillna(0)

    warnings = []
    orphan = t.loc[t["volume"] <= 0, "returns"].sum()
    if orphan > 0:
        warnings.append(f"{orphan:.0f} retours sans volume correspondant (clés absentes du dénominateur).")
    t["ppm"] = safe_div(t["returns"], t["volume"]) * 1e6

    if parent:
        shrink_groups = [parent] + (["period"] if period else [])
        t = eb_shrink(t, shrink_groups, credibility=credibility)
    if min_volume:
        t = t[t["volume"] >= min_volume]
    t = drop_total(t).sort_values(["period"] if period else "ppm", ascending=bool(period)).reset_index(drop=True)

    valid = t["volume"] > 0
    value = float(t.loc[valid, "returns"].sum() / t.loc[valid, "volume"].sum() * 1e6) if valid.any() else None
    y = "ppm_smoothed" if parent else "ppm"
    plot = ({"kind": "line", "x": "period", "y": y, "color": first_x(by)} if period
            else {"kind": "bar", "x": first_x(by, "ppm"), "y": y})
    if not period and not by:
        plot = {"kind": "table"}
    return KPIResult("ppm", t, value, "PPM", "Taux de retour (PPM)", ppm.__doc__ or "",
                     dict(by=by, period=period, denominator=denominator, parent=parent),
                     plot_defaults=plot, warnings=warnings)


@kpi(
    "cost_of_poor_quality",
    label="Coût de non-qualité",
    description="Somme des coûts de retour, et part du chiffre d'affaires si 'sales.revenue' est fourni.",
    requires=("returns",),
    optional=("sales",),
    category="Socle",
    params={"by": BY, "period": PERIOD},
)
def cost_of_poor_quality(returns: pd.DataFrame, sales: pd.DataFrame | None = None, by=None,
                         period: str | None = None) -> KPIResult:
    if "cost" not in returns.columns:
        raise KeyError("cost_of_poor_quality : colonne 'cost' requise dans returns.")
    by = as_list(by)
    k_cols = by + (["period"] if period else [])
    r, k = keys(add_period(returns, "return_date", period), k_cols)
    t = (r.assign(_q=qty(r)).groupby(k, dropna=False)
         .agg(returns=("_q", "sum"), cost=("cost", "sum")).reset_index())
    t["cost_per_return"] = safe_div(t["cost"], t["returns"])
    warnings, value, unit, meta = [], float(t["cost"].sum()), "€", {"total_cost": float(t["cost"].sum())}

    if sales is not None and "revenue" in sales.columns:
        s = add_period(sales, "period", period) if period and "period" in sales.columns else sales
        if all(c in s.columns for c in k_cols):
            s, _ = keys(s, k_cols)
            rev = s.groupby(k, dropna=False)["revenue"].sum().rename("revenue").reset_index()
            t = t.merge(rev, on=k, how="left")
            t["copq_pct_revenue"] = safe_div(t["cost"], t["revenue"]) * 100
        else:
            warnings.append("Le CA n'a pas toutes les colonnes de regroupement : seul le ratio global est calculé.")
        total_rev = float(sales["revenue"].sum())
        if total_rev > 0:
            value, unit = float(t["cost"].sum() / total_rev * 100), "% CA"
            meta["copq_pct_revenue"] = value

    t = drop_total(t).sort_values(["period"] if period else "cost", ascending=bool(period)).reset_index(drop=True)
    plot = ({"kind": "line", "x": "period", "y": "cost", "color": first_x(by)} if period
            else {"kind": "bar", "x": first_x(by), "y": "cost"} if by else {"kind": "table"})
    return KPIResult("cost_of_poor_quality", t, value, unit, "Coût de non-qualité", "", dict(by=by, period=period),
                     meta=meta, plot_defaults=plot, warnings=warnings)


@kpi(
    "closure_time",
    label="Délai de clôture des dossiers",
    description="Délai entre réception du retour et clôture du dossier (médiane, P90) + âge des dossiers ouverts.",
    requires=("returns",),
    category="Socle",
    params={"by": BY, "period": PERIOD, "as_of": AS_OF},
)
def closure_time(returns: pd.DataFrame, by=None, period: str | None = None, as_of=None) -> KPIResult:
    if "closed_date" not in returns.columns:
        raise KeyError("closure_time : colonne 'closed_date' requise.")
    by = as_list(by)
    ref = as_of_date(returns["return_date"], returns["closed_date"], as_of=as_of)
    r, k = keys(add_period(returns, "return_date", period), by + (["period"] if period else []))
    r = r.assign(
        _days=(r["closed_date"] - r["return_date"]).dt.days,
        _open=r["closed_date"].isna(),
        _age=(ref - r["return_date"]).dt.days.where(r["closed_date"].isna()),
    )
    t = r.groupby(k, dropna=False).agg(
        n=("_days", "size"), n_open=("_open", "sum"),
        median_days=("_days", "median"), mean_days=("_days", "mean"),
        p90_days=("_days", lambda s: s.quantile(0.9)),
        median_open_age_days=("_age", "median"),
    ).reset_index()
    t["pct_open"] = safe_div(t["n_open"], t["n"]) * 100
    t = drop_total(t)
    value = float(r["_days"].median()) if r["_days"].notna().any() else None
    plot = ({"kind": "line", "x": "period", "y": "median_days", "color": first_x(by)} if period
            else {"kind": "bar", "x": first_x(by), "y": "median_days"} if by else {"kind": "table"})
    return KPIResult("closure_time", t, value, "jours", "Délai de clôture (médiane)", "",
                     dict(by=by, period=period, as_of=str(ref.date())), plot_defaults=plot)
