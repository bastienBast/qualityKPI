"""Journal des cases d'un run d'alerte v2 : pour chaque algorithme, **toutes** les cases évaluées, alerte ou non,
avec la raison.

Chaque algorithme décrit sa décision comme une suite d'étapes (libellé, masque « passe ») : la case est en alerte
si elle passe toutes les étapes ; sinon, sa raison est la **première** étape manquée. Les étapes marquées
« principales » portent le seuil de l'algorithme (z, rapport, cumul…) : elles servent au calibrage (quasi-alertes,
sensibilité au seuil).

Colonnes ajoutées aux cases : ALERTE (bool), RAISON (texte), SCORE_PRINCIPAL, SEUIL_PRINCIPAL, AUTRES_OK (toutes
les étapes non principales passées). Sans journal (``diagnostic`` à None), :func:`decider` ne fait que calculer le
masque d'alerte.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ALERTE = "alerte"
DEJA_LEVEE = "déjà levée ce mois par cet algorithme"
COUPE = "coupé par alert_scope_v2"
INACTIF = "ligne de paramètres inactive (ACTIVE = 0)"


def decider(diagnostic: dict | None, regle: str, cases: pd.DataFrame, etapes: list[tuple],
            score: pd.Series | None = None, seuil: pd.Series | None = None) -> pd.Series:
    """Masque d'alerte de ``cases`` ; si ``diagnostic`` est un dict, y range ``diagnostic[regle]``.

    ``etapes`` : liste de (libellé, masque, principale) ; ``principale`` (facultatif, False par défaut) marque le
    critère de seuil. ``score`` / ``seuil`` : valeur et seuil du critère principal, case par case (calibrage).
    """
    index = cases.index
    alerte = pd.Series(True, index=index)
    raison = pd.Series(ALERTE, index=index, dtype=object)
    autres = pd.Series(True, index=index)
    for etape in etapes:
        libelle, masque = etape[0], etape[1]
        principale = len(etape) > 2 and bool(etape[2])
        m = pd.Series(np.asarray(masque, dtype=bool), index=index) if not isinstance(masque, pd.Series) else \
            masque.reindex(index).fillna(False).astype(bool)
        raison = raison.where(~(alerte & ~m), libelle)
        alerte &= m
        if not principale:
            autres &= m
    if diagnostic is not None:
        j = cases.copy()
        j["ALERTE"] = alerte.to_numpy()
        j["RAISON"] = raison.to_numpy()
        j["AUTRES_OK"] = autres.to_numpy()
        j["SCORE_PRINCIPAL"] = np.nan if score is None else np.asarray(pd.to_numeric(pd.Series(np.asarray(score)),
                                                                                    errors="coerce"), dtype=float)
        j["SEUIL_PRINCIPAL"] = np.nan if seuil is None else np.asarray(pd.to_numeric(pd.Series(np.asarray(seuil)),
                                                                                    errors="coerce"), dtype=float)
        j["RULE"] = regle
        diagnostic[regle] = j.reset_index(drop=True)
    return alerte


def marquer_deja_levees(diagnostic: dict | None, regle: str, avant: pd.DataFrame, apres: pd.DataFrame,
                        cles: list[str]) -> None:
    """Dans le journal de ``regle``, les alertes retirées parce que déjà levées ce mois : ALERTE False, RAISON
    :data:`DEJA_LEVEE`."""
    if diagnostic is None or regle not in diagnostic or avant is None or len(avant) == len(apres):
        return
    j = diagnostic[regle]

    def cle(d):
        return d.reindex(columns=cles).astype("string").apply(lambda s: s.str.strip()).fillna("").agg("|".join, axis=1)
    retirees = set(cle(avant)) - set(cle(apres))
    m = j["ALERTE"].astype(bool) & cle(j).isin(retirees)
    j.loc[m, "ALERTE"] = False
    j.loc[m, "RAISON"] = DEJA_LEVEE


__all__ = ["ALERTE", "COUPE", "DEJA_LEVEE", "INACTIF", "decider", "marquer_deja_levees"]
