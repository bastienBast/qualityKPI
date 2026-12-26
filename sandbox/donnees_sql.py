"""Données du banc d'essai : 3 requêtes SQL paramétrables, dans sandbox/sql/.

    sql/retours.sql     -> table returns
    sql/ventes.sql      -> table sales
    sql/production.sql  -> table production
    sql/prod_cgl.sql    -> table cgl_production   (analyse CGL / matières)
    sql/cgl_composants.sql -> table cgl_components

Les filtres business sont dans le SQL : c'est lui qui fait foi. Python se contente :
  1. de passer les paramètres (PARAMS ci-dessous) ;
  2. de transformer les valeurs « non renseigné » ('#', '*', '?') en vide.
Les colonnes gardent leur nom Oracle. ROLES dit à qualikpi quelle colonne joue quel rôle
(date de retour, CAI, quantité…) : QualityKPI(**tables, mapping=ROLES). Paramètres et résultats
des KPI utilisent ensuite les noms Oracle (by="CAI", by="SCULPTURE_C"…).

Cache : le résultat de chaque requête est gardé dans sandbox/cache/. Il est relu tant que ni le
texte SQL ni les paramètres ne changent ; si tu modifies un .sql ou PARAMS, la requête est relancée.

Test rapide, depuis le dossier sandbox :  python donnees_sql.py
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re

import pandas as pd

from oracle import read_sql

ICI = pathlib.Path(__file__).parent
DOSSIER_SQL = ICI / "sql"
CACHE = ICI / "cache"
RAFRAICHIR = False   # True : relance les requêtes même si le cache est à jour

# ----------------------------------------------------------------------------- périmètre
#: Paramètres passés aux requêtes (seuls ceux présents dans un .sql lui sont envoyés).
PARAMS = {
    "date_debut": "2015-01-01",   # retours : date de retour minimale
    "date_fin": "2099-12-31",     # retours : date de retour maximale
    "cais": None,                 # None = tous les CAI ; sinon "753125" ou "753125,552938"
    "pcps": None,                 # None = tous les PCP ; sinon "PCP1" ou "PCP1,PCP2" (se cumule avec cais)
    "ym_debut": 199001,           # ventes / production : mois minimal (AAAAMM)
}

#: CAI étudié par le dive-in et le bilan. None = le CAI qui a le plus de retours.
CAI_CIBLE = None

#: Rôle des colonnes Oracle pour qualikpi : {table: {rôle qualikpi: colonne Oracle (ou liste à additionner)}}.
#: Seule déclaration des correspondances : partout ailleurs, on utilise les noms Oracle.
ROLES = {
    "returns": {
        "return_date": "RETURN_DT",
        "prod_date": "MANUFACT_YEAR_MONTH",      # AAAAMM, converti par qualikpi (999912 -> date inconnue)
        "quantity": "ITEM_NB",
        "reference": "CAI",
        "market": "COUNTRY_C",
        "site": "MANUFACT_PLANT_C",            # usine de fabrication, rapprochée de PLANT_C de BI1_F_PROD_CGL
        "root_cause": "CTH_MAIN_TECH_LEVEL_C",
        "cgl": "CGL_C",
        "macro_cgl": "MACRO_CGL_C",
    },
    "sales": {
        "period": "YEAR_MONTH",                  # AAAAMM
        "reference": "CAI",
        "market": "COUNTRY_C",
        "quantity": ["SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT"],
    },
    "production": {
        "prod_date": "YEAR_MONTH",               # AAAAMM
        "reference": "CAI",
        "site": "PLANT_C",
        "quantity": ["RUNNING_PROD_QT", "INDUS_TESTING_PROD_QT"],
    },
    "cgl_production": {                          # BI1_F_PROD_CGL
        "prod_date": "YEAR_MONTH",               # AAAAMM
        "reference": "CAI",
        "site": "PLANT_C",
        "cgl": "CGL_C",
        "quantity": "PROD_QT",
    },
    "cgl_components": {                          # BI1_R_CGL_COMPONENT
        "cgl": "CGL_C",
        "component": "COMPONENT_TYPE",
        "material": "MATERIAL_C",
        "post": "POST_C",
    },
}

#: Valeurs qui veulent dire « non renseigné » dans les tables BI1
VALEURS_VIDES = ["#", "*", "?", ""]

#: Requête -> nom de table qualikpi. Une requête absente du dossier sql/ est simplement ignorée.
REQUETES = {"returns": "retours.sql", "sales": "ventes.sql", "production": "production.sql",
            "cgl_production": "prod_cgl.sql", "cgl_components": "cgl_composants.sql"}
#: Tables dont l'échec de chargement n'arrête pas le banc (analyse CGL / matières seulement)
OPTIONNELLES = {"cgl_production", "cgl_components"}


# ----------------------------------------------------------------------------- exécution
def _sans_commentaires(sql: str) -> str:
    """Retire les commentaires -- … (pour ne pas confondre un :mot de commentaire avec un paramètre)."""
    return "\n".join(re.sub(r"--.*$", "", ligne) for ligne in sql.splitlines()).strip()


def _parametres_utilises(sql: str) -> dict:
    """Ne garde que les paramètres qui apparaissent dans la requête (Oracle refuse les autres)."""
    noms = set(re.findall(r"(?<![:\w]):([a-zA-Z_]\w*)", sql))
    inconnus = noms - PARAMS.keys()
    if inconnus:
        raise KeyError(f"Paramètre(s) {sorted(inconnus)} utilisé(s) dans le SQL mais absent(s) de PARAMS.")
    return {k: PARAMS[k] for k in noms}


def _nettoyer(df: pd.DataFrame) -> pd.DataFrame:
    """Noms Oracle inchangés (en majuscules) ; seules les valeurs « non renseigné » deviennent vides."""
    df.columns = [c.upper() for c in df.columns]
    texte = df.select_dtypes(include=["object", "string"]).columns
    if len(texte):
        df[texte] = df[texte].apply(lambda c: c.str.strip()).replace(VALEURS_VIDES, pd.NA)
    return df


def quantite(table: str, df: pd.DataFrame) -> pd.Series:
    """Quantité d'une table selon ROLES (somme des colonnes quand il y en a plusieurs)."""
    role = ROLES.get(table, {}).get("quantity", "quantity")
    cols = [c for c in ([role] if isinstance(role, str) else role) if c in df.columns]
    if not cols:
        return pd.Series(1.0, index=df.index)
    return df[cols].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1)


