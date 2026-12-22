"""Où les règles d'alerte lisent leurs données.

Deux sources, avec les mêmes méthodes, pour que les règles ne sachent pas d'où viennent les données :

- :class:`SourceOracle`  : les requêtes du dossier ``sql/`` sur la base (production ou recette) ;
- :class:`SourceMemoire` : des DataFrames en mémoire (tests, banc d'essai), avec le même filtrage que le SQL.

Conditions de lecture des retours (dict, toutes facultatives) :

=====================  =========================================================================
``retour_depuis``      TRUNC(RETURN_DT) >= date
``chargement_depuis``  TRUNC(CREATION_DT) >= date
``chargement_jusqu_au`` TRUNC(CREATION_DT) <= date
``examen_exclu``       EXAM_TYPE_C != valeur (un EXAM_TYPE_C vide est exclu aussi, comme en SQL)
``reclamation_exclue`` CLAIM_TYPE != valeur OU CLAIM_TYPE vide
``rang_rechapage``     RETREAD_RANK {=, >, >=} 0 : type de vie N, R ou C
``manifestations``     MANIFESTATION_C dans la liste
``ards``               ARD_DAMAGE_GROUP_C dans la liste
``grds``               RD_DAMAGE_GROUP_C dans la liste
``cais``               CAI dans la liste
``zones``              GEOGRAPHIC_AREA_C dans la liste
=====================  =========================================================================
"""
from __future__ import annotations

import datetime as dt
import pathlib

import numpy as np
import pandas as pd

from .preparation import preparer_retours

DOSSIER_SQL = pathlib.Path(__file__).parent / "sql"

#: colonnes qui changent avec le type de vie : (CAI, date de fabrication AAAAMM, âge au retour en mois)
COLONNES_TYPE_DE_VIE = {
    "N": ("CAI", "MANUFACT_YEAR_MONTH", "MANUFACT_AGE_MONTH"),
    "C": ("CAI", "MANUFACT_YEAR_MONTH", "MANUFACT_AGE_MONTH"),
    "R": ("RETREAD_CAI", "RETREAD_YEAR_MONTH", "RETREAD_AGE_MONTH"),
}

#: listes : condition -> colonne (alias de table dans retours_alertes.sql)
LISTES = {"manifestations": "r.MANIFESTATION_C", "ards": "ard.ARD_DAMAGE_GROUP_C",
          "grds": "grd.RD_DAMAGE_GROUP_C", "cais": "cai.CAI", "zones": "pays.GEOGRAPHIC_AREA_C"}
OPERATEURS_RANG = ("=", ">", ">=")
CONDITIONS = {"retour_depuis", "chargement_depuis", "chargement_jusqu_au", "examen_exclu",
              "reclamation_exclue", "rang_rechapage", *LISTES}


def _date(valeur) -> dt.datetime:
    """Date sans l'heure (les comparaisons se font au jour, comme TRUNC(…, 'DD'))."""
    return pd.Timestamp(valeur).normalize().to_pydatetime()


def _verifier(conditions: dict) -> None:
    inconnues = set(conditions) - CONDITIONS
    if inconnues:
        raise KeyError(f"Conditions inconnues : {', '.join(sorted(inconnues))}.")
    if "rang_rechapage" in conditions and conditions["rang_rechapage"] not in OPERATEURS_RANG:
        raise ValueError(f"rang_rechapage : {conditions['rang_rechapage']!r} (attendu {OPERATEURS_RANG}).")


