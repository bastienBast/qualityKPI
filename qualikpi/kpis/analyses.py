"""Analyses de diagnostic : funnel plot, effet mix / taux, rupture de production, CUSUM, matrice d'anomalies,
projection chain-ladder, émergence de codes défaut et saisonnalité.

Conventions communes (les mêmes que les KPI de taux de retour ATB) :

- **Fenêtre** : ``months`` mois (12 par défaut) finissant au dernier mois du trimestre ``ref_quarter``
  (``"2025Q4"``, ``(2025, 4)``… ; par défaut le dernier trimestre complet à la date ``as_of``).
- **Dénominateur** (``exposure``) : ``"sales"`` (table ``sales``, colonne ``period``) ou ``"production"``
  (table ``production``, colonne ``prod_date``). ``"auto"`` prend la première table qui porte les colonnes utiles.
- **Écart en sigma** : chaque analyse exprime ses écarts en nombre de sigma (voir ``_stats.py``) : c'est l'échelle
  commune de la synthèse du package d'analyse (≥ 3σ : à traiter, ≥ 2σ : à surveiller).
- **Phrase de synthèse** : ``meta["headline"]`` résume le résultat en une phrase ; ``to_markdown()`` l'affiche.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import binom, chi2, poisson

from .._utils import as_list, lire_amelioration, qty
from ..registry import AS_OF, kpi
from ..result import KPIResult
from ._stats import (fr, month_index, month_start, poisson_excess, poisson_signed_sigma, rate_test, ref_month,
                     sigma_from_p, window_label)
from .rates import _exposure_frame, _quarter_age, _resolve_ref

CATEGORY = "Diagnostic"
REF_QUARTER = {"type": ["string", "null"],
               "description": "Trimestre de référence, ex. '2025Q4'. Défaut : dernier trimestre complet."}
MONTHS = {"type": "integer", "default": 12, "description": "Longueur de la fenêtre, en mois."}


def _exposure_auto(exposure: str, sales, production, need: list[str], name: str) -> tuple[pd.DataFrame, str]:
    """Choisit la table d'exposition. ``"auto"`` : ventes si elles portent les colonnes ``need``, sinon production,
    sinon la première table disponible (le KPI décide alors quoi faire des colonnes manquantes)."""
    if exposure == "auto":
        candidates = [("sales", sales), ("production", production)]
        full = [n for n, df in candidates if df is not None and all(c in df.columns for c in need)]
        present = [n for n, df in candidates if df is not None]
        if not present:
            raise ValueError(f"{name} : une table 'sales' ou 'production' est nécessaire comme dénominateur.")
        exposure = full[0] if full else present[0]
    df, _ = _exposure_frame(exposure, sales, production, name)
    return df, exposure


def _window(df: pd.DataFrame, date_col: str, end: int, months: int) -> pd.DataFrame:
    """Lignes dont la date tombe dans les ``months`` mois finissant au mois absolu ``end``."""
    m = month_index(df[date_col])
    return df[(m > end - months) & (m <= end)]


# =========================================================================== 1. funnel plot
@kpi(
    "funnel",
    label="Funnel plot (taux anormal compte tenu du volume)",
    description="Place chaque groupe (CAI, famille…) selon son volume et son ppM sur 12 mois, avec les limites de "
                "contrôle 95 % et 99,8 % autour du ppM moyen. Les limites s'écartent pour les petits volumes : un "
                "petit CAI au ppM élevé n'est signalé que si l'écart ne peut pas venir du hasard.",
    requires=("returns",), optional=("sales", "production"), category=CATEGORY,
    params={
        "by": {"type": "string", "default": "reference", "description": "Colonne des groupes à comparer."},
        "ref_quarter": REF_QUARTER, "months": MONTHS,
        "exposure": {"type": "string", "enum": ["auto", "sales", "production"], "default": "auto"},
        "min_volume": {"type": "number", "default": 0, "description": "Volume minimum pour être placé."},
        "improve": {"type": ["string", "number", "array", "object", "null"], "default": None,
                    "description": "Simulation : élément(s) de 'by' à améliorer. '753125' ou '753125, 552938' "
                                   "(avec improvement_pct), ou un % par élément : '753125: 30; 552938: 50'."},
        "improvement_pct": {"type": ["number", "null"], "default": None,
                            "description": "Simulation : % de retours en moins pour les éléments de improve."},
        "as_of": AS_OF,
        "highlight": {"type": ["string", "number", "array", "null"], "default": None,
                      "description": "Élément(s) mis en évidence sur le graphe (ex. le CAI analysé)."},
    },
)
def funnel(returns, sales=None, production=None, by="reference", ref_quarter=None, months=12, exposure="auto",
           min_volume=0, improve=None, improvement_pct=None, as_of=None, highlight=None) -> KPIResult:
    """Funnel plot : quels groupes ont un taux de retour vraiment anormal, compte tenu de leur volume ?

    Ce que le KPI regarde
        Pour chaque groupe ``by`` : retours et volume (ventes ou production) sur la fenêtre, ppM, et l'écart au
        ppM moyen de tous les groupes. Les retours suivent une loi de Poisson : l'écart est jugé par un test exact,
        donc les petits volumes (peu de retours, ppM très variable) ne déclenchent pas de fausse alerte.

    Entrées
        - ``returns`` : ``return_date``, ``by``, ``quantity`` (optionnelle, 1 par ligne sinon).
        - ``sales`` (``period``, ``by``, ``quantity``) ou ``production`` (``prod_date``, ``by``, ``quantity``).

    Sortie (``table``, une ligne par groupe, triée par sigma décroissant)
        ``by``, ``volume``, ``returns``, ``ppm``, ``expected`` (retours attendus au ppM moyen), ``sigma``
        (écart signé), ``p_value`` (trop de retours), ``lower_95`` / ``upper_95`` / ``lower_998`` / ``upper_998``
        (limites en ppM pour ce volume), ``status`` (« au-dessus 99,8 % », « au-dessus 95 % », « dans la norme »,
        « en dessous »).
        ``value`` = nombre de groupes au-dessus de la limite 99,8 %. ``meta`` : ``mean_ppm``, ``outliers``, ``headline``.

    Simulation (``improve`` + ``improvement_pct``) : les éléments choisis ont X % de retours en moins sur la
    fenêtre ; ppM moyen, limites et statuts sont recalculés. Colonnes ``improved``, ``ppm_before``,
    ``status_before`` ; le graphe montre l'ancienne position et une flèche vers la nouvelle.

    ``highlight`` : élément(s) mis en évidence sur le graphe (point jaune cerclé de noir, avec son nom), par exemple le
    CAI analysé ; aussi possible au tracé : ``res.plot(highlight="123456")``.
    """
    exp, used = _exposure_auto(exposure, sales, production, [by], "funnel")
    for name, df in (("returns", returns), (used, exp)):
        if by not in df.columns:
            raise KeyError(f"funnel : colonne '{by}' absente de {name}.")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end = ref_month(ref)
    r = _window(returns.dropna(subset=["return_date"]), "return_date", end, months)
    e = _window(exp, "_date", end, months)

    # 1) retours et volume par groupe sur la fenêtre
    t = pd.concat([r.assign(_q=qty(r)).groupby(by)["_q"].sum().rename("returns"),
                   e.groupby(by)["_qty"].sum().rename("volume")], axis=1).fillna(0.0)
    t = t[t["volume"] > max(min_volume, 0)].copy()
    warnings = []
    if t.empty:
        return KPIResult("funnel", pd.DataFrame(), None, "groupes", "Funnel plot", "", dict(by=by),
                         meta={"headline": "Aucun groupe avec du volume sur la fenêtre."},
                         warnings=["Aucun groupe avec du volume sur la fenêtre."])
    def placer(t):
        # 2) ppM moyen de la population et retours attendus pour chaque volume
        t = t.copy()
        pbar = t["returns"].sum() / t["volume"].sum()
        t["ppm"] = t["returns"] / t["volume"] * 1e6
        t["expected"] = t["volume"] * pbar
        # 3) écart exact (Poisson) et limites de contrôle propres à chaque volume
        t["p_value"], _ = poisson_excess(t["returns"], t["expected"])
        t["sigma"] = poisson_signed_sigma(t["returns"], t["expected"])
        for q, col in ((0.025, "lower_95"), (0.975, "upper_95"), (0.001, "lower_998"), (0.999, "upper_998")):
            t[col] = poisson.ppf(q, t["expected"]) / t["volume"] * 1e6
        t["status"] = np.select([t["p_value"] < 0.001, t["p_value"] < 0.025, t["sigma"] < -2],
                                ["au-dessus 99,8 %", "au-dessus 95 %", "en dessous"], "dans la norme")
        return t, pbar

    sim = lire_amelioration(improve, improvement_pct)
    avant, pbar_avant = placer(t)
    simulation = None
    if sim:
        cles = pd.Series(t.index.astype(str).str.strip(), index=t.index)
        trouves = [k for k in sim if (cles == k).any()]
        absents = [k for k in sim if k not in trouves]
        if absents:
            warnings.append(f"Simulation : {', '.join(absents)} absent(s) de la colonne {by} (ou sans volume).")
        if trouves:
            t = t.assign(returns=t["returns"] * cles.map(lambda k: 1 - sim.get(k, 0) / 100))
            simulation = trouves
    t, pbar = placer(t)
    t["improved"] = t.index.astype(str).str.strip().isin(simulation or [])
    t["ppm_before"] = avant["ppm"]
    t["status_before"] = avant["status"]
    t = t.reset_index().rename(columns={"index": by}).sort_values("sigma", ascending=False).reset_index(drop=True)
    cols = [by, "volume", "returns", "ppm", "expected", "sigma", "p_value", "lower_95", "upper_95", "lower_998",
            "upper_998", "status"]
    t = t[cols + (["improved", "ppm_before", "status_before"] if simulation else [])]

    out = t[t["status"] == "au-dessus 99,8 %"]
    if len(out):
        top = ", ".join(f"{g} ({fr(p, 0)} ppM, {fr(s)}σ)" for g, p, s in out[[by, "ppm", "sigma"]].head(3).values)
        head = (f"{len(out)} {by} sur {len(t)} au-dessus de la limite 99,8 % (ppM moyen {fr(pbar * 1e6, 0)}) : "
                f"{top}{'…' if len(out) > 3 else ''}.")
    else:
        head = f"Aucun {by} au-dessus de la limite 99,8 % (ppM moyen {fr(pbar * 1e6, 0)}, {len(t)} groupes)."
    meta = {"mean_ppm": pbar * 1e6, "outliers": out[by].tolist(), "headline": head}
    params = dict(by=by, ref_quarter=str(ref), months=months, exposure=used)
    if simulation:
        lignes = t[t["improved"]]
        meta["simulation"] = {
            "elements": [{by: r[by], "improvement_pct": sim[str(r[by]).strip()], "ppm_before": r["ppm_before"],
                          "ppm": r["ppm"], "status_before": r["status_before"], "status": r["status"]}
                         for _, r in lignes.iterrows()],
            "mean_ppm_before": pbar_avant * 1e6,
            "headline": "Simulation — " + " · ".join(
                f"{r[by]} (−{fr(sim[str(r[by]).strip()], 0)} %) : {fr(r['ppm_before'], 0)} → {fr(r['ppm'], 0)} ppM, "
                f"{r['status_before']} → {r['status']}" for _, r in lignes.iterrows()) + "."}
        meta["headline"] = head + " " + meta["simulation"]["headline"]
        params.update(improve=improve, improvement_pct=improvement_pct)
    return KPIResult(
        "funnel", t, float(len(out)), "groupes", f"Funnel plot par {by} — {window_label(end, months)}", "",
        params, meta=meta,
        plot_defaults={"kind": "funnel", "by": by, "mean_ppm": pbar * 1e6, "simulation": bool(simulation),
                       "highlight": highlight},
        warnings=warnings)


# =========================================================================== 2. effet mix / effet taux
@kpi(
    "mix_rate",
    label="Effet mix / effet taux (pourquoi le ppM a bougé)",
    description="Décompose l'évolution du ppM global entre deux fenêtres de 12 mois en effet mix (la répartition "
                "des ventes a changé vers des segments plus ou moins retournés), effets taux par segment (le ppM "
                "d'un segment a changé) et interaction. Avec une colonne propre aux retours (ex. root_cause), "
                "donne la contribution de chaque valeur à l'évolution du ppM.",
    requires=("returns",), optional=("sales", "production"), category=CATEGORY,
    params={
        "by": {"type": ["string", "null"], "default": None,
               "description": "Colonne des segments, obligatoire. Présente aussi dans le dénominateur (ex. "
                              "'reference', 'pcp') : effet mix + effet taux. Seulement dans les retours (ex. "
                              "'root_cause') : contribution de chaque valeur à l'évolution du ppM."},
        "ref_quarter": REF_QUARTER, "months": MONTHS,
        "exposure": {"type": "string", "enum": ["auto", "sales", "production"], "default": "auto"},
        "rate": {"type": "string", "enum": ["ppm", "iqle"], "default": "ppm",
                 "description": "'ppm' : retours ÷ volume des mêmes mois. 'iqle' : retours ÷ moyenne des volumes des "
                                "3 dernières fenêtres (définition de l'IQLE / IQLP), comme la KPI iqle."},
        "as_of": AS_OF,
    },
)
def mix_rate(returns, sales=None, production=None, by=None, ref_quarter=None, months=12, exposure="auto",
             as_of=None, rate: str = "ppm") -> KPIResult:
    """Effet mix / effet taux : le ppM monte-t-il parce qu'on vend plus de produits à risque, ou parce que des
    produits se dégradent ?

    Ce que le KPI regarde
        ppM global = Σ poids du segment × ppM du segment. Entre la période 0 (les ``months`` mois précédents) et la
        période 1 (les ``months`` mois finissant à ``ref_quarter``) :

        - effet mix = Σ (poids₁ − poids₀) × ppM₀ : changement de répartition des volumes ;
        - effet taux du segment = poids₀ × (ppM₁ − ppM₀) : dégradation ou amélioration du segment ;
        - interaction = Σ (poids₁ − poids₀) × (ppM₁ − ppM₀).

        La somme des effets est exactement l'écart de ppM global. Un segment nouveau (ou disparu) est compté en
        effet mix uniquement. ``sigma`` indique si l'évolution du ppM du segment est significative.

        ``rate="iqle"`` : le volume d'une période est la **moyenne des volumes des 3 dernières fenêtres** de
        ``months`` mois (définition de l'IQLE / IQLP de :func:`iqle`) : les barres de début et de fin valent alors
        l'IQLE du périmètre, et chaque effet taux est l'évolution de l'IQLE d'un segment. Il faut 3 fenêtres
        d'historique de volumes avant chaque période.

        Colonne présente dans les retours seulement (cause, code défaut, pays de retour…) : il n'y a pas de volume
        par valeur, donc pas d'effet mix. ppM global = Σ ppM de chaque valeur (retours de la valeur ÷ volume
        total) et l'effet taux de la valeur est sa contribution à l'écart : ppM₁ − ppM₀ de la valeur
        (``meta["mode"] = "contribution"``).

    Entrées
        - ``returns`` : ``return_date``, ``by``, ``quantity``.
        - ``sales`` (``period``, ``by``, ``quantity``) ou ``production`` (``prod_date``, ``by``, ``quantity``).

    Sortie (``table``, une ligne par segment, triée par effet taux décroissant)
        ``by``, ``exposure_0``, ``returns_0``, ``ppm_0``, ``exposure_1``, ``returns_1``, ``ppm_1``, ``weight_0``,
        ``weight_1``, ``mix_effect``, ``rate_effect``, ``interaction``, ``sigma`` (évolution du ppM du segment,
        signée). ``value`` = écart de ppM global (période 1 − période 0). ``meta`` : ``ppm_0``, ``ppm_1``,
        ``mix_effect``, ``rate_effect``, ``interaction``, ``period_0``, ``period_1``, ``headline``.
    """
    if not by:
        raise ValueError("mix_rate : 'by' est obligatoire : la colonne des segments (ex. by='reference' ou by='pcp').")
    if rate not in ("ppm", "iqle"):
        raise ValueError("mix_rate : rate doit valoir 'ppm' ou 'iqle'.")
    if by not in returns.columns:
        raise KeyError(f"mix_rate : colonne '{by}' absente de returns.")
    vol_ok = [t for t in (sales, production) if t is not None and by in t.columns]
    contribution = not vol_ok       # by n'existe que dans les retours (ex. root_cause) : pas de volume par valeur
    exp, used = _exposure_auto(exposure, sales, production, [] if contribution else [by], "mix_rate")
    if not contribution and by not in exp.columns:
        raise KeyError(f"mix_rate : colonne '{by}' absente de {used}.")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end1 = ref_month(ref)
    end0 = end1 - months
    r = returns.dropna(subset=["return_date"])
    if contribution:   # valeur vide comptée à part : la somme des contributions = ppM global exact
        r = r.assign(**{by: r[by].astype(object).where(r[by].notna(), "(non renseigné)")})

    nom = ("IQLP" if used == "production" else "IQLE") if rate == "iqle" else "ppM"
    n_fen = 3 if rate == "iqle" else 1          # IQLE : moyenne des volumes des 3 dernières fenêtres

    def volume(end, grouped: bool):
        """Volume d'une période : la fenêtre finissant à ``end`` (ppM) ou la moyenne des 3 dernières (IQLE)."""
        parts = []
        for j in range(n_fen):
            ee = _window(exp, "_date", end - j * months, months)
            parts.append(ee.groupby(by)["_qty"].sum() if grouped else pd.Series([float(ee["_qty"].sum())]))
        tot = pd.concat(parts, axis=1).fillna(0.0).sum(axis=1) / n_fen
        return tot if grouped else float(tot.iloc[0])

    def per_segment(end, k):
        rr = _window(r, "return_date", end, months)
        ret_k = rr.assign(_q=qty(rr)).groupby(by)["_q"].sum().rename(f"returns_{k}")
        if contribution:   # chaque valeur est rapportée au volume total de la période
            vol = pd.Series(volume(end, False), index=ret_k.index, name=f"exposure_{k}")
            return pd.concat([vol, ret_k], axis=1)
        return pd.concat([volume(end, True).rename(f"exposure_{k}"), ret_k], axis=1)

    t = pd.concat([per_segment(end0, 0), per_segment(end1, 1)], axis=1)
    if contribution:
        t["exposure_0"], t["exposure_1"] = volume(end0, False), volume(end1, False)
    t = t.fillna(0.0)
    t = t[(t["exposure_0"] > 0) | (t["exposure_1"] > 0)].copy()
    if t.empty or t["exposure_0"].sum() == 0 or t["exposure_1"].sum() == 0:
        raise ValueError("mix_rate : pas de volume sur l'une des deux périodes "
                         f"({window_label(end0, months)} / {window_label(end1, months)}).")
    with np.errstate(divide="ignore", invalid="ignore"):
        t["ppm_0"] = np.where(t["exposure_0"] > 0, t["returns_0"] / t["exposure_0"] * 1e6, np.nan)
        t["ppm_1"] = np.where(t["exposure_1"] > 0, t["returns_1"] / t["exposure_1"] * 1e6, np.nan)
    if contribution:
        # pas de volume par valeur : ppM global = Σ ppM des valeurs ; tout l'écart est de l'« effet taux »
        t["weight_0"], t["weight_1"] = 1.0, 1.0
        r0, r1 = t["ppm_0"], t["ppm_1"]
        t["mix_effect"], t["rate_effect"], t["interaction"] = 0.0, r1 - r0, 0.0
    else:
        t["weight_0"] = t["exposure_0"] / t["exposure_0"].sum()
        t["weight_1"] = t["exposure_1"] / t["exposure_1"].sum()
        # segment nouveau (ou disparu) : on prend le ppM de l'autre période -> tout l'effet passe en mix
        r0 = t["ppm_0"].fillna(t["ppm_1"])
        r1 = t["ppm_1"].fillna(t["ppm_0"])
        t["mix_effect"] = (t["weight_1"] - t["weight_0"]) * r0
        t["rate_effect"] = t["weight_0"] * (r1 - r0)
        t["interaction"] = (t["weight_1"] - t["weight_0"]) * (r1 - r0)
    # significativité de l'évolution du ppM de chaque segment (signée : + dégradation, − amélioration)
    _, _, up = rate_test(t["returns_1"], t["exposure_1"], t["returns_0"], t["exposure_0"])
    _, _, down = rate_test(t["returns_0"], t["exposure_0"], t["returns_1"], t["exposure_1"])
    t["sigma"] = np.where(r1 >= r0, up, -down)
    t = t.reset_index().rename(columns={"index": by}).sort_values("rate_effect", ascending=False)
    t = t.reset_index(drop=True)

    if contribution:
        p0, p1 = float(t["ppm_0"].sum()), float(t["ppm_1"].sum())
    else:
        p0 = t["returns_0"].sum() / t["exposure_0"].sum() * 1e6
        p1 = t["returns_1"].sum() / t["exposure_1"].sum() * 1e6
    mix, rate, inter = t["mix_effect"].sum(), t["rate_effect"].sum(), t["interaction"].sum()
    main = t.iloc[(t["rate_effect"].abs()).argmax()]
    if contribution:
        head = (f"{nom} global {fr(p0)} → {fr(p1)} ({'+' if p1 >= p0 else ''}{fr(p1 - p0)}) : contribution la plus "
                f"forte {main[by]} ({'+' if main['rate_effect'] >= 0 else ''}{fr(main['rate_effect'])} ppM, "
                f"{fr(main['sigma'])}σ). {by} n'existe que dans les retours : pas d'effet mix, chaque valeur "
                "est rapportée au volume total.")
    else:
        head = (f"{nom} global {fr(p0)} → {fr(p1)} ({'+' if p1 >= p0 else ''}{fr(p1 - p0)}) : effet taux "
                f"{'+' if rate >= 0 else ''}{fr(rate)} (surtout {main[by]} {'+' if main['rate_effect'] >= 0 else ''}"
                f"{fr(main['rate_effect'])}, {fr(main['sigma'])}σ), effet mix {'+' if mix >= 0 else ''}{fr(mix)}, "
                f"interaction {'+' if inter >= 0 else ''}{fr(inter)}.")
    return KPIResult(
        "mix_rate", t, float(p1 - p0), "ppM",
        f"{f'Contribution à l’évolution du {nom}' if contribution else f'Effet mix / effet taux ({nom})'} par {by} — "
        f"{window_label(end1, months)} contre {window_label(end0, months)}", "",
        dict(by=by, ref_quarter=str(ref), months=months, exposure=used, rate=rate),
        meta={"mode": "contribution" if contribution else "mix_rate", "rate_label": nom, "ppm_0": p0, "ppm_1": p1, "mix_effect": mix, "rate_effect": rate, "interaction": inter,
              "period_0": window_label(end0, months), "period_1": window_label(end1, months), "headline": head},
        plot_defaults={"kind": "waterfall", "by": by, "ppm_0": p0, "ppm_1": p1, "rate_label": nom,
                       "mode": "contribution" if contribution else "mix_rate"})


