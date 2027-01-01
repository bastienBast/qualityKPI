"""Run d'alerte : Delta N + CSBO+, contexte des retours, écriture (bibeye : alerts_process.run_alert).

En ligne de commande (déclarée dans pyproject.toml) ::

    run_alert                         # run hebdo : calcul + écriture dans Oracle
    run_alert --sans-export           # calcul seul, rien n'est écrit (aperçu dans la console)
    run_alert --date-chargement 2026-12-01 --date-alerte 15/12/2026
    run_alert --annuler ~/.qualikpi/journal_alerting/20261222_100000_alertes.json
    run_alert --rejouer 15/12/2026 [--sortie rejeu/]   # rejoue un run passé et compare à la base
    run_alert --version v2 --sans-export               # nouvelle version (maille pays, FIXE / STAT)
    run_alert --version v2 --rejouer 01/12/2026,08/12/2026,15/12/2026
    run_alert --version v2 --tables-v2 azure://COMPTE/CONTENEUR/alerting_v2 --initialiser-tables-v2
    run_alert --version v2 --tables-v2 azure://COMPTE/CONTENEUR/alerting_v2 --clusters azure://…/clusters.csv
    (tables v2 en CSV, sur Azure ou dans un dossier, quand elles ne peuvent pas être créées dans Oracle)
    (v2 : Delta N, CSBO+, CUSUM, EMERGENCE, COHORTE, FUNNEL, PROJECTION ; choix par périmètre dans
    alert_scope_v2, seuils dans alert_param_v2)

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


def calculer_alertes(source, date_chargement=None, date_alerte: str | None = None, version: str = "v1",
                     defauts: dict | None = None, diagnostic: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Calcule les alertes sans rien écrire.

    ``version`` : « v1 » (bibeye, validée) : renvoie (détail Delta N, tableau des alertes) ;
    « v2 » (voir :mod:`qualikpi.alerting.v2`) : renvoie (détail Delta N, synthèse, une ligne par algorithme
    déclenché). ``defauts`` (v2) : réglage des cases sans ligne de paramètres, par algorithme.
    """
    if version == "v2":
        from .v2 import calculer_alertes_v2

        return calculer_alertes_v2(source, date_chargement=date_chargement, date_alerte=date_alerte,
                                   defauts=defauts, diagnostic=diagnostic)
    if version != "v1":
        raise ValueError(f"version {version!r} : attendu « v1 » ou « v2 ».")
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


def source_depuis_configuration(conf: dict, connexion, schema: str | None = None, version: str = "v1",
                                table_clusters: str | None = None, tables_v2=None, clusters=None):
    """SourceOracle, ou SourceTables (tables v2 en CSV) si ``tables_v2`` est donné (ou configuré) en v2."""
    from .sources import SourceOracle

    tables_v2 = tables_v2 or conf.get("tables_v2")
    clusters = clusters or conf.get("clusters")
    if version == "v2" and tables_v2:
        from .stockage import SourceTables

        source = SourceTables(connexion, tables_v2, schema=schema or conf["schema"], langue=conf["langue"],
                              clusters=clusters, table_clusters=table_clusters or conf.get("table_clusters"))
        print(f"# Tables v2 : {source.stockage!r}" + (f" ; clusters : {clusters}" if clusters else ""))
        return source
    if version == "v2":
        from .ecriture import MESSAGE_V2

        raise ValueError(MESSAGE_V2 + " Indiquer --tables-v2 (ou [ALERTING] tables_v2 du .cfg).")
    return SourceOracle(connexion, schema=schema or conf["schema"], langue=conf["langue"],
                        table_clusters=table_clusters or conf.get("table_clusters"))


