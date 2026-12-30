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

from .viz import etiquettes_liees, couleur_annee, PALETTE, _col, _rgba, register_figure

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
    surligne = spec.get("highlight")
    cibles = ({str(v) for v in (surligne if isinstance(surligne, (list, tuple, set)) else [surligne])}
              if surligne is not None else set())
    est_cible = df[by].astype(str).isin(cibles)
    groups = [("dans la norme", BLUE, 7, False), ("en dessous", BLUE, 7, False),
              ("au-dessus 95 %", ORANGE, 9, False), ("au-dessus 99,8 %", RED, 11, True)]
    for status, color, size, label in groups:
        g = df[(df["status"] == status) & ~est_cible]           # l'élément surligné a son propre point
        if g.empty:
            continue
        tr = {"type": "scatter", "x": _col(g, "volume"), "y": _col(g, "ppm"), "name": status,
              "mode": "markers+text" if label else "markers", "marker": {"color": color, "size": size,
                                                                          "opacity": 0.85},
              "customdata": [[str(a), _fr(s)] for a, s in zip(g[by], g["sigma"])],
              "hovertemplate": "%{customdata[0]}<br>volume %{x:,.0f}<br>%{y:.0f} ppM<br>%{customdata[1]}σ"
                               "<extra></extra>"}
        if label:
            imp = g["improved"].astype(bool) if "improved" in g.columns else pd.Series(False, index=g.index)
            tr["text"] = ["" if i else str(v) for v, i in zip(g[by], imp)]
            tr["textposition"] = "top right"
            tr["textfont"] = {"color": RED, "size": 11}
        traces.append(tr)
    if cibles:
        h = df[est_cible]
        if not h.empty:
            traces.append({"type": "scatter", "x": _col(h, "volume"), "y": _col(h, "ppm"), "mode": "markers+text",
                           "name": ", ".join(str(v) for v in h[by]), "text": [str(v) for v in h[by]],
                           "textposition": "top center", "textfont": {"size": 12, "color": "#111111"},
                           "marker": {"size": 15, "color": LAW_L_HIGHLIGHT, "line": {"width": 2, "color": "#111111"}},
                           "customdata": [[_fr(s), st] for s, st in zip(h["sigma"], h["status"])],
                           "hovertemplate": "%{text}<br>volume %{x:,.0f}<br>%{y:.0f} ppM<br>%{customdata[0]}σ — "
                                            "%{customdata[1]}<extra></extra>"})
    notes = []
    if spec.get("simulation") and "improved" in df.columns:
        a = df[df["improved"].astype(bool)]
        traces.append({"type": "scatter", "x": _col(a, "volume"), "y": _col(a, "ppm_before"), "mode": "markers",
                       "name": "Position actuelle (avant amélioration)",
                       "marker": {"size": 14, "color": "rgba(0,0,0,0)", "line": {"width": 2, "color": "#6b7280"}},
                       "hovertext": [str(v) for v in a[by]],
                       "hovertemplate": "%{hovertext} — aujourd'hui<br>%{y:.0f} ppM<extra></extra>"})
        traces.append({"type": "scatter", "x": _col(a, "volume"), "y": _col(a, "ppm"), "mode": "markers+text",
                       "name": "Avec l'amélioration", "text": [str(v) for v in a[by]],
                       "textposition": "middle right", "textfont": {"size": 11, "color": "#111111"},
                       "marker": {"size": 13, "color": LAW_L_HIGHLIGHT, "line": {"width": 2, "color": "#111111"}},
                       "hovertemplate": "%{text} — simulé<br>%{y:.0f} ppM<extra></extra>"})
        for _, r in a.iterrows():
            notes.append({"x": float(np.log10(r["volume"])), "y": float(r["ppm"]),
                          "ax": float(np.log10(r["volume"])), "ay": float(r["ppm_before"]),
                          "xref": "x", "yref": "y", "axref": "x", "ayref": "y", "showarrow": True, "arrowhead": 3,
                          "arrowsize": 1.3, "arrowwidth": 2, "arrowcolor": "#1E8A3E", "standoff": 8,
                          "startstandoff": 8, "text": ""})
        df = pd.concat([df, a.assign(ppm=a["ppm_before"])])        # axe assez haut pour l'ancienne position
    ymax = max(float(df["ppm"].max()) * 1.15, mean * 3)
    layout["xaxis"].update({"type": "log", "title": {"text": "Volume sur la fenêtre (échelle log)"}})
    layout["yaxis"].update({"title": {"text": "ppM"}, "range": [0, ymax]})
    layout["legend"] = {"orientation": "h", "y": -0.18}
    layout["annotations"] = [_note("L'entonnoir se resserre quand le volume augmente : un petit volume peut avoir un "
                                   "ppM élevé par hasard. Seuls les points hors de la zone sont de vraies anomalies.",
                                   -0.42 if notes else -0.32)] + notes
    layout["margin"]["b"] = 140 if notes else 110
    return {"data": traces, "layout": layout}


