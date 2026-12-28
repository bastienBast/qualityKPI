"""Banc des algorithmes d'alerte : les mêmes données fictives pour tous les algorithmes, le résultat attendu connu
d'avance, et une sauvegarde pour rejouer le scénario plus tard.

Lancement (depuis la racine du projet, venv activé) :
    streamlit run sandbox/app_algos.py          (ou dans l'appli globale : streamlit run sandbox/app.py)

Rien n'est écrit en base : le scénario vit en mémoire (qualikpi.alerting.banc). Tes tables ne sont que lues :
paramètres v2 et périmètres v2 sur Azure (emplacement tables_v2 de ta configuration d'alerting), paramètres v1
dans BI1_R_ALERT_PARAM, référentiels CAI / RD / pays en recette, clusters sur Azure. Elles sont modifiables à
l'écran, sur une copie. Les sauvegardes vont dans sandbox/scenarios/ (ignoré par Git).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import getpass
import io
import os
import pathlib
import sys
import traceback

import pandas as pd
import streamlit as st

ICI = pathlib.Path(__file__).parent
sys.path.insert(0, str(ICI))
sys.path.insert(0, str(ICI.parent))

from qualikpi.alerting import banc  # noqa: E402

APPLI_GLOBALE = os.environ.get("QUALIKPI_APPLI_GLOBALE") == "1"
if not APPLI_GLOBALE:
    st.set_page_config(page_title="Banc des algorithmes", page_icon="🧮", layout="wide")
SCENARIOS = ICI / "scenarios"
CACHE = ICI / "cache" / "banc_algos_tables.pkl"
DOSSIER_SQL = ICI / "sql"


def _refuser_getpass(*_args, **_kwargs):
    raise RuntimeError("Saisis le mot de passe Oracle dans la barre latérale.")


getpass.getpass = _refuser_getpass


def erreur(exc: Exception) -> None:
    st.error(f"**{type(exc).__name__}** : {exc}")
    with st.expander("Trace complète"):
        st.code(traceback.format_exc())


def silencieux(fonction, *args, **kwargs):
    """Appelle une fonction des algorithmes en gardant leurs messages (print) pour un expander."""
    tampon = io.StringIO()
    with contextlib.redirect_stdout(tampon):
        res = fonction(*args, **kwargs)
    return res, tampon.getvalue()


def ss():
    return st.session_state


# ============================================================================ tes tables
def _sql(nom: str) -> str:
    import oracle

    return (DOSSIER_SQL / nom).read_text(encoding="utf-8").replace("{schema}", oracle.SCHEMA)


def charger_tables() -> dict:
    """Lit tes tables (chacune peut échouer sans bloquer les autres). Renvoie {nom: DataFrame ou None} + journal."""
    from qualikpi.alerting.connexion import configuration
    from qualikpi.alerting.stockage import lire_clusters, ouvrir_stockage

    t, journal = {}, []
    try:
        conf = configuration()
    except Exception as e:  # noqa: BLE001
        conf, _ = {}, journal.append(f"❌ configuration d'alerting : {e}")
    langue = conf.get("langue") or "FRFR"
    emplacement = ss().get("emplacement_v2") or conf.get("tables_v2")
    if emplacement:
        try:
            s = ouvrir_stockage(emplacement)
            for nom, fichier in (("parametres_v2", "alert_param_v2"), ("perimetres_v2", "alert_scope_v2")):
                t[nom] = s.lire(fichier)
                journal.append(f"✅ {fichier} ({len(t[nom])} lignes) — {s!r}")
        except Exception as e:  # noqa: BLE001
            journal.append(f"❌ tables v2 ({emplacement}) : {type(e).__name__} : {e}")
    else:
        journal.append("⚠️ tables v2 : pas d'emplacement (tables_v2 dans ta configuration, ou saisis-le ici).")
    clusters = conf.get("clusters")
    try:
        if clusters:
            t["clusters"] = lire_clusters(clusters)
        else:
            import donnees_azure

            t["clusters"] = donnees_azure.charger_clusters()[0]
        journal.append(f"✅ clusters ({len(t['clusters'])} CAI)")
    except Exception as e:  # noqa: BLE001
        journal.append(f"❌ clusters : {type(e).__name__} : {e}")
    try:
        import oracle

        t["parametres_v1"] = oracle.read_sql(f"SELECT * FROM {oracle.SCHEMA}.BI1_R_ALERT_PARAM")
        journal.append(f"✅ BI1_R_ALERT_PARAM ({len(t['parametres_v1'])} lignes)")
        t["referentiel_cai"] = oracle.read_sql(_sql("banc_algos_cai.sql"))
        t["rd_ard"] = oracle.read_sql(_sql("banc_algos_rd.sql"), {"langue": langue})
        t["pays"] = oracle.read_sql(_sql("banc_algos_pays.sql"), {"langue": langue})
        journal.append(f"✅ référentiels : {len(t['referentiel_cai'])} CAI, {len(t['rd_ard'])} RD, "
                       f"{len(t['pays'])} pays")
    except Exception as e:  # noqa: BLE001
        journal.append(f"❌ Oracle (paramètres v1, référentiels) : {type(e).__name__} : {e}")
    for nom, df in t.items():
        if isinstance(df, pd.DataFrame):
            df.columns = [str(c).upper() for c in df.columns]
    if "referentiel_cai" in t and "clusters" in t:
        ref = t["referentiel_cai"].copy()
        ref["CAI"] = ref["CAI"].astype(str).str.strip()
        t["referentiel_cai"] = ref.merge(t["clusters"], on="CAI", how="left")
    t["_journal"] = journal
    t["_lu_le"] = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    CACHE.parent.mkdir(exist_ok=True)
    pd.to_pickle(t, CACHE)
    return t


def tables() -> dict:
    if "tables_algos" not in ss() and CACHE.exists():
        ss()["tables_algos"] = pd.read_pickle(CACHE)
    return ss().get("tables_algos") or {}


# ============================================================================ éditeurs
def editer(df: pd.DataFrame | None, cle: str, aide: str = "", hauteur: int = 260) -> pd.DataFrame:
    """Copie modifiable d'une table (lignes ajoutables). Le texte reste du texte (codes CAI, ARD…)."""
    base = df.copy() if df is not None else pd.DataFrame()
    for c in base.columns:
        if base[c].dtype == object:
            base[c] = base[c].astype("string")
    if aide:
        st.caption(aide)
    return st.data_editor(base, num_rows="dynamic", key=cle, height=hauteur, width="stretch")


