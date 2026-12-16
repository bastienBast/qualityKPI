"""Graphes spécifiques des analyses de diagnostic et du dive-in (figures Plotly sous forme de dict).

Chaque fonction reçoit le tableau du KPI (``KPIResult.table``), la spécification de graphe (``plot_defaults``
fusionnée avec les options de l'appel) et une mise en page de base ; elle renvoie ``{"data": [...], "layout": {...}}``.
Elles sont déclarées avec ``@register_figure(kind)`` : ``res.plot()`` et ``res.to_plotly_dict()`` les utilisent
automatiquement. Aucune dépendance au paquet plotly : la figure est du JSON Plotly pur.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import poisson

from .viz import PALETTE, _col, register_figure

RED, ORANGE, BLUE, GREY, DARK, GREEN = "#dc2626", "#f59e0b", "#2563eb", "#9ca3af", "#111827", "#16a34a"
LIGHT_GREY = "#e5e7eb"
MONTHS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def _fr(x, nd=1):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")


def _dates(s: pd.Series) -> list:
    return [None if pd.isna(v) else pd.Timestamp(v).strftime("%Y-%m-%d") for v in s]


def _note(text: str, y: float = -0.22) -> dict:
    """Ligne d'explication sous le graphe."""
    return {"text": text, "x": 0, "y": y, "xref": "paper", "yref": "paper", "showarrow": False, "xanchor": "left",
            "align": "left", "font": {"size": 11, "color": "#6b7280"}}


def _ratio_colorbar(title: str, ticks=(1 / 3, 0.5, 1, 2, 3)) -> dict:
    return {"title": {"text": title}, "tickvals": [float(np.log2(t)) for t in ticks],
            "ticktext": [f"×{_fr(t, 2 if t < 0.5 else 1)}" for t in ticks]}