def filtres_sql(conditions: dict) -> tuple[str, dict]:
    """Conditions -> lignes « AND … » de retours_alertes.sql et valeurs des binds.

    Les listes sont écrites « (colonne, 0) IN ((:v0, 0), (:v1, 0)…) », comme bibeye : une liste de paires
    n'a pas la limite d'Oracle de 1 000 valeurs (ORA-01795) d'une liste simple.
    """
    _verifier(conditions)
    lignes, binds = [], {}
    if conditions.get("retour_depuis") is not None:
        lignes.append("AND TRUNC(r.RETURN_DT, 'DD') >= :retour_depuis")
        binds["retour_depuis"] = _date(conditions["retour_depuis"])
    if conditions.get("chargement_depuis") is not None:
        lignes.append("AND TRUNC(r.CREATION_DT, 'DD') >= :chargement_depuis")
        binds["chargement_depuis"] = _date(conditions["chargement_depuis"])
    if conditions.get("chargement_jusqu_au") is not None:
        lignes.append("AND TRUNC(r.CREATION_DT, 'DD') <= :chargement_jusqu_au")
        binds["chargement_jusqu_au"] = _date(conditions["chargement_jusqu_au"])
    if conditions.get("examen_exclu") is not None:
        lignes.append("AND r.EXAM_TYPE_C != :examen_exclu")
        binds["examen_exclu"] = str(conditions["examen_exclu"])
    if conditions.get("reclamation_exclue") is not None:
        lignes.append("AND (r.CLAIM_TYPE != :reclamation_exclue OR r.CLAIM_TYPE IS NULL)")
        binds["reclamation_exclue"] = str(conditions["reclamation_exclue"])
    if conditions.get("rang_rechapage") is not None:
        lignes.append(f"AND r.RETREAD_RANK {conditions['rang_rechapage']} 0")      # opérateur vérifié
    for cle, colonne in LISTES.items():
        valeurs = conditions.get(cle)
        if valeurs is None:
            continue
        valeurs = [str(v) for v in np.atleast_1d(np.asarray(valeurs, dtype=object))]
        if not valeurs:
            lignes.append("AND 1 = 0")                       # liste vide : aucune ligne
            continue
        noms = [f"{cle[:3]}{i}" for i in range(len(valeurs))]
        binds.update(zip(noms, valeurs))
        lignes.append(f"AND ({colonne}, 0) IN (" + ", ".join(f"(:{n}, 0)" for n in noms) + ")")
    return "\n".join(lignes), binds


def texte_sql(nom: str, **remplacements) -> str:
    """Texte d'une requête du dossier sql/, avec ses remplacements {…} (noms fixes, jamais des valeurs)."""
    sql = (DOSSIER_SQL / nom).read_text(encoding="utf-8")
    sql = "\n".join(ligne for ligne in sql.splitlines() if not ligne.lstrip().startswith("--"))
    return sql.format(**remplacements)


