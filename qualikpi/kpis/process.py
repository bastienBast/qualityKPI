"""KPI « processus qualité » : résolution causale, NFF, récidive, propagation, précision des alertes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .._utils import add_period, as_list, as_of_date, drop_total, first_x, is_unknown, keys, qty, safe_div
from ..registry import AS_OF, BY, PERIOD, kpi
from ..result import KPIResult


@kpi(
    "causal_resolution_rate",
    label="Taux de résolution causale",
    description="Part des retours rattachés à chaque niveau de traçabilité (étape, machine, lot...). "
                "Profondeur cumulée : rattaché à TOUS les niveaux jusqu'à celui-ci.",
    requires=("returns",),
    category="Données",
    params={"by": BY,
            "levels": {"type": "array", "items": {"type": "string"},
                       "default": ["root_cause", "step", "machine", "lot_id"],
                       "description": "Niveaux de traçabilité, du plus large au plus fin."}},
)
def causal_resolution_rate(returns: pd.DataFrame, by=None,
                           levels=("root_cause", "step", "machine", "lot_id")) -> KPIResult:
    by, levels = as_list(by), as_list(levels)
    r, k = keys(returns, by)
    r = r.assign(_q=qty(r))
    warnings, rows = [], []
    known_all = pd.Series(True, index=r.index)
    for depth, lvl in enumerate(levels, start=1):
        if lvl in r.columns:
            known = ~is_unknown(r[lvl])
        else:
            warnings.append(f"Colonne '{lvl}' absente : taux = 0.")
            known = pd.Series(False, index=r.index)
        known_all &= known
        g = r.assign(_k=known * r["_q"], _ka=known_all * r["_q"]).groupby(k, dropna=False)
        agg = g.agg(total=("_q", "sum"), known=("_k", "sum"), known_cum=("_ka", "sum")).reset_index()
        agg["level"], agg["depth"] = lvl, depth
        rows.append(agg)
    t = pd.concat(rows, ignore_index=True)
    t["rate_pct"] = safe_div(t["known"], t["total"]) * 100
    t["cumulative_rate_pct"] = safe_div(t["known_cum"], t["total"]) * 100
    t = drop_total(t)
    last = t[t["depth"] == len(levels)]
    value = float(last["known_cum"].sum() / last["total"].sum() * 100) if last["total"].sum() else None
    plot = {"kind": "bar", "x": "level", "y": "cumulative_rate_pct", "color": first_x(by),
            "barmode": "group"}
    return KPIResult("causal_resolution_rate", t, value, "%", "Taux de résolution causale (profondeur max)", "",
                     dict(by=by, levels=levels), plot_defaults=plot, warnings=warnings)


@kpi(
    "nff_rate",
    label="Taux « sans défaut constaté » (NFF)",
    description="Part des retours expertisés sans défaut trouvé : signale mauvais usage, notice peu claire "
                "ou politique commerciale trop souple.",
    requires=("returns",),
    category="Socle",
    params={"by": BY, "period": PERIOD},
)
def nff_rate(returns: pd.DataFrame, by=None, period: str | None = None) -> KPIResult:
    if "no_fault_found" not in returns.columns:
        raise KeyError("nff_rate : colonne 'no_fault_found' requise.")
    by = as_list(by)
    r, k = keys(add_period(returns, "return_date", period), by + (["period"] if period else []))
    r = r[r["no_fault_found"].notna()]
    r = r.assign(_q=qty(r), _nff=r["no_fault_found"].astype(bool) * qty(r))
    t = r.groupby(k, dropna=False).agg(evaluated=("_q", "sum"), nff=("_nff", "sum")).reset_index()
    t["nff_pct"] = safe_div(t["nff"], t["evaluated"]) * 100
    t = drop_total(t)
    value = float(t["nff"].sum() / t["evaluated"].sum() * 100) if t["evaluated"].sum() else None
    if not period and by:
        t = t.sort_values("nff_pct", ascending=False).reset_index(drop=True)
    plot = ({"kind": "line", "x": "period", "y": "nff_pct", "color": first_x(by)} if period
            else {"kind": "bar", "x": first_x(by), "y": "nff_pct"} if by else {"kind": "table"})
    return KPIResult("nff_rate", t, value, "%", "Taux NFF", "", dict(by=by, period=period), plot_defaults=plot)


@kpi(
    "recurrence_rate",
    label="Taux de récidive après action corrective",
    description="Part des actions correctives dont la cause réapparaît sur des pièces fabriquées APRÈS "
                "l'action, dans la fenêtre d'observation. Mesure l'efficacité réelle des 8D.",
    requires=("returns", "actions"),
    category="Apprentissage",
    params={"window_days": {"type": "integer", "default": 180, "description": "Fenêtre d'observation (jours)."},
            "date_basis": {"type": "string", "enum": ["prod_date", "return_date"], "default": "prod_date",
                           "description": "prod_date = pièces fabriquées après l'action (recommandé)."},
            "by": {**BY, "description": "Agrégation optionnelle sur des colonnes de la table actions."},
            "as_of": AS_OF},
)
def recurrence_rate(returns: pd.DataFrame, actions: pd.DataFrame, window_days: int = 180,
                    date_basis: str = "prod_date", by=None, as_of=None) -> KPIResult:
    if date_basis not in returns.columns:
        raise KeyError(f"recurrence_rate : colonne '{date_basis}' requise dans returns.")
    by = as_list(by)
    ref = as_of_date(returns["return_date"], as_of=as_of)
    scope_cols = [c for c in ("site", "reference", "family", "step", "machine")
                  if c in actions.columns and c in returns.columns]
    win = pd.Timedelta(days=window_days)
    r = returns.assign(_q=qty(returns))
    rows = []
    for a in actions.itertuples(index=False):
        a = a._asdict()
        m = (r["root_cause"] == a["root_cause"]) & (r[date_basis] > a["action_date"]) & \
            (r[date_basis] <= a["action_date"] + win)
        for c in scope_cols:
            if pd.notna(a.get(c)):
                m &= r[c] == a[c]
        n = float(r.loc[m, "_q"].sum())
        complete = a["action_date"] + win <= ref
        rows.append({**a, "n_recurrences": n, "recurred": n > 0,
                     "status": "évaluée" if complete else "en observation"})
    t = pd.DataFrame(rows)
    ev = t[t["status"] == "évaluée"] if len(t) else t
    value = float(ev["recurred"].mean() * 100) if len(ev) else None
    meta = {"n_actions": int(len(t)), "n_evaluated": int(len(ev)), "scope_columns": scope_cols}
    if by:
        agg = ev.groupby(by, dropna=False).agg(n_evaluated=("recurred", "size"),
                                               n_recurred=("recurred", "sum")).reset_index()
        agg["recurrence_pct"] = safe_div(agg["n_recurred"], agg["n_evaluated"]) * 100
        t, plot = agg, {"kind": "bar", "x": by[0], "y": "recurrence_pct"}
    else:
        plot = {"kind": "table"}
    return KPIResult("recurrence_rate", t, value, "%", "Taux de récidive", "",
                     dict(window_days=window_days, date_basis=date_basis, by=by, as_of=str(ref.date())),
                     meta=meta, plot_defaults=plot)


@kpi(
    "deployment_delay",
    label="Délai de propagation horizontale",
    description="Temps pour déployer une action corrective sur tous les sites concernés après sa première mise "
                "en place, et taux de couverture.",
    requires=("deployments",),
    optional=("actions",),
    category="Apprentissage",
    params={"by": {**BY, "description": "Agrégation (ex. 'site' pour voir les sites lents)."}, "as_of": AS_OF},
)
def deployment_delay(deployments: pd.DataFrame, actions: pd.DataFrame | None = None, by=None,
                     as_of=None) -> KPIResult:
    by = as_list(by)
    d = deployments.copy()
    if "deployment_date" not in d.columns:
        d["deployment_date"] = pd.NaT
    if "target" in d.columns:
        d = d[d["target"].fillna(True).astype(bool)]
    ref = as_of_date(d["deployment_date"], as_of=as_of)
    if actions is not None and "action_date" in actions.columns:
        origin = actions.set_index("action_id")["action_date"]
    else:
        origin = d.groupby("action_id")["deployment_date"].min()
    d["origin_date"] = d["action_id"].map(origin)
    d["deployed"] = d["deployment_date"].notna()
    d["delay_days"] = (d["deployment_date"] - d["origin_date"]).dt.days
    d["pending_days"] = (ref - d["origin_date"]).dt.days.where(~d["deployed"])
    k = by or ["action_id"]
    t = d.groupby(k, dropna=False).agg(
        n_targets=("deployed", "size"), n_deployed=("deployed", "sum"),
        median_delay_days=("delay_days", "median"), max_delay_days=("delay_days", "max"),
        max_pending_days=("pending_days", "max")).reset_index()
    t["coverage_pct"] = safe_div(t["n_deployed"], t["n_targets"]) * 100
    t = t.sort_values("median_delay_days", ascending=False).reset_index(drop=True)
    value = float(d["delay_days"].median()) if d["delay_days"].notna().any() else None
    meta = {"coverage_pct_total": float(d["deployed"].mean() * 100) if len(d) else None,
            "n_pending": int((~d["deployed"]).sum())}
    return KPIResult("deployment_delay", t, value, "jours", "Délai de propagation (médiane)", "",
                     dict(by=by, as_of=str(ref.date())), meta=meta,
                     plot_defaults={"kind": "bar", "x": k[0], "y": "median_delay_days"})


@kpi(
    "alert_precision",
    label="Précision des alertes",
    description="Part des alertes automatiques confirmées comme vrais problèmes (les alertes non encore "
                "qualifiées sont exclues). Évite la fatigue d'alerte.",
    requires=("alerts",),
    category="Réactivité",
    params={"by": BY, "period": PERIOD},
)
def alert_precision(alerts: pd.DataFrame, by=None, period: str | None = None) -> KPIResult:
    if "confirmed" not in alerts.columns:
        raise KeyError("alert_precision : colonne 'confirmed' requise.")
    by = as_list(by)
    a, k = keys(add_period(alerts, "alert_date", period), by + (["period"] if period else []))
    a = a.assign(_eval=a["confirmed"].notna(), _ok=a["confirmed"].fillna(False).astype(bool))
    t = a.groupby(k, dropna=False).agg(n_alerts=("_eval", "size"), n_evaluated=("_eval", "sum"),
                                       n_confirmed=("_ok", "sum")).reset_index()
    t["precision_pct"] = safe_div(t["n_confirmed"], t["n_evaluated"]) * 100
    t["n_pending"] = t["n_alerts"] - t["n_evaluated"]
    t = drop_total(t)
    value = float(t["n_confirmed"].sum() / t["n_evaluated"].sum() * 100) if t["n_evaluated"].sum() else None
    plot = ({"kind": "line", "x": "period", "y": "precision_pct", "color": first_x(by)} if period
            else {"kind": "bar", "x": first_x(by), "y": "precision_pct"} if by else {"kind": "table"})
    return KPIResult("alert_precision", t, value, "%", "Précision des alertes", "", dict(by=by, period=period),
                     plot_defaults=plot)
