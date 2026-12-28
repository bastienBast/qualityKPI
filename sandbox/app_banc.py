"""Mini-webapp de débogage qualikpi : un CAI, un KPI, ses données d'entrée et son résultat.

Lancement (depuis la racine du projet, venv activé) :
    streamlit run sandbox/app_banc.py

Les données viennent des requêtes de sandbox/sql/ (via donnees_sql.py) ou des données synthétiques
de la librairie. Rien n'est écrit en base.

Aussi disponible dans l'appli globale (banc + données de test) : streamlit run sandbox/app.py
"""
from __future__ import annotations

import hashlib
import re
import json
import pathlib
import sys
import traceback

import pandas as pd
import streamlit as st

ICI = pathlib.Path(__file__).parent
sys.path.insert(0, str(ICI))

import os  # noqa: E402

from qualikpi import QualityKPI  # noqa: E402
from qualikpi.datasets import make_synthetic  # noqa: E402
from qualikpi.registry import REGISTRY  # noqa: E402

#: lancé depuis sandbox/app.py : la config de page, le mot de passe et le titre de l'onglet sont gérés là-bas
APPLI_GLOBALE = os.environ.get("QUALIKPI_APPLI_GLOBALE") == "1"
if not APPLI_GLOBALE:
    st.set_page_config(page_title="Banc qualikpi", page_icon="🔧", layout="wide")

# ============================================================================ réglages
#: KPI qui ont besoin d'un dénominateur : ventes OU production (au moins une des deux)
DENOMINATEUR_OBLIGATOIRE = {"ppm", "iqle", "law_l", "tev", "constant_exposure", "tev_compare", "funnel",
                            "mix_rate", "production_changepoint", "cusum", "chain_ladder"}

#: KPI qui comparent un CAI aux autres : calculés par défaut sur tous les CAI chargés
KPI_COMPARAISON = {"iqle", "law_l", "tev_compare", "funnel", "mix_rate", "cusum", "silence_index",
                   "risk_priority", "anomaly_matrix", "criteria_screening", "influential_strata",
                   "criteria_correlation", "returns_flow", "concentration", "tev_bayes"}

#: Rôle de la date principale de chaque table
ROLE_DATE = {"returns": "return_date", "sales": "period", "production": "prod_date"}

#: Les colonnes gardent leur nom (Oracle ou données synthétiques) : aucun renommage à l'affichage
NOMS_AFFICHES: dict = {}

#: Rôles des colonnes de la source choisie (donnees_sql.ROLES pour Oracle, vide pour le synthétique) — fixé plus bas
ROLES: dict = {}

#: Niveaux auxquels on peut choisir l'élément analysé, en plus de la colonne du rôle « reference » (CAI)
NIVEAUX_EN_PLUS = ["PCP", "SCULPTURE_C", "SCULPTURE_L", "CLUSTER_RESULT", "CATEGORY_TB", "BUSINESS_LINE_TB",
                   "PRODUCT_LINE_TB", "family"]

#: Niveau choisi dans la barre latérale (colonne des données) — fixé plus bas, avant tout calcul
NIVEAU = "CAI"


def lib(niveau: str | None = None) -> str:
    """Nom du niveau tel quel (CAI, PCP, SCULPTURE_C…)."""
    return niveau or NIVEAU


def role(table: str, canon: str) -> str:
    """Nom de la colonne qui joue ce rôle dans la table (ex. returns / reference -> CAI)."""
    v = ROLES.get(table, {}).get(canon, canon)
    return v if isinstance(v, str) else canon


def quantite(table: str, df: pd.DataFrame) -> pd.Series:
    """Quantité selon les rôles (somme des colonnes quand il y en a plusieurs, 1 par ligne sinon)."""
    v = ROLES.get(table, {}).get("quantity", "quantity")
    cols = [c for c in ([v] if isinstance(v, str) else v) if c in df.columns]
    if not cols:
        return pd.Series(1.0, index=df.index)
    return df[cols].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1)


def date_de(table: str, df: pd.DataFrame, canon: str | None = None) -> pd.Series | None:
    """Date d'un rôle (AAAAMM converti comme dans qualikpi), ou None si la colonne manque."""
    from qualikpi.schema import to_date

    col = role(table, canon or ROLE_DATE[table])
    return to_date(df[col]) if col in df.columns else None


def colonnes_techniques() -> set:
    """Dates, quantités et identifiants : jamais proposés comme maille."""
    out = set(COLONNES_TECHNIQUES)
    for table in ROLES.values():
        for canon, user in table.items():
            if canon in ("return_date", "prod_date", "period", "quantity", "closed_date", "detection_date"):
                out |= {user} if isinstance(user, str) else set(user)
    return out
NOMS_TABLES = {"returns": "Retours", "sales": "Ventes", "production": "Production"}


# ============================================================================ chargement
class MotDePasseManquant(RuntimeError):
    pass


def _refuser_getpass(*_args, **_kwargs):
    raise MotDePasseManquant("Saisis le mot de passe Oracle dans la barre latérale (le cache n'est plus à jour).")


@st.cache_resource(show_spinner="Chargement des données…")
def charger_oracle(params_json: str, rafraichir: int, version_donnees: int = 0) -> tuple[dict, dict]:
    """Exécute les 3 requêtes SQL (ou relit leur cache disque). Renvoie (tables, SQL exécutés).

    ``version_donnees`` change à chaque écriture faite par l'onglet Données de test : les données sont rechargées.
    """
    import getpass

    import donnees_sql

    getpass.getpass = _refuser_getpass  # pas d'invite dans le terminal : le mot de passe passe par l'appli
    donnees_sql.PARAMS.update(json.loads(params_json))
    donnees_sql.RAFRAICHIR = bool(rafraichir)
    tables = {}
    sql_executes = {}
    for table, fichier in donnees_sql.REQUETES.items():
        chemin = donnees_sql.DOSSIER_SQL / fichier
        if not chemin.exists():
            continue
        sql = donnees_sql._sans_commentaires(chemin.read_text(encoding="utf-8"))
        sql_executes[table] = (chemin.read_text(encoding="utf-8"), donnees_sql._parametres_utilises(sql))
        df = donnees_sql.executer(fichier)
        if not df.empty:
            tables[table] = df
    donnees_sql.RAFRAICHIR = False
    return tables, sql_executes


@st.cache_resource
def charger_synthetique() -> dict:
    return make_synthetic()


@st.cache_data(show_spinner="Lecture de la table des clusters (Azure)…")
def charger_clusters_azure(rafraichir: int) -> tuple[pd.DataFrame, dict]:
    """Table des clusters CAI -> CLUSTER_RESULT (cache disque 24 h ; ``rafraichir`` change = relecture Azure)."""
    import donnees_azure

    return donnees_azure.charger_clusters(rafraichir=bool(rafraichir))


def filtrer_cai(tables: dict, cai: str) -> dict:
    """Garde les lignes de l'élément choisi (CAI, PCP…) dans chaque table qui a la colonne du niveau."""
    return {n: (t[t[NIVEAU] == cai] if NIVEAU in t.columns else t) for n, t in tables.items()}