# =========================================================================== analyses de diagnostic
@register_figure("funnel")
def funnel_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Nuage volume × ppM, ppM moyen et entonnoir des limites 95 % / 99,8 % (axe des volumes logarithmique)."""
    by, mean = spec.get("by", "groupe"), float(spec.get("mean_ppm", 0))
    vol = df["volume"].to_numpy(float)
    xs = np.logspace(np.log10(max(vol.min() * 0.8, 1)), np.log10(vol.max() * 1.25), 160)
    p = mean / 1e6

    def lim(q):
        return [round(float(v), 3) for v in poisson.ppf(q, xs * p) / xs * 1e6]

    x = [round(float(v), 3) for v in xs]
    traces = [
        {"type": "scatter", "x": x, "y": lim(0.001), "mode": "lines", "line": {"color": GREY, "width": 1},
         "showlegend": False, "hoverinfo": "skip"},
        {"type": "scatter", "x": x, "y": lim(0.999), "mode": "lines", "line": {"color": GREY, "width": 1},
         "fill": "tonexty", "fillcolor": "rgba(229,231,235,0.55)", "name": "zone 99,8 %", "hoverinfo": "skip"},
        {"type": "scatter", "x": x, "y": lim(0.025), "mode": "lines",
         "line": {"color": GREY, "width": 1, "dash": "dash"}, "showlegend": False, "hoverinfo": "skip"},
        {"type": "scatter", "x": x, "y": lim(0.975), "mode": "lines", "line": {"color": GREY, "width": 1, "dash": "dash"},
         "fill": "tonexty", "fillcolor": "rgba(209,213,219,0.55)", "name": "zone 95 %", "hoverinfo": "skip"},
        {"type": "scatter", "x": [x[0], x[-1]], "y": [mean, mean], "mode": "lines", "line": {"color": DARK, "width": 1.5},
         "name": f"ppM moyen ({_fr(mean, 0)})", "hoverinfo": "skip"},
    ]
    groups = [("dans la norme", BLUE, 7, False), ("en dessous", BLUE, 7, False),
              ("au-dessus 95 %", ORANGE, 9, False), ("au-dessus 99,8 %", RED, 11, True)]
    for status, color, size, label in groups:
        g = df[df["status"] == status]
        if g.empty:
            continue
        tr = {"type": "scatter", "x": _col(g, "volume"), "y": _col(g, "ppm"), "name": status,
              "mode": "markers+text" if label else "markers", "marker": {"color": color, "size": size,
                                                                          "opacity": 0.85},
              "customdata": [[str(a), _fr(s)] for a, s in zip(g[by], g["sigma"])],
              "hovertemplate": "%{customdata[0]}<br>volume %{x:,.0f}<br>%{y:.0f} ppM<br>%{customdata[1]}σ"
                               "<extra></extra>"}
        if label:
            tr["text"] = [str(v) for v in g[by]]
            tr["textposition"] = "top right"
            tr["textfont"] = {"color": RED, "size": 11}
        traces.append(tr)
    ymax = max(float(df["ppm"].max()) * 1.15, mean * 3)
    layout["xaxis"].update({"type": "log", "title": {"text": "Volume sur la fenêtre (échelle log)"}})
    layout["yaxis"].update({"title": {"text": "ppM"}, "range": [0, ymax]})
    layout["legend"] = {"orientation": "h", "y": -0.18}
    layout["annotations"] = [_note("L'entonnoir se resserre quand le volume augmente : un petit volume peut avoir un "
                                   "ppM élevé par hasard. Seuls les points hors de la zone sont de vraies anomalies.",
                                   -0.32)]
    layout["margin"]["b"] = 110
    return {"data": traces, "layout": layout}


@register_figure("waterfall")
def waterfall_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Cascade : ppM période 0 → effet mix → effets taux des segments → interaction → ppM période 1."""
    by = spec.get("by", "segment")
    p0 = df["returns_0"].sum() / df["exposure_0"].sum() * 1e6
    p1 = df["returns_1"].sum() / df["exposure_1"].sum() * 1e6
    rates = df.set_index(by)["rate_effect"]
    main = rates.reindex(rates.abs().sort_values(ascending=False).index)
    shown, rest = main.iloc[:7], main.iloc[7:]
    items = [("ppM avant", p0, "absolute"), ("Effet mix", float(df["mix_effect"].sum()), "relative")]
    items += [(f"Taux {k}", float(v), "relative") for k, v in shown.items()]
    if len(rest):
        items.append((f"Taux autres ({len(rest)})", float(rest.sum()), "relative"))
    items += [("Interaction", float(df["interaction"].sum()), "relative"), ("ppM après", p1, "total")]
    trace = {"type": "waterfall", "x": [i[0] for i in items], "y": [round(i[1], 4) for i in items],
             "measure": [i[2] for i in items],
             "text": [(_fr(v) if m != "relative" else f"{'+' if v >= 0 else ''}{_fr(v)}") for _, v, m in items],
             "textposition": "outside", "connector": {"line": {"color": GREY, "width": 1}},
             "increasing": {"marker": {"color": RED}}, "decreasing": {"marker": {"color": GREEN}},
             "totals": {"marker": {"color": DARK}}, "showlegend": False}
    lo = min(p0, p1) - abs(p1 - p0) * 0.6 - 0.05 * max(p0, p1)
    hi = max(p0, p1) + abs(p1 - p0) * 0.4 + 0.08 * max(p0, p1)
    layout["yaxis"].update({"title": {"text": "ppM"}, "range": [max(lo, 0), hi]})
    layout["xaxis"]["title"] = {"text": ""}
    layout["annotations"] = [_note("Rouge : fait monter le ppM, vert : le fait baisser. Effet mix = changement de "
                                   f"répartition des volumes entre {by} ; effet taux = évolution du ppM d'un {by}.")]
    layout["margin"]["b"] = 90
    return {"data": [trace], "layout": layout}


