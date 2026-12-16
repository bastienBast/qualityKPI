"""Outils statistiques partagés par les analyses, le dive-in et le package d'analyse.

Convention « sigma » : un écart est exprimé en nombre d'écarts-types d'une loi normale équivalente,
calculé à partir de la p-value exacte du test (``sigma = Φ⁻¹(1 − p)``). 2σ ≈ p = 2,3 %, 3σ ≈ p = 0,13 %.
C'est l'échelle commune qui permet de comparer des KPI différents dans la synthèse.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import binom, chi2_contingency, norm, poisson

SIGMA_MAX = 8.0


def fr(x: float, nd: int = 1) -> str:
    """Nombre au format français : espace pour les milliers, virgule décimale."""
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")


def sigma_from_p(p) -> np.ndarray | float:
    """p-value unilatérale -> nombre de sigma (borné à ±8). p = 0,5 -> 0σ ; p = 0,00135 -> 3σ."""
    out = norm.isf(np.clip(np.asarray(p, dtype=float), 1e-300, 1.0))
    out = np.clip(out, -SIGMA_MAX, SIGMA_MAX)
    return float(out) if np.ndim(out) == 0 else out


def poisson_excess(observed, expected):
    """Test « trop de retours » : observé contre attendu (loi de Poisson).

    Retourne (p_value, sigma) unilatéraux vers le haut : p = P(X ≥ observé | moyenne = attendu).
    """
    o = np.asarray(observed, dtype=float)
    e = np.asarray(expected, dtype=float)
    valid = np.isfinite(e) & (e > 0)
    p = np.where(valid, poisson.sf(o - 1, np.where(valid, e, 1.0)), np.nan)
    return p, np.where(valid, sigma_from_p(np.nan_to_num(p, nan=1.0)), np.nan)


def poisson_signed_sigma(observed, expected):
    """Écart signé en sigma : positif si trop de retours, négatif si trop peu (deux tests unilatéraux)."""
    o = np.asarray(observed, dtype=float)
    e = np.asarray(expected, dtype=float)
    valid = np.isfinite(e) & (e > 0)
    e1 = np.where(valid, e, 1.0)
    up = sigma_from_p(poisson.sf(o - 1, e1))
    down = sigma_from_p(poisson.cdf(o, e1))
    return np.where(valid, np.where(o >= e, up, -down), np.nan)


def rate_test(returns_a, exposure_a, returns_b, exposure_b):
    """A a-t-il un taux plus élevé que B ? Test exact de comparaison de deux taux de Poisson.

    Sachant n = retours A + retours B, les retours de A suivent une loi binomiale de proportion
    exposition A / (exposition A + exposition B) si les deux taux sont égaux.
    Retourne (ratio des taux A/B, p_value unilatérale, sigma).
    """
    ra, xa, rb, xb = (np.asarray(v, dtype=float) for v in (returns_a, exposure_a, returns_b, exposure_b))
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where((xa > 0) & (xb > 0) & (rb > 0), (ra / xa) / (rb / xb), np.nan)
        share = xa / (xa + xb)
    valid = np.isfinite(share) & (xa > 0) & (xb > 0)
    p = np.where(valid, binom.sf(ra - 1, ra + rb, np.nan_to_num(share)), np.nan)
    sig = np.where(valid, sigma_from_p(np.nan_to_num(p, nan=1.0)), np.nan)
    if np.ndim(ratio) == 0:
        return float(ratio), float(p), float(sig)
    return ratio, p, sig


def cramer_v(table: pd.DataFrame) -> tuple[float, float]:
    """Force du lien dans un tableau croisé (V de Cramér, 0 = aucun lien, 1 = lien total) et p-value du χ²."""
    t = table.loc[table.sum(axis=1) > 0, table.sum(axis=0) > 0]
    if min(t.shape) < 2:
        return 0.0, 1.0
    chi2, p, _, _ = chi2_contingency(t.to_numpy())
    n = t.to_numpy().sum()
    return float(np.sqrt(chi2 / (n * (min(t.shape) - 1)))), float(p)


def month_index(dates: pd.Series) -> pd.Series:
    """Numéro de mois absolu (année × 12 + mois − 1) : facilite les fenêtres glissantes."""
    return dates.dt.year * 12 + dates.dt.month - 1


def month_start(idx) -> pd.Timestamp:
    """Inverse de :func:`month_index`."""
    idx = int(idx)
    return pd.Timestamp(year=idx // 12, month=idx % 12 + 1, day=1)


def ref_month(ref: pd.Period) -> int:
    """Numéro absolu du dernier mois du trimestre de référence."""
    return ref.year * 12 + ref.quarter * 3 - 1


def window_label(end_month: int, months: int) -> str:
    """Libellé « 10/2024 → 09/2025 » d'une fenêtre de ``months`` mois finissant au mois ``end_month``."""
    a, b = month_start(end_month - months + 1), month_start(end_month)
    return f"{a:%m/%Y} → {b:%m/%Y}"


def level_from_sigma(sigma: float | None, red: float = 3.0, orange: float = 2.0) -> str:
    """Niveau d'alerte d'un écart exprimé en sigma : rouge ≥ ``red``, orange ≥ ``orange``, sinon vert."""
    if sigma is None or not np.isfinite(sigma):
        return "vert"
    return "rouge" if sigma >= red else "orange" if sigma >= orange else "vert"
