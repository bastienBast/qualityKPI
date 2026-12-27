"""KPI au niveau de la fabrication : code CGL, composants et matières.

Données (noms canoniques ; avec un mapping, on garde ses noms Oracle) :

- ``returns`` : ``cgl`` (code CGL du pneu retourné, le plus précis) et ``macro_cgl`` (code plus large, même
  référentiel de codes), remplis seulement en partie ; ``site`` = usine de fabrication ; ``prod_date`` = mois de
  fabrication.
- ``cgl_production`` (ex. BI1_F_PROD_CGL) : quantité produite par ``cgl`` × ``site`` × mois (``prod_date``), avec
  le CAI (``reference``). Elle remplace ``production`` comme dénominateur.
- ``cgl_components`` (ex. BI1_R_CGL_COMPONENT) : pour chaque ``cgl``, ses postes (``post``), le type de composant
  (``component``) et la matière (``material``). Un CGL a plusieurs matières.
- ``production`` (ex. BI1_F_PRODUCTION), facultative : pour comparer les volumes.

Règles communes
    - Code retenu pour un retour (``cgl_key``) : le CGL s'il est rempli, sinon le MACRO (mêmes codes que les CGL).
    - Un retour est **exploitable** quand son code et son usine existent dans ``cgl_production``. Les autres sont
      comptés dans le taux de remplissage mais **exclus** des ppM par CGL et par matière : chaque résultat dit quelle
      part des retours a été utilisée.
    - Un retour est relié à **toutes** les matières de son CGL : la vue matière montre une association, pas une
      cause. Filtrer sur un groupe de dommage (ex. ``RD_DAMAGE_GROUP_C``) réduit ce biais.

KPI
    - :func:`cgl_completion` : taux de remplissage CGL / MACRO et part des retours exploitables ;
    - :func:`cgl_production_check` : production PROD_CGL comparée à F_PRODUCTION ;
    - :func:`cgl_materials` : ppM par matière, comparé aux autres matières du même composant (funnel).

:func:`cgl_tables` prépare des tables ``returns`` / ``production`` au niveau CGL pour réutiliser les KPI existants
(IQLP, TEV, funnel, loi L…) ; :func:`material_tables` fait de même au niveau matière. Le bilan complet est
:func:`qualikpi.report_cgl.analyse_cgl`.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .._utils import as_list, qty
from ..registry import AS_OF, kpi
from ..result import KPIResult
from ._stats import fr, month_index

CATEGORY = "Fabrication (CGL)"
SOURCES = ("CGL", "MACRO", "aucun")
VIDES = {"", "#", "*", "?", "NAN", "NONE", "<NA>"}
PLANT = {"type": "string", "default": "site",
         "description": "Colonne des retours qui porte l'usine de fabrication (rapprochée de l'usine de "
                        "cgl_production)."}


# =========================================================================== préparation
def _code(s: pd.Series) -> pd.Series:
    """Code texte propre : espaces retirés, majuscules ; vide, '#', '*', '?' -> manquant."""
    t = s.astype("string").str.strip().str.upper()
    return t.mask(t.isin(VIDES))


def _month(d: pd.Series) -> pd.Series:
    return pd.to_datetime(d, errors="coerce").dt.to_period("M")


def cgl_returns(returns: pd.DataFrame, cgl_production: pd.DataFrame | None = None,
                plant: str = "site") -> tuple[pd.DataFrame, list[str]]:
    """Retours avec ``cgl_key`` (CGL, sinon MACRO), ``cgl_source`` (CGL / MACRO / aucun), ``cgl_found`` (code et
    usine présents dans ``cgl_production``) et ``cgl_found_month`` (aussi le mois de fabrication).

    Sans ``cgl_production``, ``cgl_found`` vaut ``cgl_key`` renseigné. Si l'usine manque d'un côté, le
    rapprochement se fait sur le code seul (signalé dans les avertissements).
    """
    if "cgl" not in returns.columns and "macro_cgl" not in returns.columns:
        raise KeyError("Colonnes 'cgl' / 'macro_cgl' absentes des retours (ex. CGL_C, MACRO_CGL_C).")
    warnings: list[str] = []
    r = returns.copy()
    none = pd.Series(pd.NA, index=r.index, dtype="string")
    cgl = _code(r["cgl"]) if "cgl" in r.columns else none
    macro = _code(r["macro_cgl"]) if "macro_cgl" in r.columns else none
    r["cgl_key"] = cgl.fillna(macro)
    r["cgl_source"] = np.select([cgl.notna().to_numpy(), macro.notna().to_numpy()], ["CGL", "MACRO"], "aucun")
    if cgl_production is None:
        r["cgl_found"] = r["cgl_key"].notna()
        r["cgl_found_month"] = r["cgl_found"]
        return r, warnings

    p = prepare_cgl_production(cgl_production)
    use_site = plant in r.columns and "site" in p.columns
    if not use_site:
        warnings.append(f"Usine absente ({plant} dans les retours ou site dans cgl_production) : rapprochement "
                        f"sur le code CGL seul.")
    keys = ["cgl"] + (["site"] if use_site else [])
    left = pd.DataFrame({"cgl": r["cgl_key"]}, index=r.index)
    if use_site:
        left["site"] = _code(r[plant])
    known = p.loc[p["quantity"] > 0, keys].drop_duplicates()
    found = left.merge(known.assign(_ok=True), on=keys, how="left")["_ok"].fillna(False).to_numpy(bool)
    r["cgl_found"] = found & r["cgl_key"].notna().to_numpy()
    if "prod_date" in r.columns:
        left["_m"] = _month(r["prod_date"])
        known_m = p.loc[p["quantity"] > 0, keys + ["_m"]].drop_duplicates()
        found_m = left.merge(known_m.assign(_ok=True), on=keys + ["_m"], how="left")["_ok"].fillna(False)
        r["cgl_found_month"] = found_m.to_numpy(bool) & r["cgl_found"].to_numpy()
    else:
        r["cgl_found_month"] = r["cgl_found"]
    return r, warnings


def prepare_cgl_production(cgl_production: pd.DataFrame) -> pd.DataFrame:
    """Production CGL propre : codes normalisés, ``quantity`` numérique, ``_m`` (mois de fabrication)."""
    p = cgl_production.copy()
    p["cgl"] = _code(p["cgl"])
    for c in ("site", "reference"):
        if c in p.columns:
            p[c] = p[c].astype("string").str.strip()
    if "site" in p.columns:
        p["site"] = _code(p["site"])
    p["quantity"] = qty(p)
    p["prod_date"] = pd.to_datetime(p["prod_date"], errors="coerce")
    p["_m"] = p["prod_date"].dt.to_period("M")
    return p.dropna(subset=["cgl", "prod_date"])


def prepare_components(cgl_components: pd.DataFrame) -> pd.DataFrame:
    """Nomenclature propre, une ligne par CGL × composant × matière (plusieurs postes de même matière = une
    ligne ; ``n_posts`` les compte)."""
    c = cgl_components.copy()
    for col in ("cgl", "component", "material"):
        c[col] = _code(c[col])
    c = c.dropna(subset=["cgl", "component", "material"])
    agg = {"n_posts": ("post", "nunique")} if "post" in c.columns else {"n_posts": ("cgl", "size")}
    return c.groupby(["cgl", "component", "material"], as_index=False).agg(**agg)


def cgl_tables(returns: pd.DataFrame, cgl_production: pd.DataFrame, plant: str = "site",
               usable_only: bool = True) -> dict[str, pd.DataFrame]:
    """Tables ``returns`` / ``production`` au niveau CGL, pour réutiliser les KPI existants avec PROD_CGL comme
    dénominateur ::

        t = cgl_tables(q.tables["returns"], q.tables["cgl_production"])
        QualityKPI(**t).tev(exposure="production", drift=True)
        QualityKPI(**t).funnel(by="cgl", exposure="production")

    ``returns["cgl"]`` devient le code retenu (CGL, sinon MACRO) ; seuls les retours exploitables sont gardés
    (``usable_only``).
    """
    r, _ = cgl_returns(returns, cgl_production, plant)
    if usable_only:
        r = r[r["cgl_found"]]
    r = r.assign(cgl=r["cgl_key"])
    p = prepare_cgl_production(cgl_production).drop(columns="_m")
    return {"returns": r, "production": p}


def material_tables(returns: pd.DataFrame, cgl_production: pd.DataFrame, cgl_components: pd.DataFrame,
                    component=None, plant: str = "site") -> dict[str, pd.DataFrame]:
    """Tables ``returns`` / ``production`` au niveau matière : chaque ligne est répétée pour chaque matière de son
    CGL (colonnes ``component``, ``material``). ``component`` : un ou plusieurs types de composant à garder.

    À utiliser composant par composant (``funnel(by="material")`` sur un seul composant) : un même retour compte
    pour chaque matière de son CGL.
    """
    t = cgl_tables(returns, cgl_production, plant)
    comp = prepare_components(cgl_components)
    if component is not None:
        comp = comp[comp["component"].isin([str(c).strip().upper() for c in as_list(component)])]
    cols = ["cgl", "component", "material"]
    return {"returns": t["returns"].merge(comp[cols], on="cgl", how="inner"),
            "production": t["production"].merge(comp[cols], on="cgl", how="inner")}


def _pct(a, b) -> float:
    return float(a) / float(b) * 100 if b else float("nan")


# =========================================================================== 1. remplissage
@kpi(
    "cgl_completion",
    label="Remplissage des codes CGL / MACRO",
    description="Part des retours qui ont un code CGL, seulement un code MACRO, ou aucun ; et part des retours "
                "retrouvés dans la production par CGL (code + usine). Seuls ces retours exploitables entrent dans "
                "les ppM par CGL et par matière.",
    requires=("returns", "cgl_production"), category=CATEGORY,
    params={
        "by": {"type": ["string", "null"], "default": None,
               "description": "Colonne de regroupement (ex. 'site'). Défaut : par période de retour."},
        "freq": {"type": "string", "default": "Q", "description": "Période de retour quand by est vide (M, Q, Y)."},
        "plant": PLANT,
    },
)
def cgl_completion(returns: pd.DataFrame, cgl_production: pd.DataFrame | None = None, by=None, freq: str = "Q",
                   plant: str = "site") -> KPIResult:
    """Taux de remplissage des codes CGL et MACRO.

    Sortie (``table``, une ligne par période de retour, ou par ``by``)
        ``returns`` (quantité retournée), ``with_cgl`` / ``macro_only`` / ``no_code`` (retours avec un CGL,
        seulement un MACRO, aucun code), ``found`` (code + usine retrouvés dans ``cgl_production``), ``found_month`` (aussi le mois de
        fabrication), et les mêmes en % (``pct_with_cgl``…). ``value`` = % de retours exploitables (``pct_found``).
    """
    r, warnings = cgl_returns(returns, cgl_production, plant)
    r = r.assign(_q=qty(r))
    if by:
        if by not in r.columns:
            raise KeyError(f"cgl_completion : colonne '{by}' absente des retours.")
        r["_g"] = r[by].astype("string").fillna("(vide)")
        group = by
    else:
        r = r.dropna(subset=["return_date"])
        r["_g"] = r["return_date"].dt.to_period(freq)
        group = "period"

    def agg(g):
        q = g["_q"]
        return pd.Series({"returns": q.sum(), "with_cgl": q[g["cgl_source"] == "CGL"].sum(),
                          "macro_only": q[g["cgl_source"] == "MACRO"].sum(),
                          "no_code": q[g["cgl_source"] == "aucun"].sum(),
                          "found": q[g["cgl_found"]].sum(), "found_month": q[g["cgl_found_month"]].sum()})

    cols = ["returns", "with_cgl", "macro_only", "no_code", "found", "found_month"]
    t = (r.groupby("_g", sort=True)[["_q", "cgl_source", "cgl_found", "cgl_found_month"]].apply(agg)
         if len(r) else pd.DataFrame(columns=cols))
    t = t.reset_index().rename(columns={"_g": group})
    if not by:
        t[group] = t[group].astype(str)                     # « 2026Q3 » : JSON et graphes sans Period
    tot = agg(r) if len(r) else pd.Series(0.0, index=cols)
    for c in cols[1:]:
        t[f"pct_{c}"] = np.where(t["returns"] > 0, t[c] / t["returns"].where(t["returns"] > 0) * 100, np.nan)
    if by:
        t = t.sort_values("returns", ascending=False).reset_index(drop=True)
    pct = {c: _pct(tot[c], tot["returns"]) for c in cols[1:]}
    if cgl_production is None:
        found_txt = ("Sans la production par CGL, un retour est compté exploitable dès qu'il a un code.")
        warnings.append("cgl_production absente : rapprochement avec la production non vérifié.")
    else:
        found_txt = (f"{fr(pct['found'], 0)} % sont retrouvés dans la production par CGL (code + usine) : les ppM "
                     f"par CGL et par matière portent sur ces {fr(pct['found'], 0)} % des retours.")
    head = (f"Sur {fr(tot['returns'], 0)} retours : {fr(pct['with_cgl'], 0)} % ont un CGL, "
            f"{fr(pct['macro_only'], 0)} % seulement un MACRO, {fr(pct['no_code'], 0)} % aucun code. {found_txt}")
    meta = {"totals": {c: float(tot[c]) for c in cols}, "pct": pct, "headline": head}
    return KPIResult(
        "cgl_completion", t, pct["found"], "% exploitables", "Remplissage des codes CGL / MACRO", "",
        dict(by=by, freq=freq, plant=plant), meta=meta,
        plot_defaults={"kind": "cgl_completion", "x": group, "found": cgl_production is not None},
        warnings=warnings)


# =========================================================================== 2. PROD_CGL contre F_PRODUCTION
@kpi(
    "cgl_production_check",
    label="Production par CGL comparée à la production classique",
    description="Compare la production par CGL (PROD_CGL) à la production classique (F_PRODUCTION), sommées par "
                "CAI × usine × mois : écart mois par mois, ou par CAI × usine. Montre si les deux dénominateurs sont "
                "proches ou s'il y a de vrais écarts (CAI absent d'une table, volumes différents).",
    requires=("cgl_production", "production"), category=CATEGORY,
    params={
        "by": {"type": ["string", "array", "null"], "items": {"type": "string"}, "default": None,
               "description": "Null : écart mois par mois. Sinon colonnes de regroupement, ex. ['reference', "
                              "'site'] (écart total sur la fenêtre par CAI × usine)."},
        "months": {"type": "integer", "default": 36, "description": "Fenêtre, en mois."},
        "tolerance_pct": {"type": "number", "default": 10,
                          "description": "Écart (en %) au-delà duquel un groupe est signalé."},
        "as_of": AS_OF,
    },
)
def cgl_production_check(cgl_production: pd.DataFrame, production: pd.DataFrame, by=None, months: int = 36,
                         tolerance_pct: float = 10, as_of=None) -> KPIResult:
    """PROD_CGL contre F_PRODUCTION.

    Sortie
        - ``by`` vide : une ligne par mois (``month``, ``prod_cgl``, ``production``, ``gap``, ``gap_pct``) ;
        - ``by`` donné : une ligne par groupe, triée par écart absolu décroissant, avec ``status`` (« absent de
          PROD_CGL », « absent de F_PRODUCTION », « écart > x % », « proche »).
        ``value`` = écart global en % ((PROD_CGL − F_PRODUCTION) / F_PRODUCTION). ``meta`` : ``coverage_pct`` (part du
        volume F_PRODUCTION dont le CAI × usine existe dans PROD_CGL), ``top_gaps``, ``headline``.
    """
    keys = [c for c in ("reference", "site") if c in cgl_production.columns and c in production.columns]
    cp = prepare_cgl_production(cgl_production)
    fp = production.copy()
    fp["quantity"] = qty(fp)
    fp["_m"] = _month(fp["prod_date"])
    for c in keys:
        cp[c] = cp[c].astype("string").str.strip().str.upper()
        fp[c] = fp[c].astype("string").str.strip().str.upper()
    fp = fp.dropna(subset=["_m"])
    end = (pd.Period(pd.Timestamp(as_of), "M") if as_of is not None
           else min(cp["_m"].max(), fp["_m"].max()) if len(cp) and len(fp) else None)
    if end is None or pd.isna(end):
        raise ValueError("cgl_production_check : pas de mois commun aux deux tables.")
    start = end - (months - 1)
    cp = cp[(cp["_m"] >= start) & (cp["_m"] <= end)]
    fp = fp[(fp["_m"] >= start) & (fp["_m"] <= end)]
    g_keys = keys + ["_m"]
    a = cp.groupby(g_keys, dropna=False)["quantity"].sum().rename("prod_cgl")
    b = fp.groupby(g_keys, dropna=False)["quantity"].sum().rename("production")
    full = pd.concat([a, b], axis=1).fillna(0.0).reset_index()
    tot_a, tot_b = full["prod_cgl"].sum(), full["production"].sum()
    gap_pct = _pct(tot_a - tot_b, tot_b)

    # couverture : volume de chaque table dont le groupe CAI × usine existe dans l'autre
    if keys:
        grp = full.groupby(keys)[["prod_cgl", "production"]].sum()
        coverage = _pct(grp.loc[grp["prod_cgl"] > 0, "production"].sum(), tot_b)
        cgl_only = _pct(grp.loc[grp["production"] <= 0, "prod_cgl"].sum(), tot_a)
    else:
        grp, coverage, cgl_only = None, float("nan"), float("nan")

    def status(row):
        if row["prod_cgl"] <= 0:
            return "absent de PROD_CGL"
        if row["production"] <= 0:
            return "absent de F_PRODUCTION"
        return f"écart > {fr(tolerance_pct, 0)} %" if abs(row["gap_pct"]) > tolerance_pct else "proche"

    by = [c for c in as_list(by)]
    if by:
        missing = [c for c in by if c not in full.columns]
        if missing:
            raise KeyError(f"cgl_production_check : colonnes {missing} absentes (possibles : {keys}).")
        t = full.groupby(by, dropna=False)[["prod_cgl", "production"]].sum().reset_index()
        t["gap"] = t["prod_cgl"] - t["production"]
        t["gap_pct"] = np.where(t["production"] > 0, t["gap"] / t["production"].where(t["production"] > 0) * 100,
                                np.nan)
        t["status"] = t.apply(status, axis=1)
        t = t.reindex(t["gap"].abs().sort_values(ascending=False).index).reset_index(drop=True)
        plot = {"kind": "prod_gaps", "by": by, "tolerance_pct": tolerance_pct}
    else:
        t = full.groupby("_m")[["prod_cgl", "production"]].sum().reset_index()
        t["month"] = t["_m"].dt.to_timestamp()
        t = t.drop(columns="_m")[["month", "prod_cgl", "production"]]
        t["gap"] = t["prod_cgl"] - t["production"]
        t["gap_pct"] = np.where(t["production"] > 0, t["gap"] / t["production"].where(t["production"] > 0) * 100,
                                np.nan)
        plot = {"kind": "prod_compare", "tolerance_pct": tolerance_pct}

    top = []
    if grp is not None and len(grp):
        g2 = grp.assign(gap=grp["prod_cgl"] - grp["production"])
        g2 = g2.reindex(g2["gap"].abs().sort_values(ascending=False).index).head(5)
        top = [{**dict(zip(keys, idx if isinstance(idx, tuple) else (idx,))), "prod_cgl": float(r.prod_cgl),
                "production": float(r.production), "gap_pct": _pct(r.gap, r.production)}
               for idx, r in g2.iterrows()]
    sign = "+" if gap_pct >= 0 else ""
    head = (f"Sur {months} mois à fin {end}, PROD_CGL = {fr(tot_a, 0)} pneus contre {fr(tot_b, 0)} pour F_PRODUCTION "
            f"({sign}{fr(gap_pct)} %).")
    if keys:
        head += (f" {fr(coverage, 0)} % du volume F_PRODUCTION a son {' × '.join(keys)} dans PROD_CGL ; "
                 f"{fr(cgl_only, 0)} % du volume PROD_CGL n'existe pas dans F_PRODUCTION.")
    meta = {"gap_pct": gap_pct, "prod_cgl": float(tot_a), "production": float(tot_b), "coverage_pct": coverage,
            "cgl_only_pct": cgl_only, "top_gaps": top, "keys": keys, "window": f"{start} → {end}", "headline": head}
    warnings = [] if keys else ["Ni CAI ni usine communs aux deux tables : comparaison des totaux seulement."]
    return KPIResult("cgl_production_check", t, gap_pct, "%", "PROD_CGL comparée à F_PRODUCTION", "",
                     dict(by=by or None, months=months, tolerance_pct=tolerance_pct), meta=meta,
                     plot_defaults=plot, warnings=warnings)


# =========================================================================== 3. matières par composant
@kpi(
    "cgl_materials",
    label="ppM par matière, comparé aux autres matières du composant",
    description="Pour chaque type de composant, compare les matières utilisées : retours des CGL qui utilisent la "
                "matière ÷ leur production (PROD_CGL) sur 12 mois, contre le ppM de toutes les matières du même "
                "composant (funnel, test exact de Poisson). Association, pas cause : un retour compte pour toutes "
                "les matières de son CGL.",
    requires=("returns", "cgl_production", "cgl_components"), category=CATEGORY,
    params={
        "component": {"type": ["string", "array", "null"], "items": {"type": "string"}, "default": None,
                      "description": "Type(s) de composant à garder. Défaut : tous."},
        "ref_quarter": {"type": ["string", "null"], "description": "Trimestre de référence, ex. '2025Q4'."},
        "months": {"type": "integer", "default": 12, "description": "Fenêtre, en mois."},
        "min_volume": {"type": "number", "default": 0, "description": "Production minimale d'une matière."},
        "plant": PLANT, "as_of": AS_OF,
    },
)
def cgl_materials(returns: pd.DataFrame, cgl_production: pd.DataFrame, cgl_components: pd.DataFrame,
                  component=None, ref_quarter=None, months: int = 12, min_volume: float = 0, plant: str = "site",
                  as_of=None) -> KPIResult:
    """Funnel des matières, composant par composant.

    Sortie (``table``, une ligne par composant × matière)
        ``component``, ``material``, ``n_cgl`` (CGL produits sur la fenêtre qui l'utilisent), ``volume`` (leur
        production), ``share_volume`` (% de la production du composant), ``returns``, ``ppm``, ``component_ppm``
        (ppM de toutes les matières du composant), ``ratio``, ``expected``, ``sigma``, ``p_value``, limites
        ``lower_95`` … ``upper_998`` (ppM) et ``status`` (comme :func:`funnel`).
        ``value`` = nombre de matières au-dessus de la limite 99,8 %. ``meta`` : ``used_pct`` (part des retours
        utilisée), ``flagged``, ``headline``.
    """
    from .analyses import funnel

    r_all, warnings = cgl_returns(returns, cgl_production, plant)
    used_pct = _pct(qty(r_all[r_all["cgl_found"]]).sum(), qty(r_all).sum())
    mt = material_tables(returns, cgl_production, cgl_components, component, plant)
    rm, pm = mt["returns"], mt["production"]
    if pm.empty:
        raise ValueError("cgl_materials : aucun CGL de la production n'a de nomenclature (cgl_components).")
    from .rates import _resolve_ref

    refp = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    parts = []
    for comp, pc in pm.groupby("component", sort=True):
        rc = rm[rm["component"] == comp]
        res = funnel(returns=rc, production=pc, by="material", ref_quarter=str(refp), months=months,
                     exposure="production", min_volume=min_volume)
        if res.table.empty:
            continue
        parts.append(res.table.assign(component=comp, component_ppm=res.meta["mean_ppm"]))
    if not parts:
        raise ValueError("cgl_materials : aucune matière avec de la production sur la fenêtre.")
    t = pd.concat(parts, ignore_index=True)
    # nombre de CGL produits sur la fenêtre par matière, part de la production du composant
    end = refp.year * 12 + refp.quarter * 3
    m = month_index(pm["prod_date"])
    win = pm[(m > end - months) & (m <= end) & (pm["quantity"] > 0)]
    ncgl = win.groupby(["component", "material"])["cgl"].nunique().rename("n_cgl")
    t = t.join(ncgl, on=["component", "material"])
    t["n_cgl"] = t["n_cgl"].fillna(0).astype(int)
    t["share_volume"] = t["volume"] / t.groupby("component")["volume"].transform("sum") * 100
    t["ratio"] = np.where(t["component_ppm"] > 0, t["ppm"] / t["component_ppm"].where(t["component_ppm"] > 0),
                          np.nan)
    cols = ["component", "material", "n_cgl", "volume", "share_volume", "returns", "ppm", "component_ppm", "ratio",
            "expected", "sigma", "p_value", "lower_95", "upper_95", "lower_998", "upper_998", "status"]
    order = t.groupby("component")["returns"].transform("sum")
    t = (t.assign(_o=order).sort_values(["_o", "component", "sigma"], ascending=[False, True, False])
         .drop(columns="_o")[cols].reset_index(drop=True))
    flagged = t[t["status"] == "au-dessus 99,8 %"]
    if len(flagged):
        top = ", ".join(f"{m_} dans {c} (×{fr(x)}, {fr(s)}σ)" for c, m_, x, s in
                        flagged[["component", "material", "ratio", "sigma"]].head(3).values)
        head = (f"{len(flagged)} matière(s) au-dessus de la limite 99,8 % de leur composant : {top}"
                f"{'…' if len(flagged) > 3 else ''}.")
    else:
        head = (f"Aucune matière au-dessus de la limite 99,8 % de son composant ({t['component'].nunique()} "
                f"composants, {len(t)} matières).")
    head += (f" Calcul sur {fr(used_pct, 0)} % des retours (code CGL ou MACRO retrouvé dans la production) ; "
             f"une matière est associée aux retours, pas forcément leur cause.")
    meta = {"used_pct": used_pct, "flagged": flagged[["component", "material"]].to_dict("records"),
            "n_components": int(t["component"].nunique()), "headline": head}
    return KPIResult("cgl_materials", t, float(len(flagged)), "matières",
                     f"ppM par matière et composant — {months} mois à fin {refp}", "",
                     dict(component=component, ref_quarter=str(refp), months=months, plant=plant), meta=meta,
                     plot_defaults={"kind": "material_map", "component": "component", "material": "material"}, warnings=warnings)