class SourceOracle:
    """Lecture des données d'alerte sur Oracle (connexion oracledb ouverte par l'appelant)."""

    def __init__(self, connexion, schema: str = "BI1_DM", langue: str = "FRFR", afficher_sql: bool = False):
        self.connexion = connexion
        self.schema = schema
        self.langue = langue
        self.afficher_sql = afficher_sql

    def _lire(self, nom: str, binds: dict | None = None, **remplacements) -> pd.DataFrame:
        sql = texte_sql(nom, schema=self.schema, **remplacements)
        if self.afficher_sql:
            print(sql, binds or {}, sep="\n")
        with self.connexion.cursor() as cur:
            cur.execute(sql, binds or {})
            colonnes = [d[0].upper() for d in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=colonnes)

    def _date_max(self, nom: str, quoi: str) -> pd.Timestamp:
        valeur = pd.Timestamp(self._lire(nom).iloc[0, 0])
        if valeur > pd.Timestamp("now"):
            raise ValueError(f"{quoi} ({valeur}) est dans le futur.")
        return valeur

    def derniere_date_retour(self) -> pd.Timestamp:
        return self._date_max("derniere_date_retour.sql", "Dernier retour")

    def derniere_date_chargement(self) -> pd.Timestamp:
        return self._date_max("derniere_date_chargement.sql", "Date de chargement")

    def parametres(self) -> pd.DataFrame:
        return self._lire("parametres_alertes.sql")

    def tableau_alertes(self) -> pd.DataFrame:
        return self._lire("tableau_alertes.sql")

    def retours_alertes(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        cai, fab, age = COLONNES_TYPE_DE_VIE[type_de_vie]
        filtres, binds = filtres_sql(conditions)
        brut = self._lire("retours_alertes.sql", {"langue": self.langue, **binds},
                          cai=cai, fab=fab, age=age, filtres=filtres)
        return preparer_retours(brut, type_de_vie)


class SourceMemoire:
    """Mêmes lectures que :class:`SourceOracle`, sur des DataFrames (tests, banc d'essai).

    ``retours`` : une ligne par retour, déjà jointe aux référentiels de défauts et de pays : CREATION_DT,
    RETURN_DT, CAI, MANUFACT_YEAR_MONTH, MANUFACT_AGE_MONTH, RETREAD_CAI, RETREAD_YEAR_MONTH,
    RETREAD_AGE_MONTH, RETREAD_RANK, GEOGRAPHIC_AREA_C, ARD_DAMAGE_GROUP_C, RD_DAMAGE_GROUP_C,
    MANIFESTATION_C, EXAM_TYPE_C, CLAIM_TYPE, ITEM_NB.
    ``cais`` : référentiel BI1_R_CAI (CAI, CATEGORY_TB, PRODUCT_LINE_TB) ; un retour dont le CAI n'y est pas
    est écarté (INNER JOIN).
    """

    def __init__(self, retours: pd.DataFrame, cais: pd.DataFrame, parametres: pd.DataFrame,
                 tableau_alertes: pd.DataFrame | None = None):
        self._retours = retours
        self._cais = cais
        self._parametres = parametres
        self._tableau = tableau_alertes if tableau_alertes is not None else pd.DataFrame()

    def derniere_date_retour(self) -> pd.Timestamp:
        return pd.Timestamp(self._retours["RETURN_DT"].max())

    def derniere_date_chargement(self) -> pd.Timestamp:
        return pd.Timestamp(self._retours["CREATION_DT"].max())

    def parametres(self) -> pd.DataFrame:
        return self._parametres.copy()

    def tableau_alertes(self) -> pd.DataFrame:
        return self._tableau.copy()

    def retours_alertes(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        return preparer_retours(self.requete_retours(conditions, type_de_vie), type_de_vie)

    def requete_retours(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        """Ce que renverrait retours_alertes.sql (avant :func:`preparer_retours`)."""
        _verifier(conditions)
        col_cai, fab, age = COLONNES_TYPE_DE_VIE[type_de_vie]
        r = self._retours
        garde = pd.Series(True, index=r.index)
        jour = lambda c: pd.to_datetime(r[c]).dt.normalize()  # noqa: E731
        if conditions.get("retour_depuis") is not None:
            garde &= jour("RETURN_DT") >= _date(conditions["retour_depuis"])
        if conditions.get("chargement_depuis") is not None:
            garde &= jour("CREATION_DT") >= _date(conditions["chargement_depuis"])
        if conditions.get("chargement_jusqu_au") is not None:
            garde &= jour("CREATION_DT") <= _date(conditions["chargement_jusqu_au"])
        if conditions.get("examen_exclu") is not None:        # en SQL, une valeur vide ne passe pas « != »
            garde &= r["EXAM_TYPE_C"].notna() & (r["EXAM_TYPE_C"].astype(str) != str(conditions["examen_exclu"]))
        if conditions.get("reclamation_exclue") is not None:
            garde &= r["CLAIM_TYPE"].isna() | (r["CLAIM_TYPE"].astype(str) != str(conditions["reclamation_exclue"]))
        if conditions.get("rang_rechapage") is not None:
            rang = pd.to_numeric(r["RETREAD_RANK"], errors="coerce")
            garde &= {"=": rang == 0, ">": rang > 0, ">=": rang >= 0}[conditions["rang_rechapage"]]
        colonnes_listes = {"manifestations": "MANIFESTATION_C", "ards": "ARD_DAMAGE_GROUP_C",
                           "grds": "RD_DAMAGE_GROUP_C", "zones": "GEOGRAPHIC_AREA_C"}
        for cle, colonne in colonnes_listes.items():
            if conditions.get(cle) is not None:
                valeurs = {str(v) for v in np.atleast_1d(np.asarray(conditions[cle], dtype=object))}
                garde &= r[colonne].notna() & r[colonne].astype(str).isin(valeurs)
        d = r[garde].merge(self._cais[["CAI", "CATEGORY_TB", "PRODUCT_LINE_TB"]].rename(columns={"CAI": "_CAI"}),
                           left_on=col_cai, right_on="_CAI", how="inner")
        d["CAI"] = d["_CAI"]
        if conditions.get("cais") is not None:
            valeurs = {str(v) for v in np.atleast_1d(np.asarray(conditions["cais"], dtype=object))}
            d = d[d["CAI"].astype(str).isin(valeurs)]
        d = d.assign(YEAR_NUM=pd.to_numeric(d[fab], errors="coerce") // 100, AGE_MONTH=d[age])
        cles = ["CREATION_DT", "CAI", "YEAR_NUM", "GEOGRAPHIC_AREA_C", "ARD_DAMAGE_GROUP_C",
                "RD_DAMAGE_GROUP_C", "CATEGORY_TB", "PRODUCT_LINE_TB", "AGE_MONTH"]
        return d.groupby(cles, dropna=False)["ITEM_NB"].sum(min_count=1).rename("N_RETURNS").reset_index()
