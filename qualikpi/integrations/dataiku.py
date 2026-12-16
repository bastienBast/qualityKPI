"""Intégration Dataiku DSS : chargement des datasets et outil pour agents (Agent Tools).

Deux usages :

1. **Recette / notebook / webapp** ::

       from qualikpi.integrations.dataiku import kpi_from_datasets
       res = kpi_from_datasets("ppm", datasets={"returns": "RETOURS", "production": "PROD"},
                               params={"by": "family"})

2. **Agent** : la classe ``QualityKPITool`` est un outil d'agent Dataiku prêt à l'emploi
   (``dataiku.llm.agent_tools.BaseAgentTool``). Voir ``examples/dataiku_agent_tool.py``.

La logique de l'outil (``handle_tool_call``) est une fonction pure, testable hors Dataiku.
"""
from __future__ import annotations

import json
from typing import Any

import pandas as pd

from ..core import QualityKPI
from ..registry import REGISTRY, get_kpi
from ..result import KPIResult
from ..schema import ColumnMapping


# ------------------------------------------------------------------ chargement
def load_tables(datasets: dict[str, str], project_key: str | None = None,
                columns: dict[str, list[str]] | None = None) -> dict[str, pd.DataFrame]:
    """Charge des datasets Dataiku : ``{"returns": "NOM_DATASET", ...}`` -> DataFrames."""
    import dataiku  # import tardif : la lib reste utilisable hors DSS

    out = {}
    for table, ds_name in datasets.items():
        ds = dataiku.Dataset(ds_name, project_key=project_key) if project_key else dataiku.Dataset(ds_name)
        cols = (columns or {}).get(table)
        out[table] = ds.get_dataframe(columns=cols) if cols else ds.get_dataframe()
    return out


def kpi_from_datasets(kpi: str, datasets: dict[str, str], params: dict | None = None,
                      mapping: dict | ColumnMapping | None = None, project_key: str | None = None) -> KPIResult:
    tables = load_tables(datasets, project_key)
    return QualityKPI(**tables, mapping=mapping).compute(kpi, **(params or {}))


def mapping_from_project_variable(var_name: str = "qualikpi_mapping") -> ColumnMapping:
    """Lit le mapping de colonnes depuis une variable de projet Dataiku (JSON)."""
    import dataiku

    v = dataiku.get_custom_variables().get(var_name, "{}")
    return ColumnMapping.from_dict(json.loads(v) if isinstance(v, str) else v)


# ------------------------------------------------------------------ outil d'agent (logique pure)
def tool_descriptor(kpis: list[str] | None = None, available_tables: list[str] | None = None) -> dict:
    """Descripteur d'outil (description + inputSchema JSON) pour un agent LLM."""
    names = [n for n in (kpis or list(REGISTRY))
             if available_tables is None or all(t in available_tables for t in get_kpi(n).requires)]
    catalog = "\n".join(
        f"- {n} : {REGISTRY[n].description} Paramètres : "
        + (", ".join(f"{p} ({i.get('description', '')})" for p, i in REGISTRY[n].params.items()) or "aucun")
        for n in names)
    return {
        "description": (
            "Calcule des KPI qualité sur les retours clients (PPM, coût de non-qualité, délai de détection, "
            "exposition latente, projection à maturité, récidive, indice de silence...). "
            "Utilise action='list' pour obtenir le catalogue, action='compute' pour calculer un KPI, "
            "action='package' pour le rapport complet d'un périmètre comparé à sa famille "
            "(params : perimeter={colonne: valeur}, within, ref_quarter).\n"
            f"KPI disponibles :\n{catalog}"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "compute", "summary", "package"],
                           "description": "list = catalogue ; compute = un KPI ; summary = valeurs clés de tous les "
                                          "KPI ; package = rapport complet d'un périmètre (ex. un CAI) comparé à sa "
                                          "famille, points clés en sigma."},
                "kpi": {"type": "string", "enum": names, "description": "Nom du KPI (pour action='compute')."},
                "params": {"type": "object", "description": "Paramètres du KPI (voir catalogue) ; pour package : "
                                                            "perimeter, within, ref_quarter, analyses."},
                "max_rows": {"type": "integer", "default": 30, "description": "Lignes max renvoyées."},
                "format": {"type": "string", "enum": ["json", "markdown"], "default": "json"},
            },
            "required": ["action"],
        },
    }