@register_figure("changepoint")
def changepoint_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """ppM par mois de fabrication, niveaux avant / après et date de la rupture."""
    age = spec.get("age_months", 6)
    traces = [{"type": "scatter", "x": _dates(df["month"]), "y": _col(df, "ppm"), "mode": "markers",
               "marker": {"color": BLUE, "size": 8}, "name": f"ppM à {age} mois d'âge",
               "hovertemplate": "fabrication %{x|%m/%Y}<br>%{y:.0f} ppM<extra></extra>"}]
    shapes, notes = [], []
    if (df["segment"] == "après").any():
        b, a = df[df["segment"] == "avant"], df[df["segment"] == "après"]
        pb, pa = float(b["fitted_ppm"].iloc[0]), float(a["fitted_ppm"].iloc[0])
        traces += [{"type": "scatter", "x": _dates(b["month"].iloc[[0, -1]]), "y": [pb, pb], "mode": "lines",
                    "line": {"color": DARK, "width": 3}, "name": f"niveau avant ({_fr(pb, 0)} ppM)"},
                   {"type": "scatter", "x": _dates(a["month"].iloc[[0, -1]]), "y": [pa, pa], "mode": "lines",
                    "line": {"color": RED, "width": 3}, "name": f"niveau après ({_fr(pa, 0)} ppM)"}]
        cut = (a["month"].iloc[0] - pd.Timedelta(days=15)).strftime("%Y-%m-%d")
        shapes.append({"type": "line", "xref": "x", "yref": "paper", "x0": cut, "x1": cut, "y0": 0, "y1": 1,
                       "line": {"color": RED, "width": 2, "dash": "dash"}})
        notes.append({"x": cut, "y": 1.02, "xref": "x", "yref": "paper", "showarrow": False, "xanchor": "left",
                      "text": f"<b>rupture : fabrication de {a['month'].iloc[0]:%m/%Y} "
                              f"(×{_fr(pa / pb if pb else float('nan'))})</b>", "font": {"color": RED, "size": 12}})
    layout["xaxis"].update({"title": {"text": "Mois de fabrication"}, "type": "date", "tickformat": "%m/%Y"})
    layout["yaxis"].update({"title": {"text": f"ppM à {age} mois d'âge"}, "rangemode": "tozero"})
    layout["shapes"] = shapes
    layout["annotations"] = notes + [_note("Chaque mois de fabrication est mesuré au même âge : les mois récents sont "
                                           "comparables aux anciens. La date sert à chercher la cause côté usine.")]
    layout["margin"].update({"t": 70, "b": 90})
    return {"data": traces, "layout": layout}


@register_figure("cusum")
def cusum_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """En haut : ppM mensuel et taux de référence. En bas : statistique CUSUM, seuil et première alerte."""
    by = spec.get("by")
    h = float(df["threshold"].iloc[0]) if "threshold" in df.columns and len(df) else float(spec.get("threshold", 5))
    if by:
        order = (df.groupby(by)["cusum"].max().sort_values(ascending=False).index[:8])
        groups = [(str(g), df[df[by] == g]) for g in order]
    else:
        groups = [("", df)]
    traces, notes = [], []
    for i, (name, g) in enumerate(groups):
        c = BLUE if not by else PALETTE[i % len(PALETTE)]
        label = name or "ppM mensuel"
        traces.append({"type": "scatter", "x": _dates(g["month"]), "y": _col(g, "ppm"), "mode": "lines+markers",
                       "line": {"color": c, "width": 2}, "marker": {"size": 4}, "name": label, "legendgroup": label,
                       "hovertemplate": "%{x|%m/%Y}<br>%{y:.0f} ppM<extra>" + label + "</extra>"})
        traces.append({"type": "scatter", "x": _dates(g["month"]), "y": _col(g, "cusum"), "mode": "lines",
                       "line": {"color": RED if not by else c, "width": 2.4}, "xaxis": "x2", "yaxis": "y2",
                       "fill": "tozeroy" if not by else "none", "fillcolor": "rgba(220,38,38,0.12)",
                       "name": "CUSUM" if not by else label, "legendgroup": label, "showlegend": False,
                       "hovertemplate": "%{x|%m/%Y}<br>CUSUM %{y:.1f}<extra>" + label + "</extra>"})
        if g["alarm"].any():
            first = g[g["alarm"]].iloc[0]
            traces.append({"type": "scatter", "x": [pd.Timestamp(first["month"]).strftime("%Y-%m-%d")],
                           "y": [float(first["cusum"])], "mode": "markers", "xaxis": "x2", "yaxis": "y2",
                           "marker": {"color": RED, "size": 13, "line": {"color": "white", "width": 2}},
                           "showlegend": False, "hoverinfo": "skip"})
            if not by:
                notes.append({"x": pd.Timestamp(first["month"]).strftime("%Y-%m-%d"), "y": float(first["cusum"]),
                              "xref": "x2", "yref": "y2", "ax": -60, "ay": -40, "arrowcolor": RED,
                              "text": f"<b>alerte : {pd.Timestamp(first['month']):%m/%Y}</b>",
                              "font": {"color": RED}, "bgcolor": "white"})
    if not by:
        traces.append({"type": "scatter", "x": _dates(df["month"]), "y": _col(df, "reference_ppm"), "mode": "lines",
                       "line": {"color": DARK, "width": 1.2, "dash": "dot"}, "name": "taux de référence"})
    layout["xaxis"].update({"anchor": "y", "showticklabels": False, "title": {"text": ""}, "type": "date"})
    layout["xaxis2"] = {"anchor": "y2", "matches": "x", "type": "date", "tickformat": "%m/%Y",
                        "gridcolor": "#eef0f3"}
    layout["yaxis"].update({"domain": [0.55, 1], "title": {"text": "ppM"}, "rangemode": "tozero"})
    layout["yaxis2"] = {"domain": [0, 0.42], "title": {"text": "CUSUM"}, "gridcolor": "#eef0f3",
                        "rangemode": "tozero"}
    layout["shapes"] = [{"type": "line", "xref": "paper", "yref": "y2", "x0": 0, "x1": 1, "y0": h, "y1": h,
                         "line": {"color": RED, "width": 1.5, "dash": "dash"}}]
    layout["annotations"] = notes + [_note("Le CUSUM additionne les petits excès mois après mois : une dérive lente "
                                           "déclenche l'alerte (ligne rouge) bien avant qu'un mois isolé ne dépasse "
                                           "un seuil fixe.", -0.16)]
    layout["height"] = 560
    layout["legend"] = {"orientation": "h", "y": 1.08}
    layout["margin"].update({"t": 80, "b": 80})
    return {"data": traces, "layout": layout}


