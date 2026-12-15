"""KPI « signaux » : indice de silence, score de priorité, concentration des causes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .._utils import add_period, as_list, as_of_date, drop_total, keys, qty, safe_div
from ..registry import AS_OF, BY, kpi
from ..result import KPIResult


@kpi(
    "silence_index",
    label="Indice de silence",
    description="Compare les retours observés aux retours attendus (ventes × taux de référence). "
                "Un marché anormalement silencieux = remontées perdues, pas meilleure qualité.",
    requires=("returns", "sales"),
    category="Risque",
    params={"by": {**BY, "default": "market"},
            "reference_level": {"type": ["string", "null"],
                                "description": "Taux de référence calculé par ce niveau (ex. 'family'), sinon global."},
            "alpha": {"type": "number", "default": 0.05, "description": "Seuil de significativité (Poisson)."}},
)
def silence_index(returns: pd.DataFrame, sales: pd.DataFrame, by="market", reference_level: str | None = None,
                  alpha: float = 0.05) -> KPIResult:
    from scipy.stats import poisson

    by = as_list(by)
    grp = by + ([reference_level] if reference_level and reference_level not in by else [])
    r, k = keys(returns, grp)
    s, _ = keys(sales, grp)
    obs = r.assign(_q=qty(r)).groupby(k, dropna=False)["_q"].sum().rename("observed")
    vol = s.assign(_q=qty(s)).groupby(k, dropna=False)["_q"].sum().rename("sold")
    t = pd.concat([obs, vol], axis=1).fillna(0).reset_index()
    if reference_level:
        rates = t.groupby(reference_level)[["observed", "sold"]].sum()
        t["ref_rate"] = t[reference_level].map(rates["observed"] / rates["sold"].replace(0, np.nan))
    else:
        t["ref_rate"] = t["observed"].sum() / t["sold"].sum() if t["sold"].sum() else np.nan
    t["expected"] = t["sold"] * t["ref_rate"].fillna(0)
    out_k = by or k
    t = t.groupby(out_k, dropna=False)[["observed", "expected", "sold"]].sum().reset_index()
    t["ratio"] = safe_div(t["observed"], t["expected"])
    t["p_value_low"] = poisson.cdf(t["observed"], t["expected"].clip(lower=1e-9))
    t["silent"] = (t["p_value_low"] < alpha) & (t["ratio"] < 1)
    t = drop_total(t).sort_values("ratio").reset_index(drop=True)
    x = out_k[0] if by else None
    return KPIResult("silence_index", t, float(t["silent"].sum()), "groupes silencieux", "Indice de silence", "",
                     dict(by=by, reference_level=reference_level, alpha=alpha),
                     meta={"silent_groups": t.loc[t["silent"], out_k].astype(str).agg(" | ".join, axis=1).tolist()
                           if by else []},
                     plot_defaults={"kind": "bar", "x": x, "y": "ratio", "color": "silent"} if x else {"kind": "table"})


@kpi(
    "risk_priority",
    label="Score de priorité",
    description="Classe les groupes à traiter : gravité × volume récent × tendance. Sert à décider où "
                "l'équipe qualité regarde en premier.",
    requires=("returns",),
    category="Risque",
    params={"by": {**BY, "default": "reference"},
            "period": {"type": "string", "default": "M", "description": "Pas de temps de la tendance."},
            "n_periods": {"type": "integer", "default": 6, "description": "Nombre de périodes récentes analysées."},
            "top": {"type": ["integer", "null"], "default": 20},
            "as_of": AS_OF},
)
def risk_priority(returns: pd.DataFrame, by="reference", period: str = "M", n_periods: int = 6,
                  weights: dict | None = None, top: int | None = 20, as_of=None) -> KPIResult:
    by = as_list(by)
    w = {"gravity": 1.0, "volume": 1.0, "trend": 1.0, **(weights or {})}
    ref = as_of_date(returns["return_date"], as_of=as_of)
    periods = pd.period_range(end=ref.to_period(period), periods=n_periods, freq=period)
    r = add_period(returns, "return_date", period)
    r = r[r["period"].dt.to_period(period).isin(periods)]
    r, k = keys(r, by)
    r = r.assign(_q=qty(r), _sev=r["severity"] if "severity" in r.columns else 1.0)
    r["_pidx"] = r["period"].dt.to_period(period).map({p: i for i, p in enumerate(periods)}).astype(int)

    counts = r.groupby(k + ["_pidx"], dropna=False)["_q"].sum().unstack(fill_value=0)
    counts = counts.reindex(columns=range(n_periods), fill_value=0)
    x = np.arange(n_periods) - (n_periods - 1) / 2
    slope = counts.to_numpy() @ x / (x @ x)
    mean = counts.mean(axis=1).to_numpy()
    rel = np.where(mean > 0, slope / mean, 0)
    t = pd.DataFrame(index=counts.index)
    t["recent_returns"] = counts.sum(axis=1)
    t["last_period_returns"] = counts[n_periods - 1]
    t["trend_rel_per_period"] = rel
    t["gravity"] = r.groupby(k, dropna=False)["_sev"].mean().reindex(t.index).fillna(1.0)
    trend_factor = 1 + np.clip(rel, 0, None)
    t["score"] = (t["gravity"] ** w["gravity"]) * (t["recent_returns"] ** w["volume"]) * (trend_factor ** w["trend"])
    t = drop_total(t.reset_index()).sort_values("score", ascending=False).reset_index(drop=True)
    t.insert(0, "rank", np.arange(1, len(t) + 1))
    if top:
        t = t.head(top)
    x_col = by[0] if by else None
    return KPIResult("risk_priority", t, float(t["score"].iloc[0]) if len(t) else None, "score",
                     "Score de priorité (max)", "",
                     dict(by=by, period=period, n_periods=n_periods, weights=w, as_of=str(ref.date())),
                     plot_defaults={"kind": "bar", "x": x_col, "y": "score", "color": "trend_rel_per_period"}
                     if x_col else {"kind": "table"})


@kpi(
    "concentration",
    label="Concentration des causes (Pareto / Gini)",
    description="Pareto des retours par cause, étape ou machine + indice de Gini (0 = réparti, 1 = concentré) "
                "et nombre d'éléments expliquant 80 % des retours.",
    requires=("returns",),
    category="Socle",
    params={"by": {**BY, "default": "root_cause"},
            "threshold": {"type": "number", "default": 80, "description": "Seuil Pareto en %."}},
)
def concentration(returns: pd.DataFrame, by="root_cause", threshold: float = 80) -> KPIResult:
    by = as_list(by)
    r, k = keys(returns, by)
    t = r.assign(_q=qty(r)).groupby(k, dropna=False)["_q"].sum().rename("returns").reset_index()
    t = drop_total(t).sort_values("returns", ascending=False).reset_index(drop=True)
    total = t["returns"].sum()
    t["share_pct"] = safe_div(t["returns"], total) * 100
    t["cum_share_pct"] = t["share_pct"].cumsum()
    v = np.sort(t["returns"].to_numpy(dtype=float))
    n = len(v)
    gini = float((2 * np.arange(1, n + 1) - n - 1) @ v / (n * v.sum())) if n > 1 and v.sum() else 0.0
    n80 = int((t["cum_share_pct"] < threshold).sum() + 1) if n else 0
    x = by[0] if len(by) == 1 else None
    if x is None and by:
        t["group"] = t[by].astype(str).agg(" | ".join, axis=1)
        x = "group"
    return KPIResult("concentration", t, gini, "Gini", "Concentration des causes (Gini)", "",
                     dict(by=by, threshold=threshold),
                     meta={f"n_items_for_{int(threshold)}pct": n80, "n_items": n,
                           f"share_items_for_{int(threshold)}pct": n80 / n * 100 if n else None},
                     plot_defaults={"kind": "pareto", "x": x, "y": "returns"})
