"""Mini-webapp de débogage qualikpi : un CAI, un KPI, ses données d'entrée et son résultat.

Lancement (depuis la racine du projet, venv activé) :
    streamlit run sandbox/app_banc.py

Les données viennent des requêtes de sandbox/sql/ (via donnees_sql.py) ou des données synthétiques
de la librairie. Rien n'est écrit en base.
"""
from __future__ import annotations

import json
import pathlib
import sys
import traceback

import pandas as pd
import streamlit as st

ICI = pathlib.Path(__file__).parent
sys.path.insert(0, str(ICI))

from qualikpi import QualityKPI  # noqa: E402
from qualikpi.datasets import make_synthetic  # noqa: E402
from qualikpi.registry import REGISTRY  # noqa: E402

st.set_page_config(page_title="Banc qualikpi", page_icon="🔧", layout="wide")

# ============================================================================ réglages
#: KPI qui ont besoin d'un dénominateur : ventes OU production (au moins une des deux)
DENOMINATEUR_OBLIGATOIRE = {"ppm", "iqle", "law_l", "tev", "constant_exposure", "tev_compare", "funnel",
                            "mix_rate", "production_changepoint", "cusum", "chain_ladder"}

#: KPI qui comparent un CAI aux autres : calculés par défaut sur tous les CAI chargés
KPI_COMPARAISON = {"iqle", "law_l", "tev_compare", "funnel", "mix_rate", "cusum", "silence_index",
                   "risk_priority", "anomaly_matrix", "criteria_screening", "influential_strata",
                   "criteria_correlation", "returns_flow", "concentration"}

COLONNES_DATE = {"returns": "return_date", "sales": "period", "production": "prod_date"}
NOMS_TABLES = {"returns": "Retours", "sales": "Ventes", "production": "Production"}


# ============================================================================ chargement
class MotDePasseManquant(RuntimeError):
    pass


def _refuser_getpass(*_args, **_kwargs):
    raise MotDePasseManquant("Saisis le mot de passe Oracle dans la barre latérale (le cache n'est plus à jour).")


@st.cache_resource(show_spinner="Chargement des données…")
def charger_oracle(params_json: str, rafraichir: int) -> tuple[dict, dict]:
    """Exécute les 3 requêtes SQL (ou relit leur cache disque). Renvoie (tables, SQL exécutés)."""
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


def filtrer_cai(tables: dict, cai: str) -> dict:
    """Garde les lignes du CAI dans chaque table qui a une colonne reference."""
    return {n: (t[t["reference"] == cai] if "reference" in t.columns else t) for n, t in tables.items()}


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


def _lire_valeur(texte: str, info: dict):
    """Texte saisi -> valeur Python (nombre, liste, booléen, null ou texte)."""
    texte = texte.strip()
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        if "array" in _types(info) and "," in texte:
            return [v.strip() for v in texte.split(",")]
        return texte


def formulaire_parametres(nom: str, pre_remplis: dict, cle: str) -> dict:
    """Un champ par paramètre du KPI. Champ vide = valeur par défaut de la librairie (non passée)."""
    params = {}
    for p, info in REGISTRY[nom].params.items():
        defaut = defaut_reel(nom, p)
        aide = info.get("description", "")
        libelle = f"{p}  (défaut : {json.dumps(defaut, ensure_ascii=False)})"
        k = f"{cle}_{p}"
        if p in pre_remplis:
            libelle += "  ✏️ pré-rempli"
        if "enum" in info:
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
                help=aide + "  — Laisser vide = défaut. Listes : a, b, c ou [1, 3, 5].", key=k)
            if texte.strip():
                params[p] = _lire_valeur(texte, info)
    return params


