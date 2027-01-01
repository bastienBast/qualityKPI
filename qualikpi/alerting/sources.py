"""Où les règles d'alerte lisent leurs données.

Trois sources, avec les mêmes méthodes, pour que les règles ne sachent pas d'où viennent les données :

- :class:`SourceOracle`  : les requêtes du dossier ``sql/`` sur la base (production ou recette) ;
- :class:`SourceMemoire` : des DataFrames en mémoire (tests, banc d'essai), avec le même filtrage que le SQL ;
- :class:`SourceAuJour`  : une source vue « telle qu'elle était » à une date passée (rejeu).

Deux versions du paramétrage (argument ``version`` des lectures) :

- ``"v1"`` : celle de bibeye (BI1_R_ALERT_PARAM, BI1_F_ALERT_BOARD, BI1_F_ALERT_DELTA_N), maille zone ;
- ``"v2"`` : maille pays ; les retours portent en plus COUNTRY_C, SCULPTURE_C et CLUSTER_RESULT. **Pas de
  tables v2 dans Oracle** (une seule table d'alertes, BI1_F_ALERT_BOARD) : seuils, choix des algorithmes et
  résultats (une ligne par algorithme déclenché, synthèse, détail Delta N) sont des datasets Dataiku
  (:mod:`.dataiku_dss`) ou des CSV (:mod:`.stockage`). Retours, ventes et projection se lisent dans Oracle.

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
``pays``               COUNTRY_C dans la liste
=====================  =========================================================================
"""
from __future__ import annotations

import datetime as dt
import pathlib

import numpy as np
import pandas as pd

from .preparation import preparer_projection, preparer_retours, preparer_usine

DOSSIER_SQL = pathlib.Path(__file__).parent / "sql"
VERSIONS = ("v1", "v2")

#: colonnes qui changent avec le type de vie : (CAI, date de fabrication AAAAMM, âge au retour en mois)
COLONNES_TYPE_DE_VIE = {
    "N": ("CAI", "MANUFACT_YEAR_MONTH", "MANUFACT_AGE_MONTH"),
    "C": ("CAI", "MANUFACT_YEAR_MONTH", "MANUFACT_AGE_MONTH"),
    "R": ("RETREAD_CAI", "RETREAD_YEAR_MONTH", "RETREAD_AGE_MONTH"),
}

#: listes : condition -> colonne (alias de table dans retours_alertes*.sql)
LISTES = {"manifestations": "r.MANIFESTATION_C", "ards": "ard.ARD_DAMAGE_GROUP_C",
          "grds": "grd.RD_DAMAGE_GROUP_C", "cais": "cai.CAI", "zones": "pays.GEOGRAPHIC_AREA_C",
          "pays": "r.COUNTRY_C"}
OPERATEURS_RANG = ("=", ">", ">=")
CONDITIONS = {"retour_depuis", "chargement_depuis", "chargement_jusqu_au", "examen_exclu",
              "reclamation_exclue", "rang_rechapage", *LISTES}

#: fichiers SQL par version
FICHIERS = {
    "v1": {"retours": "retours_alertes.sql", "parametres": "parametres_alertes.sql",
           "tableau": "tableau_alertes.sql", "ecrites_delta_n": "alertes_ecrites_delta_n.sql",
           "ecrites_tableau": "alertes_ecrites_tableau.sql"},
    "v2": {"retours": "v2/retours_alertes_v2.sql", "ventes": "v2/ventes_alertes_v2.sql",
           "projection": "v2/retours_projection_v2.sql", "usine": "v2/retours_usine_v2.sql",
           "production": "v2/production_alertes_v2.sql"},
}


def _pas_de_v2_oracle(version: str, quoi: str) -> None:
    if version == "v2":
        raise ValueError(f"Alerting v2 : {quoi} hors d'Oracle (une seule table d'alertes, BI1_F_ALERT_BOARD). "
                         "Lire les tables v2 dans des datasets Dataiku (dataiku_dss.SourceDataiku) ou des CSV "
                         "(--tables-v2, stockage.SourceTables).")


