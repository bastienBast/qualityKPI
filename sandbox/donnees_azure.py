"""Table des clusters : CSV sur Azure Data Lake Storage Gen2 -> une ligne par CAI (CAI, CLUSTER_RESULT).

Configuration : sandbox/azure_config.py (modèle : azure_config_exemple.py).
Connexion : ton compte Azure (DefaultAzureCredential : `az login`, sinon fenêtre de connexion dans le navigateur).
Cache : sandbox/cache/clusters.pkl, relu pendant DUREE_CACHE_H heures.

Paquets : pip install azure-identity azure-storage-file-datalake

En ligne de commande (test) : python donnees_azure.py
"""
from __future__ import annotations

import io
import pathlib
import time

import pandas as pd

CLE = "CAI"
COLONNE = "CLUSTER_RESULT"
SANS_CLUSTER = "(sans cluster)"
CACHE = pathlib.Path(__file__).parent / "cache"
FICHIER_CACHE = CACHE / "clusters.pkl"
DUREE_CACHE_H = 24


def configuree() -> bool:
    """True si sandbox/azure_config.py existe."""
    try:
        import azure_config  # noqa: F401
        return True
    except ImportError:
        return False


def _client():
    try:
        from azure.identity import DefaultAzureCredential
        from azure.storage.filedatalake import DataLakeServiceClient
    except ImportError as exc:
        raise ImportError("Paquets Azure absents : pip install azure-identity azure-storage-file-datalake") from exc
    import azure_config as cfg

    options = {"exclude_interactive_browser_credential": False}
    if getattr(cfg, "TENANT_ID", None):
        options["interactive_browser_tenant_id"] = cfg.TENANT_ID
    cred = DefaultAzureCredential(**options)
    service = DataLakeServiceClient(f"https://{cfg.COMPTE}.dfs.core.windows.net", credential=cred)
    return service.get_file_system_client(cfg.CONTENEUR), cfg


def lire_csv_azure() -> tuple[pd.DataFrame, list[str]]:
    """Lit le fichier (ou tous les .csv du dossier) CHEMIN. Renvoie (table brute, fichiers lus)."""
    fs, cfg = _client()
    chemin = cfg.CHEMIN.strip("/")
    if chemin.lower().endswith(".csv"):
        fichiers = [chemin]
    else:
        fichiers = sorted(p.name for p in fs.get_paths(path=chemin)
                          if not p.is_directory and p.name.lower().endswith(".csv"))
        if not fichiers:
            raise FileNotFoundError(f"Aucun .csv dans {cfg.CONTENEUR}/{chemin}.")
    morceaux = []
    for f in fichiers:
        contenu = fs.get_file_client(f).download_file().readall()
        morceaux.append(pd.read_csv(io.BytesIO(contenu), sep=getattr(cfg, "SEPARATEUR", None), engine="python",
                                    encoding=getattr(cfg, "ENCODAGE", "utf-8"), dtype=str))
    return pd.concat(morceaux, ignore_index=True), fichiers


def nettoyer(brut: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Une ligne par CAI. Un CAI avec plusieurs clusters différents : le premier est gardé (avertissement)."""
    df = brut.copy()
    df.columns = [str(c).strip().upper() for c in df.columns]
    manquantes = [c for c in (CLE, COLONNE) if c not in df.columns]
    if manquantes:
        raise KeyError(f"Colonnes absentes du CSV des clusters : {', '.join(manquantes)} "
                       f"(colonnes lues : {', '.join(df.columns)}).")
    df = df[[CLE, COLONNE]].copy()
    for c in (CLE, COLONNE):
        df[c] = df[c].astype("string").str.strip().replace("", pd.NA)
    df[CLE] = df[CLE].str.replace(r"\.0$", "", regex=True)
    avert = []
    vides = int(df[CLE].isna().sum())
    if vides:
        avert.append(f"{vides} ligne(s) sans CAI ignorée(s).")
    df = df.dropna(subset=[CLE])
    df = df.drop_duplicates()
    conflits = df[df.duplicated(CLE, keep=False)]
    if len(conflits):
        exemples = ", ".join(conflits[CLE].drop_duplicates().head(5))
        avert.append(f"{conflits[CLE].nunique()} CAI ont plusieurs clusters ({exemples}…) : le premier est gardé.")
    df = df.drop_duplicates(CLE, keep="first").reset_index(drop=True)
    return df, avert


def charger_clusters(rafraichir: bool = False) -> tuple[pd.DataFrame, dict]:
    """Table des clusters (cache disque de DUREE_CACHE_H heures). Renvoie (table, infos)."""
    if FICHIER_CACHE.exists() and not rafraichir \
            and time.time() - FICHIER_CACHE.stat().st_mtime < DUREE_CACHE_H * 3600:
        df, infos = pd.read_pickle(FICHIER_CACHE)
        return df, {**infos, "depuis_cache": True}
    brut, fichiers = lire_csv_azure()
    df, avert = nettoyer(brut)
    infos = {"fichiers": fichiers, "lu_le": time.strftime("%Y-%m-%d %H:%M"), "n_cai": len(df),
             "n_clusters": int(df[COLONNE].nunique()), "avertissements": avert}
    CACHE.mkdir(exist_ok=True)
    pd.to_pickle((df, infos), FICHIER_CACHE)
    return df, {**infos, "depuis_cache": False}


def ajouter_clusters(tables: dict, clusters: pd.DataFrame) -> dict:
    """Ajoute CLUSTER_RESULT à chaque table qui a un CAI (CAI absent de la table des clusters : SANS_CLUSTER)."""
    carte = clusters.set_index(CLE)[COLONNE]
    out = {}
    for nom, t in tables.items():
        if CLE in t.columns:
            t = t.copy()
            cles = t[CLE].astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
            t[COLONNE] = cles.map(carte).fillna(SANS_CLUSTER).astype(str)
        out[nom] = t
    return out


def cais_des_clusters(clusters: pd.DataFrame, choix) -> list[str]:
    """CAI appartenant aux clusters choisis (liste ou texte '12, 15')."""
    if isinstance(choix, str):
        choix = [c.strip() for c in choix.split(",") if c.strip()]
    choix = [str(c).strip() for c in choix]
    return clusters.loc[clusters[COLONNE].isin(choix), CLE].tolist()


if __name__ == "__main__":
    df, infos = charger_clusters(rafraichir=True)
    print(infos)
    print(df.head(10).to_string())
    print(df[COLONNE].value_counts().head(20).to_string())