def pre_remplissage(nom: str, cai: str, population: bool, tables: dict) -> dict:
    """Valeurs proposées d'office pour que le KPI porte sur le CAI choisi.

    On compare par CAI (reference) si toutes les tables utilisées par le KPI ont cette colonne,
    sinon par famille si elles l'ont toutes (cas des données synthétiques), sinon on ne touche à rien.
    """
    spec = REGISTRY[nom]
    utilisees = [tables[t] for t in (*spec.requires, *spec.optional) if t in tables]
    if utilisees and all("reference" in t.columns for t in utilisees):
        col, valeur = "reference", cai
    elif utilisees and all("family" in t.columns for t in utilisees):
        r = tables["returns"]
        familles = r.loc[r["reference"] == cai, "family"].dropna()
        col, valeur = "family", (familles.iloc[0] if not familles.empty else None)
    else:
        col, valeur = None, None
    a_famille = bool(utilisees) and all("family" in t.columns for t in utilisees)

    pre = {}
    if col and valeur is not None:
        if "target" in spec.params:
            pre.update(by=col, target=valeur)
        if "a" in spec.params:
            pre.update(by=col, a=valeur)
        if "rows" in spec.params:
            pre["rows"] = col
        if "by" in spec.params and "by" not in pre and nom not in ("silence_index", "concentration"):
            defaut_by = defaut_reel(nom, "by")
            if population or (defaut_by == "family" and not a_famille):
                pre["by"] = col
    if "within" in spec.params and not a_famille:
        pre["within"] = None
    return pre


# ============================================================================ affichage
def surligner_cai(df: pd.DataFrame, cai: str):
    """Met en évidence les lignes du CAI choisi (si le tableau a une colonne reference)."""
    if "reference" not in df.columns or len(df) > 3000:
        return df
    return df.style.apply(
        lambda r: ["background-color: #fff3b0; color: #000" if r["reference"] == cai else "" for _ in r], axis=1)


def resume_table(nom: str, df: pd.DataFrame) -> None:
    """Indicateurs d'une table d'entrée : lignes, quantité, période, vides."""
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Lignes", f"{len(df):,}".replace(",", " "))
    c2.metric("Quantité totale", f"{df['quantity'].sum():,.0f}".replace(",", " ") if "quantity" in df else "—")
    col = COLONNES_DATE.get(nom)
    if col in df.columns and df[col].notna().any():
        c3.metric("Période", f"{df[col].min():%Y-%m} → {df[col].max():%Y-%m}")
    else:
        c3.metric("Période", "—")
    vides = int(df.isna().sum().sum())
    c4.metric("Cellules vides", f"{vides:,}".replace(",", " "))


def courbe_mensuelle(nom: str, df: pd.DataFrame) -> None:
    """Quantité par mois : permet de voir d'un coup d'œil les trous de données."""
    if nom == "returns":
        series = {}
        for col, lib in (("return_date", "par mois de retour"), ("prod_date", "par mois de fabrication")):
            if col in df.columns and df[col].notna().any():
                series[lib] = df.groupby(df[col].dt.to_period("M"))["quantity"].sum()
        if series:
            courbes = pd.DataFrame(series).fillna(0)
            courbes.index = courbes.index.to_timestamp()
            st.line_chart(courbes, height=220)
        return
    col = COLONNES_DATE[nom]
    if col in df.columns and df[col].notna().any():
        mensuel = df.groupby(df[col].dt.to_period("M"))["quantity"].sum()
        mensuel.index = mensuel.index.to_timestamp()
        st.bar_chart(mensuel, height=220)


