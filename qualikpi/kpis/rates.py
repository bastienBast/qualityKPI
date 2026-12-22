"""KPI de taux de retour « ATB » : IQLE / IQLP, TEV, exposition constante et loi L.

Ces quatre indicateurs reprennent les règles de calcul de la webapp ATB (QTB Smart Alert),
adaptées au schéma canonique de qualikpi :

- l'âge d'un retour est compté en **trimestres** entre le trimestre de ``prod_date`` et celui
  de ``return_date`` ;
- le dénominateur est la table ``sales`` (colonne ``period``) ou ``production``
  (colonne ``prod_date``), au choix via ``exposure`` ;
- le trimestre de référence ``ref_quarter`` accepte ``"2025Q4"``, ``"2025-Q4"``, ``(2025, 4)``
  ou un ``pd.Period`` ; par défaut, le dernier trimestre complet à la date ``as_of``.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .._utils import lire_amelioration, as_list, as_of_date, qty
from ..registry import AS_OF, BY, kpi
from ..result import KPIResult

TOTAL_LABEL = "TOTAL"
DEFAULT_EXPOSURES = (1, 3, 5, 7, 12)

REF_QUARTER = {
    "type": ["string", "null"],
    "description": "Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet à as_of.",
}
EXPOSURE = {
    "type": "string", "enum": ["sales", "production"], "default": "sales",
    "description": "Dénominateur : ventes (IQLE) ou production (IQLP).",
}


# --------------------------------------------------------------------------- outils communs
def parse_quarter(ref: Any) -> pd.Period:
    """Convertit ``"2025Q4"``, ``"2025-Q4"``, ``(2025, 4)`` ou un Period en ``pd.Period`` trimestriel."""
    if isinstance(ref, pd.Period):
        return ref.asfreq("Q-DEC")
    if isinstance(ref, (tuple, list)) and len(ref) == 2:
        return pd.Period(year=int(ref[0]), quarter=int(ref[1]), freq="Q-DEC")
    if isinstance(ref, str):
        t = ref.strip().upper().replace(" ", "").replace("-", "")
        if "Q" in t:
            y, q = t.split("Q")
            return pd.Period(year=int(y), quarter=int(q), freq="Q-DEC")
    raise ValueError(f"Trimestre de référence invalide : {ref!r} (attendu '2025Q4' ou (2025, 4)).")


def default_ref_quarter(as_of: pd.Timestamp) -> pd.Period:
    """Dernier trimestre complet à ``as_of`` (le trimestre en cours s'il se termine ce jour-là)."""
    p = pd.Period(as_of, freq="Q-DEC")
    return p if pd.Timestamp(as_of).normalize() >= p.end_time.normalize() else p - 1


def _resolve_ref(ref_quarter, *dates: pd.Series, as_of=None) -> pd.Period:
    if ref_quarter is not None:
        return parse_quarter(ref_quarter)
    return default_ref_quarter(as_of_date(*dates, as_of=as_of))


def _quarter_age(prod_date: pd.Series, return_date: pd.Series) -> pd.Series:
    """Âge en trimestres entre le trimestre de fabrication et le trimestre de retour."""
    p = prod_date.dt.year * 4 + (prod_date.dt.quarter - 1)
    r = return_date.dt.year * 4 + (return_date.dt.quarter - 1)
    return (r - p).astype("Int64")


def _qindex(d: pd.Series) -> pd.Series:
    return d.dt.year * 4 + (d.dt.quarter - 1)


def _exposure_frame(exposure: str, sales: pd.DataFrame | None, production: pd.DataFrame | None,
                    kpi_name: str) -> tuple[pd.DataFrame, str]:
    """Table d'exposition normalisée : colonnes ``_date`` et ``_qty`` (+ les autres colonnes)."""
    if exposure not in ("sales", "production"):
        raise ValueError(f"{kpi_name} : exposure doit valoir 'sales' ou 'production'.")
    df = sales if exposure == "sales" else production
    if df is None:
        raise ValueError(f"{kpi_name} : la table '{exposure}' est nécessaire avec exposure='{exposure}'.")
    date_col = "period" if exposure == "sales" else "prod_date"
    if date_col not in df.columns:
        raise KeyError(f"{kpi_name} : colonne '{date_col}' requise dans {exposure}.")
    out = df.copy()
    out["_date"] = pd.to_datetime(out[date_col], errors="coerce")
    out["_qty"] = qty(out)
    return out.dropna(subset=["_date"]), date_col


def _period_label(end: pd.Period) -> str:
    start = end - 3
    return f"{start.year}-Q{start.quarter} → {end.year}-Q{end.quarter}"


# --------------------------------------------------------------------------- IQLE / IQLP
def _window_sums(df: pd.DataFrame, date_col: str, value: pd.Series, ref_month: int, n: int,
                 by: list[str]) -> pd.DataFrame:
    """Sommes sur des fenêtres de 12 mois glissants. Fenêtre k = mois ]ref-12(k+1), ref-12k]."""
    m = df[date_col].dt.year * 12 + df[date_col].dt.month
    k = (ref_month - m) // 12
    mask = (m <= ref_month) & (k < n) & value.notna()
    tmp = df.loc[mask, by].copy() if by else pd.DataFrame(index=df.index[mask])
    tmp["_k"] = k[mask].astype(int)
    tmp["_v"] = value[mask].astype(float)
    if by:
        sums = tmp.groupby(by + ["_k"], dropna=True)["_v"].sum().unstack("_k")
    else:
        sums = tmp.groupby("_k")["_v"].sum().to_frame().T
        sums.index = pd.Index([TOTAL_LABEL])
    return sums.reindex(columns=range(n)).fillna(0.0)


def _rates(sales: np.ndarray, returns: np.ndarray, multiplier: float) -> tuple[np.ndarray, np.ndarray]:
    n = returns.shape[1]
    avg = np.column_stack([(sales[:, k] + sales[:, k + 1] + sales[:, k + 2]) / 3.0 for k in range(n)])
    with np.errstate(divide="ignore", invalid="ignore"):
        rate = np.where(avg != 0, returns * multiplier / avg, np.nan)
    return avg, rate


def iqle_frame(returns: pd.DataFrame, exposure_df: pd.DataFrame, ref: pd.Period, by: list[str],
               n_windows: int = 4, how: str = "outer", multiplier: float = 1e6,
               include_total: bool = True) -> tuple[pd.DataFrame, list[str]]:
    """Calcul IQLE (format long). ``exposure_df`` doit porter ``_date`` et ``_qty``.

    Retourne le tableau et la liste des avertissements.
    """
    warnings: list[str] = []
    if how not in ("inner", "outer"):
        raise ValueError("how doit valoir 'inner' ou 'outer'.")
    ref_month = ref.year * 12 + ref.quarter * 3
    n_sales = n_windows + 2
    r = returns.dropna(subset=["return_date"])
    r_val = qty(r)

    exp_by = [c for c in by if c in exposure_df.columns]
    exp_grouped = bool(by) and len(exp_by) == len(by)
    if by and not exp_grouped:
        warnings.append(f"Colonnes {by} absentes du dénominateur : l'exposition totale est utilisée "
                        f"pour chaque groupe.")

    r_sums = _window_sums(r, "return_date", r_val, ref_month, n_windows, by)
    e_sums = _window_sums(exposure_df, "_date", exposure_df["_qty"], ref_month, n_sales,
                          by if exp_grouped else [])

    if by:
        r_keys = r_sums.index
        if exp_grouped:
            e_keys = e_sums.index
            keys = r_keys.intersection(e_keys) if how == "inner" else r_keys.union(e_keys)
            e_rows = e_sums.reindex(keys).fillna(0.0).to_numpy()
        else:
            keys = r_keys
            e_rows = np.repeat(e_sums.to_numpy(), len(keys), axis=0)
        keys = keys.sort_values()
        r_rows = r_sums.reindex(keys).fillna(0.0).to_numpy()
        labels = keys
    else:
        keys = None
        r_rows, e_rows, labels = r_sums.to_numpy(), e_sums.to_numpy(), pd.Index([TOTAL_LABEL])

    blocks = []
    if by and include_total and len(labels):
        # TOTAL calculé sur le périmètre affiché uniquement
        r_in = r.set_index(by).index.isin(keys)
        r_tot = _window_sums(r[r_in], "return_date", r_val[r_in], ref_month, n_windows, []).to_numpy()
        if exp_grouped:
            e_in = exposure_df.set_index(by).index.isin(keys)
            e_tot = _window_sums(exposure_df[e_in], "_date", exposure_df.loc[e_in, "_qty"], ref_month,
                                 n_sales, []).to_numpy()
        else:
            e_tot = e_sums.to_numpy()
        blocks.append(([tuple([TOTAL_LABEL] * len(by))], e_tot, r_tot))
    if len(labels):
        lab = [k if isinstance(k, tuple) else (k,) for k in labels] if by else [()]
        blocks.append((lab, e_rows, r_rows))

    rows = []
    for lab, e, rr in blocks:
        avg, rate = _rates(e, rr, multiplier)
        for i, key in enumerate(lab):
            for k in range(n_windows):
                end = ref - 4 * k
                row = dict(zip(by, key))
                row.update(window=k, period_end=str(end), label=_period_label(end),
                           sales=float(e[i, k]), sales_avg3=float(avg[i, k]),
                           returns=float(rr[i, k]), ppm=float(rate[i, k]))
                rows.append(row)
    cols = by + ["window", "period_end", "label", "sales", "sales_avg3", "returns", "ppm"]
    t = pd.DataFrame(rows, columns=cols)
    if by and len(t):
        body = (t["window"] == 0) & (t[by[0]] != TOTAL_LABEL)
        t["rank"] = pd.Series(pd.NA, index=t.index, dtype="Int64")
        t.loc[body, "rank"] = t.loc[body, "ppm"].rank(ascending=False, method="min").astype("Int64")
    return t, warnings


@kpi(
    "iqle",
    label="IQLE / IQLP (ppM glissant 12 mois)",
    description="Retours des 12 derniers mois × 1e6 / moyenne des ventes (IQLE) ou de la production (IQLP) "
                "des 3 dernières fenêtres de 12 mois, pour les 4 dernières années glissantes à fin de "
                "trimestre de référence. Une ligne TOTAL est ajoutée et les groupes sont classés.",
    requires=("returns",),
    optional=("sales", "production"),
    category="Taux de retour",
    params={
        "by": BY,
        "ref_quarter": REF_QUARTER,
        "exposure": EXPOSURE,
        "n_windows": {"type": "integer", "default": 4, "description": "Nombre d'années glissantes affichées."},
        "how": {"type": "string", "enum": ["outer", "inner"], "default": "outer",
                "description": "inner = groupes présents dans les retours ET le dénominateur."},
        "multiplier": {"type": "number", "default": 1_000_000, "description": "1e6 = ppM."},
        "include_total": {"type": "boolean", "default": True},
        "projection": {"type": ["boolean", "string"], "enum": [False, True, "maturity", "next_year"],
                       "default": False,
                       "description": "Valeur projetée : 'maturity' (ou True) = IQLE une fois tous les retours "
                                      "des ventes du dénominateur arrivés ; 'next_year' = prévision de l'année "
                                      "glissante suivante."},
        "maturity_quarters": {"type": ["integer", "string", "null"], "default": None,
                              "description": "Âge de maturité des retours, en trimestres, ou 'auto' (défaut)."},
        "maturity_share": {"type": "number", "default": 0.9,
                           "description": "Avec maturity_quarters='auto' : part des retours arrivés qui définit la "
                                          "maturité (0.9 = 90 %, 0.99 = presque tous)."},
        "future_volume": {"type": ["number", "string", "object", "null"], "default": None,
                          "description": "Scénario : volume à venir. Vide = celui des 12 derniers mois ; un nombre "
                                         "= volume annuel ; '+5%' = évolution par an ; {'2027': 1200000, "
                                         "'2028Q1': 300000} = par année ou trimestre."},
        "improvement_pct": {"type": ["number", "null"], "default": None,
                            "description": "Scénario : % de retours en moins (20 = −20 %) sur ce qui sera fabriqué "
                                           "ou vendu à partir de improvement_from (jamais sur l'existant)."},
        "improvement_from": {"type": ["string", "null"], "default": None,
                             "description": "Trimestre de début de l'amélioration (ex. '2027Q1'). Défaut : le "
                                            "trimestre qui suit la référence."},
        "forecast_years": {"type": "integer", "default": 1,
                           "description": "Avec projection='next_year' : nombre d'années glissantes prévues (1 à 3)."},
        "as_of": AS_OF,
    },
)
def iqle(returns: pd.DataFrame, sales: pd.DataFrame | None = None, production: pd.DataFrame | None = None,
         by=None, ref_quarter=None, exposure: str = "sales", n_windows: int = 4, how: str = "outer",
         multiplier: float = 1e6, include_total: bool = True, projection=False, maturity_quarters=None,
         maturity_share: float = 0.9, future_volume=None, improvement_pct=None, improvement_from=None,
         forecast_years: int = 1, as_of=None) -> KPIResult:
    """IQLE (ventes) ou IQLP (production).

    Pour la fenêtre k (0 = la plus récente), qui couvre les 12 mois finissant au trimestre
    ``ref_quarter - 4k`` : ``ppm_k = retours_k × 1e6 / moyenne(ventes_k, ventes_k+1, ventes_k+2)``.
    Une moyenne nulle donne un ppM vide. Si les colonnes ``by`` n'existent pas dans le dénominateur,
    l'exposition totale est utilisée pour chaque groupe (règle ATB).

    ``projection`` (voir :func:`qualikpi.maturite.projections_iqle`) :

    - ``"maturity"`` ou ``True`` : colonnes ``ppm_proj``, ``ppm_proj_low``, ``ppm_proj_high`` (intervalle 90 %) et
      ``share_projected`` sur chaque année glissante : IQLE une fois arrivés tous les retours (jusqu'à
      ``maturity_quarters``) des ventes du dénominateur ;
    - ``"next_year"`` : lignes ``window = -1, -2…`` (``forecast = True``) par groupe : prévision des
      ``forecast_years`` années glissantes suivantes, avec leur intervalle.

    Scénario (prévision seulement) : ``future_volume`` (volume à venir) et ``improvement_pct`` (% de retours en
    moins sur ce qui sera vendu ou fabriqué à partir de ``improvement_from``, jamais sur l'existant). Donner un
    scénario sans ``projection`` active la prévision.

    Les facteurs de développement sont mesurés sur tout le périmètre et appliqués à chaque groupe.
    """
    by = as_list(by)
    exp_df, _ = _exposure_frame(exposure, sales, production, "iqle")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    t, warnings = iqle_frame(returns, exp_df, ref, by, n_windows, how, multiplier, include_total)

    total = t[(t["window"] == 0) & ((t[by[0]] == TOTAL_LABEL) if by else True)]
    value = float(total["ppm"].iloc[0]) if len(total) and pd.notna(total["ppm"].iloc[0]) else None
    plot = ({"kind": "bar", "x": "label", "y": "ppm", "color": by[0], "barmode": "group"} if by
            else {"kind": "bar", "x": "label", "y": "ppm"})
    name = "IQLE" if exposure == "sales" else "IQLP"
    params = dict(by=by, ref_quarter=str(ref), exposure=exposure, n_windows=n_windows, how=how)
    meta = {"ref_quarter": str(ref), "indicator": name}
    scenario = future_volume is not None or bool(improvement_pct)
    if scenario and not projection:
        projection = "next_year"
    if projection:
        mode = "maturity" if projection is True else str(projection)
        if mode not in ("maturity", "next_year"):
            raise ValueError("iqle : projection vaut 'maturity' (ou True) ou 'next_year'.")
        if scenario and mode == "maturity":
            warnings.append("future_volume / improvement_pct ne s'appliquent qu'à la prévision "
                            "(projection='next_year') : la valeur à maturité ne porte que sur l'existant.")
        if not 1 <= int(forecast_years) <= 5:
            raise ValueError("iqle : forecast_years entre 1 et 5.")
        t, info_proj, avert = _iqle_projection(
            t, returns, exp_df, ref, by, n_windows, mode, multiplier, maturity_quarters, name,
            maturity_share=maturity_share, future_volume=future_volume, improvement_pct=improvement_pct,
            improvement_from=improvement_from, forecast_years=int(forecast_years))
        warnings += avert
        params.update(projection=mode, maturity_quarters=maturity_quarters if maturity_quarters is not None
                      else "auto")
        if maturity_share != 0.9:
            params["maturity_share"] = maturity_share
        if mode == "next_year":
            params.update(forecast_years=int(forecast_years))
            if scenario:
                params.update(future_volume=future_volume, improvement_pct=improvement_pct,
                              improvement_from=improvement_from)
        meta.update(projection=info_proj)
        plot = {"kind": "iqle_projection", "by": by[0] if by else None, "mode": mode, "indicator": name,
                "title": f"{name} {ref} — {'à maturité' if mode == 'maturity' else 'prévision'}"}
        meta["headline"] = info_proj.get("headline", "")
    return KPIResult("iqle", t, value, "ppM", f"{name} {ref} (ppM 12 mois glissants)", "",
                     params, meta=meta, plot_defaults=plot, warnings=warnings)


def _iqle_projection(t: pd.DataFrame, returns: pd.DataFrame, exp_df: pd.DataFrame, ref, by: list[str],
                     n_windows: int, mode: str, multiplier: float, maturity_quarters, name: str = "IQLE",
                     maturity_share: float = 0.9, future_volume=None, improvement_pct=None, improvement_from=None,
                     forecast_years: int = 1):
    """Ajoute à la table IQLE la valeur projetée (voir :func:`iqle`) pour le total et chaque groupe."""
    from ..maturite import (_indice, decrire_scenario, facteur_amelioration, projections_iqle, resoudre_maturite,
                            volumes_futurs)

    horizon, info_mat, avert = resoudre_maturite("auto" if maturity_quarters is None else maturity_quarters,
                                                 returns, ref, part=maturity_share)
    ref_idx = _indice(ref)
    e = exp_df.dropna(subset=["_date"])
    q_idx = e["_date"].dt.year * 4 + (e["_date"].dt.month - 1) // 3
    passe_tot = e["_qty"].groupby(q_idx).sum()
    vols_tot = volumes_futurs(future_volume, ref, 4 * forecast_years, passe_tot)
    m, debut, av = facteur_amelioration(improvement_pct, improvement_from, ref)
    avert += av
    mult = (lambda c: m if c >= debut else 1.0)
    dernier_an = float(passe_tot.reindex(range(ref_idx - 3, ref_idx + 1)).fillna(0).sum())
    # les retours sont rattachés au trimestre de fabrication : il doit exister dans le dénominateur
    rr = returns[(returns["return_date"] <= ref.end_time) & (returns["return_date"] > (ref - 12).end_time)]
    qr = pd.to_numeric(rr["quantity"], errors="coerce").fillna(1.0) if "quantity" in rr.columns \
        else pd.Series(1.0, index=rr.index)
    pq = rr["prod_date"].dt.year * 4 + (rr["prod_date"].dt.month - 1) // 3
    connus = set(passe_tot[passe_tot > 0].index)
    total_r = float(qr.sum())
    part_rattachee = float(qr[pq.isin(connus)].sum()) / total_r if total_r > 0 else 1.0
    sans_date = float(qr[rr["prod_date"].isna()].sum()) / total_r if total_r > 0 else 0.0
    if part_rattachee < 0.5:
        quoi = "ventes" if name == "IQLE" else "production"
        debut_expo = pd.Period(year=min(connus) // 4, quarter=min(connus) % 4 + 1, freq="Q") if connus else None
        avert.append(
            f"Projection peu fiable : seuls {part_rattachee:.0%} des retours des 3 dernières années ont un trimestre "
            f"de fabrication présent dans les {quoi} chargées"
            + (f" (qui commencent en {debut_expo})" if debut_expo else "")
            + (f" ; leurs dates de fabrication vont de {rr['prod_date'].min():%Y-%m} à {rr['prod_date'].max():%Y-%m}"
               if rr["prod_date"].notna().any() else "")
            + (f" ; {sans_date:.0%} n'ont pas de date de fabrication" if sans_date > 0.01 else "")
            + ". La projection rattache chaque retour au volume de son trimestre de fabrication : charger un "
              "historique plus long, ou utiliser exposure='production'.")
    kw = dict(forecast_years=forecast_years, multiplicateur=mult)
    tot_lignes, infos = projections_iqle(returns, exp_df, ref, horizon, n_windows, mode, multiplier,
                                         volumes=vols_tot, **kw)
    groupes: list[tuple[dict, list[dict]]] = [({c: TOTAL_LABEL for c in by} if by else {}, tot_lignes)]
    if by and infos:
        expo_par_groupe = all(c in exp_df.columns for c in by)
        corps = t[(t[by[0]] != TOTAL_LABEL)][by].drop_duplicates()
        for _, g in corps.iterrows():
            masque_r = np.logical_and.reduce([returns[c] == g[c] for c in by])
            masque_e = np.logical_and.reduce([exp_df[c] == g[c] for c in by]) if expo_par_groupe else \
                np.ones(len(exp_df), bool)
            vols = vols_tot
            if expo_par_groupe and dernier_an > 0:
                eg = e[np.logical_and.reduce([e[c] == g[c] for c in by])]
                gq = eg["_qty"].groupby(eg["_date"].dt.year * 4 + (eg["_date"].dt.month - 1) // 3).sum()
                part = float(gq.reindex(range(ref_idx - 3, ref_idx + 1)).fillna(0).sum()) / dernier_an
                vols = {k: v * part for k, v in vols_tot.items()}
            lignes, _ = projections_iqle(returns[masque_r], exp_df[masque_e], ref, horizon, n_windows, mode,
                                         multiplier, facteurs=infos.get("facteurs"),
                                         ppm_habituel=infos.get("ppm_habituel"), volumes=vols, **kw)
            groupes.append(({c: g[c] for c in by}, lignes))
    rows = [{**cle, **ligne} for cle, lignes in groupes for ligne in lignes]
    proj = pd.DataFrame(rows)
    if proj.empty:
        avert.append("Projection IQLE impossible : pas assez de données.")
        return t, {"mode": mode, "maturity_quarters": horizon, "maturity": info_mat}, avert
    keys = by + ["window"]
    if part_rattachee < 0.05:          # rien de rattaché : pas de losange à 0 trompeur
        for c in ("ppm_proj", "ppm_proj_low", "ppm_proj_high", "share_projected", "returns_proj"):
            if c in proj.columns:
                proj[c] = np.nan
    if mode == "maturity":
        t = t.merge(proj[keys + ["ppm_proj", "ppm_proj_low", "ppm_proj_high", "share_projected"]], on=keys,
                    how="left")
        tot = proj[(proj[by[0]] == TOTAL_LABEL) if by else np.ones(len(proj), bool)]
        r0 = tot[tot["window"] == 0]
        headline = ""
        if len(r0) and pd.notna(r0["ppm_proj"].iloc[0]):
            obs = t[(t["window"] == 0) & ((t[by[0]] == TOTAL_LABEL) if by else True)]["ppm"]
            headline = (f"Une fois tous les retours arrivés ({horizon} trimestres d'âge), l'{name} de l'année glissante "
                        f"la plus récente vaudrait ≈ {_fr(r0['ppm_proj'].iloc[0], 0)} ppM "
                        f"[{_fr(r0['ppm_proj_low'].iloc[0], 0)}"
                        f" – {_fr(r0['ppm_proj_high'].iloc[0], 0)}]"
                        + (f", contre {_fr(obs.iloc[0], 0)} ppM observés" if len(obs) and pd.notna(obs.iloc[0])
                           else "") + ".")
    else:
        prev = proj.copy()

        def lib(r):
            a, b = pd.Period(r["start"], "Q"), pd.Period(r["end"], "Q")
            return f"{a.year}-Q{a.quarter} → {b.year}-Q{b.quarter} (prévision)"
        prev["period_end"] = prev["end"]
        prev["label"] = prev.apply(lib, axis=1)
        prev["sales"] = prev.pop("sales_assumed")
        prev["returns"] = prev.pop("returns_proj")
        prev["ppm"] = np.nan
        prev["forecast"] = True
        prev = prev.drop(columns=[c for c in ("new_cohorts_returns", "start", "end") if c in prev.columns])
        t = pd.concat([t.assign(forecast=False), prev], ignore_index=True)
        tot = prev[(prev[by[0]] == TOTAL_LABEL) if by else np.ones(len(prev), bool)].sort_values("window",
                                                                                               ascending=False)
        obs = t[(t["window"] == 0) & ((t[by[0]] == TOTAL_LABEL) if by else True)]["ppm"]
        depart = f" (actuel : {_fr(obs.iloc[0], 0)} ppM)" if len(obs) and pd.notna(obs.iloc[0]) else ""
        headline = (f"Prévision de l'{name}{depart} : " + " · ".join(
            f"{r['label'].split(' (')[0]} ≈ {_fr(r['ppm_proj'], 0)} ppM [{_fr(r['ppm_proj_low'], 0)} – "
            f"{_fr(r['ppm_proj_high'], 0)}]" for _, r in tot.iterrows())
            + f" — {decrire_scenario(future_volume, improvement_pct, improvement_from, debut)}.") if len(tot) else ""
    info = {"mode": mode, "maturity_quarters": horizon, "maturity": info_mat, "headline": headline,
            "facteurs": infos.get("facteurs"), "ppm_habituel": infos.get("ppm_habituel")}
    if mode == "next_year":
        info["scenario"] = {"future_volume": future_volume, "improvement_pct": improvement_pct,
                            "improvement_from": str(pd.Period(year=debut // 4, quarter=debut % 4 + 1, freq="Q")),
                            "volumes": {str(pd.Period(year=k // 4, quarter=k % 4 + 1, freq="Q")): round(v, 1)
                                        for k, v in vols_tot.items()}}
    return t, info, avert


# --------------------------------------------------------------------------- loi L
def law_l_scores(table: pd.DataFrame, sales: str = "sales", returns: str = "returns", ppm: str = "ppm",
                 sales_threshold: float = 1000, ddof: int = 1, rank_by_abs: bool = True
                 ) -> tuple[pd.DataFrame, dict]:
    """Positionne chaque élément par rapport à la droite des moyennes (loi L).

    Périmètre : ``sales > sales_threshold`` et retours / ppM renseignés.
    µRet = moyenne des retours, µppM = 1e6 × Σretours / Σventes, A = 1/µRet, B = 1/µppM,
    D = √(A² + B²), Distance = 10 × (B·ppM + A·retours − 1) / D, σL = écart-type des distances
    (``ddof``), FctL = Distance / σL, Rank = rang décroissant de |FctL| (ou FctL).

    Retourne (tableau avec ``in_scope``, ``distance``, ``fct_l``, ``rank``) et le dict des paramètres.
    Lève ``ValueError`` si µRet ou µppM vaut 0.
    """
    t = table.copy()
    for c in (sales, returns, ppm):
        t[c] = pd.to_numeric(t[c], errors="coerce")
    scope = t[sales].notna() & (t[sales] > sales_threshold) & t[returns].notna() & t[ppm].notna()
    t["in_scope"] = scope
    t["distance"] = np.nan
    t["fct_l"] = np.nan
    t["rank"] = pd.Series(pd.NA, index=t.index, dtype="Int64")
    params = {"n_elements": int(scope.sum()), "sales_threshold": sales_threshold, "mu_ret": None,
              "mu_ppm": None, "A": None, "B": None, "D": None, "sigma_l": None, "sigma_ppm": None,
              "sigma_ret": None, "ddof": ddof, "rank_by_abs": rank_by_abs}
    if not scope.any():
        return t, params

    s = t.loc[scope, [sales, returns, ppm]].astype(float)
    mu_ret = float(s[returns].mean())
    mu_ppm = 1e6 * float(s[returns].sum() / s[sales].sum())
    if mu_ret == 0 or mu_ppm == 0:
        raise ValueError("loi L : µRet ou µppM vaut 0, impossible de calculer A = 1/µRet ou B = 1/µppM.")
    a, b = 1.0 / mu_ret, 1.0 / mu_ppm
    d = float(np.sqrt(a ** 2 + b ** 2))
    dist = 10.0 * (b * s[ppm] + a * s[returns] - 1.0) / d
    sigma_l = float(dist.std(ddof=ddof)) if len(dist) >= 2 else np.nan
    root_mu = float(np.sqrt(mu_ret ** 2 + mu_ppm ** 2))
    t.loc[scope, "distance"] = dist
    if sigma_l and not np.isnan(sigma_l):
        fct = dist / sigma_l
        t.loc[scope, "fct_l"] = fct
        score = fct.abs() if rank_by_abs else fct
        t.loc[scope, "rank"] = score.rank(ascending=False, method="min").astype("Int64")
    params.update(mu_ret=mu_ret, mu_ppm=mu_ppm, A=a, B=b, D=d, sigma_l=sigma_l,
                  sigma_ppm=sigma_l * root_mu / mu_ret / 10.0, sigma_ret=sigma_l * root_mu / mu_ppm / 10.0)
    return t, params


@kpi(
    "law_l",
    label="Loi L (écart à la droite des moyennes)",
    description="Classe les groupes selon leur distance à la droite qui joint le retour moyen et le ppM moyen "
                "(retours et ppM IQLE de la dernière année glissante). FctL = distance / σL : plus elle est "
                "grande, plus le groupe s'écarte de la population.",
    requires=("returns",),
    optional=("sales", "production"),
    category="Taux de retour",
    params={
        "by": {**BY, "description": "Groupes à positionner (obligatoire), ex. 'reference'."},
        "ref_quarter": REF_QUARTER,
        "exposure": EXPOSURE,
        "sales_threshold": {"type": "number", "default": 1000,
                            "description": "Volume minimum pour entrer dans le calcul."},
        "ddof": {"type": "integer", "default": 1, "description": "ddof de l'écart-type σL."},
        "rank_by_abs": {"type": "boolean", "default": True,
                        "description": "Classer sur |FctL| (True) ou sur FctL (False)."},
        "how": {"type": "string", "enum": ["outer", "inner"], "default": "outer"},
        "highlight": {"type": ["string", "number", "array", "null"], "default": None,
                      "description": "Élément(s) de 'by' mis en évidence (bulle jaune) sur le graphe."},
        "improve": {"type": ["string", "number", "array", "object", "null"], "default": None,
                    "description": "Simulation : élément(s) de 'by' à améliorer. '753125' ou '753125, 552938' "
                                   "(avec improvement_pct), ou un % par élément : '753125: 30; 552938: 50'."},
        "improvement_pct": {"type": ["number", "null"], "default": None,
                            "description": "Simulation : % de retours en moins pour les éléments de improve."},
        "as_of": AS_OF,
    },
)
def law_l(returns: pd.DataFrame, sales: pd.DataFrame | None = None, production: pd.DataFrame | None = None,
          by=None, ref_quarter=None, exposure: str = "sales", sales_threshold: float = 1000,
          ddof: int = 1, rank_by_abs: bool = True, how: str = "outer", highlight=None, improve=None,
          improvement_pct=None, as_of=None) -> KPIResult:
    """Loi L sur le tableau IQLE de la dernière année glissante.

    Comme dans l'appli ATB, les entrées sont les valeurs IQLE arrondies à l'unité :
    ventes = moyenne des 3 dernières fenêtres de ventes, retours et ppM de la fenêtre la plus récente.

    Graphe (comme l'appli ATB) : nuage log-log ppM × retours, une bulle par élément (taille ∝ √ventes, numéro =
    rang), droite des moyennes et droite +3σ ; ``highlight`` met un ou plusieurs éléments en jaune (aussi
    possible au moment du tracé : ``res.plot(highlight="123456")``).

    Simulation (``improve`` + ``improvement_pct``) : « où serait cet élément avec X % de retours en moins sur la
    dernière année glissante ? ». Ses retours et son ppM baissent de X %, la droite des moyennes, σL, FctL et les
    rangs sont recalculés. Le tableau reçoit ``returns_sim``, ``ppm_sim``, ``fct_l_sim``, ``rank_sim`` ;
    ``meta["simulation"]`` résume avant → après ; le graphe montre l'ancienne position (cercle vide) et une
    flèche vers la nouvelle.
    """
    by = as_list(by)
    if not by:
        raise ValueError("law_l : 'by' est obligatoire : la maille à comparer (ex. by='reference' ou by='pcp').")
    exp_df, _ = _exposure_frame(exposure, sales, production, "law_l")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    t, warnings = iqle_frame(returns, exp_df, ref, by, n_windows=1, how=how, include_total=False)
    base = t[by].copy()
    base["sales"] = t["sales_avg3"].round(0)
    base["returns"] = t["returns"].round(0)
    base["ppm"] = t["ppm"].round(0)
    sans_retour = None
    try:
        out, p = law_l_scores(base, sales_threshold=sales_threshold, ddof=ddof, rank_by_abs=rank_by_abs)
    except ValueError:
        # aucun retour (µRet = 0) dans la dernière année glissante pour les éléments du périmètre :
        # pas de droite des moyennes possible. On renvoie le tableau (sans score) et une explication.
        out, p = law_l_scores(base, sales_threshold=float("inf"), ddof=ddof, rank_by_abs=rank_by_abs)
        out["in_scope"] = (pd.to_numeric(base["sales"], errors="coerce") > sales_threshold) \
            & base["returns"].notna() & base["ppm"].notna()
        p["n_elements"] = int(out["in_scope"].sum())
        fin = ref.end_time.to_period("M")
        sans_retour = (f"Aucun retour sur la dernière année glissante ({(fin - 11).strftime('%Y-%m')} → "
                       f"{fin.strftime('%Y-%m')}) pour les {p['n_elements']} éléments au-dessus du seuil de ventes "
                       f"({sales_threshold:g}) : µRet = 0, la loi L n'est pas calculable. Choisis un ref_quarter "
                       f"plus ancien (actuellement {ref}) ou vérifie les retours du périmètre.")
    out["sales"] = out["sales"].astype("Int64")
    out["returns"] = out["returns"].astype("Int64")
    out = out.sort_values("rank", na_position="last").reset_index(drop=True)
    high = out[out["fct_l"] >= 2]
    if sans_retour:
        p["headline"] = "Loi L non calculable : aucun retour sur la dernière année glissante."
    elif p["n_elements"] < 2:
        p["headline"] = "Loi L non calculable : moins de deux éléments au-dessus du seuil de ventes."
    elif len(high):
        p["headline"] = (f"{len(high)} {by[0]} à plus de 2 σL au-dessus de la droite des moyennes : "
                         + ", ".join(f"{g} (FctL {v:.1f})".replace(".", ",") for g, v in
                                     high[[by[0], "fct_l"]].head(3).values) + ".")
    else:
        p["headline"] = f"Aucun {by[0]} à plus de 2 σL au-dessus de la droite des moyennes ({p['n_elements']} éléments)."
    sim = lire_amelioration(improve, improvement_pct)
    plot_sim = {}
    if sim and not sans_retour and p["n_elements"] >= 1:
        out, p, plot_sim, av = _law_l_simulation(out, base, by[0], sim, p, sales_threshold, ddof, rank_by_abs)
        warnings += av
    if sans_retour:
        warnings.append(sans_retour)
    elif p["n_elements"] == 0:
        warnings.append(f"Aucun groupe au-dessus du seuil de ventes ({sales_threshold}).")
    elif p["n_elements"] < 2:
        warnings.append("Un seul groupe dans le périmètre : σL et FctL ne sont pas calculables.")
    return KPIResult("law_l", out, p["mu_ppm"], "ppM", f"Loi L {ref} — ppM moyen de la population", "",
                     dict(by=by, ref_quarter=str(ref), exposure=exposure, sales_threshold=sales_threshold,
                          ddof=ddof, rank_by_abs=rank_by_abs,
                          **({"improve": improve, "improvement_pct": improvement_pct} if sim else {})),
                     meta={"ref_quarter": str(ref), **p},
                     plot_defaults={"kind": "law_l", "by": by[0], "mu_ret": p["mu_ret"], "mu_ppm": p["mu_ppm"],
                                    "sigma_ret": p["sigma_ret"], "sales_threshold": sales_threshold,
                                    "highlight": highlight, "rate_label": "IQLE" if exposure == "sales" else "IQLP",
                                    "title": f"Loi L — {'ventes' if exposure == 'sales' else 'production'} ({ref})",
                                    **plot_sim},
                     warnings=warnings)


def _law_l_simulation(out: pd.DataFrame, base: pd.DataFrame, by: str, sim: dict, p: dict,
                      sales_threshold, ddof, rank_by_abs):
    """Loi L recalculée avec X % de retours en moins sur les éléments ``sim`` (voir :func:`law_l`)."""
    avert = []
    b = base.copy()
    cles = b[by].astype(str).str.strip()
    trouves = [k for k in sim if (cles == k).any()]
    absents = [k for k in sim if k not in trouves]
    if absents:
        avert.append(f"Simulation : {', '.join(absents)} absent(s) de la colonne {by}.")
    if not trouves:
        return out, p, {}, avert
    facteur = cles.map(lambda k: 1 - sim.get(k, 0) / 100)
    b["returns"] = (pd.to_numeric(b["returns"], errors="coerce") * facteur).round(0)
    b["ppm"] = (pd.to_numeric(b["ppm"], errors="coerce") * facteur).round(0)
    s_out, s_p = law_l_scores(b, sales_threshold=sales_threshold, ddof=ddof, rank_by_abs=rank_by_abs)
    s_out = s_out.assign(_k=cles.values)[["_k", "returns", "ppm", "fct_l", "rank"]].rename(
        columns={"returns": "returns_sim", "ppm": "ppm_sim", "fct_l": "fct_l_sim", "rank": "rank_sim"})
    out = out.assign(_k=out[by].astype(str).str.strip()).merge(s_out, on="_k", how="left")
    out["improved"] = out["_k"].isin(trouves)
    out["improvement_pct"] = out["_k"].map(sim)
    out = out.drop(columns="_k")
    for c in ("returns_sim", "ppm_sim"):
        out[c] = out[c].astype("Int64")
    resume = []
    for _, r in out[out["improved"]].iterrows():
        resume.append({by: r[by], "improvement_pct": float(r["improvement_pct"]),
                       "ppm": r["ppm"], "ppm_sim": r["ppm_sim"], "returns": r["returns"],
                       "returns_sim": r["returns_sim"],
                       "fct_l": None if pd.isna(r["fct_l"]) else float(r["fct_l"]),
                       "fct_l_sim": None if pd.isna(r["fct_l_sim"]) else float(r["fct_l_sim"]),
                       "rank": None if pd.isna(r["rank"]) else int(r["rank"]),
                       "rank_sim": None if pd.isna(r["rank_sim"]) else int(r["rank_sim"])})

    def phrase(d):
        txt = f"{d[by]} (−{_fr(d['improvement_pct'], 0)} %) : {_fr(d['ppm'], 0)} → {_fr(d['ppm_sim'], 0)} ppM"
        if d["rank"] is not None and d["rank_sim"] is not None:
            txt += f", rang {d['rank']} → {d['rank_sim']}"
        if d["fct_l"] is not None and d["fct_l_sim"] is not None:
            txt += f", FctL {_fr(d['fct_l'], 1)} → {_fr(d['fct_l_sim'], 1)}"
            if s_p.get("sigma_l"):
                txt += " (sous +3σ)" if d["fct_l_sim"] < 3 else " (encore au-dessus de +3σ)"
        return txt
    p = {**p, "simulation": {"elements": resume, "mu_ret": s_p["mu_ret"], "mu_ppm": s_p["mu_ppm"],
                             "sigma_l": s_p["sigma_l"], "sigma_ret": s_p["sigma_ret"],
                             "headline": "Simulation — " + " · ".join(phrase(d) for d in resume) + "."}}
    p["headline"] = p["headline"] + " " + p["simulation"]["headline"]
    plot = {"simulation": True, "mu_ret": s_p["mu_ret"], "mu_ppm": s_p["mu_ppm"], "sigma_ret": s_p["sigma_ret"],
            "mu_ret_before": p["mu_ret"], "mu_ppm_before": p["mu_ppm"]}
    return out, p, plot, avert


# --------------------------------------------------------------------------- TEV
def tev_limits(cohort_year: int, ref: pd.Period, extra_age: int = 1) -> tuple[int, int]:
    """Âge max (trimestres) du trait plein (retours complets) et du pointillé pour une année de fabrication."""
    solid = max(0, (ref.year - 1 - int(cohort_year)) * 4 + ref.quarter - 1 + extra_age)
    dash = max(0, (ref.year - int(cohort_year)) * 4 + ref.quarter - 1 + extra_age)
    return solid, dash


# --------------------------------------------------------------------------- TEV : détection de dérive
def _drift_pass(curve: pd.DataFrame, excluded: set, ratio_threshold: float, alpha: float, min_returns: float,
                persistence: int) -> tuple[pd.DataFrame, list[dict]]:
    from scipy.stats import binom

    reference = curve[curve["complete"] & ~curve["cohort_year"].isin(excluded)]
    parts = []
    for y, g in curve.groupby("cohort_year", sort=True):
        others = reference[reference["cohort_year"] != y]
        ref = others.groupby("age").agg(_ref_returns=("cum_returns", "sum"),
                                        _ref_exposure=("exposure", "sum"))
        g = g.join(ref, on="age")
        ok = g["_ref_exposure"].fillna(0) > 0
        g["ref_ppm"] = (g["_ref_returns"] / g["_ref_exposure"] * 1e6).where(ok)
        g["expected"] = g["ref_ppm"] * g["exposure"] / 1e6
        with np.errstate(divide="ignore", invalid="ignore"):
            g["ratio"] = np.where(g["expected"] > 0, g["cum_returns"] / g["expected"], np.nan)
        # test exact de comparaison de deux taux de Poisson (binomial conditionnel)
        o = g["cum_returns"].to_numpy(dtype=float)
        n = o + g["_ref_returns"].fillna(0).to_numpy(dtype=float)
        share = (g["exposure"] / (g["exposure"] + g["_ref_exposure"])).to_numpy(dtype=float)
        valid = ok.to_numpy() & np.isfinite(share)
        g["p_value"] = np.where(valid, binom.sf(o - 1, n, np.nan_to_num(share)), np.nan)
        g["drift"] = ((g["ratio"] >= ratio_threshold) & (g["p_value"] < alpha)
                      & (g["cum_returns"] >= min_returns)).fillna(False).astype(bool)
        parts.append(g.drop(columns=["_ref_returns", "_ref_exposure"]))
    t = pd.concat(parts).sort_values(["cohort_year", "age"]).reset_index(drop=True)

    bubbles = []
    for y, g in t.groupby("cohort_year", sort=True):
        flag = g["drift"]
        run = flag.astype(int).groupby((~flag).cumsum()).cumsum()     # longueur de la série en cours
        hits = g.index[run.to_numpy() >= persistence]
        if not len(hits):
            continue
        first = t.loc[hits[0] - (persistence - 1)]
        flagged_complete = g[flag & g["complete"]]
        partial = len(flagged_complete) < persistence
        at = g[flag].iloc[-1] if partial else flagged_complete.iloc[-1]
        b = {"cohort_year": int(y), "age": int(at["age"]), "cum_ppm": float(at["cum_ppm"]),
             "ref_ppm": float(at["ref_ppm"]), "ratio": float(at["ratio"]), "p_value": float(at["p_value"]),
             "first_age": int(first["age"]), "partial": bool(partial)}
        b["comment"] = drift_comment(b)
        bubbles.append(b)
    return t, bubbles


def tev_drift(curve: pd.DataFrame, ratio_threshold: float = 1.5, alpha: float = 0.01, min_returns: float = 5,
              persistence: int = 2, max_iter: int = 5) -> tuple[pd.DataFrame, list[dict]]:
    """Repère les années de fabrication dont la courbe TEV dérive vers le haut par rapport aux autres.

    Pour chaque année y et chaque âge a :

    - référence(a) = ppM cumulé des autres années réunies à l'âge a, sur leurs points complets ;
    - ``expected`` = référence(a) × exposition(y) / 1e6 : retours attendus si y suivait les autres ;
    - ``ratio`` = retours cumulés observés / ``expected`` (facteur de dérive, 1 = normal) ;
    - ``p_value`` = test exact de comparaison de deux taux de Poisson (y contre les autres) ;
    - ``drift`` = ``ratio >= ratio_threshold`` et ``p_value < alpha`` et retours cumulés ``>= min_returns``.

    Une année est signalée quand ``drift`` tient sur ``persistence`` âges consécutifs. Les années signalées
    sont retirées de la référence des autres et le calcul est refait jusqu'à stabilité : une année
    défaillante ne fausse pas la norme. Si toutes les années suivent le même profil, rien n'est signalé.

    ``curve`` est le tableau de :func:`tev` (colonnes cohort_year, age, complete, cum_returns, exposure,
    cum_ppm). Retourne le tableau enrichi et la liste des bulles : année, âge et ppM du point où poser la
    bulle (dernier point complet en dérive, ou dernier point en dérive si l'année est en cours, auquel
    cas ``partial`` vaut True et le facteur est un minimum), ``ratio``, ``p_value`` et ``first_age``
    (âge où la dérive commence).
    """
    if ratio_threshold <= 1:
        raise ValueError("tev_drift : ratio_threshold doit être > 1 (ex. 1.5 pour +50 %).")
    if persistence < 1:
        raise ValueError("tev_drift : persistence doit être >= 1.")
    excluded: set = set()
    t, bubbles = curve.copy(), []
    for _ in range(max_iter):
        t, bubbles = _drift_pass(curve, excluded, ratio_threshold, alpha, min_returns, persistence)
        found = {b["cohort_year"] for b in bubbles}
        if found == excluded:
            break
        excluded = found
    return t, bubbles


def _fr(x: float, nd: int = 1) -> str:
    return f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")


def _quarters(n: int) -> str:
    return f"{n} trimestre" if n <= 1 else f"{n} trimestres"


def drift_comment(b: dict) -> str:
    """Phrase lisible pour une année en dérive (élément de ``meta["drift"]``)."""
    year = f"{b['cohort_year']} (année en cours)" if b["partial"] else str(b["cohort_year"])
    factor = f"au moins {_fr(b['ratio'])} fois" if b["partial"] else f"{_fr(b['ratio'])} fois"
    detail = (f"{_fr(b['cum_ppm'], 0)} ppM contre {_fr(b['ref_ppm'], 0)} ppM attendus à {_quarters(b['age'])}"
              + (", retours encore incomplets" if b["partial"] else ""))
    return (f"{year} : {factor} plus de retours que les autres années au même âge ({detail}). "
            + ("Dérive visible dès le trimestre de fabrication." if b["first_age"] == 0
               else f"Dérive visible dès {_quarters(b['first_age'])}."))


def drift_headline(bubbles: list[dict]) -> str:
    """Une phrase de synthèse : y a-t-il une dérive, et sur quelles années."""
    if not bubbles:
        return "Aucune dérive détectée : les années de fabrication suivent le même profil."
    years = ", ".join(f"{b['cohort_year']} (×{_fr(b['ratio'])}{' minimum' if b['partial'] else ''})"
                      for b in bubbles)
    n = len(bubbles)
    return f"Dérive détectée sur {n} année{'s' if n > 1 else ''} de fabrication : {years}."


def drift_summary(result) -> pd.DataFrame:
    """Tableau des dérives d'un résultat ``tev(drift=True)`` : une ligne par année en dérive.

    Colonnes : cohort_year, comment, ratio, first_age, age, cum_ppm, ref_ppm, partial, p_value.
    Tableau vide (mêmes colonnes) si aucune dérive. ``result.meta["drift_headline"]`` donne la phrase de synthèse.
    """
    cols = ["cohort_year", "comment", "ratio", "first_age", "age", "cum_ppm", "ref_ppm", "partial", "p_value"]
    bubbles = result.meta.get("drift") if hasattr(result, "meta") else result
    if bubbles is None:
        raise ValueError("drift_summary : relancer tev avec drift=True.")
    return pd.DataFrame(bubbles, columns=cols)


def _bubble_text(b: dict) -> str:
    factor = f"≥ ×{_fr(b['ratio'])} (année en cours)" if b["partial"] else f"×{_fr(b['ratio'])}"
    since = "la fabrication" if b["first_age"] == 0 else _quarters(b["first_age"])
    return f"▲ {b['cohort_year']} : {factor}<br>dérive dès {since}"


@kpi(
    "tev",
    label="TEV (ppM cumulé par âge et année de fabrication)",
    description="Courbes de retours cumulés par âge (trimestres) pour chaque année de fabrication, rapportés aux "
                "ventes (ou à la production) de l'année. Retours complets jusqu'à ref_quarter − 1 an, "
                "incomplets jusqu'à ref_quarter (+ extra_age).",
    requires=("returns",),
    optional=("sales", "production"),
    category="Taux de retour",
    params={
        "ref_quarter": REF_QUARTER,
        "exposure": EXPOSURE,
        "extra_age": {"type": "integer", "default": 1,
                      "description": "Trimestres d'âge ajoutés en fin de courbe (0 = règle d'origine)."},
        "multiplier": {"type": "number", "default": 1_000_000},
        "drift": {"type": "boolean", "default": False,
                  "description": "Détecte les années qui dérivent vers le haut par rapport aux autres et "
                                 "affiche une bulle sur leur courbe."},
        "drift_ratio": {"type": "number", "default": 1.5,
                        "description": "Facteur minimum (retours observés / attendus) pour signaler une dérive."},
        "drift_alpha": {"type": "number", "default": 0.01,
                        "description": "Seuil de significativité du test statistique."},
        "drift_persistence": {"type": "integer", "default": 2,
                              "description": "Nombre d'âges consécutifs en dérive avant de signaler."},
        "drift_min_returns": {"type": "number", "default": 5,
                              "description": "Retours cumulés minimum pour qu'un point compte."},
        "projection": {"type": "boolean", "default": False,
                       "description": "Prolonge les années incomplètes jusqu'à la maturité (pointillés + bande "
                                      "d'incertitude à 90 %)."},
        "maturity_quarters": {"type": ["integer", "string", "null"], "default": None,
                              "description": "Âge final de la projection, en trimestres, ou 'auto' : âge auquel "
                                             "90 % des retours sont arrivés. Défaut : 'auto'."},
        "maturity_share": {"type": "number", "default": 0.9,
                           "description": "Avec maturity_quarters='auto' : part des retours arrivés qui définit la "
                                          "maturité (0.9 = 90 %, 0.99 = presque tous)."},
        "future_volume": {"type": ["number", "string", "object", "null"], "default": None,
                          "description": "Scénario : volume à venir. Vide = celui des 12 derniers mois ; un nombre "
                                         "= volume annuel ; '+5%' = évolution par an ; {'2027': 1200000, "
                                         "'2028Q1': 300000} = par année ou trimestre."},
        "improvement_pct": {"type": ["number", "null"], "default": None,
                            "description": "Scénario : % de retours en moins (20 = −20 %) sur ce qui sera fabriqué "
                                           "ou vendu à partir de improvement_from (jamais sur l'existant)."},
        "improvement_from": {"type": ["string", "null"], "default": None,
                             "description": "Trimestre de début de l'amélioration (ex. '2027Q1'). Défaut : le "
                                            "trimestre qui suit la référence."},
        "forecast_years": {"type": "integer", "default": 0,
                           "description": "Années de fabrication futures ajoutées en projection (0 à 3) ; 1 dès "
                                          "qu'un scénario est donné."},
        "as_of": AS_OF,
    },
)
def tev(returns: pd.DataFrame, sales: pd.DataFrame | None = None, production: pd.DataFrame | None = None,
        ref_quarter=None, exposure: str = "sales", extra_age: int = 1, multiplier: float = 1e6,
        drift: bool = False, drift_ratio: float = 1.5, drift_alpha: float = 0.01, drift_persistence: int = 2,
        drift_min_returns: float = 5, projection: bool = False, maturity_quarters=None,
        maturity_share: float = 0.9, future_volume=None, improvement_pct=None, improvement_from=None,
        forecast_years: int = 0, as_of=None) -> KPIResult:
    """TEV.

    - âge = trimestre de retour − trimestre de fabrication ;
    - retours retenus jusqu'à ``ref_quarter + extra_age`` ;
    - pour l'année de fabrication y : trait plein (``complete``) jusqu'à l'âge
      ``(ref.year − 1 − y) × 4 + ref.quarter − 1 + extra_age``, pointillé jusqu'à un an de plus ;
    - les années sans aucun retour sur l'horizon sont retirées ;
    - ``cum_ppm`` = retours cumulés / exposition de l'année de fabrication × 1e6.

    Avec ``drift=True`` (voir :func:`tev_drift`), le tableau reçoit les colonnes ``ref_ppm``, ``expected``,
    ``ratio``, ``p_value`` et ``drift`` ; ``meta["drift"]`` liste les années signalées avec un commentaire
    (``comment``), ``meta["drift_headline"]`` donne une phrase de synthèse et :func:`drift_summary` le
    tableau année + commentaire. Le graphe par défaut porte une bulle par année signalée, aucune sinon.

    Avec ``projection=True`` (voir :func:`qualikpi.maturite.projeter_tev`), chaque année incomplète est
    prolongée jusqu'à ``maturity_quarters`` (``'auto'`` par défaut : âge auquel 90 % des retours sont arrivés) ;
    le tableau reçoit ``proj_ppm``, ``proj_low``, ``proj_high`` (intervalle à 90 %) et ``projected`` ;
    ``meta["projection"]`` donne le ppM final projeté par année, ``meta["maturity"]`` le détail de la maturité.

    Scénario : ``forecast_years`` années de fabrication futures (ref.year + 1…) sont ajoutées en projection
    (colonne ``scenario``), avec le volume ``future_volume`` et le taux habituel des années mûres, réduit de
    ``improvement_pct`` % pour ce qui est fabriqué à partir de ``improvement_from`` (jamais l'existant).
    Donner un scénario active la projection.
    """
    if "prod_date" not in returns.columns:
        raise KeyError("tev : colonne 'prod_date' requise dans returns.")
    exp_df, _ = _exposure_frame(exposure, sales, production, "tev")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    warnings: list[str] = []

    r = returns.dropna(subset=["return_date", "prod_date"]).copy()
    r["_q"] = qty(r)
    r["age"] = _quarter_age(r["prod_date"], r["return_date"])
    neg = int((r["age"] < 0).sum())
    if neg:
        warnings.append(f"{neg} retours avec une date de retour antérieure à la fabrication ont été ignorés.")
    r = r[r["age"] >= 0]
    cutoff = ref.year * 4 + (ref.quarter - 1) + extra_age
    r = r[_qindex(r["return_date"]) <= cutoff]
    r["cohort_year"] = r["prod_date"].dt.year

    expo_year = exp_df.groupby(exp_df["_date"].dt.year)["_qty"].sum()
    by_age = r.groupby(["cohort_year", "age"])["_q"].sum()
    years = sorted(y for y in set(expo_year.index.astype(int)) | set(by_age.index.get_level_values(0).astype(int))
                   if y <= ref.year)

    parts = []
    for y in years:
        solid, dash = tev_limits(y, ref, extra_age)
        ages = np.arange(0, dash + 1)
        parts.append(pd.DataFrame({"cohort_year": y, "age": ages, "complete": ages <= solid}))
    cols = ["cohort_year", "age", "complete", "returns", "cum_returns", "exposure", "cum_ppm"]
    if not parts:
        return KPIResult("tev", pd.DataFrame(columns=cols), None, "ppM", f"TEV - ref {ref}", "",
                         dict(ref_quarter=str(ref), exposure=exposure, extra_age=extra_age),
                         plot_defaults={"kind": "tev", "x": "age", "y": "cum_ppm", "color": "cohort_year",
                                        "title": f"TEV - ref {ref}"},
                         warnings=warnings + ["Aucune donnée sur l'horizon."])
    curve = pd.concat(parts, ignore_index=True)
    ret = by_age.rename("returns").reset_index()
    ret["age"] = ret["age"].astype(int)
    curve = curve.merge(ret, on=["cohort_year", "age"], how="left")
    curve["returns"] = curve["returns"].fillna(0.0).astype(float)
    tot = curve.groupby("cohort_year")["returns"].sum()
    curve = curve[curve["cohort_year"].isin(tot[tot > 0].index)].sort_values(["cohort_year", "age"])
    curve["cum_returns"] = curve.groupby("cohort_year")["returns"].cumsum()
    curve["exposure"] = curve["cohort_year"].map(expo_year).astype(float)
    curve["cum_ppm"] = np.where(curve["exposure"].fillna(0) > 0,
                                curve["cum_returns"] / curve["exposure"] * multiplier, np.nan)
    curve = curve[cols].reset_index(drop=True)
    sans_expo = sorted(int(y) for y in curve.loc[curve["exposure"].fillna(0) <= 0, "cohort_year"].unique())
    if sans_expo:
        quoi = "ventes" if exposure == "sales" else "production"
        annees_expo = sorted(int(y) for y in expo_year[expo_year > 0].index)
        warnings.append(
            f"Années de fabrication sans {quoi} dans les données : {', '.join(map(str, sans_expo))} → pas de ppM "
            f"(courbe vide). La TEV divise les retours d'une année de fabrication par le volume de cette même "
            f"année ; {quoi} chargées : "
            + (f"{annees_expo[0]}–{annees_expo[-1]}." if annees_expo else "aucune."))

    # tableau trimestriel : exposition et retours par trimestre de fabrication
    eq = exp_df.groupby(exp_df["_date"].dt.to_period("Q"))["_qty"].sum().rename("exposure")
    rq = r.groupby(r["prod_date"].dt.to_period("Q"))["_q"].sum().rename("returns_by_manuf_quarter")
    quarters = pd.concat([eq, rq], axis=1).fillna(0).sort_index()
    quarters = [{"quarter": str(k), "exposure": float(v["exposure"]),
                 "returns_by_manuf_quarter": float(v["returns_by_manuf_quarter"])}
                for k, v in quarters.iterrows()]

    last = ref.year - 1
    sel = curve[(curve["cohort_year"] == last) & curve["complete"]]
    value = float(sel["cum_ppm"].iloc[-1]) if len(sel) and pd.notna(sel["cum_ppm"].iloc[-1]) else None
    limits = {int(y): dict(zip(("solid", "dash"), tev_limits(y, ref, extra_age)))
              for y in curve["cohort_year"].unique()}
    params = dict(ref_quarter=str(ref), exposure=exposure, extra_age=extra_age)
    meta = {"ref_quarter": str(ref), "complete_until": str(ref - 4 + extra_age),
            "returns_until": str(ref + extra_age), "limits": limits, "quarters": quarters}
    plot = {"kind": "tev", "x": "age", "y": "cum_ppm", "color": "cohort_year", "title": f"TEV - ref {ref}"}
    if drift:
        curve, bubbles = tev_drift(curve, ratio_threshold=drift_ratio, alpha=drift_alpha,
                                   min_returns=drift_min_returns, persistence=drift_persistence)
        params.update(drift=True, drift_ratio=drift_ratio, drift_alpha=drift_alpha,
                      drift_persistence=drift_persistence, drift_min_returns=drift_min_returns)
        meta["drift"] = bubbles
        meta["drift_headline"] = meta["headline"] = drift_headline(bubbles)
        if bubbles:
            plot["highlights"] = [{"x": b["age"], "y": b["cum_ppm"], "group": b["cohort_year"],
                                   "text": _bubble_text(b)} for b in bubbles]
            warnings.append(meta["drift_headline"])
    scenario = future_volume is not None or bool(improvement_pct)
    if scenario and not forecast_years:
        forecast_years = 1
    if forecast_years and not projection:
        projection = True
    if projection:
        from ..maturite import projeter_tev, resoudre_maturite

        horizon, info, avert = resoudre_maturite("auto" if maturity_quarters is None else maturity_quarters,
                                                 returns, ref, part=maturity_share)
        warnings += avert
        solides = {int(y): v["solid"] for y, v in limits.items()}
        age_max_connu = max(solides.values()) if solides else 0
        if horizon > age_max_connu:
            warnings.append(f"Projection à {horizon} trimestres, mais l'historique complet ne va que jusqu'à "
                            f"{age_max_connu} : au-delà, la courbe projetée reste plate (pas de facteur connu).")
        curve, resume, infos = projeter_tev(curve, solides, horizon, multiplier=multiplier)
        obs_max = pd.to_numeric(curve["cum_ppm"], errors="coerce").max()
        folles = [d["cohort_year"] for d in resume
                  if pd.notna(obs_max) and obs_max > 0 and d["projected_ppm"] > 20 * obs_max]
        if folles:
            warnings.append(f"Projection instable pour {', '.join(map(str, folles))} : plus de 20 fois le ppM "
                            f"le plus haut observé. Trop peu de retours aux premiers âges pour estimer la "
                            f"montée des retours ; à lire avec prudence (ou fixer maturity_quarters plus court).")
        params.update(projection=True, maturity_quarters=maturity_quarters if maturity_quarters is not None
                      else "auto")
        if maturity_share != 0.9:
            params["maturity_share"] = maturity_share
        meta.update(projection=resume, projection_info=infos, maturity=info,
                    maturity_quarters=horizon)
        if forecast_years:
            if not 1 <= int(forecast_years) <= 5:
                raise ValueError("tev : forecast_years entre 0 et 5.")
            curve, futur, av = _tev_scenario(curve, exp_df, ref, int(forecast_years), horizon, infos, multiplier,
                                             future_volume, improvement_pct, improvement_from)
            warnings += av
            resume = resume + futur
            meta["projection"] = resume
            meta["scenario"] = futur
            params.update(forecast_years=int(forecast_years))
            if scenario:
                params.update(future_volume=future_volume, improvement_pct=improvement_pct,
                              improvement_from=improvement_from)
        plot.update(projection=True, horizon=horizon)
        if resume:
            r0 = max(resume, key=lambda d: d["cohort_year"])
            meta["projection_headline"] = (
                f"Projection à {horizon} trimestres : " + " · ".join(
                    f"{d['cohort_year']}{' (scénario)' if d.get('scenario') else ''} ≈ {_fr(d['projected_ppm'], 0)} "
                    f"ppM [{_fr(d['low_ppm'], 0)} – {_fr(d['high_ppm'], 0)}]"
                    for d in sorted(resume, key=lambda d: d["cohort_year"])))
            if meta.get("scenario"):
                meta["projection_headline"] += " — " + meta["scenario"][0]["description"] + "."
            meta.setdefault("headline", meta["projection_headline"])
    return KPIResult("tev", curve, value, "ppM",
                     f"TEV - ref {ref}", "",
                     params, meta=meta, plot_defaults=plot, warnings=warnings)


def _tev_scenario(curve: pd.DataFrame, exp_df: pd.DataFrame, ref, n_annees: int, horizon: int, infos: dict,
                  multiplier: float, future_volume, improvement_pct, improvement_from):
    """Ajoute à la courbe TEV les années de fabrication futures (ref.year + 1 … + n_annees), en projection."""
    from ..maturite import (_indice, decrire_scenario, facteur_amelioration, part_developpee, simuler_cohorte,
                            taux_futurs, volumes_futurs)

    avert: list[str] = []
    ref_idx = _indice(ref)
    e = exp_df.dropna(subset=["_date"])
    passe = e["_qty"].groupby(e["_date"].dt.year * 4 + (e["_date"].dt.month - 1) // 3).sum()
    dernier = (ref.year + n_annees) * 4 + 3
    vols = volumes_futurs(future_volume, ref, dernier - ref_idx, passe)
    m, debut, av = facteur_amelioration(improvement_pct, improvement_from, ref)
    avert += av
    if ref.quarter < 4:
        avert.append(f"Scénario : les trimestres restants de {ref.year} ne sont pas ajoutés à l'année {ref.year} "
                     f"(projetée avec ce qui est déjà fabriqué ou vendu).")
    hab = infos.get("ppm_habituel")
    if hab is None:
        return curve, [], avert + ["Scénario impossible : pas d'année mûre pour estimer le taux habituel."]
    G = part_developpee(infos["facteurs"])
    texte = decrire_scenario(future_volume, improvement_pct, improvement_from, debut)
    lignes, resume = [], []
    ages = np.arange(horizon + 1)
    for k in range(1, n_annees + 1):
        y = ref.year + k
        qs = range(y * 4, y * 4 + 4)
        v = float(sum(vols.get(q, 0.0) for q in qs))
        if v <= 0:
            continue
        m_eff = float(sum(vols.get(q, 0.0) * (m if q >= debut else 1.0) for q in qs)) / v
        c, lo, hi = simuler_cohorte(v, float(hab), taux_futurs(infos), m_eff, G, ages, multiplier, seed=k)
        lignes.append(pd.DataFrame({"cohort_year": y, "age": ages, "complete": False, "returns": np.nan,
                                    "cum_returns": np.nan, "exposure": v, "cum_ppm": np.nan, "proj_ppm": c,
                                    "proj_low": lo, "proj_high": hi, "projected": True, "scenario": True}))
        resume.append({"cohort_year": y, "observed_age": 0, "observed_ppm": 0.0, "projected_ppm": float(c[-1]),
                       "low_ppm": float(lo[-1]), "high_ppm": float(hi[-1]), "method": "scénario",
                       "scenario": True, "volume": v, "improvement": round((1 - m_eff) * 100, 2),
                       "description": texte})
    if lignes:
        curve = pd.concat([curve.assign(scenario=False), *lignes], ignore_index=True)
        curve["scenario"] = curve["scenario"].astype(bool)
    return curve, resume, avert


# --------------------------------------------------------------------------- exposition constante
@kpi(
    "constant_exposure",
    label="ppM à exposition constante",
    description="Pour chaque seuil d'âge e (trimestres), ppM des retours d'âge ≤ e rapportés à l'exposition de "
                "la cohorte. Seules les cohortes ayant au moins e trimestres de recul à ref_quarter sont "
                "gardées : les courbes sont comparables d'une cohorte à l'autre.",
    requires=("returns",),
    optional=("sales", "production"),
    category="Taux de retour",
    params={
        "ref_quarter": REF_QUARTER,
        "exposure": {**EXPOSURE, "description": "sales : cohorte = période de retour, dénominateur = ventes "
                                                 "de la période (règle ATB). production : cohorte = période "
                                                 "de fabrication."},
        "exposures": {"type": "array", "items": {"type": "integer"}, "default": list(DEFAULT_EXPOSURES),
                      "description": "Seuils d'âge en trimestres."},
        "granularity": {"type": "string", "enum": ["quarter", "month"], "default": "quarter"},
        "multiplier": {"type": "number", "default": 1_000_000},
        "as_of": AS_OF,
    },
)
def constant_exposure(returns: pd.DataFrame, sales: pd.DataFrame | None = None,
                      production: pd.DataFrame | None = None, ref_quarter=None, exposure: str = "sales",
                      exposures=DEFAULT_EXPOSURES, granularity: str = "quarter", multiplier: float = 1e6,
                      as_of=None) -> KPIResult:
    """ppM à exposition constante.

    ``ppm(cohorte, e) = Σ retours d'âge ≤ e de la cohorte / exposition de la cohorte × 1e6``, pour les cohortes
    dont le trimestre est ≤ ``ref_quarter − e``. Avec ``granularity='month'``, la cohorte est mensuelle mais le
    filtre de maturité reste trimestriel.
    """
    if "prod_date" not in returns.columns:
        raise KeyError("constant_exposure : colonne 'prod_date' requise dans returns.")
    if granularity not in ("quarter", "month"):
        raise ValueError("constant_exposure : granularity doit valoir 'quarter' ou 'month'.")
    exposures = sorted({int(e) for e in as_list(exposures)})
    exp_df, _ = _exposure_frame(exposure, sales, production, "constant_exposure")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    ref_idx = ref.year * 4 + (ref.quarter - 1)
    freq = "Q" if granularity == "quarter" else "M"

    r = returns.dropna(subset=["return_date", "prod_date"]).copy()
    r["_q"] = qty(r)
    r["_age"] = _quarter_age(r["prod_date"], r["return_date"])
    cohort_col = "return_date" if exposure == "sales" else "prod_date"
    r["period"] = r[cohort_col].dt.to_period(freq).dt.start_time

    denom = exp_df.groupby(exp_df["_date"].dt.to_period(freq).dt.start_time)["_qty"].sum()
    denom = denom.rename("exposure").rename_axis("period").reset_index()
    denom["_qidx"] = _qindex(denom["period"])

    parts = []
    for e in exposures:
        num = r[r["_age"] <= e].groupby("period")["_q"].sum().rename("returns")
        tmp = denom.merge(num, left_on="period", right_index=True, how="left")
        tmp["returns"] = tmp["returns"].fillna(0.0).astype(float)
        tmp = tmp[tmp["_qidx"] <= ref_idx - e].copy()
        tmp["exposure_limit"] = e
        parts.append(tmp)
    t = pd.concat(parts, ignore_index=True) if parts else denom.iloc[0:0].assign(exposure_limit=[], returns=[])
    t["exposure"] = t["exposure"].astype(float)
    t["ppm"] = np.where(t["exposure"] != 0, t["returns"] / t["exposure"] * multiplier, np.nan)
    t = t.sort_values(["period", "exposure_limit"])[["period", "exposure_limit", "returns", "exposure", "ppm"]]
    t = t.reset_index(drop=True)

    value = None
    if exposures:
        last = t[t["exposure_limit"] == exposures[-1]].dropna(subset=["ppm"])
        value = float(last["ppm"].iloc[-1]) if len(last) else None
    return KPIResult("constant_exposure", t, value, "ppM",
                     f"ppM à exposition constante ({exposures[-1] if exposures else '—'} trimestres, "
                     f"dernière cohorte) — réf. {ref}", "",
                     dict(ref_quarter=str(ref), exposure=exposure, exposures=exposures, granularity=granularity),
                     meta={"ref_quarter": str(ref),
                           "last_cohort_by_exposure": {int(e): str(ref - e) for e in exposures}},
                     plot_defaults={"kind": "line", "x": "period", "y": "ppm", "color": "exposure_limit"})
