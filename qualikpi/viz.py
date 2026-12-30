"""Construction de figures Plotly au format JSON, sans dépendre du paquet Python plotly.

Utilisé par la galerie HTML (plotly.js) et par ``KPIResult.to_plotly_dict()``. Le dict
renvoyé est accepté tel quel par ``plotly.graph_objects.Figure(d)`` ou par ``Plotly.newPlot``.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

PALETTE = ["#2563eb", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#84cc16",
           "#64748b", "#f97316", "#14b8a6", "#a855f7"]


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
        elif isinstance(out[c].dtype, pd.PeriodDtype) or pd.api.types.is_bool_dtype(out[c]):
            out[c] = out[c].astype(str)
    return out


def _col(df: pd.DataFrame, c: str) -> list:
    s = df[c]
    if pd.api.types.is_float_dtype(s):
        return [None if pd.isna(v) else round(float(v), 4) for v in s]
    if pd.api.types.is_integer_dtype(s):
        return [int(v) for v in s]
    return [None if (v is None or v is pd.NA or (isinstance(v, float) and np.isnan(v))) else str(v) for v in s]


def _is_continuous(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) and s.nunique() > 12


def highlight_items(highlights: list[dict], color_of) -> tuple[list[dict], dict | None]:
    """Bulles à poser sur une figure : annotations Plotly + trace de cercles.

    ``highlights`` : liste de ``{"x", "y", "text", "group"}`` ; ``color_of(group)`` donne la couleur de la
    courbe concernée. Liste vide : rien n'est ajouté.
    """
    if not highlights:
        return [], None
    annotations, xs, ys, colors = [], [], [], []
    for i, h in enumerate(sorted(highlights, key=lambda h: -float(h["y"]))):
        c = color_of(h.get("group")) or "#111827"
        annotations.append({
            "x": h["x"], "y": h["y"], "xref": h.get("xref", "x"), "yref": h.get("yref", "y"),
            "text": f"<b>{h['text']}</b>",
            "showarrow": True, "arrowhead": 0, "arrowwidth": 1.4, "arrowcolor": c,
            "ax": -90, "ay": -45 - 50 * i, "align": "left",
            "font": {"color": c, "size": 12}, "bgcolor": "white", "bordercolor": c, "borderwidth": 1.5,
            "borderpad": 5,
        })
        xs.append(h["x"]); ys.append(h["y"]); colors.append(c)
    first = highlights[0]
    marker = {"type": "scatter", "mode": "markers", "x": xs, "y": ys, "showlegend": False, "hoverinfo": "skip",
              "xaxis": first.get("xref", "x"), "yaxis": first.get("yref", "y"),
              "name": "dérive", "marker": {"symbol": "circle-open", "size": 16, "color": colors,
                                           "line": {"width": 3, "color": colors}}}
    return annotations, marker


# --------------------------------------------------------------------------- graphes spécifiques
#: Graphes propres à un KPI (funnel, cascade, CUSUM, Sankey…) : ``kind`` -> fonction(df, spec, layout) -> figure.
#: Les fonctions sont déclarées dans ``qualikpi/figures.py`` avec ``@register_figure("kind")``.
CUSTOM_FIGURES: dict = {}


def etiquettes_liees(traces: list[dict], annotations: list[dict], ecart: float | None = None,
                     decalage: float = 0.0) -> tuple[list[dict], list[dict]]:
    """Étiquettes de fin de courbe liées à leur courbe : chaque annotation qui porte ``_groupe`` (le legendgroup
    de la courbe) devient une trace texte du même groupe. Masquer la courbe dans la légende masque alors aussi son
    étiquette (une annotation Plotly, elle, reste affichée). ``ecart`` : écart vertical minimal entre deux
    étiquettes (unités de l'axe y) ; les étiquettes trop proches sont remontées. ``decalage`` : écart horizontal
    entre le bout de la courbe et l'étiquette (unités de l'axe x). Renvoie (traces, annotations restantes)."""
    liees = [a for a in annotations if "_groupe" in a]
    autres = [a for a in annotations if "_groupe" not in a]
    precedente = None
    for a in sorted(liees, key=lambda a: a["y"]):
        y = float(a["y"])
        if ecart and precedente is not None and y - precedente < ecart:
            y = precedente + ecart
        precedente = y
        police = a.get("font", {})
        traces.append({"type": "scatter", "mode": "text", "x": [float(a["x"]) + decalage], "y": [y], "text": ["  " + a["text"]],
                       "textposition": "middle right", "textfont": {"size": police.get("size", 11),
                                                                    "color": police.get("color", "#111827")},
                       "legendgroup": a["_groupe"], "showlegend": False, "hoverinfo": "skip", "cliponaxis": False,
                       "name": f"{a['_groupe']} (étiquette)"})
    return traces, autres


def register_figure(kind: str):
    """Décorateur : déclare un type de graphe spécifique, utilisable par ``to_plotly_dict()`` et ``plot()``."""
    def deco(func):
        CUSTOM_FIGURES[kind] = func
        return func
    return deco


# --------------------------------------------------------------------------- TEV
TEV_KINDS = ("tev", "tev_side_by_side", "tev_overlay", "tev_map")


#: couleurs des années de fabrication : le rouge est réservé aux alertes (dérive, cohorte au-dessus)
PALETTE_ANNEES = [c for c in PALETTE if c != "#ef4444"]


def couleur_annee(annee) -> str:
    """Couleur fixe d'une année de fabrication, la même dans tous les graphes (TEV, TEV comparée, TEV
    bayésienne…) : deux graphes côte à côte se lisent d'un coup d'œil. Années consécutives : couleurs distinctes."""
    return PALETTE_ANNEES[int(annee) % len(PALETTE_ANNEES)]


def _year_colors(*years) -> dict[int, str]:
    allyears = sorted({int(y) for ys in years for y in ys})
    return {y: couleur_annee(y) for y in allyears}


def _tev_lines(df: pd.DataFrame, y: str, complete: str, colors: dict, xaxis: str = "x", yaxis: str = "y",
               width: float = 2.5, opacity: float = 1.0, markers: bool = False, showlegend: bool = True,
               suffix: str = "", group: str = "") -> list[dict]:
    """Une courbe par année : trait plein sur les âges complets, pointillé ensuite (raccordé au dernier point plein)."""
    traces = []
    for year, g in df.sort_values(["cohort_year", "age"]).groupby("cohort_year", sort=True):
        g = g[g[y].notna()]
        if g.empty:
            continue
        c = colors[int(year)]
        comp = g[g[complete].astype(bool)]
        last = comp["age"].max() if len(comp) else None
        dashed = g if last is None else g[g["age"] >= last]
        parts = [(comp, "solid")] if len(comp) else []
        if len(dashed) > 1 or not len(comp):
            parts.append((dashed, "dash"))
        for i, (part, dash) in enumerate(parts):
            traces.append({
                "type": "scatter", "mode": "lines+markers" if markers else "lines",
                "x": _col(part, "age"), "y": _col(part, y), "name": f"{int(year)}{suffix}",
                "legendgroup": f"{group}{int(year)}", "showlegend": showlegend and i == 0,
                "line": {"color": c, "width": width, "dash": dash}, "marker": {"color": c, "size": 5},
                "opacity": opacity, "xaxis": xaxis, "yaxis": yaxis,
                # le 1er point du pointillé est le dernier point complet (jonction) : pas « incomplet »
                "customdata": ["" if (dash == "solid" or bool(cpl)) else " (incomplet)"
                               for cpl in part[complete].astype(bool)],
                "hovertemplate": f"{int(year)}{suffix}<br>âge %{{x}} trim.<br>%{{y:.0f}} ppM%{{customdata}}"
                                 "<extra></extra>",
            })
    return traces


def _tev_layout(layout: dict) -> dict:
    layout["xaxis"]["title"] = {"text": "Âge (trimestres depuis la fabrication)"}
    layout["yaxis"]["title"] = {"text": "ppM cumulé"}
    layout["legend"] = {"title": {"text": "Année de fabrication"}, "orientation": "v", "x": 1.02, "y": 0.5}
    layout["margin"]["r"] = 140
    return layout


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def _tev_projection(df: pd.DataFrame, colors: dict, spec: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Projection TEV : bande d'incertitude transparente + pointillés par année, étiquette en fin de courbe."""
    traces, annotations, shapes = [], [], []
    p = df[df["proj_ppm"].notna()].sort_values(["cohort_year", "age"])
    for year, g in p.groupby("cohort_year", sort=True):
        c = colors.get(int(year), "#6b7280")
        scen = "scenario" in g.columns and bool(g["scenario"].fillna(False).any())
        nom = f"{int(year)} (scénario)" if scen else f"{int(year)}"
        ages, lo, hi, v = _col(g, "age"), _col(g, "proj_low"), _col(g, "proj_high"), _col(g, "proj_ppm")
        traces.append({"type": "scatter", "mode": "lines", "x": ages + ages[::-1], "y": hi + lo[::-1],
                       "fill": "toself",
                       "fillcolor": _rgba(c, 0.14), "line": {"width": 0}, "hoverinfo": "skip",
                       "legendgroup": str(int(year)), "showlegend": False, "name": f"{int(year)} intervalle"})
        traces.append({"type": "scatter", "mode": "lines", "x": ages, "y": v, "name": f"{nom} projeté",
                       "legendgroup": str(int(year)), "showlegend": scen,
                       "line": {"color": c, "width": 2, "dash": "dash" if scen else "dot"},
                       "customdata": [[a, b] for a, b in zip(lo, hi)],
                       "hovertemplate": f"{nom} — projeté<br>âge %{{x}} trim.<br>%{{y:.0f}} ppM "
                                        "[%{customdata[0]:.0f} – %{customdata[1]:.0f}]<extra></extra>"})
        annotations.append({"x": ages[-1], "y": v[-1], "xref": "x", "yref": "y", "showarrow": False,
                            "xanchor": "left", "xshift": 6, "font": {"size": 11, "color": c}, "_groupe": str(int(year)),
                            "text": f"<b>{nom}</b> ≈ {v[-1]:,.0f} [{lo[-1]:,.0f}–{hi[-1]:,.0f}]"
                                    .replace(",", " ")})
    # étiquettes de fin liées à leur courbe (masquées avec elle), décalées si trop proches
    if annotations:
        haut = max(float(np.nanmax(p["proj_high"])), float(np.nanmax(df["cum_ppm"])) if "cum_ppm" in df else 0)
        x_max = max(float(a["x"]) for a in annotations if "_groupe" in a)
        traces, annotations = etiquettes_liees(traces, annotations, ecart=0.05 * (haut or 1))
        shapes.append({"type": "line", "xref": "x", "yref": "paper", "x0": x_max * 1.45 + 1, "x1": x_max * 1.45 + 1,
                       "y0": 0, "y1": 0, "line": {"width": 0}})              # élargit l'axe : place des étiquettes
    for name, style in (("projection", {"dash": "dot", "width": 2}),):
        traces.append({"type": "scatter", "mode": "lines", "x": [None], "y": [None], "legendrank": 2000,
                       "name": "projection (bande : 90 %)", "line": {"color": "#6b7280", **style},
                       "hoverinfo": "skip"})
    h = spec.get("horizon")
    if h is not None:
        shapes.append({"type": "line", "xref": "x", "yref": "paper", "x0": h, "x1": h, "y0": 0, "y1": 1,
                       "line": {"color": "#9ca3af", "width": 1, "dash": "dash"}})
        annotations.append({"x": h, "y": 1.02, "xref": "x", "yref": "paper", "showarrow": False,
                            "text": f"maturité : {h} trim.", "font": {"size": 11, "color": "#6b7280"}})
    return traces, annotations, shapes