def bloc_entrees(tables: dict, tables_calcul: dict, cai: str, population: bool, sql_executes: dict) -> None:
    st.header("1. Données d'entrée")
    st.caption(f"Ce que le KPI reçoit : {'tous les CAI chargés (le CAI ' + cai + ' est surligné)' if population else 'uniquement le CAI ' + cai}.")
    onglets = st.tabs([f"{NOMS_TABLES[n]} ({'✅' if n in tables else '⛔ absente'})" for n in NOMS_TABLES])
    for onglet, nom in zip(onglets, NOMS_TABLES):
        with onglet:
            if nom not in tables:
                st.warning(f"Table {nom} non chargée (requête absente ou vide).")
                continue
            complet = tables[nom]
            du_cai = complet[complet["reference"] == cai] if "reference" in complet.columns else complet
            if "reference" not in complet.columns:
                st.info("Cette table n'a pas de colonne reference : elle n'est pas filtrée sur le CAI.")
            st.subheader(f"CAI {cai}")
            resume_table(nom, du_cai)
            if du_cai.empty:
                st.error(f"Aucune ligne pour le CAI {cai} dans {nom} : les taux de ce CAI seront vides.")
            else:
                courbe_mensuelle(nom, du_cai)
                st.dataframe(du_cai, width="stretch", height=280)
            if population and nom in tables_calcul:
                with st.expander(f"Toute la table telle que reçue par le KPI ({len(tables_calcul[nom]):,} lignes)"
                                 .replace(",", " ")):
                    resume_table(nom, complet)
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
    retours = tables["returns"]["quantity"].sum()
    denom_nom = res.params.get("denominator") or ("production" if "production" in tables else "sales")
    if denom_nom not in tables:
        return
    denom = tables[denom_nom]["quantity"].sum()
    attendu = retours / denom * 1e6 if denom else None
    st.subheader("Contrôle à la main")
    c1, c2, c3 = st.columns(3)
    c1.metric("Σ retours", f"{retours:,.0f}".replace(",", " "))
    c2.metric(f"Σ {denom_nom}", f"{denom:,.0f}".replace(",", " "))
    ok = attendu is not None and res.value is not None and abs(attendu - res.value) <= 1e-6 * max(1, attendu)
    c3.metric("Σ retours / Σ volume × 10⁶", "—" if attendu is None else f"{attendu:,.2f}".replace(",", " "),
              delta="identique ✅" if ok else "écart ❌", delta_color="normal" if ok else "inverse")


def bloc_resultat(nom: str, q: QualityKPI, params: dict, cai: str, tables: dict) -> None:
    st.header("2. Appel")
    arguments = ", ".join(f"{k}={v!r}" for k, v in params.items())
    st.code(f"q.compute({nom!r}{', ' + arguments if arguments else ''})", language="python")

    st.header("3. Résultat")
    spec = REGISTRY[nom]
    manquantes = [t for t in spec.requires if t not in q.tables]
    if nom in DENOMINATEUR_OBLIGATOIRE and not any(t in q.tables for t in ("sales", "production")):
        manquantes.append("sales ou production")
    if manquantes:
        st.info(f"⏸ Calcul impossible : table(s) absente(s) : {', '.join(manquantes)}. "
                "Ce n'est pas un bug : il manque des données.")
        return
    try:
        res = q.compute(nom, **params)
    except Exception as exc:  # noqa: BLE001
        texte = str(exc)
        if isinstance(exc, KeyError) and any(m in texte for m in ("requise", "absente")):
            st.info(f"⏸ Calcul impossible : colonne absente des données ({texte}). "
                    "Ce n'est pas un bug : il faut l'ajouter dans la requête SQL si elle existe.")
        else:
            st.error(f"**{type(exc).__name__}** : {texte}")
        with st.expander("Trace complète"):
            st.code(traceback.format_exc())
        return

    c1, c2 = st.columns([1, 3])
    valeur = "—" if res.value is None or pd.isna(res.value) else f"{res.value:,.4g}".replace(",", " ")
    c1.metric(res.label or nom, f"{valeur} {res.unit}")
    with c2:
        if res.value is None or pd.isna(res.value):
            st.warning("Pas de valeur clé : regarde le tableau et les infos complémentaires.")
        for w in res.warnings:
            st.warning(w)

    bloc_controle(nom, q.tables, res)

    o_graphe, o_tableau, o_meta, o_params = st.tabs(
        ["📈 Graphe", f"📋 Tableau ({len(res.table)} lignes)", "ℹ️ Infos complémentaires", "⚙️ Paramètres effectifs"])
    with o_graphe:
        try:
            st.plotly_chart(res.plot(), width="stretch")
        except Exception as exc:  # noqa: BLE001
            st.info(f"Pas de graphe : {exc}")
    with o_tableau:
        st.dataframe(surligner_cai(res.table, cai), width="stretch", height=450)
    with o_meta:
        st.json(res.meta if res.meta else {}, expanded=True)
    with o_params:
        st.json(res.params if res.params else {}, expanded=True)


