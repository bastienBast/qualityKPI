"""Galerie de démonstration : tous les KPI calculés sur des données d'exemple, en tableau et en graphe.

Usage ::

    python -m qualikpi.gallery                    # -> qualikpi_gallery.html (données synthétiques)
    python -m qualikpi.gallery --out demo.html --seed 3

    from qualikpi import demo
    q = demo()                                    # QualityKPI prêt à l'emploi sur données d'exemple
    q.ppm(by="family").plot()

    from qualikpi.gallery import build_gallery
    build_gallery("mes_kpi.html", engine=QualityKPI(**mes_tables))   # même rendu sur tes vraies données

La page est autonome (plotly.js chargé depuis un CDN) : aucun paquet Python de graphe n'est requis.
"""
from __future__ import annotations

import argparse
import html
import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .core import QualityKPI
from .datasets import make_synthetic
from .registry import REGISTRY
from .result import KPIResult
from .viz import figure_dict

PLOTLY_CDN = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"


@dataclass
class Entry:
    """Une vignette de la galerie : un KPI, ses paramètres et (optionnellement) le graphe voulu."""

    kpi: str
    params: dict = field(default_factory=dict)
    plot: dict = field(default_factory=dict)
    title: str | None = None
    head: int | None = None      # ne garder que les N premières lignes pour le graphe
    note: str = ""


