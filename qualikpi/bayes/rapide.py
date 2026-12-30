"""TEV bayésien rapide (Bayes empirique), sans MCMC ni PyMC.

Même modèle que :class:`~qualikpi.bayes.tev_model.TEVModel` (proportion ``p`` × délai Weibull, censure), mais :

1. forme et échelle de la Weibull **communes** à toutes les cohortes d'un groupe (CAI, sculpture…), estimées par
   maximum de vraisemblance (``p`` de chaque cohorte profilé) ; leur incertitude vient de la courbure de la
   vraisemblance (approximation normale en log) ;
2. ``p`` propre à chaque cohorte, avec un prior bêta estimé sur les cohortes déjà avancées du groupe : une cohorte
   récente (peu de recul) est ramenée vers le niveau du groupe, une cohorte avancée garde sa valeur ;
3. loi a posteriori de ``p`` calculée exactement sur une grille (pas d'échantillonnage, pas de non-convergence),
   pour chaque tirage de (forme, échelle) : l'intervalle reprend les deux incertitudes.

Quelques secondes pour un groupe, au lieu de plusieurs minutes par cohorte en MCMC.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize

from .tev_model import weibull_cdf

__all__ = ["Cohorte", "ajuster_weibull_commun", "prior_beta", "projeter_rapide", "age_quantile", "incertitude_t90"]

_GRILLE = np.logspace(-9, np.log10(0.999), 800)          # valeurs possibles de p (échelle log)


@dataclass
class Cohorte:
    """Une cohorte de fabrication : retours par âge observé (0 … hindsight − 1) et production."""
    nom: str
    counts: np.ndarray
    n: float
    hindsight: int
    extra: dict = field(default_factory=dict)

    @property
    def retours(self) -> float:
        return float(np.asarray(self.counts, float)[: self.hindsight].sum())


class _Paquet:
    """Cohortes mises à plat une fois pour toutes : la vraisemblance s'évalue en quelques opérations vectorielles
    (une seule fonction de répartition par âge, au lieu d'une par cohorte et par âge)."""

    def __init__(self, cohortes):
        ages, nb, idx, R, n, h = [], [], [], [], [], []
        for c in cohortes:
            r = np.asarray(c.counts, float)[: c.hindsight]
            if r.sum() <= 0 or c.n <= 0:
                continue                                  # p̂ = 0 : contribution nulle
            nz = np.flatnonzero(r > 0)
            ages.append(nz)
            nb.append(r[nz])
            idx.append(np.full(nz.size, len(R)))
            R.append(r.sum())
            n.append(float(c.n))
            h.append(int(c.hindsight))
        self.vide = not R
        if self.vide:
            return
        self.ages, self.nb = np.concatenate(ages), np.concatenate(nb)
        self.R, self.n, self.h = np.array(R), np.array(n), np.array(h)
        self.grille = np.arange(int(self.h.max()) + 2, dtype=float)


def _neg_loglik_profil(theta, cohortes):
    """− log-vraisemblance profilée en ``p`` (p̂ = R / (n·F(h)), borné à 1), pour θ = (log forme, log échelle).
    ``cohortes`` : liste de :class:`Cohorte` ou :class:`_Paquet` déjà préparé."""
    pq = cohortes if isinstance(cohortes, _Paquet) else _Paquet(cohortes)
    if pq.vide:
        return -0.0
    k, lam = np.exp(theta)
    F = 1.0 - np.exp(-np.power(pq.grille / lam, k))
    Fh = F[pq.h]
    if np.any(Fh <= 0):
        return 1e300
    d = F[pq.ages + 1] - F[pq.ages]
    p = np.minimum(pq.R / (pq.n * Fh), 1 - 1e-12)
    total = np.sum(pq.nb * np.log(np.maximum(d, 1e-300))) + np.sum(pq.R * np.log(p)) \
        + np.sum((pq.n - pq.R) * np.log(np.maximum(1 - p * Fh, 1e-300)))
    return -float(total)


def _hessienne(f, x, eps=1e-3):
    n = len(x)
    H = np.zeros((n, n))
    for i in range(n):
        for j in range(i, n):
            e_i, e_j = np.eye(n)[i] * eps, np.eye(n)[j] * eps
            v = (f(x + e_i + e_j) - f(x + e_i - e_j) - f(x - e_i + e_j) + f(x - e_i - e_j)) / (4 * eps * eps)
            H[i, j] = H[j, i] = v
    return H


def ajuster_weibull_commun(cohortes: list[Cohorte], min_retours: int = 20) -> dict | None:
    """Forme et échelle communes (maximum de vraisemblance) et leur covariance (log). None si impossible."""
    utiles = [c for c in cohortes if c.retours > 0 and c.n > 0]
    if sum(c.retours for c in utiles) < min_retours or not any(c.hindsight >= 2 for c in utiles):
        return None
    h_med = float(np.median([c.hindsight for c in utiles]))
    paquet = _Paquet(utiles)
    f = lambda th: _neg_loglik_profil(th, paquet)                 # noqa: E731
    best = None
    for k0 in (0.8, 2.0):
        for l0 in (h_med, h_med * 4):
            res = minimize(f, np.log([k0, max(l0, 0.5)]), method="Nelder-Mead",
                           options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 4000})
            if np.isfinite(res.fun) and (best is None or res.fun < best.fun):
                best = res
    if best is None:
        return None
    theta = best.x
    k, lam = np.exp(theta)
    if not (0.05 < k < 50 and 1e-3 < lam < 1e6):
        return None
    cov, statut = None, "ok"
    try:
        H = _hessienne(f, theta)
        cov = np.linalg.inv(H)
        if not np.all(np.isfinite(cov)) or np.any(np.linalg.eigvalsh(cov) <= 0):
            cov, statut = None, "courbure non exploitable (forme / échelle sans incertitude)"
    except np.linalg.LinAlgError:
        cov, statut = None, "courbure non exploitable (forme / échelle sans incertitude)"
    return {"shape": float(k), "scale": float(lam), "theta": theta, "cov": cov, "statut": statut,
            "retours": float(sum(c.retours for c in utiles)), "cohortes": len(utiles)}


