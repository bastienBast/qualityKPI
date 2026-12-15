"""Schéma canonique des tables et mapping vers les noms de colonnes de l'utilisateur.

Chaque KPI travaille sur des noms de colonnes *canoniques* (ex. ``return_date``).
``ColumnMapping`` permet de brancher n'importe quel jeu de données existant
(ex. ``DATE_RETOUR`` -> ``return_date``) sans le modifier.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

#: Colonnes canoniques par table. True = obligatoire.
CANONICAL: dict[str, dict[str, bool]] = {
    "returns": {
        "return_id": False,
        "return_date": True,
        "prod_date": False,
        "lot_id": False,
        "site": False,
        "reference": False,
        "family": False,
        "market": False,
        "customer": False,
        "step": False,
        "machine": False,
        "root_cause": False,
        "no_fault_found": False,
        "cost": False,
        "closed_date": False,
        "detection_date": False,
        "severity": False,
        "quantity": False,
    },
    "production": {
        "lot_id": False,
        "prod_date": True,
        "site": False,
        "reference": False,
        "family": False,
        "step": False,
        "machine": False,
        "quantity": True,
    },
    "sales": {
        "period": False,
        "market": False,
        "customer": False,
        "reference": False,
        "family": False,
        "site": False,
        "quantity": True,
        "revenue": False,
    },
    "actions": {
        "action_id": True,
        "root_cause": True,
        "action_date": True,
        "site": False,
        "reference": False,
        "family": False,
        "step": False,
        "machine": False,
    },
    "deployments": {
        "action_id": True,
        "site": True,
        "deployment_date": False,
        "target": False,
    },
    "alerts": {
        "alert_id": False,
        "alert_date": True,
        "confirmed": False,
        "source": False,
        "site": False,
        "family": False,
    },
}

TABLES = tuple(CANONICAL)
DATE_COLUMNS = {"return_date", "prod_date", "closed_date", "detection_date",
                "period", "action_date", "deployment_date", "alert_date"}
BOOL_COLUMNS = {"no_fault_found", "confirmed", "target"}

_TRUE = {"1", "true", "t", "y", "yes", "o", "oui", "vrai", "x"}
_FALSE = {"0", "false", "f", "n", "no", "non", "faux", ""}


def to_bool(s: pd.Series) -> pd.Series:
    """Convertit une colonne hétérogène (1/0, 'OUI', 'Y', True...) en booléen nullable."""
    if pd.api.types.is_bool_dtype(s):
        return s.astype("boolean")

    def conv(v: Any):
        if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA:
            return pd.NA
        if isinstance(v, (bool, int, float)):
            return bool(v)
        t = str(v).strip().lower()
        if t in _TRUE:
            return True
        if t in _FALSE:
            return False
        return pd.NA

    return s.map(conv).astype("boolean")


@dataclass
class ColumnMapping:
    """Mapping ``{table: {colonne_canonique: colonne_utilisateur}}``.

    Exemple::

        ColumnMapping({
            "returns": {"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT"},
            "production": {"quantity": "QTE_PRODUITE"},
        })

    Les colonnes non mappées gardent leur nom (si elles portent déjà le nom
    canonique, elles sont reconnues directement).
    """

    mapping: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict | None) -> "ColumnMapping":
        return cls(dict(d or {}))

    @classmethod
    def from_json(cls, path_or_str: str) -> "ColumnMapping":
        try:
            with open(path_or_str, encoding="utf-8") as f:
                return cls(json.load(f))
        except (OSError, ValueError):
            return cls(json.loads(path_or_str))

    def to_dict(self) -> dict:
        return {k: dict(v) for k, v in self.mapping.items()}

    def apply(self, table: str, df: pd.DataFrame | None, validate: bool = True) -> pd.DataFrame | None:
        """Renomme, type les dates/booléens et valide une table."""
        if df is None:
            return None
        if table not in CANONICAL:
            raise ValueError(f"Table inconnue '{table}'. Tables possibles : {TABLES}")
        rename = {user: canon for canon, user in self.mapping.get(table, {}).items() if user in df.columns}
        missing_user = [u for c, u in self.mapping.get(table, {}).items() if u not in df.columns]
        if missing_user and validate:
            raise KeyError(f"[{table}] colonnes mappées absentes du jeu de données : {missing_user}")
        out = df.rename(columns=rename).copy()
        for col in out.columns:
            if col in DATE_COLUMNS and not pd.api.types.is_datetime64_any_dtype(out[col]):
                out[col] = pd.to_datetime(out[col], errors="coerce")
            elif col in BOOL_COLUMNS:
                out[col] = to_bool(out[col])
        if validate:
            required = [c for c, req in CANONICAL[table].items() if req]
            absent = [c for c in required if c not in out.columns]
            if absent:
                raise KeyError(
                    f"[{table}] colonnes obligatoires manquantes : {absent}. "
                    f"Ajoute-les ou mappe-les via ColumnMapping."
                )
        return out