# =========================================================================== 3. rupture de production
@kpi(
    "production_changepoint",
    label="Rupture de production (à partir de quand le taux a changé)",
    description="Calcule, pour chaque mois de fabrication, le ppM des retours survenus dans les N premiers mois "
                "d'âge (même âge pour tous les mois, donc comparables), puis cherche le mois où le niveau change "
                "le plus nettement (rupture unique, test du rapport de vraisemblance).",
    requires=("returns",), optional=("production", "sales"), category=CATEGORY,
    params={
        "ref_quarter": REF_QUARTER,
        "exposure": {"type": "string", "enum": ["production", "sales"], "default": "production"},
        "age_quarters": {"type": "integer", "default": 2,
                       "description": "Âge (trimestres depuis la fabrication) auquel on compare les mois de fabrication."},
        "min_segment": {"type": "integer", "default": 3, "description": "Nombre minimum de mois de chaque côté."},
        "alpha": {"type": "number", "default": 0.01},
        "as_of": AS_OF,
    },
)
def production_changepoint(returns, production=None, sales=None, ref_quarter=None, exposure="production",
                           age_quarters=2, min_segment=3, alpha=0.01, as_of=None) -> KPIResult:
    """Rupture de production : à partir de quel mois de fabrication le taux de retour a-t-il changé ?

    Ce que le KPI regarde
        Pour chaque mois de fabrication m : retours dont l'âge (mois de retour − mois de fabrication) est inférieur
        à ``age_quarters`` trimestres (comptés en mois : 3 × age_quarters), rapportés au volume fabriqué ce mois-là.
        Seuls les mois qui ont déjà cet âge
        de recul à ``ref_quarter`` sont gardés : tous les points sont mesurés au même âge.
        On teste ensuite chaque date de coupure possible : deux niveaux constants (avant / après) contre un seul.
        La meilleure coupure est retenue si le gain de vraisemblance est significatif (p-value corrigée pour le
        nombre de coupures testées). La date trouvée sert à chercher la cause côté usine (mélange, machine,
        fournisseur…).

    Entrées
        - ``returns`` : ``return_date``, ``prod_date``, ``quantity``.
        - ``production`` (``prod_date``, ``quantity``) ou ``sales`` (``period``, ``quantity``) selon ``exposure``.

    Sortie (``table``, une ligne par mois de fabrication)
        ``month`` (1er jour du mois), ``exposure``, ``returns``, ``ppm``, ``segment`` (« avant » / « après » ou vide
        sans rupture), ``fitted_ppm`` (niveau du segment). ``value`` = rapport après / avant (None sans rupture).
        ``meta`` : ``detected``, ``change_month`` (AAAA-MM), ``ppm_before``, ``ppm_after``, ``ratio``, ``p_value``,
        ``sigma``, ``direction`` (« hausse » / « baisse »), ``headline``.
    """
    age_months = int(age_quarters) * 3      # mois de fabrication : on travaille en mois en interne
    if "prod_date" not in returns.columns:
        raise KeyError("production_changepoint : colonne 'prod_date' requise dans returns.")
    exp, _ = _exposure_frame(exposure, sales, production, "production_changepoint")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end = ref_month(ref)
    last_cohort = end - age_months + 1           # dernier mois de fabrication ayant age_months mois de recul

    r = returns.dropna(subset=["return_date", "prod_date"])
    pm, rm = month_index(r["prod_date"]), month_index(r["return_date"])
    age = rm - pm
    keep = (age >= 0) & (age < age_months) & (rm <= end)
    ret = r[keep].assign(_q=qty(r[keep]), _m=pm[keep]).groupby("_m")["_q"].sum()
    vol = exp.assign(_m=month_index(exp["_date"])).groupby("_m")["_qty"].sum()
    t = pd.concat([vol.rename("exposure"), ret.rename("returns")], axis=1).fillna(0.0)
    t = t[(t.index <= last_cohort) & (t["exposure"] > 0)].sort_index()
    t["ppm"] = t["returns"] / t["exposure"] * 1e6
    t.index = [month_start(i) for i in t.index]
    t = t.rename_axis("month").reset_index()
    t["segment"], t["fitted_ppm"] = "", t["returns"].sum() / max(t["exposure"].sum(), 1) * 1e6

    meta = {"detected": False, "change_month": None, "ppm_before": None, "ppm_after": None, "ratio": None,
            "p_value": None, "sigma": None, "direction": None}
    warnings = []
    n = len(t)
    if n < 2 * min_segment:
        warnings.append(f"Trop peu de mois de fabrication mûrs ({n}) pour chercher une rupture "
                        f"(minimum {2 * min_segment}).")
    else:
        x, y = t["exposure"].to_numpy(), t["returns"].to_numpy()

        def loglik(yy, xx):
            lam = yy.sum() / xx.sum() if xx.sum() > 0 else 0.0
            mu = np.maximum(xx * lam, 1e-12)
            return float(poisson.logpmf(yy, mu).sum())

        ll0 = loglik(y, x)
        best, best_ll = None, -np.inf
        for k in range(min_segment, n - min_segment + 1):        # coupure entre k-1 et k
            ll = loglik(y[:k], x[:k]) + loglik(y[k:], x[k:])
            if ll > best_ll:
                best, best_ll = k, ll
        lr = max(0.0, 2 * (best_ll - ll0))
        n_cuts = n - 2 * min_segment + 1
        p = float(min(1.0, chi2.sf(lr, 1) * n_cuts))             # correction de Bonferroni sur les coupures testées
        p1 = y[:best].sum() / x[:best].sum() * 1e6
        p2 = y[best:].sum() / x[best:].sum() * 1e6
        meta.update(p_value=p, sigma=sigma_from_p(p), ppm_before=p1, ppm_after=p2,
                    ratio=(p2 / p1) if p1 > 0 else None)
        if p < alpha:
            meta.update(detected=True, change_month=f"{t['month'].iloc[best]:%Y-%m}",
                        direction="hausse" if p2 >= p1 else "baisse")
            t.loc[: best - 1, "segment"], t.loc[best:, "segment"] = "avant", "après"
            t.loc[: best - 1, "fitted_ppm"], t.loc[best:, "fitted_ppm"] = p1, p2

    if meta["detected"]:
        head = (f"Rupture détectée à partir de la fabrication de {t['month'].iloc[best]:%m/%Y} : "
                f"{fr(meta['ppm_before'], 0)} → {fr(meta['ppm_after'], 0)} ppM à {age_quarters} trimestres d'âge "
                f"(×{fr(meta['ratio'])}, {fr(meta['sigma'])}σ).")
    else:
        head = f"Pas de rupture nette du taux de retour à {age_quarters} trimestres d'âge selon le mois de fabrication."
    meta["headline"] = head
    return KPIResult(
        "production_changepoint", t, meta["ratio"] if meta["detected"] else None, "×",
        f"Rupture de production — ppM à {age_quarters} trimestres d'âge par mois de fabrication", "",
        dict(ref_quarter=str(ref), exposure=exposure, age_quarters=age_quarters, min_segment=min_segment, alpha=alpha),
        meta=meta, plot_defaults={"kind": "changepoint", "age_quarters": age_quarters}, warnings=warnings)