def prior_beta(cohortes: list[Cohorte], shape: float, scale: float, maturite_min: float = 0.5,
               dispersion_min: float = 0.3) -> dict:
    """Prior bêta de ``p`` estimé sur les cohortes avancées (part déjà vue F(h) ≥ ``maturite_min``).

    Moyenne = p pondéré par la production ; dispersion = variance entre cohortes, bruit binomial retiré.
    ``dispersion_min`` : écart relatif minimal supposé entre cohortes (coefficient de variation). Il borne la
    force du prior pour qu'une cohorte récente qui dérive ne soit jamais entièrement ramenée au niveau du
    groupe. Moins de 3 cohortes avancées : prior faible (une pseudo-observation) centré sur le niveau du groupe."""
    p_hat, poids, bruit = [], [], []
    tot_R = tot_nF = 0.0
    for c in cohortes:
        Fh = float(weibull_cdf(float(c.hindsight), scale, shape))
        if c.n <= 0 or Fh <= 0:
            continue
        tot_R += c.retours
        tot_nF += c.n * Fh
        if Fh >= maturite_min:
            ph = min(c.retours / (c.n * Fh), 1.0)
            p_hat.append(ph)
            poids.append(c.n)
            bruit.append(max(ph, 1e-12) * (1 - ph) / (c.n * Fh))
    m = float(np.clip(tot_R / tot_nF if tot_nF > 0 else 1e-6, 1e-9, 0.5))
    faible = {"alpha": 1.0, "beta": (1 - m) / m, "mean": m, "force": "faible", "cohortes_avancees": len(p_hat),
              "cv_entre_cohortes": None}
    if len(p_hat) < 3:
        return faible
    p_hat, w = np.array(p_hat), np.array(poids, float)
    mw = float(np.clip(np.average(p_hat, weights=w), 1e-9, 0.5))
    v_entre = float(np.average((p_hat - mw) ** 2, weights=w)) - float(np.mean(bruit))
    cv = float(np.sqrt(v_entre) / mw) if v_entre > 0 else 0.0     # écart relatif réel entre cohortes
    if v_entre <= 0:
        kappa = 1e9                                                  # cohortes homogènes : prior très informatif
    else:
        kappa = mw * (1 - mw) / v_entre - 1
    kappa_max = (1 - mw) / (mw * dispersion_min ** 2) - 1
    kappa = float(np.clip(kappa, 1.0 / mw, max(kappa_max, 1.0 / mw)))
    return {"alpha": mw * kappa, "beta": (1 - mw) * kappa, "mean": mw, "force": "estimée",
            "cohortes_avancees": len(p_hat), "cv_entre_cohortes": cv}