# ============================================================================ paramètres du KPI
def defaut_reel(nom: str, p: str):
    """Valeur par défaut réellement utilisée : celle de la fonction Python (le catalogue peut différer)."""
    import inspect

    sig = inspect.signature(REGISTRY[nom].func).parameters
    if p in sig and sig[p].default is not inspect.Parameter.empty:
        return sig[p].default
    return REGISTRY[nom].params.get(p, {}).get("default")


def _types(info: dict) -> list:
    t = info.get("type", "string")
    return t if isinstance(t, list) else [t]


def aide_saisie(info: dict, defaut) -> str:
    """Ce qu'il faut taper dans le champ, selon le type attendu par le paramètre."""
    types = set(_types(info)) - {"null"}
    exemple = json.dumps(defaut, ensure_ascii=False) if defaut is not None else None
    if types <= {"number", "integer"}:
        quoi = "un nombre entier" if types == {"integer"} else "un nombre (point ou virgule décimale)"
        return f"Saisis {quoi}{', ex. ' + exemple if exemple else ''}. Vide = défaut."
    if "array" in types:
        return "Une valeur, ou plusieurs séparées par des virgules (a, b, c ou [1, 3, 5]). Vide = défaut."
    return f"Saisis un texte{', ex. ' + exemple if exemple else ''}. Vide = défaut."


def _lire_valeur(texte: str, info: dict):
    """Texte saisi -> valeur Python (nombre, liste, booléen, null ou texte)."""
    texte = texte.strip()
    if set(_types(info)) - {"null"} <= {"number", "integer"}:
        try:   # 1,5 ou 1.5
            v = float(texte.replace(",", "."))
            return int(v) if "integer" in _types(info) and v.is_integer() else v
        except ValueError:
            pass
    if "string" in _types(info) and not texte.startswith("[") and texte.lower() not in ("null", "true", "false"):
        # code (CAI, pays…) : 753125 reste le texte '753125', pas le nombre
        if "array" in _types(info) and "," in texte:
            return [v.strip() for v in texte.split(",") if v.strip()]
        return texte
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        if "array" in _types(info) and "," in texte:
            return [v.strip() for v in texte.split(",")]
        return texte


def saisie_par_periode(p: str, libelle: str, aide: str, params: dict, contexte: dict | None, k: str):
    """Tableau modifiable période → valeur (tev_bayes : production à venir, % d'amélioration), prérempli avec les
    années puis les périodes à venir. Renvoie {période: valeur} ou None si rien n'est saisi."""
    from qualikpi.kpis.tev_bayes import periodes_futures

    unit = params.get("unit", "Q")
    ref = (contexte or {}).get("ref")
    prochaines = periodes_futures(ref, unit, params.get("future_periods")) if ref is not None else []
    annees = list(dict.fromkeys(x[:4] for x in prochaines)) if unit != "A" else []
    lignes = pd.DataFrame({"période": annees + prochaines, "valeur": [None] * (len(annees) + len(prochaines))},
                          dtype=object)
    st.markdown(f"**{libelle}**", help=aide)
    st.caption("Saisis une année (répartie à parts égales sur ses périodes) ou une période (2027Q1, 2027-03) ; "
               "la période la plus fine l'emporte. Vide = " + ("moyenne de la dernière année."
                                                              if p == "future_production" else "0 %."))
    saisi = st.data_editor(lignes, num_rows="dynamic", hide_index=True, key=f"{k}_{unit}_{ref}",
                           column_config={"période": st.column_config.TextColumn("période"),
                                          "valeur": st.column_config.NumberColumn(
                                              "quantité" if p == "future_production" else "% de baisse")})
    vals = {str(r["période"]).strip(): float(r["valeur"]) for _, r in saisi.iterrows()
            if r["période"] is not None and str(r["période"]).strip() and pd.notna(r["valeur"])}
    return vals or None


def formulaire_parametres(nom: str, pre_remplis: dict, cle: str, mailles: list[str] | None = None,
                          contexte: dict | None = None) -> dict:
    """Un champ par paramètre du KPI. Champ vide = valeur par défaut de la librairie (non passée)."""
    params = {}
    for p, info in REGISTRY[nom].params.items():
        if p in PARAMS_AU_TRACE:
            continue   # réglé dans l'onglet Graphe, sans recalcul
        defaut = defaut_reel(nom, p)
        aide = info.get("description", "")
        if p in ("by", "b_by", "within", "rows", "cols", "parent", "levels") and mailles:
            aide += f"  — Colonnes disponibles : {', '.join(mailles)}."
        libelle = f"{p}  (défaut : {json.dumps(defaut, ensure_ascii=False)})"
        # la clé suit la valeur proposée : un champ resté vide d'un affichage précédent ne masque pas un
        # pré-remplissage nouveau (ex. by et target de tev_bayes)
        k = f"{cle}_{p}_{json.dumps(pre_remplis.get(p), ensure_ascii=False, default=str)}"
        if p in pre_remplis:
            libelle += "  ✏️ pré-rempli"
        if "object" in _types(info) and nom == "tev_bayes":
            v = saisie_par_periode(p, libelle, aide, params, contexte, k)
            if v:
                params[p] = v
        elif "enum" in info:
            options = ["(défaut)"] + [o for o in info["enum"]]
            init = options.index(pre_remplis[p]) if p in pre_remplis and pre_remplis[p] in options else 0
            v = st.selectbox(libelle, options, index=init, help=aide, key=k,
                             format_func=lambda o: "null" if o is None else str(o))
            if v != "(défaut)":
                params[p] = v
        elif _types(info) == ["boolean"]:
            options = ["(défaut)", True, False]
            init = options.index(pre_remplis[p]) if p in pre_remplis else 0
            v = st.selectbox(libelle, options, index=init, help=aide, key=k, format_func=str)
            if v != "(défaut)":
                params[p] = v
        else:
            init = pre_remplis.get(p)
            texte = st.text_input(libelle, value="" if init is None else (
                init if isinstance(init, str) else json.dumps(init, ensure_ascii=False)),
                help=aide + "  — " + aide_saisie(info, defaut), key=k)
            if texte.strip():
                params[p] = _lire_valeur(texte, info)
    return params


#: paramètres de mise en forme du graphe : réglés dans l'onglet Graphe (res.plot(...)), pas dans le formulaire
PARAMS_AU_TRACE = {"highlight"}


def valeur_du_cai(tables: dict, cai: str, maille: str | None):
    """Valeur de la maille qui correspond à l'élément choisi (lui-même si la maille est le niveau choisi)."""
    if not maille:
        return None
    if maille == NIVEAU:
        return cai
    r = tables.get("returns", pd.DataFrame())
    if maille not in r.columns or NIVEAU not in r.columns:
        return None
    v = r.loc[r[NIVEAU] == cai, maille].dropna()
    return None if v.empty else v.mode().iloc[0]


