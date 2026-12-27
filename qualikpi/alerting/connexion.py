"""Connexion Oracle du run d'alerte : aucun identifiant dans le code ni dans le repo.

Ordre de recherche de la configuration :

1. variables d'environnement ``QUALIKPI_ORACLE_USER``, ``QUALIKPI_ORACLE_DSN`` (hôte:port/service) et
   ``QUALIKPI_ORACLE_PASSWORD`` ;
2. fichier désigné par ``QUALIKPI_ALERTING_CFG`` ;
3. ``~/.config/qualikpi_alerting.cfg`` ;
4. ``~/.config/bibeye.cfg`` (l'ancien fichier de bibeye fonctionne tel quel) ;
5. ``sandbox/oracle.py`` du repo (ou le fichier désigné par ``QUALIKPI_ORACLE_PY``) : celui du banc d'essai,
   déjà configuré sur ton poste (USER, DSN, SCHEMA ; mot de passe demandé au lancement s'il n'y est pas).
   Pratique pour la recette ; sur le serveur du run hebdo, utiliser un fichier .cfg.

Format du fichier (celui de bibeye) ::

    [DATABASE]
    host = …
    port = 1521
    sid = …            ; ou service = … pour un nom de service
    user = …
    password = …       ; facultatif : sinon QUALIKPI_ORACLE_PASSWORD, sinon demandé au clavier

    [ALERTING]         ; facultatif
    schema = BI1_DM
    langue = FRFR
    table_clusters = BI1_R_CAI_CLUSTER   ; v2 : table Oracle CAI -> CLUSTER_RESULT (nom à adapter)
    tables_v2 = azure://COMPTE/CONTENEUR/dossier/alerting_v2   ; v2 : tables v2 en CSV (ou un dossier local)
    clusters = azure://COMPTE/CONTENEUR/dossier/clusters.csv  ; v2 : clusters en CSV (fichier ou dossier)
    azure_tenant = …                     ; facultatif : tenant Azure

Le fichier contient un mot de passe : il reste dans ``~/.config`` (droits 600), jamais dans le repo.
"""
from __future__ import annotations

import configparser
import getpass
import importlib.util
import os
import pathlib

FICHIERS = ["~/.config/qualikpi_alerting.cfg", "~/.config/bibeye.cfg"]
ORACLE_PY = pathlib.Path(__file__).resolve().parents[2] / "sandbox" / "oracle.py"