@register_figure("anomaly_matrix")
def anomaly_matrix_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Carte ligne × colonne du rapport observé / attendu ; les cases signalées sont encadrées."""
    rows, cols = spec.get("rows"), spec.get("cols")
    rlab = list(dict.fromkeys(df[rows].astype(str)))
    clab = sorted(df[cols].astype(str).unique())
    d = df.assign(_r=df[rows].astype(str), _c=df[cols].astype(str))
    ratio = d.pivot(index="_r", columns="_c", values="ratio").reindex(index=rlab, columns=clab)
    flag = d.pivot(index="_r", columns="_c", values="flagged").reindex(index=rlab, columns=clab)
    sig = d.pivot(index="_r", columns="_c", values="sigma").reindex(index=rlab, columns=clab)
    v = ratio.to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.clip(np.log2(v), -1.6, 1.6)
    zl = [[None if not np.isfinite(x) else round(float(x), 4) for x in row] for row in z]
    text = [["" if not np.isfinite(x) else f"×{_fr(x)}" for x in row] for row in v]
    sg = [["" if not np.isfinite(x) else _fr(x) for x in row] for row in sig.to_numpy(float)]
    heat = {"type": "heatmap", "x": clab, "y": rlab, "z": zl, "text": text, "texttemplate": "%{text}",
            "customdata": sg, "colorscale": "RdBu", "reversescale": True, "zmin": -1.6, "zmax": 1.6, "zmid": 0,
            "xgap": 2, "ygap": 2, "colorbar": _ratio_colorbar("observé / attendu"),
            "hovertemplate": "%{y} × %{x}<br>%{text} (%{customdata}σ)<extra></extra>"}
    shapes = []
    for i, r in enumerate(rlab):
        for j, c in enumerate(clab):
            f = flag.iat[i, j]
            if isinstance(f, (bool, np.bool_)) and f:
                shapes.append({"type": "rect", "xref": "x", "yref": "y", "x0": j - 0.5, "x1": j + 0.5,
                               "y0": i - 0.5, "y1": i + 0.5, "line": {"color": DARK, "width": 3}})
    layout["xaxis"].update({"title": {"text": cols}, "side": "bottom", "gridcolor": "white"})
    layout["yaxis"].update({"title": {"text": rows}, "autorange": "reversed", "gridcolor": "white"})
    layout["shapes"] = shapes
    layout["height"] = max(320, 140 + 26 * len(rlab))
    layout["annotations"] = [_note(f"Attendu = niveau propre du {rows} × niveau de la {cols} : une {cols} qui retourne "
                                   f"plus pour tous ne crée pas d'alerte. Cadre = écart significatif.",
                                   -110 / layout["height"])]
    layout["margin"]["b"] = 110
    return {"data": [heat], "layout": layout}


@register_figure("chain_ladder")
def chain_ladder_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """ppM observé (plein) + retours encore à venir (hachuré) par trimestre de fabrication, intervalle 90 %."""
    ref = spec.get("reference_ppm")
    horizon = spec.get("horizon", 12)
    above = df["above_reference"].astype(bool).to_numpy()
    recent = (df["status"] == "trop récente").to_numpy()
    obs_col = [RED if a else (GREY if r else BLUE) for a, r in zip(above, recent)]
    remaining = (df["projected_ppm"] - df["observed_ppm"]).clip(lower=0)
    err_up = (df["upper_ppm"] - df["projected_ppm"]).clip(lower=0)
    err_dn = (df["projected_ppm"] - df["lower_ppm"]).clip(lower=0)
    x = [str(c) for c in df["cohort"]]
    traces = [
        {"type": "bar", "x": x, "y": _col(df, "observed_ppm"), "name": "ppM déjà observé",
         "marker": {"color": obs_col},
         "hovertemplate": "%{x}<br>observé %{y:.0f} ppM<extra></extra>"},
        {"type": "bar", "x": x, "y": [None if not np.isfinite(v) else round(float(v), 3) for v in remaining],
         "name": f"retours à venir (projection à {horizon} trimestres)",
         "marker": {"color": ["rgba(220,38,38,0.18)" if a else "rgba(37,99,235,0.15)" for a in above],
                    "line": {"color": [RED if a else BLUE for a in above], "width": 1.2},
                    "pattern": {"shape": "/", "fgcolor": "#6b7280", "size": 7}},
         "error_y": {"type": "data", "symmetric": False,
                     "array": [None if not np.isfinite(v) else round(float(v), 3) for v in err_up],
                     "arrayminus": [None if not np.isfinite(v) else round(float(v), 3) for v in err_dn],
                     "color": DARK, "thickness": 1.3, "width": 4},
         "customdata": [[_fr(p, 0), _fr(lo, 0), _fr(hi, 0)] for p, lo, hi in
                        zip(df["projected_ppm"], df["lower_ppm"], df["upper_ppm"])],
         "hovertemplate": "%{x}<br>projeté %{customdata[0]} ppM<br>intervalle 90 % : %{customdata[1]} – "
                          "%{customdata[2]}<extra></extra>"},
    ]
    shapes, notes = [], []
    if ref is not None and np.isfinite(ref):
        shapes.append({"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": ref, "y1": ref,
                       "line": {"color": DARK, "width": 1.5, "dash": "dash"}})
        notes.append({"x": 0, "y": ref, "xref": "paper", "yref": "y", "showarrow": False, "xanchor": "left",
                      "yanchor": "bottom", "text": f"niveau habituel {_fr(ref, 0)} ppM", "font": {"size": 11}})
    layout["barmode"] = "stack"
    layout["xaxis"].update({"title": {"text": "Trimestre de fabrication"}, "type": "category"})
    layout["yaxis"].update({"title": {"text": f"ppM cumulé à {horizon} trimestres"}})
    layout["shapes"] = shapes
    layout["annotations"] = notes + [_note("Le profil de développement des cohortes anciennes est appliqué aux récentes "
                                           "(sans hypothèse de loi). Rouge : cohorte qui finira nettement au-dessus du "
                                           "niveau habituel ; gris : trop récente pour projeter.", -0.3)]
    layout["legend"] = {"orientation": "h", "y": 1.1}
    layout["margin"].update({"b": 110, "t": 80})
    return {"data": traces, "layout": layout}


@register_figure("slope")
def slope_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Part de chaque code défaut : période précédente → période récente ; les codes émergents en rouge."""
    top = int(spec.get("top", 12))
    d = df.assign(_m=df[["share_previous", "share_recent"]].max(axis=1))
    d = pd.concat([d[d["emerging"].astype(bool)], d.sort_values("_m", ascending=False)]).drop_duplicates("code")
    d = d.head(top)
    traces, notes = [], []
    for _, r in d.iterrows():
        hot = bool(r["emerging"])
        c, w = (RED, 3.5) if hot else (GREY, 1.6)
        a, b = float(r["share_previous"]) * 100, float(r["share_recent"]) * 100
        traces.append({"type": "scatter", "x": [0, 1], "y": [round(a, 3), round(b, 3)], "mode": "lines+markers",
                       "line": {"color": c, "width": w}, "marker": {"color": c, "size": 8}, "showlegend": False,
                       "name": str(r["code"]),
                       "hovertemplate": f"{r['code']}<br>%{{y:.1f}} % des retours<extra></extra>"})
        notes.append({"x": 0, "y": a, "xref": "x", "yref": "y", "showarrow": False, "xanchor": "right",
                      "text": f"{r['code']}  {_fr(a)} %", "font": {"color": c, "size": 11}, "xshift": -8})
        extra = (f"  ▲ ×{_fr(r['ratio'])} ({_fr(r['sigma'])}σ)" if hot and np.isfinite(r["ratio"]) else
                 "  ▲ nouveau" if hot else "")
        notes.append({"x": 1, "y": b, "xref": "x", "yref": "y", "showarrow": False, "xanchor": "left",
                      "text": f"{'<b>' if hot else ''}{_fr(b)} %{extra}{'</b>' if hot else ''}",
                      "font": {"color": c, "size": 11}, "xshift": 8})
    layout["xaxis"].update({"tickvals": [0, 1], "ticktext": ["période précédente", "période récente"],
                            "range": [-0.9, 1.7], "title": {"text": ""}, "showgrid": False})
    layout["yaxis"].update({"title": {"text": "% des retours"}, "rangemode": "tozero"})
    layout["annotations"] = notes
    layout["height"] = 520
    return {"data": traces, "layout": layout}


