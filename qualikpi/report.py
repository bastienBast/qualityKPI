"""Package d'analyse clé en main : un appel lance les analyses utiles sur un périmètre (ex. un CAI), les compare à sa
famille et produit une synthèse des points clés, en HTML, markdown ou dict (pour une webapp ou un agent).

Échelle commune : le **sigma**
    Chaque analyse exprime l'écart du périmètre à sa référence (le reste de sa famille) en nombre de sigma d'une loi
    normale équivalente, à partir de la p-value du test exact (``_stats.sigma_from_p``). Niveau de chaque point :
    ≥ ``sigma_red`` (3 par défaut) → « rouge » (à traiter), ≥ ``sigma_orange`` (2) → « orange » (à surveiller),
    sinon « vert ». Les analyses explicatives (dive-in, effet mix / taux) sont de niveau « info ».

Usage ::

    rapport = analyse_package(q, perimeter={"reference": "123456"}, ref_quarter="2025Q4")
    rapport.summary()                      # points clés triés par gravité (DataFrame)
    rapport.headline                       # une phrase
    rapport.to_html("rapport.html")        # page autonome : synthèse puis une section par analyse
    rapport.to_markdown()                  # mail / Teams
    rapport.to_dict()                      # JSON pour un agent ou une webapp
"""
from __future__ import annotations

import html
import json
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from ._utils import as_list
from .core import QualityKPI
from .kpis._stats import fr, level_from_sigma, poisson_signed_sigma, rate_test, sigma_from_p
from .kpis.tev_compare import compare_tev
from .result import KPIResult

LEVELS = {"rouge": (0, "#dc2626", "À traiter", "🔴"), "orange": (1, "#d97706", "À surveiller", "🟠"),
          "vert": (2, "#16a34a", "RAS", "🟢"), "info": (3, "#2563eb", "Pour comprendre", "🔵")}
DEFAULT_ANALYSES = ("iqle", "tev_compare", "tev_drift", "cusum", "funnel", "law_l", "constant_exposure",
                    "chain_ladder", "changepoint", "defect_emergence", "seasonality", "anomaly_matrix", "mix_rate",
                    "divein")
TITLES = {"iqle": "IQLE", "tev_compare": "TEV comparé à la référence", "tev_drift": "Dérive des années de fabrication",
          "cusum": "Détection précoce (CUSUM)", "funnel": "Funnel plot", "law_l": "Loi L",
          "constant_exposure": "Exposition constante", "chain_ladder": "Projection chain-ladder",
          "changepoint": "Rupture de production", "defect_emergence": "Émergence de codes défaut",
          "seasonality": "Saisonnalité", "anomaly_matrix": "Matrice d'anomalies", "mix_rate": "Effet mix / taux",
          "divein": "Dive-in : où chercher"}


@dataclass
class Insight:
    """Un point clé de la synthèse."""
    level: str                  # rouge / orange / vert / info
    analysis: str               # clé de l'analyse (iqle, tev_compare…)
    title: str                  # titre court
    text: str                   # phrase explicative
    sigma: float | None = None  # écart à la référence, en sigma


@dataclass
class Section:
    """Une analyse du rapport : ses résultats et les graphes à afficher."""
    analysis: str
    title: str
    results: list = field(default_factory=list)      # [(KPIResult, [kinds])]
    insights: list = field(default_factory=list)


