"""Tables v2 hors d'Oracle : fichiers CSV (dossier local ou Azure Data Lake Gen2) ou datasets Dataiku.

La v2 n'a pas de tables dans Oracle (une seule table d'alertes, BI1_F_ALERT_BOARD) : le run v2 lit les
**retours** dans Oracle, ses tables à lui vivent ici :

==================  ======================  ==========================================================
nom logique         fichier / dataset       contenu
==================  ======================  ==========================================================
``parametres_v2``   alert_param_v2          seuils (colonnes de alert_param_v2) — à remplir
``perimetres_v2``   alert_scope_v2          choix des algorithmes (alert_scope_v2) — facultatif
``regles``          alert_rule_v2           une ligne par algorithme déclenché (écrit, relu au run suivant)
``synthese``        alert_board_v2          synthèse (écrit)
``detail``          alert_delta_n_v2        détail Delta N (écrit)
``clusters``        (chemin à part)         CAI, CLUSTER_RESULT — facultatif
==================  ======================  ==========================================================

Emplacement (``--tables-v2`` ou ``[ALERTING] tables_v2`` dans le .cfg) :

- ``C:\\Users\\moi\\alerting_v2``                         : dossier local (alert_param_v2.csv, …) ;
- ``azure://COMPTE/CONTENEUR/dossier/alerting_v2``        : Azure Data Lake Gen2, connexion par ton compte
  (DefaultAzureCredential, comme les clusters ; paquets azure-identity et azure-storage-file-datalake).

Clusters (``--clusters`` ou ``[ALERTING] clusters``) : un fichier .csv ou un dossier de .csv, local ou
``azure://…`` ; colonnes CAI et CLUSTER_RESULT.

CSV : séparateur « ; », UTF-8 avec BOM, dates JJ/MM/AAAA : ils s'ouvrent et se modifient dans Excel (une
virgule décimale saisie dans Excel est acceptée). Les tables écrites gardent l'historique : les lignes du même
ALERT_DATE sont remplacées (relancer le même jour ne crée pas de doublon), les autres jours sont gardés.
"""
from __future__ import annotations

import io
import os
import pathlib

import numpy as np
import pandas as pd

from .ecriture import COLONNES_DELTA_N_V2, COLONNES_REGLES_V2, COLONNES_TABLEAU_V2
from .parametres import FILTRES
from .sources import SourceOracle, _date

NOMS = {"parametres_v2": "alert_param_v2", "perimetres_v2": "alert_scope_v2", "regles": "alert_rule_v2",
        "synthese": "alert_board_v2", "detail": "alert_delta_n_v2"}
SORTIES = {"detail": COLONNES_DELTA_N_V2, "regles": COLONNES_REGLES_V2, "synthese": COLONNES_TABLEAU_V2}
COLONNES_PARAMETRES = ["PARAM_ID", "RULE", *FILTRES, "METHOD", "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS", "ACTIVE",
                       "COMMENTS"]
COLONNES_PERIMETRES = ["SCOPE_ID", *FILTRES, "RULES", "COMMENTS"]
COLONNES_DATE = ("ALERT_DATE", "JOUR")


# =========================================================================== CSV
def lire_csv_octets(contenu: bytes) -> pd.DataFrame:
    """CSV (« ; » ou « , », détecté) -> DataFrame en texte ; fichier vide -> vide."""
    if not contenu or not contenu.strip():
        return pd.DataFrame()
    entete = contenu.decode("utf-8-sig", errors="replace").splitlines()[0]
    sep = "," if entete.count(",") > entete.count(";") else ";"
    df = pd.read_csv(io.BytesIO(contenu), sep=sep, encoding="utf-8-sig", dtype=str, keep_default_na=False,
                     na_values=[""])
    df.columns = [str(c).strip().upper() for c in df.columns]
    return df


