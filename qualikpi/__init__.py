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
"""
from . import kpis  # noqa: F401  (enregistre les KPI)
from .core import QualityKPI
from .kpis import *  # noqa: F401,F403
from .registry import REGISTRY, get_kpi, kpi, list_kpis
from .result import KPIResult
from .schema import CANONICAL, ColumnMapping

__version__ = "0.1.0"
__all__ = ["QualityKPI", "KPIResult", "ColumnMapping", "CANONICAL", "REGISTRY", "kpi", "get_kpi", "list_kpis",
           *kpis.__all__]
