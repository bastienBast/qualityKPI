"""Modèle TEV bayésien (reprise du ``TEVModel`` de bibeye, PyMC 5 et plus).

Modèle de « sous-population défectueuse » avec censure, pour une cohorte de fabrication :

- une proportion ``p`` (``return_probability``) des pneus reviendra un jour ;
- pour eux, le délai de retour suit une loi de Weibull (``shape``, ``scale``, décalage ``shift`` optionnel) ;
- les retours sont comptés par période d'âge (censure par intervalle) ; les pneus pas encore revenus à la date
  d'observation (``hindsight``) comptent pour « reviendra plus tard ou jamais » :
  log-vraisemblance = Σ r(a)·log[F(a+1) − F(a)] + R·log p + (N − R)·log[1 − p·F(hindsight)].

Corrections par rapport à la version bibeye :

- ``fit(approx=True)`` lève ``NotImplementedError`` au lieu de le renvoyer ;
- l'échantillonneur Metropolis ne reçoit plus ``target_accept`` / ``max_treedepth`` (refusés) ;
- ``coarse_fit`` ne dépend plus de la forme des résidus de ``lstsq`` ;
- les priors ne passent plus par ``eval()`` : valeur fixe, ou couple (loi autorisée, paramètres) ;
- diagnostics de convergence (R-hat, taille d'échantillon effective, divergences) après chaque ajustement ;
- échantillonnage par défaut allégé (4 chaînes × (1 000 + 1 000)) : largement suffisant pour 3 paramètres.

PyMC n'est importé qu'à l'ajustement : ``pip install qualikpi[bayes]``.
"""
from __future__ import annotations

import logging

import numpy as np
import scipy.stats as st
from scipy.linalg import lstsq

__all__ = ["TEVModel", "PRIORS_AUTORISES", "weibull_cdf", "bernard_cdf", "beta_fitter", "lognormal_fitter"]

#: lois utilisables comme prior (aucun ``eval`` : seules ces lois de PyMC sont acceptées)
PRIORS_AUTORISES = ("Uniform", "Beta", "LogNormal", "Gamma", "HalfNormal", "TruncatedNormal", "Normal", "Exponential")

#: seuils de convergence par défaut
SEUILS_CONVERGENCE = {"r_hat": 1.01, "ess": 400, "part_divergences": 0.01}
#: la taille d'échantillon effective exigée ne dépasse jamais ce quart des tirages (petits échantillonnages)
_ESS_PART_MAX = 0.25


def _pymc():
    try:
        import arviz as az
        import pymc as pm
    except ImportError as exc:                       # pragma: no cover - dépend de l'environnement
        raise ImportError("Le modèle TEV bayésien (MCMC) demande PyMC : pip install qualikpi[bayes] "
                          "(ou pip install pymc arviz).") from exc
    return pm, az


def weibull_cdf(x, scale, shape, shift=0.0):
    """Fonction de répartition de Weibull (numpy), nulle avant ``shift``."""
    z = np.clip((np.asarray(x, float) - shift) / scale, 0.0, None)
    return 1.0 - np.exp(-np.power(z, shape))


def _weibull_cdf_pt(x, scale, shape, shift):
    """Même fonction en PyTensor (utilisée dans la vraisemblance)."""
    import pytensor.tensor as pt
    z = pt.maximum((x - shift) / scale, 0.0)
    return 1.0 - pt.exp(-pt.power(z, shape))


def bernard_cdf(counts) -> np.ndarray:
    """Rangs médians de Bernard sur des comptages par période : (cumul − 0,3) / (total + 0,4).

    C'est ce que bibeye appelait ``kaplan_meier_cdf(..., data_format="counts")`` ; sert seulement à initialiser
    les chaînes (la censure n'y est pas prise en compte)."""
    counts = np.asarray(counts, float)
    return (np.cumsum(counts) - 0.3) / (counts.sum() + 0.4)


def beta_fitter(s) -> dict:
    """Paramètres d'une loi bêta ajustée par les moments sur un échantillon de proportions, avec garde-fous.

    Variance nulle ou trop grande (paramètres négatifs) : prior faible centré sur la moyenne (une pseudo-observation).
    """
    s = np.asarray(s, float)
    s = s[np.isfinite(s)]
    m = float(np.clip(s.mean() if s.size else 0.5, 1e-9, 1 - 1e-9))
    v = float(s.var()) if s.size > 1 else 0.0
    k = m * (1 - m) / v - 1 if v > 0 else np.nan
    if not np.isfinite(k) or k <= 0:
        k = 1.0 / min(m, 1 - m)                       # prior faible
    return {"alpha": m * k, "beta": (1 - m) * k}


