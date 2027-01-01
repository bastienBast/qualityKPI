"""Faire tourner l'alerting dans Dataiku : lecture Oracle par la connexion Dataiku, résultats dans des datasets.

Cas d'usage : tester la v2 sur les données de **production** sans toucher aux tables de production. Le run
lit Oracle par une connexion déclarée dans Dataiku (son nom, par exemple ``ORACLE_BI1_PROD`` : aucun mot de
passe dans le code) et écrit ses résultats dans des datasets du projet (par exemple sur une connexion
PostgreSQL), où ils se comparent facilement aux alertes de production.

Dans une recette Python Dataiku ::

    from qualikpi.alerting.dataiku_dss import run_alert_dataiku

    run_alert_dataiku(
        connexion_oracle="ORACLE_BI1_PROD",          # nom de la connexion dans Dataiku
        schema="BI1_DM",
        datasets={                                    # tables lues dans Dataiku plutôt que dans Oracle
            "parametres_v2": "alert_param_v2",        #   seuils (colonnes de alert_param_v2)
            "perimetres_v2": "alert_scope_v2",        #   choix des algorithmes (alert_scope_v2)
            "clusters": "clusters",                   #   CAI -> CLUSTER_RESULT
        },
        sorties={                                     # datasets écrits (PostgreSQL ou autre)
            "detail": "alert_delta_n_v2",
            "regles": "alert_rule_v2",                #   relu au run suivant : alerte pas relevée le même mois
            "synthese": "alert_board_v2",
        },
    )

Ce qui change par rapport au run Oracle
- **Lecture** : ``dataiku.SQLExecutor2(connection=…)`` à la place d'oracledb. Les requêtes du dossier ``sql/``
  sont les mêmes ; les valeurs (dates, listes de CAI…) y sont écrites en littéraux SQL (SQLExecutor2 ne prend
  pas de variables liées) : elles viennent toujours des données ou du code, jamais d'une saisie.
- **Tables lues dans Dataiku** (``datasets``) : chaque table d'entrée peut venir d'un dataset au lieu d'Oracle
  (les tables v2 ne sont pas dans Oracle). Une table v2 non citée : seuils par défaut, aucune alerte déjà levée.
- **Écriture** : dans les datasets de ``sorties``, en **historique** : les lignes du même ALERT_DATE sont
  remplacées (relancer le même jour ne crée pas de doublon), les autres jours sont gardés. Rien n'est écrit
  dans Oracle.
- **Alertes déjà levées** : lues dans le dataset ``sorties["regles"]``.

Rejeu et comparaison avec la production (v1, BI1_F_ALERT_BOARD lu dans Oracle) : :func:`rejouer_dataiku`.
Point de départ du paramétrage : :func:`parametres_v2_depuis_v1` (reprend BI1_R_ALERT_PARAM).
"""
from __future__ import annotations

import datetime as dt
import re

import numpy as np
import pandas as pd

from .sources import texte_sql
from .stockage import (SORTIES, SourceTables, StockageDataiku, ecrire_tables_v2, historiser,
                       parametres_v2_depuis_v1)

#: entrées lisibles dans un dataset Dataiku -> nom logique de SourceTables
ENTREES = {"parametres_v2": "parametres_v2", "perimetres_v2": "perimetres_v2", "regles_v2": "regles",
           "detail_v2": "detail", "synthese_v2": "synthese", "clusters": None}
_BIND = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")


# --------------------------------------------------------------------------- SQL sans variables liées
def litteral_sql(valeur) -> str:
    """Valeur Python -> littéral SQL Oracle (texte entre quotes doublées, date au jour, nombre, NULL)."""
    if valeur is None or valeur is pd.NaT or (isinstance(valeur, float) and np.isnan(valeur)):
        return "NULL"
    if isinstance(valeur, (pd.Timestamp, dt.datetime, dt.date)):
        return f"DATE '{pd.Timestamp(valeur):%Y-%m-%d}'"
    if isinstance(valeur, (bool, np.bool_)):
        return "1" if valeur else "0"
    if isinstance(valeur, (int, np.integer)):
        return str(int(valeur))
    if isinstance(valeur, (float, np.floating)):
        return repr(float(valeur))
    return "'" + str(valeur).replace("'", "''") + "'"


def remplacer_binds(sql: str, binds: dict | None) -> str:
    """Remplace chaque ``:nom`` par le littéral de ``binds[nom]`` (en une passe : un littéral n'est jamais
    relu ; rien n'est remplacé dans les textes entre quotes). Un ``:nom`` absent de ``binds`` est une erreur."""
    binds = binds or {}

    def un(m):
        nom = m.group(1)
        if nom not in binds:
            raise KeyError(f"Variable :{nom} sans valeur.")
        return litteral_sql(binds[nom])
    morceaux = re.split(r"('(?:[^']|'')*')", sql)
    return "".join(p if i % 2 else _BIND.sub(un, p) for i, p in enumerate(morceaux))


