"""Données de test dans la base de recette : générer des ventes / production / retours fictifs,
modifier des lignes existantes, et tout annuler si besoin.

Lancement (depuis la racine du projet, venv activé) :
    streamlit run sandbox/app_donnees_test.py

Chaque écriture : aperçu d'abord, case de confirmation, une transaction, une entrée dans
sandbox/journal/ (bouton « Annuler » dans l'onglet Journal). Le cache du banc est vidé après chaque écriture.
"""
from __future__ import annotations

import getpass
import json
import pathlib
import sys
import traceback

import pandas as pd
import streamlit as st

ICI = pathlib.Path(__file__).parent
sys.path.insert(0, str(ICI))

import donnees_test as dtst  # noqa: E402
import oracle  # noqa: E402

st.set_page_config(page_title="Données de test qualikpi", page_icon="🧪", layout="wide")


def _refuser_getpass(*_args, **_kwargs):
    raise RuntimeError("Saisis le mot de passe Oracle dans la barre latérale.")


getpass.getpass = _refuser_getpass


def erreur(exc: Exception) -> None:
    st.error(f"**{type(exc).__name__}** : {exc}")
    with st.expander("Trace complète"):
        st.code(traceback.format_exc())


def bloc_confirmation(cle: str, message: str) -> bool:
    """Case à cocher + bouton : renvoie True seulement si les deux sont activés."""
    ok = st.checkbox(message, key=f"conf_{cle}")
    return st.button("✅ Écrire en base", key=f"btn_{cle}", disabled=not ok, type="primary")


def total_mensuel(df: pd.DataFrame, colonnes: list[str]) -> pd.Series:
    s = df.groupby("YEAR_MONTH")[colonnes].sum().sum(axis=1)
    s.index = pd.to_datetime(s.index.astype(str), format="%Y%m")
    return s


# ============================================================================ barre latérale
with st.sidebar:
    st.header("Connexion")
    st.caption(f"Schéma : **{oracle.SCHEMA}** — utilisateur : **{oracle.USER}**")
    mdp = st.text_input("Mot de passe Oracle", type="password")
    if mdp:
        oracle._password = mdp
    st.divider()
    st.markdown("**Rappel** : toutes les écritures sont journalisées et annulables (onglet Journal). "
                "Le cache du banc de débogage est vidé après chaque écriture.")

st.title("🧪 Données de test — base de recette")
if not mdp:
    st.info("Saisis le mot de passe Oracle dans la barre latérale pour commencer.")
    st.stop()

o_vol, o_ret, o_mod, o_jou, o_str = st.tabs(
    ["📦 Ventes / production", "↩️ Retours", "✏️ Modifier des lignes", "📜 Journal", "🔎 Structure des tables"])

