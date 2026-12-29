"""Objet résultat commun à tous les KPI : tableau, valeur clé, graphe, JSON."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

PLOT_KINDS = ("bar", "line", "scatter", "area", "table", "heatmap", "pareto",
              "tev", "tev_side_by_side", "tev_overlay", "tev_map")


def _json_safe(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        return None if pd.isna(v) else pd.Timestamp(v).isoformat()
    if isinstance(v, pd.Period):
        return str(v)
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and (np.isnan(v) or np.isinf(v)):
        return None
    if v is pd.NA or v is pd.NaT:
        return None
    return v


@dataclass
class KPIResult:
    """Résultat d'un KPI.

    Attributs
    ---------
    name : identifiant du KPI (ex. ``"ppm"``)
    table : DataFrame détaillé (une ligne par groupe / période / cohorte...)
    value : valeur clé (headline), ex. PPM global
    unit : unité de la valeur clé
    meta : informations complémentaires (paramètres estimés, seuils...)
    plot_defaults : graphe proposé par défaut (kind, x, y, color, title)
    warnings : avertissements sur la qualité des données
    """

    name: str
    table: pd.DataFrame
    value: float | None = None
    unit: str = ""
    label: str = ""
    description: str = ""
    params: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    plot_defaults: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    #: ``{nom canonique: nom de l'utilisateur}`` quand le calcul a été fait avec un mapping (sinon vide)
    noms: dict = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------------ données
    def to_frame(self) -> pd.DataFrame:
        return self.table.copy()

    def to_dict(self, max_rows: int | None = 50, decimals: int = 4) -> dict:
        """Sortie JSON-compatible, pensée pour les agents (taille bornée)."""
        tbl = self.table
        truncated = max_rows is not None and len(tbl) > max_rows
        if truncated:
            tbl = tbl.head(max_rows)
        if len(tbl):
            num = tbl.select_dtypes("float").columns
            tbl = tbl.assign(**{c: tbl[c].round(decimals) for c in num})
        records = json.loads(tbl.to_json(orient="records", date_format="iso", force_ascii=False))
        value = None if self.value is None else round(float(self.value), decimals)
        return _json_safe({
            "kpi": self.name,
            "label": self.label,
            "value": value,
            "unit": self.unit,
            "description": self.description,
            "params": self.params,
            "meta": self.meta,
            "warnings": self.warnings,
            "n_rows": int(len(self.table)),
            "truncated": truncated,
            "columns": list(map(str, self.table.columns)),
            "rows": records,
        })

    def to_json(self, max_rows: int | None = 50, decimals: int = 4, **kwargs) -> str:
        return json.dumps(self.to_dict(max_rows, decimals), ensure_ascii=False, **kwargs)

    def to_markdown(self, max_rows: int = 20, decimals: int = 2) -> str:
        """Tableau markdown lisible par un LLM (sans dépendance externe)."""
        head = f"**{self.label or self.name}**"
        if self.value is not None:
            head += f" : {self.value:,.{decimals}f} {self.unit}".rstrip()
        if self.meta.get("headline"):  # phrase de synthèse (ex. dérive TEV, comparaison de TEV)
            head += f"\n\n{self.meta['headline']}"
        tbl = self.table.head(max_rows)
        if tbl.empty:
            return head + "\n\n_(aucune ligne)_"
        cols = list(map(str, tbl.columns))

        def fmt(v):
            if isinstance(v, float):
                return "" if np.isnan(v) else f"{v:,.{decimals}f}"
            if isinstance(v, pd.Timestamp):
                return v.strftime("%Y-%m-%d")
            return "" if v is None or v is pd.NA else str(v).replace("|", "\\|")

        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(fmt(v) for v in row) + " |" for row in tbl.itertuples(index=False)]
        more = f"\n\n_{len(self.table) - max_rows} lignes supplémentaires_" if len(self.table) > max_rows else ""
        warn = ("\n\n> " + "\n> ".join(self.warnings)) if self.warnings else ""
        return head + "\n\n" + "\n".join(lines) + more + warn

    # ------------------------------------------------------------------ graphes
    def plot_spec(self, kind: str | None = None, **overrides) -> dict:
        """Spécification de graphe (dict) — utile pour tester ou piloter un autre moteur."""
        spec = {**self.plot_defaults, **{k: v for k, v in overrides.items() if v is not None}}
        if kind:
            spec["kind"] = kind
        spec.setdefault("kind", "table")
        spec.setdefault("title", self.label or self.name)
        from .viz import CUSTOM_FIGURES

        if spec["kind"] not in PLOT_KINDS and spec["kind"] not in CUSTOM_FIGURES:
            raise ValueError(f"kind '{spec['kind']}' inconnu. Choix : {PLOT_KINDS + tuple(CUSTOM_FIGURES)}")
        return spec

    def to_plotly_dict(self, kind: str | None = None, max_rows: int | None = None, **overrides) -> dict:
        """Figure Plotly sous forme de dict, SANS dépendre du paquet plotly.

        Utilisable avec ``plotly.graph_objects.Figure(d)``, plotly.js, Dash, une webapp Streamlit
        (``st.plotly_chart(go.Figure(d))``) ou envoyée telle quelle à un front.
        """
        from .viz import figure_dict

        spec = self.plot_spec(kind, **overrides)
        tbl = self.table if max_rows is None else self.table.head(max_rows)
        return figure_dict(tbl, spec)

    def plot(self, kind: str | None = None, x: str | None = None, y: str | list | None = None,
             color: str | None = None, title: str | None = None, highlight=None, **px_kwargs):
        """Graphe Plotly. Tout argument Plotly Express supplémentaire est transmis tel quel.

        ``kind`` : bar, line, scatter, area, table, heatmap, pareto, les graphes TEV (tev,
        tev_side_by_side, tev_overlay, tev_map) et les graphes spécifiques de ``qualikpi/figures.py``
        (funnel, waterfall, cusum, sankey, law_l…). ``highlight`` : élément(s) mis en évidence sur les graphes
        qui le gèrent (loi L : bulle jaune). Si la spec porte des ``highlights``
        (ex. ``tev(drift=True)``), une bulle est posée sur chaque point signalé.
        """
        try:
            import plotly.express as px
            import plotly.graph_objects as go
        except ImportError as e:  # pragma: no cover
            raise ImportError("plotly est requis : pip install 'qualikpi[plot]'") from e

        spec = self.plot_spec(kind, x=x, y=y, color=color, title=title, highlight=highlight)
        k = spec.pop("kind")
        for cle in ("group", "cohorts", "max_cohorts", "view", "common_years", "show_mature"):                     # options de graphe spécifique (ex. tev_bayes : groupe affiché)
            if cle in px_kwargs:
                spec[cle] = px_kwargs.pop(cle)
        extra = {**spec.pop("px_kwargs", {}), **px_kwargs}
        df = self.table.copy()
        for c in df.columns:  # Period -> str pour Plotly
            if isinstance(df[c].dtype, pd.PeriodDtype):
                df[c] = df[c].astype(str)

        from .viz import CUSTOM_FIGURES

        if k.startswith("tev") or k in CUSTOM_FIGURES:  # graphes spécifiques : même construction que to_plotly_dict
            from .viz import figure_dict

            fig = go.Figure(figure_dict(self.table, {**spec, "kind": k}))
            if extra:
                fig.update_layout(**extra)
            return fig

        if k == "table":
            fig = go.Figure(go.Table(
                header=dict(values=list(df.columns), align="left"),
                cells=dict(values=[df[c].round(3) if pd.api.types.is_float_dtype(df[c]) else df[c].astype(str)
                                   for c in df.columns], align="left"),
            ))
            fig.update_layout(title=spec.get("title"))
            return fig

        if k == "pareto":
            xs, ys = spec["x"], spec["y"]
            fig = go.Figure()
            fig.add_bar(x=df[xs].astype(str), y=df[ys], name=ys)
            fig.add_scatter(x=df[xs], y=df[spec.get("y2", "cum_share_pct")], name="cumul %",
                            yaxis="y2", mode="lines+markers")
            fig.update_layout(title=spec.get("title"), xaxis=dict(type="category"),
                              yaxis2=dict(overlaying="y", side="right", range=[0, 105], title="%"))
            return fig

        args = {key: spec[key] for key in ("x", "y", "color", "title") if spec.get(key) is not None}
        if k == "heatmap":
            pivot = df.pivot_table(index=spec["y"], columns=spec["x"], values=spec["z"], aggfunc="sum")
            return px.imshow(pivot, title=spec.get("title"), aspect="auto", **extra)
        if "barmode" in spec and k == "bar":
            extra.setdefault("barmode", spec["barmode"])
        func = {"bar": px.bar, "line": px.line, "scatter": px.scatter, "area": px.area}[k]
        if k == "line":
            extra.setdefault("markers", True)
        fig = func(df, **args, **extra)
        # codes faits de chiffres (CAI '753125') : catégories, sinon Plotly les place comme des nombres
        from .viz import _codes_numeriques

        for tr in fig.data:
            if _codes_numeriques(list(tr.x) if tr.x is not None else None):
                fig.update_xaxes(type="category")
            if _codes_numeriques(list(tr.y) if tr.y is not None else None):
                fig.update_yaxes(type="category")
        highlights = spec.get("highlights") or []
        if highlights:
            from .viz import highlight_items

            colors = {}
            for tr in fig.data:
                c = getattr(getattr(tr, "line", None), "color", None) or getattr(getattr(tr, "marker", None),
                                                                              "color", None)
                colors.setdefault(str(tr.name), c if isinstance(c, str) else None)
            annotations, marker = highlight_items(highlights, lambda g: colors.get(str(g)))
            fig.add_trace(go.Scatter(**{k_: v for k_, v in marker.items() if k_ != "type"}))
            for a in annotations:
                fig.add_annotation(**a)
        return fig

    # ------------------------------------------------------------------ affichage
    def __repr__(self) -> str:
        v = "" if self.value is None else f" value={self.value:,.4g}{(' ' + self.unit) if self.unit else ''}"
        return f"<KPIResult {self.name}{v} rows={len(self.table)}>"

    def _repr_html_(self) -> str:
        v = "" if self.value is None else f" — <b>{self.value:,.4g} {self.unit}</b>"
        warn = "".join(f"<p style='color:#b45309'>⚠ {w}</p>" for w in self.warnings)
        return f"<h4>{self.label or self.name}{v}</h4>{warn}" + self.table.head(50).to_html(index=False)
