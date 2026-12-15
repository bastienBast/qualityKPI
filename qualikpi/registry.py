"""Registre des KPI : découverte, documentation et schéma JSON pour les agents."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import pandas as pd


@dataclass
class KPISpec:
    name: str
    func: Callable
    label: str
    description: str
    requires: tuple[str, ...]
    optional: tuple[str, ...] = ()
    params: dict = field(default_factory=dict)
    category: str = ""

    def json_schema(self) -> dict:
        """Schéma JSON des paramètres (format 'inputSchema' des outils d'agent)."""
        props, req = {}, []
        for p, info in self.params.items():
            entry = {k: v for k, v in info.items() if k in ("type", "description", "enum", "items", "default")}
            props[p] = entry
            if info.get("required"):
                req.append(p)
        return {"type": "object", "properties": props, "required": req}


REGISTRY: dict[str, KPISpec] = {}

# Paramètres réutilisés par beaucoup de KPI
BY = {"type": ["string", "array", "null"], "items": {"type": "string"},
      "description": "Colonne(s) de regroupement, ex. 'family' ou ['site','family']."}
PERIOD = {"type": ["string", "null"],
          "description": "Fréquence temporelle pandas ('W', 'M', 'Q', 'Y') ; null = pas de découpage."}
AS_OF = {"type": ["string", "null"], "description": "Date de référence ISO (défaut : dernière date des données)."}


def kpi(name: str, label: str, description: str, requires: tuple[str, ...],
        optional: tuple[str, ...] = (), params: dict | None = None, category: str = ""):
    """Décorateur d'enregistrement. Permet d'ajouter ses propres KPI."""

    def deco(func: Callable) -> Callable:
        REGISTRY[name] = KPISpec(name, func, label, description, tuple(requires), tuple(optional),
                                 params or {}, category)
        func.kpi_name = name
        return func

    return deco


def get_kpi(name: str) -> KPISpec:
    if name not in REGISTRY:
        raise KeyError(f"KPI inconnu '{name}'. Disponibles : {sorted(REGISTRY)}")
    return REGISTRY[name]


def list_kpis(as_frame: bool = True):
    rows = [{"name": s.name, "label": s.label, "category": s.category, "requires": ", ".join(s.requires),
             "optional": ", ".join(s.optional), "description": s.description} for s in REGISTRY.values()]
    return pd.DataFrame(rows) if as_frame else rows