@dataclass
class AnalysisReport:
    """Résultat de :func:`analyse_package`."""
    perimeter_label: str
    reference_label: str | None
    ref_quarter: str
    sections: list
    errors: dict
    sigma_red: float = 3.0
    sigma_orange: float = 2.0

    @property
    def insights(self) -> list[Insight]:
        out = [i for s in self.sections for i in s.insights]
        return sorted(out, key=lambda i: (LEVELS[i.level][0], -(i.sigma or 0)))

    @property
    def counts(self) -> dict[str, int]:
        return {lv: sum(i.level == lv for i in self.insights) for lv in LEVELS}

    @property
    def headline(self) -> str:
        c = self.counts
        top = [i for i in self.insights if i.level == "rouge"][:2]
        txt = (f"{self.perimeter_label} (réf. {self.ref_quarter}) : {c['rouge']} point(s) à traiter, "
               f"{c['orange']} à surveiller, {c['vert']} RAS.")
        if top:
            txt += " En priorité : " + " ; ".join(i.title for i in top) + "."
        return txt

    def summary(self) -> pd.DataFrame:
        """Points clés triés par gravité : level, analysis, title, sigma, text."""
        return pd.DataFrame([asdict(i) for i in self.insights],
                            columns=["level", "analysis", "title", "text", "sigma"])[
            ["level", "analysis", "title", "sigma", "text"]]

    def results(self) -> dict[str, list[KPIResult]]:
        return {s.analysis: [r for r, _ in s.results] for s in self.sections}

    # ------------------------------------------------------------------ sorties
    def to_dict(self) -> dict:
        """JSON pour un agent ou une webapp : synthèse, points clés, phrase de chaque KPI."""
        from .result import _json_safe

        return _json_safe({
            "perimeter": self.perimeter_label, "reference": self.reference_label, "ref_quarter": self.ref_quarter,
            "headline": self.headline, "counts": self.counts,
            "insights": [asdict(i) for i in self.insights],
            "analyses": {s.analysis: [{"kpi": r.name, "value": r.value, "unit": r.unit,
                                       "headline": r.meta.get("headline")} for r, _ in s.results]
                         for s in self.sections},
            "errors": self.errors,
        })

    def to_markdown(self) -> str:
        """Synthèse en markdown (mail, Teams, agent)."""
        lines = [f"## Rapport qualité — {self.perimeter_label}", "",
                 f"Référence : {self.reference_label or 'aucune'} · trimestre {self.ref_quarter}", "",
                 f"**{self.headline}**", ""]
        for i in self.insights:
            sig = f" ({fmt_sigma(i.sigma)})" if fmt_sigma(i.sigma) else ""
            lines.append(f"- {LEVELS[i.level][3]} **{i.title}**{sig} — {i.text}")
        if self.errors:
            lines += ["", "_Analyses non réalisées : " + "; ".join(f"{k} ({v})" for k, v in self.errors.items())
                      + "_"]
        return "\n".join(lines)

    def to_html(self, path: str | None = None, plotly_js: str = "cdn") -> str:
        """Page HTML autonome : synthèse (cartes cliquables) puis une section par analyse avec ses graphes.

        ``plotly_js`` : ``"cdn"`` (défaut), ``"inline"`` (embarque plotly.js, nécessite le paquet plotly) ou le
        chemin d'un fichier plotly.min.js local.
        """
        from .gallery import _plotly_tag

        def esc(x):
            return html.escape(str(x))

        cards = []
        for i in self.insights:
            color, label = LEVELS[i.level][1], LEVELS[i.level][2]
            sig = f"<span class='sig'>{fmt_sigma(i.sigma)}</span>" if fmt_sigma(i.sigma) else ""
            cards.append(f"<a class='card' href='#{i.analysis}' style='border-left-color:{color}'>"
                         f"<div><span class='badge' style='background:{color}'>{label}</span>"
                         f"<span class='kpi'>{esc(TITLES.get(i.analysis, i.analysis))}</span>{sig}</div>"
                         f"<b>{esc(i.title)}</b><p>{esc(i.text)}</p></a>")
        body, scripts, n = [], [], 0
        for s in self.sections:
            if not s.results:
                continue
            body.append(f"<section id='{s.analysis}'><h2>{esc(s.title)}</h2>")
            for i in s.insights:
                body.append(f"<p class='note' style='border-left-color:{LEVELS[i.level][1]}'>{esc(i.text)}</p>")
            for res, kinds in s.results:
                for k in kinds:
                    try:
                        fig = res.to_plotly_dict(kind=k) if k else res.to_plotly_dict()
                    except Exception as e:  # noqa: BLE001 - un graphe en échec ne bloque pas le rapport
                        body.append(f"<p class='err'>Graphe indisponible ({esc(e)}).</p>")
                        continue
                    h = fig["layout"].get("height", 450)
                    body.append(f"<div id='g{n}' class='fig' style='height:{h}px'></div>")
                    scripts.append(f"Plotly.newPlot('g{n}',{json.dumps(fig, default=str)}.data,"
                                   f"{json.dumps(fig, default=str)}.layout,{{responsive:true,displaylogo:false}});")
                    n += 1
            body.append("</section>")
        c = self.counts
        errors = ("<p class='more'>Analyses non réalisées : " + "; ".join(f"{esc(k)} ({esc(v)})" for k, v in
                                                                         self.errors.items()) + "</p>"
                  if self.errors else "")
        page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<title>Rapport qualité — {esc(self.perimeter_label)}</title>{_plotly_tag(plotly_js)}
