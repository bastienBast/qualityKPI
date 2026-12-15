"""Exemples d'intégration Dataiku DSS.

Pré-requis : un code env contenant qualikpi (+ plotly si graphes), par ex. dans les « Requested packages » :
    qualikpi @ git+https://<ton-gitlab>/<groupe>/qualikpi.git@v0.1.0
    plotly>=5

Les API d'outils d'agent varient selon la version de DSS : vérifie le nom du module
``dataiku.llm.agent_tools`` et la signature d'``invoke`` dans la doc de ta version.
"""

# =====================================================================================
# A. Recette Python / notebook : écrire un dataset de KPI
# =====================================================================================
def recipe_example():
    import dataiku
    from qualikpi import QualityKPI
    from qualikpi.integrations.dataiku import load_tables, mapping_from_project_variable

    tables = load_tables({"returns": "RETOURS_CLIENTS", "production": "PRODUCTION_LOTS", "sales": "VENTES"})
    q = QualityKPI(**tables, mapping=mapping_from_project_variable("qualikpi_mapping"))

    dataiku.Dataset("KPI_SUMMARY").write_with_schema(q.summary())
    dataiku.Dataset("KPI_EXPOSITION").write_with_schema(
        q.latent_exposure(level=["site", "machine"], weibull="auto").to_frame())


# =====================================================================================
# B. Outil d'agent (Agent Tool en Python / composant de plugin)
#    -> coller ce code comme outil Python ; la config indique les datasets à utiliser.
# =====================================================================================
from qualikpi.integrations.dataiku import QualityKPITool  # noqa: E402


class MyQualityTool(QualityKPITool):
    """Outil prêt à l'emploi : seule la configuration change."""

    def set_config(self, config, plugin_config=None):
        super().set_config({
            "datasets": {"returns": "RETOURS_CLIENTS", "production": "PRODUCTION_LOTS",
                         "sales": "VENTES", "actions": "ACTIONS_8D"},
            "mapping": {"returns": {"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT"}},
            # "kpis": ["ppm", "latent_exposure", "maturity_projection", "silence_index", "risk_priority"],
            "defaults": {"latent_exposure": {"weibull": "auto", "maturity": 36}},
            **(config or {}),
        }, plugin_config)


# =====================================================================================
# C. Agent en code (LangChain) : exposer chaque KPI comme un outil distinct
# =====================================================================================
def langchain_tools(engine):
    """Retourne une liste d'outils LangChain (un par KPI disponible)."""
    import json

    from langchain_core.tools import StructuredTool

    from qualikpi import REGISTRY
    from qualikpi.integrations.dataiku import handle_tool_call

    tools = []
    for name in engine.available:
        spec = REGISTRY[name]

        def _run(params: dict | None = None, _n=name):
            out = handle_tool_call({"action": "compute", "kpi": _n, "params": params or {},
                                    "format": "markdown"}, engine)
            return json.dumps(out, ensure_ascii=False)

        tools.append(StructuredTool.from_function(
            func=_run, name=f"kpi_{name}",
            description=f"{spec.description} Paramètres (dict 'params') : {json.dumps(spec.json_schema(), ensure_ascii=False)}"))
    return tools