def _tev_single(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    colors = _year_colors(df["cohort_year"])
    traces = _tev_lines(df, spec.get("y", "cum_ppm"), "complete", colors, markers=True)
    annotations, marker = highlight_items(spec.get("highlights") or [], lambda g: colors.get(int(g)))
    if marker:
        traces.append(marker)
    layout = _tev_layout(layout)
    if spec.get("projection") and "proj_ppm" in df.columns:
        pt, pa, ps = _tev_projection(df, colors, spec)
        traces = pt + traces                         # bandes sous les courbes observées
        annotations = (annotations or []) + pa
        layout["shapes"] = ps
        layout["margin"]["r"] = max(layout["margin"].get("r", 0), 230)
    if annotations:
        layout["annotations"] = annotations
    return {"data": traces, "layout": layout}


def _gap_highlights(spec: dict, xref: str = "x", yref: str = "y") -> list[dict]:
    return [{"x": g["age"], "y": g["y"], "text": g["text"], "group": g["cohort_year"], "xref": xref, "yref": yref}
            for g in spec.get("gaps") or []]


def _seules(spec: dict, cote: str) -> pd.DataFrame:
    """Années tracées d'un seul côté (non comparées) d'un résultat tev_compare."""
    lignes = [] if spec.get("common_years") else spec.get(f"only_{cote}") or []     # années alignées : rien
    d = pd.DataFrame(lignes, columns=["cohort_year", "age", "cum_ppm", "complete"])
    return d.rename(columns={"cum_ppm": f"cum_ppm_{cote}", "complete": f"complete_{cote}"})


def _toutes_annees(df: pd.DataFrame, spec: dict) -> dict:
    return _year_colors(df["cohort_year"], *(_seules(spec, c)["cohort_year"] for c in ("a", "b")))


def _tev_side_by_side(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    la, lb = spec.get("labels", ["A", "B"])
    colors = _toutes_annees(df, spec)
    traces = (_tev_lines(df, "cum_ppm_a", "complete_a", colors, markers=True, group="y")
              + _tev_lines(df, "cum_ppm_b", "complete_b", colors, "x2", "y2", markers=True, showlegend=False,
                           suffix=f" – {lb}", group="y")
              # années d'un seul côté : trait fin, dans leur graphe, non comparées
              + _tev_lines(_seules(spec, "a"), "cum_ppm_a", "complete_a", colors, width=1.4, opacity=0.6,
                           suffix=" (non comparée)", group="y")
              + _tev_lines(_seules(spec, "b"), "cum_ppm_b", "complete_b", colors, "x2", "y2", width=1.4,
                           opacity=0.6, suffix=f" – {lb} (non comparée)", group="y"))
    for t in traces[: len(traces)]:
        if t["xaxis"] == "x":
            t["hovertemplate"] = t["hovertemplate"].replace("<br>âge", f" – {la}<br>âge", 1)
    _tev_layout(layout)
    layout["xaxis"].update({"domain": [0, 0.46], "anchor": "y"})
    layout["xaxis2"] = {**layout["xaxis"], "domain": [0.54, 1], "anchor": "y2", "matches": "x"}   # mêmes âges
    layout["yaxis2"] = {**layout["yaxis"], "anchor": "x2", "matches": "y", "title": {"text": ""}}
    layout["margin"]["t"] = 80
    notes = [{"text": f"<b>{la}</b>", "x": 0, "y": 1.04, "xref": "paper", "yref": "paper", "showarrow": False,
              "xanchor": "left", "font": {"size": 13}},
             {"text": f"<b>{lb}</b> (référence)", "x": 0.54, "y": 1.04, "xref": "paper", "yref": "paper",
              "showarrow": False, "xanchor": "left", "font": {"size": 13}}]
    annotations, marker = highlight_items(_gap_highlights(spec), lambda g: colors.get(int(g)))
    if marker:
        traces.append(marker)
    layout["annotations"] = notes + annotations
    return {"data": traces, "layout": layout}


def _tev_overlay(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    la, lb = spec.get("labels", ["A", "B"])
    colors = _toutes_annees(df, spec)
    traces = (_tev_lines(df, "cum_ppm_b", "complete_b", colors, width=1.6, opacity=0.45, showlegend=False,
                         suffix=f" – {lb}", group="y")
              + _tev_lines(df, "cum_ppm_a", "complete_a", colors, width=3, markers=True, suffix="", group="y")
              + _tev_lines(_seules(spec, "b"), "cum_ppm_b", "complete_b", colors, width=1.2, opacity=0.35,
                           suffix=f" – {lb} (non comparée)", group="y")
              + _tev_lines(_seules(spec, "a"), "cum_ppm_a", "complete_a", colors, width=1.4, opacity=0.6,
                           suffix=" (non comparée)", group="y"))
    for t in traces:
        if "–" not in t["name"]:
            t["hovertemplate"] = t["hovertemplate"].replace("<br>âge", f" – {la}<br>âge", 1)
    for name, style in ((la, {"width": 3}), (f"{lb} (référence)", {"width": 1.6})):
        traces.append({"type": "scatter", "mode": "lines+markers" if style["width"] == 3 else "lines",
                       "x": [None], "y": [None], "name": name, "legendgroup": "style", "legendrank": 2000,
                       "line": {"color": "#374151", **style}, "marker": {"color": "#374151", "size": 5},
                       "opacity": 1 if style["width"] == 3 else 0.45, "hoverinfo": "skip"})
    annotations, marker = highlight_items(_gap_highlights(spec), lambda g: colors.get(int(g)))
    if marker:
        traces.append(marker)
        layout["annotations"] = annotations
    return {"data": traces, "layout": _tev_layout(layout)}


def _tev_map(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    la, lb = spec.get("labels", ["A", "B"])
    piv = df.pivot(index="cohort_year", columns="age", values="ratio").sort_index()
    col = "signalled" if "signalled" in df.columns else "gap"
    gap = df.pivot(index="cohort_year", columns="age", values=col).reindex_like(piv)
    years, ages = [int(y) for y in piv.index], [int(a) for a in piv.columns]
    vals = piv.to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.clip(np.log2(vals), -1.6, 1.6)
    zl = [[None if not np.isfinite(v) else round(float(v), 4) for v in row] for row in z]
    text = [[("" if not np.isfinite(v) else f"×{v:.1f}") for v in row] for row in vals]
    ticks = [1 / 3, 0.5, 1, 2, 3]
    heat = {"type": "heatmap", "x": ages, "y": years, "z": zl, "text": text, "texttemplate": "%{text}",
            "textfont": {"size": 11}, "colorscale": "RdBu", "reversescale": True, "zmin": -1.6, "zmax": 1.6,
            "zmid": 0, "xgap": 2, "ygap": 2,
            "colorbar": {"title": {"text": f"{la} / {lb}"}, "tickvals": [float(np.log2(t)) for t in ticks],
                         "ticktext": ["×0,33", "×0,5", "×1", "×2", "×3"]},
            "hovertemplate": "%{y} – âge %{x} trim.<br>" + la + " / " + lb + " : %{text}<extra></extra>"}
    shapes = []
    for i, y in enumerate(years):
        for j, a in enumerate(ages):
            v = gap.iloc[i, j]
            if spec.get("drift", True) and isinstance(v, (bool, np.bool_)) and v:
                shapes.append({"type": "rect", "xref": "x", "yref": "y", "x0": a - 0.5, "x1": a + 0.5,
                               "y0": y - 0.5, "y1": y + 0.5, "line": {"color": "#111827", "width": 2.5}})
    layout["xaxis"].update({"title": {"text": "Âge (trimestres)"}, "dtick": 1, "gridcolor": "white"})
    layout["yaxis"].update({"title": {"text": "Année de fabrication"}, "tickvals": years,
                            "ticktext": [str(y) for y in years], "autorange": "reversed", "gridcolor": "white"})
    layout["shapes"] = shapes
    layout["annotations"] = [{"text": f"Rouge : {la} plus haut que {lb} · bleu : plus bas · "
                                      f"cadre : écart significatif signalé",
                              "x": 0, "y": -0.28, "xref": "paper", "yref": "paper", "showarrow": False,
                              "xanchor": "left", "font": {"size": 11, "color": "#6b7280"}}]
    layout["margin"]["b"] = 90
    layout["height"] = max(260, 90 + 55 * len(years))
    return {"data": [heat], "layout": layout}


def _tev_figure(df: pd.DataFrame, spec: dict, layout: dict) -> dict:
    kind = spec["kind"]
    return {"tev": _tev_single, "tev_side_by_side": _tev_side_by_side, "tev_overlay": _tev_overlay,
            "tev_map": _tev_map}[kind](df, spec, layout)


def _codes_numeriques(valeurs) -> bool:
    """Valeurs toutes en texte fait de chiffres (CAI '753125', pays '001'…) : Plotly les prendrait pour des nombres."""
    vals = [v for v in (valeurs or []) if v is not None]
    return bool(vals) and all(isinstance(v, str) and v.strip().isdigit() for v in vals)


def axes_codes_en_categories(fig: dict) -> dict:
    """Force un axe en catégories quand ses valeurs sont des codes faits de chiffres (ex. CAI '753125').

    Sans cela Plotly les lit comme des nombres : axe 600k…900k, barres placées à leur « valeur » au lieu d'une
    barre par code. Les axes déjà typés (log, date…) ne sont pas touchés.
    """
    layout = fig.setdefault("layout", {})
    for tr in fig.get("data", []):
        if tr.get("type") in ("table", "sankey", "pie"):
            continue
        for lettre in ("x", "y"):
            if _codes_numeriques(tr.get(lettre)):
                ref = tr.get(f"{lettre}axis", lettre)
                cle = f"{lettre}axis" + ref[1:]
                axe = layout.setdefault(cle, {})
                if not axe.get("type"):
                    axe["type"] = "category"
    return fig


def figure_dict(df: pd.DataFrame, spec: dict) -> dict:
    """Transforme un tableau + une spec (kind, x, y, color, title...) en figure Plotly (dict).

    Les codes faits de chiffres (CAI, pays…) sont toujours affichés comme des catégories, pas des nombres.
    """
    return axes_codes_en_categories(_figure_dict(df, spec))


def _figure_dict(df: pd.DataFrame, spec: dict) -> dict:
    kind = spec.get("kind", "table")
    title = spec.get("title", "")
    raw = df
    df = _clean(df)
    layout = {
        "title": {"text": title, "font": {"size": 15}},
        "margin": {"l": 60, "r": 30, "t": 50, "b": 60},
        "font": {"family": "Inter, Segoe UI, Arial, sans-serif", "size": 12},
        "colorway": PALETTE,
        "plot_bgcolor": "white", "paper_bgcolor": "white",
        "xaxis": {"gridcolor": "#eef0f3", "title": {"text": spec.get("x") or ""}},
        "yaxis": {"gridcolor": "#eef0f3", "zerolinecolor": "#d1d5db"},
        "legend": {"orientation": "h", "y": -0.2},
        "hovermode": "closest",
    }

    if kind == "table" or df.empty:
        cols = list(map(str, df.columns))
        return {"data": [{"type": "table",
                          "header": {"values": [f"<b>{c}</b>" for c in cols], "fill": {"color": "#f1f5f9"},
                                     "align": "left"},
                          "cells": {"values": [_col(df, c) for c in df.columns], "align": "left",
                                    "height": 24}}],
                "layout": {**layout, "margin": {"l": 10, "r": 10, "t": 50, "b": 10}}}

    if kind in TEV_KINDS:
        return _tev_figure(raw, spec, layout)
    if kind in CUSTOM_FIGURES:
        return CUSTOM_FIGURES[kind](raw, spec, layout)

    x = spec.get("x")
    ys = spec.get("y")
    ys = ys if isinstance(ys, list) else [ys]

    if kind == "pareto":
        y, y2 = ys[0], spec.get("y2", "cum_share_pct")
        layout["yaxis"]["title"] = {"text": y}
        layout["yaxis2"] = {"overlaying": "y", "side": "right", "range": [0, 105], "title": {"text": "cumul %"},
                            "showgrid": False}
        return {"data": [
            {"type": "bar", "x": _col(df, x), "y": _col(df, y), "name": y, "marker": {"color": PALETTE[0]}},
            {"type": "scatter", "x": _col(df, x), "y": _col(df, y2), "name": "cumul %", "yaxis": "y2",
             "mode": "lines+markers", "line": {"color": PALETTE[3]}},
        ], "layout": layout}

    if kind == "heatmap":
        z = spec["z"]
        pv = df.pivot_table(index=ys[0], columns=x, values=z, aggfunc="sum")
        return {"data": [{"type": "heatmap", "x": list(map(str, pv.columns)), "y": list(map(str, pv.index)),
                          "z": [[None if pd.isna(v) else float(v) for v in row] for row in pv.to_numpy()],
                          "colorscale": "Blues"}], "layout": layout}

    base = {"bar": {"type": "bar"},
            "line": {"type": "scatter", "mode": "lines+markers"},
            "scatter": {"type": "scatter", "mode": "markers"},
            "area": {"type": "scatter", "mode": "lines", "fill": "tozeroy"}}[kind]
    color = spec.get("color")
    traces = []
    group_colors: dict[str, str] = {}
    if color and color in df.columns and _is_continuous(df[color]):
        for y in ys:
            traces.append({**base, "x": _col(df, x), "y": _col(df, y), "name": y,
                           "marker": {"color": _col(df, color), "colorscale": "RdYlGn", "reversescale": True,
                                      "showscale": True, "colorbar": {"title": {"text": color}}}})
    elif color and color in df.columns:
        for i, (val, g) in enumerate(df.groupby(color, sort=True, dropna=False)):
            for j, y in enumerate(ys):
                name = str(val) if len(ys) == 1 else f"{val} – {y}"
                c = PALETTE[(i * len(ys) + j) % len(PALETTE)]
                group_colors.setdefault(str(val), c)
                tr = {**base, "x": _col(g, x), "y": _col(g, y), "name": name}
                tr["marker" if kind in ("bar", "scatter") else "line"] = {"color": c}
                traces.append(tr)
        layout["legend"]["title"] = {"text": color}
    else:
        for j, y in enumerate(ys):
            traces.append({**base, "x": _col(df, x), "y": _col(df, y), "name": y,
                           "marker": {"color": PALETTE[j % len(PALETTE)]}})
    layout["yaxis"]["title"] = {"text": ys[0] if len(ys) == 1 else ""}
    if kind == "bar":
        layout["barmode"] = spec.get("barmode", "group")
    if df[x].dtype == object and df[x].nunique() > 15:
        layout["xaxis"]["tickangle"] = -45
    annotations, marker = highlight_items(spec.get("highlights") or [], lambda g: group_colors.get(str(g)))
    if marker:
        traces.append(marker)
        layout["annotations"] = annotations
    return {"data": traces, "layout": layout}


def figure_json(df: pd.DataFrame, spec: dict) -> str:
    return json.dumps(figure_dict(df, spec), ensure_ascii=False)