def seasonal_index(values, month_num, counts=None, exclude_last: int = 12) -> pd.Series:
    """Indice saisonnier mensuel (12 valeurs, moyenne 1) par la méthode du rapport à la moyenne mobile.

    ``values`` : série mensuelle continue (retours ou ppM) ; ``month_num`` : mois calendaire (1-12) de chaque valeur ;
    ``counts`` (optionnel) : nombre de retours de chaque mois, pour mesurer le bruit.
    1. Rapport de chaque valeur à sa moyenne mobile centrée 2×12 (qui retire la tendance), moyenné par mois
       calendaire, hors ``exclude_last`` derniers mois s'il y a au moins 36 mois (pour ne pas absorber une anomalie
       récente). Mois sans estimation : 1. Moins de 24 mois : indice 1 partout.
    2. Avec ``counts`` : l'indice est rétréci vers 1 selon la part de bruit (Poisson : variance d'un rapport ≈ 1 /
       retours du mois). Une saison nette est gardée entière ; une « saison » qui n'est que du bruit (peu de
       retours) est ramenée vers 1 et ne crée pas de fausses alertes.
    """
    v = np.asarray(values, dtype=float)
    mn = np.asarray(month_num)
    if len(v) < 24:
        return pd.Series(1.0, index=range(1, 13))
    w = np.r_[0.5, np.ones(11), 0.5] / 12
    ma = np.full(len(v), np.nan)
    ma[6:len(v) - 6] = np.convolve(v, w, mode="valid")
    hist = len(v) - exclude_last if len(v) >= 36 else len(v)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = pd.Series(v / ma).iloc[:hist]
    grp = ratio.groupby(mn[:hist])
    idx = grp.mean().reindex(range(1, 13)).fillna(1.0)
    idx = idx / idx.mean()
    if counts is not None:
        c = pd.Series(np.asarray(counts, dtype=float)).iloc[:hist]
        with np.errstate(divide="ignore"):
            noise_each = (1.0 / c.where(c > 0)).groupby(mn[:hist]).mean() / grp.count()
        noise = float(np.nanmean(noise_each.reindex(range(1, 13))))
        total = float(np.var(idx.to_numpy()))
        weight = 0.0 if total <= 0 else min(1.0, max(0.0, (total - noise) / total))
        idx = 1 + weight * (idx - 1)
    return idx