# ============================================================================ volumes
with o_vol:
    st.subheader("Générer des ventes ou de la production fictives")
    c1, c2, c3 = st.columns(3)
    type_ = c1.radio("Table", ["production", "ventes"], horizontal=True)
    cai_v = c2.text_input("CAI", "753125", key="cai_v")
    cles_txt = c3.text_input("Usines (production) ou pays (ventes), avec poids",
                             "CLB:2, GRV:1" if type_ == "production" else "400:3, 042:1",
                             help="Format code:poids, séparés par des virgules. Sans poids = parts égales.")
    c1, c2, c3, c4 = st.columns(4)
    ym_debut = c1.number_input("Mois de début (AAAAMM)", value=202201, step=1, format="%d")
    ym_fin = c2.number_input("Mois de fin (AAAAMM)", value=202412, step=1, format="%d")
    volume = c3.number_input("Volume mensuel total du CAI", value=10000, step=1000, min_value=0)
    seed_v = c4.number_input("Graine aléatoire", value=0, step=1, key="seed_v",
                             help="Même graine = mêmes données : utile pour rejouer un test.")
    c1, c2, c3 = st.columns(3)
    tendance = c1.number_input("Tendance (% par an)", value=0.0, step=5.0)
    saison = c2.number_input("Saisonnalité (amplitude %, pic en juin)", value=0.0, step=5.0)
    bruit = c3.number_input("Bruit aléatoire (% du volume)", value=10.0, step=1.0, min_value=0.0)
    colonnes_qte = dtst.COLONNES_PRODUCTION if type_ == "production" else dtst.COLONNES_VENTES
    st.caption("Répartition du volume entre les colonnes de quantité (parts relatives) :")
    cols = st.columns(len(colonnes_qte))
    repartition = {c: col.number_input(c, value=1.0 if i == 0 else 0.0, step=0.1, min_value=0.0, key=f"rep_{c}")
                   for i, (c, col) in enumerate(zip(colonnes_qte, cols))}
    ignorer = st.checkbox("Ne pas créer les mois déjà présents en base pour ce CAI et ce code", value=True)

    if st.button("👁️ Prévisualiser", key="prev_v"):
        try:
            lignes = dtst.generer_volumes(type_, cai_v.strip(), dtst.lire_poids(cles_txt), int(ym_debut), int(ym_fin),
                                          volume, tendance, saison, bruit, repartition, int(seed_v))
            existantes = dtst.lignes_existantes(type_, cai_v.strip())
            cle = "COUNTRY_C" if type_ == "ventes" else "PLANT_C"
            if not existantes.empty:
                deja = lignes.merge(existantes[[cle, "YEAR_MONTH"]], on=[cle, "YEAR_MONTH"], how="left", indicator=True)
                conflits = int((deja["_merge"] == "both").sum())
                if ignorer:
                    lignes = deja[deja["_merge"] == "left_only"].drop(columns="_merge").reset_index(drop=True)
            else:
                conflits = 0
            st.session_state.vol = {"type": type_, "lignes": lignes, "conflits": conflits,
                                    "existantes": existantes, "ignorer": ignorer}
        except Exception as exc:  # noqa: BLE001
            erreur(exc)

    if "vol" in st.session_state and st.session_state.vol["type"] == type_:
        v = st.session_state.vol
        lignes = v["lignes"]
        st.markdown(f"**{len(lignes)} lignes à insérer** dans `{dtst.nom_complet(type_)}` "
                    f"— quantité totale : **{lignes[colonnes_qte].sum().sum():,.0f}**".replace(",", " "))
        if v["conflits"]:
            msg = f"{v['conflits']} mois existent déjà en base pour ce CAI et ce code"
            st.warning(msg + (" : ils sont ignorés." if v["ignorer"] else " : ils seront ajoutés en double !"))
        c1, c2 = st.columns([2, 3])
        c1.dataframe(lignes, height=320, width="stretch")
        if not lignes.empty:
            c2.bar_chart(total_mensuel(lignes, colonnes_qte), height=320)
        with st.expander(f"Lignes déjà en base pour ce CAI ({len(v['existantes'])})"):
            st.dataframe(v["existantes"], width="stretch")
        if not lignes.empty and bloc_confirmation(
                "vol", f"Je confirme l'insertion de {len(lignes)} lignes dans {dtst.nom_complet(type_)}"):
            try:
                f = dtst.inserer(type_, lignes, f"{type_} fictives CAI {cai_v} {ym_debut}-{ym_fin}")
                st.success(f"Insertion faite ✅ — journal : {f.name}")
                st.session_state.prod_generee = lignes if type_ == "production" else st.session_state.get("prod_generee")
                del st.session_state["vol"]
            except Exception as exc:  # noqa: BLE001
                erreur(exc)