# ============================================================================ page
st.title("🔧 Banc de débogage qualikpi")

with st.sidebar:
    st.header("Données")
    source = st.radio("Source", ["Oracle (sandbox/sql)", "Synthétique"], horizontal=True)
    sql_executes = {}
    if source.startswith("Oracle"):
        import donnees_sql

        defauts = donnees_sql.PARAMS
        date_debut = st.text_input("Retours depuis (AAAA-MM-JJ)", defauts.get("date_debut") or "2015-01-01")
        date_fin = st.text_input("Retours jusqu'au (AAAA-MM-JJ)", defauts.get("date_fin") or "2099-12-31")
        cais_charges = st.text_input("CAI chargés (vide = tous ; sinon 753125,552938)", defauts.get("cais") or "")
        mdp = st.text_input("Mot de passe Oracle (si le cache n'est plus à jour)", type="password")
        if "rafraichir" not in st.session_state:
            st.session_state.rafraichir = 0
        if st.button("🔄 Relancer les requêtes (ignorer le cache)"):
            st.session_state.rafraichir += 1
        if mdp:
            import oracle

            oracle._password = mdp
        params_sql = dict(defauts, date_debut=date_debut, date_fin=date_fin,
                          cais=cais_charges.replace(" ", "") or None)
        try:
            tables, sql_executes = charger_oracle(json.dumps(params_sql, sort_keys=True, default=str),
                                                  st.session_state.rafraichir)
        except MotDePasseManquant as exc:
            st.error(str(exc))
            st.stop()
        except Exception as exc:  # noqa: BLE001
            st.error(f"Erreur de chargement : {type(exc).__name__} : {exc}")
            st.stop()
    else:
        tables = charger_synthetique()

    if "returns" not in tables or tables["returns"].empty:
        st.error("Aucun retour chargé : vérifie le périmètre.")
        st.stop()

    st.header("Analyse")
    volumes = tables["returns"].groupby("reference")["quantity"].sum().sort_values(ascending=False)
    cai = st.selectbox("CAI", volumes.index.tolist(),
                       format_func=lambda c: f"{c}  —  {volumes[c]:,.0f} retours".replace(",", " "))

    specs = sorted(REGISTRY.values(), key=lambda s: (s.category, s.label))
    nom = st.selectbox("KPI", [s.name for s in specs],
                       format_func=lambda n: f"{REGISTRY[n].category} · {REGISTRY[n].label}  ({n})")

    population = st.radio(
        "Calcul sur", ["Tous les CAI chargés", f"Le CAI {cai} seul"],
        index=0 if nom in KPI_COMPARAISON else 1,
        help="Les KPI de comparaison (loi L, IQLE, funnel, dive-in…) ont besoin des autres CAI.",
    ).startswith("Tous")

    tables_calcul = tables if population else filtrer_cai(tables, cai)
    with st.expander("Paramètres du KPI", expanded=True):
        params = formulaire_parametres(nom, pre_remplissage(nom, cai, population, tables_calcul),
                                       cle=f"{nom}_{cai}_{population}")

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
    st.info("Ce KPI compare le CAI aux autres : choisis « Tous les CAI chargés » dans la barre latérale.")

tables_calcul = {n: t for n, t in tables_calcul.items() if not t.empty}
bloc_entrees(tables, tables_calcul, cai, population, sql_executes)

try:
    q = QualityKPI(**tables_calcul)
except Exception as exc:  # noqa: BLE001
    st.error(f"Impossible de construire QualityKPI : {type(exc).__name__} : {exc}")
    st.stop()
bloc_resultat(nom, q, params, cai, tables_calcul)