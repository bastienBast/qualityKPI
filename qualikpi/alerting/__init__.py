"""qualikpi.alerting — détection de dérives sur les retours chargés (reprise de bibeye ``run_alert``).

Ce n'est pas un KPI : c'est un run (hebdomadaire) qui lit la base, applique des règles et écrit des alertes.
Il vit dans qualikpi pour pouvoir, plus tard, s'appuyer sur ses KPI. ``import qualikpi`` ne charge jamais
ce sous-paquet.

Règles (même trame que le registre des KPI : nom -> description, fonction) :

- ``delta_n`` : :func:`qualikpi.alerting.delta_n.executer_delta_n`
- ``csbo``    : :func:`qualikpi.alerting.csbo.executer_csbo`

Enchaînement complet : :func:`qualikpi.alerting.run.run_alert` (commande ``run_alert``).
Sources de données : :class:`SourceOracle` (requêtes du dossier ``sql/``) ou :class:`SourceMemoire`.
Noms de colonnes : ceux d'Oracle, sans renommage.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .csbo import executer_csbo
from .delta_n import executer_delta_n
from .run import calculer_alertes, run_alert
from .sources import SourceMemoire, SourceOracle


@dataclass(frozen=True)
class Regle:
    name: str
    label: str
    description: str
    func: Callable


REGLES = {
    "delta_n": Regle("delta_n", "Delta N (répartition des groupes de dommage)",
                     "Un CAI a plus de retours d'un groupe de dommage que sa catégorie ne le laisse attendre, sur "
                     "les 6 derniers trimestres ET au moins autant sur le dernier mois.", executer_delta_n),
    "csbo": Regle("csbo", "CSBO+ (retours Q / L / Z)",
                  "Trop de retours Q, L ou Z (ARD 3, 4, 9) chargés sur le dernier mois.", executer_csbo),
}

__all__ = ["REGLES", "Regle", "SourceMemoire", "SourceOracle", "calculer_alertes", "executer_csbo",
           "executer_delta_n", "run_alert"]
