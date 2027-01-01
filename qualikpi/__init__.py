"""qualikpi — KPI de suivi des retours clients pour un service qualité industriel.

Usage rapide ::

    from qualikpi import QualityKPI
    q = QualityKPI(returns=df_retours, production=df_prod, sales=df_ventes,
                   mapping={"returns": {"return_date": "DATE_RETOUR"}})
    q.catalog()                       # liste des KPI
    res = q.ppm(by="family", period="M")
    res.to_frame()                    # tableau pandas
    res.plot()                        # graphe plotly (kind="bar"/"line"/"table"...)
    res.to_dict()                     # JSON pour un agent

Sans données : ``q = qualikpi.demo()`` ou ``python -m qualikpi.gallery`` (page HTML de tous les KPI).
"""
from . import kpis  # noqa: F401  (enregistre les KPI)
from .core import QualityKPI
from .kpis import *  # noqa: F401,F403
from .registry import REGISTRY, get_kpi, kpi, list_kpis
from .result import KPIResult
from .schema import CANONICAL, ColumnMapping
from .report import AnalysisReport, Insight, analyse_package
from .report_cgl import analyse_cgl
from .comparaison_bayes import comparer_bayes
from .rejeu_projections import rejouer_projections

__version__ = "0.26.1"


def __getattr__(name):  # import paresseux : évite un double import avec ``python -m qualikpi.gallery``
    if name in ("demo", "build_gallery"):
        from . import gallery
        return getattr(gallery, name)
    raise AttributeError(f"module 'qualikpi' has no attribute {name!r}")
__all__ = ["QualityKPI", "demo", "build_gallery", "KPIResult", "ColumnMapping", "CANONICAL", "REGISTRY", "kpi", "get_kpi", "list_kpis",
           "analyse_package", "analyse_cgl", "comparer_bayes", "rejouer_projections", "AnalysisReport", "Insight", *kpis.__all__]