<style>
body{{font-family:Inter,Segoe UI,Arial,sans-serif;margin:0;background:#f8fafc;color:#111827}}
header{{background:#111827;color:#fff;padding:22px 32px}}header h1{{margin:0;font-size:22px}}
header p{{margin:6px 0 0;color:#cbd5e1;font-size:14px}}main{{max-width:1200px;margin:0 auto;padding:18px 24px 60px}}
.counts span{{display:inline-block;margin-right:16px;font-weight:600}}.scale{{font-size:13px;color:#4b5563}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(350px,1fr));gap:12px;margin:14px 0 26px}}
.card{{display:block;background:#fff;border-left:6px solid;border-radius:8px;padding:12px 14px;text-decoration:none;
color:inherit;box-shadow:0 1px 2px rgba(0,0,0,.06)}}.card:hover{{box-shadow:0 3px 12px rgba(0,0,0,.12)}}
.card p{{margin:6px 0 0;font-size:13px;color:#4b5563}}.badge{{color:#fff;font-size:11px;border-radius:10px;
padding:2px 8px;margin-right:8px}}.kpi{{font-size:12px;color:#6b7280;margin-right:8px}}
.sig{{font-size:12px;font-weight:700;color:#111827;background:#f1f5f9;border-radius:6px;padding:1px 6px}}
section{{background:#fff;border-radius:10px;padding:16px 20px;margin:18px 0;box-shadow:0 1px 2px rgba(0,0,0,.06)}}
h2{{font-size:18px;margin:4px 0 10px}}.note{{border-left:4px solid;padding:4px 10px;margin:6px 0;font-size:14px}}
.fig{{width:100%;margin-top:10px}}.err,.more{{font-size:13px;color:#6b7280}}
</style></head><body>
<header><h1>Rapport qualité — {esc(self.perimeter_label)}</h1>
<p>Référence de comparaison : {esc(self.reference_label or "aucune")} · trimestre de référence {esc(self.ref_quarter)}
 · généré par qualikpi</p></header>
<main><h2>Synthèse</h2><p><b>{esc(self.headline)}</b></p>
<div class="counts"><span style="color:#dc2626">● {c['rouge']} à traiter</span>
<span style="color:#d97706">● {c['orange']} à surveiller</span><span style="color:#16a34a">● {c['vert']} RAS</span>
<span style="color:#2563eb">● {c['info']} pour comprendre</span></div>
<p class="scale">Écart à la référence en sigma : ≥ {fr(self.sigma_red)}σ à traiter, ≥ {fr(self.sigma_orange)}σ à
surveiller (2σ ≈ 2 % de chances que ce soit le hasard, 3σ ≈ 0,1 %).</p>
<div class="grid">{''.join(cards)}</div>{''.join(body)}{errors}</main>
<script>{''.join(scripts)}</script></body></html>"""
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(page)
        return page


# --------------------------------------------------------------------------- découpage des tables
def _filter(tables: dict, cond: dict, negate: bool = False) -> dict:
    """Garde (ou retire) les lignes qui vérifient ``cond`` ({colonne: valeur(s)}) dans chaque table qui porte toutes
    les colonnes. Une table sans ces colonnes est gardée entière (signalé dans ``_partial``)."""
    out, partial = {}, list(tables.get("_partial", []))
    for name, df in tables.items():
        if df is None or name.startswith("_"):
            continue
        cols = [c for c in cond if c in df.columns]
        if len(cols) < len(cond):
            out[name] = df
            partial.append(name)
            continue
        m = np.ones(len(df), bool)
        for c in cols:
            m &= df[c].isin(as_list(cond[c])).to_numpy()
        out[name] = df[~m] if negate else df[m]
    out["_partial"] = sorted(set(partial))
    return out


def _engine(tables: dict) -> QualityKPI:
    return QualityKPI(**{k: v for k, v in tables.items() if not k.startswith("_")})


def fmt_sigma(x) -> str:
    """« 3,2σ » ; « ≥ 8σ » au plafond (au-delà, la p-value n'a plus de sens pratique)."""
    if x is None or not np.isfinite(x):
        return ""
    return "≥ 8σ" if x >= 7.99 else f"{fr(x)}σ"


def _sig(x) -> float | None:
    return None if x is None or not np.isfinite(x) else float(x)


# --------------------------------------------------------------------------- analyses du package
def analyse_package(engine: QualityKPI, perimeter: dict | None = None, within: str | None = None,
                    ref_quarter=None, exposure: str = "sales", analyses=None, sigma_red: float = 3.0,
                    sigma_orange: float = 2.0, market: str = "market") -> AnalysisReport:
    """Bilan d'un périmètre ; voir :func:`_analyse_package`. Avec un mapping, le périmètre se donne avec ses
    propres noms (``{"CAI": "753125"}``, ``within="PCP"``) et le bilan les affiche."""
    from dataclasses import replace

    from .noms import _motif, _traduire_texte, noms_affiches, traduire_resultat
    from .schema import ColumnMapping

    vers_canon = engine.mapping.noms_canoniques()
    vers_user = engine.mapping.noms_utilisateur()
    if not vers_canon:
        return _analyse_package(engine, perimeter, within, ref_quarter, exposure, analyses, sigma_red,
                                sigma_orange, market)
    brut = QualityKPI.__new__(QualityKPI)          # mêmes tables, calcul avec les noms internes
    brut.mapping, brut.tables, brut.defaults = ColumnMapping({}), engine.tables, engine.defaults
    rapport = _analyse_package(
        brut, {vers_canon.get(k, k): v for k, v in (perimeter or {}).items()} or None,
        vers_canon.get(within, within), ref_quarter, exposure, analyses, sigma_red, sigma_orange,
        vers_canon.get(market, market))
    noms = noms_affiches(vers_user)
    motif = _motif(noms)

    def t(x):
        return _traduire_texte(x, noms, motif) if isinstance(x, str) else x

    sections = [replace(sec, title=t(sec.title),
                        results=[(traduire_resultat(r, vers_user), k) for r, k in sec.results],
                        insights=[replace(i, title=t(i.title), text=t(i.text)) for i in sec.insights])
                for sec in rapport.sections]
    return replace(rapport, perimeter_label=t(rapport.perimeter_label),
                   reference_label=t(rapport.reference_label), sections=sections)


def _analyse_package(engine: QualityKPI, perimeter: dict | None = None, within: str | None = None,
                     ref_quarter=None, exposure: str = "sales", analyses=None, sigma_red: float = 3.0,
                     sigma_orange: float = 2.0, market: str = "market") -> AnalysisReport:
    """Lance un ensemble d'analyses sur un périmètre et le compare à sa famille ; renvoie un :class:`AnalysisReport`.

    Entrées
        - ``engine`` : un ``QualityKPI`` avec au moins ``returns`` ; ``sales`` et/ou ``production`` pour les taux.
        - ``perimeter`` : ``{colonne: valeur(s)}``, ex. ``{"reference": "123456"}``. La première colonne sert aussi
          de dimension de comparaison (funnel, loi L, dive-in…). ``None`` : tout le jeu de données, sans
          comparaison à une famille (les niveaux viennent des signaux propres à chaque analyse).
        - ``within`` : colonne de regroupement, ex. ``"pcp"`` (référence = autres valeurs du périmètre dans le même
          groupe). ``None`` (défaut) : référence = tout le reste des données chargées.
        - ``ref_quarter`` : trimestre de référence commun à toutes les analyses (défaut : dernier trimestre complet).
        - ``exposure`` : dénominateur des taux préféré (« sales » ou « production ») ; s'il ne porte pas les colonnes
          du périmètre, l'autre table est utilisée.
        - ``analyses`` : sous-ensemble de :data:`DEFAULT_ANALYSES` (toutes par défaut).
        - ``sigma_red`` / ``sigma_orange`` : seuils des niveaux, en sigma.
        - ``market`` : colonne des zones pour la matrice d'anomalies.

    Sortie
        :class:`AnalysisReport` : ``insights`` (points clés), ``summary()``, ``headline``, ``to_html()``,
        ``to_markdown()``, ``to_dict()``, ``results()``. Une analyse impossible (table ou colonne manquante) est
        listée dans ``errors`` sans bloquer les autres.
    """
    from .kpis.rates import _resolve_ref

    tables = dict(engine.tables)
    if "returns" not in tables:
        raise ValueError("analyse_package : la table 'returns' est nécessaire.")
    ref = str(_resolve_ref(ref_quarter, tables["returns"]["return_date"]))
    names = list(analyses) if analyses else list(DEFAULT_ANALYSES)
    unknown = [a for a in names if a not in DEFAULT_ANALYSES]
    if unknown:
        raise ValueError(f"analyse_package : analyses inconnues {unknown}. Choix : {list(DEFAULT_ANALYSES)}")

    # --- périmètre, famille et référence (famille sans le périmètre)
    key = next(iter(perimeter)) if perimeter else None
    if perimeter:
        P = _filter(tables, perimeter)
        if P["returns"].empty:
            raise ValueError(f"analyse_package : aucun retour pour le périmètre {perimeter}.")
        values = as_list(perimeter[key])
        label_p = " · ".join(f"{k} {', '.join(map(str, as_list(v)))}" for k, v in perimeter.items())
        fam = None
        if within and within in P["returns"].columns and within not in perimeter:
            fam = sorted(P["returns"][within].dropna().unique().tolist(), key=str)
        F = _filter(tables, {within: fam}) if fam else {**tables, "_partial": []}
        Rf = _filter(F, perimeter, negate=True)
        label_r = (f"autres {key} de {within} {', '.join(map(str, fam))}" if fam else f"autres {key}")
    else:
        P, F, Rf = {**tables, "_partial": []}, {**tables, "_partial": []}, None
        values, label_p, label_r, fam = None, "ensemble du périmètre", None, None
    eP, eF = _engine(P), _engine(F)
    eR = _engine(Rf) if Rf is not None else None
    # dénominateur des taux : celui demandé s'il peut être filtré sur le périmètre, sinon l'autre table
    filterable = [t for t in (exposure, "production" if exposure == "sales" else "sales")
                  if t in P and t not in P["_partial"]]
    rate_table = filterable[0] if filterable else None
    prod_table = "production" if "production" in filterable else rate_table

    def lvl(s):
        return level_from_sigma(s, sigma_red, sigma_orange)

    sections, errors = [], {}

    # ------------------------------------------------------------------ chaque analyse
    def run(name, func):
        sec = Section(name, TITLES[name])
        try:
            func(sec)
        except Exception as e:  # noqa: BLE001 - une analyse impossible ne bloque pas le rapport
            errors[name] = f"{type(e).__name__}: {e}"
            return
        if sec.results:
            sections.append(sec)

    def need_rates(name):
        if rate_table is None:
            raise ValueError("ni les ventes ni la production ne portent les colonnes du périmètre")

    def a_iqle(sec):
        need_rates("iqle")
        rp = eP.iqle(ref_quarter=ref, exposure=rate_table)
        tp = rp.table.set_index("window")
        ppm, evo_t = tp.at[0, "ppm"], tp.at[0, "ppm"] / tp.at[1, "ppm"] - 1 if tp.at[1, "ppm"] else np.nan
        evo = "" if not np.isfinite(evo_t) else f" Sur un an : {'+' if evo_t >= 0 else ''}{fr(100 * evo_t, 0)} %."
        if eR is not None:
            tr = eR.iqle(ref_quarter=ref, exposure=rate_table).table.set_index("window")
            ratio, _, s = rate_test(tp.at[0, "returns"], tp.at[0, "sales_avg3"], tr.at[0, "returns"],
                                    tr.at[0, "sales_avg3"])
            text = (f"{fr(ppm, 0)} ppM sur 12 mois glissants contre {fr(tr.at[0, 'ppm'], 0)} ppM pour les {label_r} "
                    f"(×{fr(ratio)}).{evo}")
            title = f"IQLE {fr(ppm, 0)} ppM, ×{fr(ratio)} la référence"
        else:
            _, _, s = rate_test(tp.at[0, "returns"], tp.at[0, "sales_avg3"], tp.at[1, "returns"],
                                tp.at[1, "sales_avg3"])
            text = f"{fr(ppm, 0)} ppM sur les 12 mois à fin {ref}.{evo}"
            title = f"IQLE {fr(ppm, 0)} ppM"
        sec.results.append((rp, [None]))
        sec.insights.append(Insight(lvl(s), "iqle", title, text, _sig(s)))

    def a_tev_compare(sec):
        need_rates("tev_compare")
        if eR is None:
            raise ValueError("comparaison impossible sans périmètre")
        ta = eP.tev(ref_quarter=ref, exposure=rate_table)
        tb = eR.tev(ref_quarter=ref, exposure=rate_table)
        cmp = compare_tev(ta, tb, labels=(label_p, label_r), layouts=["side_by_side", "map"])
        t = cmp.table
        g_ratio, g_p = cmp.meta.get("global_ratio"), cmp.meta.get("global_p_value")
        if cmp.meta["gaps"]:
            s = float(sigma_from_p(t.loc[t["signalled"], "p_value"].min()))
            level, title = lvl(s), f"TEV au-dessus de la référence sur {len(cmp.meta['gaps'])} année(s)"
        elif g_ratio is not None and g_p is not None and g_ratio >= 1.5 and g_p < 0.01:
            # aucune année isolée ne franchit le seuil, mais l'écart toutes années confondues est net
            s = float(sigma_from_p(g_p / 2))
            level, title = max(lvl(s), "orange", key=lambda x: -LEVELS[x][0]), \
                f"TEV ×{fr(g_ratio)} la référence toutes années confondues"
        else:
            s, level, title = None, "vert", "TEV en ligne avec la référence"
        sec.results.append((cmp, ["tev_side_by_side", "tev_map"]))
        sec.insights.append(Insight(level, "tev_compare", title, cmp.meta["gap_headline"], _sig(s)))

    def a_tev_drift(sec):
        need_rates("tev_drift")
        r = eP.tev(ref_quarter=ref, exposure=rate_table, drift=True)
        d = r.meta["drift"]
        s = float(sigma_from_p(min(b["p_value"] for b in d))) if d else None
        title = (f"Dérive de {len(d)} année(s) de fabrication" if d else "Aucune année de fabrication en dérive")
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if d else "vert", "tev_drift", title, r.meta["drift_headline"], _sig(s)))

    def a_cusum(sec):
        need_rates("cusum")
        if rate_table != "sales":
            raise ValueError("le CUSUM a besoin des ventes mensuelles du périmètre (une production par lots ou "
                             "campagnes laisse des mois sans volume)")
        ref_ppm = None
        if eR is not None:
            # même base que le CUSUM du périmètre : retours / volume des mêmes mois, sur les 12 derniers mois
            fam_series = eR.cusum(ref_quarter=ref, exposure=rate_table).table.tail(12)
            ref_ppm = float(fam_series["returns"].sum() / fam_series["exposure"].sum() * 1e6)
        r = eP.cusum(ref_quarter=ref, exposure=rate_table, reference_ppm=ref_ppm)
        a = r.meta["alarms"][0] if r.meta["alarms"] else None
        last = r.table.tail(12)                         # écart des 12 derniers mois au taux de référence (signé)
        s = float(poisson_signed_sigma(last["returns"].sum(), last["expected"].sum()))
        if a and a["in_alarm"]:
            level, title = "rouge", f"Alerte CUSUM depuis {a['first_alarm'][5:]}/{a['first_alarm'][:4]}"
        elif a and a["first_alarm"]:
            level, title = "orange", "Alerte CUSUM passée, retombée depuis"
        else:
            level, title = "vert", "Pas d'alerte CUSUM"
        sec.results.append((r, [None]))
        sec.insights.append(Insight(level, "cusum", title, r.meta["headline"], _sig(s)))

    def a_funnel(sec):
        by = key or "reference"
        r = eF.funnel(by=by, ref_quarter=ref, exposure="auto", highlight=values)
        t = r.table
        if values is not None:
            row = t[t[by].isin(values)]
            if row.empty:
                raise ValueError(f"{key} {values} absent du funnel (pas de volume)")
            s = float(row["sigma"].max())
            text = (f"{label_p} : {fr(row['ppm'].iloc[0], 0)} ppM pour {fr(row['volume'].iloc[0], 0)} de volume, "
                    f"{fr(s)}σ par rapport au ppM moyen de la population comparée ({fr(r.meta['mean_ppm'], 0)}). "
                    f"Statut : {row['status'].iloc[0]}.")
            title = f"Funnel : {row['status'].iloc[0]}"
        else:
            s = float(t["sigma"].max())
            text, title = r.meta["headline"], f"Funnel : {int(r.value)} {by} au-dessus de 99,8 %"
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s), "funnel", title, text, _sig(s)))

    def a_law_l(sec):
        by = key or "reference"
        need_rates("law_l")
        r = eF.law_l(by=by, ref_quarter=ref, exposure=rate_table, highlight=values)
        t = r.table
        if values is not None:
            row = t[t[by].isin(values)]
            if row.empty or row["fct_l"].isna().all():
                raise ValueError(f"{key} {values} hors du périmètre de la loi L (volume sous le seuil)")
            f = float(row["fct_l"].max())
            s = f if f > 0 else 0.0                       # FctL est déjà exprimé en écarts-types (σL)
            text = (f"{label_p} : FctL = {fr(f)} (rang {int(row['rank'].iloc[0])} sur {int(t['rank'].notna().sum())}), "
                    f"{fr(row['ppm'].iloc[0], 0)} ppM pour {int(row['returns'].iloc[0])} retours.")
            title = f"Loi L : FctL {fr(f)}"
        else:
            s = float(t["fct_l"].max()) if t["fct_l"].notna().any() else None
            text, title = r.meta["headline"], "Loi L"
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s), "law_l", title, text, _sig(s)))

    def a_constant_exposure(sec):
        need_rates("constant_exposure")
        tbl = prod_table
        rp = eP.constant_exposure(ref_quarter=ref, exposure=tbl, exposures=[1, 3, 5])
        tp = rp.table[rp.table["exposure_limit"] == 3].dropna(subset=["ppm"])
        if tp.empty:
            raise ValueError("pas de cohorte avec 3 trimestres de recul")
        lastp = tp.iloc[-1]
        if eR is not None:
            tr = eR.constant_exposure(ref_quarter=ref, exposure=tbl, exposures=[3]).table
            same = tr[tr["period"] == lastp["period"]]
            if same.empty:
                raise ValueError("pas de cohorte comparable dans la référence")
            ratio, _, s = rate_test(lastp["returns"], lastp["exposure"], same["returns"].iloc[0],
                                    same["exposure"].iloc[0])
            text = (f"Dernière cohorte ({pd.Timestamp(lastp['period']):%m/%Y}) à 3 trimestres : "
                    f"{fr(lastp['ppm'], 0)} ppM contre {fr(same['ppm'].iloc[0], 0)} ppM pour les {label_r} (×{fr(ratio)}).")
        else:
            hist = tp.iloc[:-1]
            ratio, _, s = rate_test(lastp["returns"], lastp["exposure"], hist["returns"].sum(),
                                    hist["exposure"].sum())
            text = (f"Dernière cohorte ({pd.Timestamp(lastp['period']):%m/%Y}) à 3 trimestres : "
                    f"{fr(lastp['ppm'], 0)} ppM, ×{fr(ratio)} par rapport aux cohortes précédentes.")
        sec.results.append((rp, [None]))
        sec.insights.append(Insight(lvl(s), "constant_exposure", f"Exposition constante : ×{fr(ratio)}", text,
                                    _sig(s)))

    def a_chain_ladder(sec):
        need_rates("chain_ladder")
        r = eP.chain_ladder(ref_quarter=ref, exposure=prod_table)
        ab = r.table[r.table["above_reference"]]
        s = float(ab["sigma"].max()) if len(ab) else None
        title = (f"{len(ab)} cohorte(s) projetée(s) au-dessus de l'habituel" if len(ab) else
                 "Projections dans le niveau habituel")
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if len(ab) else "vert", "chain_ladder", title, r.meta["headline"],
                                    _sig(s)))

    def a_changepoint(sec):
        need_rates("changepoint")
        r = eP.production_changepoint(ref_quarter=ref, exposure=prod_table)
        m = r.meta
        up = m["detected"] and m["direction"] == "hausse"
        s = m["sigma"] if up else None
        title = (f"Rupture de production en {m['change_month'][5:]}/{m['change_month'][:4]} (×{fr(m['ratio'])})"
                 if m["detected"] else "Pas de rupture de production")
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if up else ("info" if m["detected"] else "vert"), "changepoint", title,
                                    m["headline"], _sig(s)))

    def a_defect_emergence(sec):
        r = eP.defect_emergence(ref_quarter=ref)
        em = r.table[r.table["emerging"]]
        s = float(em["sigma"].max()) if len(em) else None
        title = f"{len(em)} code(s) défaut en émergence" if len(em) else "Pas de code défaut en émergence"
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if len(em) else "vert", "defect_emergence", title, r.meta["headline"],
                                    _sig(s)))

    def a_seasonality(sec):
        r = eP.seasonality(ref_quarter=ref)
        rec = r.table.tail(12)
        an = rec[rec["anomaly"]]
        s = float(an["sigma"].max()) if len(an) else None
        title = f"{len(an)} mois hors norme pour la saison" if len(an) else "Aucun mois hors norme pour la saison"
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if len(an) else "vert", "seasonality", title, r.meta["headline"],
                                    _sig(s)))

    def a_anomaly_matrix(sec):
        rows = key or "reference"
        if market not in F["returns"].columns or market == rows:
            raise ValueError(f"colonne '{market}' absente ou identique à '{rows}'")
        r = eF.anomaly_matrix(rows=rows, cols=market, ref_quarter=ref)
        t = r.table
        if values is not None:
            mine = t[t[rows].isin(values)]
            fl = mine[mine["flagged"]]
            s = float(fl["sigma"].max()) if len(fl) else None
            text = (f"{label_p} retourne anormalement en " + ", ".join(
                f"{c} (×{fr(x)}, {fr(z)}σ)" for c, x, z in fl[[market, "ratio", "sigma"]].values) + "."
                if len(fl) else f"Pas de {market} où {label_p} retourne anormalement.")
        else:
            fl = t[t["flagged"]]
            s = float(fl["sigma"].max()) if len(fl) else None
            text = r.meta["headline"]
        title = f"{len(fl)} anomalie(s) locale(s) par {market}" if len(fl) else f"Pas d'anomalie locale par {market}"
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if len(fl) else "vert", "anomaly_matrix", title, text, _sig(s)))

    def a_mix_rate(sec):
        by = key if (key and key != within) else within
        if not by:
            raise ValueError("effet mix / taux : donner un périmètre (perimeter) ou un regroupement (within)")
        # même définition que la section IQLE : volume = moyenne des 3 dernières années glissantes
        r = eF.mix_rate(by=by, ref_quarter=ref, exposure="auto", rate="iqle")
        nom = r.meta["rate_label"]
        sec.results.append((r, [None]))
        sec.insights.append(Insight("info", "mix_rate", f"Évolution de l'{nom} {'de la famille' if fam else 'global'} : "
                                                        f"{'+' if r.value >= 0 else ''}{fr(r.value)} ppM",
                                    r.meta["headline"]))

    def a_divein(sec):
        if values is None:
            raise ValueError("le dive-in compare un périmètre à sa famille : donner 'perimeter'")
        w = within if fam else None
        scr = engine.criteria_screening(by=key, target=values, within=w)
        sig = scr.table[scr.table["significant"]]
        results = [(scr, [None])]
        text = scr.meta["headline"]
        if len(sig):
            st = engine.influential_strata(by=key, target=values, within=w)
            results.append((st, [None]))
            text = st.meta["headline"] + " " + text
            if len(sig) >= 2:
                results.append((engine.returns_flow(by=key, target=values, within=w), [None]))
        s = float(sig["sigma"].max()) if len(sig) else None
        sec.results.extend(results)
        sec.insights.append(Insight("info", "divein", f"Où chercher : {len(sig)} critère(s) distinctif(s)"
                                    + (f", d'abord {sig['criterion'].iloc[0]}" if len(sig) else ""), text, _sig(s)))

    funcs = {"iqle": a_iqle, "tev_compare": a_tev_compare, "tev_drift": a_tev_drift, "cusum": a_cusum,
             "funnel": a_funnel, "law_l": a_law_l, "constant_exposure": a_constant_exposure,
             "chain_ladder": a_chain_ladder, "changepoint": a_changepoint, "defect_emergence": a_defect_emergence,
             "seasonality": a_seasonality, "anomaly_matrix": a_anomaly_matrix, "mix_rate": a_mix_rate,
             "divein": a_divein}
    for n in names:
        run(n, funcs[n])
    return AnalysisReport(label_p, label_r, ref, sections, errors, sigma_red, sigma_orange)
