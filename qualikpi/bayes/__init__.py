"""Méthodes bayésiennes de qualikpi.

- :mod:`~qualikpi.bayes.tev_model` : ``TEVModel``, reprise corrigée du modèle TEV bayésien de bibeye (MCMC, PyMC) ;
- :mod:`~qualikpi.bayes.rapide` : même modèle en Bayes empirique (forme / échelle communes au groupe, ``p`` par
  cohorte ramené vers le groupe), sans MCMC.

Ces méthodes s'ajoutent aux méthodes existantes (``chain_ladder``, ``maturity_projection``…) sans les remplacer :
elles sont exposées par le KPI ``tev_bayes``.
"""
from .rapide import Cohorte, age_quantile, ajuster_weibull_commun, incertitude_t90, prior_beta, projeter_rapide
from .tev_model import PRIORS_AUTORISES, TEVModel, beta_fitter, bernard_cdf, lognormal_fitter, weibull_cdf

__all__ = ["TEVModel", "PRIORS_AUTORISES", "weibull_cdf", "bernard_cdf", "beta_fitter", "lognormal_fitter",
           "Cohorte", "ajuster_weibull_commun", "prior_beta", "projeter_rapide", "age_quantile",
           "incertitude_t90"]