# =========================================================================== 4. CUSUM
@kpi(
    "cusum",
    label="Détection précoce CUSUM",
    description="Cumule mois après mois les retours en excès par rapport au taux de référence. Une dérive lente, "
                "invisible mois par mois, fait monter la statistique jusqu'au seuil : l'alerte tombe bien avant "
                "qu'un mois isolé ne dépasse un seuil fixe.",
    requires=("returns",), optional=("sales", "production"), category=CATEGORY,
    params={
        "by": {"type": ["string", "null"], "default": None, "description": "Un CUSUM par groupe (optionnel)."},
        "ref_quarter": REF_QUARTER,
        "exposure": {"type": "string", "enum": ["sales", "production"], "default": "sales"},
        "reference_ppm": {"type": ["number", "null"], "default": None,
                          "description": "Taux de référence (ex. ppM de la famille). Défaut : les premiers mois."},
        "baseline_months": {"type": "integer", "default": 12,
                            "description": "Mois servant de référence quand reference_ppm n'est pas donné."},
        "shift": {"type": "number", "default": 1.5, "description": "Hausse que l'on veut détecter (×1,5 = +50 %)."},
        "threshold": {"type": ["number", "string"], "default": "auto",
                      "description": "Seuil d'alerte de la statistique CUSUM ; 'auto' : calibré par simulation pour "
                                     "un risque de fausse alerte de false_alarm sur toute la série."},
        "false_alarm": {"type": "number", "default": 0.05,
                        "description": "Risque de fausse alerte sur toute la série (seuil 'auto')."},
        "seasonal": {"type": "boolean", "default": True,
                     "description": "Tenir compte de la saison (dès 24 mois d'historique) : le pic d'hiver habituel "
                                    "ne déclenche pas d'alerte."},
        "as_of": AS_OF,
    },
)
def cusum(returns, sales=None, production=None, by=None, ref_quarter=None, exposure="sales", reference_ppm=None,
          baseline_months=12, shift=1.5, threshold="auto", false_alarm=0.05, seasonal=True,
          as_of=None) -> KPIResult:
    """CUSUM de Poisson : une hausse durable du taux de retour est-elle en train de commencer ?

    Ce que le KPI regarde
        Chaque mois : retours observés x et retours attendus μ₀ = volume × taux de référence. La statistique
        S = max(0, S_précédent + x − k) cumule l'excès au-delà de k = μ₀ × (shift − 1) / ln(shift), la valeur qui
        sépare au mieux « taux normal » et « taux × shift ». Elle reste près de 0 tant que tout va bien et monte
        régulièrement en cas de dérive. Alerte dès que S dépasse ``threshold``.
        Seuil ``"auto"`` (défaut) : le bon seuil dépend du volume (5 retours attendus par mois ou 500 ne se comportent
        pas pareil) et de la variabilité réelle des retours (saison, mois exceptionnels). On simule 2 000 séries sans
        dérive avec les mêmes volumes mensuels et la même variabilité que les mois de référence : bruit de Poisson +
        surdispersion estimée (Var = μ + alpha × μ², loi binomiale négative ; Poisson seul s'il y a moins de 6 mois),
        puis on prend le seuil que seules ``false_alarm`` (5 %) d'entre elles dépassent : le risque de fausse alerte
        sur toute la série est maîtrisé.
        Taux de référence : ``reference_ppm`` (par exemple celui de la famille, pour comparer un CAI à sa famille),
        sinon le ppM des ``baseline_months`` premiers mois (la surveillance démarre après). La série commence au
        premier mois qui a des retours.
        Saison (``seasonal=True``, dès 24 mois continus) : l'attendu de chaque mois est multiplié par l'indice
        saisonnier du mois (voir :func:`seasonal_index`). Sans cela, l'hiver (plusieurs mois hauts d'affilée)
        déclencherait une fausse alerte chaque année.
        Le volume doit être continu d'un mois à l'autre : utiliser les ventes. Une production par lots ou par
        campagnes laisse des mois sans volume, et le rapport retours du mois / volume du mois n'a plus de sens.

    Entrées
        - ``returns`` : ``return_date``, ``quantity`` (+ ``by`` si un CUSUM par groupe).
        - ``sales`` (``period``, ``quantity``) ou ``production`` (``prod_date``, ``quantity``) (+ ``by``).

    Sortie (``table``, une ligne par mois et par groupe)
        [``by``], ``month``, ``exposure``, ``returns``, ``ppm``, ``reference_ppm``, ``seasonal_index``, ``expected``
        (volume × taux de référence × indice saisonnier), ``monitored``
        (mois surveillé), ``cusum``, ``threshold`` (seuil retenu), ``alarm`` (S > seuil). ``value`` = nombre de
        groupes en alerte (alerte déclenchée au cours des 6 derniers mois).
        ``meta`` : ``alarms`` (par groupe : première alerte, ``in_alarm`` = alerte dans les 6 derniers mois,
        valeur finale, seuil),
        ``threshold``, ``headline``.
    """
    if shift <= 1:
        raise ValueError("cusum : shift doit être > 1 (ex. 1.5 pour détecter +50 %).")
    exp, _ = _exposure_frame(exposure, sales, production, "cusum")
    groups = as_list(by)
    for name, df in (("returns", returns), (exposure, exp)):
        missing = [c for c in groups if c not in df.columns]
        if missing:
            raise KeyError(f"cusum : colonne(s) {missing} absente(s) de {name}.")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end = ref_month(ref)
    r = returns.dropna(subset=["return_date"])
    ret = r.assign(_q=qty(r), _m=month_index(r["return_date"])).groupby(groups + ["_m"])["_q"].sum()
    vol = exp.assign(_m=month_index(exp["_date"])).groupby(groups + ["_m"])["_qty"].sum()
    base = pd.concat([vol.rename("exposure"), ret.rename("returns")], axis=1).fillna(0.0).reset_index()
    base = base[(base["_m"] <= end) & (base["exposure"] > 0)]

    rows, alarms, warnings = [], [], []
    k_log = np.log(shift)
    for key, g in (base.groupby(groups) if groups else [((), base)]):
        g = g.sort_values("_m").copy()
        # la série démarre au premier mois avec des retours (avant : extraction incomplète, pas un vrai zéro)
        if (g["returns"] > 0).any():
            g = g[g["_m"] >= g.loc[g["returns"] > 0, "_m"].min()]
        # saison : sans elle, plusieurs mois d'hiver consécutifs au-dessus de la moyenne cumulent un excès et
        # déclenchent une fausse alerte chaque année. L'attendu de chaque mois est multiplié par l'indice du mois.
        mn = pd.Series([month_start(m).month for m in g["_m"]], index=g.index)
        full = len(g) >= 24 and (g["_m"].diff().dropna() == 1).all()       # série mensuelle continue
        if seasonal and full:
            idx = seasonal_index((g["returns"] / g["exposure"]).to_numpy(), mn.to_numpy(), g["returns"].to_numpy())
        else:
            idx = pd.Series(1.0, index=range(1, 13))
        season = mn.map(idx).to_numpy(float)
        if reference_ppm is not None:
            p0, start = reference_ppm / 1e6, 0
        else:
            b = g.head(baseline_months)
            if len(b) < 3 or b["exposure"].sum() == 0:
                warnings.append(f"Groupe {key} : historique trop court pour fixer un taux de référence.")
                continue
            p0 = b["returns"].sum() / (b["exposure"].to_numpy() * season[:len(b)]).sum()
            start = len(b)
        mu0 = g["exposure"].to_numpy() * p0 * season
        k = mu0 * (shift - 1) / k_log                            # valeur de référence de Page pour Poisson

        def path_of(x):
            s, out = np.zeros(x.shape[:-1]), np.zeros(x.shape)
            for i in range(x.shape[-1]):
                s = np.maximum(0.0, s + x[..., i] - k[i]) if i >= start else s * 0
                out[..., i] = s
            return out

        x_obs = g["returns"].to_numpy(float)
        path = path_of(x_obs[None, :])[0]
        if threshold == "auto":
            # calibration par simulation de séries SANS dérive (2 000 séries, mêmes volumes mensuels).
            # Variabilité : bruit de Poisson + surdispersion « alpha » estimée sur les mois de référence (méthode des
            # moments : Var = μ + alpha × μ²), qui capte saison et mois exceptionnels. alpha = 0 : Poisson pur.
            rng_sim = np.random.default_rng(0)
            base_n = start if start > 0 else min(baseline_months, len(g))
            xb = x_obs[:base_n]
            mb = mu0[:base_n] * (xb.sum() / mu0[:base_n].sum() if mu0[:base_n].sum() > 0 else 1.0)
            alpha = 0.0
            if base_n >= 6 and (mb ** 2).sum() > 0:
                alpha = max(0.0, float((((xb - mb) ** 2 - mb).sum()) / (mb ** 2).sum()))
            if alpha > 0:
                gam = rng_sim.gamma(1 / alpha, alpha, size=(2000, len(mu0)))
                sims = rng_sim.poisson(mu0 * gam).astype(float)
            else:
                sims = rng_sim.poisson(mu0, size=(2000, len(mu0))).astype(float)
            h = max(float(np.quantile(path_of(sims).max(axis=1), 1 - false_alarm)), 1.0)
        else:
            h = float(threshold)
        g["ppm"] = g["returns"] / g["exposure"] * 1e6
        g["reference_ppm"] = p0 * 1e6
        g["seasonal_index"] = season
        g["expected"] = mu0
        g["monitored"] = np.arange(len(g)) >= start
        g["cusum"] = path
        g["threshold"] = h
        g["alarm"] = g["cusum"] > h
        first = g.loc[g["alarm"], "_m"].min() if g["alarm"].any() else None
        recent = bool(g.loc[g["_m"] > end - 6, "alarm"].any())     # alerte déclenchée dans les 6 derniers mois
        alarms.append({"group": key if not isinstance(key, tuple) or len(key) != 1 else key[0],
                       "first_alarm": f"{month_start(first):%Y-%m}" if first is not None else None,
                       "in_alarm": recent, "cusum_last": float(g["cusum"].iloc[-1]),
                       "reference_ppm": p0 * 1e6, "threshold": h})
        rows.append(g)
    if not rows:
        return KPIResult("cusum", pd.DataFrame(), None, "groupes", "CUSUM", "", dict(by=by),
                         meta={"alarms": [], "headline": "CUSUM non calculable (historique trop court)."},
                         warnings=warnings)
    t = pd.concat(rows, ignore_index=True)
    t["month"] = [month_start(m) for m in t["_m"]]
    t = t[groups + ["month", "exposure", "returns", "ppm", "reference_ppm", "seasonal_index", "expected", "monitored",
                    "cusum", "threshold", "alarm"]]

    now = [a for a in alarms if a["in_alarm"]]
    if now:
        who = ", ".join(f"{a['group']} depuis {a['first_alarm'][5:]}/{a['first_alarm'][:4]}" if groups else
                        f"depuis {a['first_alarm'][5:]}/{a['first_alarm'][:4]}" for a in now[:4])
        head = (f"Alerte CUSUM {who} : le taux dépasse durablement la référence "
                f"({fr(now[0]['reference_ppm'], 0)} ppM)." if not groups else
                f"{len(now)} groupe(s) en alerte CUSUM : {who}.")
    else:
        head = "Pas d'alerte CUSUM : aucune dérive durable par rapport au taux de référence."
    return KPIResult(
        "cusum", t, float(len(now)), "groupes en alerte", f"CUSUM (détection d'une hausse ×{fr(shift)})", "",
        dict(by=by, ref_quarter=str(ref), exposure=exposure, reference_ppm=reference_ppm, shift=shift,
             threshold=threshold),
        meta={"alarms": alarms, "threshold": threshold, "headline": head},
        plot_defaults={"kind": "cusum", "by": groups[0] if groups else None},
        warnings=warnings)