def executer(nom_fichier: str) -> pd.DataFrame:
    """Exécute sql/<nom_fichier> avec PARAMS, en passant par le cache."""
    sql = _sans_commentaires((DOSSIER_SQL / nom_fichier).read_text(encoding="utf-8"))
    params = _parametres_utilises(sql)
    cle = hashlib.md5((sql + json.dumps(params, sort_keys=True, default=str)).encode()).hexdigest()[:12]
    CACHE.mkdir(exist_ok=True)
    fichier = CACHE / f"{pathlib.Path(nom_fichier).stem}_{cle}.pkl"

    if fichier.exists() and not RAFRAICHIR:
        df = pd.read_pickle(fichier)
        print(f"[{nom_fichier}] relu depuis le cache : {len(df):,} lignes".replace(",", " "))
        return df

    print(f"[{nom_fichier}] exécution Oracle avec {params}…")
    df = _nettoyer(read_sql(sql, params))
    if df.empty:
        print(f"⚠️ [{nom_fichier}] aucune ligne avec ces paramètres (rien n'est mis en cache).")
        return df
    df.to_pickle(fichier)
    print(f"[{nom_fichier}] {len(df):,} lignes, mises en cache".replace(",", " "))
    return df


# ----------------------------------------------------------------------------- contrôles
def couverture(tables: dict, cai: str | None = None) -> pd.DataFrame:
    """Combien de retours ont des ventes / une production en face (même CAI) ?

    Un retour dont le CAI n'a ni ventes ni production ne peut pas entrer dans un taux.
    """
    r = tables["returns"]
    qr = quantite("returns", r)
    lignes = []
    for nom in ("sales", "production"):
        if nom not in tables:
            lignes.append({"table": nom, "CAI de retours couverts": "aucune donnée"})
            continue
        couverts = r["CAI"].isin(set(tables[nom]["CAI"]))
        ligne = {
            "table": nom,
            "CAI de retours couverts": f"{r.loc[couverts, 'CAI'].nunique()} / {r['CAI'].nunique()}",
            "retours couverts": f"{qr[couverts].sum():,.0f} / {qr.sum():,.0f}".replace(",", " "),
        }
        if cai is not None:
            t = tables[nom]
            ligne[f"volume du CAI {cai}"] = f"{quantite(nom, t)[t['CAI'] == cai].sum():,.0f}".replace(",", " ")
        lignes.append(ligne)
    return pd.DataFrame(lignes)