@register_figure("season_map")
def season_map_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """En haut : indice saisonnier par mois. En bas : carte année × mois du rapport observé / attendu (saison
    corrigée) ; les mois hors norme sont encadrés."""
    idx = df.groupby("month_num")["seasonal_index"].first().reindex(range(1, 13))
    years = sorted(df["year"].unique())
    piv = df.pivot(index="year", columns="month_num", values="ratio").reindex(index=years, columns=range(1, 13))
    an = df.pivot(index="year", columns="month_num", values="anomaly").reindex(index=years, columns=range(1, 13))
    v = piv.to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.clip(np.log2(v), -0.8, 0.8)
    zl = [[None if not np.isfinite(x) else round(float(x), 4) for x in row] for row in z]
    text = [["" if not np.isfinite(x) else f"×{_fr(x, 2)}" for x in row] for row in v]
    ylab = [str(y) for y in years]
    bars = {"type": "bar", "x": MONTHS_FR, "y": [None if pd.isna(x) else round(float(x), 4) for x in idx],
            "marker": {"color": [RED if (x or 1) >= 1.15 else BLUE if (x or 1) <= 0.87 else GREY for x in idx]},
            "text": ["" if pd.isna(x) else _fr(x, 2) for x in idx], "textposition": "outside",
            "xaxis": "x2", "yaxis": "y2", "showlegend": False, "name": "indice saisonnier",
            "hovertemplate": "%{x} : indice %{y:.2f}<extra></extra>"}
    heat = {"type": "heatmap", "x": MONTHS_FR, "y": ylab, "z": zl, "text": text, "texttemplate": "%{text}",
            "colorscale": "RdBu", "reversescale": True, "zmin": -0.8, "zmax": 0.8, "zmid": 0, "xgap": 2, "ygap": 2,
            "colorbar": {**_ratio_colorbar("observé / attendu", (0.6, 0.8, 1, 1.25, 1.6)), "len": 0.6, "y": 0.3},
            "hovertemplate": "%{x} %{y}<br>%{text} par rapport à l'attendu de la saison<extra></extra>"}
    shapes = []
    for i in range(len(years)):
        for j in range(12):
            f = an.iat[i, j]
            if isinstance(f, (bool, np.bool_)) and f:
                shapes.append({"type": "rect", "xref": "x", "yref": "y", "x0": j - 0.5, "x1": j + 0.5,
                               "y0": i - 0.5, "y1": i + 0.5, "line": {"color": DARK, "width": 3}})
    layout["xaxis"].update({"anchor": "y", "title": {"text": ""}, "gridcolor": "white"})
    layout["yaxis"].update({"domain": [0, 0.6], "autorange": "reversed", "title": {"text": ""}, "gridcolor": "white"})
    layout["xaxis2"] = {"anchor": "y2", "matches": "x", "showticklabels": False}
    layout["yaxis2"] = {"domain": [0.7, 1], "title": {"text": "indice saisonnier"}, "range": [0, max(1.6, float(
        np.nanmax(idx.to_numpy(float))) * 1.25)], "gridcolor": "#eef0f3"}
    layout["shapes"] = shapes + [{"type": "line", "xref": "paper", "yref": "y2", "x0": 0, "x1": 1, "y0": 1, "y1": 1,
                                  "line": {"color": DARK, "width": 1, "dash": "dot"}}]
    layout["annotations"] = [_note("Haut : profil habituel de la saison (1 = mois moyen). Bas : chaque mois rapporté à "
                                   "ce qu'on attendait pour sa saison et le niveau récent ; cadre = mois hors norme.",
                                   -0.12)]
    layout["height"] = max(460, 300 + 40 * len(years))
    layout["margin"]["b"] = 70
    return {"data": [bars, heat], "layout": layout}


