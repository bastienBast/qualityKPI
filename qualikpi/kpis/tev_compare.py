"""Comparaison de deux TEV : A évalué par rapport à B (la référence).

Exemples : un CAI contre le reste de sa famille, une zone contre une autre, une usine contre une autre.

Pour chaque année de fabrication présente dans les deux TEV et chaque âge :

- ``ratio`` = ppM cumulé A / ppM cumulé B (même année, même âge, même date de référence) ;
- ``p_value`` = test exact de comparaison de deux taux de Poisson : A a-t-il plus de retours que B
  à exposition égale ?
- ``gap`` = ``ratio >= ratio_threshold`` et ``p_value < alpha`` et retours cumulés de A ``>= min_returns``.

Une année est signalée quand ``gap`` tient sur ``persistence`` âges consécutifs. Seul le sens
« A plus haut que B » est signalé. La détection d'écart est une option (``drift``) : sans elle, on compare les
courbes et l'écart global, sans bulle ni encadré. Les deux TEV ayant la même date de référence, une année en cours est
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


def _headline(gaps: list[dict], labels, global_ratio: float, global_p: float, alpha: float,
              drift: bool = True) -> str:
    la, lb = labels
    if not drift:
        head = ""
    elif gaps:
        n = len(gaps)
        years = ", ".join(f"{g['cohort_year']} (×{_fr(g['ratio'])})" for g in gaps)
        head = f"{la} dépasse {lb} (référence) sur {n} année{'s' if n > 1 else ''} de fabrication : {years}."
    else:
        head = f"Aucun écart : {la} ne dépasse {lb} (référence) sur aucune année de fabrication."
    if np.isfinite(global_ratio):
        sig = "écart significatif" if global_p < alpha else "écart non significatif"
        head += f" Toutes années confondues, {la} est à ×{_fr(global_ratio, 2)} de {lb} à âge égal ({sig})."
    return head.strip()


def compare_tev(a: KPIResult, b: KPIResult, labels=("A", "B"), ratio_threshold: float = 1.5,
                alpha: float = 0.01, min_returns: float = 5, persistence: int = 3,
                layouts=LAYOUTS, drift: bool = True, common_years: bool = False) -> KPIResult:
    """Compare le TEV ``a`` au TEV de référence ``b`` et repère les années où ``a`` est plus haut.

    ``a`` et ``b`` sont deux résultats de :func:`tev` calculés avec le même ``ref_quarter`` et le même
    ``extra_age``. ``labels`` nomme A et B dans les textes et les graphes. ``layouts`` choisit les graphes
    proposés parmi ``"side_by_side"`` (côte à côte), ``"overlay"`` (superposé) et ``"map"`` (carte des
    écarts) ; le premier est le graphe par défaut de ``.plot()``. ``drift=False`` : pas de détection d'écart
    affichée (ni bulle, ni encadré sur la carte, ni avertissement) ; ``meta["gaps"]`` reste calculé.

    Années présentes d'un seul côté (ex. un CAI plus jeune que sa référence) : jamais comparées (ni ratio, ni
    écart, ni valeur clé), mais tracées en trait fin dans leur propre graphe (côte à côte, superposé), avec la
    mention « non comparée ». ``common_years=True`` aligne les deux périmètres : seules les années communes sont
    tracées.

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
        cote = "; ".join(t for t in (f"{la} seul : {', '.join(map(str, only_a))}" if only_a else "",
                                     f"{lb} seule : {', '.join(map(str, only_b))}" if only_b else "") if t)
        warnings.append(f"Années présentes d'un seul côté, non comparées ({cote})"
                        + (" : masquées (années alignées)." if common_years else " : tracées en trait fin."))

    def seules(t, annees):
        if common_years or not annees:
            return []
        d = t[t["cohort_year"].isin(annees)][["cohort_year", "age", "cum_ppm", "complete"]]
        return [{"cohort_year": int(r.cohort_year), "age": int(r.age), "cum_ppm": float(r.cum_ppm),
                 "complete": bool(r.complete)} for r in d.itertuples(index=False) if pd.notna(r.cum_ppm)]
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
    # (seulement les années qui ont un volume des deux côtés : sinon leurs retours compteraient sans attendu en face)
    usable = m["complete"] & (m["exposure_a"] > 0) & (m["exposure_b"] > 0) & m["cum_ppm_b"].notna()
    last = m[usable].sort_values("age").groupby("cohort_year").tail(1)
    expected_a = float((last["cum_ppm_b"] * last["exposure_a"] / 1e6).sum())
    oa_t, ob_t = float(last["cum_returns_a"].sum()), float(last["cum_returns_b"].sum())
    global_ratio, global_p = float("nan"), float("nan")
    if expected_a > 0:
        global_ratio = oa_t / expected_a
        n_t = oa_t + ob_t
        share_t = expected_a / (expected_a + ob_t)
        global_p = float(min(1.0, 2 * min(binom.sf(oa_t - 1, n_t, share_t), binom.cdf(oa_t, n_t, share_t))))
    headline = _headline(gaps, labels, global_ratio, global_p, alpha, drift)
    if gaps and drift:
        warnings.append(headline)

    since = lambda g: "la fabrication" if g["first_age"] == 0 else _quarters(g["first_age"])  # noqa: E731
    plot = {"kind": f"tev_{layouts[0]}", "labels": list(labels), "drift": bool(drift),
            "only_a": seules(ta, only_a), "only_b": seules(tb, only_b),
            "gaps": [{"cohort_year": g["cohort_year"], "age": g["age"], "y": g["cum_ppm_a"],
                      "text": f"▲ {g['cohort_year']} : ×{_fr(g['ratio'])} vs {lb}<br>écart dès {since(g)}"}
                     for g in gaps] if drift else []}
    ref = a.params.get("ref_quarter")
    return KPIResult(
        "tev_compare", m, None if not np.isfinite(global_ratio) else global_ratio, "×",
        f"TEV {la} comparé à {lb} (référence) — réf. {ref}", "",
        dict(labels=list(labels), ratio_threshold=ratio_threshold, alpha=alpha, min_returns=min_returns,
             persistence=persistence, layouts=layouts, ref_quarter=ref, drift=bool(drift),
             common_years=bool(common_years)),
        meta={"drift": bool(drift), "gaps": gaps, "gap_headline": headline, "headline": headline, "labels": list(labels), "layouts": layouts,
              "ref_quarter": ref, "global_ratio": global_ratio if np.isfinite(global_ratio) else None,
              "years_only_a": [int(y) for y in only_a], "years_only_b": [int(y) for y in only_b],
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


def tev_compare_figures(result: KPIResult, plotly: bool = False, common_years: bool | None = None) -> dict:
    """Les graphes de comparaison retenus dans ``layouts`` : ``{"side_by_side": fig, "overlay": fig, "map": fig}``.

    Par défaut des dicts Plotly (sans dépendre du paquet plotly, utilisables avec ``go.Figure(d)``) ;
    ``plotly=True`` renvoie directement des ``plotly.graph_objects.Figure``. ``common_years=True`` : seules les
    années présentes des deux côtés sont tracées (sans recalcul) ; ``None`` : réglage du calcul.
    """
    if not isinstance(result, KPIResult) or result.name != "tev_compare":
        raise TypeError("tev_compare_figures : attend le résultat de compare_tev().")
    opt = {} if common_years is None else {"common_years": bool(common_years)}
    out = {}
    for lay in result.meta["layouts"]:
        out[lay] = result.plot(kind=f"tev_{lay}", **opt) if plotly else result.to_plotly_dict(kind=f"tev_{lay}", **opt)
    return out


# --------------------------------------------------------------------------- version « KPI » (tables canoniques)
def _values(v) -> list:
    return list(v) if isinstance(v, (list, tuple, set)) else [v]


def split_ab(df: pd.DataFrame, by: str, a, b_by: str | None = None, b=None) -> tuple[pd.Series, pd.Series]:
    """Masques (A, B) d'une table pour :func:`tev_compare` : A = ``by`` dans ``a`` ; B = ``b_by`` dans ``b``
    (défaut : tout le reste), toujours sans les lignes de A."""
    from .._utils import isin_codes

    b_by = b_by or by
    in_a = isin_codes(df[by], _values(a))
    in_b = (df[b_by].notna() if b is None else isin_codes(df[b_by], _values(b))) & ~in_a
    return in_a, in_b


from ..registry import AS_OF, kpi  # noqa: E402


@kpi(
    "tev_compare",
    label="Comparaison de deux TEV (A contre la référence B)",
    description="Calcule le TEV d'un périmètre A (ex. un CAI) et celui d'un périmètre de référence B (par défaut "
                "tout le reste ; ou la sculpture du CAI sans ce CAI avec b_by='sculpture'). Option drift : "
                "signale les années de fabrication où A a nettement plus de retours que B au même âge "
                "(facteur ≥ ratio_threshold, significatif, sur plusieurs âges consécutifs).",
    requires=("returns",),
    optional=("sales", "production"),
    category="Taux de retour",
    params={
        "by": {"type": ["string", "null"], "default": None,
               "description": "Colonne qui définit les périmètres A et B, obligatoire (ex. 'reference', 'pcp'), "
                              "présente dans returns et le dénominateur."},
        "a": {"type": ["string", "number", "array", "null"], "default": None,
              "description": "Valeur(s) de 'by' pour A. Défaut : la valeur qui a le plus de retours."},
        "b": {"type": ["string", "number", "array", "null"], "default": None,
              "description": "Valeur(s) de 'b_by' pour la référence B, sans A. Défaut : tout ce qui n'est pas A "
                             "(b_by = by), ou la valeur de b_by de A (ex. sa sculpture)."},
        "b_by": {"type": ["string", "null"], "default": None,
                 "description": "Colonne qui définit B, si elle diffère de 'by' (ex. by='reference', a='753125', "
                                "b_by='sculpture' : le CAI contre sa sculpture, sans lui). Défaut : 'by'."},
        "ref_quarter": {"type": ["string", "null"],
                        "description": "Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet."},
        "exposure": {"type": "string", "enum": ["sales", "production"], "default": "sales"},
        "extra_age": {"type": "integer", "default": 1},
        "ratio_threshold": {"type": "number", "default": 1.5,
                            "description": "Facteur minimum ppM A / ppM B pour signaler une année."},
        "alpha": {"type": "number", "default": 0.01},
        "persistence": {"type": "integer", "default": 3,
                        "description": "Nombre d'âges consécutifs en écart avant de signaler."},
        "drift": {"type": "boolean", "default": False,
                  "description": "Détecter et afficher les années où A dépasse B (bulles, encadrés, alerte)."},
        "common_years": {"type": "boolean", "default": False,
                         "description": "Aligner A et B : ne tracer que les années de fabrication présentes des deux "
                                        "côtés. Sinon, une année d'un seul côté est tracée en trait fin dans son "
                                        "graphe, sans être comparée."},
        "layouts": {"type": "array", "items": {"type": "string", "enum": list(LAYOUTS)}, "default": list(LAYOUTS),
                    "description": "Graphes proposés : side_by_side, overlay, map."},
        "as_of": AS_OF,
    },
)
def tev_compare(returns: pd.DataFrame, sales: pd.DataFrame | None = None, production: pd.DataFrame | None = None,
                by: str | None = None, a=None, b=None, ref_quarter=None, exposure: str = "sales", extra_age: int = 1,
                ratio_threshold: float = 1.5, alpha: float = 0.01, min_returns: float = 5, persistence: int = 3,
                layouts=LAYOUTS, drift: bool = False, b_by: str | None = None, common_years: bool = False,
                as_of=None) -> KPIResult:
    """Compare le TEV du périmètre ``by in a`` à celui du périmètre de référence ``by in b`` (défaut : le reste).

    Même calcul et même résultat que :func:`compare_tev`, à partir des tables canoniques : pratique pour un agent
    ou un appel ``q.tev_compare(by="reference", a="123456")``. La colonne ``by`` doit exister dans ``returns``
    et dans la table d'exposition (``sales`` ou ``production``).

    Un CAI contre sa sculpture, sans lui : ``q.tev_compare(by="reference", a="753125", b_by="sculpture")``
    (B = la sculpture de 753125 ; ``b="18E"`` pour la donner). B ne contient jamais A.
    """
    from .._utils import qty
    from .rates import _resolve_ref, tev

    if not by:
        raise ValueError("tev_compare : 'by' est obligatoire : la colonne qui sépare A et B "
                         "(ex. by='reference', a='123456').")
    exp = sales if exposure == "sales" else production
    if exp is None:
        raise ValueError(f"tev_compare : la table '{exposure}' est nécessaire avec exposure='{exposure}'.")
    for name, df in (("returns", returns), (exposure, exp)):
        if by not in df.columns:
            raise KeyError(f"tev_compare : colonne '{by}' absente de {name} : impossible de séparer A et B.")
    if a is None:
        a = returns.assign(_q=qty(returns)).groupby(by)["_q"].sum().idxmax()
    b_by = b_by or by
    for name, df in (("returns", returns), (exposure, exp)):
        if b_by not in df.columns:
            raise KeyError(f"tev_compare : colonne '{b_by}' (b_by) absente de {name} : impossible de définir B.")
    av = _values(a)
    if b is None and b_by != by:
        from .._utils import isin_codes

        b = sorted(returns.loc[isin_codes(returns[by], av), b_by].dropna().unique().tolist())
        if not b:
            raise ValueError(f"tev_compare : A n'a pas de valeur de {b_by} : précise b.")
    bv = None if b is None else _values(b)
    if bv is not None and b_by == by and set(av) & set(bv):
        raise ValueError("tev_compare : A et B ne doivent pas se recouvrir.")
    in_a_r, in_b_r = split_ab(returns, by, av, b_by, bv)
    in_a_e, in_b_e = split_ab(exp, by, av, b_by, bv)
    if not in_a_r.any() or not in_b_r.any():
        raise ValueError(f"tev_compare : aucun retour pour {'A' if not in_a_r.any() else 'B'} ({by}).")

    ref = str(_resolve_ref(ref_quarter, returns["return_date"], as_of=as_of))
    tables = {exposure: exp}
    res_a = tev(returns[in_a_r], **{**tables, exposure: exp[in_a_e]}, ref_quarter=ref, exposure=exposure,
                extra_age=extra_age)
    res_b = tev(returns[in_b_r], **{**tables, exposure: exp[in_b_e]}, ref_quarter=ref, exposure=exposure,
                extra_age=extra_age)
    label_a = f"{by} = {', '.join(map(str, av))}"
    if bv is None:
        label_b = f"autres valeurs de {by}"
    elif b_by == by:
        label_b = f"{by} = {', '.join(map(str, bv))}"
    else:
        label_b = f"{b_by} = {', '.join(map(str, bv))} sans {label_a.split(' = ', 1)[1]}"
    out = compare_tev(res_a, res_b, labels=(label_a, label_b), ratio_threshold=ratio_threshold, alpha=alpha,
                      min_returns=min_returns, persistence=persistence, layouts=layouts, drift=drift,
                      common_years=common_years)
    out.params.update(by=by, a=av, b=bv, b_by=b_by, exposure=exposure, extra_age=extra_age)
    return out