_POINTS = 240                                            # points de la grille resserrée sur la loi a posteriori


def _grille_utile(R, n, Fh, alpha, beta):
    """Grille log de p resserrée là où la loi a posteriori a sa masse, pour tous les F(h) tirés : de 1/40 du mode
    le plus bas à 40 fois le plus haut (et la zone du prior). Même calcul que sur la grille complète, sur moins de
    points inutiles."""
    from scipy.stats import beta as loi_beta

    Fh = np.asarray(Fh, float)
    f_min, f_max = max(float(Fh.min()), 1e-12), max(float(Fh.max()), 1e-12)
    a, b = R + alpha, (n - R) + beta
    centre_bas = a / (a + b * f_max / max(f_min, 1e-12) + n * f_max)
    centre_haut = a / (alpha + beta + n * f_min) if n * f_min > 0 else 0.5
    lo, hi = centre_bas / 40, max(centre_haut * 40, centre_bas * 40)
    try:
        lo = min(lo, float(loi_beta.ppf(1e-6, alpha, beta)))
        hi = max(hi, float(loi_beta.ppf(1 - 1e-6, alpha, beta)) if R == 0 else hi)
    except (ValueError, FloatingPointError):
        pass
    lo, hi = float(np.clip(lo, _GRILLE[0], 0.5)), float(np.clip(hi, lo * 1.01, _GRILLE[-1]))
    return np.logspace(np.log10(lo), np.log10(hi), _POINTS)


def _tirer_p(R, n, Fh, alpha, beta, rng):
    """Un tirage de p par valeur de F(h) (vecteur), depuis la loi a posteriori calculée sur une grille."""
    grille = _grille_utile(R, n, Fh, alpha, beta)
    g = grille[None, :]
    Fh = np.asarray(Fh, float)[:, None]
    fixe = (R + alpha - 1) * np.log(grille) + (beta - 1) * np.log1p(-grille) + np.log(grille)   # + log g : échelle log
    logp = fixe[None, :] + (n - R) * np.log(np.maximum(1 - g * Fh, 1e-300))
    logp -= logp.max(axis=1, keepdims=True)
    w = np.exp(logp)
    cdf = np.cumsum(w, axis=1)
    cdf /= cdf[:, -1:]
    u = rng.random((Fh.shape[0], 1))
    i = np.minimum((cdf < u).sum(axis=1), grille.size - 1)
    pas = np.log(grille[1] / grille[0])
    return np.minimum(grille[i] * np.exp(rng.uniform(-pas / 2, pas / 2, i.size)), 0.999)


def avec_aleas(courbe: np.ndarray, h: int, rng) -> np.ndarray:
    """Ajoute l'aléa des retours à venir à des courbes de retours **attendus** cumulés (tirages × âges, en
    nombre de retours) : au-delà de l'âge ``h`` (déjà observé), chaque accroissement attendu devient un tirage
    de Poisson. La médiane bouge à peine ; l'intervalle couvre alors le nombre de retours réellement constaté,
    pas seulement leur espérance."""
    if courbe.shape[1] <= h + 1:
        return courbe
    inc = np.clip(np.diff(courbe[:, h:], axis=1), 0, None)
    out = courbe.copy()
    out[:, h + 1:] = courbe[:, [h]] + np.cumsum(rng.poisson(inc), axis=1)
    return out