def _version(version: str) -> str:
    if version not in VERSIONS:
        raise ValueError(f"version {version!r} : attendu {VERSIONS}.")
    return version


def _date(valeur) -> dt.datetime:
    """Date sans l'heure (les comparaisons se font au jour, comme TRUNC(…, 'DD'))."""
    return pd.Timestamp(valeur).normalize().to_pydatetime()


def _verifier(conditions: dict) -> None:
    inconnues = set(conditions) - CONDITIONS
    if inconnues:
        raise KeyError(f"Conditions inconnues : {', '.join(sorted(inconnues))}.")
    if "rang_rechapage" in conditions and conditions["rang_rechapage"] not in OPERATEURS_RANG:
        raise ValueError(f"rang_rechapage : {conditions['rang_rechapage']!r} (attendu {OPERATEURS_RANG}).")


def _liste(valeurs) -> list[str]:
    return [str(v) for v in np.atleast_1d(np.asarray(valeurs, dtype=object))]


def filtres_sql(conditions: dict) -> tuple[str, dict]:
    """Conditions -> lignes « AND … » de retours_alertes*.sql et valeurs des binds.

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
        valeurs = _liste(valeurs)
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


def remplacements_clusters(table_clusters: str | None, schema: str) -> dict:
    """{colonne_cluster, jointure_clusters} de retours_alertes_v2.sql.

    Sans table de clusters configurée, CLUSTER_RESULT est vide : une ligne de paramètres filtrée sur un
    cluster ne s'applique alors à rien.
    """
    if not table_clusters:
        return {"colonne_cluster": "CAST(NULL AS VARCHAR2(100))", "jointure_clusters": ""}
    table = table_clusters if "." in table_clusters else f"{schema}.{table_clusters}"
    return {"colonne_cluster": "clu.CLUSTER_RESULT",
            "jointure_clusters": ("LEFT JOIN (SELECT TRIM(CAI) AS CAI, MAX(CLUSTER_RESULT) AS CLUSTER_RESULT "
                                  f"FROM {table} GROUP BY TRIM(CAI)) clu ON clu.CAI = TRIM(cai.CAI)")}


class SourceOracle:
    """Lecture des données d'alerte sur Oracle (connexion oracledb ouverte par l'appelant).

    ``table_clusters`` : table Oracle CAI -> CLUSTER_RESULT (v2), « TABLE » ou « SCHEMA.TABLE » ; vide = pas de
    clusters. En v2, seuils, choix des algorithmes et alertes déjà levées ne sont pas dans Oracle : utiliser
    :class:`.stockage.SourceTables` ou :class:`.dataiku_dss.SourceDataiku`.
    """

    def __init__(self, connexion, schema: str = "BI1_DM", langue: str = "FRFR", afficher_sql: bool = False,
                 table_clusters: str | None = None):
        self.connexion = connexion
        self.schema = schema
        self.langue = langue
        self.afficher_sql = afficher_sql
        self.table_clusters = table_clusters

    def _lire(self, nom: str, binds: dict | None = None, **remplacements) -> pd.DataFrame:
        sql = texte_sql(nom, schema=self.schema, **remplacements)
        if self.afficher_sql:
            print(sql, binds or {}, sep="\n")
        with self.connexion.cursor() as cur:
            cur.execute(sql, binds or {})
            colonnes = [d[0].upper() for d in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=colonnes)

    def _date_max(self, nom: str, quoi: str, jusqu_au=None) -> pd.Timestamp:
        borne = None if jusqu_au is None else _date(jusqu_au)
        valeur = pd.Timestamp(self._lire(nom, {"jusqu_au": borne}).iloc[0, 0])
        if valeur > pd.Timestamp("now"):
            raise ValueError(f"{quoi} ({valeur}) est dans le futur.")
        return valeur

    def derniere_date_retour(self, jusqu_au=None) -> pd.Timestamp:
        return self._date_max("derniere_date_retour.sql", "Dernier retour", jusqu_au)

    def derniere_date_chargement(self, jusqu_au=None) -> pd.Timestamp:
        return self._date_max("derniere_date_chargement.sql", "Date de chargement", jusqu_au)

    def alertes_ecrites(self, jour, version: str = "v1") -> tuple[pd.DataFrame, pd.DataFrame]:
        """(détail Delta N, tableau) écrits en base ce jour-là (ALERT_DATE). v1 seulement."""
        _pas_de_v2_oracle(version, "alertes écrites")
        f = FICHIERS[_version(version)]
        binds = {"jour": _date(jour)}
        return self._lire(f["ecrites_delta_n"], binds), self._lire(f["ecrites_tableau"], binds)

    def parametres(self, version: str = "v1") -> pd.DataFrame:
        _pas_de_v2_oracle(version, "seuils")
        return self._lire(FICHIERS[_version(version)]["parametres"])

    def tableau_alertes(self, version: str = "v1") -> pd.DataFrame:
        """v1 : BI1_F_ALERT_BOARD (alertes déjà levées). v2 : pas dans Oracle."""
        _pas_de_v2_oracle(version, "alertes déjà levées")
        return self._lire(FICHIERS[_version(version)]["tableau"])

    def ventes_alertes(self, ym_debut: int) -> pd.DataFrame:
        """Ventes par CAI x zone x mois depuis ``ym_debut`` (AAAAMM) : CAI, GEOGRAPHIC_AREA_C, PRODUCT_LINE_TB,
        CATEGORY_TB, YEAR_MONTH, QTY (FUNNEL, PROJECTION)."""
        return self._lire(FICHIERS["v2"]["ventes"], {"ym_debut": int(ym_debut), "langue": self.langue})

    def retours_projection(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        """Retours agrégés par CAI x zone x RD x année de fabrication x année d'âge (PROJECTION)."""
        cai, fab, age = COLONNES_TYPE_DE_VIE[type_de_vie]
        filtres, binds = filtres_sql(conditions)
        brut = self._lire(FICHIERS["v2"]["projection"], {"langue": self.langue, **binds}, cai=cai, fab=fab, age=age,
                          filtres=filtres, **remplacements_clusters(self.table_clusters, self.schema))
        return preparer_projection(brut, type_de_vie)

    def perimetres(self) -> pd.DataFrame:
        """Choix des algorithmes (v2) : pas dans Oracle, vide = tous les algorithmes."""
        return pd.DataFrame()

    def production_alertes(self, ym_debut: int) -> pd.DataFrame:
        """Production par CAI × usine × trimestre de fabrication (FAB_Q = AAAA·10 + trimestre) depuis ``ym_debut``
        (AAAAMM) : CAI, PLANT_C, FAB_Q, QTY (COHORTE, PROJECTION_USINE)."""
        return self._lire(FICHIERS["v2"]["production"], {"ym_debut": int(ym_debut)})

    def retours_usine(self, conditions: dict, fab_depuis: int, charge_depuis) -> pd.DataFrame:
        """Retours des pneus neufs agrégés par CAI × usine × RD × trimestre de fabrication × trimestre d'âge
        (FAB_Q, AGE_Q), fabriqués depuis ``fab_depuis`` (AAAAMM) ; N_CHARGES = chargés depuis ``charge_depuis``."""
        filtres, binds = filtres_sql(dict(conditions, rang_rechapage="="))
        brut = self._lire(FICHIERS["v2"]["usine"], {"langue": self.langue, "fab_depuis": int(fab_depuis),
                                                     "charge_depuis": _date(charge_depuis), **binds},
                          filtres=filtres, **remplacements_clusters(self.table_clusters, self.schema))
        return preparer_usine(brut)

    def retours_alertes(self, conditions: dict, type_de_vie: str, version: str = "v1") -> pd.DataFrame:
        cai, fab, age = COLONNES_TYPE_DE_VIE[type_de_vie]
        filtres, binds = filtres_sql(conditions)
        extra = remplacements_clusters(self.table_clusters, self.schema) if _version(version) == "v2" else {}
        brut = self._lire(FICHIERS[version]["retours"], {"langue": self.langue, **binds},
                          cai=cai, fab=fab, age=age, filtres=filtres, **extra)
        return preparer_retours(brut, type_de_vie, garder_chargement=version == "v2")


