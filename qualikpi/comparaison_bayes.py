"""Projection actuelle face à la projection bayésienne (``tev_bayes``), sur les mêmes données.

Les projections de la librairie reposent sur des méthodes différentes (chain-ladder, Bornhuetter-Ferguson,
Weibull unique). :func:`comparer_bayes` prend le résultat d'une de ces projections et calcule la projection
bayésienne **dans les mêmes conditions** : même périmètre, même dénominateur (ventes ou production), même
trimestre de référence, même horizon, même maille de cohorte, intervalle au même niveau (90 %). Elle renvoie la
projection bayésienne et un tableau cohorte par cohorte, pour juger les deux méthodes côte à côte :

    res = q.chain_ladder()
    cmp = comparer_bayes(res, q)
    cmp["table"]                   # actuelle / bayésienne / écart, cohorte par cohorte
    cmp["bayes"].plot(**cmp["plot"])

KPI pris en charge : ``tev`` (avec ``projection=True``, comparaison par année de fabrication), ``chain_ladder``
et ``maturity_projection`` (par trimestre de fabrication), ``iqle`` avec ``projection="maturity"`` (par année
glissante : l'IQLE une fois arrivés tous les retours des ventes, ou de la production, du dénominateur).

Conventions d'âge : ``tev_bayes`` et la TEV projettent jusqu'à l'âge ``horizon`` inclus. ``chain_ladder`` compte
les âges 0 à ``horizon`` − 1 et ``maturity_projection`` ``maturity_quarters`` trimestres de vie : horizon − 1.
L'IQLE à maturité suit la convention de la TEV (âge de maturité inclus).

Méthode rapide (Bayes empirique) seulement : quelques secondes. Par défaut, la loi de délai est apprise sur le
périmètre de la projection actuelle (comparaison stricte). ``by`` / ``target`` / ``levels`` / ``law_level``
permettent de passer des données plus larges (ex. toute la sculpture d'un CAI) et de ne projeter que la cible.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .result import KPIResult

KPI_COMPARABLES = ("tev", "chain_ladder", "maturity_projection", "iqle")
NIVEAU = 0.9
COLONNES = ["cohort", "status", "current_method", "age_observed", "observed_ppm", "current_ppm", "current_lower",
            "current_upper", "bayes_ppm", "bayes_lower", "bayes_upper", "gap_pct", "disjoint", "bayes_level"]


def comparable(result) -> bool:
    """Le résultat porte-t-il une projection que :func:`comparer_bayes` sait refaire en bayésien ?"""
    if not isinstance(result, KPIResult) or result.name not in KPI_COMPARABLES:
        return False
    if result.name == "iqle":
        proj = result.meta.get("projection") or {}
        return (result.params.get("projection") == "maturity" and proj.get("maturity_quarters") is not None
                and "ppm_proj" in result.table.columns)
    return result.name != "tev" or bool(result.params.get("projection")) and bool(result.meta.get("projection"))


def _cles_iqle(result: KPIResult) -> list:
    return [c for c in (result.params.get("by") or []) if c in result.table.columns]


def _reglages(result: KPIResult) -> dict:
    """Paramètres de ``tev_bayes`` qui reproduisent les conditions de la projection actuelle."""
    p, m = result.params, result.meta
    if result.name == "tev":
        horizon = int(m["maturity_quarters"])                # âge h inclus, même convention
        reglages = {"exposure": p.get("exposure", "sales"), "ref_quarter": p.get("ref_quarter")}
    elif result.name == "iqle":                                # même convention que la TEV
        horizon = int(m["projection"]["maturity_quarters"])
        reglages = {"exposure": p.get("exposure", "sales"), "ref_quarter": p.get("ref_quarter"),
                    "rolling_windows": int(p.get("n_windows", 4))}
        if p.get("by"):
            reglages["by"] = list(p["by"])
    elif result.name == "chain_ladder":
        horizon = int(p.get("horizon", 12)) - 1               # âges 0 à horizon − 1
        reglages = {"exposure": p.get("exposure", "production"), "ref_quarter": p.get("ref_quarter")}
    else:                                                     # maturity_projection
        horizon = int(m.get("maturity_quarters") or p.get("maturity_quarters") or 12) - 1   # trimestres de vie
        reglages = {"exposure": "production", "as_of": p.get("as_of")}
        if p.get("by"):
            reglages["by"] = p["by"]
    return {**{k: v for k, v in reglages.items() if v is not None}, "horizon": horizon}


def _actuelle(result: KPIResult) -> pd.DataFrame:
    """Projection actuelle, une ligne par cohorte : colonnes ``cohort`` (+ ``by``), ``status``, ``current_*``."""
    if result.name == "tev":
        lignes = [d for d in result.meta["projection"] if d.get("observed_age") is not None]
        t = pd.DataFrame(lignes)
        if t.empty:
            return pd.DataFrame(columns=["cohort"])
        return pd.DataFrame({"cohort": t["cohort_year"].astype(int).astype(str), "status": "projetée",
                             "current_method": t.get("method", "chain-ladder"),
                             "age_observed": t["observed_age"], "observed_ppm": t["observed_ppm"],
                             "current_ppm": t["projected_ppm"], "current_lower": t.get("low_ppm"),
                             "current_upper": t.get("high_ppm")})
    if result.name == "iqle":                                  # une ligne par groupe et année glissante
        t = result.table
        t = t[(t["window"] >= 0) & t["ppm_proj"].notna()]
        by = _cles_iqle(result)
        out = t[by + ["label"]].rename(columns={"label": "cohort"}).assign(
            status=np.where(t["share_projected"].fillna(1) <= 0, "mûre", "projetée"),
            current_method="IQLE à maturité (chain-ladder)", age_observed=np.nan,
            observed_ppm=t["ppm"], current_ppm=t["ppm_proj"], current_lower=t["ppm_proj_low"],
            current_upper=t["ppm_proj_high"])
        return out.astype({"cohort": str}).reset_index(drop=True)
    t = result.table.copy()
    by = [c for c in (result.params.get("by") or []) if c in t.columns]
    if result.name == "chain_ladder":
        t = t[t["status"] != "mûre"]
        out = t[by + ["cohort", "status"]].assign(
            current_method="chain-ladder", age_observed=t["age_observed"], observed_ppm=t["observed_ppm"],
            current_ppm=t["projected_ppm"], current_lower=t["lower_ppm"], current_upper=t["upper_ppm"])
    else:
        t = t[t["completion_pct"] < 99.5] if "completion_pct" in t.columns else t
        out = t[by + ["cohort"]].assign(
            status="projetée", current_method="Weibull unique",
            age_observed=(t["age_months"] // 3).astype(int) if "age_months" in t.columns else np.nan,
            observed_ppm=t["obs_ppm"], current_ppm=t["projected_ppm"], current_lower=np.nan, current_upper=np.nan)
    return out.astype({"cohort": str}).reset_index(drop=True)


def _bayesienne(result: KPIResult, bayes: KPIResult) -> pd.DataFrame:
    """Projection bayésienne à la même maille que la projection actuelle."""
    if result.name == "tev":                                   # somme des trimestres de l'année, tirage par tirage
        a = pd.DataFrame(bayes.meta.get("year_summary") or [])
        if a.empty:
            return pd.DataFrame(columns=["cohort"])
        a = a[a.get("cohorts", 1) > 0] if "cohorts" in a.columns else a
        t = bayes.table
        niv = (f"{t['level'].iloc[0]} {t['level_value'].iloc[0]}".strip() if len(t) and "level" in t.columns
               else "")
        return pd.DataFrame({"cohort": a["year"].astype(int).astype(str), "bayes_ppm": a["projected_ppm"],
                             "bayes_lower": a["projected_ppm_lower"], "bayes_upper": a["projected_ppm_upper"],
                             "bayes_level": niv})
    if result.name == "iqle":                                  # années glissantes, tirage par tirage
        a = pd.DataFrame(bayes.meta.get("rolling_summary") or [])
        if a.empty:
            return pd.DataFrame(columns=["cohort"])
        libelles = result.table.drop_duplicates("window").set_index("window")["label"]
        by = [c for c in _cles_iqle(result) if c in a.columns]
        a = a[a["window"].isin(libelles.index)]
        t = bayes.table
        niv = {}
        if len(t) and "level" in t.columns:
            for _, r in t.drop_duplicates(by or None).iterrows() if by else [(0, t.iloc[0])]:
                niv[tuple(str(r[c]) for c in by)] = f"{r['level']} {r['level_value']}".strip()
        return a[by].astype(str).assign(
            cohort=a["window"].map(libelles).astype(str).to_numpy(), bayes_ppm=a["projected_ppm"].to_numpy(),
            bayes_lower=a["projected_ppm_lower"].to_numpy(), bayes_upper=a["projected_ppm_upper"].to_numpy(),
            bayes_share=a["share_projected"].to_numpy(),
            bayes_level=[niv.get(tuple(str(r[c]) for c in by), "ensemble des groupes" if by else
                                 next(iter(niv.values()), "")) for _, r in a.iterrows()])
    t = bayes.table
    t = t[t["status"] != "à venir"]
    by = [c for c in (result.params.get("by") or []) if c in t.columns]
    niveau = (t["level"].astype(str) + np.where(t["level_value"].astype(str).str.len() > 0,
                                                " " + t["level_value"].astype(str), "")) \
        if "level" in t.columns else ""
    return t[by + ["cohort"]].astype({"cohort": str}).assign(
        bayes_ppm=t["projected_ppm"], bayes_lower=t["lower_ppm"], bayes_upper=t["upper_ppm"], bayes_level=niveau)


def vue_bayes(result: KPIResult, cmp: dict) -> KPIResult:
    """Le résultat ``result`` (même KPI, même graphique) avec la projection bayésienne de ``cmp``
    (:func:`comparer_bayes`) à la place de la projection actuelle : un graphique de chain-ladder, de TEV ou de
    projection Weibull se compare alors à son jumeau bayésien, à l'identique.

    Les valeurs observées ne changent pas ; seules les valeurs projetées et leurs bornes sont remplacées pour les
    cohortes projetées en bayésien. Chain-ladder : une cohorte « trop récente » devient « projetée » si le
    bayésien la projette ; les cohortes au-dessus du niveau habituel sont recalculées avec la même règle (borne
    basse au-dessus).
    """
    import copy

    t_cmp = cmp["table"].dropna(subset=["bayes_ppm"])
    out = copy.deepcopy(result)
    out.label = f"{result.label or result.name} — projection bayésienne"
    out.meta = {**out.meta, "projection_method": "bayes"}
    if result.name == "chain_ladder":
        t = out.table.copy()
        by = [c for c in (result.params.get("by") or []) if c in t.columns]
        cles = by + ["cohort"]
        m = t[cles].astype({"cohort": str}).merge(t_cmp[cles + ["bayes_ppm", "bayes_lower", "bayes_upper"]]
                                                  .astype({"cohort": str}), on=cles, how="left")
        ok = m["bayes_ppm"].notna().to_numpy() & (t["status"] != "mûre").to_numpy()
        t.loc[ok, "projected_ppm"] = m.loc[ok, "bayes_ppm"].to_numpy()
        t.loc[ok, "lower_ppm"] = m.loc[ok, "bayes_lower"].to_numpy()
        t.loc[ok, "upper_ppm"] = m.loc[ok, "bayes_upper"].to_numpy()
        t.loc[ok, "status"] = "projetée"
        with np.errstate(divide="ignore", invalid="ignore"):
            t.loc[ok, "maturity_pct"] = (t.loc[ok, "observed_ppm"] / t.loc[ok, "projected_ppm"] * 100).to_numpy()
        ref = float(result.meta.get("reference_ppm", np.nan))
        t["above_reference"] = (t["lower_ppm"] > ref) & (t["status"] == "projetée")
        out.table = t
        out.meta["above"] = t.loc[t["above_reference"], "cohort"].tolist()
        out.value = int(t["above_reference"].sum())
    elif result.name == "maturity_projection":
        t = out.table.copy()
        by = [c for c in (result.params.get("by") or []) if c in t.columns]
        cles = by + ["cohort"]
        m = t[cles].astype({"cohort": str}).merge(t_cmp[cles + ["bayes_ppm"]].astype({"cohort": str}), on=cles,
                                                  how="left")
        ok = m["bayes_ppm"].notna().to_numpy()
        t.loc[ok, "projected_ppm"] = m.loc[ok, "bayes_ppm"].to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            t.loc[ok, "factor"] = (t.loc[ok, "projected_ppm"] / t.loc[ok, "obs_ppm"]).to_numpy()
        out.table = t
    elif result.name == "iqle":
        t = out.table.copy()
        by = _cles_iqle(result)
        cles = by + ["label"]
        cmp_t = t_cmp.rename(columns={"cohort": "label"})
        m = t[cles].astype(str).merge(cmp_t[cles + ["bayes_ppm", "bayes_lower", "bayes_upper"]
                                            + (["bayes_share"] if "bayes_share" in cmp_t.columns else [])]
                                      .astype({c: str for c in cles}), on=cles, how="left")
        ok = m["bayes_ppm"].notna().to_numpy() & t["ppm_proj"].notna().to_numpy()
        t.loc[ok, "ppm_proj"] = m.loc[ok, "bayes_ppm"].to_numpy()
        t.loc[ok, "ppm_proj_low"] = m.loc[ok, "bayes_lower"].to_numpy()
        t.loc[ok, "ppm_proj_high"] = m.loc[ok, "bayes_upper"].to_numpy()
        if "bayes_share" in m.columns:
            t.loc[ok, "share_projected"] = m.loc[ok, "bayes_share"].to_numpy()
        out.table = t
        if out.plot_defaults.get("title"):
            out.plot_defaults = {**out.plot_defaults, "title": f"{out.plot_defaults['title']} (bayésien)"}
    elif result.name == "tev":
        courbes = {str(d["cohort"]): d for d in cmp["bayes"].meta.get("year_curves") or []}
        t = out.table.copy()
        if "proj_ppm" in t.columns:
            for annee, d in courbes.items():
                if not annee.isdigit():
                    continue
                lignes = (t["cohort_year"].astype(int) == int(annee)) & t["proj_ppm"].notna()
                ages = t.loc[lignes, "age"].astype(int)
                dedans = ages < len(d["median"])
                idx = ages[dedans].index
                t.loc[idx, "proj_ppm"] = [d["median"][a] for a in ages[dedans]]
                t.loc[idx, "proj_low"] = [d["lower"][a] for a in ages[dedans]]
                t.loc[idx, "proj_high"] = [d["upper"][a] for a in ages[dedans]]
        out.table = t
        proj = []
        for d in out.meta.get("projection") or []:
            r = t_cmp[t_cmp["cohort"] == str(d["cohort_year"])]
            if len(r):
                d = {**d, "projected_ppm": float(r["bayes_ppm"].iloc[0]), "low_ppm": float(r["bayes_lower"].iloc[0]),
                     "high_ppm": float(r["bayes_upper"].iloc[0]), "method": "bayes"}
            proj.append(d)
        out.meta["projection"] = proj
    return out


def comparer_bayes(result: KPIResult, q, by=None, target=None, levels=None, law_level=None, **kwargs) -> dict:
    """Projection bayésienne alignée sur ``result`` (``tev`` avec projection, ``chain_ladder``,
    ``maturity_projection``), calculée sur les tables de ``q``.

    Renvoie ``{"bayes": KPIResult, "table": DataFrame, "plot": dict, "horizon": int, "notes": list}`` :

    - ``table`` : une ligne par cohorte projetée par la méthode actuelle (années de fabrication pour la TEV,
      trimestres sinon) : ``observed_ppm``, ``current_ppm`` / ``current_lower`` / ``current_upper``,
      ``bayes_ppm`` / ``bayes_lower`` / ``bayes_upper`` (intervalles à 90 %), ``gap_pct`` (écart du bayésien à
      l'actuelle, en %), ``disjoint`` (intervalles qui ne se recouvrent pas : les deux méthodes ne disent pas la
      même chose), ``bayes_level`` (niveau de la loi de délai retenu). Une cohorte trop récente pour la méthode
      actuelle garde sa ligne, avec la seule valeur bayésienne ;
    - ``plot`` : options pour ``bayes.plot(**plot)`` (vue par année pour la TEV) ;
    - ``meme_vue`` : ``result`` avec la projection bayésienne à la place de l'actuelle (:func:`vue_bayes`) : même
      graphique que la projection actuelle, ``meme_vue.plot()``.

    ``by`` / ``target`` / ``levels`` / ``law_level`` / ``kwargs`` : transmis à ``tev_bayes`` (ex. données de toute
    la sculpture, ``by="CAI", target="753125"``). Sans eux, la loi de délai vient du périmètre de ``q``.
    """
    if not comparable(result):
        raise ValueError(f"comparer_bayes : attend une projection parmi {', '.join(KPI_COMPARABLES)} "
                         "(TEV : projection=True).")
    reglages = _reglages(result)
    for cle, valeur in (("by", by), ("target", target), ("levels", levels), ("law_level", law_level)):
        if valeur is not None:
            reglages[cle] = valeur
    if "by" not in reglages:
        reglages["levels"] = reglages.get("levels", [])          # tout le périmètre d'un bloc, pas de cascade
    elif "levels" not in reglages and by is None:
        reglages["levels"] = []                                  # groupes de la projection actuelle → ensemble
    if result.name == "iqle" and "by" in reglages and target is None and by is None:
        reglages["levels"] = []                                  # groupes de l'IQLE, puis l'ensemble
    bayes = q.compute("tev_bayes", method="rapide", unit="Q", confidence=NIVEAU, **{**reglages, **kwargs})
    actuelle, bay = _actuelle(result), _bayesienne(result, bayes)
    cles = [c for c in actuelle.columns if c in bay.columns]          # cohorte (+ colonnes de by)
    if result.name == "iqle":
        actuelle = actuelle.astype({c: str for c in cles})
        if target is not None:                                   # seule la cible est projetée en bayésien
            gr = [c for c in cles if c != "cohort"]
            actuelle = actuelle.merge(bay[gr].drop_duplicates(), on=gr) if gr else actuelle
    elif target is not None and result.name != "tev":          # seule la cible est projetée en bayésien
        actuelle = actuelle[actuelle["cohort"].isin(bay["cohort"])]
    table = actuelle.merge(bay, on=cles, how="left")
    for col in ("bayes_ppm", "bayes_lower", "bayes_upper", "bayes_level"):
        if col not in table.columns:                          # rien de projeté en bayésien
            table[col] = np.nan
    if result.name == "chain_ladder":                           # trop récentes : seule la valeur bayésienne
        table["status"] = table["status"].fillna("projetée")
    with np.errstate(divide="ignore", invalid="ignore"):
        table["gap_pct"] = (table["bayes_ppm"] / table["current_ppm"].where(table["current_ppm"] > 0) - 1) * 100
    lo_c, hi_c = table["current_lower"].astype(float), table["current_upper"].astype(float)
    tol = 0.01                                              # ppM : arrondis des résumés bayésiens
    table["disjoint"] = ((table["bayes_lower"] - hi_c > tol) | (lo_c - table["bayes_upper"] > tol)).fillna(False)
    table = table[[c for c in cles if c != "cohort"] + [c for c in COLONNES if c in table.columns]]
    notes = [f"Mêmes données, même dénominateur ({reglages.get('exposure')}), jusqu'à l'âge "
             f"{reglages['horizon']} (trimestres), intervalles à {int(NIVEAU * 100)} %."]
    if result.name == "maturity_projection":
        notes.append("La projection actuelle (Weibull unique) n'a pas d'intervalle : seule la valeur centrale se "
                     "compare.")
    if result.name == "iqle":
        notes.append("IQLE à maturité : par année glissante, les ventes (ou la production) des 3 années du "
                     "dénominateur et tous leurs retours jusqu'à l'âge de maturité ; somme des cohortes, tirage par "
                     "tirage. La projection actuelle mesure la loi de délai sur tout le périmètre ; le bayésien "
                     "la prend au niveau le plus fin qui le permet.")
    if result.name == "tev":
        notes.append("TEV : années de fabrication, somme des trimestres de l'année (projection bayésienne "
                     "trimestrielle).")
    n_disj = int(table["disjoint"].sum())
    if n_disj:
        notes.append(f"{n_disj} cohorte(s) où les intervalles ne se recouvrent pas : les deux méthodes divergent.")
    plot = {"view": "year"} if result.name == "tev" else {}
    sortie = {"bayes": bayes, "table": table.reset_index(drop=True), "plot": plot, "horizon": reglages["horizon"],
              "notes": notes}
    sortie["meme_vue"] = vue_bayes(result, sortie)              # même KPI, même graphique, projection bayésienne
    return sortie


__all__ = ["comparer_bayes", "comparable", "vue_bayes", "KPI_COMPARABLES"]