def codes_vers_tables(codes: banc.Codes) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    sc = pd.DataFrame([(s, *v) for s, v in codes.sculptures.items()],
                      columns=["SCULPTURE_C", "CLUSTER_RESULT", "PRODUCT_LINE_TB", "CATEGORY_TB"])
    zo = pd.DataFrame([(z, ", ".join(p)) for z, p in codes.zones.items()], columns=["GEOGRAPHIC_AREA_C", "PAYS"])
    roles = ["r1", "r2", "r3 (CSBO+ : ARD 3, 4 ou 9)", "r4 (RD nouveau)"]
    rd = pd.DataFrame([(roles[i] if i < 4 else "", r, a) for i, (r, a) in enumerate(codes.rds.items())],
                      columns=["ROLE", "RD_DAMAGE_GROUP_C", "ARD_DAMAGE_GROUP_C"])
    return sc, zo, rd


def tables_vers_codes(sc: pd.DataFrame, zo: pd.DataFrame, rd: pd.DataFrame, **autres) -> banc.Codes:
    def propre(x):
        return "" if x is None or pd.isna(x) else str(x).strip()

    sculptures = {propre(r.SCULPTURE_C): (propre(r.CLUSTER_RESULT), propre(r.PRODUCT_LINE_TB), propre(r.CATEGORY_TB))
                  for r in sc.itertuples(index=False) if propre(r.SCULPTURE_C)}
    zones = {propre(r.GEOGRAPHIC_AREA_C): [p.strip() for p in propre(r.PAYS).split(",") if p.strip()]
             for r in zo.itertuples(index=False) if propre(r.GEOGRAPHIC_AREA_C)}
    rds = {propre(r.RD_DAMAGE_GROUP_C): propre(r.ARD_DAMAGE_GROUP_C) for r in rd.itertuples(index=False)
           if propre(r.RD_DAMAGE_GROUP_C)}
    return banc.Codes(sculptures=sculptures, zones=zones, rds=rds, **autres)


