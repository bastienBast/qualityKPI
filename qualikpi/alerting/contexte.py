"""Contexte des alertes : retours du dernier mois (total et Q/L/Z) des CAI en alerte.

Reprise à l'identique de bibeye.alert_context.info_alert_returns, avec les noms de colonnes Oracle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from .csbo import MANIFESTATIONS
from .delta_n import EXCLUSIONS, lire_retours_tous_types


def retours_des_alertes(source, cais, grds, zones, date_chargement, mois: int = 1
                        ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retours chargés depuis ``mois`` mois pour ces CAI, groupes de dommage et zones.

    Renvoie (tous les retours, retours Q/L/Z).
    """
    debut = pd.Timestamp(date_chargement) - relativedelta(months=mois)
    conditions = {"cais": np.unique(cais).tolist(), "grds": np.unique(grds).tolist(),
                  "zones": np.unique(zones).tolist(), "chargement_depuis": debut, **EXCLUSIONS}
    total = lire_retours_tous_types(source, conditions)
    qlz = lire_retours_tous_types(source, dict(conditions, manifestations=MANIFESTATIONS))
    return total, qlz
