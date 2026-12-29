"""Suivi de l'avancement des calculs longs (ex. ``tev_bayes`` en MCMC).

Le KPI signale où il en est ; l'appelant décide quoi en faire (barre de progression Streamlit, log, rien) :

    from qualikpi.suivi import suivi

    with suivi(lambda fait, total, texte: print(f"{fait}/{total} {texte}")):
        res = q.tev_bayes(by="CAI", target="753125", method="mcmc")

Sans ``suivi``, rien n'est signalé (aucun coût). Une erreur dans la fonction de suivi n'interrompt jamais le
calcul. Valable dans le fil d'exécution qui ouvre le ``with`` (variable de contexte).
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator, Optional

Rappel = Callable[[float, int, str], None]
_RAPPEL: ContextVar[Optional[Rappel]] = ContextVar("qualikpi_suivi", default=None)


@contextmanager
def suivi(rappel: Rappel) -> Iterator[None]:
    """Active le suivi : ``rappel(fait, total, texte)`` est appelé à chaque étape des calculs longs."""
    jeton = _RAPPEL.set(rappel)
    try:
        yield
    finally:
        _RAPPEL.reset(jeton)


def signaler(fait: float, total: int, texte: str = "") -> None:
    """Étape franchie (appelé par les KPI). ``fait`` peut être fractionnaire (étape en cours à moitié faite).
    Sans suivi actif, ne fait rien."""
    rappel = _RAPPEL.get()
    if rappel is None:
        return
    try:
        rappel(float(fait), int(total), str(texte))
    except Exception:  # noqa: BLE001 - le suivi ne doit jamais casser le calcul
        pass
