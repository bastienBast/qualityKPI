"""Écriture des alertes dans Oracle : une seule transaction, et un journal pour pouvoir annuler.

bibeye écrivait le détail Delta N puis le tableau des alertes en deux validations séparées : une erreur sur
la seconde laissait la première écrite. Ici, tout ou rien. Chaque ligne insérée est notée (ROWID) dans un
journal JSON ; :func:`annuler` supprime exactement ces lignes.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import numpy as np
import pandas as pd

from .sources import texte_sql

COLONNES_DELTA_N = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "FAMILY_AGE", "DELTA_N"]
COLONNES_TABLEAU = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "DELTA_N", "CS",
                    "RETURN_NB", "QLZ_PERCENTAGE"]
COLONNES_DELTA_N_V2 = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE",
                      "FAMILY_AGE", "OBSERVED", "EXPECTED", "DELTA_N"]
COLONNES_TABLEAU_V2 = ["ALERT_DATE", "CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE",
                       "RULES_TRIGGERED", "NB_RULES", "DELTA_N", "Z_6Q", "CS", "CUSUM", "EMERGENCE", "FUNNEL",
                       "PROJECTION", "PROJECTION_USINE", "COHORTE", "COHORTE_PART", "RETURN_NB", "QLZ_PERCENTAGE"]
COLONNES_REGLES_V2 = ["ALERT_DATE", "RULE", "CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE",
                      "VALUE", "SCORE", "THRESHOLD", "RETURNS_MONTH", "METHOD", "PARAM_ID", "INFO"]
TABLES = {"delta_n": ("BI1_F_ALERT_DELTA_N", "ecrire_alertes_delta_n.sql", COLONNES_DELTA_N),
          "tableau": ("BI1_F_ALERT_BOARD", "ecrire_tableau_alertes.sql", COLONNES_TABLEAU)}
#: La v2 n'a pas de tables Oracle : une seule table d'alertes, BI1_F_ALERT_BOARD (décision du 31/12/2026). Ses
#: résultats vont dans des datasets Dataiku (run_alert_dataiku) ou des CSV (--tables-v2), en attendant que
#: BI1_F_ALERT_BOARD évolue pour les recevoir.
MESSAGE_V2 = ("Alerting v2 : pas d'écriture dans Oracle (une seule table d'alertes, BI1_F_ALERT_BOARD). Écrire dans "
              "des datasets Dataiku (qualikpi.alerting.dataiku_dss.run_alert_dataiku) ou des CSV (--tables-v2).")
JOURNAL = pathlib.Path("~/.qualikpi/journal_alerting").expanduser()


def _valeur(v):
    """Valeur Python acceptée par oracledb (NaN -> NULL, types numpy -> int / float)."""
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return None if np.isnan(v) else float(v)
    return v


def lignes_a_ecrire(table: pd.DataFrame, colonnes: list[str]) -> list[list]:
    """Lignes de la table, dans l'ordre des colonnes de l'INSERT ; ALERT_DATE (JJ/MM/AAAA) -> date."""
    d = table.reindex(columns=colonnes).copy()
    d["ALERT_DATE"] = pd.to_datetime(d["ALERT_DATE"], dayfirst=True)
    return [[_valeur(v) for v in ligne] for ligne in d.itertuples(index=False, name=None)]


def ecrire_alertes(connexion, schema: str, detail_delta_n: pd.DataFrame, tableau: pd.DataFrame,
                   journal: pathlib.Path | None = None, version: str = "v1",
                   regles: pd.DataFrame | None = None) -> pathlib.Path | None:
    """Insère le détail Delta N et le tableau des alertes (tables vides : rien), en une transaction.

    ``version`` : « v1 » seulement (tables de bibeye). La v2 n'écrit pas dans Oracle : ``ValueError``.
    Renvoie le fichier journal (None si rien n'a été écrit). En cas d'erreur : rollback, rien n'est écrit.
    """
    if version == "v2":
        raise ValueError(MESSAGE_V2)
    tables = TABLES
    tables_a_ecrire = [("delta_n", detail_delta_n), ("tableau", tableau)]
    a_ecrire = {nom: df for nom, df in tables_a_ecrire if not df.empty}
    if not a_ecrire:
        print("# Aucune alerte à écrire")
        return None
    ecrit = {}
    try:
        with connexion.cursor() as cur:
            for nom, df in a_ecrire.items():
                table, fichier, colonnes = tables[nom]
                sql = texte_sql(fichier, schema=schema)
                sql_ret = sql + f" RETURNING ROWIDTOCHAR(ROWID) INTO :{len(colonnes) + 1}"
                rowids = []
                for ligne in lignes_a_ecrire(df, colonnes):
                    sortie = cur.var(str, 40)
                    cur.execute(sql_ret, ligne + [sortie])
                    v = sortie.getvalue()
                    rowids.append(v[0] if isinstance(v, list) else v)
                ecrit[table] = rowids
                print(f"## {table} : {len(rowids)} ligne(s)")
        connexion.commit()
    except BaseException:
        connexion.rollback()
        raise
    dossier = journal or JOURNAL
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{dt.datetime.now():%Y%m%d_%H%M%S}_alertes.json"
    chemin.write_text(json.dumps({"schema": schema, "ecrit_le": dt.datetime.now().isoformat(timespec="seconds"),
                                  "lignes": ecrit}, indent=2), encoding="utf-8")
    print(f"# Journal : {chemin}")
    return chemin


def annuler(connexion, chemin_journal) -> int:
    """Supprime les lignes notées dans un journal d'écriture (une transaction). Renvoie le nombre supprimé."""
    contenu = json.loads(pathlib.Path(chemin_journal).read_text(encoding="utf-8"))
    n = 0
    try:
        with connexion.cursor() as cur:
            for table, rowids in contenu["lignes"].items():
                for rid in rowids:
                    cur.execute(f"DELETE FROM {contenu['schema']}.{table} WHERE ROWID = CHARTOROWID(:1)", [rid])
                    n += cur.rowcount
        connexion.commit()
    except BaseException:
        connexion.rollback()
        raise
    return n
