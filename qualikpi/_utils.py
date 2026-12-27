"""Fonctions internes partagées."""
from __future__ import annotations

import numpy as np
import pandas as pd

TOTAL = "_total"
DAYS_PER_MONTH = 30.4375
UNKNOWN_TOKENS = {"", "unknown", "inconnu", "na", "n/a", "nan", "none", "?", "-", "nd", "non determine"}


def as_list(by) -> list:
    """None -> [] ; une valeur seule (texte, nombre…) -> [valeur] ; une liste -> la liste."""
    if by is None:
        return []
    if isinstance(by, (list, tuple, set, pd.Index, pd.Series, np.ndarray)):
        return list(by)
    return [by]


def isin_codes(col: pd.Series, values) -> pd.Series:
    """``col.isin(values)``, tolérant au type : un code donné en nombre (753125) retrouve le texte '753125'
    (et inversement). Les codes CAI, pays… sont des textes, mais un appel peut les passer en nombre."""
    values = as_list(values)
    mask = col.isin(values)
    if not mask.any() and len(values):
        mask = col.astype(str).str.strip().isin([str(v).strip() for v in values])
    return mask


def qty(df: pd.DataFrame) -> pd.Series:
    """Quantité par ligne (1 si la colonne n'existe pas)."""
    if "quantity" in df.columns:
        return pd.to_numeric(df["quantity"], errors="coerce").fillna(0)
    return pd.Series(1.0, index=df.index)


def add_period(df: pd.DataFrame, date_col: str, freq: str | None, name: str = "period") -> pd.DataFrame:
    if not freq:
        return df
    out = df.copy()
    out[name] = out[date_col].dt.to_period(freq).dt.start_time
    return out


def keys(df: pd.DataFrame, by: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Garantit des clés de regroupement (ajoute une clé 'Total' si aucune)."""
    if by:
        missing = [c for c in by if c not in df.columns]
        if missing:
            raise KeyError(f"Colonnes de regroupement absentes : {missing}")
        return df, by
    out = df.copy()
    out[TOTAL] = "Total"
    return out, [TOTAL]


def drop_total(df: pd.DataFrame) -> pd.DataFrame:
    return df.drop(columns=[TOTAL], errors="ignore")


def as_of_date(*series: pd.Series, as_of=None) -> pd.Timestamp:
    if as_of is not None:
        return pd.Timestamp(as_of)
    vals = [s.max() for s in series if s is not None and len(s.dropna())]
    return max(vals) if vals else pd.Timestamp.today().normalize()


def is_unknown(s: pd.Series) -> pd.Series:
    return s.isna() | s.astype(str).str.strip().str.lower().isin(UNKNOWN_TOKENS)


def months_between(a: pd.Series | pd.Timestamp, b: pd.Series | pd.Timestamp):
    return (b - a) / pd.Timedelta(days=1) / DAYS_PER_MONTH


def safe_div(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(b > 0, a / b, np.nan)
    return r


def first_x(by: list[str], fallback: str | None = None) -> str | None:
    return by[0] if by else fallback


def lire_amelioration(improve, improvement_pct=None) -> dict[str, float]:
    """Éléments à améliorer -> {code (texte): % de retours en moins}.

    ``improve`` : un code (``"753125"``), une liste (``["753125", "552938"]`` ou ``"753125, 552938"``) — chacun
    reçoit ``improvement_pct`` — ou un dict / texte avec un % par élément (``{"753125": 30}``,
    ``"753125: 30; 552938: 50"``).
    """
    if improve is None or (isinstance(improve, str) and not improve.strip()):
        return {}
    if isinstance(improve, str) and ":" in improve:
        out = {}
        for morceau in improve.replace("\n", ";").split(";"):
            if ":" in morceau:
                k, v = morceau.rsplit(":", 1)
                out[k.strip().strip("'\"")] = float(v.strip().rstrip("%").replace(",", "."))
        improve = out
    if isinstance(improve, dict):
        res = {str(k).strip(): float(v) for k, v in improve.items()}
    else:
        if isinstance(improve, str):
            improve = [v for v in improve.split(",") if v.strip()]
        if improvement_pct is None:
            raise ValueError("improvement_pct : % de retours en moins à appliquer aux éléments de improve "
                             "(ou donner un % par élément : '753125: 30; 552938: 50').")
        res = {str(k).strip(): float(improvement_pct) for k in as_list(improve)}
    for k, v in res.items():
        if not -100 < v <= 100:
            raise ValueError(f"amélioration de {k} : {v} % (attendu entre -100 et 100).")
    return res