def choix_surbrillance(res, params: dict, cai: str, tables: dict, cle: str):
    """Case « mettre en jaune » + liste des éléments affichés sur le graphe. Renvoie la valeur choisie ou None."""
    maille = params.get("by")
    maille = maille[0] if isinstance(maille, (list, tuple)) else maille
    t = res.table
    if not maille or maille not in t.columns:
        return None
    affiches = t
    if {"in_scope", "returns", "ppm"} <= set(t.columns):
        affiches = t[t["in_scope"].fillna(False).astype(bool) & (t["returns"] > 0) & (t["ppm"] > 0)]
    valeurs = sorted(affiches[maille].dropna().astype(str).unique().tolist())
    if not valeurs:
        return None
    c1, c2 = st.columns([1, 2])
    actif = c1.checkbox("🟡 Mettre en surbrillance", value=False, key=f"hl_on_{cle}",
                        help="Par défaut toutes les bulles sont bleues. Coché : la bulle choisie passe en jaune.")
    if not actif:
        return None
    propose = valeur_du_cai(tables, cai, maille)
    index = valeurs.index(str(propose)) if propose is not None and str(propose) in valeurs else 0
    choix = c2.selectbox(f"Élément analysé ({NOMS_AFFICHES.get(maille, maille)})", valeurs, index=index,
                         key=f"hl_val_{cle}_{maille}",
                         help="Pré-sélection : l'élément choisi dans la barre latérale, ramené au niveau de la maille.")
    return choix


#: Colonnes techniques, jamais proposées comme maille
COLONNES_TECHNIQUES = {"return_date", "prod_date", "period", "closed_date", "detection_date", "quantity", "lot_id",
                       "return_id", "cost", "revenue", "no_fault_found"}

#: KPI dont la maille de comparaison (by) est obligatoire
MAILLE_OBLIGATOIRE = {"law_l", "mix_rate", "tev_compare"}


def colonnes_maille(nom: str, tables: dict) -> list[str]:
    """Colonnes présentes dans toutes les tables utilisées par le KPI (candidates pour by / within)."""
    spec = REGISTRY[nom]
    utilisees = [tables[t] for t in (*spec.requires, *spec.optional) if t in tables]
    if not utilisees:
        return []
    techniques = colonnes_techniques()
    communes = set.intersection(*(set(t.columns) for t in utilisees)) - techniques
    if nom == "mix_rate" and "returns" in tables:
        # mix_rate accepte aussi une colonne des retours seuls (ex. cause) : contribution par valeur
        communes |= set(tables["returns"].columns) - techniques
    return sorted(communes, key=lambda c: (c != NIVEAU, c != role("returns", "reference"), c))


def pre_remplissage(nom: str, cai: str, population: bool, tables: dict) -> dict:
    """Valeurs proposées d'office pour que le KPI porte sur le CAI choisi.

    Maille = le niveau choisi (CAI, PCP…) si toutes les tables utilisées par le KPI l'ont, sinon la première commune
    (cas des données synthétiques, où les ventes n'ont pas de CAI). Aucun nom de maille n'est supposé.
    """
    spec = REGISTRY[nom]
    r = tables.get("returns", pd.DataFrame())
    candidates = [c for c in colonnes_maille(nom, tables) if c in r.columns]
    col = candidates[0] if candidates else None
    valeur = None
    if col:
        valeurs = r.loc[r[NIVEAU] == cai, col].dropna() if NIVEAU in r.columns else pd.Series(dtype=object)
        valeur = cai if col == NIVEAU else (valeurs.mode().iloc[0] if not valeurs.empty else None)

    pre = {}
    if col and valeur is not None:
        if "target" in spec.params:
            pre.update(by=col, target=valeur)
        if "a" in spec.params:
            pre.update(by=col, a=valeur)
        sculpture = next((c for c in ("SCULPTURE_C", "sculpture") if c in r.columns), None)
        if "b_by" in spec.params and col == role("returns", "reference") and sculpture \
                and r.loc[r[col] == valeur, sculpture].notna().any():
            pre["b_by"] = sculpture   # usage courant : le CAI contre sa sculpture, sans lui
        if "rows" in spec.params:
            pre["rows"] = col
        if "by" in spec.params and "by" not in pre and nom not in ("silence_index", "concentration"):
            if population or nom == "iqle" or nom in MAILLE_OBLIGATOIRE:
                pre["by"] = col   # iqle : TOTAL + une ligne par maille, comme le tableau ATB
    return pre


# ============================================================================ affichage
def surligner_cai(df: pd.DataFrame, cai: str):
    """Met en évidence les lignes de l'élément choisi (si le tableau a la colonne du niveau)."""
    if NIVEAU not in df.columns or len(df) > 3000:
        return df
    return df.style.apply(
        lambda r: ["background-color: #fff3b0; color: #000" if r[NIVEAU] == cai else "" for _ in r], axis=1)


def resume_table(nom: str, df: pd.DataFrame) -> None:
    """Indicateurs d'une table d'entrée : lignes, quantité, période, vides."""
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Lignes", f"{len(df):,}".replace(",", " "))
    c2.metric("Quantité totale", f"{quantite(nom, df).sum():,.0f}".replace(",", " "))
    d = date_de(nom, df)
    if d is not None and d.notna().any():
        c3.metric("Période", f"{d.min():%Y-%m} → {d.max():%Y-%m}")
    else:
        c3.metric("Période", "—")
    vides = int(df.isna().sum().sum())
    c4.metric("Cellules vides", f"{vides:,}".replace(",", " "))


def courbe_mensuelle(nom: str, df: pd.DataFrame) -> None:
    """Quantité par mois : permet de voir d'un coup d'œil les trous de données."""
    q_ = quantite(nom, df)
    if nom == "returns":
        series = {}
        for canon, libelle in (("return_date", "par mois de retour"), ("prod_date", "par mois de fabrication")):
            d = date_de(nom, df, canon)
            if d is not None and d.notna().any():
                series[libelle] = q_.groupby(d.dt.to_period("M")).sum()
        if series:
            courbes = pd.DataFrame(series).fillna(0)
            courbes.index = courbes.index.to_timestamp()
            st.line_chart(courbes, height=220)
        return
    d = date_de(nom, df)
    if d is not None and d.notna().any():
        mensuel = q_.groupby(d.dt.to_period("M")).sum()
        mensuel.index = mensuel.index.to_timestamp()
        st.bar_chart(mensuel, height=220)


def tableau_colonnes_utilisees(df: pd.DataFrame, utilisees: list[str], hauteur: int, cle: str) -> None:
    """Tableau avec les colonnes lues par le KPI en tête et marquées 🔴 (en-tête renommé à l'affichage seulement)."""
    if not utilisees:
        st.dataframe(df, width="stretch", height=hauteur, key=cle)
        return
    ordre = [c for c in utilisees if c in df.columns] + [c for c in df.columns if c not in utilisees]
    config = {c: st.column_config.Column(label=f"🔴 {c}", help="Colonne lue par le KPI pour ce calcul")
              for c in utilisees if c in df.columns}
    st.dataframe(df[ordre], width="stretch", height=hauteur, column_config=config, key=cle)


def bandeau_colonnes_utilisees(nom_table: str, df: pd.DataFrame, utilisees: list[str] | None) -> None:
    """Liste des colonnes lues par le KPI (en rouge) et nombre de colonnes non utilisées."""
    if utilisees is None:
        return
    if not utilisees:
        st.caption(f"Le KPI ne lit **aucune colonne** de {nom_table} pour ce calcul.")
        return
    inutiles = len([c for c in df.columns if c not in utilisees])
    st.markdown(f"**Colonnes lues par le KPI** ({len(utilisees)}) : "
                + " · ".join(f":red[**{c}**]" for c in utilisees)
                + f"  \n_{inutiles} autre(s) colonne(s) chargée(s), non utilisée(s) pour ce calcul._")