def run_alert(source=None, connexion=None, export: bool = True, date_chargement=None,
              date_alerte: str | None = None, schema: str | None = None, journal=None, version: str = "v1",
              defauts: dict | None = None, table_clusters: str | None = None, tables_v2=None, clusters=None,
              diagnostic: str | None = None):
    """Calcule les alertes et, si ``export``, les écrit dans Oracle. Renvoie (détail, tableau, journal).

    ``version`` « v2 » : pas d'écriture dans Oracle (une seule table d'alertes, BI1_F_ALERT_BOARD) ; avec
    ``tables_v2`` (CSV sur Azure ou dans un dossier), écrit alert_delta_n_v2 / alert_rule_v2 / alert_board_v2 de
    cet emplacement. Dans Dataiku : :func:`.dataiku_dss.run_alert_dataiku` (datasets).
    """
    from .connexion import configuration, ouvrir_connexion
    from .ecriture import ecrire_alertes

    conf = configuration() if source is None or connexion is None else None
    if source is None:
        connexion = connexion or ouvrir_connexion(conf)
        source = source_depuis_configuration(conf, connexion, schema, version, table_clusters, tables_v2, clusters)
    diag = {} if version == "v2" else None          # journal des cases (diagnostic, tables du journal)
    resultat = calculer_alertes(source, date_chargement=date_chargement, date_alerte=date_alerte,
                                version=version, defauts=defauts, diagnostic=diag)
    if diagnostic and diag and "delta_n" in diag:
        d = diag["delta_n"]
        d.to_csv(diagnostic, index=False, sep=";", decimal=",", encoding="utf-8-sig")
        print(f"# Diagnostic Delta N : {len(d)} case(s), {int(d['ALERTE'].sum())} en alerte -> {diagnostic}")
        print(d.head(15)[["CAI", "COUNTRY_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "OBSERVED", "EXPECTED", "Z_6Q",
                          "RETURNS_MONTH", "Z_MONTH", "METHOD", "THRESHOLD", "Z_THRESHOLD", "ALERTE"]]
              .round(2).to_string(index=False))
    detail, tableau = resultat[0], resultat[1]
    regles = resultat[2] if len(resultat) > 2 else None

    print("# Résultats")
    print("## Détail Delta N", detail, sep="\n")
    if regles is not None:
        print("## Une ligne par algorithme déclenché", regles, sep="\n")
    print("## Tableau des alertes" + (" (synthèse)" if regles is not None else ""), tableau, sep="\n")
    chemin = None
    if export and version == "v2" and getattr(source, "stockage", None) is not None:
        from .stockage import ecrire_tables_v2

        ecrire_tables_v2(source.stockage, detail, tableau, regles)
        from .explication import Explication, ecrire_journal

        ecrire_journal(source.stockage, Explication(detail, tableau, regles, diag, date_alerte or time.strftime(
            "%d/%m/%Y"), date_chargement or source.derniere_date_chargement()))
        print("# Pour annuler : run_alert --version v2 --effacer-jour "
              + (date_alerte or time.strftime("%d/%m/%Y")))
    elif export:
        schema = schema or getattr(source, "schema", None) or (conf or configuration())["schema"]
        chemin = ecrire_alertes(connexion, schema, detail, tableau, journal=journal, version=version,
                                regles=regles)
    else:
        print("# Sans export : rien n'est écrit dans la base")
    return detail, tableau, chemin


def defauts_ligne_de_commande(args) -> dict | None:
    """--forcer-methode -> méthode Delta N imposée à toutes les cases (v2, pour comparer à la v1).

    Les seuils se règlent dans la table de paramètres (alert_param_v2), pas en ligne de commande.
    """
    if getattr(args, "forcer_methode", None):
        return {"DELTA_N": {"METHOD_FORCEE": args.forcer_methode.upper()}}
    return None