# ============================================================================ retours
with o_ret:
    st.subheader("Générer des retours fictifs")
    st.caption("Chaque retour est une copie d'un vrai retour « modèle » (du même CAI si possible), dont on "
               "remplace : CAI, dates, mois et usine de fabrication, pays, cause, âge, ITEM_NB = 1. "
               "Les colonnes de clé (identifiants) reçoivent des valeurs neuves.")
    c1, c2, c3 = st.columns(3)
    cai_r = c1.text_input("CAI", "753125", key="cai_r")
    mode = c2.radio("Quantité", ["Nombre de retours", "ppm cible (sur la production)"], horizontal=True)
    if mode.startswith("Nombre"):
        n_ret = c3.number_input("Nombre de retours", value=50, step=10, min_value=1)
        ppm = None
    else:
        ppm = c3.number_input("ppm cible", value=500.0, step=50.0, min_value=0.0)
        n_ret = None
    c1, c2, c3 = st.columns(3)
    pays_txt = c1.text_input("Pays, avec poids", "400:3, 042:1", key="pays_r")
    causes_txt = c2.text_input("Causes (CTH_MAIN_TECH_LEVEL_C), avec poids", "5C2:2, XXX:1")
    seed_r = c3.number_input("Graine aléatoire", value=0, step=1, key="seed_r")
    c1, c2, c3 = st.columns(3)
    delai = c1.number_input("Délai moyen fabrication → retour (mois)", value=12.0, step=1.0, min_value=0.5)
    forme = c2.number_input("Forme de la loi de Weibull", value=1.5, step=0.1, min_value=0.3,
                            help="< 1 : retours précoces (défauts de jeunesse) ; > 1 : retours d'usure.")
    autres = c3.text_area("Autres colonnes imposées (JSON)", '{"EXAM_TYPE_C": "A"}', height=80)

    if st.button("👁️ Prévisualiser", key="prev_r"):
        try:
            production = dtst.production_du_cai(cai_r.strip())
            if production.empty:
                st.warning("Aucune production en base pour ce CAI : génère-la d'abord (onglet précédent).")
            else:
                n = n_ret if n_ret else max(1, int(round(ppm * production["QT"].sum() / 1e6)))
                lignes = dtst.generer_retours(cai_r.strip(), int(n), production, dtst.lire_poids(pays_txt),
                                              dtst.lire_poids(causes_txt), delai, forme,
                                              autres_colonnes=json.loads(autres or "{}"), seed=int(seed_r))
                modele = dtst.retour_modele(cai_r.strip())
                meta = dtst.metadonnees("retours")
                st.session_state.ret = {"lignes": lignes, "modele": modele, "meta": meta,
                                        "production": production}
        except Exception as exc:  # noqa: BLE001
            erreur(exc)

    if "ret" in st.session_state:
        r = st.session_state.ret
        lignes, prod = r["lignes"], r["production"]
        ppm_obtenu = len(lignes) / prod["QT"].sum() * 1e6
        st.markdown(f"**{len(lignes)} retours à insérer** dans `{dtst.nom_complet('retours')}` — production "
                    f"du CAI : {prod['QT'].sum():,.0f} → **{ppm_obtenu:,.0f} ppm** ajoutés".replace(",", " "))
        conflit = set(r["meta"]["cle_partition"]) & set(lignes.columns)
        if conflit:
            st.warning(f"Les colonnes {sorted(conflit)} forment la clé de partition : selon leurs valeurs, "
                       "des retours peuvent atterrir hors de VALUE_OTHERS (le nombre visible sera indiqué).")
        c1, c2 = st.columns(2)
        c1.markdown("**Retours générés**")
        c1.dataframe(lignes, height=300, width="stretch")
        mensuel = lignes.groupby(pd.to_datetime(lignes["RETURN_DT"]).dt.to_period("M")).size()
        mensuel.index = mensuel.index.to_timestamp()
        c2.markdown("**Retours par mois de retour**")
        c2.bar_chart(mensuel, height=300)
        with st.expander("Retour modèle (les colonnes non générées seront copiées de cette ligne)"):
            st.dataframe(r["modele"].T.rename(columns={0: "valeur"}), width="stretch", height=400)
        if bloc_confirmation("ret", f"Je confirme l'insertion de {len(lignes)} retours"):
            try:
                f = dtst.inserer("retours", lignes, f"retours fictifs CAI {cai_r} ({len(lignes)})")
                entree = next(e for e in dtst.lire_journal() if e["fichier"] == f.name)
                st.success(f"Insertion faite ✅ — {entree['visibles']}/{len(lignes)} visibles dans la partition "
                           f"— journal : {f.name}")
                del st.session_state["ret"]
            except Exception as exc:  # noqa: BLE001
                erreur(exc)

