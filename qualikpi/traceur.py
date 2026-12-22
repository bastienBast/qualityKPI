"""Colonnes réellement lues par un KPI, pour ses paramètres.

Les tables données à un KPI sont souvent bien plus riches que ce dont il a besoin. :func:`colonnes_utilisees`
lance le calcul en observant les colonnes que le code lit (``df["col"]``, ``groupby``, ``dropna(subset=…)``,
``merge(on=…)``, ``.loc[…, "col"]``…), table par table, et les renvoie avec **les noms de l'utilisateur**
(mapping appliqué ; une quantité faite de plusieurs colonnes renvoie toutes ces colonnes).

    res, utilisees = colonnes_utilisees(q, "law_l", by="PCP")
    utilisees["returns"]   # ['CAI', 'ITEM_NB', 'PCP', 'RETURN_DT']

C'est une observation du calcul réel : elle suit les paramètres (``by``, ``within``, ``code``…) et les
critères parcourus par les dive-in. Quand une colonne lue ne peut pas être rattachée à une table précise
(résultat d'une jointure), elle est attribuée aux tables lues par le calcul qui la contiennent.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

import pandas as pd
from pandas.core.indexing import _LocIndexer

_ETAT = threading.local()
_ATTR = "_qualikpi_table"
#: arguments nommés qui désignent des colonnes
_ARGS_COLONNES = ("by", "subset", "on", "left_on", "right_on", "index", "columns", "values", "keys", "id_vars",
                  "value_vars")


def _noms(cle) -> list[str]:
    if isinstance(cle, str):
        return [cle]
    if isinstance(cle, (list, tuple, set, pd.Index)):
        return [c for c in cle if isinstance(c, str)]
    return []


def _noter(df, cle) -> None:
    journal = getattr(_ETAT, "journal", None)
    if journal is None or not isinstance(df, pd.DataFrame):
        return
    table = df.attrs.get(_ATTR) if df.attrs else None
    for c in _noms(cle):
        if c in _ETAT.connues:
            journal.add((table, c))


@contextmanager
def _observer(tables: dict[str, pd.DataFrame]):
    """Remplace temporairement quelques méthodes de pandas pour noter les colonnes lues (fil courant seulement)."""
    originaux = {
        "getitem": pd.DataFrame.__getitem__, "groupby": pd.DataFrame.groupby, "dropna": pd.DataFrame.dropna,
        "merge": pd.DataFrame.merge, "sort_values": pd.DataFrame.sort_values,
        "drop_duplicates": pd.DataFrame.drop_duplicates, "pivot_table": pd.DataFrame.pivot_table,
        "set_index": pd.DataFrame.set_index, "melt": pd.DataFrame.melt, "loc": _LocIndexer.__getitem__,
        "pd_merge": pd.merge,
    }

    def getitem(self, key):
        _noter(self, key)
        return originaux["getitem"](self, key)

    def avec_args(nom):
        def f(self, *args, **kwargs):
            if args:
                _noter(self, args[0])
            for k in _ARGS_COLONNES:
                if k in kwargs:
                    _noter(self, kwargs[k])
            return originaux[nom](self, *args, **kwargs)
        return f

    def loc(self, key):
        if isinstance(key, tuple) and len(key) == 2:
            _noter(self.obj, key[1])
        return originaux["loc"](self, key)

    def pd_merge(left, right, *args, **kwargs):
        for k in ("on", "left_on"):
            _noter(left, kwargs.get(k))
        for k in ("on", "right_on"):
            _noter(right, kwargs.get(k))
        return originaux["pd_merge"](left, right, *args, **kwargs)

    _ETAT.journal = set()
    _ETAT.connues = {c for t in tables.values() for c in t.columns}
    for nom, t in tables.items():
        t.attrs[_ATTR] = nom
    pd.DataFrame.__getitem__ = getitem
    for nom in ("groupby", "dropna", "merge", "sort_values", "drop_duplicates", "pivot_table", "set_index", "melt"):
        setattr(pd.DataFrame, nom, avec_args(nom))
    _LocIndexer.__getitem__ = loc
    pd.merge = pd_merge
    try:
        yield _ETAT.journal
    finally:
        pd.DataFrame.__getitem__ = originaux["getitem"]
        for nom in ("groupby", "dropna", "merge", "sort_values", "drop_duplicates", "pivot_table", "set_index",
                    "melt"):
            setattr(pd.DataFrame, nom, originaux[nom])
        _LocIndexer.__getitem__ = originaux["loc"]
        pd.merge = originaux["pd_merge"]
        for t in tables.values():
            t.attrs.pop(_ATTR, None)
        _ETAT.journal = None


def _vers_utilisateur(table: str, colonne: str, mapping) -> list[str]:
    """Nom(s) de l'utilisateur d'une colonne interne de la table (une quantité peut en avoir plusieurs)."""
    v = mapping.mapping.get(table, {}).get(colonne)
    if v is None:
        return [colonne]
    return [v] if isinstance(v, str) else list(v)


def colonnes_utilisees(q, nom: str, **params):
    """Calcule le KPI en notant les colonnes lues. Renvoie ``(résultat ou exception, {table: [colonnes]})``.

    ``résultat`` est le même que ``q.compute(nom, **params)`` ; en cas d'erreur, l'exception est renvoyée à sa
    place (avec les colonnes lues avant l'erreur). Les colonnes sont aux noms de l'utilisateur, triées.
    """
    tables = q.tables
    with _observer(tables) as journal:
        try:
            res = q.compute(nom, **params)
        except Exception as exc:  # noqa: BLE001 — renvoyée à l'appelant
            res = exc
        lues = set(journal)
    par_table: dict[str, set] = {n: set() for n in tables}
    # tables réellement lues par le calcul : une colonne non rattachée n'est attribuée qu'à elles
    touchees = {t for t, _ in lues if t in tables} or set(tables)
    for table, col in lues:
        cibles = [table] if table in tables and col in tables[table].columns else \
            [n for n, t in tables.items() if n in touchees and col in t.columns]
        for n in cibles:
            par_table[n].update(c for c in _vers_utilisateur(n, col, q.mapping))
    return res, {n: sorted(cols) for n, cols in par_table.items()}