def vide_en_none(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Table éditée -> types utilisables par les algorithmes (cases vides = manquantes ; table vide = None)."""
    if df is None or not len(df.columns):
        return None
    d = df.copy()
    for c in d.columns:
        if str(d[c].dtype) == "string":
            d[c] = d[c].astype(object).where(d[c].notna(), None)
            d[c] = d[c].map(lambda v: None if isinstance(v, str) and not v.strip() else v)
    return d


# ============================================================================ page
with st.sidebar:
    if APPLI_GLOBALE:
        import oracle

        mdp = oracle._password
    else:
        st.header("Connexion Oracle")
        try:
            import oracle

            st.caption(f"Schéma : **{oracle.SCHEMA}** — utilisateur : **{oracle.USER}**")
            mdp = st.text_input("Mot de passe Oracle", type="password", help="Pour lire BI1_R_ALERT_PARAM et "
                                "les référentiels. Sans mot de passe : codes et seuils par défaut.")
            if mdp:
                oracle._password = mdp
        except ImportError:
            st.caption("Pas de sandbox/oracle.py : codes et seuils v1 par défaut.")
    st.divider()
    st.markdown("Rien n'est écrit en base : le scénario vit en mémoire. Tes tables sont lues, puis modifiables "
                "sur une copie.")

st.title("🧮 Banc des algorithmes d'alerte")
st.caption("Un scénario fictif aux anomalies connues, les mêmes données pour tous les algorithmes : on vérifie "
           "que chacun trouve ce qu'il doit trouver, et on les compare.")

o_tables, o_scenario, o_params, o_calcul, o_sauve = st.tabs(
    ["① Tes tables", "② Scénario", "③ Paramètres", "④ Algorithmes et résultats", "⑤ Enregistrer / rejouer"])

# ---------------------------------------------------------------------------- ① tables
with o_tables:
    st.markdown("Tables lues pour poser le scénario sur de **vrais codes** et appliquer **tes seuils** : paramètres "
                "et périmètres v2 (Azure), paramètres v1 (`BI1_R_ALERT_PARAM`), référentiels CAI / RD / pays "
                "(recette), clusters (Azure). Lecture seule ; gardées en cache sur ton poste.")
    ss()["emplacement_v2"] = st.text_input(
        "Emplacement des tables v2 (vide = tables_v2 de ta configuration)", value=ss().get("emplacement_v2", ""),
        placeholder="azure://COMPTE/CONTENEUR/dossier/alerting_v2")
    if st.button("📥 Charger mes tables", type="primary"):
        with st.spinner("Lecture des tables…"):
            try:
                ss()["tables_algos"] = charger_tables()
            except Exception as e:  # noqa: BLE001
                erreur(e)
        for k in ("codes_sc", "codes_zo", "codes_rd"):
            ss().pop(k, None)
    t = tables()
    if t:
        st.caption(f"Lues le {t.get('_lu_le')}")
        for ligne in t.get("_journal", []):
            st.markdown(f"- {ligne}")
        for nom in ("parametres_v2", "perimetres_v2", "parametres_v1"):
            if isinstance(t.get(nom), pd.DataFrame):
                with st.expander(f"{nom} ({len(t[nom])} lignes)"):
                    st.dataframe(t[nom], width="stretch", hide_index=True)
    else:
        st.info("Pas encore de tables : le scénario utilisera des codes et des seuils par défaut. Charge tes "
                "tables pour poser le scénario sur tes vrais codes.")

# ---------------------------------------------------------------------------- ② scénario
with o_scenario:
    t = tables()
    if "codes_sc" not in ss():
        proposes = banc.proposer_codes(t.get("parametres_v2"), t.get("referentiel_cai"), t.get("rd_ard"),
                                       t.get("pays"))
        ss()["codes_sc"], ss()["codes_zo"], ss()["codes_rd"] = codes_vers_tables(proposes)
    st.markdown("**Codes réels** sur lesquels on pose les CAI fictifs (proposés d'après ta table de paramètres v2, "
                "modifiables). La sculpture et le cluster ne contiendront que les CAI du scénario.")
    c1, c2, c3 = st.columns([3, 2, 3])
    with c1:
        st.markdown("Sculptures (au moins 2 ; les CAI y sont répartis à parts égales)")
        e_sc = st.data_editor(ss()["codes_sc"], num_rows="dynamic", key="ed_sc", hide_index=True, width="stretch")
    with c2:
        st.markdown("Zones (1re = cas SAUT, CSBO+, CUSUM, EMERGENCE ; 2e = COHORTE, PROJECTION, FUNNEL)")
        e_zo = st.data_editor(ss()["codes_zo"], num_rows="dynamic", key="ed_zo", hide_index=True, width="stretch")
    with c3:
        st.markdown("RD, dans l'ordre r1, r2, r3, r4")
        e_rd = st.data_editor(ss()["codes_rd"], num_rows="fixed", key="ed_rd", hide_index=True, width="stretch")
    c1, c2, c3, c4 = st.columns(4)
    fin = c1.date_input("Date de chargement (fin des données)", value=dt.date.today(), format="DD/MM/YYYY")
    seed = c2.number_input("Graine (mêmes données à graine égale)", value=0, step=1)
    n_cai = c3.number_input("Nombre de CAI fictifs", value=30, min_value=13, max_value=60, step=1)
    ventes = c4.number_input("Ventes par CAI × pays × mois", value=4000, min_value=500, step=500)
    codes = tables_vers_codes(e_sc, e_zo, e_rd, n_cai=int(n_cai), ventes_mensuelles=float(ventes))
    for p in codes.verifier():
        st.error(p)
    if st.button("🎲 Générer le scénario", type="primary", disabled=bool(codes.verifier())):
        try:
            ss()["scenario"] = banc.generer_scenario(codes, fin=pd.Timestamp(fin), seed=int(seed))
            ss().pop("resultats", None)
            ss().pop("rejeu", None)
        except Exception as e:  # noqa: BLE001
            erreur(e)
    sc = ss().get("scenario")
    if sc is not None:
        st.success(f"Scénario du {sc.fin:%d/%m/%Y}, graine {sc.seed} : {len(sc.cais)} CAI, "
                   f"{int(sc.retours['ITEM_NB'].sum()):,} retours, {int(sc.ventes['QTY'].sum()):,} pneus vendus."
                   .replace(",", " "))
        st.markdown("**Anomalies injectées** (les autres CAI sont des témoins : aucune alerte attendue)")
        cas = sc.cas.assign(ALGORITHMES_ATTENDUS=sc.cas["attendus"].map(", ".join))
        st.dataframe(cas[["CAS", "titre", "CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "ALGORITHMES_ATTENDUS",
                          "mesure", "VALEUR_ATTENDUE"]], width="stretch", hide_index=True)
        for nom in ("cais", "retours", "ventes", "production"):
            with st.expander(f"Table {nom} ({len(getattr(sc, nom)):,} lignes)".replace(",", " ")):
                st.dataframe(getattr(sc, nom).head(2000), width="stretch", hide_index=True)
                st.download_button(f"Télécharger {nom}.csv", getattr(sc, nom).to_csv(index=False, sep=";"),
                                   file_name=f"scenario_{nom}.csv", key=f"dl_{nom}")

# ---------------------------------------------------------------------------- ③ paramètres
with o_params:
    t = tables()
    st.markdown("Copies modifiables de tes tables (rien n'est réécrit). Une ligne sur un CAI fictif (990001…) "
                "ou sur une sculpture / un cluster du scénario s'applique comme dans le run.")
    choix_table = st.radio("Table", ["Paramètres v2 (alert_param_v2)", "Périmètres v2 (alert_scope_v2)",
                                     "Paramètres v1 (BI1_R_ALERT_PARAM)"], horizontal=True)
    sc = ss().get("scenario")
    if choix_table.startswith("Paramètres v2"):
        ss()["p2_edite"] = editer(t.get("parametres_v2"), "ed_p2",
                                  "Vide = réglages par défaut de chaque algorithme (DEFAUTS).")
    elif choix_table.startswith("Périmètres"):
        ss()["scope_edite"] = editer(t.get("perimetres_v2"), "ed_scope",
                                     "Vide = tous les algorithmes tournent partout.")
    else:
        defaut_v1 = t.get("parametres_v1")
        if defaut_v1 is None and sc is not None:
            defaut_v1 = banc.parametres_v1_defaut(sc.codes)
        ss()["p1_edite"] = editer(defaut_v1, "ed_p1", "Sans table : seuil 5 partout (Delta N et CSBO+).")
    if sc is not None:
        st.markdown("**Réglage appliqué à chaque cas** (algorithmes v2) : ligne retenue (PARAM_ID vide = défaut) "
                    "et TOURNE = l'algorithme tourne sur la case d'après la table des périmètres.")
        try:
            st.dataframe(banc.reglages_appliques(sc, vide_en_none(ss().get("p2_edite", t.get("parametres_v2"))),
                                                 vide_en_none(ss().get("scope_edite", t.get("perimetres_v2")))),
                         width="stretch", hide_index=True)
        except Exception as e:  # noqa: BLE001
            erreur(e)


def parametres_courants():
    t = tables()
    p1 = ss().get("p1_edite", t.get("parametres_v1"))
    return (vide_en_none(p1) if p1 is not None else None,
            vide_en_none(ss().get("p2_edite", t.get("parametres_v2"))),
            vide_en_none(ss().get("scope_edite", t.get("perimetres_v2"))))


def afficher_resultats(sc, res: dict, controle: pd.DataFrame, journal: str = "") -> None:
    st.markdown("**Résumé** : cas attendus trouvés et fausses alertes sur les témoins")
    st.dataframe(banc.resume(controle), width="stretch", hide_index=True)
    st.markdown("**Comparaison** : ✅ attendu et trouvé · ❌ attendu, manqué · ● trouvé sans être attendu "
                "(indifférent) · « · » rien · ⚠️ n = fausses alertes sur les témoins")
    st.dataframe(banc.comparaison(controle), width="stretch")
    for a, al in res.items():
        c = controle[controle["ALGORITHME"] == a]
        att = c[c["ATTENDU"] == "alerte"]
        tem = c[c["CAS"] == "TÉMOINS"]["VALEUR"].sum()
        titre = (f"{a} — {int(att['TROUVE'].sum())}/{len(att)} cas attendu(s), "
                 f"{len(al.drop_duplicates(banc.CLE))} case(s) en alerte, {int(tem)} sur des témoins")
        with st.expander(titre):
            st.markdown("Contrôle cas par cas (valeur obtenue / valeur attendue calculée à la main)")
            st.dataframe(c.drop(columns="ALGORITHME"), width="stretch", hide_index=True)
            st.markdown("Tableau complet des alertes")
            st.dataframe(al, width="stretch", hide_index=True)
    if journal:
        with st.expander("Messages des algorithmes"):
            st.code(journal[-20000:])


# ---------------------------------------------------------------------------- ④ calcul
with o_calcul:
    sc = ss().get("scenario")
    if sc is None:
        st.info("Génère d'abord un scénario (onglet ②).")
    else:
        algos = st.multiselect("Algorithmes", list(banc.ALGORITHMES), default=list(banc.ALGORITHMES))
        if st.button("▶️ Lancer", type="primary", disabled=not algos):
            p1, p2, scope = parametres_courants()
            with st.spinner("Calcul des alertes…"):
                try:
                    res, journal = silencieux(banc.lancer, sc, algos, p1, p2, scope)
                    ss()["resultats"] = {"res": res, "journal": journal, "algos": algos,
                                         "controle": banc.evaluer(sc, res)}
                except Exception as e:  # noqa: BLE001
                    erreur(e)
        r = ss().get("resultats")
        if r:
            afficher_resultats(sc, r["res"], r["controle"], r["journal"])

# ---------------------------------------------------------------------------- ⑤ sauvegarde
with o_sauve:
    sc, r = ss().get("scenario"), ss().get("resultats")
    st.markdown("**Enregistrer** le scénario, les paramètres utilisés et les alertes obtenues, pour le rejouer plus "
                "tard avec une nouvelle version des algorithmes. Dossier : `sandbox/scenarios/` (ignoré par Git).")
    if sc is None or not r:
        st.info("Génère un scénario et lance les algorithmes avant d'enregistrer.")
    else:
        c1, c2 = st.columns([2, 3])
        nom = c1.text_input("Nom", value=f"scenario_{sc.fin:%Y%m%d}_graine{sc.seed}")
        commentaire = c2.text_input("Commentaire", value="")
        dossier = SCENARIOS / "".join(ch for ch in nom if ch.isalnum() or ch in "-_ ").strip().replace(" ", "_")
        if dossier.exists():
            st.warning(f"{dossier.name} existe déjà : il sera remplacé.")
        if st.button("💾 Enregistrer", type="primary", disabled=not nom.strip()):
            p1, p2, scope = parametres_courants()
            try:
                banc.enregistrer(sc, r["res"], dossier, p1, p2, scope, commentaire=commentaire)
                st.success(f"Enregistré dans sandbox/scenarios/{dossier.name}")
            except Exception as e:  # noqa: BLE001
                erreur(e)
    st.divider()
    st.markdown("**Rejouer** un scénario enregistré : mêmes données et mêmes paramètres, avec le code actuel ; "
                "écarts avec les alertes enregistrées.")
    existants = sorted([p.name for p in SCENARIOS.iterdir() if (p / "scenario.json").exists()], reverse=True) \
        if SCENARIOS.exists() else []
    if not existants:
        st.caption("Aucun scénario enregistré.")
    else:
        choix = st.selectbox("Scénario", existants)
        info = banc.charger(SCENARIOS / choix)["info"]
        st.caption(f"Enregistré le {info['enregistre_le']} avec qualikpi {info['qualikpi']} ; algorithmes : "
                   f"{', '.join(info['algorithmes'])}. {info.get('commentaire') or ''}")
        c1, c2 = st.columns(2)
        if c1.button("🔁 Rejouer", type="primary"):
            with st.spinner("Rejeu…"):
                try:
                    rej, journal = silencieux(banc.rejouer, SCENARIOS / choix)
                    ss()["rejeu"] = {**rej, "journal": journal, "nom": choix}
                except Exception as e:  # noqa: BLE001
                    erreur(e)
        if c2.button("📂 Charger dans le banc (onglets ② à ④)"):
            s = banc.charger(SCENARIOS / choix)
            ss()["scenario"] = s["scenario"]
            for k, v in (("p1_edite", s["parametres_v1"]), ("p2_edite", s["parametres_v2"]),
                         ("scope_edite", s["perimetres_v2"])):
                if v is not None:
                    ss()[k] = v
            ss().pop("resultats", None)
            st.success("Scénario chargé : relance les algorithmes dans l'onglet ④.")
        rej = ss().get("rejeu")
        if rej and rej.get("nom") == choix:
            e = rej["ecarts"]
            compte = e["ECART"].value_counts()
            if set(compte.index) <= {"identique"}:
                st.success(f"Aucun écart : les {int(compte.get('identique', 0))} alertes enregistrées sont "
                           "retrouvées à l'identique.")
            else:
                st.warning(" · ".join(f"{k} : {v}" for k, v in compte.items()))
            st.dataframe(e[e["ECART"] != "identique"], width="stretch", hide_index=True)
            afficher_resultats(rej["sauvegarde"]["scenario"], rej["resultats"], rej["controle"], rej["journal"])