# =========================================================================== 5. matrice d'anomalies
@kpi(
    "anomaly_matrix",
    label="Matrice d'anomalies (problème local CAI × zone)",
    description="Croise deux dimensions (par défaut CAI × marché) et compare les retours de chaque case à ce "
                "qu'on attendrait avec le niveau propre du CAI ET celui de la zone. Une zone qui retourne plus "
                "pour tous les CAI ne crée pas d'alerte ; un CAI qui ne dérive que dans une zone, si.",
    requires=("returns",), optional=("sales", "production"), category=CATEGORY,
    params={
        "rows": {"type": "string", "default": "reference"},
        "cols": {"type": "string", "default": "market"},
        "ref_quarter": REF_QUARTER, "months": MONTHS,
        "exposure": {"type": "string", "enum": ["auto", "sales", "production", "none"], "default": "auto",
                     "description": "Table de volumes par case ; 'none' ou colonnes absentes : retours seuls."},
        "top_rows": {"type": "integer", "default": 25, "description": "Lignes affichées (les plus retournées)."},
        "min_ratio": {"type": "number", "default": 1.5},
        "alpha": {"type": "number", "default": 0.01},
        "as_of": AS_OF,
    },
)
def anomaly_matrix(returns, sales=None, production=None, rows="reference", cols="market", ref_quarter=None,
                   months=12, exposure="auto", top_rows=25, min_ratio=1.5, alpha=0.01, as_of=None) -> KPIResult:
    """Matrice d'anomalies : un groupe (CAI…) retourne-t-il anormalement dans une zone précise ?

    Ce que le KPI regarde
        Retours de chaque case (ligne × colonne) sur la fenêtre, comparés aux retours attendus avec un modèle
        multiplicatif : attendu = volume de la case × niveau de la ligne × niveau de la colonne (ajustés pour
        retrouver les totaux de chaque ligne et de chaque colonne, sans les cases en fort excès qui sinon
        gonfleraient le niveau de leur ligne et de leur colonne). Sans volume par case (colonnes absentes des
        ventes / de la production, ou ``exposure="none"``), on compare la répartition des retours (indépendance).
        Une case est signalée si observé / attendu ≥ ``min_ratio``, si l'excès est significatif après correction
        pour le nombre de cases testées et s'il y a au moins 5 retours.

    Entrées
        - ``returns`` : ``return_date``, ``rows``, ``cols``, ``quantity``.
        - optionnel : ``sales`` ou ``production`` avec ``rows`` et ``cols`` pour le volume de chaque case.

    Sortie (``table``, une ligne par case ; lignes = les ``top_rows`` plus retournées + celles qui ont une case
    signalée)
        ``rows``, ``cols``, ``returns``, ``expected``, ``ratio``, ``sigma``, ``p_value``, ``flagged``.
        ``value`` = nombre de cases signalées. ``meta`` : ``flagged`` (liste), ``model`` (« volumes » ou
        « retours seuls »), ``headline``.
    """
    if rows == cols:
        raise ValueError("anomaly_matrix : rows et cols doivent être différentes.")
    for c in (rows, cols):
        if c not in returns.columns:
            raise KeyError(f"anomaly_matrix : colonne '{c}' absente de returns.")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end = ref_month(ref)
    r = _window(returns.dropna(subset=["return_date", rows, cols]), "return_date", end, months)
    O = r.assign(_q=qty(r).astype(float)).pivot_table(index=rows, columns=cols, values="_q", aggfunc="sum",
                                                       fill_value=0.0)
    warnings = []
    model = "retours seuls"
    B = pd.DataFrame(1.0, index=O.index, columns=O.columns)
    if exposure != "none" and (sales is not None or production is not None):
        exp, used = _exposure_auto(exposure, sales, production, [rows, cols], "anomaly_matrix")
        if rows in exp.columns and cols in exp.columns:
            e = _window(exp, "_date", end, months)
            B = e.assign(_qty=e["_qty"].astype(float)).pivot_table(index=rows, columns=cols, values="_qty",
                                                                  aggfunc="sum", fill_value=0.0)
            B = B.reindex(index=O.index, columns=O.columns).fillna(0.0)
            model = "volumes"
        else:
            warnings.append(f"Pas de volume par {rows} × {cols} : comparaison de la répartition des retours seuls.")
    # ajustement itératif (IPF) : attendu = base × a(ligne) × b(colonne), ajusté sur les totaux observés.
    # Une case en fort excès gonfle le niveau de sa ligne et de sa colonne, ce qui dilue son propre écart : les cases
    # significativement en excès sont retirées de l'ajustement et on recommence, jusqu'à stabilité.
    o, b = O.to_numpy(float), B.to_numpy(float)
    n_cells = max(int((b > 0).sum()), 1)

    def fit(mask):
        oo, bb = np.where(mask, 0.0, o), np.where(mask, 0.0, b)
        a_i, b_j = np.ones(o.shape[0]), np.ones(o.shape[1])
        for _ in range(100):
            a_i = oo.sum(1) / np.maximum((bb * b_j).sum(1), 1e-12)
            b_j = oo.sum(0) / np.maximum((bb * a_i[:, None]).sum(0), 1e-12)
        e = b * a_i[:, None] * b_j
        e[b == 0] = np.nan                                   # case sans volume : pas évaluable
        return e

    excluded = np.zeros(o.shape, bool)
    for _ in range(5):
        E = fit(excluded)
        p_cell, _ = poisson_excess(o, E)
        new_excl = (np.nan_to_num(p_cell, nan=1.0) < alpha / n_cells) & (o >= 5)
        if (new_excl == excluded).all():
            break
        excluded = new_excl

    t = pd.DataFrame({rows: np.repeat(O.index.to_numpy(), O.shape[1]), cols: np.tile(O.columns.to_numpy(), O.shape[0]),
                      "returns": o.ravel(), "expected": E.ravel()})
    with np.errstate(divide="ignore", invalid="ignore"):
        t["ratio"] = t["returns"] / t["expected"]
    t["p_value"], t["sigma"] = poisson_excess(t["returns"], t["expected"])
    t["flagged"] = ((t["ratio"] >= min_ratio) & (t["p_value"] < alpha / n_cells) &
                    (t["returns"] >= 5)).fillna(False).astype(bool)
    # lignes affichées : les plus retournées, plus toujours celles qui portent une case signalée
    order = list(O.sum(axis=1).sort_values(ascending=False).index[:top_rows])
    order += [x for x in t.loc[t["flagged"], rows].unique() if x not in order]
    t = t[t[rows].isin(order)].copy()
    t["_o"] = t[rows].map({k: i for i, k in enumerate(order)})
    t = t.sort_values(["_o", cols]).drop(columns="_o").reset_index(drop=True)
    t = t[[rows, cols, "returns", "expected", "ratio", "sigma", "p_value", "flagged"]]

    fl = t[t["flagged"]].sort_values("sigma", ascending=False)
    if len(fl):
        top = ", ".join(f"{a} en {c} (×{fr(x)}, {fr(s)}σ)" for a, c, x, s in fl[[rows, cols, "ratio", "sigma"]]
                        .head(4).values)
        head = f"{len(fl)} anomalie(s) locale(s) {rows} × {cols} : {top}{'…' if len(fl) > 4 else ''}."
    else:
        head = f"Aucune anomalie locale {rows} × {cols} : les écarts s'expliquent par le niveau de chaque {rows} " \
               f"et de chaque {cols}."
    return KPIResult(
        "anomaly_matrix", t, float(len(fl)), "cases", f"Matrice d'anomalies {rows} × {cols} — "
                                                      f"{window_label(end, months)}", "",
        dict(rows=rows, cols=cols, ref_quarter=str(ref), months=months, min_ratio=min_ratio, alpha=alpha),
        meta={"flagged": fl[[rows, cols, "ratio", "sigma"]].to_dict("records"), "model": model, "headline": head},
        plot_defaults={"kind": "anomaly_matrix", "rows": rows, "cols": cols}, warnings=warnings)