def csv_octets(df: pd.DataFrame) -> bytes:
    """DataFrame -> CSV « ; » UTF-8 avec BOM, dates JJ/MM/AAAA (lisible dans Excel)."""
    d = df.copy()
    for c in d.columns:
        if c in COLONNES_DATE or pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = pd.to_datetime(d[c], dayfirst=True, errors="coerce").dt.strftime("%d/%m/%Y")
    return ("\ufeff" + d.to_csv(index=False, sep=";")).encode("utf-8")


class StockageDossier:
    """Tables = fichiers CSV d'un dossier local (créé au premier écrit)."""

    def __init__(self, dossier):
        self.dossier = pathlib.Path(dossier).expanduser()

    def __repr__(self):
        return f"dossier {self.dossier}"

    def _chemin(self, nom: str) -> pathlib.Path:
        return self.dossier / (nom if nom.lower().endswith(".csv") else f"{nom}.csv")

    def existe(self, nom: str) -> bool:
        return self._chemin(nom).exists()

    def lire(self, nom: str) -> pd.DataFrame:
        chemin = self._chemin(nom)
        return lire_csv_octets(chemin.read_bytes()) if chemin.exists() else pd.DataFrame()

    def ecrire(self, nom: str, df: pd.DataFrame) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        chemin = self._chemin(nom)
        provisoire = chemin.with_suffix(".csv.tmp")
        provisoire.write_bytes(csv_octets(df))
        os.replace(provisoire, chemin)                    # jamais de fichier à moitié écrit


class StockageAzure:
    """Tables = fichiers CSV d'un dossier Azure Data Lake Gen2 (connexion par ton compte Azure)."""

    def __init__(self, compte: str, conteneur: str, dossier: str = "", tenant_id: str | None = None,
                 systeme_fichiers=None):
        self.compte, self.conteneur, self.dossier = compte, conteneur, dossier.strip("/")
        self.tenant_id = tenant_id or os.environ.get("QUALIKPI_AZURE_TENANT")
        self._fs = systeme_fichiers

    def __repr__(self):
        return f"azure://{self.compte}/{self.conteneur}/{self.dossier}"

    @property
    def fs(self):
        if self._fs is None:
            try:
                from azure.identity import DefaultAzureCredential
                from azure.storage.filedatalake import DataLakeServiceClient
            except ImportError as exc:
                raise ImportError("Paquets Azure absents : pip install azure-identity "
                                  "azure-storage-file-datalake") from exc
            options = {"exclude_interactive_browser_credential": False}
            if self.tenant_id:
                options["interactive_browser_tenant_id"] = self.tenant_id
            service = DataLakeServiceClient(f"https://{self.compte}.dfs.core.windows.net",
                                            credential=DefaultAzureCredential(**options))
            self._fs = service.get_file_system_client(self.conteneur)
        return self._fs

    def _chemin(self, nom: str) -> str:
        fichier = nom if nom.lower().endswith(".csv") else f"{nom}.csv"
        return f"{self.dossier}/{fichier}" if self.dossier else fichier

    def existe(self, nom: str) -> bool:
        return self.fs.get_file_client(self._chemin(nom)).exists()

    def lire(self, nom: str) -> pd.DataFrame:
        client = self.fs.get_file_client(self._chemin(nom))
        if not client.exists():
            return pd.DataFrame()
        return lire_csv_octets(client.download_file().readall())

    def ecrire(self, nom: str, df: pd.DataFrame) -> None:
        self.fs.get_file_client(self._chemin(nom)).upload_data(csv_octets(df), overwrite=True)

    def lire_tout(self) -> pd.DataFrame:
        """Le fichier ``dossier`` s'il finit par .csv, sinon tous les .csv du dossier mis bout à bout."""
        if self.dossier.lower().endswith(".csv"):
            return lire_csv_octets(self.fs.get_file_client(self.dossier).download_file().readall())
        fichiers = sorted(p.name for p in self.fs.get_paths(path=self.dossier)
                          if not p.is_directory and p.name.lower().endswith(".csv"))
        if not fichiers:
            raise FileNotFoundError(f"Aucun .csv dans {self!r}.")
        return pd.concat([lire_csv_octets(self.fs.get_file_client(f).download_file().readall()) for f in fichiers],
                         ignore_index=True)