class SourceMemoire:
    """Mêmes lectures que :class:`SourceOracle`, sur des DataFrames (tests, banc d'essai).

    ``retours`` : une ligne par retour, déjà jointe aux référentiels de défauts et de pays : CREATION_DT,
    RETURN_DT, CAI, MANUFACT_YEAR_MONTH, MANUFACT_AGE_MONTH, RETREAD_CAI, RETREAD_YEAR_MONTH,
    RETREAD_AGE_MONTH, RETREAD_RANK, GEOGRAPHIC_AREA_C, COUNTRY_C (v2), ARD_DAMAGE_GROUP_C,
    RD_DAMAGE_GROUP_C, MANIFESTATION_C, EXAM_TYPE_C, CLAIM_TYPE, ITEM_NB.
    ``cais`` : référentiel BI1_R_CAI (CAI, CATEGORY_TB, PRODUCT_LINE_TB, et pour la v2 SCULPTURE_C,
    CLUSTER_RESULT) ; un retour dont le CAI n'y est pas est écarté (INNER JOIN).
    ``parametres`` / ``tableau_alertes`` : v1 ; ``parametres_v2`` / ``tableau_alertes_v2`` (une ligne par
    algorithme déclenché, colonnes de alert_rule_v2) / ``perimetres_v2`` (alert_scope_v2) : v2.
    ``ventes`` (v2, FUNNEL et PROJECTION) : CAI, GEOGRAPHIC_AREA_C, YEAR_MONTH (AAAAMM), QTY ; sans ventes, ces
    deux algorithmes ne lèvent rien.
    """

    def __init__(self, retours: pd.DataFrame, cais: pd.DataFrame, parametres: pd.DataFrame,
                 tableau_alertes: pd.DataFrame | None = None, parametres_v2: pd.DataFrame | None = None,
                 tableau_alertes_v2: pd.DataFrame | None = None, perimetres_v2: pd.DataFrame | None = None,
                 ventes: pd.DataFrame | None = None, production: pd.DataFrame | None = None):
        self._retours = retours
        self._cais = cais
        self._parametres = {"v1": parametres, "v2": parametres_v2 if parametres_v2 is not None else pd.DataFrame()}
        self._tableau = {"v1": tableau_alertes if tableau_alertes is not None else pd.DataFrame(),
                         "v2": tableau_alertes_v2 if tableau_alertes_v2 is not None else pd.DataFrame()}
        self._perimetres = perimetres_v2 if perimetres_v2 is not None else pd.DataFrame()
        self._ventes = ventes
        self._production = production

    def _charges(self, jusqu_au=None) -> pd.DataFrame:
        if jusqu_au is None:
            return self._retours
        return self._retours[pd.to_datetime(self._retours["CREATION_DT"]).dt.normalize() <= _date(jusqu_au)]

    def derniere_date_retour(self, jusqu_au=None) -> pd.Timestamp:
        return pd.Timestamp(self._charges(jusqu_au)["RETURN_DT"].max())

    def derniere_date_chargement(self, jusqu_au=None) -> pd.Timestamp:
        return pd.Timestamp(self._charges(jusqu_au)["CREATION_DT"].max())

    def alertes_ecrites(self, jour, version: str = "v1") -> tuple[pd.DataFrame, pd.DataFrame]:
        t = self._tableau[_version(version)]
        if t.empty:
            return pd.DataFrame(), pd.DataFrame()
        t = t[pd.to_datetime(t["ALERT_DATE"]).dt.normalize() == _date(jour)].copy()
        if version == "v2":                     # en mémoire : la synthèse se déduit des lignes par algorithme
            from .v2 import synthese

            t = synthese(t)
        return pd.DataFrame(), t

    def perimetres(self) -> pd.DataFrame:
        return self._perimetres.copy()

    def retours_projection(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        d = self.requete_retours(conditions, type_de_vie, "v2")
        d = d.assign(AGE_AN=pd.to_numeric(d["AGE_MONTH"], errors="coerce") // 12)
        cles = ["CAI", "GEOGRAPHIC_AREA_C", "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "CATEGORY_TB",
                "PRODUCT_LINE_TB", "SCULPTURE_C", "CLUSTER_RESULT", "YEAR_NUM", "AGE_AN"]
        brut = d.groupby(cles, dropna=False)["N_RETURNS"].sum().reset_index()
        return preparer_projection(brut, type_de_vie)

    def production_alertes(self, ym_debut: int) -> pd.DataFrame | None:
        if self._production is None:
            return None
        p = self._production[pd.to_numeric(self._production["YEAR_MONTH"]) >= int(ym_debut)].copy()
        ym = pd.to_numeric(p["YEAR_MONTH"]).astype(int)
        p["FAB_Q"] = (ym // 100) * 10 + ((ym % 100) - 1) // 3 + 1
        p["PLANT_C"] = p["PLANT_C"].astype(str).str.strip()
        ref = self._cais.reindex(columns=["CAI", "PRODUCT_LINE_TB", "CATEGORY_TB"])
        p = p.drop(columns=[c for c in ("PRODUCT_LINE_TB", "CATEGORY_TB") if c in p.columns]).merge(
            ref, on="CAI", how="inner")
        return p.groupby(["CAI", "PLANT_C", "CATEGORY_TB", "PRODUCT_LINE_TB", "FAB_Q"], as_index=False,
                         dropna=False)["QTY"].sum()

    def retours_usine(self, conditions: dict, fab_depuis: int, charge_depuis) -> pd.DataFrame:
        if "MANUFACT_PLANT_C" not in self._retours.columns:
            return pd.DataFrame()
        d = self.requete_retours(dict(conditions, rang_rechapage="="), "N", "v2", avec_usine=True)
        fab = pd.to_numeric(d["FAB_YEAR_MONTH"], errors="coerce")
        d = d[fab.notna() & (fab >= int(fab_depuis)) & (fab % 100).between(1, 12) & d["PLANT_C"].notna()].copy()
        fab = fab[d.index].astype(int)
        d["FAB_Q"] = (fab // 100) * 10 + ((fab % 100) - 1) // 3 + 1
        d["AGE_Q"] = pd.to_numeric(d["AGE_MONTH"], errors="coerce") // 3
        d = d[d["AGE_Q"] >= 0]
        d["N_CHARGES"] = d["N_RETURNS"].where(
            pd.to_datetime(d["CREATION_DT"]).dt.normalize() >= _date(charge_depuis), 0.0)
        cles = ["CAI", "PLANT_C", "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "CATEGORY_TB", "PRODUCT_LINE_TB",
                "SCULPTURE_C", "CLUSTER_RESULT", "FAB_Q", "AGE_Q"]
        brut = d.groupby(cles, dropna=False)[["N_RETURNS", "N_CHARGES"]].sum().reset_index()
        return preparer_usine(brut)

    def ventes_alertes(self, ym_debut: int) -> pd.DataFrame | None:
        if self._ventes is None:
            return None
        v = self._ventes[pd.to_numeric(self._ventes["YEAR_MONTH"]) >= int(ym_debut)].copy()
        ref = self._cais.reindex(columns=["CAI", "PRODUCT_LINE_TB", "CATEGORY_TB"])
        v = v.drop(columns=[c for c in ("PRODUCT_LINE_TB", "CATEGORY_TB") if c in v.columns]).merge(
            ref, on="CAI", how="inner")
        return v

    def parametres(self, version: str = "v1") -> pd.DataFrame:
        return self._parametres[_version(version)].copy()

    def tableau_alertes(self, version: str = "v1") -> pd.DataFrame:
        return self._tableau[_version(version)].copy()

    def retours_alertes(self, conditions: dict, type_de_vie: str, version: str = "v1") -> pd.DataFrame:
        return preparer_retours(self.requete_retours(conditions, type_de_vie, version), type_de_vie,
                                garder_chargement=version == "v2")

    def requete_retours(self, conditions: dict, type_de_vie: str, version: str = "v1",
                        avec_usine: bool = False) -> pd.DataFrame:
        """Ce que renverrait retours_alertes*.sql (avant :func:`preparer_retours`) ; ``avec_usine`` : colonne
        PLANT_C en plus (usine de fabrication, MANUFACT_PLANT_C)."""
        _verifier(conditions)
        v2 = _version(version) == "v2"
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
                           "grds": "RD_DAMAGE_GROUP_C", "zones": "GEOGRAPHIC_AREA_C", "pays": "COUNTRY_C"}
        for cle, colonne in colonnes_listes.items():
            if conditions.get(cle) is not None:
                garde &= r[colonne].notna() & r[colonne].astype(str).isin(set(_liste(conditions[cle])))
        ref = ["CAI", "CATEGORY_TB", "PRODUCT_LINE_TB"] + (["SCULPTURE_C", "CLUSTER_RESULT"] if v2 else [])
        cais = self._cais.reindex(columns=ref).rename(columns={"CAI": "_CAI"})
        d = r[garde].merge(cais, left_on=col_cai, right_on="_CAI", how="inner")
        d["CAI"] = d["_CAI"]
        if conditions.get("cais") is not None:
            d = d[d["CAI"].astype(str).isin(set(_liste(conditions["cais"])))]
        d = d.assign(YEAR_NUM=pd.to_numeric(d[fab], errors="coerce") // 100, AGE_MONTH=d[age])
        if v2:
            d["FAB_YEAR_MONTH"] = pd.to_numeric(d[fab], errors="coerce")
            d["RETURN_MONTH"] = pd.to_datetime(d["RETURN_DT"]).dt.to_period("M").dt.to_timestamp()
        cles = ["CREATION_DT"] + (["RETURN_MONTH"] if v2 else []) + ["CAI", "YEAR_NUM"] + (
            ["FAB_YEAR_MONTH"] if v2 else []) + ["GEOGRAPHIC_AREA_C"] + (
            ["COUNTRY_C"] if v2 else []) + [
            "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "CATEGORY_TB", "PRODUCT_LINE_TB"] + (
            ["SCULPTURE_C", "CLUSTER_RESULT"] if v2 else []) + ["AGE_MONTH"]
        if avec_usine:
            d["PLANT_C"] = d["MANUFACT_PLANT_C"].astype("string").str.strip()
            cles.append("PLANT_C")
        return d.groupby(cles, dropna=False)["ITEM_NB"].sum(min_count=1).rename("N_RETURNS").reset_index()


class SourceAuJour:
    """Une source vue « telle qu'elle était » à une date passée, pour rejouer un run d'alerte.

    - retours : seulement ceux déjà chargés ce jour-là (TRUNC(CREATION_DT) <= jour) ;
    - dates de dernier retour / de dernier chargement : calculées sur ces retours ;
    - alertes déjà levées : seulement celles écrites AVANT ce jour (les alertes du jour même sont justement
      celles qu'on veut retrouver), plus ``alertes_anterieures`` (rejeu de plusieurs semaines à la suite :
      les alertes des semaines rejouées avant, qui ne sont pas en base).

    Limite : la base a pu changer depuis (retours corrigés, référentiels, table de paramètres) ; le rejeu
    utilise les données telles qu'elles sont aujourd'hui, filtrées à la date.
    """

    def __init__(self, source, jour, alertes_anterieures: dict | None = None):
        self.source = source
        self.jour = _date(jour)
        self.schema = getattr(source, "schema", None)
        self.alertes_anterieures = alertes_anterieures or {}

    def derniere_date_retour(self) -> pd.Timestamp:
        return self.source.derniere_date_retour(jusqu_au=self.jour)

    def derniere_date_chargement(self) -> pd.Timestamp:
        return self.source.derniere_date_chargement(jusqu_au=self.jour)

    def parametres(self, version: str = "v1") -> pd.DataFrame:
        return self.source.parametres(version)

    def perimetres(self) -> pd.DataFrame:
        return self.source.perimetres() if hasattr(self.source, "perimetres") else pd.DataFrame()

    def retours_projection(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        borne = conditions.get("chargement_jusqu_au")
        borne = self.jour if borne is None else min(_date(borne), self.jour)
        return self.source.retours_projection(dict(conditions, chargement_jusqu_au=borne), type_de_vie)

    def retours_usine(self, conditions: dict, fab_depuis: int, charge_depuis) -> pd.DataFrame:
        if not hasattr(self.source, "retours_usine"):
            return pd.DataFrame()
        borne = conditions.get("chargement_jusqu_au")
        borne = self.jour if borne is None else min(_date(borne), self.jour)
        return self.source.retours_usine(dict(conditions, chargement_jusqu_au=borne), fab_depuis, charge_depuis)

    def production_alertes(self, ym_debut: int) -> pd.DataFrame | None:
        """Production jusqu'au trimestre du jour rejoué."""
        if not hasattr(self.source, "production_alertes"):
            return None
        p = self.source.production_alertes(ym_debut)
        if p is None or p.empty:
            return p
        p = p.copy()
        p.columns = [str(c).upper() for c in p.columns]
        return p[pd.to_numeric(p["FAB_Q"]) <= self.jour.year * 10 + (self.jour.month - 1) // 3 + 1]

    def ventes_alertes(self, ym_debut: int) -> pd.DataFrame | None:
        """Ventes jusqu'au mois du jour rejoué."""
        if not hasattr(self.source, "ventes_alertes"):
            return None
        v = self.source.ventes_alertes(ym_debut)
        if v is None or v.empty:
            return v
        v = v.copy()
        v.columns = [str(c).upper() for c in v.columns]
        return v[pd.to_numeric(v["YEAR_MONTH"]) <= self.jour.year * 100 + self.jour.month]

    def tableau_alertes(self, version: str = "v1") -> pd.DataFrame:
        t = self.source.tableau_alertes(version)
        if not t.empty:
            t = t[pd.to_datetime(t["ALERT_DATE"]).dt.normalize() < self.jour].copy()
        avant = self.alertes_anterieures.get(version)
        if avant is not None and not avant.empty:
            avant = avant.assign(ALERT_DATE=pd.to_datetime(avant["ALERT_DATE"], dayfirst=True))
            avant = avant[avant["ALERT_DATE"].dt.normalize() < self.jour]
            t = pd.concat([t, avant], ignore_index=True) if not t.empty else avant.reset_index(drop=True)
        return t

    def retours_alertes(self, conditions: dict, type_de_vie: str, version: str = "v1") -> pd.DataFrame:
        borne = conditions.get("chargement_jusqu_au")
        borne = self.jour if borne is None else min(_date(borne), self.jour)
        return self.source.retours_alertes(dict(conditions, chargement_jusqu_au=borne), type_de_vie, version)

    def alertes_ecrites(self, jour=None, version: str = "v1"):
        return self.source.alertes_ecrites(jour or self.jour, version)