def nom_kpi_courant() -> str:
    return st.session_state.get("kpi_courant", "law_l")


def calcul_trace(nom: str, q, params: dict):
    """Calcule le KPI une seule fois en notant les colonnes lues : (résultat ou exception, trace, colonnes)."""
    from qualikpi.traceur import colonnes_utilisees

    spec = REGISTRY[nom]
    manquantes = [t for t in spec.requires if t not in q.tables]
    if nom in DENOMINATEUR_OBLIGATOIRE and not any(t in q.tables for t in ("sales", "production")):
        manquantes.append("sales ou production")
    if manquantes:
        return None, None, None
    res, utilisees = colonnes_utilisees(q, nom, **params)
    trace = "".join(traceback.format_exception(res)) if isinstance(res, BaseException) else None
    return res, trace, utilisees


def bloc_entrees(tables: dict, tables_calcul: dict, cai: str, population: bool, sql_executes: dict,
                 utilisees: dict | None = None) -> None:
    st.header("1. Données d'entrée")
    st.caption(f"Ce que le KPI reçoit : {'tout le périmètre chargé (' + lib() + ' ' + cai + ' surligné)' if population else 'uniquement ' + lib() + ' ' + cai}.")
    if utilisees is not None:
        st.caption("🔴 = colonne lue par le KPI pour ce calcul, avec ces paramètres (relevé pendant le calcul : "
                   "change avec by, within, code… ; mise en tête de chaque tableau).  \n"
                   "Code : `from qualikpi.traceur import colonnes_utilisees` puis "
                   f"`res, colonnes = colonnes_utilisees(q, {nom_kpi_courant()!r}, ...)`")
    onglets = st.tabs([f"{NOMS_TABLES[n]} ({'✅' if n in tables else '⛔ absente'})" for n in NOMS_TABLES])
    for onglet, nom in zip(onglets, NOMS_TABLES):
        with onglet:
            if nom not in tables:
                st.warning(f"Table {nom} non chargée (requête absente ou vide).")
                continue
            complet = tables[nom]
            du_cai = complet[complet[NIVEAU] == cai] if NIVEAU in complet.columns else complet
            if NIVEAU not in complet.columns:
                st.info(f"Cette table n'a pas de colonne {NIVEAU} : elle n'est pas filtrée sur {lib()} {cai}.")
            st.subheader(f"{lib()} {cai}")
            cols_lues = (utilisees or {}).get(nom) if utilisees is not None else None
            bandeau_colonnes_utilisees(nom, complet, cols_lues)
            resume_table(nom, du_cai)
            if du_cai.empty:
                st.error(f"Aucune ligne pour {lib()} {cai} dans {nom} : ses taux seront vides.")
            else:
                courbe_mensuelle(nom, du_cai)
                tableau_colonnes_utilisees(du_cai, cols_lues or [], 280, f"entree_{nom}")
            if population and nom in tables_calcul:
                with st.expander(f"Toute la table telle que reçue par le KPI ({len(tables_calcul[nom]):,} lignes)"
                                 .replace(",", " ")):
                    resume_table(nom, complet)
                    if cols_lues:
                        tableau_colonnes_utilisees(complet.head(5000), cols_lues, 300, f"entree_complet_{nom}")
                    else:
                        st.dataframe(surligner_cai(complet.head(5000), cai), width="stretch", height=300)
            if nom in sql_executes:
                with st.expander("Requête SQL exécutée"):
                    texte, params = sql_executes[nom]
                    st.code(texte, language="sql")
                    st.write("Paramètres :", params)


def bloc_controle(nom: str, tables: dict, res) -> None:
    """Recalcul à la main de la valeur clé, quand c'est simple à faire."""
    if nom != "ppm" or res.params.get("by"):
        return
    retours = quantite("returns", tables["returns"]).sum()
    denom_nom = res.params.get("denominator") or ("production" if "production" in tables else "sales")
    if denom_nom not in tables:
        return
    denom = quantite(denom_nom, tables[denom_nom]).sum()
    attendu = retours / denom * 1e6 if denom else None
    st.subheader("Contrôle à la main")
    c1, c2, c3 = st.columns(3)
    c1.metric("Σ retours", f"{retours:,.0f}".replace(",", " "))
    c2.metric(f"Σ {denom_nom}", f"{denom:,.0f}".replace(",", " "))
    ok = attendu is not None and res.value is not None and abs(attendu - res.value) <= 1e-6 * max(1, attendu)
    c3.metric("Σ retours / Σ volume × 10⁶", "—" if attendu is None else f"{attendu:,.2f}".replace(",", " "),
              delta="identique ✅" if ok else "écart ❌", delta_color="normal" if ok else "inverse")