def lognormal_fitter(s) -> dict:
    """Paramètres ``mu`` / ``sigma`` d'une loi log-normale ajustée par les moments (PyMC : ``pm.LogNormal``)."""
    s = np.asarray(s, float)
    s = s[np.isfinite(s) & (s > 0)]
    mu = float(s.mean())
    sigma = float(s.std()) or 0.1 * mu
    var_log = np.log(1 + (sigma / mu) ** 2)
    return {"mu": float(np.log(mu) - 0.5 * var_log), "sigma": float(np.sqrt(var_log))}


def _likelihood(p, shift, shape, scale, counts, n_returns, n_sales, periods, hindsight):
    """Log-vraisemblance du modèle (PyTensor)."""
    import pytensor.tensor as pt
    f_hi = _weibull_cdf_pt(periods + 1.0, scale, shape, shift)
    f_lo = _weibull_cdf_pt(periods + 0.0, scale, shape, shift)
    like = pt.sum(counts * pt.log(pt.maximum(f_hi - f_lo, 1e-300)))
    like += n_returns * pt.log(p)
    like += (n_sales - n_returns) * pt.log(1.0 - p * _weibull_cdf_pt(float(hindsight), scale, shape, shift))
    return like


class TEVModel:
    """Modèle TEV bayésien d'une cohorte : proportion de retours ``p`` × délai de retour Weibull, avec censure.

    Parameters
    ----------
    returns : retours par période d'âge (0, 1, 2…) de la cohorte.
    n_sales : nombre de pneus de la cohorte (production).
    hindsight : nombre de périodes observées (≤ len(returns)).
    """

    def __init__(self, returns, n_sales, hindsight):
        self._returns = np.asarray(returns, dtype=float).ravel().round().astype(int)
        self._n_sales = float(n_sales)
        self._hindsight = int(min(hindsight, self._returns.size))
        self.traces: dict[str, np.ndarray] = {}
        self.convergence: dict = {}
        self.idata = None
        self._fitted = False

    # ------------------------------------------------------------------ initialisation des chaînes
    def coarse_fit(self) -> tuple[float, float, float]:
        """Ajustement grossier sur un graphe de Weibull (rangs médians), pour démarrer les chaînes.

        Renvoie ``(shape, scale, return_probability)``."""
        r = self._returns[: self._hindsight]
        idx = np.flatnonzero(r)
        n_returns = float(r.sum())
        p = n_returns / self._n_sales if self._n_sales > 0 else 1e-6
        if idx.size < 2:
            return 1.0, float(max(self._hindsight, 1)), float(np.clip(p, 1e-6, 1.0))
        periods = idx + 0.5
        cdf = bernard_cdf(r[idx])
        A = np.vstack([np.log(periods), np.ones_like(periods)]).T
        best = None
        for k in (1.0, 2.0, 3.0):                         # part des retours déjà vue : 100 %, 50 %, 33 %
            if p * k > 1.0:
                break
            y = np.log(-np.log(1.0 - cdf / k))
            x_, *_ = lstsq(A, y)
            err = float(np.sum((A @ x_ - y) ** 2))
            if best is None or err < best[0]:
                best = (err, x_, p * k)
        if best is None:
            return 1.0, float(max(self._hindsight, 1)), float(np.clip(p, 1e-6, 1.0))
        _, x_, rp = best
        shape = max(float(x_[0]), 0.1)
        scale = float(np.exp(-x_[1] / shape))
        return shape, scale, float(np.clip(rp, 1e-9, 1.0))

    # ------------------------------------------------------------------ priors
    @staticmethod
    def _prior(pm, nom, spec, defaut, initval):
        """Prior d'un paramètre : nombre (valeur fixe), (loi, paramètres) ou None (défaut)."""
        if spec is None:
            loi, params = defaut
        elif isinstance(spec, (int, float, np.floating, np.integer)):
            return float(spec)                            # paramètre fixé (ex. repli : forme / échelle du groupe)
        elif isinstance(spec, (tuple, list)) and len(spec) == 2 and isinstance(spec[1], dict):
            loi, params = spec
        else:
            raise ValueError(f"prior '{nom}' : nombre, (loi, paramètres) ou None attendu, pas {spec!r}. "
                             f"Lois autorisées : {', '.join(PRIORS_AUTORISES)}.")
        if loi not in PRIORS_AUTORISES:
            raise ValueError(f"prior '{nom}' : loi {loi!r} non autorisée ({', '.join(PRIORS_AUTORISES)}).")
        return getattr(pm, loi)(nom, initval=initval, **params)

    # ------------------------------------------------------------------ ajustement
    def fit(self, priors: dict | None = None, approx: bool = False, draws: int = 1000, tune: int = 1000,
            chains: int = 4, cores: int | None = None, max_n_seed_tries: int = 2, nuts_sampling: bool = True,
            target_accept: float = 0.9, max_treedepth: int = 10, random_seed=None, progressbar: bool = False,
            verbose: bool = False, seuils: dict | None = None, rappel=None) -> "TEVModel":
        """Ajuste le modèle par MCMC.

        ``priors`` : dictionnaire facultatif ``{"shift" | "shape" | "scale" | "return_probability": spec}`` où
        ``spec`` vaut un nombre (paramètre fixé) ou ``("Beta", {"alpha": 2, "beta": 5000})`` (loi de
        :data:`PRIORS_AUTORISES`). Par défaut : uniformes larges autour de l'ajustement grossier, ``shift`` = 0.

        Après échantillonnage, ``self.convergence`` contient ``ok``, ``r_hat``, ``ess``, ``divergences``.
        ``rappel(fait, total)`` : appelé pendant l'échantillonnage (tirages faits, toutes chaînes, chauffe comprise,
        sur ``chains × (tune + draws)``), pour suivre l'avancement.
        """
        if approx:
            raise NotImplementedError("approx=True : l'approximation normale de PyMC 2 n'existe plus.")
        pm, az = _pymc()
        priors = dict(priors or {})
        seuils = {**SEUILS_CONVERGENCE, **(seuils or {})}
        logging.getLogger("pymc").setLevel("INFO" if verbose else "ERROR")

        r = self._returns[: self._hindsight]
        periods = np.flatnonzero(r).astype(float)
        counts = r[periods.astype(int)].astype(float)
        n_returns = float(counts.sum())
        if n_returns > 0:
            shape0, scale0, p0 = self.coarse_fit()
        else:
            shape0, scale0, p0 = 1.0, float(max(self._hindsight, 1)), 1e-6
        rng = np.random.default_rng(random_seed)
        erreur = None
        for essai in range(max(1, max_n_seed_tries)):
            f = 1.0 if essai == 0 else float(rng.uniform(0.5, 2.0))   # nouvelles valeurs de départ
            s0, c0, q0 = shape0 * f, scale0 * f, float(np.clip(p0 * f, 1e-9, 0.999))
            with pm.Model() as model:
                shift = self._prior(pm, "shift", priors.get("shift", 0.0), ("Uniform", {}), 0.0)
                shape = self._prior(pm, "shape", priors.get("shape"),
                                    ("Uniform", {"lower": s0 * 0.1, "upper": s0 * 10}), s0)
                scale = self._prior(pm, "scale", priors.get("scale"),
                                    ("Uniform", {"lower": c0 * 0.1, "upper": c0 * 10}), c0)
                p = self._prior(pm, "return_probability", priors.get("return_probability"),
                                ("Uniform", {"lower": 0.0, "upper": 1.0}), q0)
                pm.Potential("tev", _likelihood(p, shift, shape, scale, counts, n_returns, self._n_sales,
                                                periods, self._hindsight))
                libres = [v for v in model.free_RVs]
                if not libres:
                    raise ValueError("TEVModel : tous les paramètres sont fixés, rien à ajuster.")
                step = (pm.NUTS(vars=libres, target_accept=target_accept, max_treedepth=max_treedepth)
                        if nuts_sampling else pm.Metropolis(vars=libres))
                graine = None if random_seed is None else int(random_seed) + essai
                suivi_tirages = None
                if rappel is not None:
                    total_tirages, compte = int(chains) * (int(tune) + int(draws)), [0]

                    def suivi_tirages(**_):
                        compte[0] += 1
                        if compte[0] % max(1, total_tirages // 100) == 0:    # au plus une centaine de signaux
                            rappel(min(compte[0], total_tirages), total_tirages)
                try:
                    idata = pm.sample(draws=int(draws), tune=int(tune), chains=int(chains), cores=cores, step=step,
                                      random_seed=graine, progressbar=progressbar, compute_convergence_checks=False,
                                      callback=suivi_tirages)
                except Exception as exc:                    # SamplingError, valeurs de départ invalides…
                    erreur = exc
                    continue
            self.idata = idata
            self._lire_traces(idata, {"shift": shift, "shape": shape, "scale": scale, "return_probability": p})
            self.convergence = self._diagnostics(az, idata, [v.name for v in libres], int(draws) * int(chains),
                                                 seuils)
            self.convergence["essais"] = essai + 1
            self._fitted = True
            if self.convergence["ok"]:
                break
        if not self._fitted:
            raise RuntimeError(f"TEVModel : échantillonnage impossible après {max_n_seed_tries} essais : {erreur}")
        return self

    def _lire_traces(self, idata, noeuds: dict):
        post = idata.posterior
        n = post.sizes["chain"] * post.sizes["draw"]
        for nom, noeud in noeuds.items():
            if nom in post:
                self.traces[nom] = post[nom].values.reshape(-1)
            else:
                self.traces[nom] = np.full(n, float(noeud))

    @staticmethod
    def _diagnostics(az, idata, libres, n_total, seuils) -> dict:
        import warnings
        try:
            with warnings.catch_warnings(), np.errstate(all="ignore"):
                warnings.simplefilter("ignore")
                rh = [float(az.rhat(idata, var_names=[v])[v]) for v in libres]
                es = [float(az.ess(idata, var_names=[v])[v]) for v in libres]
            rhat = float(max(rh)) if all(np.isfinite(rh)) else float("nan")
            ess = float(min(es)) if all(np.isfinite(es)) else float("nan")
        except Exception:                                    # une seule chaîne, etc.
            rhat, ess = float("nan"), float("nan")
        ess_min = min(seuils["ess"], _ESS_PART_MAX * n_total)
        div = int(idata.sample_stats["diverging"].values.sum()) if "diverging" in idata.sample_stats else 0
        ok = (np.isfinite(rhat) and rhat <= seuils["r_hat"] and np.isfinite(ess) and ess >= ess_min
              and div <= seuils["part_divergences"] * n_total)
        return {"ok": bool(ok), "r_hat": rhat, "ess": ess, "divergences": div}

    # ------------------------------------------------------------------ prédiction
    def _fit_check(self):
        if not self._fitted:
            raise RuntimeError("Modèle non ajusté : appeler fit() d'abord.")

    def get_parameters_posterior_sample(self) -> dict:
        """Tirages a posteriori : ``shift``, ``shape``, ``scale``, ``return_probability``."""
        self._fit_check()
        return dict(self.traces)

    def predict(self, ages, factor=1.0, cumulated: bool = False, population: bool = True) -> np.ndarray:
        """Retours (cumulés) prédits aux âges demandés, un tirage par ligne : forme (tirages, âges).

        Comme dans bibeye : avec ``cumulated`` et ``population``, les âges déjà observés reprennent les retours
        constatés et les âges suivants ajoutent n · p · (F(âge) − F(hindsight)). ``factor="n_sales"`` donne des
        nombres de retours, ``factor=1e6`` des ppM."""
        self._fit_check()
        if isinstance(factor, str) and factor == "n_sales":
            factor = self._n_sales
        ages = np.ravel(ages).astype(float)[None, :]
        t = self.traces
        shift, shape, scale, p = (t[k][:, None] for k in ("shift", "shape", "scale", "return_probability"))
        F = lambda a: weibull_cdf(a, scale, shape, shift)          # noqa: E731
        if cumulated:
            if population:
                h = self._hindsight
                passe = np.concatenate([[0.0], np.cumsum(self._returns[:h])]) / self._n_sales
                idx = np.clip(ages.ravel(), 0, h).astype(int)
                out = np.repeat((factor * passe[idx])[None, :], p.shape[0], axis=0)
                apres = ages.ravel() > h
                if apres.any():
                    n_ret = float(self._returns[:h].sum())
                    out[:, apres] = factor * (n_ret + self._n_sales * p * (F(ages[:, apres]) - F(float(h)))) \
                        / self._n_sales
                return out
            return factor * p * F(ages)
        return factor * p * (F(ages + 1.0) - F(ages))

    def summary(self, horizon: int, confidence: float = 0.95) -> dict:
        """PPM cumulé à ``horizon`` (médiane et intervalle) et paramètres médians."""
        pred = self.predict(np.arange(horizon + 1), factor=1e6, cumulated=True)[:, -1]
        a = (1 - confidence) / 2
        lo, med, hi = np.quantile(pred, [a, 0.5, 1 - a])
        t = self.traces
        return {"ppm_lower": float(lo), "ppm_median": float(med), "ppm_upper": float(hi),
                "shape": float(np.median(t["shape"])), "scale": float(np.median(t["scale"])),
                "return_probability": float(np.median(t["return_probability"])), **self.convergence}

    @staticmethod
    def generate_returns(shape, scale, return_probability, n_periods, n_sales, seed=None) -> np.ndarray:
        """Jeu de retours simulé (tests) : retours par période d'âge."""
        rng = np.random.default_rng(seed)
        n_sales = int(n_sales)
        revient = rng.random(n_sales) < return_probability
        delais = st.weibull_min(shape, scale=scale).rvs(int(revient.sum()), random_state=rng)
        counts, _ = np.histogram(delais, bins=np.arange(int(n_periods) + 1))
        return counts