class StockageDataiku:
    """Tables = datasets du projet Dataiku (``noms`` : nom logique -> nom du dataset)."""

    def __repr__(self):
        return "datasets Dataiku"

    def existe(self, nom: str) -> bool:
        import dataiku

        return bool(dataiku.Dataset(nom, ignore_flow=True).read_schema(raise_if_empty=False))

    def lire(self, nom: str) -> pd.DataFrame:
        """Dataset jamais construit (pas de schéma) : vide. Toute autre erreur remonte (on n'écrase jamais un
        historique qu'on n'a pas pu lire)."""
        import dataiku

        ds = dataiku.Dataset(nom, ignore_flow=True)
        if not ds.read_schema(raise_if_empty=False):
            return pd.DataFrame()
        df = ds.get_dataframe()
        df.columns = [str(c).upper() for c in df.columns]
        return df

    def ecrire(self, nom: str, df: pd.DataFrame) -> None:
        import dataiku

        dataiku.Dataset(nom, ignore_flow=True).write_with_schema(df)


def ouvrir_stockage(emplacement):
    """'azure://compte/conteneur/dossier', un dossier local, ou un objet stockage déjà prêt."""
    if emplacement is None or hasattr(emplacement, "lire"):
        return emplacement
    texte = str(emplacement).strip()
    if texte.lower().startswith("azure://"):
        morceaux = texte[len("azure://"):].strip("/").split("/", 2)
        if len(morceaux) < 2:
            raise ValueError(f"{texte} : attendu azure://COMPTE/CONTENEUR/dossier.")
        return StockageAzure(morceaux[0], morceaux[1], morceaux[2] if len(morceaux) > 2 else "")
    return StockageDossier(texte)


def lire_clusters(emplacement) -> pd.DataFrame:
    """CAI -> CLUSTER_RESULT depuis un .csv ou un dossier de .csv (local ou azure://). Un CAI en double : le
    premier cluster est gardé."""
    if emplacement is None:
        return pd.DataFrame(columns=["CAI", "CLUSTER_RESULT"])
    if hasattr(emplacement, "lire_tout"):
        brut = emplacement.lire_tout()
    else:
        s = ouvrir_stockage(emplacement)
        if isinstance(s, StockageAzure):
            brut = s.lire_tout()
        else:
            p = pathlib.Path(str(emplacement)).expanduser()
            fichiers = [p] if p.is_file() else sorted(p.glob("*.csv"))
            if not fichiers:
                raise FileNotFoundError(f"Aucun .csv : {p}")
            brut = pd.concat([lire_csv_octets(f.read_bytes()) for f in fichiers], ignore_index=True)
    brut = brut.copy()
    brut.columns = [str(c).strip().upper() for c in brut.columns]
    manquantes = {"CAI", "CLUSTER_RESULT"} - set(brut.columns)
    if manquantes:
        raise KeyError(f"Clusters : colonne(s) {sorted(manquantes)} absente(s) (lues : {list(brut.columns)}).")
    c = brut[["CAI", "CLUSTER_RESULT"]].copy()
    c["CAI"] = c["CAI"].astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    return c.dropna(subset=["CAI"]).drop_duplicates("CAI").reset_index(drop=True)