# ============================================================================ modifier
with o_mod:
    st.subheader("Modifier des lignes existantes (UPDATE)")
    st.caption("Écris la condition et les affectations en SQL. Les anciennes valeurs sont sauvegardées "
               "dans le journal avant l'UPDATE : l'opération est annulable.")
    table_m = st.selectbox("Table", list(dtst.TABLES), format_func=lambda t: dtst.nom_complet(t))
    where = st.text_area("WHERE", "TRIM(CAI) = '753125' AND MANUFACT_YEAR_MONTH >= 202301", height=90)
    set_txt = st.text_area("SET (une affectation par ligne : COLONNE = expression SQL)",
                           "CTH_MAIN_TECH_LEVEL_C = 'ZZZ'", height=90)
    description_m = st.text_input("Description (pour le journal)", "test changement de cause")

    if st.button("👁️ Prévisualiser", key="prev_m"):
        try:
            avant, aff = dtst.apercu_modification(table_m, where, set_txt)
            st.session_state.mod = {"table": table_m, "where": where, "set": set_txt, "avant": avant}
        except Exception as exc:  # noqa: BLE001
            erreur(exc)

    if "mod" in st.session_state:
        m = st.session_state.mod
        if (m["table"], m["where"], m["set"]) != (table_m, where, set_txt):
            st.info("Les champs ont changé depuis l'aperçu : clique à nouveau sur Prévisualiser.")
        else:
            st.markdown(f"**{len(m['avant'])} ligne(s) seront modifiées** (colonnes actuelles et NOUVEAU_…) :")
            st.dataframe(m["avant"].drop(columns="ROWID_"), height=300, width="stretch")
            if not m["avant"].empty and bloc_confirmation(
                    "mod", f"Je confirme la modification de {len(m['avant'])} ligne(s) de {dtst.nom_complet(table_m)}"):
                try:
                    f = dtst.appliquer_modification(table_m, where, set_txt, description_m)
                    st.success(f"Modification faite ✅ — journal : {f.name}")
                    del st.session_state["mod"]
                except Exception as exc:  # noqa: BLE001
                    erreur(exc)

# ============================================================================ journal
with o_jou:
    st.subheader("Journal des écritures")
    entrees = dtst.lire_journal()
    if not entrees:
        st.info("Aucune écriture pour l'instant.")
    for e in entrees:
        n = len(e["rowids"]) if e["action"] == "insertion" else len(e["anciennes_valeurs"])
        etat = "↩️ annulée" if e["annule"] else "✅ active"
        titre = (f"{e['date']:%d/%m %H:%M} — {e['action']} — {dtst.TABLES[e['table']]['nom']} — "
                 f"{n} ligne(s) — {e['description']} — {etat}")
        with st.expander(titre):
            if e["action"] == "modification":
                st.code(f"WHERE {e['where']}\nSET   {e['set']}", language="sql")
            elif e.get("visibles") is not None:
                st.caption(f"{e['visibles']}/{n} ligne(s) visibles dans la partition lue par le banc.")
            st.dataframe(e["apercu"], width="stretch", height=250)
            if not e["annule"] and bloc_confirmation(f"ann_{e['fichier']}", "Je confirme l'annulation"):
                try:
                    k = dtst.annuler(e["fichier"])
                    st.success(f"Annulation faite ✅ ({k} ligne(s))")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    erreur(exc)

# ============================================================================ structure
with o_str:
    st.subheader("Structure des tables")
    table_s = st.selectbox("Table", list(dtst.TABLES), format_func=lambda t: dtst.nom_complet(t), key="tab_s")
    if st.button("Lire la structure"):
        try:
            meta = dtst.metadonnees(table_s)
            st.markdown("**Clé de partition** : " + (", ".join(meta["cle_partition"]) or "aucune"))
            st.markdown("**Clés primaire / uniques** (colonnes qui reçoivent des valeurs neuves à la copie d'un retour) :")
            st.dataframe(meta["cles"], width="stretch")
            st.markdown("**Colonnes**")
            st.dataframe(meta["colonnes"], width="stretch", height=500)
        except Exception as exc:  # noqa: BLE001
            erreur(exc)