def _depuis_oracle_py(chemin: pathlib.Path) -> dict:
    """USER, DSN, SCHEMA (et le mot de passe s'il y est) du fichier oracle.py du banc d'essai."""
    spec = importlib.util.spec_from_file_location("_oracle_banc", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    mot_de_passe = getattr(module, "PASSWORD", None) or getattr(module, "_password", None)
    return {"user": getattr(module, "USER", None), "dsn": getattr(module, "DSN", None),
            "password": mot_de_passe, "schema": getattr(module, "SCHEMA", None), "fichier": str(chemin)}


def fichier_configuration() -> pathlib.Path | None:
    candidats = ([os.environ["QUALIKPI_ALERTING_CFG"]] if os.environ.get("QUALIKPI_ALERTING_CFG") else []) + FICHIERS
    for c in candidats:
        p = pathlib.Path(c).expanduser()
        if p.exists():
            return p
    return None


def configuration() -> dict:
    """{user, dsn, password (ou None), schema, langue, fichier}."""
    conf = {"schema": "BI1_DM", "langue": "FRFR", "fichier": None, "user": None, "dsn": None, "password": None,
            "table_clusters": None, "tables_v2": None, "clusters": None}
    chemin = fichier_configuration()
    if chemin is not None:
        lecteur = configparser.ConfigParser()
        lecteur.read(chemin, encoding="utf-8")
        conf["fichier"] = str(chemin)
        if lecteur.has_section("DATABASE"):
            db = lecteur["DATABASE"]
            conf["user"] = db.get("user") or None
            conf["password"] = db.get("password") or None
            hote, port = db.get("host"), db.get("port", "1521")
            if db.get("service"):
                conf["dsn"] = f"{hote}:{port}/{db.get('service')}"
            elif db.get("sid"):
                conf["dsn"] = ("sid", hote, port, db.get("sid"))
        if lecteur.has_section("ALERTING"):
            conf["schema"] = lecteur["ALERTING"].get("schema", conf["schema"])
            conf["langue"] = lecteur["ALERTING"].get("langue", conf["langue"])
            conf["table_clusters"] = lecteur["ALERTING"].get("table_clusters") or None
            conf["tables_v2"] = lecteur["ALERTING"].get("tables_v2") or None
            conf["clusters"] = lecteur["ALERTING"].get("clusters") or None
            if lecteur["ALERTING"].get("azure_tenant"):
                os.environ.setdefault("QUALIKPI_AZURE_TENANT", lecteur["ALERTING"]["azure_tenant"])
        elif lecteur.has_section("TABLE") and lecteur["TABLE"].get("@db_scheme"):
            conf["schema"] = lecteur["TABLE"]["@db_scheme"]
        if lecteur.has_section("SPEC") and lecteur["SPEC"].get("@deflang"):
            conf["langue"] = lecteur["SPEC"]["@deflang"]
    explicite = os.environ.get("QUALIKPI_ORACLE_PY")            # --oracle-py : prioritaire sur le .cfg
    if explicite or not (conf["user"] and conf["dsn"]):
        chemin_py = pathlib.Path(explicite or ORACLE_PY).expanduser()
        if explicite and not chemin_py.exists():
            raise FileNotFoundError(f"Fichier de connexion introuvable : {chemin_py}")
        if chemin_py.exists():
            banc = _depuis_oracle_py(chemin_py)
            conf.update({cle: banc[cle] for cle in ("user", "dsn", "password", "fichier")})
            if banc["schema"]:
                conf["schema"] = banc["schema"]
    conf["user"] = os.environ.get("QUALIKPI_ORACLE_USER") or conf["user"]
    conf["dsn"] = os.environ.get("QUALIKPI_ORACLE_DSN") or conf["dsn"]
    conf["password"] = os.environ.get("QUALIKPI_ORACLE_PASSWORD") or conf["password"]
    conf["schema"] = os.environ.get("QUALIKPI_ORACLE_SCHEMA") or conf["schema"]
    conf["table_clusters"] = os.environ.get("QUALIKPI_TABLE_CLUSTERS") or conf["table_clusters"]
    conf["tables_v2"] = os.environ.get("QUALIKPI_TABLES_V2") or conf["tables_v2"]
    conf["clusters"] = os.environ.get("QUALIKPI_CLUSTERS") or conf["clusters"]
    return conf


def ouvrir_connexion(conf: dict | None = None):
    """Connexion oracledb (mode « thin » : pas de client Oracle à installer)."""
    import oracledb

    conf = conf or configuration()
    if not conf["user"] or not conf["dsn"]:
        raise RuntimeError("Connexion Oracle non configurée : voir qualikpi.alerting.connexion "
                           "(variables QUALIKPI_ORACLE_*, ~/.config/qualikpi_alerting.cfg ou sandbox/oracle.py).")
    print(f"# Connexion {conf['user']} @ {conf['dsn'] if isinstance(conf['dsn'], str) else conf['dsn'][1]}"
          f" — schéma {conf['schema']} (configuration : {conf['fichier'] or 'variables d environnement'})")
    mot_de_passe = conf["password"] or getpass.getpass(f"Mot de passe Oracle de {conf['user']} : ")
    dsn = conf["dsn"]
    if isinstance(dsn, tuple):                                   # (« sid », hôte, port, sid)
        dsn = oracledb.makedsn(dsn[1], int(dsn[2]), sid=dsn[3])
    return oracledb.connect(user=conf["user"], password=mot_de_passe, dsn=dsn)
