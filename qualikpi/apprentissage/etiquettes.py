"""Étiquette des observations : une action a-t-elle démarré sur ce périmètre dans les N mois qui suivent ?

La structure de la base d'actions n'est pas encore connue : la fonction prend une table d'actions avec une date de
début et des colonnes de périmètre **quelconques** parmi celles des observations. Une action peut être plus large
que la maille (une sculpture, une zone) : elle vaut alors pour toutes les observations qui en font partie ; une
colonne vide dans l'action veut dire « tous ».

Censure : une observation des N derniers mois de la base d'actions n'est pas encore étiquetable (une action peut
encore venir) → étiquette vide, à exclure de l'entraînement et seulement à scorer.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .observations import indice_mois, libelle_mois, mois_de


def ajouter_etiquette(obs: pd.DataFrame, actions: pd.DataFrame, horizon: int = 6, date_debut: str = "START_DT",
                      cles=None, fin_actions=None, nom: str = "action", exclure_apres: int = 12
                      ) -> tuple[pd.DataFrame, list[str]]:
    """Ajoute la colonne ``nom`` : 1 si une action a démarré sur le périmètre de l'observation dans les
    ``horizon`` mois qui suivent sa date (mois ``D + 1`` à ``D + horizon``), 0 sinon, vide si pas encore
    étiquetable (``D + horizon`` après ``fin_actions``, par défaut le dernier mois de la base d'actions).

    ``exclure_apres`` : pendant ce nombre de mois après le début d'une action, les observations du périmètre
    n'ont pas d'étiquette (vide) : la dérive est déjà traitée, une étiquette 0 apprendrait au modèle qu'une dérive
    forte n'annonce pas d'action. 0 : pas d'exclusion.

    ``cles`` : colonnes de périmètre de l'action, présentes dans les observations (par défaut toutes celles des
    actions qui y sont). Ajoute aussi ``{nom}_dans_mois`` : délai jusqu'à la première action (pour d'autres
    horizons sans tout recalculer). Renvoie (observations, notes).
    """
    notes = []
    # une colonne de l'action peut être un attribut fixe de l'observation (SCULPTURE_C → fix_SCULPTURE_C)
    vers_obs = {c: c if c in obs.columns else f"fix_{c}" for c in (cles or actions.columns)
                if c != date_debut and (c in obs.columns or f"fix_{c}" in obs.columns)}
    cles = list(vers_obs)
    if not cles:
        raise ValueError("Aucune colonne de périmètre commune aux actions et aux observations.")
    a = actions.copy()
    a["_m"] = indice_mois(pd.to_datetime(a[date_debut], errors="coerce"))
    sans_date = int(a["_m"].isna().sum())
    if sans_date:
        notes.append(f"{sans_date} action(s) sans date de début : ignorées.")
    a = a[a["_m"].notna()]
    fin_m = mois_de(fin_actions) if fin_actions is not None else int(a["_m"].max())
    out = obs.copy()
    delai = np.full(len(out), np.inf)
    deja = np.zeros(len(out), bool)                 # une action a démarré il y a moins de exclure_apres mois
    texte = {c: out[vers_obs[c]].astype("string").to_numpy() for c in cles}
    D = out["mois"].to_numpy()
    sans_perimetre = 0
    for _, act in a.iterrows():
        masque = np.ones(len(out), bool)
        renseignees = 0
        for c in cles:
            v = act[c]
            if pd.notna(v) and str(v).strip() not in ("", "*"):
                masque &= texte[c] == str(v).strip()
                renseignees += 1
        if not renseignees:                  # rien pour la situer : elle ne vaut pas pour tout le monde
            sans_perimetre += 1
            continue
        k = act["_m"] - D
        ok = masque & (k >= 1)
        delai = np.where(ok & (k < delai), k, delai)
        if exclure_apres:
            deja |= masque & (k <= 0) & (k > -exclure_apres)
    if sans_perimetre:
        notes.append(f"{sans_perimetre} action(s) sans périmètre utilisable (colonnes {', '.join(cles)} vides) : "
                     "ignorées.")
    out[f"{nom}_dans_mois"] = np.where(np.isfinite(delai), delai, np.nan)
    etiq = (delai <= horizon).astype(float)
    censure = D + horizon > fin_m
    etiq[censure | deja] = np.nan
    out[nom] = etiq
    n1, n0 = int(np.nansum(etiq)), int(np.sum(etiq == 0))
    notes.append(f"Étiquette « action dans les {horizon} mois » : {n1} positives, {n0} négatives, "
                 f"{int(censure.sum())} non étiquetables (après {libelle_mois(fin_m - horizon)})"
                 + (f", {int((deja & ~censure).sum())} écartées (action en cours depuis moins de {exclure_apres} "
                    "mois)." if exclure_apres else "."))
    if n1 and n0:
        notes.append(f"Taux de positifs : {n1 / (n1 + n0):.2%}.")
    return out, notes