DEFAULT_ENTRIES: list[Entry] = [
    Entry("ppm", {"by": "family", "period": "Q"}, title="PPM par famille et trimestre de production"),
    Entry("ppm", {"by": "reference", "parent": "family"}, {"kind": "bar", "x": "reference",
          "y": ["ppm", "ppm_smoothed"], "barmode": "group"}, head=25,
          title="PPM brut vs lissé (bayésien) — 25 références les plus touchées",
          note="Les petites séries sont ramenées vers le taux de leur famille : moins de fausses alertes."),
    Entry("cost_of_poor_quality", {"by": "site"}, title="Coût de non-qualité par site"),
    Entry("closure_time", {"period": "M"}, {"kind": "line", "x": "period", "y": ["median_days", "p90_days"]},
          title="Délai de clôture des dossiers (médiane et P90)"),
    Entry("detection_delay", {"by": "site"}, {"kind": "bar", "x": "site", "y": ["median_days", "p90_days"]},
          title="Délai de détection des lots par site"),
    Entry("latent_exposure", {"level": ["site", "machine"], "weibull": "auto", "unit_cost": 120},
          title="Exposition latente — groupes site × machine statistiquement suspects",
          note="Retours futurs attendus sur les unités encore sur le terrain (projection Weibull)."),
    Entry("cohort_curves", {"cohort_freq": "Q", "last_n_cohorts": 8},
          title="Courbes de retour par cohorte trimestrielle",
          note="Une cohorte récente qui monte plus vite que les anciennes = dérive précoce."),
    Entry("maturity_projection", {"cohort_freq": "Q", "maturity_quarters": 12},
          title="PPM observé vs projeté à 36 mois par cohorte"),
    Entry("causal_resolution_rate", {}, title="Taux de résolution causale par niveau de traçabilité"),
    Entry("nff_rate", {"by": "market"}, title="Taux « sans défaut constaté » par marché"),
    Entry("recurrence_rate", {"window_days": 180}, title="Récidive après action corrective (fenêtre 180 j)"),
    Entry("deployment_delay", {"by": "site"}, title="Délai de propagation des actions par site"),
    Entry("alert_precision", {"by": "source"}, title="Précision des alertes par source"),
    Entry("silence_index", {"by": "market", "reference_level": "family"},
          title="Indice de silence par marché", note="Ratio observé / attendu ; LATAM sous-déclare."),
    Entry("risk_priority", {"by": ["site", "machine"], "top": 10},
          {"kind": "bar", "x": "rank", "y": "score", "color": "trend_rel_per_period"},
          title="Top 10 des priorités (gravité × volume récent × tendance)"),
    Entry("concentration", {"by": "root_cause"}, title="Pareto des causes racines"),
    Entry("iqle", {"by": "family"}, title="IQLE par famille (ppM 12 mois glissants, 4 dernières années)",
          note="Retours 12 mois / moyenne des ventes des 3 dernières années glissantes."),
    Entry("law_l", {"by": "family"}, title="Loi L : écart des familles à la droite des moyennes",
          note="FctL = distance à la droite / σL ; rang 1 = famille la plus atypique."),
    Entry("tev", {"drift": True}, title="TEV : ppM cumulé par âge et année de fabrication",
          note="Colonne complete = retours complets (trait plein) ; au-delà, année incomplète. "
               "drift=True pose une bulle sur les années qui dérivent par rapport aux autres."),
    Entry("tev_compare", {"by": "family", "layouts": ["overlay"]},
          title="Comparaison de TEV : la famille la plus retournée contre les autres familles",
          note="Bulle sur les années où A dépasse nettement la référence B au même âge."),
    Entry("constant_exposure", {"exposure": "production"},
          title="ppM à exposition constante (1, 3, 5, 7, 12 trimestres)",
          note="Chaque courbe ne garde que les cohortes ayant assez de recul : comparaison à âge égal."),
    Entry("funnel", {"by": "reference"}, title="Funnel plot des références",
          note="Les limites s'écartent pour les petits volumes : seuls les points hors de l'entonnoir sont anormaux."),
    Entry("mix_rate", {"by": "family"}, title="Pourquoi le ppM a bougé : effet mix ou effet taux",
          note="Cascade : ppM de l'an dernier → changement de répartition des ventes → évolution de chaque famille."),
    Entry("production_changepoint", {"age_quarters": 2}, title="Rupture de production par mois de fabrication",
          note="Chaque mois de fabrication est mesuré au même âge ; la date de rupture oriente l'enquête usine."),
    Entry("cusum", {}, title="Détection précoce CUSUM",
          note="Cumul des excès mois après mois ; seuil calibré par simulation (5 % de risque de fausse alerte)."),
    Entry("anomaly_matrix", {"rows": "reference", "cols": "market", "top_rows": 15},
          title="Matrice d'anomalies référence × marché",
          note="Attendu = niveau de la référence × niveau du marché ; cadre = problème local."),
    Entry("chain_ladder", {}, title="Projection chain-ladder des cohortes récentes",
          note="Hachuré : retours encore à venir, projetés avec le profil des cohortes anciennes."),
    Entry("tev_bayes", {}, title="Projection TEV bayésienne des cohortes",
          note="Part qui reviendra × délai Weibull ; barres d'erreur = intervalle 95 %, contour gris = repli."),
    Entry("defect_emergence", {"code": "root_cause"}, title="Émergence de causes racines",
          note="Part de chaque cause sur les 12 derniers mois contre les 12 mois précédents."),
    Entry("seasonality", {}, title="Saisonnalité des retours",
          note="Haut : profil habituel de la saison ; bas : chaque mois rapporté à l'attendu pour sa saison."),
    Entry("criteria_screening", {}, title="Dive-in : critères qui distinguent la référence la plus retournée",
          note="Chaque colonne de la table des retours est testée contre le reste de la famille."),
    Entry("influential_strata", {}, title="Dive-in : strates influentes",
          note="Combinaisons d'un ou deux critères qui concentrent les retours de la cible."),
    Entry("criteria_correlation", {}, title="Dive-in : corrélations entre critères",
          note="Les critères liés racontent la même histoire : n'en garder qu'un pour conclure."),
    Entry("returns_flow", {}, title="Dive-in : parcours des retours (Sankey)",
          note="Chemin principal en rouge : modalités sur-représentées par rapport à la référence."),
]


def demo(seed: int = 0, **kwargs) -> QualityKPI:
    """QualityKPI chargé avec les données synthétiques (pour explorer sans vraies données)."""
    return QualityKPI(**make_synthetic(seed=seed, **kwargs))


# ------------------------------------------------------------------ rendu HTML
def _fmt_value(res: KPIResult) -> str:
    if res.value is None:
        return "—"
    v = res.value
    txt = f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}" if abs(v) >= 1 else f"{v:.3f}"
    return f"{txt.replace(',', ' ')} <span class='unit'>{html.escape(res.unit)}</span>"


def _table_html(df: pd.DataFrame, max_rows: int) -> str:
    d = df.head(max_rows).copy()
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].map(lambda v: "" if pd.isna(v) else f"{v:,.2f}".replace(",", " "))
    more = f"<p class='more'>… {len(df) - max_rows} lignes de plus</p>" if len(df) > max_rows else ""
    return d.to_html(index=False, classes="tbl", border=0, na_rep="", escape=True) + more


