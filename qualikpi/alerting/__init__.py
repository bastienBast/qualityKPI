"""qualikpi.alerting — détection de dérives sur les retours chargés (reprise de bibeye ``run_alert``).

Ce n'est pas un KPI : c'est un run (hebdomadaire) qui lit la base, applique des règles et écrit des alertes.
Il vit dans qualikpi pour pouvoir, plus tard, s'appuyer sur ses KPI. ``import qualikpi`` ne charge jamais
ce sous-paquet.

Règles (même trame que le registre des KPI : nom -> description, fonction) :

- ``delta_n`` : :func:`qualikpi.alerting.delta_n.executer_delta_n`
- ``csbo``    : :func:`qualikpi.alerting.csbo.executer_csbo`

Enchaînement complet : :func:`qualikpi.alerting.run.run_alert` (commande ``run_alert``).
Rejeu à une date passée et comparaison avec la base : :func:`qualikpi.alerting.rejeu.rejouer_et_comparer`
(``run_alert --rejouer JJ/MM/AAAA``).
Sources de données : :class:`SourceOracle` (requêtes du dossier ``sql/``) ou :class:`SourceMemoire`.
Noms de colonnes : ceux d'Oracle, sans renommage.

Deux versions : « v1 » (bibeye, validée en recette le 22/12/2026, tables de production) et « v2 » (maille
pays, paramétrage alert_param_v2 avec méthode FIXE ou STAT, algorithmes CUSUM et EMERGENCE en plus,
choix des algorithmes par périmètre, synthèse par CAI × zone × groupe de dommage × vie, tables v2 en datasets Dataiku ou CSV) : voir
:mod:`.v2` et :mod:`.historique`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .csbo import executer_csbo
from .delta_n import executer_delta_n
from .run import calculer_alertes, run_alert
from .rejeu import rejouer, rejouer_et_comparer
from .sources import SourceAuJour, SourceMemoire, SourceOracle
from .historique import executer_cusum, executer_emergence
from .v2 import calculer_alertes_v2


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
    "cusum": Regle("cusum", "CUSUM (v2, hausse durable de la part d'un groupe de dommage)",
                   "La part d'un groupe de dommage dans les retours du CAI (zone × vie) monte depuis plusieurs mois "
                   "par rapport à son propre passé (mois 6 à 23).", executer_cusum),
    "emergence": Regle("emergence", "EMERGENCE (v2, groupe de dommage qui émerge)",
                       "La part d'un groupe de dommage dans les retours du CAI sur 3 mois a nettement augmenté par "
                       "rapport aux 12 mois précédents, ou le groupe est nouveau.", executer_emergence),
}

__all__ = ["REGLES", "Regle", "SourceAuJour", "SourceMemoire", "SourceOracle", "calculer_alertes",
           "calculer_alertes_v2",
           "executer_csbo", "executer_cusum", "executer_delta_n", "executer_emergence", "rejouer", "rejouer_et_comparer", "run_alert"]
