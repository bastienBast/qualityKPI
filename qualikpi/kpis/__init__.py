"""Import des modules = enregistrement des KPI dans le registre."""
from .. import figures  # noqa: F401  (déclare les graphes spécifiques des analyses)
from .base import closure_time, cost_of_poor_quality, eb_shrink, ppm
from .field import (cohort_curves, detection_delay, fit_weibull, latent_exposure, maturity_projection,
                    weibull_cdf)
from .process import alert_precision, causal_resolution_rate, deployment_delay, nff_rate, recurrence_rate
from .rates import (constant_exposure, drift_summary, iqle, law_l, law_l_scores, parse_quarter, tev,
                    tev_drift, tev_limits)
from .tev_compare import compare_tev, gap_summary, tev_compare, tev_compare_figures
from .signals import concentration, risk_priority, silence_index
from .analyses import (anomaly_matrix, chain_ladder, cusum, defect_emergence, funnel, mix_rate,
                       production_changepoint, seasonality)
from .divein import criteria_correlation, criteria_screening, influential_strata, returns_flow, split_target
from .tev_bayes import tev_bayes
from .cgl import cgl_completion, cgl_materials, cgl_production_check, cgl_returns, cgl_tables, material_tables

__all__ = [
    "ppm", "cost_of_poor_quality", "closure_time", "eb_shrink",
    "detection_delay", "latent_exposure", "cohort_curves", "maturity_projection", "fit_weibull", "weibull_cdf",
    "causal_resolution_rate", "nff_rate", "recurrence_rate", "deployment_delay", "alert_precision",
    "silence_index", "risk_priority", "concentration",
    "iqle", "law_l", "law_l_scores", "tev", "tev_drift", "tev_limits", "drift_summary",
    "compare_tev", "gap_summary", "tev_compare", "tev_compare_figures", "constant_exposure", "parse_quarter",
    "funnel", "mix_rate", "production_changepoint", "cusum", "anomaly_matrix", "chain_ladder",
    "defect_emergence", "seasonality",
    "criteria_screening", "influential_strata", "criteria_correlation", "returns_flow", "split_target",
    "tev_bayes",
    "cgl_completion", "cgl_production_check", "cgl_materials", "cgl_returns", "cgl_tables", "material_tables",
]
