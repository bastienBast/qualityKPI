"""Comparaison de deux TEV : A évalué par rapport à B (la référence).

Exemples : un CAI contre le reste de sa famille, une zone contre une autre, une usine contre une autre.

Pour chaque année de fabrication présente dans les deux TEV et chaque âge :

- ``ratio`` = ppM cumulé A / ppM cumulé B (même année, même âge, même date de référence) ;
- ``p_value`` = test exact de comparaison de deux taux de Poisson : A a-t-il plus de retours que B
  à exposition égale ?
- ``gap`` = ``ratio >= ratio_threshold`` et ``p_value < alpha`` et retours cumulés de A ``>= min_returns``.

Une année est signalée quand ``gap`` tient sur ``persistence`` âges consécutifs. Seul le sens
« A plus haut que B » est signalé. Les deux TEV ayant la même date de référence, une année en cours est
incomplète de la même façon des deux côtés : les points en pointillé sont comparables.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..result import KPIResult

LAYOUTS = ("side_by_side", "overlay", "map")
LAYOUT_LABELS = {"side_by_side": "côte à côte", "overlay": "superposé", "map": "carte des écarts"}


def _fr(x: float, nd: int = 1) -> str:
    return f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")


def _quarters(n: int) -> str:
    return f"{n} trimestre" if n <= 1 else f"{n} trimestres"


def _layouts(layouts) -> list[str]:
    if isinstance(layouts, str):
        layouts = [layouts]
    out = [str(x) for x in layouts]
    bad = [x for x in out if x not in LAYOUTS]
    if bad or not out:
        raise ValueError(f"compare_tev : layouts doit contenir un ou plusieurs de {LAYOUTS} (reçu {list(layouts)}).")
    return list(dict.fromkeys(out))


def _check(res, who: str) -> None:
    if not isinstance(res, KPIResult) or res.name != "tev":
        raise TypeError(f"compare_tev : {who} doit être le résultat de tev().")


def gap_comment(g: dict, labels: tuple[str, str]) -> str:
    """Phrase lisible pour une année où A dépasse B."""
    la, lb = labels
    since = "le trimestre de fabrication" if g["first_age"] == 0 else _quarters(g["first_age"])
    return (f"{g['cohort_year']} : {la} a {_fr(g['ratio'])} fois plus de retours que {lb} (référence) au même âge "
            f"({_fr(g['cum_ppm_a'], 0)} ppM contre {_fr(g['cum_ppm_b'], 0)} ppM à {_quarters(g['age'])}). "
            f"Écart visible dès {since}.")


def _headline(gaps: list[dict], labels, global_ratio: float, global_p: float, alpha: float) -> str:
    la, lb = labels
    if gaps:
        n = len(gaps)
        years = ", ".join(f"{g['cohort_year']} (×{_fr(g['ratio'])})" for g in gaps)
        head = f"{la} dépasse {lb} (référence) sur {n} année{'s' if n > 1 else ''} de fabrication : {years}."
    else:
        head = f"Aucun écart : {la} ne dépasse {lb} (référence) sur aucune année de fabrication."
    if np.isfinite(global_ratio):
        sig = "écart significatif" if global_p < alpha else "écart non significatif"
        head += f" Toutes années confondues, {la} est à ×{_fr(global_ratio, 2)} de {lb} à âge égal ({sig})."
    return head


def compare_tev(a: KPIResult, b: KPIResult, labels=("A", "B"), ratio_threshold: float = 1.5,
                alpha: float = 0.01, min_returns: float = 5, persistence: int = 3,
                layouts=LAYOUTS) -> KPIResult:
    """Compare le TEV ``a`` au TEV de référence ``b`` et repère les années où ``a`` est plus haut.

    ``a`` et ``b`` sont deux résultats de :func:`tev` calculés avec le même ``ref_quarter`` et le même
    ``extra_age``. ``labels`` nomme A et B dans les textes et les graphes. ``layouts`` choisit les graphes
    proposés parmi ``"side_by_side"`` (côte à côte), ``"overlay"`` (superposé) et ``"map"`` (carte des
    écarts) ; le premier est le graphe par défaut de ``.plot()``.

    Retourne un ``KPIResult`` :

    - ``table`` : une ligne par année et âge communs (ppM, retours et expositions de A et B, ``ratio``,
      ``p_value``, ``gap`` = point au-dessus du seuil, ``signalled`` = point d'un écart confirmé) ;
    - ``value`` : écart global A / B, toutes années confondues, à âge égal ;
    - ``meta["gaps"]`` : les années signalées avec leur commentaire ; ``meta["gap_headline"]`` : phrase de
      synthèse ; :func:`gap_summary` : tableau année + commentaire ; :func:`tev_compare_figures` : les graphes.
    """
    from scipy.stats import binom

    _check(a, "a")
    _check(b, "b")
    if ratio_threshold <= 1:
        raise ValueError("compare_tev : ratio_threshold doit être > 1 (ex. 1.5 pour +50 %).")
    if persistence < 1:
        raise ValueError("compare_tev : persistence doit être >= 1.")
    for key in ("ref_quarter", "extra_age"):
        if a.params.get(key) != b.params.get(key):
            raise ValueError(f"compare_tev : les deux TEV doivent avoir le même {key} "
                             f"({a.params.get(key)} contre {b.params.get(key)}).")
    labels = (str(labels[0]), str(labels[1]))
    if labels[0] == labels[1]:
        raise ValueError("compare_tev : les deux libellés doivent être différents.")
    layouts = _layouts(layouts)
    la, lb = labels
    warnings: list[str] = []

    cols = ["cohort_year", "age", "complete", "cum_returns", "exposure", "cum_ppm"]
    ta, tb = a.table[cols], b.table[cols]
    only_a = sorted(set(ta["cohort_year"]) - set(tb["cohort_year"]))
    only_b = sorted(set(tb["cohort_year"]) - set(ta["cohort_year"]))
    if only_a or only_b:
        warnings.append(f"Années absentes d'un des deux TEV, non comparées : "
                        f"{', '.join(map(str, only_a + only_b))}.")
    m = ta.merge(tb, on=["cohort_year", "age"], suffixes=("_a", "_b")).sort_values(["cohort_year", "age"])
    m = m.reset_index(drop=True)
    m["complete"] = m["complete_a"] & m["complete_b"]

    oa = m["cum_returns_a"].to_numpy(dtype=float)
    ob = m["cum_returns_b"].to_numpy(dtype=float)
    xa = m["exposure_a"].to_numpy(dtype=float)
    xb = m["exposure_b"].to_numpy(dtype=float)
    enough = (oa + ob >= min_returns) & (oa > 0) & (ob > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        m["ratio"] = np.where(enough, m["cum_ppm_a"] / m["cum_ppm_b"], np.nan)
        share = xa / (xa + xb)
    valid = np.isfinite(share) & (xa > 0) & (xb > 0)
    m["p_value"] = np.where(valid, binom.sf(oa - 1, oa + ob, np.nan_to_num(share)), np.nan)
    m["gap"] = ((m["ratio"] >= ratio_threshold) & (m["p_value"] < alpha) & (m["cum_returns_a"] >= min_returns))
    m["gap"] = m["gap"].fillna(False).astype(bool)

    gaps = []
    m["signalled"] = False
    for y, g in m.groupby("cohort_year", sort=True):
        flag = g["gap"]
        block = (~flag).cumsum()
        size = flag.groupby(block).transform("sum")
        m.loc[g.index[(flag & (size >= persistence)).to_numpy()], "signalled"] = True
        run = flag.astype(int).groupby(block).cumsum()
        hits = g.index[run.to_numpy() >= persistence]
        if not len(hits):
            continue
        first = m.loc[hits[0] - (persistence - 1)]
        at = g[flag].iloc[-1]
        gap = {"cohort_year": int(y), "age": int(at["age"]), "ratio": float(at["ratio"]),
               "first_age": int(first["age"]), "cum_ppm_a": float(at["cum_ppm_a"]),
               "cum_ppm_b": float(at["cum_ppm_b"]), "p_value": float(at["p_value"])}
        gap["comment"] = gap_comment(gap, labels)
        gaps.append(gap)

    # écart global : chaque année à son dernier âge complet commun ; A rapporté à ce qu'il aurait avec les taux de B
    last = m[m["complete"]].sort_values("age").groupby("cohort_year").tail(1)
    expected_a = float((last["cum_ppm_b"] * last["exposure_a"] / 1e6).sum())
    oa_t, ob_t = float(last["cum_returns_a"].sum()), float(last["cum_returns_b"].sum())
    global_ratio, global_p = float("nan"), float("nan")
    if expected_a > 0:
        global_ratio = oa_t / expected_a
        n_t = oa_t + ob_t
        share_t = expected_a / (expected_a + ob_t)
        global_p = float(min(1.0, 2 * min(binom.sf(oa_t - 1, n_t, share_t), binom.cdf(oa_t, n_t, share_t))))
    headline = _headline(gaps, labels, global_ratio, global_p, alpha)
    if gaps:
        warnings.append(headline)

    since = lambda g: "la fabrication" if g["first_age"] == 0 else _quarters(g["first_age"])  # noqa: E731
    plot = {"kind": f"tev_{layouts[0]}", "labels": list(labels),
            "gaps": [{"cohort_year": g["cohort_year"], "age": g["age"], "y": g["cum_ppm_a"],
                      "text": f"▲ {g['cohort_year']} : ×{_fr(g['ratio'])} vs {lb}<br>écart dès {since(g)}"}
                     for g in gaps]}
    ref = a.params.get("ref_quarter")
    return KPIResult(
        "tev_compare", m, None if not np.isfinite(global_ratio) else global_ratio, "×",
        f"TEV {la} comparé à {lb} (référence) — réf. {ref}", "",
        dict(labels=list(labels), ratio_threshold=ratio_threshold, alpha=alpha, min_returns=min_returns,
             persistence=persistence, layouts=layouts, ref_quarter=ref),
        meta={"gaps": gaps, "gap_headline": headline, "labels": list(labels), "layouts": layouts,
              "ref_quarter": ref, "global_ratio": global_ratio if np.isfinite(global_ratio) else None,
              "global_p_value": global_p if np.isfinite(global_p) else None},
        plot_defaults=plot, warnings=warnings)


def gap_summary(result: KPIResult) -> pd.DataFrame:
    """Tableau des écarts d'un résultat :func:`compare_tev` : une ligne par année où A dépasse B.

    Colonnes : cohort_year, comment, ratio, first_age, age, cum_ppm_a, cum_ppm_b, p_value. Vide si aucun écart.
    """
    cols = ["cohort_year", "comment", "ratio", "first_age", "age", "cum_ppm_a", "cum_ppm_b", "p_value"]
    if not isinstance(result, KPIResult) or result.name != "tev_compare":
        raise TypeError("gap_summary : attend le résultat de compare_tev().")
    return pd.DataFrame(result.meta["gaps"], columns=cols)


def tev_compare_figures(result: KPIResult, plotly: bool = False) -> dict:
    """Les graphes de comparaison retenus dans ``layouts`` : ``{"side_by_side": fig, "overlay": fig, "map": fig}``.

    Par défaut des dicts Plotly (sans dépendre du paquet plotly, utilisables avec ``go.Figure(d)``) ;
    ``plotly=True`` renvoie directement des ``plotly.graph_objects.Figure``.
    """
    if not isinstance(result, KPIResult) or result.name != "tev_compare":
        raise TypeError("tev_compare_figures : attend le résultat de compare_tev().")
    out = {}
    for lay in result.meta["layouts"]:
        out[lay] = result.plot(kind=f"tev_{lay}") if plotly else result.to_plotly_dict(kind=f"tev_{lay}")
    return out