# =========================================================================== historique
def historiser(stockage, nom: str, nouvelles: pd.DataFrame, colonnes: list[str], cle_jour: str = "ALERT_DATE",
               garder_jours: int | None = None) -> int:
    """Écrit ``nouvelles`` dans la table ``nom`` en gardant l'historique (``garder_jours`` : seulement les N
    derniers jours).

    Les lignes déjà présentes pour les mêmes jours (``cle_jour``) sont remplacées ; les autres sont gardées.
    Colonnes : ``colonnes`` d'abord (schéma stable même sans alerte), puis les éventuelles colonnes en plus.
    Renvoie le nombre de lignes écrites pour ces jours.
    """
    n = nouvelles.copy() if nouvelles is not None else pd.DataFrame()
    n.columns = [str(c).upper() for c in n.columns]
    n = n.reindex(columns=colonnes + [c for c in n.columns if c not in colonnes])
    n[cle_jour] = pd.to_datetime(n[cle_jour], dayfirst=True) if not n.empty else pd.Series(dtype="datetime64[ns]")
    try:
        ancien = stockage.lire(nom)
    except ImportError:                        # hors de Dataiku (essais) : pas d'historique
        ancien = pd.DataFrame()
    ancien = ancien.copy()
    ancien.columns = [str(c).upper() for c in ancien.columns]
    if not ancien.empty and cle_jour in ancien.columns:
        ancien[cle_jour] = pd.to_datetime(ancien[cle_jour], dayfirst=True)
        jours = set(n[cle_jour].dt.normalize()) if not n.empty else set()
        ancien = ancien[~ancien[cle_jour].dt.normalize().isin(jours)]
    tout = pd.concat([ancien.reindex(columns=n.columns), n], ignore_index=True) if not ancien.empty else n
    if garder_jours and not tout.empty:
        jours = sorted(set(pd.to_datetime(tout[cle_jour]).dt.normalize()), reverse=True)[:garder_jours]
        tout = tout[pd.to_datetime(tout[cle_jour]).dt.normalize().isin(jours)]
    stockage.ecrire(nom, tout.reset_index(drop=True))
    print(f"## {nom} : {len(n)} ligne(s) ajoutée(s) ({len(tout)} au total)")
    return len(n)


def ecrire_tables_v2(stockage, detail: pd.DataFrame, synthese: pd.DataFrame, regles: pd.DataFrame,
                     noms: dict | None = None) -> dict:
    """Écrit les trois tables v2 (``noms`` : {"detail", "regles", "synthese"} -> nom ; défaut ``NOMS``).
    Une sortie de nom vide n'est pas écrite. Renvoie {nom: lignes ajoutées}."""
    noms = {k: NOMS[k] for k in SORTIES} if noms is None else noms
    inconnues = set(noms) - set(SORTIES)
    if inconnues:
        raise KeyError(f"sorties : {sorted(inconnues)} inconnue(s) (connues : {sorted(SORTIES)}).")
    tables = {"detail": detail, "regles": regles, "synthese": synthese}
    print(f"# Écriture dans {stockage!r}")
    return {nom: historiser(stockage, nom, tables[cle], SORTIES[cle]) for cle, nom in noms.items() if nom}


def effacer_jour(stockage, jour, noms: dict | None = None) -> dict:
    """Retire des tables écrites les lignes d'un ALERT_DATE (l'équivalent de --annuler). Renvoie {nom: retirées}."""
    noms = {k: NOMS[k] for k in SORTIES} if noms is None else noms
    jour = _date(jour)
    retirees = {}
    for cle, nom in noms.items():
        if not nom:
            continue
        t = stockage.lire(nom)
        if t.empty or "ALERT_DATE" not in t.columns:
            retirees[nom] = 0
            continue
        du_jour = pd.to_datetime(t["ALERT_DATE"], dayfirst=True).dt.normalize() == pd.Timestamp(jour)
        stockage.ecrire(nom, t[~du_jour].reset_index(drop=True))
        retirees[nom] = int(du_jour.sum())
    return retirees