def grille_coloree(pivot: pd.DataFrame, couleurs: dict, maille: str, suffixes: dict | None = None,
                   cle: str = "grille") -> None:
    """Tableau métier interactif (tri / filtre par colonne) avec les couleurs fournies par qualikpi.

    AgGrid (streamlit-aggrid, déjà utilisé par la webapp ATB) : en-têtes groupés par bloc, ligne TOTAL
    épinglée en haut (elle ne bouge pas au tri). Sans streamlit-aggrid : st.dataframe coloré, triable aussi.
    suffixes : {bloc: texte ajouté après la valeur}, ex. {"IQLE": " ppM"}.
    """
    from qualikpi.presentation import TOTAL_LABEL

    suffixes = suffixes or {}
    colonnes = list(pivot.columns)
    champs = {c: f"c{i}" for i, c in enumerate(colonnes)}
    donnees = pivot.reset_index()
    donnees.columns = ["maille"] + [champs[c] for c in colonnes]
    donnees = donnees.astype(object).where(donnees.notna(), None)
    total = donnees[donnees["maille"] == TOTAL_LABEL]
    corps = donnees[donnees["maille"] != TOTAL_LABEL].reset_index(drop=True)

    try:
        from st_aggrid import AgGrid, JsCode
    except ImportError:
        AgGrid = None

    if AgGrid is None:
        st.caption("Astuce : `pip install streamlit-aggrid` pour la ligne TOTAL figée et les en-têtes groupés.")
        plat = pivot.copy()
        plat.columns = [f"{b} {a}" for b, a in colonnes]
        styles = pd.DataFrame("", index=plat.index, columns=plat.columns)
        for c, nom_plat in zip(colonnes, plat.columns):
            coul = couleurs["colonnes"][c]
            styles[nom_plat] = f"background-color: {coul['fond']}; color: {coul['texte']};"
        if TOTAL_LABEL in plat.index:
            styles.loc[TOTAL_LABEL] = (f"background-color: {couleurs['total']['fond']}; "
                                       f"color: {couleurs['total']['texte']}; font-weight: bold;")
        formats = {n: (lambda v, s=suffixes.get(c[0], ""): "" if pd.isna(v) else f"{v:,.0f}{s}".replace(",", " "))
                   for c, n in zip(colonnes, plat.columns)}
        plat.index.name = maille
        st.dataframe(plat.style.apply(lambda _: styles, axis=None).format(formats), width="stretch")
        return

    style_total = (f"backgroundColor:'{couleurs['total']['fond']}', color:'{couleurs['total']['texte']}', "
                   "fontWeight:'bold'")
    def format_js(suffixe: str):
        return JsCode("function(p){ if (p.value === null || p.value === undefined || isNaN(p.value)) return '';"
                      f" return Math.round(p.value).toLocaleString('fr-FR') + '{suffixe}'; }}")

    css, groupes = {}, []
    for bloc in dict.fromkeys(b for b, _ in colonnes):
        cb = couleurs["blocs"][bloc]
        # classes CSS nommées d'après le bloc ET sa couleur : un changement (ventes -> production)
        # crée de nouvelles classes au lieu de réutiliser l'ancienne couleur restée dans la grille
        classe_bloc = f"hb-{re.sub(r'[^a-z0-9]+', '-', bloc.lower())}-{cb['fond'][1:]}"
        css[f".{classe_bloc}"] = {"background-color": f"{cb['fond']} !important",
                                  "color": f"{cb['texte']} !important"}
        enfants = []
        for c in [c for c in colonnes if c[0] == bloc]:
            coul = couleurs["colonnes"][c]
            classe = f"hc-{champs[c]}-{coul['fond'][1:]}".lower()
            css[f".{classe}"] = {"background-color": f"{coul['fond']} !important",
                                 "color": f"{coul['texte']} !important"}
            enfants.append({
                "field": champs[c], "headerName": c[1], "headerClass": classe, "sortable": True,
                "filter": "agNumberColumnFilter", "type": "numericColumn",
                "valueFormatter": format_js(suffixes.get(bloc, "")),
                "cellStyle": JsCode("function(p){ if (p.node.rowPinned) return {" + style_total + "};"
                                    f" return {{backgroundColor:'{coul['fond']}', color:'{coul['texte']}'}}; }}"),
            })
        groupes.append({"headerName": bloc, "headerClass": classe_bloc, "children": enfants})
    css[".hm"] = {"background-color": f"{couleurs['total']['fond']} !important",
                  "color": f"{couleurs['total']['texte']} !important"}
    options = {
        "columnDefs": [{"field": "maille", "headerName": maille, "pinned": "left", "headerClass": "hm",
                        "sortable": True, "filter": True, "minWidth": 110,
                        "cellStyle": JsCode("function(p){ if (p.node.rowPinned) return {" + style_total + "};"
                                            " return null; }")}] + groupes,
        "pinnedTopRowData": total.to_dict("records"),
        # colonnes ajustées à la largeur de la page (plus de barre de défilement horizontale),
        # en-têtes sur deux lignes si besoin ; largeur minimale pour rester lisible
        "defaultColDef": {"resizable": True, "sortable": True, "minWidth": 80,
                          "wrapHeaderText": True, "autoHeaderHeight": True},
        "autoSizeStrategy": {"type": "fitGridWidth", "defaultMinWidth": 80},
        "onFirstDataRendered": JsCode("function(p){ p.api.sizeColumnsToFit(); }"),
        "onGridSizeChanged": JsCode("function(p){ p.api.sizeColumnsToFit(); }"),
        "suppressMovableColumns": True,
    }
    # AgGrid n'injecte custom_css qu'à la création de la grille : si les couleurs ou les colonnes changent
    # (prévision, autre paramètre), une nouvelle clé force une grille neuve, sinon les nouvelles classes
    # d'en-tête n'ont pas de règle CSS et restent blanches
    empreinte = hashlib.md5(json.dumps(css, sort_keys=True).encode()).hexdigest()[:10]
    AgGrid(corps, gridOptions=options, allow_unsafe_jscode=True, custom_css=css, theme="streamlit",
           height=min(120 + 32 * (len(corps) + len(total)), 600), key=f"{cle}_{empreinte}")


def bloc_recap_tev(retours: pd.DataFrame, res_compare=None) -> None:
    """Tableau qui accompagne la TEV : retours par mois / trimestre, par date de retour et par date de fab.

    Avec le résultat d'une comparaison de TEV : A et B côte à côte."""
    from qualikpi.presentation import tev_compare_recap, tev_recap

    c1, c2 = st.columns([1, 3])
    pas = c1.radio("Période", ["Mois", "Trimestre"], horizontal=True, key="pas_tev")
    freq = "M" if pas == "Mois" else "Q"
    c2.caption("Retours reçus par le KPI (le même périmètre que la TEV), comptés au mois ou trimestre de retour "
               "puis au mois ou trimestre de fabrication. Un retour sans date de fabrication ne compte que dans "
               "la première colonne.")
    if res_compare is not None:
        appel_affichage("from qualikpi.presentation import tev_compare_recap\n"
                        f"recap = tev_compare_recap(res, q.tables['returns'], freq={freq!r})  # A et B côte à côte")
        recap = tev_compare_recap(res_compare, retours, freq=freq)
        st.dataframe(recap, width="stretch", height=min(60 + 35 * len(recap), 600))
        for nom_bloc in recap.columns.get_level_values(0).unique():
            st.caption(f"**{nom_bloc}** : {recap[nom_bloc].iloc[:, 0].sum():,.0f} retours · dont "
                       f"{recap[nom_bloc].iloc[:, 1].sum():,.0f} avec une date de fabrication".replace(",", " "))
        return
    appel_affichage("from qualikpi.presentation import tev_recap\n"
                    f"recap = tev_recap(q.tables['returns'], freq={freq!r})   # DataFrame : une ligne par période")
    recap = tev_recap(retours, freq=freq)
    c1, c2 = st.columns([2, 3])
    with c1:
        st.dataframe(recap, width="stretch", height=min(40 + 35 * len(recap), 600))
        st.caption(f"Total : {recap.iloc[:, 0].sum():,.0f} retours · dont {recap.iloc[:, 1].sum():,.0f} avec une "
                   "date de fabrication".replace(",", " "))
    with c2:
        st.bar_chart(recap, height=400, stack=False)


def bloc_tableau_iqle(res, params: dict) -> None:
    """Tableau IQLE / IQLP au format ATB : TOTAL puis détail, blocs volume / retours / taux colorés, triable."""
    from qualikpi.presentation import iqle_couleurs, iqle_pivot, iqle_style

    by = res.params.get("by") or []
    maille = " / ".join(NOMS_AFFICHES.get(b, b) for b in by) or "Périmètre"
    c1, c2 = st.columns([1, 3])
    sens = c1.radio("Année glissante la plus récente", ["à droite", "à gauche"], key="sens_iqle")
    c2.caption("Clique sur un en-tête pour trier ; la ligne TOTAL reste en haut. Ligne TOTAL : paramètre "
               "include_total du KPI. Volumes = ventes ou production de chaque année glissante ; le taux divise "
               "les retours par la moyenne des volumes des 3 dernières années glissantes. Teinte la plus foncée "
               "= année la plus récente.")
    inc = params.get("include_total", True)
    appel_affichage(
        "from qualikpi.presentation import iqle_pivot, iqle_couleurs, iqle_style\n"
        f"pivot = iqle_pivot(res, include_total={inc!r}, sort='ppm', maille={maille!r}, "
        f"recent_first={sens == 'à gauche'!r})\n"
        "couleurs = iqle_couleurs(pivot)        # couleurs par bloc / colonne, pour une grille (AgGrid…)\n"
        "html = iqle_style(pivot).to_html()     # version HTML colorée (mail, rapport)")
    pivot = iqle_pivot(res, include_total=inc, sort="ppm", maille=maille,
                       recent_first=sens == "à gauche")
    taux = pivot.attrs.get("taux", "IQLE")
    if res.params.get("projection") == "next_year":
        st.caption("Colonnes « (prévision) » : volume supposé du scénario, retours attendus et IQLE prévu "
                   "(intervalle 90 % dans le Tableau et le Graphe).")
    elif res.params.get("projection") == "maturity":
        st.caption(f"Bloc {taux} À MATURITÉ : valeur une fois tous les retours arrivés (intervalle 90 % dans le "
                   "Tableau et le Graphe).")
    grille_coloree(pivot, iqle_couleurs(pivot), maille,
                   suffixes={taux: " ppM", f"{taux} À MATURITÉ": " ppM"},
                   cle=f"iqle_{taux}_{sens}_{res.params.get('projection')}")
    st.download_button("⬇️ Télécharger le tableau (HTML coloré, pour un mail ou un rapport)",
                       iqle_style(pivot).to_html(), file_name="tableau_iqle.html", mime="text/html")


