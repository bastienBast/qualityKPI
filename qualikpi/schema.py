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
        "cgl": False,
        "macro_cgl": False,
    },
    "production": {
        "lot_id": False,
        "prod_date": True,
        "site": False,
        "reference": False,
        "family": False,
        "step": False,
        "machine": False,
        "cgl": False,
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
    # production par code CGL (ex. BI1_F_PROD_CGL) : remplace ``production`` pour les KPI CGL / matière
    "cgl_production": {
        "prod_date": True,
        "cgl": True,
        "site": False,
        "reference": False,
        "quantity": True,
    },
    # nomenclature d'un CGL (ex. BI1_R_CGL_COMPONENT) : une ligne par poste, avec son composant et sa matière
    "cgl_components": {
        "cgl": True,
        "component": True,
        "material": True,
        "post": False,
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


def to_date(s: pd.Series) -> pd.Series:
    """Convertit en date. Gère les mois au format AAAAMM (nombre ou texte, ex. 202405) : un mois invalide
    (999912, 202413, vide…) devient une date inconnue (NaT). Sinon conversion classique."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    texte = s.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    non_vide = texte.dropna()
    non_vide = non_vide[non_vide != ""]
    chiffres = non_vide.str.fullmatch(r"\d+")
    # nombres (ou textes de chiffres) : jamais lus comme un « temps Unix » (sinon 202405 -> 1970-01-01).
    # AAAAMM si c'est la forme dominante, AAAAMMJJ sinon ; une valeur d'une autre forme (0, 9999…) -> date inconnue.
    if len(non_vide) and (pd.api.types.is_numeric_dtype(s) or chiffres.mean() >= 0.9):
        six = non_vide.str.fullmatch(r"\d{6}").mean()
        huit = non_vide.str.fullmatch(r"\d{8}").mean()
        if huit > six:
            return pd.to_datetime(texte.where(texte.str.fullmatch(r"\d{8}").fillna(False)), format="%Y%m%d",
                                  errors="coerce")
        forme = texte.str.fullmatch(r"\d{6}").fillna(False)
        annee = pd.to_numeric(texte.str[:4], errors="coerce")
        mois = pd.to_numeric(texte.str[4:6], errors="coerce")
        ok = forme & annee.between(1900, 2200) & mois.between(1, 12)
        return pd.to_datetime(texte.where(ok) + "01", format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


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

    Un rôle peut pointer vers **plusieurs colonnes** : elles sont additionnées (ex. quantité vendue =
    ``["SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT"]``) et gardées telles quelles.
    Les dates au format mois AAAAMM (``MANUFACT_YEAR_MONTH = 202405``) sont converties ; un mois invalide
    (999912) devient une date inconnue.

    Avec un mapping, :class:`QualityKPI` affiche **les noms de l'utilisateur** : paramètres
    (``by="CAI"``), colonnes des résultats, graphes et textes (voir :meth:`noms_utilisateur`).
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

    def noms_utilisateur(self) -> dict[str, str]:
        """``{nom canonique: nom de l'utilisateur}`` pour les rôles mappés sur une seule colonne.

        Si un rôle porte des noms différents selon les tables (ex. ``site``), le premier rencontré dans
        l'ordre returns, sales, production… est gardé pour l'affichage.
        """
        out: dict[str, str] = {}
        for table in TABLES:
            for canon, user in self.mapping.get(table, {}).items():
                if isinstance(user, str) and canon != user:
                    out.setdefault(canon, user)
        return out

    def noms_canoniques(self) -> dict[str, str]:
        """``{nom de l'utilisateur: nom canonique}``, toutes tables confondues."""
        return {user: canon for table in self.mapping.values() for canon, user in table.items()
                if isinstance(user, str) and canon != user}

    def apply(self, table: str, df: pd.DataFrame | None, validate: bool = True) -> pd.DataFrame | None:
        """Renomme, type les dates/booléens et valide une table."""
        if df is None:
            return None
        if table not in CANONICAL:
            raise ValueError(f"Table inconnue '{table}'. Tables possibles : {TABLES}")
        m = self.mapping.get(table, {})
        simples = {canon: user for canon, user in m.items() if isinstance(user, str)}
        sommes = {canon: list(user) for canon, user in m.items() if not isinstance(user, str)}
        rename = {user: canon for canon, user in simples.items() if user in df.columns}
        missing_user = [u for u in simples.values() if u not in df.columns] + \
                       [u for cols in sommes.values() for u in cols if u not in df.columns]
        if missing_user and validate:
            raise KeyError(f"[{table}] colonnes mappées absentes du jeu de données : {missing_user}")
        out = df.rename(columns=rename).copy()
        for canon, cols in sommes.items():   # rôle = somme de plusieurs colonnes, gardées telles quelles
            presentes = [c for c in cols if c in out.columns]
            out[canon] = out[presentes].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1)
        for col in out.columns:
            if col in DATE_COLUMNS and not pd.api.types.is_datetime64_any_dtype(out[col]):
                out[col] = to_date(out[col])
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