def initialiser_tables_v2(stockage, parametres_v1: pd.DataFrame, remplacer: bool = False,
                          noms: dict | None = None) -> list[str]:
    """Crée alert_param_v2 (repris du paramétrage v1 : Delta N en STAT, CSBO+ en FIXE) et alert_scope_v2 (vide,
    en-têtes seulement). Une table déjà présente n'est pas touchée sauf ``remplacer``. Renvoie les tables créées."""
    noms = {**NOMS, **(noms or {})}
    crees = []
    if remplacer or not stockage.existe(noms["parametres_v2"]):
        stockage.ecrire(noms["parametres_v2"], parametres_v2_depuis_v1(parametres_v1)[COLONNES_PARAMETRES])
        crees.append(noms["parametres_v2"])
    if remplacer or not stockage.existe(noms["perimetres_v2"]):
        stockage.ecrire(noms["perimetres_v2"], pd.DataFrame(columns=COLONNES_PERIMETRES))
        crees.append(noms["perimetres_v2"])
    return crees


def parametres_v2_depuis_v1(parametres_v1) -> pd.DataFrame:
    """BI1_R_ALERT_PARAM (v1) -> lignes de la table des seuils v2 (dataset ou CSV, pas dans Oracle) : Delta N
    en STAT (3 écarts-types, 3 retours ; seuil v1 gardé dans THRESHOLD), CSBO+ en FIXE (mêmes seuils).
    ``parametres_v1`` : un DataFrame, ou une source (``.parametres("v1")``)."""
    v1 = parametres_v1.copy() if isinstance(parametres_v1, pd.DataFrame) else parametres_v1.parametres("v1").copy()
    v1.columns = [str(c).upper() for c in v1.columns]
    lignes = []
    for regle, col, debut, methode, z, mini in (("DELTA_N", "THRESHOLD_DELTAN", 1, "STAT", 3.0, 3.0),
                                                 ("CSBO", "THRESHOLD_CSBO", 100001, "FIXE", np.nan, np.nan)):
        d = (v1[v1[col].notna()] if col in v1.columns else v1.iloc[0:0]).reset_index(drop=True)
        lignes.append(pd.DataFrame({
            "PARAM_ID": np.arange(debut, debut + len(d)), "RULE": regle,
            "PRODUCT_LINE_TB": d.get("PRODUCT_LINE_TB"), "CATEGORY_TB": None, "SCULPTURE_C": None,
            "CLUSTER_RESULT": None, "GEOGRAPHIC_AREA_C": d.get("GEOGRAPHIC_AREA_C"), "CAI": None,
            "ARD_DAMAGE_GROUP_C": d.get("ARD_DAMAGE_GROUP_C"), "RD_DAMAGE_GROUP_C": None,
            "LIFE_TYPE": d.get("LIFE_TYPE"), "PLANT_C": None, "METHOD": methode,
            "THRESHOLD": d[col], "Z_THRESHOLD": z, "MIN_RETURNS": mini, "ACTIVE": 1,
            "COMMENTS": "repris de BI1_R_ALERT_PARAM"}))
    return pd.concat(lignes, ignore_index=True)