def options_tev_bayes(res, cai: str) -> dict:
    """Graphe tev_bayes : vue (cohortes, années de fabrication, barres) et groupe affiché."""
    c1, c2 = st.columns([2, 2])
    vue = c1.radio("Vue", ["Cohortes", "Années de fabrication (TEV classique)", "Barres (toutes les cohortes)"],
                   horizontal=True, key="vue_tev_bayes")
    options = {}
    if vue.startswith("Années"):
        options["view"] = "year"
    elif vue.startswith("Barres"):
        options["kind"] = "tev_bayes_barres"
    by = res.params.get("by") or []
    if by and not vue.startswith("Barres"):
        groupes = res.table[by].astype(str).drop_duplicates().apply(" / ".join, axis=1).tolist()
        init = groupes.index(str(cai)) if str(cai) in groupes else 0
        g = c2.selectbox("Groupe affiché", groupes, index=init, key="groupe_tev_bayes")
        options["group"] = g.split(" / ") if len(by) > 1 else g
    return options


def bloc_tev_bayes_tableaux(res) -> None:
    """Résumés additionnés de tev_bayes : par année de fabrication, retours attendus par période à venir."""
    from qualikpi.presentation import tev_bayes_tableaux

    appel_affichage("from qualikpi.presentation import tev_bayes_tableaux\n"
                    "t = tev_bayes_tableaux(res)   # dict de DataFrame : par_annee, calendrier, calendrier_par_annee, futur")
    t = tev_bayes_tableaux(res)
    st.markdown("**Par année de fabrication** (cohortes de l'année additionnées, projection à l'horizon)")
    st.dataframe(t["par_annee"], width="stretch", hide_index=True)
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Retours attendus par période à venir** (cohortes existantes + à venir)")
        st.dataframe(t["calendrier"], width="stretch", hide_index=True, height=400)
    with c2:
        st.markdown("**Retours attendus par année calendaire**")
        st.dataframe(t["calendrier_par_annee"], width="stretch", hide_index=True)
        if len(t["futur"]):
            st.markdown("**Production et amélioration retenues pour les cohortes à venir** (périmètre)")
            st.dataframe(t["futur"], width="stretch", hide_index=True)
        else:
            st.caption("Pas de cohorte à venir : saisir la production ou l'amélioration (ou future_periods) dans "
                       "les paramètres.")


def appel_affichage(code: str) -> None:
    """Montre le code qui produit l'affichage juste en dessous (à reprendre tel quel dans la webapp)."""
    st.code(code, language="python")


VARIABLES = {"returns": "retours", "sales": "ventes", "production": "production"}


def tables_de_l_appel(nom: str, tables: dict, utilisees: dict | None) -> list[str]:
    """Tables réellement lues par le calcul (relevé du traceur), sinon celles que le KPI accepte."""
    if utilisees:
        lues = [t for t in VARIABLES if t in tables and utilisees.get(t)]
        if lues:
            return lues
    spec = REGISTRY[nom]
    return [t for t in VARIABLES if t in tables and (t in spec.requires or t in spec.optional)]


def code_appel_complet(nom: str, params: dict, tables: dict, utilisees: dict | None, cai: str,
                       population: bool, sql_executes: dict) -> str:
    """Code autonome de bout en bout : chargement des tables utiles, rôles, QualityKPI, calcul."""
    noms = tables_de_l_appel(nom, tables, utilisees)
    arguments = ", ".join(f"{k}={v!r}" for k, v in params.items())
    appel = f"res = q.compute({nom!r}{', ' + arguments if arguments else ''})"
    if not ROLES:     # données synthétiques
        return ("from qualikpi import QualityKPI\nfrom qualikpi.datasets import make_synthetic\n\n"
                "# 1. Données (déjà aux noms de qualikpi : pas de rôles à déclarer)\n"
                "tables = make_synthetic()\n"
                + ("" if population else f"tables = {{n: t[t[{NIVEAU!r}] == {cai!r}] if {NIVEAU!r} in t.columns "
                                         "else t for n, t in tables.items()}\n")
                + f"q = QualityKPI({', '.join(f'{t}=tables[{t!r}]' for t in noms)})\n\n# 2. Calcul\n{appel}")
    lignes = [
        "import re",
        "import oracledb",
        "import pandas as pd",
        "from qualikpi import QualityKPI",
        "",
        "con = oracledb.connect(user=USER, password=MOT_DE_PASSE, dsn=DSN)   # identifiants : sandbox/oracle.py",
        "",
        "def lire(fichier, **params):",
        "    \"\"\"Requête du dossier sql/ -> DataFrame aux noms Oracle (« # », « * », « ? » = vide).\"\"\"",
        "    sql = open(f\"sql/{fichier}\", encoding=\"utf-8\").read()",
        "    sql = \"\\n\".join(re.sub(r\"--.*$\", \"\", l) for l in sql.splitlines())   # sans commentaires",
        "    df = pd.read_sql(sql, con, params=params)",
        "    df.columns = df.columns.str.upper()",
        "    return df.replace([\"#\", \"*\", \"?\", \"\"], pd.NA)",
        "",
        "# 1. Données du périmètre (seulement les tables utilisées par ce KPI)",
    ]
    import donnees_sql
    for t in noms:
        fichier = donnees_sql.REQUETES[t]
        p = sql_executes.get(t, (None, {}))[1]
        args = ", ".join(f"{k}={v!r}" for k, v in sorted(p.items()))
        lignes.append(f"{VARIABLES[t]} = lire({fichier!r}{', ' + args if args else ''})")
    if any("CLUSTER_RESULT" in tables[t].columns for t in noms):
        lignes += ["",
                   "# clusters (CSV sur Azure Data Lake Gen2) : CAI -> CLUSTER_RESULT, ajouté à chaque table",
                   "from donnees_azure import ajouter_clusters, charger_clusters   # sandbox/donnees_azure.py",
                   "clusters, _ = charger_clusters()",
                   "t = ajouter_clusters({" + ", ".join(f"{t!r}: {VARIABLES[t]}" for t in noms) + "}, clusters)",
                   ", ".join(VARIABLES[t] for t in noms) + " = " + ", ".join(f"t[{t!r}]" for t in noms)]
    if not population:
        lignes.append(f"# « {lib()} {cai} seul » : on ne garde que cet élément")
        for t in noms:
            if NIVEAU in tables[t].columns:
                lignes.append(f"{VARIABLES[t]} = {VARIABLES[t]}[{VARIABLES[t]}[{NIVEAU!r}] == {cai!r}]")
    roles = {t: ROLES[t] for t in noms if t in ROLES}
    lignes += ["", "# 2. Rôle des colonnes pour qualikpi (les noms Oracle ne sont pas renommés)",
               "ROLES = " + json.dumps(roles, indent=4, ensure_ascii=False),
               "",
               f"q = QualityKPI({', '.join(f'{t}={VARIABLES[t]}' for t in noms)}, mapping=ROLES)",
               "", "# 3. Calcul", appel]
    return "\n".join(lignes)


