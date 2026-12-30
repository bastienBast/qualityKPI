"""Exploration des variables : remplissage, stabilité dans le temps, redondances, pouvoir prédictif.

Sans étiquette (avant la base d'actions) : :func:`profil_variables` et :func:`paires_correlees` disent quelles
variables sont exploitables. Avec l'étiquette : :func:`pouvoir_predictif` classe les variables, une par une, par
leur capacité à séparer les observations suivies d'une action (AUC), avant tout modèle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

#: colonnes qui ne sont pas des variables
NON_VARIABLES = ("date_observation", "mois")


def variables(obs: pd.DataFrame, maille=(), cible: str | None = None) -> list[str]:
    exclues = set(maille) | set(NON_VARIABLES) | ({cible, f"{cible}_dans_mois"} if cible else set())
    return [c for c in obs.columns if c not in exclues and not c.startswith("_")]


def _psi(a: np.ndarray, b: np.ndarray, n: int = 10) -> float:
    """Indice de stabilité de population entre deux périodes (déciles de la première) ; > 0,25 = instable."""
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    if len(a) < 20 or len(b) < 20:
        return np.nan
    bornes = np.unique(np.quantile(a, np.linspace(0, 1, n + 1)))
    if len(bornes) < 3:
        return 0.0
    pa = np.histogram(np.clip(a, bornes[0], bornes[-1]), bornes)[0] / len(a)
    pb = np.histogram(np.clip(b, bornes[0], bornes[-1]), bornes)[0] / len(b)
    pa, pb = np.clip(pa, 1e-4, None), np.clip(pb, 1e-4, None)
    return float(np.sum((pa - pb) * np.log(pa / pb)))


def profil_variables(obs: pd.DataFrame, maille=()) -> pd.DataFrame:
    """Une ligne par variable : famille, type, remplissage, valeurs distinctes, part de zéros, médiane, stabilité
    (PSI entre la première et la deuxième moitié des dates d'observation)."""
    cols = variables(obs, maille)
    mois = obs["mois"].to_numpy() if "mois" in obs else np.zeros(len(obs))
    milieu = np.median(mois)
    lignes = []
    for c in cols:
        s = obs[c]
        num = pd.api.types.is_numeric_dtype(s)
        x = s.to_numpy(dtype=float) if num else None
        lignes.append({
            "variable": c, "famille": c.split("_")[0], "type": "nombre" if num else "catégorie",
            "remplissage": float(s.notna().mean()) if not num else float(np.isfinite(x).mean()),
            "distinctes": int(s.nunique()),
            "part_zero": float(np.mean(x[np.isfinite(x)] == 0)) if num and np.isfinite(x).any() else np.nan,
            "mediane": float(np.nanmedian(x)) if num and np.isfinite(x).any() else np.nan,
            "psi_stabilite": _psi(x[mois <= milieu], x[mois > milieu]) if num else np.nan,
            "modalite_principale": None if num else (s.mode().iloc[0] if s.notna().any() else None),
        })
    t = pd.DataFrame(lignes)
    if len(t):
        t["avis"] = np.select(
            [t["remplissage"] < 0.05, t["distinctes"] <= 1, t["psi_stabilite"] > 0.25],
            ["presque vide", "constante", "instable dans le temps"], "")
    return t


def paires_correlees(obs: pd.DataFrame, maille=(), seuil: float = 0.95, max_lignes: int = 200_000) -> pd.DataFrame:
    """Paires de variables numériques corrélées au-delà de ``seuil`` (Spearman, sur un échantillon) : l'une des
    deux suffit souvent."""
    cols = [c for c in variables(obs, maille) if pd.api.types.is_numeric_dtype(obs[c])]
    x = obs[cols]
    if len(x) > max_lignes:
        x = x.sample(max_lignes, random_state=0)
    x = x.loc[:, x.nunique() > 1]
    if x.shape[1] < 2:
        return pd.DataFrame(columns=["variable_1", "variable_2", "correlation"])
    c = x.rank().corr().to_numpy()
    i, j = np.where(np.triu(np.abs(c) >= seuil, k=1))
    noms = x.columns
    return pd.DataFrame({"variable_1": noms[i], "variable_2": noms[j], "correlation": c[i, j]}) \
        .sort_values("correlation", key=np.abs, ascending=False).reset_index(drop=True)


def _auc(x: np.ndarray, y: np.ndarray) -> float:
    """AUC par les rangs (Mann-Whitney) ; valeurs manquantes exclues."""
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    n1, n0 = int((y == 1).sum()), int((y == 0).sum())
    if n1 == 0 or n0 == 0:
        return np.nan
    r = pd.Series(x).rank().to_numpy()
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def pouvoir_predictif(obs: pd.DataFrame, cible: str = "action", maille=()) -> pd.DataFrame:
    """Chaque variable seule face à l'étiquette : AUC (0,5 = rien, 1 ou 0 = sépare parfaitement), ``auc_meme_mois``
    (la même chose entre observations d'une même date, moyenne pondérée : écarte les variables qui ne font que
    suivre le calendrier), sens (une valeur haute annonce-t-elle une action ?), taux de positifs quand la variable
    est renseignée. ``force`` se calcule sur ``auc_meme_mois``. Catégories :
    AUC du taux de positifs de chaque modalité (encodage par la cible, optimiste : à revoir en validation)."""
    y = obs[cible].to_numpy(dtype=float)
    groupes = list(obs.groupby("mois").indices.values()) if "mois" in obs else []
    lignes = []
    for c in variables(obs, maille, cible):
        s = obs[c]
        if pd.api.types.is_numeric_dtype(s):
            x = s.to_numpy(dtype=float)
        else:
            taux = pd.Series(y).groupby(s.astype("string").fillna("(vide)").to_numpy()).mean()
            x = s.astype("string").fillna("(vide)").map(taux).to_numpy(dtype=float)
        auc = _auc(x, y)
        ok = np.isfinite(x) & np.isfinite(y)
        # même chose à date égale : une variable qui ne fait que suivre le calendrier (saison, année où il y a eu
        # beaucoup d'actions) a une AUC forte toutes dates mêlées et ≈ 0,5 à date égale
        aucs, poids = [], []
        for i in groupes:
            a_i = _auc(x[i], y[i])
            if np.isfinite(a_i):
                aucs.append(a_i)
                poids.append(np.nansum(y[i]))
        auc_mois = float(np.average(aucs, weights=poids)) if aucs else np.nan
        lignes.append({"variable": c, "famille": c.split("_")[0], "auc": auc, "auc_meme_mois": auc_mois,
                       "force": abs(auc_mois - 0.5) * 2 if np.isfinite(auc_mois) else np.nan,
                       "sens": "haut → action" if np.isfinite(auc_mois) and auc_mois >= 0.5 else "bas → action",
                       "renseignee": float(ok.mean()), "taux_positifs": float(y[ok].mean()) if ok.any() else np.nan})
    return pd.DataFrame(lignes).sort_values("force", ascending=False).reset_index(drop=True)
