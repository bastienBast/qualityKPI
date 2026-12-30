"""Noms de colonnes de l'utilisateur, à l'entrée et à la sortie des KPI.

Les KPI travaillent en interne avec des noms canoniques (``reference``, ``market``…). Quand un mapping est
fourni (ex. ``{"returns": {"reference": "CAI"}}``), l'utilisateur ne doit voir que ses propres noms :

- à l'entrée : ``by="CAI"`` est traduit en ``by="reference"`` avant le calcul ;
- à la sortie : colonnes du tableau, paramètres, graphe, libellés, avertissements et ``meta`` reprennent
  ``CAI``.

Les rôles de date et de quantité ne sont pas retraduits à la sortie : dans les résultats, une colonne
``period`` ou ``quantity`` est une valeur calculée (période, somme), pas la colonne d'origine.
"""
from __future__ import annotations

import re
from dataclasses import replace

import pandas as pd

from .schema import DATE_COLUMNS


def _traduire_valeur(v, table: dict):
    """Remplace une valeur égale à un nom (ou une liste de tels noms) ; laisse le reste intact."""
    if isinstance(v, str):
        return table.get(v, v)
    if isinstance(v, (list, tuple)) and v and all(isinstance(x, str) for x in v):
        out = [table.get(x, x) for x in v]
        return type(v)(out) if isinstance(v, tuple) else out
    return v


def traduire_params(params: dict, user_vers_canon: dict) -> dict:
    """Paramètres d'appel : les noms de colonnes de l'utilisateur deviennent les noms canoniques.

    Seules les valeurs **exactement égales** à un nom de colonne mappé sont traduites : un code (``'753125'``)
    ou une valeur métier n'est jamais touché.
    """
    if not user_vers_canon:
        return params
    return {k: _traduire_valeur(v, user_vers_canon) for k, v in params.items()}


def _motif(noms: dict):
    if not noms:
        return None
    return re.compile(r"(?<![\w])(" + "|".join(map(re.escape, sorted(noms, key=len, reverse=True))) + r")(?![\w])")


def _traduire_texte(texte: str, noms: dict, motif) -> str:
    return motif.sub(lambda m: noms[m.group(1)], texte) if motif else texte


def _traduire_objet(o, noms: dict, motif):
    """Traduit récursivement chaînes (mots entiers), listes et valeurs de dictionnaires (pas les clés)."""
    if isinstance(o, str):
        return noms.get(o) or _traduire_texte(o, noms, motif)
    if isinstance(o, list):
        return [_traduire_objet(x, noms, motif) for x in o]
    if isinstance(o, tuple):
        return tuple(_traduire_objet(x, noms, motif) for x in o)
    if isinstance(o, dict):
        return {k: _traduire_objet(v, noms, motif) for k, v in o.items()}
    return o


def noms_affiches(canon_vers_user: dict) -> dict:
    """Rôles retraduits à la sortie : tout sauf les dates et la quantité (valeurs calculées dans les résultats)."""
    return {c: u for c, u in canon_vers_user.items() if c not in DATE_COLUMNS and c != "quantity"}


#: ``meta`` en lignes de tableau (une colonne par clé) : leurs colonnes de groupe sont retraduites
TABLES_META = ("year_summary", "calendar", "calendar_year", "rolling_summary")


def traduire_resultat(res, canon_vers_user: dict):
    """Copie du résultat avec les noms de l'utilisateur partout (tableau, paramètres, graphe, textes)."""
    noms = noms_affiches(canon_vers_user)
    if not noms:
        return res
    motif = _motif(noms)
    table = res.table.rename(columns={c: u for c, u in noms.items() if c in res.table.columns
                                      and u not in res.table.columns})
    # cellules qui contiennent un nom de colonne (ex. liste des critères d'un dive-in)
    for col in table.columns:
        s = table[col]
        texte = pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s) or \
            isinstance(s.dtype, pd.CategoricalDtype)
        if texte and s.astype(object).map(lambda v: isinstance(v, str) and v in noms).any():
            table[col] = s.astype(object).map(lambda v: noms.get(v, v) if isinstance(v, str) else v)
    meta = _traduire_objet(dict(res.meta), noms, motif)
    for cle in TABLES_META:                     # résumés en lignes (tev_bayes) : colonnes aux noms de l'utilisateur
        if isinstance(meta.get(cle), list):
            meta[cle] = [{(noms[k] if k in noms and noms[k] not in d else k): v for k, v in d.items()}
                         if isinstance(d, dict) else d for d in meta[cle]]
    out = replace(
        res, table=table,
        label=_traduire_texte(res.label or "", noms, motif),
        description=_traduire_texte(res.description or "", noms, motif),
        params=_traduire_objet(dict(res.params), noms, motif),
        meta=meta,
        plot_defaults=_traduire_objet(dict(res.plot_defaults), noms, motif),
        warnings=[_traduire_texte(w, noms, motif) for w in res.warnings],
    )
    out.noms = dict(canon_vers_user)
    return out


def vers_canonique(nom, canon_vers_user: dict | None):
    """Nom canonique d'une colonne donnée sous le nom de l'utilisateur (sinon inchangé)."""
    if not canon_vers_user:
        return nom
    inverse = {u: c for c, u in canon_vers_user.items()}
    return _traduire_valeur(nom, inverse)


def colonnes_canoniques(df: pd.DataFrame, canon_vers_user: dict | None) -> pd.DataFrame:
    """Table aux noms de l'utilisateur -> noms canoniques (pour les fonctions de présentation)."""
    if not canon_vers_user:
        return df
    inverse = {u: c for c, u in canon_vers_user.items() if u in df.columns and c not in df.columns}
    return df.rename(columns=inverse)