# ----------------------------------------------------------------------------- point d'entrée
def charger() -> tuple[dict, dict, dict]:
    """Renvoie (tables aux noms Oracle, ROLES à passer en mapping à QualityKPI, réglages du banc)."""
    tables = {}
    for table, fichier in REQUETES.items():
        if not (DOSSIER_SQL / fichier).exists():
            print(f"[{fichier}] absent du dossier sql/ : table {table} non chargée")
            continue
        try:
            df = executer(fichier)
        except Exception as exc:  # noqa: BLE001 - tables CGL facultatives : le banc marche sans elles
            if table not in OPTIONNELLES:
                raise
            print(f"⚠️ [{fichier}] non chargé ({type(exc).__name__} : {exc}) : analyse CGL indisponible")
            continue
        if not df.empty:
            tables[table] = df
    if "returns" not in tables:
        raise ValueError("La requête des retours ne renvoie rien : vérifie PARAMS et sql/retours.sql.")

    import donnees_azure

    if donnees_azure.configuree():
        try:
            clusters, infos = donnees_azure.charger_clusters()
            tables = donnees_azure.ajouter_clusters(tables, clusters)
            print(f"Clusters ajoutés : {infos['n_cai']} CAI, {infos['n_clusters']} clusters (lu le {infos['lu_le']})")
            for a in infos.get("avertissements", []):
                print("⚠️", a)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ Clusters non chargés : {type(exc).__name__} : {exc}")

    retours = tables["returns"]
    cible = str(CAI_CIBLE).strip() if CAI_CIBLE else retours["CAI"].value_counts().index[0]
    if cible not in set(retours["CAI"]):
        raise ValueError(f"CAI_CIBLE {cible} : aucun retour dans les données chargées.")

    print("\nCouverture des retours par les volumes :")
    print(couverture(tables, cible).to_string(index=False))

    # Comparaison par PCP si toutes les tables l'ont (jointure BI1_R_CAI), sinon par CAI
    volumes = [tables[n] for n in ("returns", "sales", "production") if n in tables]
    by = "PCP" if all("PCP" in t.columns for t in volumes) and retours["PCP"].notna().any() else "CAI"
    reglages = {
        "BY": by,                             # colonne de comparaison des KPI « par groupe »
        "COMPARE_A": cible if by == "CAI" else retours.loc[retours["CAI"] == cible, "PCP"].iloc[0],
        "DIVEIN_BY": "CAI",                   # dive-in sur un CAI…
        "DIVEIN_TARGET": cible,               # … CAI_CIBLE, ou celui qui a le plus de retours
        "PERIMETRE": {"CAI": cible},          # périmètre du bilan analyse_package
        "WITHIN": "PCP" if by == "PCP" else None,
        "PAYS": "COUNTRY_C",                  # colonne pays des matrices d'anomalies
    }
    return tables, ROLES, reglages


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    tables, _, reglages = charger()
    from qualikpi.schema import to_date

    for nom, t in tables.items():
        print(f"\n===== {nom} : {len(t):,} lignes =====".replace(",", " "))
        print(t.head(5).to_string())
        for role in ("return_date", "prod_date", "period"):
            c = ROLES.get(nom, {}).get(role)
            if c in t.columns:
                d = to_date(t[c])
                if d.notna().any():
                    print(f"{c} : {d.min():%Y-%m-%d} → {d.max():%Y-%m-%d} | vides ou invalides : {d.isna().sum()}")
        print(f"{t['CAI'].nunique()} CAI | quantité totale : {quantite(nom, t).sum():,.0f}".replace(",", " "))
    print("\nRéglages du banc :", reglages)