def _executeur_dataiku(connexion: str):
    import dataiku

    executeur = dataiku.SQLExecutor2(connection=connexion)
    return lambda sql: executeur.query_to_df(sql)


class _StockageFonctions:
    """Stockage fait de deux fonctions (essais)."""

    def __init__(self, lire, ecrire=None):
        self.lire, self._ecrire = lire, ecrire

    def __repr__(self):
        return "datasets (essai)"

    def existe(self, nom):
        return not self.lire(nom).empty

    def ecrire(self, nom, df):
        if self._ecrire is None:
            raise RuntimeError("écriture non prévue")
        self._ecrire(nom, df)


class _ClustersDataset:
    def __init__(self, stockage, nom):
        self.stockage, self.nom = stockage, nom

    def lire_tout(self):
        return self.stockage.lire(self.nom)


class SourceDataiku(SourceTables):
    """Comme :class:`SourceTables`, lecture d'Oracle par une connexion Dataiku, tables v2 dans des datasets.

    ``datasets`` : {entrée: dataset} pour les entrées de ``ENTREES`` ; une entrée absente est lue dans Oracle.
    ``executer`` / ``lire_dataset`` / ``ecrire_dataset`` : à fournir en essai (par défaut : API Dataiku).
    """

    def __init__(self, connexion_oracle: str, schema: str = "BI1_DM", langue: str = "FRFR",
                 datasets: dict | None = None, afficher_sql: bool = False, table_clusters: str | None = None,
                 executer=None, lire_dataset=None, ecrire_dataset=None):
        datasets = dict(datasets or {})
        inconnues = set(datasets) - set(ENTREES)
        if inconnues:
            raise KeyError(f"datasets : entrée(s) inconnue(s) {sorted(inconnues)} (connues : {sorted(ENTREES)}).")
        stockage = _StockageFonctions(lire_dataset, ecrire_dataset) if lire_dataset else StockageDataiku()
        tables = {cle: None for cle in ("parametres_v2", "perimetres_v2", "regles", "detail", "synthese")}
        tables.update({ENTREES[k]: v for k, v in datasets.items() if ENTREES[k]})
        clusters = _ClustersDataset(stockage, datasets["clusters"]) if datasets.get("clusters") else None
        super().__init__(None, stockage, schema=schema, langue=langue, tables=tables, clusters=clusters,
                         afficher_sql=afficher_sql, table_clusters=table_clusters)
        self.connexion_oracle = connexion_oracle
        self._executer = executer or _executeur_dataiku(connexion_oracle)

    def _lire(self, nom: str, binds: dict | None = None, **remplacements) -> pd.DataFrame:
        sql = remplacer_binds(texte_sql(nom, schema=self.schema, **remplacements), binds)
        if self.afficher_sql:
            print(sql)
        df = self._executer(sql)
        df.columns = [str(c).upper() for c in df.columns]
        return df


# --------------------------------------------------------------------------- runs
def source_dataiku(connexion_oracle: str, schema: str = "BI1_DM", langue: str = "FRFR",
                   datasets: dict | None = None, sorties: dict | None = None, **kwargs) -> SourceDataiku:
    """SourceDataiku ; par défaut, les alertes déjà levées se lisent dans le dataset de sortie ``regles``."""
    datasets = dict(datasets or {})
    for sortie, entree in (("regles", "regles_v2"), ("synthese", "synthese_v2"), ("detail", "detail_v2")):
        if sorties and sorties.get(sortie):
            datasets.setdefault(entree, sorties[sortie])
    return SourceDataiku(connexion_oracle, schema=schema, langue=langue, datasets=datasets, **kwargs)


def _stockage_sortie(source, ecrire_dataset):
    if ecrire_dataset is not None:
        lire = getattr(getattr(source, "stockage", None), "lire", None) or (lambda nom: pd.DataFrame())
        return _StockageFonctions(lire, ecrire_dataset)
    return StockageDataiku()


