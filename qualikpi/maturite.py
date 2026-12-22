"""Maturité des retours (en trimestres) et projection des courbes TEV.

- :func:`maturite_auto` : âge (trimestres depuis la fabrication) auquel ``part`` (90 %) des retours d'une cohorte
  sont arrivés, mesuré sur les cohortes qui ont assez de recul.
- :func:`resoudre_maturite` : lit un paramètre ``maturity_quarters`` (entier ou ``"auto"``).
- :func:`projeter_tev` : prolonge les années de fabrication incomplètes d'une TEV jusqu'à la maturité, avec un
  intervalle à 90 %.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

#: maturité utilisée quand rien n'est précisé et que l'automatique n'est pas possible
MATURITE_DEFAUT = 12


def _age_trimestres(prod: pd.Series, ret: pd.Series) -> pd.Series:
    p, r = pd.to_datetime(prod), pd.to_datetime(ret)
    return (r.dt.year * 4 + (r.dt.month - 1) // 3) - (p.dt.year * 4 + (p.dt.month - 1) // 3)


def maturite_auto(returns: pd.DataFrame, ref: pd.Period, part: float = 0.9, min_cohortes: int = 3,
                  age_max: int = 40) -> dict:
    """Âge, en trimestres, auquel ``part`` des retours d'une cohorte de fabrication sont arrivés.

    Méthode : on cherche le plus long recul L (≤ age_max) dont disposent au moins ``min_cohortes`` trimestres de
    fabrication ayant des retours ; sur ces cohortes, on calcule la part cumulée des retours d'âge 0, 1, 2… parmi
    ceux d'âge ≤ L ; la maturité est le premier âge où cette part atteint ``part``.

    Renvoie un dict : ``quarters`` (maturité), ``part``, ``recul`` (L), ``n_cohortes``, ``courbe`` (liste
    {age, part_cumulee}), ``borne`` (True si la maturité touche L : « au moins L trimestres »), ``texte``.
    ``quarters`` vaut None si l'historique ne suffit pas.
    """
    r = returns.dropna(subset=["return_date", "prod_date"])
    q = pd.to_numeric(r["quantity"], errors="coerce").fillna(1.0) if "quantity" in r.columns \
        else pd.Series(1.0, index=r.index)
    age = _age_trimestres(r["prod_date"], r["return_date"])
    ok = age >= 0
    r, q, age = r[ok], q[ok], age[ok]
    if r.empty:
        return {"quarters": None, "texte": "Aucun retour avec date de fabrication : maturité non calculable."}
    ref_idx = ref.year * 4 + ref.quarter - 1
    cohorte = r["prod_date"].dt.year * 4 + (r["prod_date"].dt.month - 1) // 3
    recul = ref_idx - cohorte
    cohortes = pd.Series(recul.values, index=cohorte.values).groupby(level=0).first()
    for L in range(min(int(cohortes.max()), age_max), 0, -1):
        retenues = cohortes[cohortes >= L].index
        if len(retenues) < min_cohortes:
            continue
        sel = cohorte.isin(retenues) & (age <= L)
        par_age = q[sel].groupby(age[sel]).sum().reindex(range(L + 1), fill_value=0)
        if par_age.sum() <= 0:
            continue
        cum = par_age.cumsum() / par_age.sum()
        # Les retours plus vieux que L ne sont pas encore connus : la part « observée » surestime la vitesse de
        # retour. On ajuste une loi de Weibull tronquée à L (âge au milieu du trimestre) pour estimer la queue.
        forme, echelle = _weibull_tronquee(par_age.to_numpy(float), L)
        if forme is not None:
            m_w = float(echelle * (-np.log(1 - part)) ** (1 / forme) - 0.5)
            m = int(np.clip(np.ceil(m_w), 1, age_max))
            part_vue = float(_weibull_cdf(L + 1, forme, echelle))
        else:
            m, part_vue = int((cum >= part - 1e-9).idxmax()), None
        borne = m >= age_max
        texte = (f"{part:.0%} des retours arrivent avant {m} trimestres d'âge (loi des délais de retour ajustée sur "
                 f"{len(retenues)} trimestres de fabrication ayant {L} trimestres de recul")
        if part_vue is not None and part_vue < part:
            texte += f" ; à {L} trimestres, on n'en voit encore que {part_vue:.0%} : la fin est extrapolée"
        texte += ")"
        if borne:
            texte += f" — plafonnée à {age_max} trimestres"
        theorique = [{"age": int(a), "part_cumulee": round(float(_weibull_cdf(a + 1, forme, echelle)), 4)}
                     for a in range(max(m, L) + 1)] if forme is not None else None
        return {"quarters": m, "part": part, "recul": L, "n_cohortes": int(len(retenues)), "borne": bool(borne),
                "weibull": None if forme is None else {"forme": round(forme, 4), "echelle": round(echelle, 4)},
                "courbe": [{"age": int(a), "part_cumulee": round(float(v), 4)} for a, v in cum.items()],
                "courbe_ajustee": theorique, "texte": texte + "."}
    return {"quarters": None, "texte": f"Moins de {min_cohortes} trimestres de fabrication avec assez de recul : "
                                       f"maturité automatique non calculable."}


def _weibull_cdf(x, forme, echelle):
    return 1 - np.exp(-(np.maximum(np.asarray(x, float), 0) / echelle) ** forme)


def _weibull_tronquee(par_age: np.ndarray, L: int):
    """Loi de Weibull des délais (en trimestres) ajustée sur des retours d'âge 0..L seulement (troncature à L+1).

    Chaque âge entier a couvre l'intervalle [a, a+1[ ; vraisemblance = Π [F(a+1) − F(a)] / F(L+1).
    Renvoie (forme, échelle) ou (None, None) si l'ajustement échoue.
    """
    from scipy.optimize import minimize

    n = par_age
    if n.sum() <= 0 or (n > 0).sum() < 3:
        return None, None
    bords = np.arange(len(n) + 1, dtype=float)

    def nll(x):
        k, lam = np.exp(x)
        F = _weibull_cdf(bords, k, lam)
        p = np.diff(F) / max(F[-1], 1e-12)
        return -float(np.sum(n * np.log(np.maximum(p, 1e-300))))

    moy = float(np.sum(n * (np.arange(len(n)) + 0.5)) / n.sum())
    res = minimize(nll, x0=np.log([1.5, max(moy * 1.2, 0.5)]), method="Nelder-Mead",
                   options={"xatol": 1e-6, "fatol": 1e-9, "maxiter": 4000})
    if not res.success and res.status != 2:
        return None, None
    k, lam = np.exp(res.x)
    if not (0.2 < k < 20) or lam > 400:
        return None, None
    return float(k), float(lam)


def resoudre_maturite(valeur, returns: pd.DataFrame | None, ref: pd.Period, defaut: int = MATURITE_DEFAUT,
                      part: float = 0.9) -> tuple[int, dict | None, list[str]]:
    """Paramètre ``maturity_quarters`` -> (trimestres, détail de l'automatique ou None, avertissements).

    ``part`` (``maturity_share``) : part des retours arrivés qui définit la maturité automatique (0,9 = 90 %).
    """
    if not 0.5 <= float(part) < 1:
        raise ValueError("maturity_share : entre 0,5 et 0,999 (ex. 0.9 = âge où 90 % des retours sont arrivés).")
    if valeur is None:
        return defaut, None, []
    if isinstance(valeur, str) and valeur.strip().lower() == "auto":
        if returns is None:
            return defaut, None, [f"Maturité automatique impossible sans retours : {defaut} trimestres."]
        info = maturite_auto(returns, ref, part=part)
        if info.get("quarters") is None:
            return defaut, info, [info["texte"] + f" Maturité utilisée : {defaut} trimestres."]
        avert = [info["texte"]] if info.get("borne") else []
        return max(int(info["quarters"]), 1), info, avert
    try:
        n = int(valeur)
    except (TypeError, ValueError):
        raise ValueError(f"maturity_quarters : un nombre de trimestres ou 'auto' (reçu {valeur!r}).") from None
    if n < 1:
        raise ValueError("maturity_quarters : au moins 1 trimestre.")
    return n, None, []


# =========================================================================== projection TEV
def _facteurs(cum: dict, solides: dict, annees, horizon: int, repli: np.ndarray | None = None) -> np.ndarray:
    """Facteurs âge -> âge+1 (méthode chain-ladder) sur les âges complets des années données.

    Âge sans aucune année utilisable : facteur de ``repli`` (calcul sur toutes les années), sinon 1."""
    f = np.ones(horizon) if repli is None else repli.copy()
    # avec un repli (tirages du bootstrap), un âge qui repose sur moins de 5 retours garde le facteur de
    # référence : un échantillon tiré au hasard peut sinon donner 1 retour -> 400 (facteur 400, projection folle)
    den_min = 5.0 if repli is not None else 0.0
    for a in range(horizon):
        num = den = 0.0
        for y in annees:
            if solides[y] >= a + 1 and cum[y][a] > 0:
                num += cum[y][a + 1]
                den += cum[y][a]
        if den > den_min:
            f[a] = max(num / den, 1.0)
    return f


def tirage_poisson(rng: np.random.Generator, lam) -> np.ndarray:
    """Tirage de Poisson sans plantage : au-delà de 1e7 (où numpy refuse), approximation normale."""
    lam = np.nan_to_num(np.maximum(np.asarray(lam, float), 0), nan=0.0, posinf=1e15)
    grand = lam > 1e7
    out = np.empty_like(lam)
    out[~grand] = rng.poisson(lam[~grand])
    out[grand] = np.maximum(rng.normal(lam[grand], np.sqrt(lam[grand])), 0)
    return out


def projeter_tev(curve: pd.DataFrame, solides: dict[int, int], horizon: int, multiplier: float = 1e6,
                 n_boot: int = 300, niveau: float = 0.9, seed: int = 0, facteurs: np.ndarray | None = None,
                 ppm_habituel: float | None = None) -> tuple[pd.DataFrame, list[dict], dict]:
    """Prolonge chaque année de fabrication jusqu'à l'âge ``horizon`` (en trimestres).

    - Facteurs de développement âge -> âge+1 mesurés sur les âges complets (trait plein) de toutes les années.
    - Année déjà bien développée (au moins 30 % des retours attendus arrivés, et au moins un retour) : son propre
      cumul est prolongé par ces facteurs (chain-ladder).
    - Année jeune (peu ou pas de retours encore) : on ajoute au cumul observé les retours encore attendus au
      taux habituel des années mûres (Bornhuetter-Ferguson) ; sinon une année sans retour serait projetée à 0.
    - Intervalle à ``niveau`` (90 %) : on refait le calcul en tirant au hasard les années qui servent aux facteurs
      (bootstrap), et on ajoute l'aléa de Poisson sur les retours encore à venir.

    ``facteurs`` / ``ppm_habituel`` imposés (ex. ceux de tout le périmètre, pour un groupe peu fourni) : seul
    l'aléa de Poisson fait alors varier les tirages. ``ppm_habituel`` sert aussi de repli si le groupe n'a
    pas d'année mûre.

    Renvoie (courbe complétée par ``proj_ppm``, ``proj_low``, ``proj_high``, ``projected`` ; résumé par année ;
    infos : facteurs, taux habituel, horizon).
    """
    rng = np.random.default_rng(seed)
    annees = sorted(int(y) for y in curve["cohort_year"].unique())
    expo = curve.groupby("cohort_year")["exposure"].first().to_dict()
    cum, sol = {}, {}
    for y in annees:
        g = curve[curve["cohort_year"] == y].set_index("age")["cum_returns"]
        sol[y] = int(min(solides.get(y, g.index.max()), g.index.max(), horizon))
        c = np.zeros(horizon + 1)
        vals = g.reindex(range(horizon + 1)).ffill().fillna(0).to_numpy()
        c[:] = vals
        cum[y] = c

    def taux_habituel(fact, base_annees):
        """ppM final habituel : médiane, sur les années mûres, de leur cumul prolongé à l'horizon."""
        dev = np.concatenate([np.cumprod(fact[::-1])[::-1], [1.0]])        # dev[a] = Π f_k, k ≥ a
        ult = [cum[y][sol[y]] * dev[sol[y]] / expo[y] * multiplier for y in base_annees
               if expo.get(y, 0) > 0 and sol[y] >= max(1, horizon // 2)]
        taux_habituel.ultimes = ult
        return (float(np.median(ult)) if ult else np.nan), dev

    def projeter(fact, ppm_hab, dev, poisson: bool):
        out = {}
        for y in annees:
            s, e = sol[y], expo.get(y, 0)
            if s >= horizon or not e or e <= 0:
                continue
            g = 1.0 / dev[s] if dev[s] > 0 else 1.0                   # part déjà arrivée à l'âge s
            obs = cum[y][s]
            ages = np.arange(s, horizon + 1)
            part_age = np.array([1.0 / dev[a] if dev[a] > 0 else 1.0 for a in ages])
            if obs > 0 and g >= 0.3:
                attendu = obs * (part_age / g)                          # chain-ladder
            elif np.isfinite(ppm_hab):
                attendu = obs + (part_age - g) * ppm_hab * e / multiplier  # Bornhuetter-Ferguson
            else:
                attendu = np.full(len(ages), obs, dtype=float)
            if poisson:
                futur = np.maximum(attendu - obs, 0)
                increments = np.diff(np.concatenate([[0.0], futur]))
                attendu = obs + np.cumsum(tirage_poisson(rng, increments))
            out[y] = (ages, attendu / e * multiplier, "chain-ladder" if (obs > 0 and g >= 0.3) else "BF")
        return out

    impose = facteurs is not None
    f = np.asarray(facteurs, float)[:horizon] if impose else _facteurs(cum, sol, annees, horizon)
    if len(f) < horizon:
        f = np.concatenate([f, np.ones(horizon - len(f))])
    ppm_hab, dev = taux_habituel(f, annees)
    ultimes = [float(u) for u in taux_habituel.ultimes]
    if not np.isfinite(ppm_hab) and ppm_habituel is not None:
        ppm_hab = float(ppm_habituel)
    centre = projeter(f, ppm_hab, dev, poisson=False)
    tirages = {y: [] for y in centre}
    hab_tirages = []
    for _ in range(n_boot):
        echantillon = list(rng.choice(annees, size=len(annees), replace=True))
        if impose:
            fb, hb, devb = f, ppm_hab, dev
        else:
            fb = _facteurs(cum, sol, echantillon, horizon, repli=f)
            hb, devb = taux_habituel(fb, echantillon)
        if np.isfinite(hb):
            hab_tirages.append(float(hb))
        for y, (_, vals, _) in projeter(fb, hb if np.isfinite(hb) else ppm_hab, devb, poisson=True).items():
            if y in tirages:
                tirages[y].append(vals)
    a_bas, a_haut = (1 - niveau) / 2 * 100, (1 + niveau) / 2 * 100

    lignes, resume = [], []
    for y, (ages, vals, methode) in centre.items():
        t = np.array(tirages[y]) if tirages[y] else np.array([vals])
        bas, haut = np.percentile(t, a_bas, axis=0), np.percentile(t, a_haut, axis=0)
        bas[0] = haut[0] = vals[0]                                      # point de départ = observé
        for a, v, lo, hi in zip(ages, vals, bas, haut):
            lignes.append({"cohort_year": y, "age": int(a), "proj_ppm": float(v), "proj_low": float(lo),
                           "proj_high": float(hi)})
        resume.append({"cohort_year": int(y), "observed_age": int(ages[0]), "observed_ppm": float(vals[0]),
                       "projected_ppm": float(vals[-1]), "low_ppm": float(bas[-1]), "high_ppm": float(haut[-1]),
                       "method": methode})
    proj = pd.DataFrame(lignes, columns=["cohort_year", "age", "proj_ppm", "proj_low", "proj_high"])
    out = curve.merge(proj, on=["cohort_year", "age"], how="outer")
    out["projected"] = out["proj_ppm"].notna()
    out["complete"] = out["complete"].astype("boolean").fillna(False).astype(bool)
    for c in ("cohort_year", "age"):
        out[c] = out[c].astype(int)
    out["exposure"] = out["cohort_year"].map(expo)
    out = out.sort_values(["cohort_year", "age"]).reset_index(drop=True)
    infos = {"horizon": int(horizon), "facteurs": [round(float(x), 6) for x in f],
             "ppm_habituel": None if not np.isfinite(ppm_hab) else round(ppm_hab, 2),
             "niveau": niveau, "n_boot": n_boot,
             "ppm_habituel_tirages": hab_tirages if hab_tirages else
             ([float(ppm_hab)] if np.isfinite(ppm_hab) else []),
             "ppm_ultimes": ultimes}
    return out, resume, infos


# =========================================================================== projection IQLE / IQLP
def courbe_trimestrielle(returns: pd.DataFrame, exposition: pd.DataFrame, ref: pd.Period) -> tuple[pd.DataFrame, dict]:
    """Courbe cohorte × âge par **trimestre** de fabrication (cohorte = indice de trimestre, année × 4 + q − 1).

    ``exposition`` : colonnes ``_date`` et ``_qty`` (ventes par trimestre de vente, ou production par trimestre
    de fabrication, comme la TEV). Un âge a est complet pour la cohorte c si c + a ≤ trimestre de référence.
    Renvoie (courbe au format de :func:`projeter_tev`, {cohorte: dernier âge complet}).
    """
    ref_idx = ref.year * 4 + ref.quarter - 1
    r = returns.dropna(subset=["return_date", "prod_date"])
    q = pd.to_numeric(r["quantity"], errors="coerce").fillna(1.0) if "quantity" in r.columns \
        else pd.Series(1.0, index=r.index)
    coh = r["prod_date"].dt.year * 4 + (r["prod_date"].dt.month - 1) // 3
    age = _age_trimestres(r["prod_date"], r["return_date"])
    garde = (age >= 0) & (coh + age <= ref_idx)
    par = q[garde].groupby([coh[garde], age[garde]]).sum()
    e = exposition.dropna(subset=["_date"])
    ce = e["_date"].dt.year * 4 + (e["_date"].dt.month - 1) // 3
    expo = e["_qty"].groupby(ce).sum()
    expo = expo[(expo > 0) & (expo.index <= ref_idx)]
    lignes = []
    for c, v in expo.items():
        solide = int(ref_idx - c)
        ages = np.arange(solide + 1)
        ret = np.array([par.get((c, a), 0.0) for a in ages], dtype=float)
        lignes.append(pd.DataFrame({"cohort_year": int(c), "age": ages, "complete": True, "returns": ret,
                                    "cum_returns": np.cumsum(ret), "exposure": float(v)}))
    if not lignes:
        return pd.DataFrame(columns=["cohort_year", "age", "complete", "returns", "cum_returns", "exposure"]), {}
    courbe = pd.concat(lignes, ignore_index=True)
    return courbe, {int(c): int(ref_idx - c) for c in expo.index}


def projections_iqle(returns: pd.DataFrame, exposition: pd.DataFrame, ref: pd.Period, horizon: int,
                     n_windows: int, mode: str, multiplier: float = 1e6, facteurs=None, ppm_habituel=None,
                     seed: int = 0, forecast_years: int = 1, volumes: dict[int, float] | None = None,
                     multiplicateur=None) -> tuple[list[dict], dict]:
    """IQLE projeté d'un périmètre (un groupe ou le total).

    ``mode="maturity"`` (b) : pour chaque année glissante k, les ventes (ou la production) des 36 mois du
    dénominateur, et **tous** les retours qu'elles donneront jusqu'à ``horizon`` trimestres d'âge (observés +
    projetés) : ppM = Σ retours à maturité ÷ Σ volume × 1e6. En régime stable, c'est l'IQLE ; s'il est
    au-dessus, les ventes récentes retourneront plus que ce que l'IQLE montre aujourd'hui.

    ``mode="next_year"`` (a) : prévision de l'IQLE des ``forecast_years`` années glissantes suivantes : retours
    attendus sur chaque année des cohortes existantes (projection) + ceux des cohortes à venir (``volumes`` par
    trimestre, par défaut la moyenne des 4 derniers trimestres reconduite, au taux habituel × ``multiplicateur(c)``
    pour une amélioration), rapportés à la moyenne des volumes des 3 années glissantes.

    Renvoie (lignes {window, ppm_proj, low, high, …}, infos de la projection).
    """
    courbe, solides = courbe_trimestrielle(returns, exposition, ref)
    if courbe.empty:
        return [], {}
    ref_idx = ref.year * 4 + ref.quarter - 1
    h_dev = max(horizon, max(solides.values())) if mode == "next_year" else horizon
    h_dev = int(min(h_dev, 60))
    if facteurs is not None and len(facteurs) < h_dev:
        facteurs = np.concatenate([np.asarray(facteurs, float), np.ones(h_dev - len(facteurs))])
    proj, resume, infos = projeter_tev(courbe, solides, h_dev, multiplier=multiplier, seed=seed,
                                       facteurs=facteurs, ppm_habituel=ppm_habituel, n_boot=200)
    expo = courbe.groupby("cohort_year")["exposure"].first()
    lignes = []
    if mode == "maturity":
        # retours à maturité de chaque cohorte (centre, bas, haut), en nombre de retours
        fin = {}
        for c, e in expo.items():
            g = proj[proj["cohort_year"] == c].set_index("age")
            if solides[c] >= horizon:
                v = float(g.loc[horizon, "cum_returns"]) if horizon in g.index else float(g["cum_returns"].max())
                fin[c] = (v, v, v)
            else:
                ligne = g.loc[horizon]
                fin[c] = tuple(float(ligne[k]) * e / multiplier for k in ("proj_ppm", "proj_low", "proj_high"))
        for k in range(n_windows):
            fin_k = ref_idx - 4 * k
            cohortes = [c for c in expo.index if fin_k - 11 <= c <= fin_k]
            vol = float(expo.loc[cohortes].sum()) if cohortes else 0.0
            if vol <= 0:
                lignes.append({"window": k, "ppm_proj": np.nan, "ppm_proj_low": np.nan, "ppm_proj_high": np.nan,
                               "share_projected": np.nan})
                continue
            tot = np.array([fin[c] for c in cohortes]).sum(axis=0)
            obs = sum(float(proj[(proj["cohort_year"] == c) & (proj["age"] == min(solides[c], horizon))]
                            ["cum_returns"].fillna(0).sum()) for c in cohortes)
            lignes.append({"window": k, "ppm_proj": tot[0] / vol * multiplier,
                           "ppm_proj_low": tot[1] / vol * multiplier, "ppm_proj_high": tot[2] / vol * multiplier,
                           "share_projected": float(1 - obs / tot[0]) if tot[0] > 0 else 0.0})
        return lignes, {**infos, "mode": mode}

    # mode next_year : prévision des années glissantes à venir (scénario de volume et d'amélioration)
    f = np.asarray(infos["facteurs"], float)
    G = part_developpee(f)
    vols = volumes if volumes is not None else volumes_futurs(None, ref, 4 * forecast_years, expo)
    mult = (lambda c: 1.0) if multiplicateur is None else multiplicateur
    taux = np.asarray(taux_futurs(infos), float)
    hab = float(infos.get("ppm_habituel") or 0.0)
    rng = np.random.default_rng(seed + 1)
    for j in range(1, forecast_years + 1):
        debut, fin = ref_idx + 4 * (j - 1) + 1, ref_idx + 4 * j
        # retours des cohortes déjà vendues / fabriquées
        exist = np.zeros(3)
        for c, e in expo.items():
            s = solides[c]
            if s >= h_dev:
                continue
            g = proj[proj["cohort_year"] == c].set_index("age")
            a0, a1 = min(debut - 1 - c, h_dev), min(fin - c, h_dev)
            for i, k in enumerate(("proj_ppm", "proj_low", "proj_high")):
                exist[i] += (float(g.loc[a1, k]) - float(g.loc[a0, k])) * e / multiplier
        # retours des cohortes à venir : volume du scénario × taux habituel × amélioration éventuelle
        coef = sum(vols.get(c, 0.0) * mult(c) * (G(fin - c) - G(debut - 1 - c)) for c in range(ref_idx + 1, fin + 1))
        nouveaux = coef * hab / multiplier
        tir = tirage_poisson(rng, coef * rng.choice(taux, size=400) / multiplier)
        n_lo, n_hi = np.percentile(tir, [5, 95]) if coef > 0 else (0.0, 0.0)
        centre = exist[0] + nouveaux
        bas = centre - np.hypot(exist[0] - exist[1], nouveaux - n_lo)
        haut = centre + np.hypot(exist[2] - exist[0], n_hi - nouveaux)
        # dénominateur : moyenne des volumes des 3 années glissantes finissant à ``fin``
        def vol(q):
            return float(vols.get(q, 0.0)) if q > ref_idx else float(expo.get(q, 0.0))
        annees = [sum(vol(q) for q in range(fin - 4 * k - 3, fin - 4 * k + 1)) for k in range(3)]
        moy = sum(annees) / 3
        if moy <= 0:
            continue
        lignes.append({"window": -j, "ppm_proj": centre / moy * multiplier,
                       "ppm_proj_low": max(bas, 0.0) / moy * multiplier, "ppm_proj_high": haut / moy * multiplier,
                       "returns_proj": centre, "sales_assumed": annees[0], "sales_avg3": moy,
                       "new_cohorts_returns": nouveaux, "start": str(_periode(debut)), "end": str(_periode(fin))})
    return lignes, {**infos, "mode": mode}


# =========================================================================== scénarios (volumes futurs, amélioration)
def _indice(periode: pd.Period) -> int:
    return periode.year * 4 + periode.quarter - 1


def _periode(indice: int) -> pd.Period:
    return pd.Period(year=indice // 4, quarter=indice % 4 + 1, freq="Q")


def volumes_futurs(future_volume, ref: pd.Period, n_trimestres: int, volumes_passes: pd.Series) -> dict[int, float]:
    """Volume (ventes ou production) de chaque trimestre à venir ref+1 .. ref+n_trimestres.

    ``future_volume`` :
    - None : la moyenne des 4 derniers trimestres, reconduite ;
    - un nombre : volume **annuel** (réparti également sur les 4 trimestres) ;
    - ``"+5%"`` / ``"-10%"`` : évolution par an par rapport aux 12 derniers mois (composée) ;
    - un dict ``{"2027": 1_200_000, "2028Q1": 300_000}`` (ou le texte ``"2027: 1200000; 2028Q1: 300000"``) :
      par année (répartie sur ses trimestres) ou par trimestre ; un trimestre non précisé reprend la valeur du
      trimestre précédent.
    ``volumes_passes`` : volume par indice de trimestre (année × 4 + q − 1).
    """
    ref_i = _indice(ref)
    derniers = [float(volumes_passes.get(i, 0.0)) for i in range(ref_i - 3, ref_i + 1)]
    base_q = sum(derniers) / 4
    futurs = range(ref_i + 1, ref_i + n_trimestres + 1)
    if future_volume is None:
        return {i: base_q for i in futurs}
    if isinstance(future_volume, (int, float)) and not isinstance(future_volume, bool):
        return {i: float(future_volume) / 4 for i in futurs}
    if isinstance(future_volume, str) and (":" in future_volume or future_volume.strip().startswith("{")):
        future_volume = _lire_dict_volumes(future_volume)
    if isinstance(future_volume, str):
        txt = future_volume.strip().replace(" ", "").replace(",", ".")
        if txt.endswith("%"):
            taux = float(txt[:-1]) / 100
            return {i: base_q * (1 + taux) ** ((i - ref_i - 1) // 4 + 1) for i in futurs}
        return {i: float(txt) / 4 for i in futurs}
    if isinstance(future_volume, dict):
        par_q: dict[int, float] = {}
        for cle, v in future_volume.items():
            cle = str(cle).strip().upper()
            if len(cle) == 4 and cle.isdigit():
                for q in range(4):
                    par_q[int(cle) * 4 + q] = float(v) / 4
            else:
                par_q[_indice(pd.Period(cle, "Q"))] = float(v)
        out, precedent = {}, base_q
        for i in futurs:
            precedent = par_q.get(i, precedent)
            out[i] = precedent
        return out
    raise ValueError("future_volume : None, un volume annuel, '+5%' ou {'2027': volume, '2028Q1': volume}.")


def facteur_amelioration(improvement_pct: float | None, improvement_from, ref: pd.Period) -> tuple[float, int, list[str]]:
    """(multiplicateur du taux de retour, premier trimestre concerné, avertissements). Futur uniquement."""
    if not improvement_pct:
        return 1.0, _indice(ref) + 1, []
    pct = float(improvement_pct)
    if not -100 < pct < 100:
        raise ValueError("improvement_pct : entre -100 et 100 (ex. 20 = 20 % de retours en moins).")
    debut = _indice(ref) + 1 if improvement_from is None else _indice(pd.Period(str(improvement_from), "Q"))
    avert = []
    if debut <= _indice(ref):
        avert.append(f"improvement_from ({_periode(debut)}) n'est pas dans le futur : l'amélioration s'applique "
                     f"à partir de {ref + 1} (les pneus déjà fabriqués ou vendus ne changent pas).")
        debut = _indice(ref) + 1
    return 1 - pct / 100, debut, avert


def part_developpee(facteurs) -> callable:
    """G(a) : part des retours (jusqu'à l'horizon) arrivée à l'âge a, d'après les facteurs âge -> âge+1."""
    f = np.asarray(facteurs, float)
    dev = np.concatenate([np.cumprod(f[::-1])[::-1], [1.0]])

    def g(a: int) -> float:
        if a < 0:
            return 0.0
        return 1.0 / dev[min(a, len(dev) - 1)]
    return g


def intervalle_poisson(lam: float, niveau: float = 0.9) -> tuple[float, float]:
    """Intervalle approché d'un nombre de retours de moyenne lam."""
    z = {0.9: 1.645, 0.95: 1.96}.get(niveau, 1.645)
    return max(lam - z * np.sqrt(lam), 0.0), lam + z * np.sqrt(lam)


def simuler_cohorte(volume: float, taux: float, taux_tirages, mult: float, G: callable, ages, multiplier: float = 1e6,
                    niveau: float = 0.9, seed: int = 0, n: int = 400) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Courbe cumulée (ppM) d'une cohorte future : volume × taux habituel × ``mult`` × G(âge).

    Intervalle : taux tiré parmi ``taux_tirages`` (bootstrap des années mûres) + aléa de Poisson des retours.
    Renvoie (centre, bas, haut) en ppM pour chaque âge."""
    ages = np.asarray(ages, int)
    g = np.array([G(a) for a in ages])
    centre = taux * mult * g
    if volume <= 0:
        return centre, centre.copy(), centre.copy()
    rng = np.random.default_rng(seed)
    t = rng.choice(np.asarray(taux_tirages if len(taux_tirages) else [taux], float), size=n)
    inc = np.diff(np.concatenate([[0.0], g]))
    lam = np.maximum(np.outer(t * mult * volume / multiplier, inc), 0)
    cum = np.cumsum(tirage_poisson(rng, lam), axis=1) / volume * multiplier
    a_bas, a_haut = (1 - niveau) / 2 * 100, (1 + niveau) / 2 * 100
    return centre, np.percentile(cum, a_bas, axis=0), np.percentile(cum, a_haut, axis=0)


def decrire_scenario(future_volume, improvement_pct, improvement_from, debut: int) -> str:
    """Phrase courte décrivant le scénario (volume à venir, amélioration)."""
    if isinstance(future_volume, str) and (":" in future_volume or future_volume.strip().startswith("{")):
        future_volume = _lire_dict_volumes(future_volume)
    if future_volume is None:
        v = "volume à venir = celui des 12 derniers mois"
    elif isinstance(future_volume, str) and future_volume.strip().endswith("%"):
        v = f"volume à venir : {future_volume.strip()} par an"
    elif isinstance(future_volume, dict):
        v = "volume à venir : " + ", ".join(f"{k} = {_millier(x)}" for k, x in future_volume.items())
    else:
        v = f"volume à venir : {_millier(future_volume)} par an"
    if improvement_pct:
        sens = "moins" if float(improvement_pct) > 0 else "plus"
        v += f" ; {abs(float(improvement_pct)):g} % de retours en {sens} à partir de {_periode(debut)}"
    return v


def _millier(x) -> str:
    try:
        return f"{float(x):,.0f}".replace(",", " ")
    except (TypeError, ValueError):
        return str(x)


def taux_futurs(infos: dict) -> list[float]:
    """Taux possibles d'une cohorte future : ppM final des cohortes mûres (dispersion réelle d'une cohorte à
    l'autre) s'il y en a au moins 3, sinon l'incertitude sur le taux habituel (bootstrap)."""
    ult = infos.get("ppm_ultimes") or []
    if len(ult) >= 3:
        return list(ult)
    return list(infos.get("ppm_habituel_tirages") or [infos.get("ppm_habituel") or 0.0])


def _lire_dict_volumes(texte: str) -> dict:
    """'2027: 1200000; 2028: 1300000' ou JSON -> dict."""
    import json
    t = texte.strip()
    if t.startswith("{"):
        try:
            return json.loads(t)
        except json.JSONDecodeError:
            t = t.strip("{}")
    out = {}
    for morceau in t.replace("\n", ";").split(";"):
        if ":" in morceau:
            k, v = morceau.split(":", 1)
            out[k.strip().strip("'\"")] = float(v.strip().replace(" ", "").replace(",", "."))
    if not out:
        raise ValueError("future_volume : format attendu '2027: 1200000; 2028: 1300000'.")
    return out
