"""Bilan « fabrication » clé en main : un appel enchaîne tous les calculs et graphes CGL sur un périmètre.

    from qualikpi.report_cgl import analyse_cgl
    rapport = analyse_cgl(q, perimeter={"CAI": "753125"}, ref_quarter="2026Q3")
    rapport.summary()            # points clés
    rapport.to_html("cgl.html")  # page autonome : synthèse puis une section par analyse
    rapport.sections             # résultats et graphes, pour une webapp (voir integrations.streamlit)

Sections (dans l'ordre)
    1. ``cgl_completion`` : remplissage CGL / MACRO, par trimestre de retour et par usine, part exploitable ;
    2. ``cgl_production_check`` : PROD_CGL contre F_PRODUCTION (si ``production`` est chargée) ;
    3. ``cgl_iqle`` : IQLP calculé avec PROD_CGL (retours exploitables), comparé à l'IQLP classique ;
    4. ``cgl_tev`` : TEV avec PROD_CGL, avec la détection de dérive des années de fabrication ;
    5. ``cgl_compare`` : funnel et loi L des CGL du périmètre ;
    6. ``cgl_materials`` : composants et matières (carte des matières, treemap) ;
    7. ``cgl_material_detail`` : funnel et loi L par matière pour les composants les plus parlants.

Le résultat est un :class:`qualikpi.report.AnalysisReport` (mêmes sorties que :func:`analyse_package`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ._utils import as_list
from .core import QualityKPI
from .kpis._stats import fr, level_from_sigma
from .kpis.cgl import cgl_completion, cgl_materials, cgl_production_check, cgl_tables, material_tables
from .report import TITLES, AnalysisReport, Insight, Section, _sig

CGL_ANALYSES = ("cgl_completion", "cgl_production_check", "cgl_iqle", "cgl_tev", "cgl_compare", "cgl_materials",
                "cgl_material_detail")
TITLES.update({
    "cgl_completion": "Remplissage des codes CGL / MACRO",
    "cgl_production_check": "PROD_CGL comparée à F_PRODUCTION",
    "cgl_iqle": "IQLP avec la production par CGL",
    "cgl_tev": "TEV avec la production par CGL",
    "cgl_compare": "Comparaison des CGL (funnel, loi L)",
    "cgl_materials": "Composants et matières",
    "cgl_material_detail": "Matières : funnel et loi L par composant",
})


def _filtrer(tables: dict, perimeter: dict | None) -> tuple[dict, list[str]]:
    """Applique le périmètre à chaque table qui porte ses colonnes. ``cgl_production`` sans ces colonnes est
    restreinte aux CAI (``reference``) du périmètre, pris dans ``production`` ou dans les retours."""
    notes: list[str] = []
    if not perimeter:
        return dict(tables), notes
    out = {}
    for name, df in tables.items():
        if name == "cgl_components":
            out[name] = df
            continue
        cols = [c for c in perimeter if c in df.columns]
        if len(cols) < len(perimeter):
            out[name] = df
            continue
        m = np.ones(len(df), bool)
        for c in cols:
            m &= df[c].astype("string").str.strip().isin([str(v).strip() for v in as_list(perimeter[c])]).to_numpy()
        out[name] = df[m]
    cp = tables.get("cgl_production")
    absent = [c for c in perimeter if cp is not None and c not in cp.columns]
    if absent:
        fp = tables.get("production")
        if fp is not None and "reference" in fp.columns and "reference" in cp.columns \
                and all(c in fp.columns for c in perimeter):
            # attribut produit (sculpture, PCP…) : CAI du périmètre pris dans F_PRODUCTION
            refs = set(out["production"]["reference"].astype("string").str.strip().dropna())
            out["cgl_production"] = cp[cp["reference"].astype("string").str.strip().isin(refs)]
            notes.append(f"PROD_CGL restreinte aux {len(refs)} CAI du périmètre (colonnes {absent} prises dans "
                         f"F_PRODUCTION).")
        else:
            # critère propre aux retours (groupe de dommage…) : la production reste entière
            out["cgl_production"] = cp
            notes.append(f"Filtre {absent} appliqué aux retours seulement : la production n'est pas filtrée.")
    return out, notes


def analyse_cgl(engine: QualityKPI, perimeter: dict | None = None, ref_quarter=None, analyses=None,
                n_components: int = 4, plant: str = "site", sigma_red: float = 3.0,
                sigma_orange: float = 2.0) -> AnalysisReport:
    """Bilan CGL / composants / matières d'un périmètre. Avec un mapping, le périmètre se donne avec ses noms
    (``{"CAI": "753125"}``, ``{"RD_DAMAGE_GROUP_C": "R2"}`` pour ne garder qu'un groupe de dommage) et le bilan
    les affiche ; ``plant`` aussi (``plant="MANUFACT_PLANT_C"``)."""
    from dataclasses import replace

    from .noms import _motif, _traduire_texte, noms_affiches, traduire_resultat

    vers_canon = engine.mapping.noms_canoniques()
    vers_user = engine.mapping.noms_utilisateur()
    rapport = _analyse_cgl(engine.tables, {vers_canon.get(k, k): v for k, v in (perimeter or {}).items()} or None,
                           ref_quarter, analyses, n_components, vers_canon.get(plant, plant), sigma_red,
                           sigma_orange)
    if not vers_canon:
        return rapport
    noms = noms_affiches(vers_user)
    motif = _motif(noms)

    def t(x):
        return _traduire_texte(x, noms, motif) if isinstance(x, str) else x

    sections = [replace(sec, title=t(sec.title),
                        results=[(traduire_resultat(r, vers_user), k) for r, k in sec.results],
                        insights=[replace(i, title=t(i.title), text=t(i.text)) for i in sec.insights])
                for sec in rapport.sections]
    return replace(rapport, perimeter_label=t(rapport.perimeter_label), reference_label=t(rapport.reference_label),
                   sections=sections, errors={k: t(v) for k, v in rapport.errors.items()})


def _analyse_cgl(tables: dict, perimeter, ref_quarter, analyses, n_components, plant, sigma_red,
                 sigma_orange) -> AnalysisReport:
    from .kpis.analyses import funnel
    from .kpis.rates import _resolve_ref, iqle, law_l, tev

    for need in ("returns", "cgl_production"):
        if need not in tables:
            raise ValueError(f"analyse_cgl : la table '{need}' est nécessaire.")
    names = list(analyses) if analyses else list(CGL_ANALYSES)
    unknown = [a for a in names if a not in CGL_ANALYSES]
    if unknown:
        raise ValueError(f"analyse_cgl : analyses inconnues {unknown}. Choix : {list(CGL_ANALYSES)}")
    P, notes = _filtrer({k: v for k, v in tables.items() if v is not None}, perimeter)
    R, CP, CC, FP = P["returns"], P["cgl_production"], P.get("cgl_components"), P.get("production")
    if R.empty:
        raise ValueError(f"analyse_cgl : aucun retour pour le périmètre {perimeter}.")
    ref = str(_resolve_ref(ref_quarter, R["return_date"]))
    label = (" · ".join(f"{k} {', '.join(map(str, as_list(v)))}" for k, v in perimeter.items())
             if perimeter else "ensemble du périmètre")
    T = cgl_tables(R, CP, plant)
    Rc, Pc = T["returns"], T["production"]
    sections, errors = [], {}
    state: dict = {}

    def lvl(s):
        return level_from_sigma(s, sigma_red, sigma_orange)

    def run(name, func):
        sec = Section(name, TITLES[name])
        try:
            func(sec)
        except Exception as e:  # noqa: BLE001 - une analyse impossible ne bloque pas le bilan
            errors[name] = f"{type(e).__name__}: {e}"
            return
        if sec.results:
            sections.append(sec)

    def a_completion(sec):
        r = cgl_completion(R, CP, plant=plant)
        state["used_pct"] = r.value
        sec.results.append((r, [None]))
        if plant in R.columns:
            sec.results.append((cgl_completion(R, CP, by=plant, plant=plant), [None]))
        text = r.meta["headline"] + ("" if not notes else " " + " ".join(notes))
        sec.insights.append(Insight("info", "cgl_completion", f"{fr(r.value, 0)} % des retours exploitables", text))

    def a_check(sec):
        if FP is None:
            raise ValueError("table 'production' (F_PRODUCTION) non chargée")
        r = cgl_production_check(CP, FP)
        g = cgl_production_check(CP, FP, by=r.meta["keys"] or None) if r.meta["keys"] else None
        sec.results.append((r, [None]))
        if g is not None:
            sec.results.append((g, [None]))
        gap = abs(r.value) if r.value is not None and np.isfinite(r.value) else np.nan
        level = "vert" if gap <= 5 else "orange" if gap <= 15 else "rouge"
        sign = "+" if r.value >= 0 else ""
        sec.insights.append(Insight(level, "cgl_production_check",
                                    f"PROD_CGL {sign}{fr(r.value)} % par rapport à F_PRODUCTION", r.meta["headline"]))

    def a_iqle(sec):
        r = iqle(returns=Rc, production=Pc, exposure="production", ref_quarter=ref)
        sec.results.append((r, [None]))
        tp = r.table.set_index("window")
        ppm = tp.at[0, "ppm"]
        text = (f"IQLP avec PROD_CGL : {fr(ppm, 0)} ppM sur les 12 mois à fin {ref}, calculé sur "
                f"{fr(state.get('used_pct', np.nan), 0)} % des retours (ceux retrouvés dans PROD_CGL).")
        if FP is not None:
            classic = iqle(returns=R, production=FP, exposure="production", ref_quarter=ref).table.set_index("window")
            text += (f" IQLP classique (F_PRODUCTION, tous les retours) : {fr(classic.at[0, 'ppm'], 0)} ppM. "
                     f"L'écart vient des retours sans code et de la différence entre les deux productions.")
        sec.insights.append(Insight("info", "cgl_iqle", f"IQLP PROD_CGL {fr(ppm, 0)} ppM", text))

    def a_tev(sec):
        r = tev(returns=Rc, production=Pc, exposure="production", ref_quarter=ref, drift=True)
        d = r.meta["drift"]
        from .kpis._stats import sigma_from_p

        s = float(sigma_from_p(min(b["p_value"] for b in d))) if d else None
        sec.results.append((r, [None]))
        sec.insights.append(Insight(lvl(s) if d else "vert", "cgl_tev",
                                    f"Dérive de {len(d)} année(s) de fabrication" if d else
                                    "Aucune année de fabrication en dérive", r.meta["drift_headline"], _sig(s)))

    def a_compare(sec):
        f = funnel(returns=Rc, production=Pc, by="cgl", exposure="production", ref_quarter=ref)
        sec.results.append((f, [None]))
        s = float(f.table["sigma"].max()) if len(f.table) else None
        try:
            sec.results.append((law_l(returns=Rc, production=Pc, by="cgl", exposure="production", ref_quarter=ref),
                                [None]))
        except Exception as e:  # noqa: BLE001 - trop peu de CGL au-dessus du seuil : funnel seul
            errors["cgl_compare (loi L)"] = f"{type(e).__name__}: {e}"
        n = int(f.value or 0)
        sec.insights.append(Insight(lvl(s) if n else "vert", "cgl_compare",
                                    f"{n} CGL au-dessus de la limite 99,8 %" if n else "Aucun CGL hors norme",
                                    f.meta["headline"], _sig(s) if n else None))

    def a_materials(sec):
        if CC is None:
            raise ValueError("table 'cgl_components' non chargée")
        r = cgl_materials(R, CP, CC, ref_quarter=ref, plant=plant)
        state["materials"] = r.table
        sec.results.append((r, ["material_map", "material_treemap"]))
        fl = r.table[r.table["status"] == "au-dessus 99,8 %"]
        s = float(fl["sigma"].max()) if len(fl) else None
        sec.insights.append(Insight(lvl(s) if len(fl) else "vert", "cgl_materials",
                                    f"{len(fl)} matière(s) hors norme dans leur composant" if len(fl) else
                                    "Aucune matière hors norme", r.meta["headline"], _sig(s)))

    def a_detail(sec):
        if CC is None:
            raise ValueError("table 'cgl_components' non chargée")
        mt = state.get("materials")
        if mt is None:
            mt = cgl_materials(R, CP, CC, ref_quarter=ref, plant=plant).table
        stats = mt.groupby("component").agg(n=("material", "size"), returns=("returns", "sum"),
                                            top=("sigma", "max"))
        stats = stats[stats["n"] >= 2].sort_values(["top", "returns"], ascending=False)
        chosen = list(stats.index[:n_components])
        if not chosen:
            raise ValueError("aucun composant avec au moins deux matières")
        M = material_tables(R, CP, CC, component=chosen, plant=plant)
        lines = []
        for comp in chosen:
            rc, pc = M["returns"][M["returns"]["component"] == comp], M["production"][M["production"]["component"] == comp]
            f = funnel(returns=rc, production=pc, by="material", exposure="production", ref_quarter=ref)
            f.label = f"{comp} — {f.label}"
            sec.results.append((f, [None]))
            try:
                ll = law_l(returns=rc, production=pc, by="material", exposure="production", ref_quarter=ref)
                ll.label = f"{comp} — {ll.label}"
                sec.results.append((ll, [None]))
            except Exception:  # noqa: BLE001 - loi L impossible (volumes sous le seuil) : funnel seul
                pass
            lines.append(f"{comp} : {f.meta['headline']}")
        sec.insights.append(Insight("info", "cgl_material_detail",
                                    f"Détail de {len(chosen)} composant(s) : {', '.join(map(str, chosen))}",
                                    " ".join(lines)))

    funcs = {"cgl_completion": a_completion, "cgl_production_check": a_check, "cgl_iqle": a_iqle, "cgl_tev": a_tev,
             "cgl_compare": a_compare, "cgl_materials": a_materials, "cgl_material_detail": a_detail}
    if "cgl_completion" not in names:
        state["used_pct"] = cgl_completion(R, CP, plant=plant).value
    for n in names:
        run(n, funcs[n])
    return AnalysisReport(label, "autres CGL / matières du même composant", ref, sections, errors, sigma_red,
                          sigma_orange)


__all__ = ["analyse_cgl", "CGL_ANALYSES"]