def run_alert_dataiku(connexion_oracle: str, sorties: dict, datasets: dict | None = None, schema: str = "BI1_DM",
                      langue: str = "FRFR", date_alerte: str | None = None, date_chargement=None,
                      defauts: dict | None = None, ecrire: bool = True, source=None, ecrire_dataset=None,
                      dossier_rapport: str | None = None, statuts=None, ecrire_rapport=None, journal=None):
    """Run v2 dans Dataiku : lit Oracle par ``connexion_oracle``, écrit dans les datasets de ``sorties``
    ({"detail", "regles", "synthese"} -> dataset). ``ecrire=False`` : calcul seul. Renvoie (détail, synthèse,
    règles).

    ``dossier_rapport`` : identifiant d'un dossier géré Dataiku ; y écrit ``alerting_v2_AAAAMMJJ.html``, le rapport
    pour comprendre le run (:mod:`.explication`), tiré du même calcul. L'historique vient du dataset
    ``sorties["regles"]`` ; ``statuts`` (facultatif) : alertes qualifiées, pour la section précision.
    ``ecrire_rapport`` : fonction (nom, octets) à la place du dossier géré (essais).

    ``journal`` : True (noms par défaut, :data:`.explication.NOMS_JOURNAL`) ou {"journal", "classes",
    "trimestres", "runs"} -> dataset : enregistre le journal du run (toutes les cases, alerte ou non, avec la
    raison), lu par la page « Algorithmes d'alerte » de la webapp ; 26 derniers runs gardés."""
    from .run import calculer_alertes

    inconnues = set(sorties) - set(SORTIES)
    if inconnues:
        raise KeyError(f"sorties : {sorted(inconnues)} inconnue(s) (connues : {sorted(SORTIES)}).")
    source = source or source_dataiku(connexion_oracle, schema, langue, datasets, sorties)
    noms_journal = journal
    journal = {} if (dossier_rapport or ecrire_rapport or noms_journal) else None
    if journal is not None and date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    date_alerte = date_alerte or dt.date.today().strftime("%d/%m/%Y")
    historique = None
    if journal is not None and sorties.get("regles"):
        try:
            historique = getattr(source, "stockage", None).lire(sorties["regles"])
        except Exception:  # noqa: BLE001 — premier run : pas encore de dataset
            historique = None
    detail, synthese, regles = calculer_alertes(source, date_chargement=date_chargement, date_alerte=date_alerte,
                                                version="v2", defauts=defauts, diagnostic=journal)
    if journal is not None and noms_journal and ecrire:
        from .explication import Explication, ecrire_journal

        ecrire_journal(_stockage_sortie(source, ecrire_dataset), Explication(
            detail, synthese, regles, journal, date_alerte, date_chargement),
            noms=noms_journal if isinstance(noms_journal, dict) else None)
    if dossier_rapport or ecrire_rapport:
        from .explication import Explication, rapport_html

        expl = Explication(detail, synthese, regles, journal, date_alerte, date_chargement)
        page = rapport_html(expl, historique=historique, statuts=statuts).encode("utf-8")
        nom = f"alerting_v2_{pd.to_datetime(date_alerte, dayfirst=True):%Y%m%d}.html"
        if ecrire_rapport is not None:
            ecrire_rapport(nom, page)
        else:
            import io

            import dataiku

            dataiku.Folder(dossier_rapport).upload_stream(nom, io.BytesIO(page))
        print(f"# Rapport pour comprendre le run : {nom}")
    print(f"# {len(synthese)} alerte(s) (synthèse), {len(regles)} déclenchement(s) d'algorithme")
    if ecrire:
        ecrire_tables_v2(_stockage_sortie(source, ecrire_dataset), detail, synthese, regles, noms=sorties)
    else:
        print("# Sans écriture")
    return detail, synthese, regles


def rejouer_dataiku(connexion_oracle: str, jours, datasets: dict | None = None, sorties: dict | None = None,
                    schema: str = "BI1_DM", langue: str = "FRFR", version: str = "v2", version_base: str = "v1",
                    defauts: dict | None = None, sans_historique: bool = False, source=None,
                    ecrire_dataset=None) -> dict:
    """Rejoue ``version`` (v1 ou v2) aux dates ``jours`` et compare aux alertes de ``version_base`` :
    « v1 » = la production (BI1_F_ALERT_BOARD lu dans Oracle) ; « v1-recalcul » = la v1 recalculée le même jour ;
    « v2 » = les datasets ``detail_v2`` / ``synthese_v2``.

    ``sans_historique`` : aucune version ne tient compte des alertes déjà levées dans le mois.
    ``sorties`` (facultatif) : {"ecarts": dataset, "synthese_rejeu": dataset, "regles": dataset} — écarts de
    chaque jour (colonne JOUR), synthèse semaine par semaine, et (v2) une ligne par algorithme déclenché, en
    historique. Rien n'est écrit dans Oracle.
    """
    from .rejeu import lire_jours, rejouer_et_comparer

    source = source or SourceDataiku(connexion_oracle, schema=schema, langue=langue, datasets=datasets)
    res = rejouer_et_comparer(source, jours, version=version, version_base=version_base, defauts=defauts,
                              sans_historique=sans_historique)
    if sorties:
        stockage = _stockage_sortie(source, ecrire_dataset)
        if sorties.get("ecarts"):
            ecarts = pd.concat([res[j]["ecarts_tableau"].assign(JOUR=j) for j in lire_jours(jours)],
                               ignore_index=True)
            historiser(stockage, sorties["ecarts"], ecarts, ["JOUR"], cle_jour="JOUR")
        if sorties.get("synthese_rejeu"):
            historiser(stockage, sorties["synthese_rejeu"], res["synthese"], ["JOUR"], cle_jour="JOUR")
        if sorties.get("regles") and version == "v2":
            regles = pd.concat([res[j]["regles"] for j in lire_jours(jours) if "regles" in res[j]], ignore_index=True)
            historiser(stockage, sorties["regles"], regles, SORTIES["regles"])
    return res


__all__ = ["SourceDataiku", "litteral_sql", "parametres_v2_depuis_v1", "rejouer_dataiku", "remplacer_binds",
           "run_alert_dataiku", "source_dataiku"]
