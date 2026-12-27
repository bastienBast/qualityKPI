"""Modèle de connexion Oracle pour le banc d'essai.

Copie ce fichier en sandbox/oracle.py et remplis USER, DSN et SCHEMA.
sandbox/oracle.py est ignoré par Git : tes identifiants ne partent jamais sur GitLab.
Le mot de passe n'est jamais écrit : il est demandé à l'exécution.
"""
import getpass
import sys

import oracledb
import pandas as pd

USER = "TON_USER"
DSN = "hote:1521/NOM_SERVICE"
SCHEMA = "TON_SCHEMA"

#: Tables décrites par `python oracle.py decrire`
TABLES = ["BI1_F_CLIENT_RETURN", "BI1_F_SALES", "BI1_F_PRODUCTION",
          "BI1_R_CAI", "BI1_R_SCULPTURE", "BI1_R_COUNTRY"]

pd.set_option("display.width", 200)
pd.set_option("display.max_rows", 500)

_password = None


def connect():
    """Ouvre une connexion ; le mot de passe est demandé une seule fois par session."""
    global _password
    if _password is None:
        _password = getpass.getpass("Mot de passe Oracle : ")
    return oracledb.connect(user=USER, password=_password, dsn=DSN)


def read_sql(sql: str, params: dict | None = None) -> pd.DataFrame:
    """Exécute une requête et renvoie un DataFrame."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql, params or {})
        cols = [d[0] for d in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=cols)


def columns(table: str, owner: str = SCHEMA) -> pd.DataFrame:
    """Liste les colonnes d'une table (nom, type, nullable)."""
    return read_sql(
        "SELECT column_name, data_type, nullable FROM all_tab_columns "
        "WHERE owner = :o AND table_name = :t ORDER BY column_id",
        {"o": owner.upper(), "t": table.upper()},
    )


def decrire(tables: list[str] = TABLES, owner: str = SCHEMA) -> None:
    """Pour chaque table : colonnes, nombre de lignes et 3 lignes d'exemple."""
    for t in tables:
        print(f"\n===== {owner}.{t} =====")
        cols = columns(t, owner)
        if cols.empty:
            print("Table introuvable ou non visible avec ce compte.")
            continue
        print(cols.to_string(index=False))
        n = read_sql(f'SELECT COUNT(*) AS n FROM "{owner.upper()}"."{t.upper()}"').iloc[0, 0]
        print(f"-> {int(n):,} lignes".replace(",", " "))
        print(read_sql(f'SELECT * FROM "{owner.upper()}"."{t.upper()}" FETCH FIRST 3 ROWS ONLY').to_string())


if __name__ == "__main__":
    if sys.argv[1:] == ["decrire"]:
        decrire()
    else:
        print(read_sql("SELECT sysdate, user FROM dual"))