def projeter_rapide(cohortes: list[Cohorte], horizon: int, weib: dict, prior: dict, confidence: float = 0.95,
                    n_tirages: int = 1000, seed: int = 0, retour_tirages: bool = False, aleas: bool = True):
    """PPM cumulé à ``horizon`` de chaque cohorte (médiane et intervalle) et courbe par âge.

    ``aleas`` (défaut) : intervalle **de prédiction** — incertitude sur le taux de retours et la loi de délai,
    plus l'aléa des retours à venir (Poisson) ; c'est ce qui se compare à la réalité. ``aleas=False`` : ancien
    intervalle, sur la seule espérance (plus étroit, trop confiant face aux retours réellement constatés).

    ``retour_tirages=True`` : renvoie aussi les tirages (``shapes``, ``scales`` communs, ``p`` et ``courbes`` en
    nombre de retours, par cohorte) pour additionner des cohortes tirage par tirage (vue par année)."""
    rng = np.random.default_rng(seed)
    if weib.get("cov") is not None:
        th = rng.multivariate_normal(weib["theta"], weib["cov"], size=n_tirages)
        shapes, scales = np.exp(th[:, 0]), np.exp(th[:, 1])
    else:
        shapes = np.full(n_tirages, weib["shape"])
        scales = np.full(n_tirages, weib["scale"])
    a = (1 - confidence) / 2
    ages = np.arange(horizon + 1, dtype=float)
    sorties, tirages_p, tirages_c = [], [], []
    for c in cohortes:
        r = np.asarray(c.counts, float)[: c.hindsight]
        R = float(r.sum())
        h = int(c.hindsight)
        Fh = weibull_cdf(float(h), scales, shapes)
        p = _tirer_p(R, c.n, Fh, prior["alpha"], prior["beta"], rng) if c.n > 0 else np.zeros(n_tirages)
        tirages_p.append(p)
        passe = np.concatenate([[0.0], np.cumsum(r)])
        courbe = np.empty((n_tirages, ages.size))
        for j, age in enumerate(ages):
            if age <= h:
                courbe[:, j] = passe[int(age)]
            else:
                courbe[:, j] = R + c.n * p * (weibull_cdf(age, scales, shapes) - Fh)
        if aleas and c.n > 0:
            courbe = avec_aleas(courbe, min(h, ages.size - 1), rng)
        tirages_c.append(courbe)
        courbe = courbe / c.n * 1e6 if c.n > 0 else np.full_like(courbe, np.nan)
        lo, med, hi = np.quantile(courbe, [a, 0.5, 1 - a], axis=0)
        sorties.append({
            "ppm_lower": float(lo[-1]), "ppm_median": float(med[-1]), "ppm_upper": float(hi[-1]),
            "return_probability": float(np.median(p)), "return_probability_lower": float(np.quantile(p, a)),
            "return_probability_upper": float(np.quantile(p, 1 - a)),
            "shape": float(np.median(shapes)), "scale": float(np.median(scales)),
            "courbe": {"median": med.round(3).tolist(), "lower": lo.round(3).tolist(),
                       "upper": hi.round(3).tolist()},
        })
    if retour_tirages:
        return sorties, {"shapes": shapes, "scales": scales, "p": tirages_p, "courbes": tirages_c}
    return sorties


def age_quantile(q: float, shape: float, scale: float) -> float:
    """Âge auquel la part ``q`` des retours (de ceux qui reviendront) est arrivée : q = 0,9 donne le T90."""
    return float(scale * (-np.log(1 - q)) ** (1 / shape))


def incertitude_t90(weib: dict, confidence: float = 0.95) -> float:
    """Incertitude relative sur le T90 (demi-largeur de l'intervalle, ex. 0,2 = ± 20 %). Infinie sans courbure."""
    if not weib or weib.get("cov") is None:
        return float("inf")
    from scipy.stats import norm
    c = np.log(-np.log(0.1))
    grad = np.array([-c / weib["shape"], 1.0])                     # log T90 = log échelle + c / forme
    sd = float(np.sqrt(max(grad @ weib["cov"] @ grad, 0.0)))
    return float(np.expm1(norm.ppf(0.5 + confidence / 2) * sd))