def handle_tool_call(args: dict, engine: QualityKPI, allowed: list[str] | None = None) -> dict[str, Any]:
    """Exécute un appel d'outil. Ne lève jamais : renvoie {'error': ...} pour que l'agent puisse corriger."""
    action = args.get("action", "compute")
    allowed = allowed or engine.available
    try:
        if action == "list":
            return {"kpis": [
                {"name": n, "label": REGISTRY[n].label, "description": REGISTRY[n].description,
                 "parameters": REGISTRY[n].json_schema()} for n in allowed]}
        if action == "summary":
            s = engine.summary(allowed)
            return {"summary": json.loads(s.to_json(orient="records", force_ascii=False))}
        if action == "package":  # rapport complet d'un périmètre comparé à sa famille
            from ..report import analyse_package

            params = args.get("params") or {}
            if isinstance(params, str):
                params = json.loads(params)
            rep = analyse_package(engine, **params)
            if args.get("format") == "markdown":
                return {"markdown": rep.to_markdown(), "headline": rep.headline}
            return rep.to_dict()
        name = args.get("kpi")
        if name not in allowed:
            return {"error": f"KPI '{name}' indisponible. Choix : {allowed}"}
        params = args.get("params") or {}
        if isinstance(params, str):
            params = json.loads(params)
        res = engine.compute(name, **params)
        max_rows = int(args.get("max_rows", 30))
        if args.get("format") == "markdown":
            return {"kpi": name, "value": res.value, "unit": res.unit, "markdown": res.to_markdown(max_rows)}
        return res.to_dict(max_rows=max_rows)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}",
                "hint": "Vérifie les noms de colonnes/paramètres avec action='list'."}


# ------------------------------------------------------------------ classe Dataiku
try:  # pragma: no cover - dépend de l'environnement DSS
    from dataiku.llm.agent_tools import BaseAgentTool
except Exception:  # noqa: BLE001
    BaseAgentTool = object  # type: ignore[assignment,misc]


class QualityKPITool(BaseAgentTool):  # type: ignore[misc,valid-type]
    """Outil d'agent Dataiku.

    Configuration attendue (dict ``config``) ::

        {
          "datasets": {"returns": "RETOURS_CLIENTS", "production": "PRODUCTION_LOTS", "sales": "VENTES"},
          "mapping": {"returns": {"return_date": "DATE_RETOUR"}},   # optionnel
          "kpis": ["ppm", "latent_exposure", "maturity_projection"],  # optionnel : restreindre
          "defaults": {"causal_resolution_rate": {"levels": ["step", "machine"]}}  # optionnel
        }

    Les datasets sont chargés une seule fois (cache) puis réutilisés à chaque appel.
    """

    def set_config(self, config: dict, plugin_config: dict | None = None):
        self.config = config or {}
        self._engine: QualityKPI | None = None

    def _get_engine(self) -> QualityKPI:
        if self._engine is None:
            tables = load_tables(self.config["datasets"], self.config.get("project_key"))
            self._engine = QualityKPI(**tables, mapping=self.config.get("mapping"))
            for k, p in (self.config.get("defaults") or {}).items():
                self._engine.set_defaults(k, **p)
        return self._engine

    def get_descriptor(self, tool=None) -> dict:
        return tool_descriptor(self.config.get("kpis"), list(self.config.get("datasets", {})))

    def invoke(self, input: dict, trace=None) -> dict:  # noqa: A002
        args = input.get("input", input) if isinstance(input, dict) else {}
        result = handle_tool_call(args, self._get_engine(), self.config.get("kpis"))
        return {"output": result}