@register_figure("waterfall")
def waterfall_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Cascade : ppM période 0 → effet mix → effets taux des segments → interaction → ppM période 1."""
    by = spec.get("by", "segment")
    contribution = spec.get("mode") == "contribution"
    # ppM global : donné par le KPI (en mode contribution, chaque ligne porte le volume TOTAL : ne pas le sommer)
    p0 = spec.get("ppm_0")
    p1 = spec.get("ppm_1")
    if p0 is None or p1 is None:
        if contribution:
            p0, p1 = float(df["ppm_0"].sum()), float(df["ppm_1"].sum())
        else:
            p0 = df["returns_0"].sum() / df["exposure_0"].sum() * 1e6
            p1 = df["returns_1"].sum() / df["exposure_1"].sum() * 1e6
    rates = df.set_index(by)["rate_effect"]
    main = rates.reindex(rates.abs().sort_values(ascending=False).index)
    shown, rest = main.iloc[:7], main.iloc[7:]
    prefixe = "" if contribution else "Taux "
    nom = spec.get("rate_label", "ppM")
    items = [(f"{nom} avant", p0, "absolute")]
    if not contribution:
        items.append(("Effet mix", float(df["mix_effect"].sum()), "relative"))
    items += [(f"{prefixe}{k}", float(v), "relative") for k, v in shown.items()]
    if len(rest):
        items.append((f"{prefixe}autres ({len(rest)})", float(rest.sum()), "relative"))
    if not contribution:
        items.append(("Interaction", float(df["interaction"].sum()), "relative"))
    items.append((f"{nom} après", p1, "total"))
    trace = {"type": "waterfall", "x": [i[0] for i in items], "y": [round(i[1], 4) for i in items],
             "measure": [i[2] for i in items],
             "text": [(_fr(v) if m != "relative" else f"{'+' if v >= 0 else ''}{_fr(v)}") for _, v, m in items],
             "textposition": "outside", "connector": {"line": {"color": GREY, "width": 1}},
             "increasing": {"marker": {"color": RED}}, "decreasing": {"marker": {"color": GREEN}},
             "totals": {"marker": {"color": DARK}}, "showlegend": False}
    # axe : tout le chemin de la cascade doit être visible (pas seulement le début et la fin)
    niveaux, cumul = [p0, p1], p0
    for _, v, m in items[1:-1]:
        cumul += v
        niveaux.append(cumul)
    bas, haut = min(niveaux), max(niveaux)
    marge = max(haut - bas, 0.05 * haut, 1e-9)
    layout["yaxis"].update({"title": {"text": "ppM" if nom == "ppM" else f"{nom} (ppM)"},
                            "range": [max(bas - 0.6 * marge, 0), haut + 0.25 * marge]})
    layout["xaxis"]["title"] = {"text": ""}
    if contribution:
        texte = (f"Rouge : fait monter le {nom}, vert : le fait baisser. {by} n'existe que dans les retours : chaque "
                 f"barre est la contribution d'un {by} à l'évolution du {nom} (ses retours ÷ volume total), sans effet "
                 "mix.")
    else:
        texte = (f"Rouge : fait monter le {nom}, vert : le fait baisser. Effet mix = changement de "
                 f"répartition des volumes entre {by} ; effet taux = évolution du {nom} d'un {by}.")
    if nom != "ppM":
        texte += " Volume = moyenne des 3 dernières années glissantes (définition de l'IQLE)."
    layout["annotations"] = [_note(texte)]
    layout["margin"]["b"] = 90
    return {"data": [trace], "layout": layout}


@register_figure("changepoint")
def changepoint_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """ppM par mois de fabrication, niveaux avant / après et date de la rupture."""
    age = spec.get("age_quarters", 2)
    traces = [{"type": "scatter", "x": _dates(df["month"]), "y": _col(df, "ppm"), "mode": "markers",
               "marker": {"color": BLUE, "size": 8}, "name": f"ppM à {age} trimestres d'âge",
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
    finies = df["finished_above"].astype(bool).to_numpy() if "finished_above" in df.columns \
        else np.zeros(len(df), bool)
    obs_col = [RED if a else (ORANGE if f else (GREY if r else BLUE)) for a, f, r in zip(above, finies, recent)]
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
    layout["annotations"] = notes + [_note(
        "Le profil de développement des cohortes anciennes est appliqué aux récentes (sans hypothèse de loi).<br>"
        "Rouge : cohorte en cours qui finira nettement au-dessus du niveau habituel (bas de l'intervalle au-dessus "
        "de la ligne).<br>Orange : cohorte terminée au-dessus (même règle) ; gris : trop récente pour projeter.",
        0)]
    # note sous le titre de l'axe, en pixels : elle ne chevauche ni les trimestres ni le titre, quelle que soit la
    # hauteur du graphe ; beaucoup de trimestres : libellés inclinés, note plus bas
    incline = len(x) > 14
    if incline:
        layout["xaxis"]["tickangle"] = -45
    layout["annotations"][-1].update({"yanchor": "top", "yshift": -95 if incline else -58})
    layout["legend"] = {"orientation": "h", "y": 1.1}
    layout["margin"].update({"b": 190 if incline else 150, "t": 80})
    return {"data": traces, "layout": layout}


def _niveau_loi(df: pd.DataFrame, unite: str) -> str:
    """« Loi de délai : CLUSTER_RESULT K1 (T90 16,7 trimestres) » pour le groupe affiché."""
    if "level" not in df.columns or df.empty:
        return ""
    lv = str(df["level"].iloc[0])
    val = str(df["level_value"].iloc[0]) if "level_value" in df.columns else ""
    t90 = df["t90"].iloc[0] if "t90" in df.columns else np.nan
    t90_txt = f" (T90 {_fr(t90, 1)} {unite})" if np.isfinite(t90) else ""
    return f"Loi de délai : {lv} {val}".strip() + t90_txt


_UNITES_TEV = {"Q": "trimestres", "M": "mois", "A": "années"}


@register_figure("tev_bayes")
def tev_bayes_courbes(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Courbes TEV : ppM cumulé par âge, une courbe par cohorte de fabrication. Trait plein = observé,
    pointillé = projection, tirets = cohorte à venir, bande = intervalle ; étiquette en fin de courbe : valeur
    projetée [basse – haute]. ``view="year"`` : une courbe par année de fabrication (somme des cohortes de
    l'année, comme une TEV classique)."""
    unite = _UNITES_TEV.get(spec.get("unit", "Q"), "trimestres")
    pct = int(round(float(spec.get("confidence", 0.95)) * 100))
    by = [c for c in (spec.get("by") or []) if c in df.columns]
    courbes = spec.get("curves") or []
    par_annee = spec.get("view") == "year"
    if par_annee:
        courbes = spec.get("year_curves") or []
        lignes = [{k: v for k, v in c.items() if k not in ("median", "lower", "upper")} for c in courbes]
        dy = pd.DataFrame(lignes) if lignes else pd.DataFrame(columns=by + ["cohort", "status", "age_observed"])
        if by and "_groupe" in dy.columns:            # colonnes de by aux noms de l'utilisateur (le KPI les a
            parts = dy["_groupe"].astype(str).str.split(" / ", n=len(by) - 1, expand=True)   # écrites en canonique)
            for i, b in enumerate(by):
                dy[b] = parts[i] if i in parts.columns else ""
        for b in by:
            dy[b] = dy[b].astype(str)
        refs = df.assign(**{b: df[b].astype(str) for b in by}).groupby(by, sort=False)["reference_ppm"].first() \
            if by else pd.Series({(): df["reference_ppm"].dropna().iloc[0] if df["reference_ppm"].notna().any()
                                  else np.nan})
        dy["reference_ppm"] = [refs.get(tuple(r[b] for b in by) if len(by) > 1 else (r[by[0]] if by else ()), np.nan)
                               for _, r in dy.iterrows()]
        dy["above_reference"] = False
        df = dy
    note_groupe = ""
    if by and len(df):
        groupes = df[by].astype(str).drop_duplicates()
        voulu = spec.get("group")
        if voulu is not None:
            voulu = [str(v) for v in (voulu if isinstance(voulu, (list, tuple)) else [voulu])]
        else:
            avec = df[df["above_reference"].astype(bool)]
            voulu = [str(v) for v in (avec if len(avec) else df)[by].iloc[0]]
        masque = (df[by].astype(str) == voulu).all(axis=1)
        df = df[masque]
        courbes = [c for c in courbes
                   if (c["_groupe"] == " / ".join(voulu) if "_groupe" in c else [str(c.get(b)) for b in by] == voulu)]
        if len(groupes) > 1:
            note_groupe = (f"Groupe affiché : {' / '.join(voulu)} ({len(groupes)} groupes ; "
                           f"res.plot(group=…) pour un autre, res.plot(kind=\"tev_bayes_barres\") pour tous).<br>")
    if not courbes:                                   # rien de projeté : un message, pas des axes vides
        layout["annotations"] = [{"text": "Aucune projection : aucun niveau n'a assez de retours, de recul et de "
                                          "précision pour la loi de délai.<br>Voir level_choice (Détails du "
                                          "calcul) ; charger un niveau plus large ou assouplir les seuils.",
                                  "xref": "paper", "yref": "paper", "x": 0.5, "y": 0.5, "showarrow": False,
                                  "font": {"size": 14, "color": "#6b7280"}}]
        layout["xaxis"] = {**layout.get("xaxis", {}), "visible": False}
        layout["yaxis"] = {**layout.get("yaxis", {}), "visible": False}
        return {"data": [], "layout": layout}
    info = {str(r.cohort): r for r in df.itertuples(index=False)}
    mures_visibles = bool(spec.get("show_mature"))             # cohortes mûres en couleur, comme les autres
    en_cours = ("projetée", "à venir", "mûre") if mures_visibles else ("projetée", "à venir")
    mures = [c for c in courbes if c["cohort"] in info and info[c["cohort"]].status == "mûre"] if mures_visibles else []
    projetees = [c for c in courbes if c["cohort"] in info and info[c["cohort"]].status == "projetée"]
    futures = [c for c in courbes if c["cohort"] in info and info[c["cohort"]].status == "à venir"]
    # lisibilité : les max_cohorts cohortes en cours les plus récentes en couleur (plus toute cohorte en rouge),
    # les autres en gris comme contexte
    n_max = int(spec.get("max_cohorts", 8))
    voulues = spec.get("cohorts")
    if voulues:
        voulues = {str(v) for v in (voulues if isinstance(voulues, (list, tuple)) else [voulues])}
        mises_en_avant = [c for c in mures + projetees + futures if c["cohort"] in voulues]
    else:
        n_fut = min(len(futures), n_max // 2)              # avec des cohortes à venir : moitié / moitié
        n_proj = n_max - n_fut
        mises_en_avant = (projetees[-n_proj:] if n_proj else []) + [
            c for c in (projetees[:-n_proj] if n_proj else projetees) if bool(info[c["cohort"]].above_reference)] \
            + futures[:n_fut]
        mises_en_avant = mures + mises_en_avant             # toutes les mûres en plus, en tête (les plus anciennes)
    noms_avant = {c["cohort"] for c in mises_en_avant}
    caches = len(mures) + len(projetees) + len(futures) - len(noms_avant)
    if caches > 0:
        note_groupe += (f"{caches} cohorte(s) en cours ou à venir en gris "
                        f"(res.plot(cohorts=[…]) ou max_cohorts=… pour les afficher).<br>")
    sans_rouge = [p for p in PALETTE if p != "#ef4444"]     # le rouge est réservé aux cohortes au-dessus
    couleurs = {c["cohort"]: (couleur_annee(c["cohort"]) if par_annee and str(c["cohort"]).isdigit()
                              else sans_rouge[i % len(sans_rouge)])       # années : mêmes couleurs que la TEV
                for i, c in enumerate(mises_en_avant)}
    traces, annotations, shapes = [], [], []
    for c in courbes:
        r = info.get(c["cohort"])
        if r is None:
            continue
        med, lo, hi = c["median"], c["lower"], c["upper"]
        # dernier âge observé (age_observed = nombre d'âges vus) ; -1 : rien d'observé, tout est projeté
        h = min(int(r.age_observed) - 1, len(med) - 1)
        ages = list(range(len(med)))
        hp = max(h, 0)                                   # début de la projection
        if r.status not in en_cours or c["cohort"] not in noms_avant:   # contexte : trait fin gris
            projete = r.status in en_cours
            traces.append({"type": "scatter", "mode": "lines", "x": ages, "y": med, "name": c["cohort"],
                           "legendgroup": "contexte", "showlegend": False,
                           "line": {"color": "#cbd5e1", "width": 1.2, "dash": "dot" if projete else "solid"},
                           "hovertemplate": c["cohort"] + "<br>âge %{x}<br>%{y:.0f} ppM"
                                            + (" (dont projection)" if projete else " (observé)") + "<extra></extra>"})
            continue
        col = RED if bool(r.above_reference) else couleurs[c["cohort"]]
        tiret = "dash" if r.status == "à venir" else "dot"
        traces.append({"type": "scatter", "mode": "lines", "x": ages[hp:] + ages[hp:][::-1],
                       "y": hi[hp:] + lo[hp:][::-1], "fill": "toself", "fillcolor": _rgba(col, 0.13),
                       "line": {"width": 0}, "hoverinfo": "skip", "legendgroup": c["cohort"], "showlegend": False})
        rien_vu = h < 0           # rien d'observé (année incomplète, cohorte à venir) : la légende va à la projection,
        traces.append({"type": "scatter", "mode": "lines+markers", "x": ages[: h + 1], "y": med[: h + 1],   # une
                       "name": c["cohort"], "legendgroup": c["cohort"], "showlegend": not rien_vu,  # trace vide
                       "line": {"color": col, "width": 2.5}, "marker": {"size": 4, "color": col},  # n'en a pas
                       "hovertemplate": c["cohort"] + "<br>âge %{x}<br>%{y:.0f} ppM (observé)<extra></extra>"})
        traces.append({"type": "scatter", "mode": "lines", "x": ages[hp:], "y": med[hp:], "name": c["cohort"],
                       "legendgroup": c["cohort"], "showlegend": rien_vu,
                       "line": {"color": col, "width": 2, "dash": tiret},
                       "customdata": [[a, b] for a, b in zip(lo[hp:], hi[hp:])],
                       "hovertemplate": c["cohort"] + "<br>âge %{x}<br>projeté %{y:.0f} ppM<br>intervalle " + str(pct)
                                        + " % : %{customdata[0]:.0f} – %{customdata[1]:.0f}<extra></extra>"})
        annotations.append({"x": ages[-1], "y": med[-1], "xref": "x", "yref": "y", "showarrow": False,
                            "xanchor": "left", "xshift": 6, "font": {"size": 11, "color": col}, "_groupe": c["cohort"],
                            "text": f"<b>{c['cohort']}</b> ≈ {_fr(med[-1], 0)} [{_fr(lo[-1], 0)} – {_fr(hi[-1], 0)}]"})
    hauteur, marge_h, marge_b = 560, 90, 190
    zone_px = hauteur - marge_h - marge_b                 # hauteur de la zone de tracé, en pixels
    y_haut = max([v for tr in traces for v in (tr.get("y") or []) if isinstance(v, (int, float)) and np.isfinite(v)]
                 + [1.0])
    if annotations:                                       # liées à leur courbe, décalées si trop proches
        x_max = max(float(a["x"]) for a in annotations)
        x_fin = x_max * 1.45 + 1
        # écart vertical : une ligne de texte (16 px) à l'échelle de l'axe, quelle que soit la hauteur des courbes
        ecart = 16 / zone_px * y_haut * 1.08
        # écart horizontal : au-delà du tiret du niveau habituel (26 px de large, centré sur l'horizon)
        traces, annotations = etiquettes_liees(traces, annotations, ecart=ecart, decalage=0.035 * (x_fin + 0.5))
        layout.setdefault("xaxis", {})["range"] = [-0.5, x_fin]     # place des étiquettes dans le graphe
        y_etiq = max([tr["y"][0] for tr in traces if tr.get("mode") == "text" and tr.get("y")] + [0.0])
        if y_etiq + ecart > y_haut * 1.05:                # étiquettes remontées au-dessus des courbes : on les garde
            layout.setdefault("yaxis", {})["range"] = [0, y_etiq + ecart]
    ref = df["reference_ppm"].dropna().iloc[0] if "reference_ppm" in df.columns and df["reference_ppm"].notna().any() \
        else None
    h_proj = int(df["horizon"].dropna().iloc[0]) if "horizon" in df.columns and df["horizon"].notna().any() else None
    if ref is not None and h_proj is not None:
        traces.append({"type": "scatter", "mode": "markers", "x": [h_proj], "y": [ref], "name": "niveau habituel",
                       "marker": {"symbol": "line-ew-open", "size": 26, "color": DARK, "line": {"width": 2}},
                       "hovertemplate": f"niveau habituel à {h_proj} {unite} : {_fr(ref, 0)} ppM<extra></extra>"})
    if h_proj is not None:
        shapes.append({"type": "line", "xref": "x", "yref": "paper", "x0": h_proj, "x1": h_proj, "y0": 0, "y1": 1,
                       "line": {"color": "#9ca3af", "width": 1, "dash": "dash"}})
    layout["xaxis"].update({"title": {"text": f"Âge ({unite} depuis la fabrication)"}})
    layout["yaxis"].update({"title": {"text": "ppM cumulé"}, "rangemode": "tozero"})
    layout["shapes"] = shapes
    niveau = _niveau_loi(df, unite)
    vue = ("Vue par année de fabrication : retours et production des cohortes de l'année additionnés (TEV "
           "classique) ; trait plein tant que toutes les cohortes de l'année sont observées.<br>"
           if par_annee else "")
    layout["annotations"] = annotations + [{
        "xref": "paper", "yref": "paper", "x": 0, "y": 1.08, "showarrow": False, "xanchor": "left",
        "font": {"size": 12, "color": DARK}, "text": f"<b>{niveau}</b>" if niveau else ""}] + [_note(
        note_groupe + vue + f"Trait plein : observé ; pointillé : projection (médiane) ; tirets : cohorte à venir "
        f"(production saisie ou moyenne) ; bande : intervalle {pct} %. Étiquette : ppM projeté à l'horizon "
        f"[bas – haut].<br>{'Gris : cohortes en cours plus anciennes' if mures_visibles else 'Gris : cohortes mûres (et en cours plus anciennes) — show_mature=True pour les colorer'}. Rouge : taux nettement au-dessus "
        f"de la variabilité habituelle entre cohortes ; tiret noir : niveau habituel à l'horizon.", 0)]
    # note sous le titre de l'axe des âges, quelle que soit la hauteur du graphe (décalage en pixels)
    layout["annotations"][-1].update({"yanchor": "top", "yshift": -58})
    layout["legend"] = {"title": {"text": "Année de fabrication" if par_annee else ("Cohorte" if mures_visibles else "Cohorte (en cours / à venir)")},
                        "orientation": "v", "x": 1.02, "y": 1}
    layout["margin"].update({"r": 260, "b": marge_b, "t": marge_h})
    layout["height"] = hauteur                            # assez de place pour les étiquettes de fin de courbe
    return {"data": traces, "layout": layout}


@register_figure("tev_bayes_barres")
def tev_bayes_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """ppM observé (plein) + retours encore à venir (hachuré) par cohorte, intervalle du modèle TEV bayésien."""
    ref = spec.get("reference_ppm")
    horizon = spec.get("horizon", 20)
    unite = _UNITES_TEV.get(spec.get("unit", "Q"), "trimestres")
    a_horizon = "à maturité (T90)" if horizon == "auto" else f"à l'âge {horizon} ({unite})"
    pct = int(round(float(spec.get("confidence", 0.95)) * 100))
    by = [c for c in (spec.get("by") or []) if c in df.columns]
    df = df[df["projected_ppm"].notna()]
    above = df["above_reference"].astype(bool).to_numpy()
    finies = df["finished_above"].astype(bool).to_numpy()
    repli = df["method"].astype(str).str.contains("repli|groupe").to_numpy()
    obs_col = [RED if a else (ORANGE if f else BLUE) for a, f in zip(above, finies)]
    remaining = (df["projected_ppm"] - df["observed_ppm"]).clip(lower=0)
    err_up = (df["upper_ppm"] - df["projected_ppm"]).clip(lower=0)
    err_dn = (df["projected_ppm"] - df["lower_ppm"]).clip(lower=0)
    x = [" ".join([*(str(v) for v in row[:-1]), str(row[-1])]) for row in df[by + ["cohort"]].itertuples(index=False)]

    def num(v):
        return None if not np.isfinite(v) else round(float(v), 3)

    traces = [
        {"type": "bar", "x": x, "y": _col(df, "observed_ppm"), "name": "ppM déjà observé",
         "marker": {"color": obs_col}, "hovertemplate": "%{x}<br>observé %{y:.0f} ppM<extra></extra>"},
        {"type": "bar", "x": x, "y": [num(v) for v in remaining],
         "name": f"retours à venir (projection {a_horizon})",
         "marker": {"color": ["rgba(220,38,38,0.18)" if a else "rgba(37,99,235,0.15)" for a in above],
                    "line": {"color": [RED if a else (GREY if r else BLUE) for a, r in zip(above, repli)],
                             "width": 1.2},
                    "pattern": {"shape": "/", "fgcolor": "#6b7280", "size": 7}},
         "text": [f"{_fr(p, 0)}<br>[{_fr(lo, 0)} – {_fr(hi, 0)}]" if s in ("projetée", "à venir") and len(df) <= 25
                  else ""
                  for p, lo, hi, s in zip(df["projected_ppm"], df["lower_ppm"], df["upper_ppm"], df["status"])],
         "textposition": "outside", "textfont": {"size": 9}, "cliponaxis": False,
         "error_y": {"type": "data", "symmetric": False, "array": [num(v) for v in err_up],
                     "arrayminus": [num(v) for v in err_dn], "color": DARK, "thickness": 1.3, "width": 4},
         "customdata": [[_fr(p, 0), _fr(lo, 0), _fr(hi, 0), str(m), f"{lv} {vv}".strip()] for p, lo, hi, m, lv, vv in
                        zip(df["projected_ppm"], df["lower_ppm"], df["upper_ppm"], df["method"],
                            df["level"] if "level" in df.columns else [""] * len(df),
                            df["level_value"] if "level_value" in df.columns else [""] * len(df))],
         "hovertemplate": "%{x}<br>projeté %{customdata[0]} ppM<br>intervalle " + str(pct)
                          + " % : %{customdata[1]} – %{customdata[2]}<br>méthode : %{customdata[3]}"
                          + "<br>loi de délai : %{customdata[4]}<extra></extra>"},
    ]
    shapes, notes = [], []
    if ref is not None and np.isfinite(ref):
        shapes.append({"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": ref, "y1": ref,
                       "line": {"color": DARK, "width": 1.5, "dash": "dash"}})
        notes.append({"x": 0, "y": ref, "xref": "paper", "yref": "y", "showarrow": False, "xanchor": "left",
                      "yanchor": "bottom", "text": f"niveau habituel {_fr(ref, 0)} ppM", "font": {"size": 11}})
        haut = df["reference_upper_ppm"].dropna() if "reference_upper_ppm" in df.columns else pd.Series(dtype=float)
        if len(haut) and np.isfinite(haut.iloc[0]):
            shapes.append({"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": float(haut.iloc[0]),
                           "y1": float(haut.iloc[0]), "line": {"color": GREY, "width": 1.2, "dash": "dot"}})
    layout["barmode"] = "stack"
    layout["xaxis"].update({"title": {"text": "Cohorte de fabrication"}, "type": "category"})
    layout["yaxis"].update({"title": {"text": f"ppM cumulé {a_horizon}"}})
    layout["shapes"] = shapes
    niveau = _niveau_loi(df, unite) if not by else "Loi de délai : colonne level du tableau (par groupe)"
    layout["annotations"] = notes + [_note(
        f"<b>{niveau}</b>. "
        f"Modèle TEV bayésien : part des pneus qui reviendront × délai de retour Weibull ; barres d'erreur = "
        f"intervalle {pct} %.<br>Rouge : cohorte en cours dont le taux de retour dépasse nettement la variabilité "
        f"habituelle entre cohortes (pointillé) ; orange : cohorte terminée au-dessus.<br>"
        f"Contour gris : projection obtenue par une méthode de repli (non-convergence).",
        -0.55 if by and len(df) > 12 else -0.32)]
    layout["legend"] = {"orientation": "h", "y": 1.1}
    layout["margin"].update({"b": 260 if by and len(df) > 12 else 190, "t": 100})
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


# =========================================================================== taux de retour ATB
LAW_L_POINT, LAW_L_HIGHLIGHT, LAW_L_MEAN, LAW_L_3SIGMA = "#1F4B99", "#F5C400", "#64748B", "#C0392B"


def _ligne_jusqu_en_bas(pente: float, origine: float, x_debut: float, x_droite: float, y_bas: float, n: int = 400):
    """Droite y = pente·x + origine tracée en log-log, de x_debut jusqu'à son passage sous y_bas."""
    x_bas = (y_bas - origine) / pente if pente else np.inf
    x_fin = max(x_droite, x_bas) if np.isfinite(x_bas) and x_bas > 0 else x_droite
    x_debut = max(float(x_debut), 1e-12)
    x_fin = max(float(x_fin), x_debut * (1 + 1e-6))
    x = np.logspace(np.log10(x_debut), np.log10(x_fin), n)
    y = pente * x + origine
    garde = y >= y_bas
    if not garde.any():
        return [], []
    dernier = np.where(garde)[0][-1]
    x, y = x[: dernier + 1], y[: dernier + 1]
    if np.isfinite(x_bas) and x_bas > 0 and x_bas >= x[-1] * 0.999:
        x, y = np.append(x, x_bas), np.append(y, y_bas)
    return [round(float(v), 6) for v in x], [round(float(v), 6) for v in y]


@register_figure("law_l")
def law_l_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Loi L comme dans la webapp ATB : nuage log-log ppM × retours, une bulle par élément (taille ∝ √ventes,
    numéro = rang), droite des moyennes et droite +3σ. ``spec["highlight"]`` : élément(s) affiché(s) en jaune.

    Éléments affichés : dans le périmètre (ventes > seuil) avec retours et ppM > 0 (échelle log).
    """
    by = spec.get("by") or "element"
    mu_ret, mu_ppm, sigma_ret = spec.get("mu_ret"), spec.get("mu_ppm"), spec.get("sigma_ret")
    surligne = spec.get("highlight")
    surligne = set(map(str, surligne if isinstance(surligne, (list, tuple, set)) else [surligne])) \
        if surligne is not None else set()
    couleur_surligne = spec.get("highlight_color", LAW_L_HIGHLIGHT)

    d = df.copy()
    simulation = bool(spec.get("simulation")) and "ppm_sim" in d.columns
    if simulation:            # bulles à leur position simulée ; l'ancienne position est gardée pour la flèche
        d["_ppm_avant"] = pd.to_numeric(d["ppm"], errors="coerce")
        d["_ret_avant"] = pd.to_numeric(d["returns"], errors="coerce")
        d["_rang_avant"] = d["rank"]
        for c in ("returns", "ppm", "fct_l", "rank"):
            d[c] = d[f"{c}_sim"]
    for c in ("sales", "returns", "ppm", "fct_l"):
        d[c] = pd.to_numeric(d.get(c), errors="coerce")
    garde = d.get("in_scope", True) & (d["returns"] > 0) & (d["ppm"] > 0) & d["sales"].notna()
    d = d[garde]
    if d.empty or mu_ret is None or mu_ppm is None:
        layout["annotations"] = [_note("Loi L non affichable : il faut des éléments au-dessus du seuil de ventes "
                                       "avec des retours et un ppM non nuls sur la dernière année glissante "
                                       "(échelle log). Voir les avertissements.", 0.5)]
        layout["xaxis"].update({"visible": False})
        layout["yaxis"].update({"visible": False})
        return {"data": [], "layout": layout}

    # taille des bulles : racine des ventes, ramenée entre 12 et 55 px (comme l'appli ATB)
    racine = np.sqrt(np.clip(d["sales"].to_numpy(float), 0, None))
    tailles = 12 + (racine - racine.min()) / (racine.max() - racine.min() + 1e-9) * (55 - 12)

    ameliores = d[d["improved"].astype(bool)] if simulation and "improved" in d.columns else d.iloc[0:0]
    x_min = float(min(d["ppm"].min(), ameliores["_ppm_avant"].min() if len(ameliores) else np.inf))
    x_max = float(max(d["ppm"].max(), ameliores["_ppm_avant"].max() if len(ameliores) else -np.inf))
    y_min = float(min(d["returns"].min(), ameliores["_ret_avant"].min() if len(ameliores) else np.inf))
    y_max = float(max(d["returns"].max(), ameliores["_ret_avant"].max() if len(ameliores) else -np.inf))
    x_axe_min = 10 ** (np.floor(np.log10(x_min)) - spec.get("left_decades", 1))
    x_axe_max = 10 ** (np.ceil(np.log10(x_max)) + spec.get("right_decades", 0))
    y_axe_min = max(10 ** (np.floor(np.log10(y_min)) - spec.get("bottom_decades", 1)), 1e-12)

    pente = -float(mu_ret) / float(mu_ppm)
    x_moy, y_moy = _ligne_jusqu_en_bas(pente, float(mu_ret), x_axe_min, x_max, y_axe_min)
    sigma_ok = sigma_ret is not None and pd.notna(sigma_ret) and len(d) >= 2
    origine_3s = float(mu_ret) + 3.0 * float(sigma_ret) if sigma_ok else float(mu_ret)
    x_3s, y_3s = _ligne_jusqu_en_bas(pente, origine_3s, x_axe_min, x_max, y_axe_min) if sigma_ok else ([], [])
    y_axe_max = 10 ** np.ceil(np.log10(max(y_max, origine_3s)))

    rangs = ["" if pd.isna(r) else str(int(r)) for r in d.get("rank", pd.Series([pd.NA] * len(d), index=d.index))]
    noms = [str(v) for v in d[by]] if by in d.columns else [str(i) for i in d.index]
    if len(ameliores):          # un élément simulé est toujours mis en évidence
        surligne = surligne | {str(v) for v in ameliores[by]}
    en_jaune = [n in surligne for n in noms]
    if any(en_jaune):           # bulles jaunes dessinées en dernier : jamais cachées par les autres
        ordre = np.argsort(np.array(en_jaune, dtype=int), kind="stable")
        d = d.iloc[ordre]
        tailles, rangs = tailles[ordre], [rangs[i] for i in ordre]
        noms, en_jaune = [noms[i] for i in ordre], [en_jaune[i] for i in ordre]
    points = {
        "type": "scatter", "x": _col(d, "ppm"), "y": _col(d, "returns"), "mode": "markers+text",
        "text": rangs, "textposition": "middle center",
        "textfont": {"family": "Arial Black", "size": 11,
                     "color": ["#111111" if j else "#FFFFFF" for j in en_jaune]},
        "hovertext": noms,
        "customdata": [[float(s), float(r), float(p), None if pd.isna(f) else round(float(f), 3), rg]
                       for s, r, p, f, rg in zip(d["sales"], d["returns"], d["ppm"], d["fct_l"], rangs)],
        "hovertemplate": ("<b>%{hovertext}</b><br>Ventes : %{customdata[0]:,.0f}<br>Retours : %{customdata[1]:,.0f}"
                          "<br>ppM : %{customdata[2]:,.0f}<br>FctL : %{customdata[3]:.3f}<br>Rang : %{customdata[4]}"
                          "<extra></extra>"),
        "marker": {"size": [round(float(t), 1) for t in tailles], "opacity": 0.85,
                   "color": [couleur_surligne if j else LAW_L_POINT for j in en_jaune],
                   "line": {"width": [2 if j else 0 for j in en_jaune], "color": "#111111"}},
        "name": f"{by} (ventes > {_fr(spec.get('sales_threshold', 0), 0)})", "showlegend": False,
    }
    traces = [
        points,
        {"type": "scatter", "x": x_moy, "y": y_moy, "mode": "lines", "name": "Droite des moyennes",
         "hoverinfo": "skip", "line": {"color": LAW_L_MEAN}},
        {"type": "scatter", "x": x_3s, "y": y_3s, "mode": "lines", "name": "+3 sigma", "hoverinfo": "skip",
         "line": {"color": LAW_L_3SIGMA, "dash": "dash"}},
    ]
    fleches = []
    if len(ameliores):
        traces.insert(0, {
            "type": "scatter", "x": _col(ameliores, "_ppm_avant"), "y": _col(ameliores, "_ret_avant"),
            "mode": "markers+text", "name": "Position actuelle (avant amélioration)",
            "text": ["" if pd.isna(r) else str(int(r)) for r in ameliores["_rang_avant"]],
            "textposition": "middle center", "textfont": {"size": 10, "color": "#6b7280"},
            "hovertext": [str(v) for v in ameliores[by]],
            "hovertemplate": "<b>%{hovertext}</b> — aujourd'hui<br>%{x:,.0f} ppM · %{y:,.0f} retours<extra></extra>",
            "marker": {"size": 22, "color": "rgba(0,0,0,0)", "line": {"width": 2, "color": "#6b7280"},
                       "symbol": "circle"}})
        for _, r in ameliores.iterrows():
            if pd.isna(r["_ppm_avant"]) or r["_ppm_avant"] <= 0 or r["_ret_avant"] <= 0:
                continue
            fleches.append({"x": float(np.log10(r["ppm"])), "y": float(np.log10(r["returns"])),
                            "ax": float(np.log10(r["_ppm_avant"])), "ay": float(np.log10(r["_ret_avant"])),
                            "xref": "x", "yref": "y", "axref": "x", "ayref": "y", "showarrow": True,
                            "arrowhead": 3, "arrowsize": 1.3, "arrowwidth": 2, "arrowcolor": "#1E8A3E",
                            "standoff": 12, "startstandoff": 12, "text": ""})
    axe = {"type": "log", "ticks": "outside", "showgrid": True, "gridcolor": "rgba(0,0,0,0.08)",
           "dtick": 1, "tickmode": "linear", "minor": {"showgrid": False}}
    taux = spec.get("rate_label", "IQLE")
    layout["xaxis"] = {**axe, "title": {"text": f"{taux} (ppM)"},
                       "range": [float(np.log10(x_axe_min)), float(np.log10(x_axe_max))]}
    layout["yaxis"] = {**axe, "title": {"text": "Retours"},
                       "range": [float(np.log10(y_axe_min)), float(np.log10(y_axe_max))]}
    layout["legend"] = {"orientation": "h", "y": -0.18}
    layout["height"] = spec.get("height", 560)
    if not sigma_ok:
        traces = traces[:2]
        layout["annotations"] = [_note(
            f"Un seul élément au-dessus du seuil de ventes ({_fr(spec.get('sales_threshold', 0), 0)}) : σ, FctL, "
            "rang et droite +3σ non calculables. Ajoute des ventes / de la production sur d'autres éléments, "
            "ou baisse sales_threshold.", 1.08)]
    # légende : une entrée bleue pour les éléments, une jaune seulement si un élément est mis en évidence
    # (sinon la légende prendrait la couleur de la première bulle)
    traces.append({"type": "scatter", "x": [None], "y": [None], "mode": "markers", "name": points["name"],
                   "marker": {"color": LAW_L_POINT, "size": 12}, "hoverinfo": "skip"})
    if fleches:
        layout["annotations"] = layout.get("annotations", []) + fleches + [_note(
            "Simulation : cercle vide = position actuelle, flèche = position avec l'amélioration ; droites et "
            "rangs recalculés avec la simulation.", -0.27)]
        layout["margin"]["b"] = max(layout["margin"].get("b", 0), 110)
    if any(en_jaune):
        analyses = ", ".join(n for n, j in zip(noms, en_jaune) if j)
        traces.append({"type": "scatter", "x": [None], "y": [None], "mode": "markers",
                       "name": f"Analysé : {analyses}", "hoverinfo": "skip",
                       "marker": {"color": couleur_surligne, "size": 12, "line": {"width": 2, "color": "#111111"}}})
    return {"data": traces, "layout": layout}


# =========================================================================== IQLE projeté
@register_figure("iqle_projection")
def iqle_projection_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """IQLE observé (barres) et projeté : losange + intervalle 90 % (à maturité) ou barre hachurée (prévision)."""
    from .viz import PALETTE

    by, mode, nom = spec.get("by"), spec.get("mode", "maturity"), spec.get("indicator", "IQLE")
    d = df.copy()
    groupes = list(dict.fromkeys(d[by].astype(str))) if by and by in d.columns else ["TOTAL"]
    if not (by and by in d.columns):
        d["_g"] = "TOTAL"
        by = "_g"
    d[by] = d[by].astype(str)
    ordre = (d[["window", "label"]].drop_duplicates().sort_values("window", ascending=False)["label"].tolist())
    traces = []
    for i, g in enumerate(groupes):
        c = PALETTE[i % len(PALETTE)]
        x = d[(d[by] == g) & (d["window"] >= 0)].sort_values("window", ascending=False)
        traces.append({"type": "bar", "x": _col(x, "label"), "y": _col(x, "ppm"), "name": g,
                       "legendgroup": g, "offsetgroup": g, "marker": {"color": c},
                       "hovertemplate": f"{g}<br>%{{x}}<br>observé : %{{y:.0f}} ppM<extra></extra>"})
        if mode == "maturity" and "ppm_proj" in x.columns:
            p = x[x["ppm_proj"].notna()]
            traces.append({
                "type": "scatter", "mode": "markers", "x": _col(p, "label"), "y": _col(p, "ppm_proj"),
                "name": f"{g} à maturité", "legendgroup": g, "offsetgroup": g, "showlegend": False,
                "marker": {"symbol": "diamond", "size": 12, "color": "#111827", "line": {"color": "white", "width": 1.5}},
                "error_y": {"type": "data", "symmetric": False, "color": "#111827", "thickness": 1.6, "width": 6,
                            "array": [round(float(h - v), 3) for h, v in zip(p["ppm_proj_high"], p["ppm_proj"])],
                            "arrayminus": [round(float(v - lo), 3) for lo, v in zip(p["ppm_proj_low"], p["ppm_proj"])]},
                "customdata": [[float(lo), float(hi), float(sh) * 100 if pd.notna(sh) else 0]
                               for lo, hi, sh in zip(p["ppm_proj_low"], p["ppm_proj_high"], p["share_projected"])],
                "hovertemplate": f"{g}<br>%{{x}}<br>à maturité : %{{y:.0f}} ppM [%{{customdata[0]:.0f}} – "
                                 "%{customdata[1]:.0f}]<br>dont %{customdata[2]:.0f} % de retours encore à venir"
                                 "<extra></extra>"})
        if mode == "next_year" and "ppm_proj" in d.columns:
            f = d[(d[by] == g) & (d["window"] < 0)].sort_values("window", ascending=False)
            if len(f):
                v, lo, hi = (f[k].astype(float).tolist() for k in ("ppm_proj", "ppm_proj_low", "ppm_proj_high"))
                traces.append({
                    "type": "bar", "x": _col(f, "label"), "y": v, "name": f"{g} prévision", "legendgroup": g,
                    "offsetgroup": g, "showlegend": False,
                    "marker": {"color": "white", "line": {"color": c, "width": 2},
                               "pattern": {"shape": "/", "fgcolor": c, "solidity": 0.35}},
                    "error_y": {"type": "data", "symmetric": False, "array": [h - x for h, x in zip(hi, v)],
                                "arrayminus": [x - b for b, x in zip(lo, v)], "color": c, "thickness": 1.6,
                                "width": 6},
                    "customdata": [[b, h] for b, h in zip(lo, hi)],
                    "hovertemplate": f"{g}<br>%{{x}}<br>prévision : %{{y:.0f}} ppM [%{{customdata[0]:.0f}} – "
                                     "%{customdata[1]:.0f}]<extra></extra>"})
    legende = ("◆ à maturité (tous les retours des ventes du dénominateur arrivés), trait : intervalle 90 %"
               if mode == "maturity" else "barres hachurées : prévision des années glissantes à venir (scénario), "
                                          "trait : intervalle 90 %")
    layout.update({"barmode": "group", "scattermode": "group", "bargap": 0.25})
    layout["xaxis"].update({"title": {"text": "Année glissante"}, "type": "category",
                            "categoryorder": "array", "categoryarray": ordre})
    layout["yaxis"]["title"] = {"text": f"{nom} (ppM)"}
    layout["annotations"] = [_note(legende)]
    layout["margin"]["b"] = max(layout["margin"].get("b", 0), 90)
    return {"data": traces, "layout": layout}


# =========================================================================== fabrication (CGL, matières)
@register_figure("cgl_completion")
def cgl_completion_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Barres empilées CGL / MACRO seul / aucun code (en % des retours) et courbe des retours exploitables."""
    x = spec.get("x", "period")
    xs = [str(v) for v in df[x]]
    traces = []
    for col, name, color in (("pct_with_cgl", "CGL renseigné", GREEN), ("pct_macro_only", "MACRO seulement", ORANGE),
                             ("pct_no_code", "Aucun code", LIGHT_GREY)):
        traces.append({"type": "bar", "x": xs, "y": _col(df, col), "name": name, "marker": {"color": color},
                       "customdata": _col(df, "returns"),
                       "hovertemplate": "%{x}<br>" + name + " : %{y:.1f} %<br>%{customdata:,.0f} retours"
                                                            "<extra></extra>"})
    if spec.get("found", True) and "pct_found" in df.columns:
        traces.append({"type": "scatter", "x": xs, "y": _col(df, "pct_found"), "mode": "lines+markers",
                       "name": "Exploitables (retrouvés dans PROD_CGL)", "line": {"color": DARK, "width": 2},
                       "hovertemplate": "%{x}<br>exploitables : %{y:.1f} %<extra></extra>"})
    layout["barmode"] = "stack"
    layout["xaxis"].update({"type": "category", "title": {"text": x}})
    layout["yaxis"].update({"title": {"text": "% des retours"}, "range": [0, 102]})
    layout["annotations"] = [_note("Seuls les retours exploitables (code CGL, sinon MACRO, retrouvé dans la production "
                                   "par CGL pour la même usine) entrent dans les ppM par CGL et par matière.", -0.32)]
    layout["margin"]["b"] = 110
    return {"data": traces, "layout": layout}


@register_figure("prod_compare")
def prod_compare_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Production mensuelle PROD_CGL et F_PRODUCTION (courbes) et écart en % (barres, axe de droite)."""
    tol = float(spec.get("tolerance_pct", 10))
    x = _dates(df["month"])
    gap = df["gap_pct"].to_numpy(float)
    colors = [GREY if not np.isfinite(g) or abs(g) <= tol else (RED if g > 0 else BLUE) for g in gap]
    traces = [
        {"type": "bar", "x": x, "y": [None if not np.isfinite(g) else round(float(g), 2) for g in gap],
         "name": "Écart PROD_CGL / F_PRODUCTION (%)", "yaxis": "y2", "marker": {"color": colors, "opacity": 0.45},
         "hovertemplate": "%{x|%m/%Y}<br>écart %{y:.1f} %<extra></extra>"},
        {"type": "scatter", "x": x, "y": _col(df, "production"), "mode": "lines+markers", "name": "F_PRODUCTION",
         "line": {"color": DARK, "width": 2}, "hovertemplate": "%{x|%m/%Y}<br>F_PRODUCTION %{y:,.0f}<extra></extra>"},
        {"type": "scatter", "x": x, "y": _col(df, "prod_cgl"), "mode": "lines+markers", "name": "PROD_CGL",
         "line": {"color": GREEN, "width": 2, "dash": "dot"},
         "hovertemplate": "%{x|%m/%Y}<br>PROD_CGL %{y:,.0f}<extra></extra>"},
    ]
    lim = max(tol * 2, float(np.nanmax(np.abs(gap))) * 1.1 if np.isfinite(gap).any() else tol * 2)
    layout["yaxis"].update({"title": {"text": "Pneus produits"}, "rangemode": "tozero"})
    layout["yaxis2"] = {"overlaying": "y", "side": "right", "title": {"text": "Écart (%)"}, "showgrid": False,
                        "range": [-lim, lim], "zeroline": True, "zerolinecolor": "#d1d5db",
                        "tickformat": ".0f", "ticksuffix": " %", "nticks": 7}
    layout["xaxis"].update({"title": {"text": "Mois de fabrication"}})
    layout["annotations"] = [_note(f"Barres grises : écart ≤ {_fr(tol, 0)} % ; rouges : PROD_CGL au-dessus ; bleues : "
                                   f"PROD_CGL en dessous de F_PRODUCTION.", -0.3)]
    layout["margin"].update({"b": 110, "r": 70})
    return {"data": traces, "layout": layout}


@register_figure("prod_gaps")
def prod_gaps_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Écart PROD_CGL / F_PRODUCTION par groupe (CAI × usine…), les 25 plus gros écarts en volume."""
    by = spec.get("by") or []
    d = df.head(25).iloc[::-1]
    labels = [" · ".join(str(v) for v in row) for row in d[by].astype(str).to_numpy()] if by else list(map(str,
                                                                                                         d.index))
    color = {"proche": GREY, "absent de PROD_CGL": BLUE, "absent de F_PRODUCTION": ORANGE}
    traces = [{"type": "bar", "orientation": "h", "y": labels, "x": _col(d, "gap"),
               "marker": {"color": [color.get(s, RED) for s in d["status"]]},
               "customdata": [[_fr(a, 0), _fr(b, 0), _fr(g), s] for a, b, g, s in
                              d[["prod_cgl", "production", "gap_pct", "status"]].to_numpy()],
               "hovertemplate": "%{y}<br>PROD_CGL %{customdata[0]}<br>F_PRODUCTION %{customdata[1]}<br>"
                                "écart %{customdata[2]} %<br>%{customdata[3]}<extra></extra>", "showlegend": False}]
    layout["xaxis"].update({"title": {"text": "PROD_CGL − F_PRODUCTION (pneus)"}})
    layout["yaxis"].update({"type": "category", "automargin": True})
    h = 170 + 22 * len(d)
    layout["height"] = h
    layout["margin"]["b"] = 110
    layout["annotations"] = [_note("Rouge : écart au-delà de la tolérance ; bleu : absent de PROD_CGL ; orange : "
                                   "absent de F_PRODUCTION ; gris : proche.", -75 / (h - 160))]
    return {"data": traces, "layout": layout}


@register_figure("material_map")
def material_map_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Une ligne par matière, regroupées par composant : ppM rapporté à celui du composant (échelle log), barre
    d'erreur 95 %, taille ∝ production, couleur = statut du funnel."""
    cc, mc = spec.get("component", "component"), spec.get("material", "material")
    d = df[df["volume"] > 0].rename(columns={cc: "component", mc: "material"}).copy()
    d["_y"] = d["component"].astype(str) + " · " + d["material"].astype(str)
    order = list(d["_y"])[::-1]
    cp = d["component_ppm"].where(d["component_ppm"] > 0)
    floor = 0.05
    d["_r"] = (d["ppm"] / cp).clip(lower=floor)
    lo = (d["lower_95"] / cp).clip(lower=floor)
    hi = (d["upper_95"] / cp).clip(lower=floor)
    vmax = float(d["volume"].max()) or 1.0
    traces = [{"type": "scatter", "x": [1, 1], "y": [order[0], order[-1]], "mode": "lines",
               "line": {"color": DARK, "width": 1, "dash": "dash"}, "name": "ppM du composant",
               "hoverinfo": "skip"}] if order else []
    groups = [("dans la norme", BLUE), ("en dessous", GREEN), ("au-dessus 95 %", ORANGE), ("au-dessus 99,8 %", RED)]
    for status, color in groups:
        g = d[d["status"] == status]
        if g.empty:
            continue
        traces.append({
            "type": "scatter", "mode": "markers", "name": status, "y": list(g["_y"]),
            "x": [round(float(v), 4) for v in g["_r"]],
            "error_x": {"type": "data", "symmetric": False, "color": "#cbd5e1", "thickness": 1.2,
                        "array": [round(float(h - r), 4) for h, r in zip(hi[g.index], g["_r"])],
                        "arrayminus": [round(float(r - l_), 4) for l_, r in zip(lo[g.index], g["_r"])]},
            "marker": {"color": color, "opacity": 0.85, "line": {"width": 1, "color": "white"},
                       "size": [8 + 22 * float(np.sqrt(v / vmax)) for v in g["volume"]]},
            "customdata": [[_fr(p, 0), _fr(c, 0), _fr(v, 0), _fr(r_, 0), int(n), _fr(s)] for p, c, v, r_, n, s in
                           g[["ppm", "component_ppm", "volume", "returns", "n_cgl", "sigma"]].to_numpy()],
            "hovertemplate": "%{y}<br>%{customdata[0]} ppM (composant : %{customdata[1]})<br>×%{x:.2f}<br>"
                             "production %{customdata[2]} · %{customdata[3]} retours · %{customdata[4]} CGL<br>"
                             "%{customdata[5]}σ<extra></extra>"})
    ticks = [0.1, 0.25, 0.5, 0.75, 1, 1.33, 2, 4, 10]
    layout["xaxis"].update({"type": "log", "title": {"text": "ppM de la matière ÷ ppM du composant (log)"},
                            "tickvals": ticks, "ticktext": [f"×{_fr(t, 2 if t not in (0.5, 1, 2, 4, 10) else 1)}"
                                                            for t in ticks]})
    layout["yaxis"].update({"type": "category", "categoryorder": "array", "categoryarray": order,
                            "automargin": True})
    h = 240 + 26 * len(d)
    pa = h - 50 - 170                                   # hauteur de la zone de tracé
    layout["height"] = h
    layout["legend"] = {"orientation": "h", "y": -70 / pa, "yanchor": "top", "x": 0}
    layout["annotations"] = [_note("Chaque matière est comparée aux autres matières du même composant ; taille = "
                                   "production, trait = zone normale à 95 % pour ce volume.<br>Un retour compte pour toutes les "
                                   "matières de son CGL : association, pas cause.", -100 / pa) | {"yanchor": "top"}]
    layout["margin"]["b"] = 170
    return {"data": traces, "layout": layout}


@register_figure("material_treemap")
def material_treemap_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    """Treemap composant → matière : surface = production, couleur = ppM rapporté au composant (rouge = plus)."""
    cc, mc = spec.get("component", "component"), spec.get("material", "material")
    d = df[df["volume"] > 0].rename(columns={cc: "component", mc: "material"})
    ids, labels, parents, values, colors, hover = [], [], [], [], [], []
    for comp, g in d.groupby("component", sort=False):
        ids.append(f"c::{comp}")
        labels.append(str(comp))
        parents.append("")
        values.append(float(g["volume"].sum()))
        colors.append(0.0)
        hover.append(f"{comp}<br>production {_fr(g['volume'].sum(), 0)} · {_fr(g['returns'].sum(), 0)} retours<br>"
                     f"{_fr(g['component_ppm'].iloc[0], 0)} ppM")
        for _, r in g.iterrows():
            ratio = r["ratio"] if np.isfinite(r["ratio"]) and r["ratio"] > 0 else 1.0
            ids.append(f"m::{comp}::{r['material']}")
            labels.append(str(r["material"]))
            parents.append(f"c::{comp}")
            values.append(float(r["volume"]))
            colors.append(float(np.clip(np.log2(ratio), -2, 2)))
            hover.append(f"{r['material']} ({comp})<br>{_fr(r['ppm'], 0)} ppM, ×{_fr(ratio, 2)} le composant<br>"
                         f"production {_fr(r['volume'], 0)} ({_fr(r['share_volume'], 0)} %) · {_fr(r['returns'], 0)} "
                         f"retours<br>{r['status']}")
    trace = {"type": "treemap", "ids": ids, "labels": labels, "parents": parents, "values": values,
             "branchvalues": "total", "hovertext": hover, "hoverinfo": "text", "textinfo": "label",
             "marker": {"colors": colors, "colorscale": [[0, BLUE], [0.5, "#f8fafc"], [1, RED]], "cmin": -2,
                        "cmax": 2, "cmid": 0, "showscale": True,
                        "colorbar": _ratio_colorbar("ppM ÷ composant", (0.25, 0.5, 1, 2, 4))}}
    layout.pop("xaxis", None)
    layout.pop("yaxis", None)
    layout["height"] = 520
    layout["margin"] = {"l": 10, "r": 10, "t": 50, "b": 40}
    layout["annotations"] = [_note("Surface = production sur la fenêtre ; couleur = ppM de la matière rapporté à celui "
                                   "de son composant (rouge : plus de retours).", -0.06)]
    return {"data": [trace], "layout": layout}