def bloc_resultat(nom: str, q: QualityKPI, params: dict, cai: str, tables: dict, calcul=None) -> None:
    st.header("2. Appel")
    arguments = ", ".join(f"{k}={v!r}" for k, v in params.items())
    st.code(f"res = q.compute({nom!r}{', ' + arguments if arguments else ''})", language="python")
    utilisees = calcul[2] if calcul is not None and len(calcul) > 2 else None
    noms = tables_de_l_appel(nom, tables, utilisees)
    with st.expander(expanded=False, label=f"Code complet : chargement de {', '.join(VARIABLES[t] for t in noms)} → q → calcul"):
        st.code(code_appel_complet(nom, params, tables, utilisees, cai, globals().get("population", True),
                                   globals().get("sql_executes", {})), language="python")

    st.header("3. Résultat")
    spec = REGISTRY[nom]
    manquantes = [t for t in spec.requires if t not in q.tables]
    if nom in DENOMINATEUR_OBLIGATOIRE and not any(t in q.tables for t in ("sales", "production")):
        manquantes.append("sales ou production")
    if manquantes:
        st.info(f"⏸ Calcul impossible : table(s) absente(s) : {', '.join(manquantes)}. "
                "Ce n'est pas un bug : il manque des données.")
        return
    if calcul is not None and calcul[0] is not None:      # déjà calculé (avec relevé des colonnes)
        res, trace, _ = calcul
    else:
        try:
            res, trace = q.compute(nom, **params), None
        except Exception as exc:  # noqa: BLE001
            res, trace = exc, traceback.format_exc()
    if isinstance(res, BaseException):
        exc, texte = res, str(res)
        if isinstance(exc, KeyError) and any(m in texte for m in ("requise", "absente")):
            st.info(f"⏸ Calcul impossible : colonne absente des données ({texte}). "
                    "Ce n'est pas un bug : il faut l'ajouter dans la requête SQL si elle existe.")
        else:
            st.error(f"**{type(exc).__name__}** : {texte}")
        with st.expander("Trace complète"):
            st.code(trace or "")
        return

    appel_affichage("res.label, res.value, res.unit   # valeur clé\nres.warnings                    # alertes")
    c1, c2 = st.columns([1, 3])
    valeur = "—" if res.value is None or pd.isna(res.value) else f"{res.value:,.4g}".replace(",", " ")
    c1.metric(res.label or nom, f"{valeur} {res.unit}")
    with c2:
        if res.value is None or pd.isna(res.value):
            st.warning("Pas de valeur clé : regarde le tableau et les infos complémentaires.")
        for w in res.warnings:
            st.warning(w)

    bloc_controle(nom, q.tables, res)

    noms_onglets = ["📈 Graphe", f"📋 Tableau ({len(res.table)} lignes)", "ℹ️ Infos complémentaires",
                    "⚙️ Paramètres effectifs", "📖 Comprendre le KPI"]
    if nom == "iqle":
        noms_onglets.insert(0, f"🧾 Tableau {res.meta.get('indicator', 'IQLE')} (format ATB)")
    if nom in ("tev", "tev_compare"):
        noms_onglets.insert(1, "🧾 Retours par période")
    if nom == "tev_bayes":
        noms_onglets.insert(1, "🧾 Par année et calendrier")
    onglets = list(st.tabs(noms_onglets))
    if nom == "iqle":
        with onglets[0]:
            bloc_tableau_iqle(res, params)
        onglets = onglets[1:]
    if nom in ("tev", "tev_compare"):
        with onglets.pop(1):
            bloc_recap_tev(q.tables["returns"], res if nom == "tev_compare" else None)
    if nom == "tev_bayes":
        with onglets.pop(1):
            bloc_tev_bayes_tableaux(res)
    o_graphe, o_tableau, o_meta, o_params, o_explication = onglets
    with o_explication:
        from qualikpi.explications import explication

        appel_affichage(f"from qualikpi.explications import explication\ntexte = explication({nom!r})   # Markdown")
        st.markdown(explication(nom) or "_Pas encore d'explication pour ce KPI._")
    with o_graphe:
        try:
            surbrillance = None
            if "highlight" in spec.params:
                surbrillance = choix_surbrillance(res, params, cai, tables, cle=nom)
            arg = f"highlight={surbrillance!r}" if surbrillance is not None else ""
            options_graphe = {"highlight": surbrillance} if surbrillance is not None else {}
            if nom == "tev_bayes":
                options_graphe = options_tev_bayes(res, cai)
                arg = ", ".join(f"{k}={v!r}" for k, v in options_graphe.items())
            appel_affichage(f"fig = res.plot({arg})                # figure Plotly (Streamlit : st.plotly_chart(fig))\n"
                            f"fig_json = res.to_plotly_dict({arg})  # même figure en dict JSON, sans plotly (front, API)")
            st.plotly_chart(res.plot(**options_graphe), width="stretch")
        except Exception as exc:  # noqa: BLE001
            st.info(f"Pas de graphe : {exc}")
    with o_tableau:
        appel_affichage("res.table   # DataFrame pandas (une ligne par élément / période)")
        st.dataframe(surligner_cai(res.table, cai), width="stretch", height=450)
    with o_meta:
        appel_affichage("res.meta    # dict : constantes du calcul, phrase de synthèse (headline)…")
        st.json(res.meta if res.meta else {}, expanded=True)
    with o_params:
        appel_affichage("res.params  # dict : paramètres réellement utilisés (défauts compris)")
        st.json(res.params if res.params else {}, expanded=True)


# ============================================================================ page
st.title("🔧 Banc de débogage qualikpi")
if APPLI_GLOBALE:
    import donnees_test

    if donnees_test.VERSION_DONNEES:
        st.caption(f"Données rechargées après la dernière écriture en base ({donnees_test.VERSION_DONNEES} écriture(s) "
                   "depuis le lancement de l'appli).")