def _meta_html(meta: dict) -> str:
    items = []
    for k, v in meta.items():
        if isinstance(v, float):
            v = f"{v:,.2f}".replace(",", " ")
        elif isinstance(v, dict):
            v = ", ".join(f"{a}={b:.3g}" if isinstance(b, float) else f"{a}={b}" for a, b in v.items())
        elif isinstance(v, list):
            v = ", ".join(map(str, v)) or "—"
        items.append(f"<span class='chip'><b>{html.escape(str(k))}</b> {html.escape(str(v))}</span>")
    return "".join(items)


def _code(e: Entry) -> str:
    args = ", ".join(f"{k}={v!r}" for k, v in e.params.items())
    plot = ", ".join(f"{k}={v!r}" for k, v in e.plot.items())
    return f"res = q.{e.kpi}({args})\nres.to_frame()\nres.plot({plot})"


CSS = """
:root{--b:#e5e7eb;--t:#111827;--m:#6b7280;--a:#2563eb}
*{box-sizing:border-box}body{margin:0;font-family:Inter,Segoe UI,Arial,sans-serif;color:var(--t);background:#f8fafc}
header{background:#0f172a;color:white;padding:28px 32px}header h1{margin:0 0 6px;font-size:22px}
header p{margin:0;color:#cbd5e1;font-size:14px}
nav{display:flex;flex-wrap:wrap;gap:6px;padding:14px 32px;background:white;border-bottom:1px solid var(--b);
position:sticky;top:0;z-index:5}nav a{font-size:12px;text-decoration:none;color:var(--a);background:#eff6ff;
padding:4px 9px;border-radius:999px}
main{max-width:1180px;margin:0 auto;padding:24px 20px 60px}
.summary{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;margin-bottom:28px}
.card{background:white;border:1px solid var(--b);border-radius:10px;padding:12px 14px}
.card .l{font-size:12px;color:var(--m)}.card .v{font-size:20px;font-weight:600;margin-top:4px}
.unit{font-size:12px;color:var(--m);font-weight:400}
section{background:white;border:1px solid var(--b);border-radius:12px;padding:20px 22px;margin-bottom:22px}
section h2{margin:0 0 4px;font-size:17px}.desc{color:var(--m);font-size:13px;margin:0 0 10px}
.head{display:flex;justify-content:space-between;gap:20px;align-items:flex-start}
.big{font-size:26px;font-weight:700;white-space:nowrap}.note{font-size:13px;background:#f0fdf4;
border-left:3px solid #10b981;padding:6px 10px;margin:8px 0}
.warn{font-size:12px;background:#fffbeb;border-left:3px solid #f59e0b;padding:6px 10px;margin:6px 0}
.chip{display:inline-block;font-size:11px;background:#f1f5f9;border-radius:6px;padding:3px 7px;margin:2px 4px 2px 0}
.fig{height:420px;margin:8px 0}
details{margin-top:8px}summary{cursor:pointer;font-size:13px;color:var(--a)}
.tbl{border-collapse:collapse;font-size:12px;width:100%;margin-top:8px}
.tbl th{background:#f8fafc;text-align:left;padding:6px 8px;border-bottom:1px solid var(--b);white-space:nowrap}
.tbl td{padding:5px 8px;border-bottom:1px solid #f1f5f9;white-space:nowrap}.wrap{overflow-x:auto}
pre{background:#0f172a;color:#e2e8f0;padding:10px 12px;border-radius:8px;font-size:12px;overflow-x:auto}
.more{font-size:12px;color:var(--m)}.err{color:#b91c1c;font-size:13px}
"""


def _plotly_tag(mode: str) -> str:
    if mode == "cdn":
        return f'<script src="{PLOTLY_CDN}"></script>'
    if mode == "inline":
        try:
            from plotly.offline import get_plotlyjs
        except ImportError as e:
            raise ImportError("plotly_js='inline' nécessite le paquet plotly (pip install plotly).") from e
        return f"<script>{get_plotlyjs()}</script>"
    with open(mode, encoding="utf-8") as f:
        return f"<script>{f.read()}</script>"


