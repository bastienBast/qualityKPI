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
            "x": h["x"], "y": h["y"], "xref": "x", "yref": "y", "text": f"<b>{h['text']}</b>",
            "showarrow": True, "arrowhead": 0, "arrowwidth": 1.4, "arrowcolor": c,
            "ax": -90, "ay": -45 - 50 * i, "align": "left",
            "font": {"color": c, "size": 12}, "bgcolor": "white", "bordercolor": c, "borderwidth": 1.5,
            "borderpad": 5,
        })
        xs.append(h["x"]); ys.append(h["y"]); colors.append(c)
    marker = {"type": "scatter", "mode": "markers", "x": xs, "y": ys, "showlegend": False, "hoverinfo": "skip",
              "name": "dérive", "marker": {"symbol": "circle-open", "size": 16, "color": colors,
                                           "line": {"width": 3, "color": colors}}}
    return annotations, marker


def figure_dict(df: pd.DataFrame, spec: dict) -> dict:
    """Transforme un tableau + une spec (kind, x, y, color, title...) en figure Plotly (dict)."""
    kind = spec.get("kind", "table")
    title = spec.get("title", "")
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