with st.sidebar:
    st.header("Données")
    source = st.radio("Source", ["Oracle (sandbox/sql)", "Synthétique"], horizontal=True)
    sql_executes = {}
    if source.startswith("Oracle"):
        import donnees_sql

        ROLES = donnees_sql.ROLES     # noms Oracle : rôle de chaque colonne pour qualikpi
        defauts = donnees_sql.PARAMS
        date_debut = st.text_input("Retours depuis (AAAA-MM-JJ)", defauts.get("date_debut") or "2015-01-01")
        date_fin = st.text_input("Retours jusqu'au (AAAA-MM-JJ)", defauts.get("date_fin") or "2099-12-31")
        cais_charges = st.text_input("CAI chargés (vide = tous ; sinon 753125,552938)", defauts.get("cais") or "")
        pcps_charges = st.text_input("PCP chargés (vide = tous ; se cumule avec les CAI)", defauts.get("pcps") or "",
                                     help="Pour comparer les CAI d'une famille : saisis son PCP et vide les CAI.")
        import donnees_azure

        clusters = None
        if donnees_azure.configuree():
            avec_clusters = st.checkbox("Ajouter les clusters (Azure : CAI → CLUSTER_RESULT)", value=True)
            if avec_clusters:
                if "rafraichir_clusters" not in st.session_state:
                    st.session_state.rafraichir_clusters = 0
                try:
                    clusters, infos_clusters = charger_clusters_azure(st.session_state.rafraichir_clusters)
                    st.caption(f"{infos_clusters['n_cai']:,} CAI · {infos_clusters['n_clusters']} clusters · lu le "
                               f"{infos_clusters['lu_le']}{' (cache)' if infos_clusters.get('depuis_cache') else ''}"
                               .replace(",", " "))
                    for a in infos_clusters.get("avertissements", []):
                        st.warning(a)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Clusters non chargés : {type(exc).__name__} : {exc}")
                if st.button("🔄 Relire les clusters sur Azure"):
                    st.session_state.rafraichir_clusters += 1
                    st.rerun()
        else:
            st.caption("Clusters : copie sandbox/azure_config_exemple.py en azure_config.py pour les ajouter.")
        clusters_charges = ""
        if clusters is not None:
            clusters_charges = st.text_input(
                "Clusters chargés (vide = aucun filtre ; se cumule avec les CAI)", "",
                help="Les CAI de ces clusters sont ajoutés aux CAI chargés (ex. 12, 15).")
            if clusters_charges.strip():
                ajout = donnees_azure.cais_des_clusters(clusters, clusters_charges)
                if not ajout:
                    st.warning("Aucun CAI dans ces clusters.")
                cais_charges = ",".join(dict.fromkeys(
                    [c for c in cais_charges.replace(" ", "").split(",") if c] + ajout))
        mdp = None if APPLI_GLOBALE else st.text_input("Mot de passe Oracle (si le cache n'est plus à jour)",
                                                         type="password")
        if "rafraichir" not in st.session_state:
            st.session_state.rafraichir = 0
        if st.button("🔄 Relancer les requêtes (ignorer le cache)"):
            st.session_state.rafraichir += 1
        if mdp:
            import oracle

            oracle._password = mdp
        params_sql = dict(defauts, date_debut=date_debut, date_fin=date_fin,
                          cais=cais_charges.replace(" ", "") or None, pcps=pcps_charges.replace(" ", "") or None)
        try:
            import donnees_test

            tables, sql_executes = charger_oracle(json.dumps(params_sql, sort_keys=True, default=str),
                                                  st.session_state.rafraichir, donnees_test.VERSION_DONNEES)
        except MotDePasseManquant as exc:
            st.error(str(exc))
            st.stop()
        except Exception as exc:  # noqa: BLE001
            st.error(f"Erreur de chargement : {type(exc).__name__} : {exc}")
            st.stop()
        if clusters is not None:
            tables = donnees_azure.ajouter_clusters(tables, clusters)
    else:
        ROLES = {}                    # données synthétiques : déjà aux noms de qualikpi
        tables = charger_synthetique()

    if "returns" not in tables or tables["returns"].empty:
        st.error("Aucun retour chargé : vérifie le périmètre.")
        st.stop()

    st.header("Analyse")
    candidats = list(dict.fromkeys([role("returns", "reference"), *NIVEAUX_EN_PLUS]))
    niveaux = [n for n in candidats if n in tables["returns"].columns and tables["returns"][n].notna().any()]
    NIVEAU = st.radio("Niveau d'analyse", niveaux, horizontal=True, format_func=lib, key="niveau",
                      help="Niveau de l'élément analysé et de la maille proposée (by). PCP et SCULPTURE_C viennent "
                           "du référentiel BI1_R_CAI.")
    volumes = quantite("returns", tables["returns"]).groupby(tables["returns"][NIVEAU]).sum() \
        .sort_values(ascending=False)
    cai = st.selectbox(lib(), volumes.index.tolist(), key=f"element_{NIVEAU}",
                       format_func=lambda c: f"{c}  —  {volumes[c]:,.0f} retours".replace(",", " "))

    specs = sorted(REGISTRY.values(), key=lambda s: (s.category, s.label))
    nom = st.selectbox("KPI", [s.name for s in specs],
                       format_func=lambda n: f"{REGISTRY[n].category} · {REGISTRY[n].label}  ({n})")

    population = st.radio(
        "Calcul sur", ["Tout le périmètre chargé", f"{lib()} {cai} seul"],
        index=0 if nom in KPI_COMPARAISON else 1,
        help="Les KPI de comparaison (loi L, IQLE, funnel, dive-in…) ont besoin des autres éléments.",
    ).startswith("Tout")

    tables_calcul = tables if population else filtrer_cai(tables, cai)
    with st.expander("Paramètres du KPI", expanded=True):
        contexte = {}
        if nom == "tev_bayes" and "returns" in tables_calcul:
            from qualikpi.kpis.rates import _resolve_ref

            dates = date_de("returns", tables_calcul["returns"], "return_date")
            if dates is not None and dates.notna().any():
                contexte["ref"] = _resolve_ref(None, dates)
        params = formulaire_parametres(nom, pre_remplissage(nom, cai, population, tables_calcul),
                                       mailles=colonnes_maille(nom, tables_calcul),
                                       cle=f"{nom}_{NIVEAU}_{cai}_{population}", contexte=contexte)

# ---------------------------------------------------------------------------- en-tête du KPI
spec = REGISTRY[nom]
st.subheader(f"{spec.label} — `{nom}`")
st.write(spec.description)
besoins = [f"{'✅' if t in tables_calcul else '⛔'} {t}" for t in spec.requires]
if nom in DENOMINATEUR_OBLIGATOIRE:
    ok = any(t in tables_calcul for t in ("sales", "production"))
    besoins.append(f"{'✅' if ok else '⛔'} sales OU production (obligatoire)")
else:
    besoins += [f"{'✅' if t in tables_calcul else '➖'} {t} (facultative)" for t in spec.optional]
st.markdown("**Tables :** " + " · ".join(besoins))
if not population and nom in KPI_COMPARAISON:
    st.info(f"Ce KPI compare {lib()} {cai} aux autres : choisis « Tout le périmètre chargé » dans la barre latérale.")

tables_calcul = {n: t for n, t in tables_calcul.items() if not t.empty}
try:
    q = QualityKPI(**tables_calcul, mapping=ROLES)
except Exception as exc:  # noqa: BLE001
    bloc_entrees(tables, tables_calcul, cai, population, sql_executes)
    st.error(f"Impossible de construire QualityKPI : {type(exc).__name__} : {exc}")
    st.stop()
st.session_state.kpi_courant = nom
calcul = calcul_trace(nom, q, params)          # un seul calcul, en notant les colonnes lues
bloc_entrees(tables, tables_calcul, cai, population, sql_executes, utilisees=calcul[2])
bloc_resultat(nom, q, params, cai, tables_calcul, calcul)