# =========================================================================== dive-in
@register_figure("screening")
def screening_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Barres horizontales des critères les plus discriminants (rouge = significatif) avec la modalité qui ressort."""
    d = df.head(int(spec.get("top", 15)))
    sig = d["significant"].astype(bool).to_numpy()
    text = [f"{m} : {_fr(100 * a, 0)} % contre {_fr(100 * b, 0)} %" if s else "" for m, a, b, s in
            zip(d["top_modality"], d["share_target"], d["share_reference"], sig)]
    bar = {"type": "bar", "orientation": "h", "y": [str(c) for c in d["criterion"]], "x": _col(d, "cramer_v"),
           "marker": {"color": [RED if s else GREY for s in sig]}, "text": text, "textposition": "outside",
           "cliponaxis": False, "showlegend": False,
           "hovertemplate": "%{y}<br>V de Cramér %{x:.2f}<extra></extra>"}
    layout["xaxis"].update({"title": {"text": "force de l'écart (V de Cramér : 0 = aucun, 1 = total)"},
                            "range": [0, max(float(d["cramer_v"].max()) * 2.4, 0.1)]})
    layout["yaxis"].update({"autorange": "reversed", "title": {"text": ""}})
    layout["height"] = max(320, 120 + 30 * len(d))
    layout["annotations"] = [_note("Rouge : critère significatif après correction pour le nombre de critères testés ; "
                                   "à droite, la modalité qui ressort (part cible contre part témoin).",
                                   -90 / layout["height"])]
    layout["margin"].update({"l": 170, "b": 90})
    return {"data": [bar], "layout": layout}


@register_figure("strata")
def strata_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Part des retours cible / témoin dans chaque strate, avec la sur-représentation."""
    labels = [s.replace(" × ", "<br>× ") for s in df["strata"].astype(str)]
    lift = ["×50 et plus" if not np.isfinite(v) or v >= 50 else f"×{_fr(v)}" for v in df["lift"]]
    traces = [
        {"type": "bar", "orientation": "h", "y": labels, "x": [round(100 * float(v), 3) for v in df["share_target"]],
         "name": "retours de la cible", "marker": {"color": RED}, "text": lift, "textposition": "outside",
         "cliponaxis": False, "hovertemplate": "%{y}<br>%{x:.1f} % des retours de la cible<extra></extra>"},
        {"type": "bar", "orientation": "h", "y": labels,
         "x": [round(100 * float(v), 3) for v in df["share_reference"]], "name": "retours du témoin",
         "marker": {"color": GREY}, "hovertemplate": "%{y}<br>%{x:.1f} % des retours du témoin<extra></extra>"},
    ]
    layout["barmode"] = "group"
    layout["xaxis"].update({"title": {"text": "part des retours (%)"},
                            "range": [0, float(df["share_target"].max()) * 118 if len(df) else 100]})
    layout["yaxis"].update({"autorange": "reversed", "title": {"text": ""}})
    layout["height"] = max(340, 140 + 62 * len(df))
    layout["legend"] = {"orientation": "h", "y": 1.06}
    layout["margin"].update({"l": 290, "t": 70})
    return {"data": traces, "layout": layout}


