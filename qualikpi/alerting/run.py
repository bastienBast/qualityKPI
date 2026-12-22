"""Run d'alerte : Delta N + CSBO+, contexte des retours, écriture (bibeye : alerts_process.run_alert).

En ligne de commande (déclarée dans pyproject.toml) ::

    run_alert                         # run hebdo : calcul + écriture dans Oracle
    run_alert --sans-export           # calcul seul, rien n'est écrit (aperçu dans la console)
    run_alert --date-chargement 2026-12-01 --date-alerte 15/12/2026
    run_alert --annuler ~/.qualikpi/journal_alerting/20261222_100000_alertes.json

Code de sortie : 0 si tout s'est bien passé, 1 sinon (erreur notée dans le fichier de log).
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback

import numpy as np
import pandas as pd

from .contexte import retours_des_alertes
from .csbo import executer_csbo
from .delta_n import executer_delta_n

CLES = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]


def calculer_alertes(source, date_chargement=None, date_alerte: str | None = None
                     ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Calcule les alertes sans rien écrire. Renvoie (détail Delta N, tableau des alertes)."""
    print("# Calcul des alertes : Delta N puis CSBO+")
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    date_alerte = date_alerte or time.strftime("%d/%m/%Y")

    detail_delta_n, tableau_delta_n = executer_delta_n(source, date_chargement=date_chargement,
                                                       date_alerte=date_alerte)
    tableau_csbo = executer_csbo(source, date_chargement=date_chargement, date_alerte=date_alerte)

    print("# Calcul terminé : assemblage")
    if tableau_delta_n.empty:
        tableau_delta_n = pd.DataFrame(columns=CLES + ["DELTA_N"])
    if tableau_csbo.empty:
        tableau_csbo = pd.DataFrame(columns=CLES + ["CS"])

    tableau = pd.merge(tableau_delta_n, tableau_csbo, on=CLES, how="outer").fillna(0.0)

    if not tableau.empty:
        print("# Retours du dernier mois des alertes")
        total, qlz = retours_des_alertes(source, tableau["CAI"].values, tableau["RD_DAMAGE_GROUP_C"].values,
                                         tableau["GEOGRAPHIC_AREA_C"].values, date_chargement)
        cles = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
        total = total.groupby(cles)[["N_RETURNS"]].sum().reset_index().rename(columns={"N_RETURNS": "RETURN_NB"})
        if total.empty:
            print("Nombre total de retours du dernier mois introuvable : aucune donnée")
            tableau["RETURN_NB"] = np.nan
        else:
            tableau = tableau.merge(total, on=cles, how="left")

        qlz = qlz.groupby(cles)[["N_RETURNS"]].sum().reset_index().rename(columns={"N_RETURNS": "QLZ_PERCENTAGE"})
        if not qlz.empty:
            tableau = tableau.merge(qlz, on=cles, how="left")
            tableau["QLZ_PERCENTAGE"] = tableau["QLZ_PERCENTAGE"].astype(float)   # pourcentage : décimal
            tableau.loc[tableau["RETURN_NB"] == 0, "QLZ_PERCENTAGE"] = 0
            non_nul = tableau["RETURN_NB"] != 0
            tableau.loc[non_nul, "QLZ_PERCENTAGE"] = (tableau.loc[non_nul, "QLZ_PERCENTAGE"] * 100
                                                       / tableau.loc[non_nul, "RETURN_NB"])
        else:
            tableau["QLZ_PERCENTAGE"] = np.nan

    if not tableau.empty:
        tableau = tableau.fillna({"RETURN_NB": 0, "QLZ_PERCENTAGE": 0})
    return detail_delta_n, tableau


def run_alert(source=None, connexion=None, export: bool = True, date_chargement=None,
              date_alerte: str | None = None, schema: str | None = None, journal=None):
    """Calcule les alertes et, si ``export``, les écrit dans Oracle. Renvoie (détail, tableau, journal)."""
    from .connexion import configuration, ouvrir_connexion
    from .ecriture import ecrire_alertes
    from .sources import SourceOracle

    conf = configuration() if source is None or connexion is None else None
    if source is None:
        connexion = connexion or ouvrir_connexion(conf)
        source = SourceOracle(connexion, schema=schema or conf["schema"], langue=conf["langue"])
    detail, tableau = calculer_alertes(source, date_chargement=date_chargement, date_alerte=date_alerte)

    print("# Résultats")
    print("## Détail Delta N", detail, "## Tableau des alertes", tableau, sep="\n")
    chemin = None
    if export:
        schema = schema or getattr(source, "schema", None) or (conf or configuration())["schema"]
        chemin = ecrire_alertes(connexion, schema, detail, tableau, journal=journal)
    else:
        print("# Sans export : rien n'est écrit dans la base")
    return detail, tableau, chemin


def main(argv=None) -> int:
    """Point d'entrée de la commande ``run_alert``."""
    p = argparse.ArgumentParser(prog="run_alert", description="Alertes Delta N et CSBO+ sur les retours clients.")
    p.add_argument("--sans-export", action="store_true", help="calculer sans rien écrire dans la base")
    p.add_argument("--date-chargement", help="date de chargement de référence (défaut : la dernière en base)")
    p.add_argument("--date-alerte", help="ALERT_DATE au format JJ/MM/AAAA (défaut : aujourd'hui)")
    p.add_argument("--schema", help="schéma Oracle (défaut : configuration, BI1_DM)")
    p.add_argument("--oracle-py", metavar="FICHIER",
                   help="prendre la connexion dans ce fichier oracle.py (défaut : sandbox/oracle.py si pas de .cfg)")
    p.add_argument("--annuler", metavar="JOURNAL", help="supprimer les lignes écrites par un run (fichier journal)")
    p.add_argument("--log", default=os.path.join(os.path.expanduser("~"), "python_log.log"),
                   help="fichier où noter les erreurs (défaut : ~/python_log.log, comme bibeye)")
    args = p.parse_args(argv)
    if args.oracle_py:
        os.environ["QUALIKPI_ORACLE_PY"] = args.oracle_py
    try:
        if args.annuler:
            from .connexion import ouvrir_connexion
            from .ecriture import annuler

            connexion = ouvrir_connexion()
            print(f"{annuler(connexion, args.annuler)} ligne(s) supprimée(s)")
            return 0
        run_alert(export=not args.sans_export, date_chargement=args.date_chargement,
                  date_alerte=args.date_alerte, schema=args.schema)
        return 0
    except Exception:  # noqa: BLE001
        with open(args.log, "a", encoding="utf-8") as log:
            log.write(f"DATE : {time.strftime('%d/%m/%Y %H:%M')}\nRUN : run_alert\n")
            log.write(traceback.format_exc())
            log.write("\n ENDED \n")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