# =========================================================================== source
class SourceTables(SourceOracle):
    """Retours lus dans Oracle ; tables v2 lues dans un stockage (CSV local, Azure, datasets Dataiku).

    ``tables`` : {nom logique: nom de la table dans le stockage} ; défaut : ``NOMS`` (toutes les tables v2 dans
    le stockage). Une entrée à None est lue dans Oracle comme d'habitude. ``clusters`` : emplacement (voir
    :func:`lire_clusters`), un DataFrame (CAI, CLUSTER_RESULT), ou None (clusters d'Oracle si ``table_clusters``,
    sinon vides).
    """

    def __init__(self, connexion, stockage, schema: str = "BI1_DM", langue: str = "FRFR", tables: dict | None = None,
                 clusters=None, afficher_sql: bool = False, table_clusters: str | None = None):
        super().__init__(connexion, schema=schema, langue=langue, afficher_sql=afficher_sql,
                         table_clusters=None if clusters is not None else table_clusters)
        inconnues = set(tables or {}) - set(NOMS)
        if inconnues:
            raise KeyError(f"tables : {sorted(inconnues)} inconnue(s) (connues : {sorted(NOMS)}).")
        self.stockage = ouvrir_stockage(stockage)
        self.tables = {**NOMS, **(tables or {})}
        self._source_clusters = clusters
        self._clusters = None

    def _table(self, cle: str) -> pd.DataFrame | None:
        nom = self.tables.get(cle)
        if not nom or self.stockage is None:
            return None
        df = self.stockage.lire(nom).copy()
        df.columns = [str(c).upper() for c in df.columns]
        return df

    def parametres(self, version: str = "v1") -> pd.DataFrame:
        d = self._table("parametres_v2") if version == "v2" else None
        if d is None and version == "v2":         # pas de table des seuils : seuils par défaut (comme une table vide)
            print("⚠️ Alerting v2 : pas de table des seuils (parametres_v2 ; elle n'est pas dans Oracle) : seuils par "
                  "défaut. La créer avec --initialiser-tables-v2 ou parametres_v2_depuis_v1.")
            return pd.DataFrame()
        return d if d is not None else super().parametres(version)

    def perimetres(self) -> pd.DataFrame:
        d = self._table("perimetres_v2")
        if d is not None:
            return d
        try:
            return super().perimetres()
        except Exception as e:  # noqa: BLE001
            if "942" not in str(e):
                raise
            print("⚠️ alert_scope_v2 absente : tous les algorithmes tournent.")
            return pd.DataFrame()

    def tableau_alertes(self, version: str = "v1") -> pd.DataFrame:
        if version != "v2":
            return super().tableau_alertes(version)
        d = self._table("regles")
        if d is None:                       # pas encore de run v2 écrit : aucune alerte déjà levée
            print("⚠️ Alerting v2 : pas de table des alertes déjà levées (regles) : aucune n'est écartée ce mois-ci.")
            return pd.DataFrame()
        return d

    def alertes_ecrites(self, jour, version: str = "v1") -> tuple[pd.DataFrame, pd.DataFrame]:
        if version == "v2" and (self.tables.get("detail") or self.tables.get("synthese")) and self.stockage:
            def du_jour(d):
                if d is None or d.empty or "ALERT_DATE" not in d.columns:
                    return pd.DataFrame()
                return d[pd.to_datetime(d["ALERT_DATE"], dayfirst=True).dt.normalize() == _date(jour)].copy()
            return du_jour(self._table("detail")), du_jour(self._table("synthese"))
        if version == "v2":
            return pd.DataFrame(), pd.DataFrame()
        return super().alertes_ecrites(jour, version)

    def carte_clusters(self) -> pd.Series:
        if self._clusters is None:
            c = self._source_clusters
            c = c.copy() if isinstance(c, pd.DataFrame) else lire_clusters(c)
            c.columns = [str(x).upper() for x in c.columns]
            c["CAI"] = c["CAI"].astype(str).str.strip()
            self._clusters = c.groupby("CAI")["CLUSTER_RESULT"].first()
            print(f"# Clusters : {len(self._clusters)} CAI")
        return self._clusters

    def _avec_clusters(self, r: pd.DataFrame) -> pd.DataFrame:
        if self._source_clusters is None or r is None or r.empty:
            return r
        r = r.drop(columns="CLUSTER_RESULT", errors="ignore")
        r["CLUSTER_RESULT"] = r["CAI"].astype(str).str.strip().map(self.carte_clusters())
        return r

    def retours_alertes(self, conditions: dict, type_de_vie: str, version: str = "v1") -> pd.DataFrame:
        r = super().retours_alertes(conditions, type_de_vie, version)
        return self._avec_clusters(r) if version == "v2" else r

    def retours_projection(self, conditions: dict, type_de_vie: str) -> pd.DataFrame:
        return self._avec_clusters(super().retours_projection(conditions, type_de_vie))


__all__ = ["NOMS", "SourceTables", "StockageAzure", "StockageDataiku", "StockageDossier", "ecrire_tables_v2",
           "effacer_jour", "historiser", "initialiser_tables_v2", "lire_clusters", "ouvrir_stockage",
           "parametres_v2_depuis_v1"]