# =========================================================================== 6. projection chain-ladder
@kpi(
    "chain_ladder",
    label="Projection chain-ladder (retours encore à venir)",
    description="Projette le ppM final de chaque trimestre de fabrication à partir du profil de développement des "
                "trimestres anciens (sans hypothèse de loi), avec un intervalle 90 % par bootstrap. Révèle les "
                "cohortes récentes dont le ppM observé paraît faible mais qui finiront haut.",
    requires=("returns",), optional=("production", "sales"), category=CATEGORY,
    params={
        "ref_quarter": REF_QUARTER,
        "exposure": {"type": "string", "enum": ["production", "sales"], "default": "production"},
        "horizon": {"type": "integer", "default": 12, "description": "Âge final projeté, en trimestres."},
        "min_age": {"type": "integer", "default": 2,
                    "description": "Trimestres de recul minimum pour projeter une cohorte."},
        "n_boot": {"type": "integer", "default": 200, "description": "Tirages bootstrap pour l'intervalle."},
        "seed": {"type": "integer", "default": 0},
        "as_of": AS_OF,
    },
)
def chain_ladder(returns, production=None, sales=None, ref_quarter=None, exposure="production", horizon=12,
                 min_age=2, n_boot=200, seed=0, as_of=None) -> KPIResult:
    """Projection chain-ladder : combien de retours vont encore arriver sur les cohortes récentes ?

    Ce que le KPI regarde
        Triangle de développement : retours cumulés de chaque trimestre de fabrication (cohorte) à chaque âge
        (trimestres depuis la fabrication), observés jusqu'à ``ref_quarter``. Les cohortes anciennes donnent les
        facteurs de développement f(âge) = Σ cumul(âge + 1) / Σ cumul(âge). Le cumul observé d'une cohorte
        récente est prolongé par ces facteurs jusqu'à ``horizon``. Aucune loi n'est supposée (complément de
        ``maturity_projection``, qui ajuste une Weibull).
        Intervalle 90 % : bootstrap de Poisson sur les retours observés (incertitude des facteurs) et sur les
        retours futurs (aléa). Le niveau habituel est la médiane des cohortes mûres ; ``sigma`` mesure l'écart de
        chaque projection à ce niveau.

    Entrées
        - ``returns`` : ``return_date``, ``prod_date``, ``quantity``.
        - ``production`` (``prod_date``, ``quantity``) ou ``sales`` (``period``, ``quantity``).

    Sortie (``table``, une ligne par trimestre de fabrication)
        ``cohort`` (« 2024Q3 »), ``exposure``, ``age_observed`` (trimestres de recul), ``observed_returns``,
        ``observed_ppm``, ``projected_ppm``, ``lower_ppm`` / ``upper_ppm`` (intervalle 90 %), ``maturity_pct``
        (part déjà observée), ``status`` (« mûre », « projetée », « trop récente »), ``sigma`` (écart au niveau
        habituel), ``above_reference`` (cohorte en cours dont la borne basse est au-dessus du niveau habituel),
        ``finished_above`` (cohorte mûre, borne basse au-dessus : finie au-dessus).
        ``value`` = nombre de cohortes nettement au-dessus. ``meta`` : ``reference_ppm``, ``factors``, ``above``,
        ``headline``.
    """
    if "prod_date" not in returns.columns:
        raise KeyError("chain_ladder : colonne 'prod_date' requise dans returns.")
    exp, _ = _exposure_frame(exposure, sales, production, "chain_ladder")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    ref_q = ref.year * 4 + ref.quarter - 1

    def qidx(d):
        return d.dt.year * 4 + d.dt.quarter - 1

    # 1) exposition et retours par cohorte (trimestre de fabrication) et âge
    vol = exp.groupby(qidx(exp["_date"]))["_qty"].sum()
    vol = vol[(vol.index <= ref_q) & (vol > 0)]
    r = returns.dropna(subset=["return_date", "prod_date"])
    r = r.assign(_c=qidx(r["prod_date"]), _a=_quarter_age(r["prod_date"], r["return_date"]).astype(float),
                 _q=qty(r))
    r = r[(qidx(r["return_date"]) <= ref_q) & (r["_a"] >= 0) & (r["_a"] < horizon) & r["_c"].isin(vol.index)]
    cohorts = vol.index.to_numpy()
    nc = len(cohorts)
    if nc == 0:
        raise ValueError("chain_ladder : aucune cohorte avec du volume avant le trimestre de référence.")
    inc = np.zeros((nc, horizon))
    pos = {c: i for i, c in enumerate(cohorts)}
    g = r.groupby(["_c", "_a"])["_q"].sum()
    for (c, a), v in g.items():
        inc[pos[c], int(a)] = v
    last_age = np.minimum(ref_q - cohorts, horizon - 1)          # dernier âge observé de chaque cohorte
    observed = np.arange(horizon)[None, :] <= last_age[:, None]

    def project(increments):
        cum = np.cumsum(np.where(observed, increments, 0.0), axis=1)
        f = np.full(horizon - 1, np.nan)
        for a in range(horizon - 1):
            rows_ = observed[:, a + 1]
            den = cum[rows_, a].sum()
            if rows_.any() and den > 0:
                f[a] = cum[rows_, a + 1].sum() / den
        obs = cum[np.arange(nc), last_age]
        ult = obs.copy()
        partial = np.zeros(nc, bool)
        for i in range(nc):
            fs = f[last_age[i]:]
            partial[i] = np.isnan(fs).any()
            ult[i] = obs[i] * np.prod(np.nan_to_num(fs, nan=1.0))
        return obs, ult, f, partial

    obs, ult, factors, partial = project(inc)
    # 2) bootstrap : incertitude sur les facteurs + aléa des retours futurs
    rng = np.random.default_rng(seed)
    boots = np.empty((n_boot, nc))
    for b in range(n_boot):
        o_b, u_b, _, _ = project(rng.poisson(inc).astype(float))
        boots[b] = o_b + rng.poisson(np.maximum(u_b - o_b, 0.0))
    x = vol.to_numpy(float)
    t = pd.DataFrame({
        "cohort": [str(pd.Period(year=int(c) // 4, quarter=int(c) % 4 + 1, freq="Q")) for c in cohorts],
        "exposure": x, "age_observed": last_age + 1, "observed_returns": obs,
        "observed_ppm": obs / x * 1e6, "projected_ppm": ult / x * 1e6,
        "lower_ppm": np.percentile(boots, 5, axis=0) / x * 1e6,
        "upper_ppm": np.percentile(boots, 95, axis=0) / x * 1e6,
    })
    with np.errstate(divide="ignore", invalid="ignore"):
        t["maturity_pct"] = np.where(ult > 0, obs / ult * 100, np.nan)
    mature = last_age >= horizon - 1
    too_recent = (last_age + 1) < min_age
    t["status"] = np.select([mature, too_recent], ["mûre", "trop récente"], "projetée")
    t.loc[too_recent, ["projected_ppm", "lower_ppm", "upper_ppm", "maturity_pct"]] = np.nan
    warnings = []
    if partial[~too_recent & ~mature].any():
        warnings.append("Certaines projections s'arrêtent avant l'horizon faute de cohortes assez anciennes pour "
                        "donner tous les facteurs : la projection est alors un minimum.")
    # 3) niveau habituel : médiane des cohortes mûres (à défaut, des plus anciennes projetées)
    ref_rows = t[mature] if mature.sum() >= 2 else t[(last_age + 1) >= horizon // 2]
    reference = float(ref_rows["projected_ppm"].median()) if len(ref_rows) else float("nan")
    sd = np.std(boots, axis=0) / x * 1e6
    with np.errstate(divide="ignore", invalid="ignore"):
        t["sigma"] = np.where(sd > 0, (t["projected_ppm"] - reference) / sd, np.nan)
    t["above_reference"] = (t["lower_ppm"] > reference) & (t["status"] == "projetée")
    # cohortes mûres finies au-dessus : même règle (borne basse au-dessus), signalées à part (orange)
    t["finished_above"] = (t["lower_ppm"] > reference) & (t["status"] == "mûre")
    above = t[t["above_reference"]]
    finies = t[t["finished_above"]]
    if len(above):
        lst = ", ".join(f"{c} ({fr(p, 0)} ppM)" for c, p in above[["cohort", "projected_ppm"]].head(4).values)
        head = (f"{len(above)} cohorte(s) finiraient nettement au-dessus du niveau habituel "
                f"({fr(reference, 0)} ppM à {horizon} trimestres) : {lst}{'…' if len(above) > 4 else ''}.")
    else:
        head = f"Aucune cohorte récente ne se projette nettement au-dessus du niveau habituel " \
               f"({fr(reference, 0)} ppM à {horizon} trimestres)."
    if len(finies):
        head += (f" {len(finies)} cohorte(s) mûre(s) ont fini au-dessus : "
                 + ", ".join(str(c) for c in finies["cohort"].head(6)) + ("…" if len(finies) > 6 else "") + ".")
    return KPIResult(
        "chain_ladder", t, float(len(above)), "cohortes", f"Projection chain-ladder à {horizon} trimestres — "
                                                         f"réf. {ref}", "",
        dict(ref_quarter=str(ref), exposure=exposure, horizon=horizon, min_age=min_age, n_boot=n_boot),
        meta={"reference_ppm": reference, "factors": [None if np.isnan(f) else float(f) for f in factors],
              "above": above["cohort"].tolist(), "finished_above": finies["cohort"].tolist(), "headline": head},
        plot_defaults={"kind": "chain_ladder", "reference_ppm": reference, "horizon": horizon}, warnings=warnings)


# =========================================================================== 7. émergence de codes défaut
@kpi(
    "defect_emergence",
    label="Émergence de codes défaut",
    description="Compare la part de chaque code défaut (CT, cause racine…) dans les retours des 12 derniers mois "
                "à sa part sur les 12 mois précédents. Repère un nouveau mode de défaillance qui prend de la "
                "place, même si le ppM global ne bouge pas.",
    requires=("returns",), category=CATEGORY,
    params={
        "code": {"type": "string", "default": "root_cause", "description": "Colonne du code défaut."},
        "ref_quarter": REF_QUARTER, "months": MONTHS,
        "min_ratio": {"type": "number", "default": 1.5},
        "alpha": {"type": "number", "default": 0.01},
        "min_returns": {"type": "integer", "default": 10},
        "as_of": AS_OF,
    },
)
def defect_emergence(returns, code="root_cause", ref_quarter=None, months=12, min_ratio=1.5, alpha=0.01,
                     min_returns=10, as_of=None) -> KPIResult:
    """Émergence de codes défaut : un type de défaut prend-il anormalement de la place dans les retours ?

    Ce que le KPI regarde
        Nombre de retours de chaque code sur la période récente (``months`` mois finissant à ``ref_quarter``) et sur
        la période précédente de même durée. Part du code dans chaque période, rapport des parts, et test exact :
        sachant le nombre total de retours du code sur les deux périodes, sa répartition récente / précédente
        est-elle compatible avec celle de l'ensemble des retours ? Un code est signalé si sa part est multipliée
        par au moins ``min_ratio``, si l'excès est significatif après correction pour le nombre de codes testés et
        s'il a au moins ``min_returns`` retours récents. Un code absent de la période précédente est « nouveau ».

    Entrées
        - ``returns`` : ``return_date``, ``code``, ``quantity``.

    Sortie (``table``, une ligne par code, triée par sigma décroissant)
        ``code``, ``returns_previous``, ``returns_recent``, ``share_previous``, ``share_recent``, ``ratio``,
        ``sigma``, ``p_value``, ``emerging``, ``new``. ``value`` = nombre de codes émergents.
        ``meta`` : ``emerging`` (liste), ``period_previous``, ``period_recent``, ``headline``.
    """
    if code not in returns.columns:
        raise KeyError(f"defect_emergence : colonne '{code}' absente de returns.")
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end = ref_month(ref)
    r = returns.dropna(subset=["return_date"]).copy()
    r[code] = r[code].astype("object").where(r[code].notna(), "(non renseigné)")
    rec = _window(r, "return_date", end, months)
    prev = _window(r, "return_date", end - months, months)
    t = pd.concat([prev.assign(_q=qty(prev)).groupby(code)["_q"].sum().rename("returns_previous"),
                   rec.assign(_q=qty(rec)).groupby(code)["_q"].sum().rename("returns_recent")], axis=1).fillna(0.0)
    n_prev, n_rec = t["returns_previous"].sum(), t["returns_recent"].sum()
    if n_prev == 0 or n_rec == 0:
        raise ValueError("defect_emergence : pas de retours sur l'une des deux périodes.")
    t["share_previous"] = t["returns_previous"] / n_prev
    t["share_recent"] = t["returns_recent"] / n_rec
    with np.errstate(divide="ignore", invalid="ignore"):
        t["ratio"] = np.where(t["share_previous"] > 0, t["share_recent"] / t["share_previous"], np.inf)
    # binomial conditionnel : parmi les retours du code sur les deux périodes, la part récente est-elle plus forte
    # que pour l'ensemble des retours (n_rec / (n_rec + n_prev)) ?
    share = n_rec / (n_rec + n_prev)
    t["p_value"] = binom.sf(t["returns_recent"] - 1, t["returns_recent"] + t["returns_previous"], share)
    t["sigma"] = sigma_from_p(t["p_value"].to_numpy())
    t["new"] = t["returns_previous"] == 0
    t["emerging"] = ((t["ratio"] >= min_ratio) & (t["p_value"] < alpha / len(t)) &
                     (t["returns_recent"] >= min_returns))
    t = t.rename_axis("code").reset_index()
    t = t.sort_values("sigma", ascending=False).reset_index(drop=True)
    t = t[["code", "returns_previous", "returns_recent", "share_previous", "share_recent", "ratio", "sigma",
           "p_value", "emerging", "new"]]
    em = t[t["emerging"]]
    if len(em):
        lst = ", ".join(f"{c} ({fr(100 * a)} % contre {fr(100 * b)} %, {fr(s)}σ)" for c, a, b, s in
                        em[["code", "share_recent", "share_previous", "sigma"]].head(3).values)
        head = f"{len(em)} code(s) défaut en émergence : {lst}."
    else:
        head = "Aucun code défaut en émergence : la répartition des défauts est stable."
    return KPIResult(
        "defect_emergence", t, float(len(em)), "codes", f"Émergence de codes défaut ({code}) — "
                                                       f"{window_label(end, months)}", "",
        dict(code=code, ref_quarter=str(ref), months=months, min_ratio=min_ratio, alpha=alpha),
        meta={"emerging": em["code"].tolist(), "period_previous": window_label(end - months, months),
              "period_recent": window_label(end, months), "headline": head},
        plot_defaults={"kind": "slope"})


# =========================================================================== 8. saisonnalité
@kpi(
    "seasonality",
    label="Saisonnalité des retours",
    description="Estime le profil saisonnier mensuel des retours (ou du ppM) sur l'historique, puis compare chaque "
                "mois à ce qu'on attendait compte tenu de la saison et du niveau récent. Le pic hivernal habituel "
                "ne déclenche plus d'alerte ; un écart hors saison, si.",
    requires=("returns",), optional=("sales", "production"), category=CATEGORY,
    params={
        "ref_quarter": REF_QUARTER,
        "exposure": {"type": "string", "enum": ["none", "sales", "production"], "default": "none",
                     "description": "'none' : nombre de retours ; sinon ppM."},
        "sigma_alert": {"type": "number", "default": 3.0, "description": "Écart (en sigma) pour signaler un mois."},
        "as_of": AS_OF,
    },
)
def seasonality(returns, sales=None, production=None, ref_quarter=None, exposure="none", sigma_alert=3.0,
                as_of=None) -> KPIResult:
    """Saisonnalité : le niveau de ce mois est-il normal pour la saison ?

    Ce que le KPI regarde
        1. Série mensuelle : nombre de retours par mois de retour (ou ppM si ``exposure`` est donné).
        2. Indice saisonnier de chaque mois calendaire : moyenne du rapport « valeur / moyenne mobile centrée sur
           12 mois » sur l'historique (hors 12 derniers mois s'il y a au moins 24 mois), ramenée à une moyenne de 1.
           Indice 1,35 en janvier = janvier est habituellement 35 % au-dessus d'un mois moyen.
        3. Attendu de chaque mois = niveau des 12 mois précédents (désaisonnalisé) × indice du mois.
           L'écart observé / attendu est testé (loi de Poisson) : un mois est signalé à partir de ``sigma_alert``.

    Entrées
        - ``returns`` : ``return_date``, ``quantity``.
        - optionnel : ``sales`` (``period``) ou ``production`` (``prod_date``) pour travailler en ppM.

    Sortie (``table``, une ligne par mois)
        ``month``, ``year``, ``month_num``, ``returns``, ``exposure`` (si ppM), ``value``, ``seasonal_index``,
        ``expected``, ``ratio`` (observé / attendu), ``sigma``, ``anomaly``.
        ``value`` = nombre d'anomalies sur les 12 derniers mois. ``meta`` : ``seasonal_index`` (12 valeurs),
        ``peak_month``, ``trough_month``, ``amplitude``, ``anomalies``, ``headline``.
    """
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    end = ref_month(ref)
    r = returns.dropna(subset=["return_date"])
    ret = r.assign(_q=qty(r), _m=month_index(r["return_date"])).groupby("_m")["_q"].sum()
    months_idx = np.arange(int(ret.index.min()), end + 1)
    t = pd.DataFrame({"_m": months_idx})
    t["returns"] = t["_m"].map(ret).fillna(0.0)
    rate = exposure in ("sales", "production")
    if rate:
        exp, _ = _exposure_frame(exposure, sales, production, "seasonality")
        vol = exp.groupby(month_index(exp["_date"]))["_qty"].sum()
        t["exposure"] = t["_m"].map(vol).fillna(0.0)
        t = t[t["exposure"] > 0].reset_index(drop=True)
        t["value"] = t["returns"] / t["exposure"] * 1e6
    else:
        t["value"] = t["returns"]
    t["month"] = [month_start(m) for m in t["_m"]]
    t["year"], t["month_num"] = t["month"].dt.year, t["month"].dt.month
    warnings = []

    # indice saisonnier : rapport à la moyenne mobile centrée 2×12, moyenné par mois calendaire
    if len(t) < 24:
        warnings.append("Historique trop court pour estimer la saison (24 mois au moins) : indice 1 partout.")
    idx = seasonal_index(t["value"].to_numpy(float), t["month_num"].to_numpy(), t["returns"].to_numpy(float))
    t["seasonal_index"] = t["month_num"].map(idx)
    # attendu : niveau désaisonnalisé des 12 mois précédents × indice du mois
    deseason = t["value"] / t["seasonal_index"]
    level = deseason.shift(1).rolling(12, min_periods=12).mean()
    t["expected"] = level * t["seasonal_index"]
    exp_count = t["expected"] * (t["exposure"] / 1e6 if rate else 1.0)
    t["ratio"] = t["value"] / t["expected"]
    t["sigma"] = poisson_signed_sigma(t["returns"], exp_count)
    t["anomaly"] = (t["sigma"] >= sigma_alert).fillna(False).astype(bool)
    cols = ["month", "year", "month_num", "returns"] + (["exposure"] if rate else []) + \
           ["value", "seasonal_index", "expected", "ratio", "sigma", "anomaly"]
    t = t[cols]

    recent = t[t["month"] >= month_start(end - 11)]
    anomalies = t[t["anomaly"]]
    names = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
             "novembre", "décembre"]
    peak, trough = int(idx.idxmax()), int(idx.idxmin())
    amp = float(idx.max() / idx.min())
    season_txt = (f"Saisonnalité {'marquée' if amp >= 1.3 else 'faible'} : pic en {names[peak - 1]} "
                  f"(×{fr(idx.max(), 2)}), creux en {names[trough - 1]} (×{fr(idx.min(), 2)}).")
    rec_an = recent[recent["anomaly"]]
    if len(rec_an):
        lst = ", ".join(f"{m:%m/%Y} (×{fr(x)}, {fr(s)}σ)" for m, x, s in rec_an[["month", "ratio", "sigma"]].values)
        head = f"{season_txt} {len(rec_an)} mois hors norme pour la saison sur les 12 derniers : {lst}."
    else:
        head = f"{season_txt} Aucun mois hors norme pour la saison sur les 12 derniers mois."
    return KPIResult(
        "seasonality", t, float(len(rec_an)), "mois", "Saisonnalité des retours" + (" (ppM)" if rate else ""), "",
        dict(ref_quarter=str(ref), exposure=exposure, sigma_alert=sigma_alert),
        meta={"seasonal_index": [float(x) for x in idx.values], "peak_month": peak, "trough_month": trough,
              "amplitude": amp, "anomalies": [{"month": f"{m:%Y-%m}", "ratio": float(x), "sigma": float(s)}
                                              for m, x, s in anomalies[["month", "ratio", "sigma"]].values],
              "headline": head},
        plot_defaults={"kind": "season_map", "sigma_alert": sigma_alert}, warnings=warnings)