def main(argv=None) -> int:
    """Point d'entrée de la commande ``run_alert``."""
    p = argparse.ArgumentParser(prog="run_alert", description="Alertes sur les retours clients (v1 : Delta N et "
                                                             "CSBO+ ; v2 : + CUSUM, EMERGENCE, COHORTE, FUNNEL, "
                                                             "PROJECTION).")
    p.add_argument("--sans-export", action="store_true", help="calculer sans rien écrire dans la base")
    p.add_argument("--date-chargement", help="date de chargement de référence (défaut : la dernière en base)")
    p.add_argument("--date-alerte", help="ALERT_DATE au format JJ/MM/AAAA (défaut : aujourd'hui)")
    p.add_argument("--schema", help="schéma Oracle (défaut : configuration, BI1_DM)")
    p.add_argument("--oracle-py", metavar="FICHIER",
                   help="prendre la connexion dans ce fichier oracle.py (défaut : sandbox/oracle.py si pas de .cfg)")
    p.add_argument("--version", choices=["v1", "v2"], default="v1",
                   help="v1 : algorithme et tables de bibeye (défaut) ; v2 : maille pays, méthode FIXE / STAT, "
                        "tables v2 hors d'Oracle (--tables-v2, ou datasets Dataiku)")
    p.add_argument("--forcer-methode", choices=["FIXE", "STAT", "fixe", "stat"],
                   help="v2 : méthode Delta N appliquée à TOUTES les cases, lignes de paramètres comprises (les "
                        "seuils des lignes restent ceux du fichier) ; pour comparer sans modifier les paramètres")
    p.add_argument("--explication", metavar="FICHIER.html",
                   help="v2 : rapport HTML pour comprendre le run (bilan, fonctionnement des algorithmes, pourquoi une "
                        "alerte ou pas, calibrage) ; rien n'est écrit dans les tables")
    p.add_argument("--diagnostic", metavar="FICHIER.csv",
                   help="v2 : écrire toutes les cases Delta N (z, retours, seuil, alerte ou non), triées par z")
    p.add_argument("--table-clusters", help="v2 : table Oracle CAI -> CLUSTER_RESULT (défaut : configuration)")
    p.add_argument("--tables-v2", metavar="EMPLACEMENT",
                   help="v2 : tables v2 en CSV hors d'Oracle : azure://COMPTE/CONTENEUR/dossier ou un dossier local "
                        "(défaut : [ALERTING] tables_v2 du .cfg)")
    p.add_argument("--clusters", metavar="EMPLACEMENT",
                   help="v2 : clusters en CSV (CAI, CLUSTER_RESULT) : fichier ou dossier, local ou azure://…")
    p.add_argument("--initialiser-tables-v2", action="store_true",
                   help="v2 : créer alert_param_v2 (repris du paramétrage v1) et alert_scope_v2 (vide) dans "
                        "--tables-v2 ; une table existante n'est pas touchée")
    p.add_argument("--effacer-jour", metavar="JJ/MM/AAAA",
                   help="v2 avec --tables-v2 : retirer les alertes écrites ce jour-là (équivalent de --annuler)")
    p.add_argument("--rejouer", metavar="DATES",
                   help="rejouer le run comme à cette date (JJ/MM/AAAA ; plusieurs : séparées par des virgules) "
                        "et comparer aux alertes écrites en base ces jours-là ; rien n'est écrit")
    p.add_argument("--base", choices=["v1", "v2", "v1-recalcul"], default="v1",
                   help="avec --rejouer : comparer aux alertes écrites en base (v1 : la production, défaut ; v2) ou "
                        "à la v1 recalculée le même jour (v1-recalcul)")
    p.add_argument("--sans-historique", action="store_true",
                   help="avec --rejouer : ne pas tenir compte des alertes déjà levées dans le mois (des deux côtés)")
    p.add_argument("--sortie", metavar="DOSSIER", help="avec --rejouer : écrire les tables en CSV dans ce dossier")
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
        if args.initialiser_tables_v2 or args.effacer_jour:
            from .connexion import configuration, ouvrir_connexion
            from .stockage import effacer_jour, initialiser_tables_v2, ouvrir_stockage

            conf = configuration()
            emplacement = args.tables_v2 or conf.get("tables_v2")
            if not emplacement:
                raise ValueError("Indiquer --tables-v2 (ou [ALERTING] tables_v2 dans le .cfg).")
            stockage = ouvrir_stockage(emplacement)
            if args.effacer_jour:
                print(f"Lignes retirées de {stockage!r} : {effacer_jour(stockage, args.effacer_jour)}")
            if args.initialiser_tables_v2:
                source = source_depuis_configuration(conf, ouvrir_connexion(conf), args.schema)
                crees = initialiser_tables_v2(stockage, source.parametres("v1"))
                print(f"Tables créées dans {stockage!r} : {crees or 'aucune (déjà présentes)'}")
            return 0
        if args.explication:
            from .connexion import configuration, ouvrir_connexion
            from .explication import expliquer, rapport_html

            conf = configuration()
            source = source_depuis_configuration(conf, ouvrir_connexion(conf), args.schema, "v2",
                                                 args.table_clusters, args.tables_v2, args.clusters)
            expl = expliquer(source, date_chargement=args.date_chargement, date_alerte=args.date_alerte,
                             defauts=defauts_ligne_de_commande(args))
            stockage = getattr(source, "stockage", None)
            historique = stockage.lire(source.tables["regles"]) if stockage is not None else None
            rapport_html(expl, args.explication, historique=historique)
            print(f"# Rapport écrit : {args.explication}")
            return 0
        if args.rejouer:
            from .connexion import configuration, ouvrir_connexion
            from .rejeu import rejouer_et_comparer

            conf = configuration()
            source = source_depuis_configuration(conf, ouvrir_connexion(conf), args.schema, args.version,
                                                 args.table_clusters, args.tables_v2, args.clusters)
            rejouer_et_comparer(source, args.rejouer, sortie=args.sortie, version=args.version,
                                version_base=args.base, defauts=defauts_ligne_de_commande(args),
                                sans_historique=args.sans_historique)
            return 0
        run_alert(export=not args.sans_export, date_chargement=args.date_chargement,
                  date_alerte=args.date_alerte, schema=args.schema, version=args.version,
                  defauts=defauts_ligne_de_commande(args), table_clusters=args.table_clusters,
                  tables_v2=args.tables_v2, clusters=args.clusters, diagnostic=args.diagnostic)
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