def build_gallery(path: str | None = "qualikpi_gallery.html", engine: QualityKPI | None = None,
                  entries: list[Entry] | None = None, max_rows: int = 15,
                  title: str = "qualikpi — galerie des KPI qualité", plotly_js: str = "cdn") -> str:
    """Calcule chaque vignette et écrit une page HTML autonome. Renvoie le HTML.

    ``plotly_js`` : "cdn" (léger, nécessite internet), "inline" (embarque plotly.js depuis le paquet
    Python plotly : page lourde mais 100 % hors ligne) ou chemin vers un fichier plotly.min.js local.
    """
    q = engine or demo()
    entries = entries or DEFAULT_ENTRIES
    cards, sections, figs = [], [], []
    for i, e in enumerate(entries):
        if e.kpi not in q.available:
            continue
        anchor = f"k{i}"
        name = e.title or REGISTRY[e.kpi].label
        try:
            res = q.compute(e.kpi, **e.params)
        except Exception as ex:  # noqa: BLE001
            sections.append(f"<section id='{anchor}'><h2>{html.escape(name)}</h2>"
                            f"<p class='err'>{html.escape(type(ex).__name__)} : {html.escape(str(ex))}</p></section>")
            continue
        spec = res.plot_spec(**e.plot)
        spec["title"] = ""
        tbl = res.table.head(e.head) if e.head else res.table
        figs.append((f"fig{i}", figure_dict(tbl, spec)))
        if res.value is not None and not any(c[0] == res.label for c in cards):
            cards.append((res.label, _fmt_value(res), anchor))
        warns = "".join(f"<div class='warn'>⚠ {html.escape(w)}</div>" for w in res.warnings)
        note = f"<div class='note'>{html.escape(e.note)}</div>" if e.note else ""
        sections.append(f"""
<section id='{anchor}'>
  <div class='head'><div><h2>{html.escape(name)}</h2>
  <p class='desc'>{html.escape(REGISTRY[e.kpi].description)}</p></div>
  <div class='big'>{_fmt_value(res)}</div></div>
  {note}{warns}<div>{_meta_html(res.meta)}</div>
  <div class='fig' id='fig{i}'></div>
  <details open><summary>Tableau ({len(res.table)} lignes)</summary><div class='wrap'>{_table_html(res.table, max_rows)}</div></details>
  <details><summary>Code</summary><pre>{html.escape(_code(e))}</pre></details>
</section>""")

    nav = "".join(f"<a href='#k{i}'>{html.escape(e.title or REGISTRY[e.kpi].label)}</a>"
                  for i, e in enumerate(entries) if e.kpi in q.available)
    summary = "".join(f"<a class='card' href='#{a}' style='text-decoration:none;color:inherit'>"
                      f"<div class='l'>{html.escape(lbl)}</div><div class='v'>{val}</div></a>"
                      for lbl, val, a in cards)
    sizes = ", ".join(f"{k} : {len(v):,}".replace(",", " ") for k, v in q.tables.items())
    figs_js = json.dumps({k: v for k, v in figs}, ensure_ascii=False, default=str)
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
{_plotly_tag(plotly_js)}<style>{CSS}</style></head><body>
<header><h1>{html.escape(title)}</h1><p>Tables : {html.escape(sizes)}</p></header>
<nav>{nav}</nav><main><div class='summary'>{summary}</div>{''.join(sections)}</main>
<script>
const FIGS = {figs_js};
const CFG = {{responsive: true, displaylogo: false}};
for (const [id, fig] of Object.entries(FIGS)) {{
  try {{ Plotly.newPlot(id, fig.data, fig.layout, CFG); }}
  catch (e) {{ document.getElementById(id).innerHTML = typeof Plotly === 'undefined'
      ? "<p class='err'>plotly.js n'a pas pu être chargé (pas d'accès au CDN). Régénère la page avec plotly_js='inline'.</p>"
      : "<p class='err'>Graphe indisponible : " + e + "</p>"; document.getElementById(id).style.height = 'auto'; }}
}}
</script></body></html>"""
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
    return page


def show(engine: QualityKPI | None = None, entries: list[Entry] | None = None, height: int = 900):
    """Affiche la galerie dans un notebook Jupyter / Dataiku."""
    from IPython.display import HTML

    page = build_gallery(None, engine, entries)
    srcdoc = html.escape(page, quote=True)
    return HTML(f'<iframe srcdoc="{srcdoc}" style="width:100%;height:{height}px;border:0"></iframe>')


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Génère la galerie HTML des KPI sur données d'exemple.")
    p.add_argument("--out", default="qualikpi_gallery.html")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--lots", type=int, default=1500)
    p.add_argument("--offline", action="store_true", help="Embarque plotly.js (page utilisable sans internet).")
    a = p.parse_args(argv)
    build_gallery(a.out, demo(seed=a.seed, n_lots=a.lots), plotly_js="inline" if a.offline else "cdn")
    print(f"Galerie écrite : {a.out}")


if __name__ == "__main__":
    main()