@register_figure("cramer_map")
def cramer_map_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Matrice des liens entre critères (V de Cramér), critères liés côte à côte."""
    crit = spec.get("criteria") or sorted(set(df["criterion_a"]) | set(df["criterion_b"]))
    n = len(crit)
    pos = {c: i for i, c in enumerate(crit)}
    m = np.full((n, n), np.nan)
    for a, b, v in df[["criterion_a", "criterion_b", "cramer_v"]].values:
        if a in pos and b in pos:
            m[pos[a], pos[b]] = m[pos[b], pos[a]] = v
    zl = [[None if not np.isfinite(x) else round(float(x), 4) for x in row] for row in m]
    text = [["" if not np.isfinite(x) else _fr(x, 2) for x in row] for row in m]
    heat = {"type": "heatmap", "x": crit, "y": crit, "z": zl, "text": text, "texttemplate": "%{text}",
            "colorscale": "Blues", "zmin": 0, "zmax": 1, "xgap": 1, "ygap": 1,
            "colorbar": {"title": {"text": "V de Cramér"}},
            "hovertemplate": "%{y} × %{x}<br>V = %{z:.2f}<extra></extra>"}
    layout["xaxis"].update({"tickangle": -40, "title": {"text": ""}, "gridcolor": "white"})
    layout["yaxis"].update({"autorange": "reversed", "title": {"text": ""}, "gridcolor": "white"})
    layout["height"] = max(420, 180 + 32 * n)
    layout["annotations"] = [_note(f"Au-delà de {_fr(spec.get('threshold', 0.6))}, deux critères racontent la même "
                                   "histoire : n'en garder qu'un pour conclure.", -150 / layout["height"])]
    layout["margin"].update({"l": 170, "b": 150})
    return {"data": [heat], "layout": layout}


@register_figure("sankey")
def sankey_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Parcours des retours d'une étape (critère) à l'autre ; chemin principal en rouge."""
    steps = list(spec.get("steps") or dict.fromkeys(list(df["step_from"]) + list(df["step_to"])))
    main = list(spec.get("main_path") or [])
    nodes: dict[tuple[str, str], int] = {}
    labels, colors = [], []
    for s in steps:
        vals = pd.concat([df.loc[df["step_from"] == s, ["value_from", "returns"]].rename(columns={"value_from": "v"}),
                          df.loc[df["step_to"] == s, ["value_to", "returns"]].rename(columns={"value_to": "v"})])
        for v in vals.groupby("v")["returns"].sum().sort_values(ascending=False).index:
            nodes[(s, str(v))] = len(labels)
            labels.append(str(v))
            on_main = len(main) == len(steps) and main[steps.index(s)] == str(v)
            colors.append(RED if on_main else "#6b7280")
    src, tgt, val, lc = [], [], [], []
    for a, va, b, vb, n, hi in df[["step_from", "value_from", "step_to", "value_to", "returns", "highlighted"]].values:
        src.append(nodes[(a, str(va))])
        tgt.append(nodes[(b, str(vb))])
        val.append(float(n))
        lc.append("rgba(220,38,38,0.5)" if bool(hi) else "rgba(156,163,175,0.35)")
    trace = {"type": "sankey", "arrangement": "snap",
             "node": {"label": labels, "color": colors, "pad": 14, "thickness": 16, "line": {"width": 0}},
             "link": {"source": src, "target": tgt, "value": val, "color": lc}}
    k = max(len(steps) - 1, 1)
    layout["annotations"] = [{"text": f"<b>{s}</b>", "x": i / k, "y": 1.06, "xref": "paper", "yref": "paper",
                              "showarrow": False, "xanchor": "center" if 0 < i < k else ("left" if i == 0 else "right"),
                              "font": {"size": 12}} for i, s in enumerate(steps)]
    layout["annotations"].append(_note("En rouge : modalités et liens sur-représentés par rapport au témoin ; "
                                       "nœuds rouges = chemin principal.", -0.08))
    layout["height"] = 560
    layout["margin"].update({"t": 90, "b": 60})
    for k_ in ("xaxis", "yaxis"):
        layout.pop(k_, None)
    return {"data": [trace], "layout": layout}
