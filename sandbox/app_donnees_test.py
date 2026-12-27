"""Données de test dans la base de recette : générer des ventes / production / retours fictifs,
modifier des lignes existantes, et tout annuler si besoin.

Lancement (depuis la racine du projet, venv activé) :
    streamlit run sandbox/app_donnees_test.py

Chaque écriture : aperçu d'abord, case de confirmation, une transaction, une entrée dans
sandbox/journal/ (bouton « Annuler » dans l'onglet Journal). Le cache du banc est vidé après chaque écriture.

Aussi disponible dans l'appli globale (banc + données de test) : streamlit run sandbox/app.py
"""
from __future__ import annotations

import getpass
import os
import pathlib
import sys
import traceback

import pandas as pd
import streamlit as st

ICI = pathlib.Path(__file__).parent
sys.path.insert(0, str(ICI))

import donnees_test as dtst  # noqa: E402
import exploration as expl  # noqa: E402
import oracle  # noqa: E402

#: lancé depuis sandbox/app.py : la config de page et le mot de passe sont gérés là-bas
APPLI_GLOBALE = os.environ.get("QUALIKPI_APPLI_GLOBALE") == "1"
if not APPLI_GLOBALE:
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


FORMAT_POIDS = ("Format : code:poids, séparés par des virgules. Ex. 001:1, 400:2, 700:3 → 001 = 1/6, "
                "400 = 2/6, 700 = 3/6. Sans poids (001, 400) = parts égales.")


def apercu_poids(texte: str) -> None:
    """Affiche sous le champ ce que l'appli a compris (codes et pourcentages)."""
    try:
        st.caption("→ " + dtst.decrire_poids(dtst.lire_poids(texte)))
    except Exception as exc:  # noqa: BLE001
        st.caption(f"⚠️ {exc}")


def barre(titre: str):
    """Barre de progression Streamlit ; renvoie la fonction progression(fait, total, texte) à passer au module."""
    import time

    zone = st.progress(0.0, text=titre)
    debut = time.time()

    def maj(fait: int, total: int, texte: str) -> None:
        part = fait / total if total else 1.0
        ecoule = time.time() - debut
        reste = f" — reste ~{ecoule / part - ecoule:,.0f} s".replace(",", " ") if 0.02 < part < 1 else ""
        zone.progress(min(part, 1.0), text=f"{texte} : {fait:,} / {total:,}{reste}".replace(",", " "))

    return maj


def choisir_cible(cle: str) -> list[str]:
    """Cible de la génération : un ou plusieurs CAI, ou tous les CAI d'une ou plusieurs sculptures."""
    c1, c2 = st.columns([1, 3])
    mode = c1.radio("Cible", ["CAI", "Sculpture(s)"], horizontal=True, key=f"mode_{cle}",
                    help="Sculpture(s) : tous les CAI de la sculpture (référentiel BI1_R_CAI) reçoivent des données.")
    if mode == "CAI":
        texte = c2.text_input("CAI — un ou plusieurs (séparés par , ; ou espace)", "753125", key=f"cai_{cle}")
        cais = dtst.lire_liste(texte)
    else:
        texte = c2.text_input("Sculpture(s) — SCULPTURE_C, une ou plusieurs", "", key=f"sculpt_{cle}")
        sculptures = dtst.lire_liste(texte)
        cle_cache = f"sculpt_cache_{','.join(sculptures)}"
        if sculptures and cle_cache not in st.session_state:
            try:
                st.session_state[cle_cache] = dtst.cais_des_sculptures(sculptures)
            except Exception as exc:  # noqa: BLE001
                erreur(exc)
                return []
        ref = st.session_state.get(cle_cache, pd.DataFrame(columns=["CAI", "SCULPTURE_C"]))
        cais = ref["CAI"].astype(str).tolist()
        absentes = [x for x in sculptures if x not in set(ref["SCULPTURE_C"].astype(str))]
        if absentes:
            st.warning(f"Sculpture(s) sans CAI dans BI1_R_CAI : {', '.join(absentes)}")
    if cais:
        apercu = ", ".join(cais[:15]) + (f"… (+{len(cais) - 15})" if len(cais) > 15 else "")
        st.caption(f"→ **{len(cais)} CAI** : {apercu}")
    return cais


def total_mensuel(df: pd.DataFrame, colonnes: list[str]) -> pd.Series:
    s = df.groupby("YEAR_MONTH")[colonnes].sum().sum(axis=1)
    s.index = pd.to_datetime(s.index.astype(str), format="%Y%m")
    return s


# ============================================================================ barre latérale
with st.sidebar:
    if APPLI_GLOBALE:
        mdp = oracle._password
    else:
        st.header("Connexion")
        st.caption(f"Schéma : **{oracle.SCHEMA}** — utilisateur : **{oracle.USER}**")
        mdp = st.text_input("Mot de passe Oracle", type="password")
        if mdp:
            oracle._password = mdp
        st.divider()
    st.markdown("**Rappel** : toutes les écritures sont journalisées et annulables (onglet Journal). "
                "Le banc de débogage recharge ses données après chaque écriture.")

st.title("🧪 Données de test — base de recette")
if not mdp:
    st.info("Saisis le mot de passe Oracle dans la barre latérale pour commencer.")
    st.stop()

o_vol, o_ret, o_mod, o_jou, o_str, o_exp = st.tabs(
    ["📦 Ventes / production", "↩️ Retours", "✏️ Modifier des lignes", "📜 Journal", "🔎 Structure des tables",
     "📊 Explorer"])

# ============================================================================ volumes
with o_vol:
    st.subheader("Générer des ventes ou de la production fictives")
    cais_v = choisir_cible("v")
    c1, c2 = st.columns([1, 2])
    type_ = c1.radio("Table", ["production", "ventes"], horizontal=True)
    with c2:
        cles_txt = st.text_input("Usines (production) ou pays (ventes), avec poids",
                                 "CLB:2, GRV:1" if type_ == "production" else "400:3, 042:1", help=FORMAT_POIDS)
        apercu_poids(cles_txt)
    c1, c2, c3, c4, c5 = st.columns(5)
    ym_debut = c1.number_input("Mois de début (AAAAMM)", value=202201, step=1, format="%d")
    ym_fin = c2.number_input("Mois de fin (AAAAMM)", value=202412, step=1, format="%d")
    volume = c3.number_input("Volume mensuel par CAI", value=10000, step=1000, min_value=0)
    ecart_v = c4.number_input("Écart de volume entre CAI (%)", value=30.0 if len(cais_v) > 1 else 0.0,
                              step=10.0, min_value=0.0, key="ecart_v",
                              help="0 : tous les CAI ont le même volume. 30 : la plupart entre ×0,7 et ×1,3. "
                                   "Utile pour la loi L (bulles de tailles différentes).")
    seed_v = c5.number_input("Graine aléatoire", value=0, step=1, key="seed_v",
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
    ignorer = st.checkbox("Ne pas créer les mois déjà présents en base pour ces CAI et ces codes", value=True)

    if st.button("👁️ Prévisualiser", key="prev_v", disabled=not cais_v):
        try:
            lignes = dtst.generer_volumes_cais(type_, cais_v, dtst.lire_poids(cles_txt), int(ym_debut), int(ym_fin),
                                               volume, tendance, saison, bruit, repartition, int(seed_v), ecart_v)
            existantes = dtst.lignes_existantes(type_, cais_v)
            cle = "COUNTRY_C" if type_ == "ventes" else "PLANT_C"
            if not existantes.empty:
                existantes["CAI"] = existantes["CAI"].astype(str)
                deja = lignes.merge(existantes[["CAI", cle, "YEAR_MONTH"]].drop_duplicates(),
                                    on=["CAI", cle, "YEAR_MONTH"], how="left", indicator=True)
                conflits = int((deja["_merge"] == "both").sum())
                if ignorer:
                    lignes = deja[deja["_merge"] == "left_only"].drop(columns="_merge").reset_index(drop=True)
            else:
                conflits = 0
            st.session_state.vol = {"type": type_, "lignes": lignes, "conflits": conflits,
                                    "existantes": existantes, "ignorer": ignorer, "cais": cais_v}
        except Exception as exc:  # noqa: BLE001
            erreur(exc)

    if "vol" in st.session_state and st.session_state.vol["type"] == type_:
        v = st.session_state.vol
        lignes = v["lignes"]
        st.markdown(f"**{len(lignes)} lignes à insérer** dans `{dtst.nom_complet(type_)}` "
                    f"— quantité totale : **{lignes[colonnes_qte].sum().sum():,.0f}**".replace(",", " "))
        if v["conflits"]:
            msg = f"{v['conflits']} mois existent déjà en base pour ces CAI et ces codes"
            st.warning(msg + (" : ils sont ignorés." if v["ignorer"] else " : ils seront ajoutés en double !"))
        if not lignes.empty and lignes["CAI"].nunique() > 1:
            par_cai = lignes.groupby("CAI")[colonnes_qte].sum().sum(axis=1).rename("quantité").to_frame()
            st.markdown(f"**Volume par CAI** ({len(par_cai)} CAI)")
            st.dataframe(par_cai.T, width="stretch")
        c1, c2 = st.columns([2, 3])
        c1.dataframe(lignes, height=320, width="stretch")
        if not lignes.empty:
            c2.bar_chart(total_mensuel(lignes, colonnes_qte), height=320)
        with st.expander(f"Lignes déjà en base pour ces CAI ({len(v['existantes'])})"):
            st.dataframe(v["existantes"], width="stretch")
        if not lignes.empty and bloc_confirmation(
                "vol", f"Je confirme l'insertion de {len(lignes)} lignes dans {dtst.nom_complet(type_)}"):
            try:
                cible = v["cais"][0] if len(v["cais"]) == 1 else f"{len(v['cais'])} CAI ({', '.join(v['cais'][:5])}…)"
                f = dtst.inserer(type_, lignes, f"{type_} fictives {cible} {ym_debut}-{ym_fin}",
                                 progression=barre("Insertion"))
                st.success(f"Insertion faite ✅ — journal : {f.name}")
                st.session_state.prod_generee = lignes if type_ == "production" else st.session_state.get("prod_generee")
                del st.session_state["vol"]
            except Exception as exc:  # noqa: BLE001
                erreur(exc)

# ============================================================================ retours
with o_ret:
    st.subheader("Générer des retours fictifs")
    st.caption("Chaque retour est une copie d'un vrai retour « modèle » (du même CAI si possible), dont on "
               "remplace : CAI, dates de retour et de fabrication, usine, pays, cause, âges, ITEM_NB = 1, et toutes "
               "les colonnes de date dérivées (semaine, trimestre, année… de fabrication et de retour). "
               "Le mois de fabrication est tiré selon la production du CAI. "
               "Les colonnes de clé (identifiants) reçoivent des valeurs neuves.")
    cais_r = choisir_cible("r")
    c1, c2, c3 = st.columns(3)
    mode = c1.radio("Quantité", ["Nombre de retours par CAI", "ppm cible par CAI (sur la production)"],
                    horizontal=True)
    if mode.startswith("Nombre"):
        n_ret = c2.number_input("Nombre de retours par CAI", value=50, step=10, min_value=1)
        ppm = None
    else:
        ppm = c2.number_input("ppm cible par CAI", value=500.0, step=50.0, min_value=0.0)
        n_ret = None
    ecart_r = c3.number_input("Écart entre CAI (%)", value=30.0 if len(cais_r) > 1 else 0.0, step=10.0,
                              min_value=0.0, key="ecart_r",
                              help="0 : même quantité (ou même ppm) pour tous les CAI. 30 : la plupart entre "
                                   "×0,7 et ×1,3. Donne des CAI différents, utile pour la loi L et le funnel.")
    derive = {}
    if len(cais_r) > 1:
        c1, c2 = st.columns([3, 1])
        en_derive = c1.multiselect("CAI en dérive (optionnel)", cais_r, key="derive_r",
                                   help="Ces CAI reçoivent nettement plus de retours que les autres : ils doivent "
                                        "ressortir dans la loi L, le funnel, la comparaison TEV…")
        facteur = c2.number_input("Facteur de dérive", value=4.0, step=0.5, min_value=1.0, key="facteur_r")
        derive = {c: facteur for c in en_derive}
    c1, c2, c3 = st.columns(3)
    with c1:
        pays_txt = st.text_input("Pays (COUNTRY_C), avec poids", "001:1, 400:2, 700:3, 042:4", key="pays_r",
                                 help=FORMAT_POIDS)
        apercu_poids(pays_txt)
    with c2:
        causes_txt = st.text_input("Causes (CTH_MAIN_TECH_LEVEL_C), avec poids",
                                   "101:1, 113:2, 115:3, 682:4, 243:5, 148:6, E70:7", help=FORMAT_POIDS)
        apercu_poids(causes_txt)
    with c3:
        seed_r = st.number_input("Graine aléatoire", value=0, step=1, key="seed_r")
        exacte = st.checkbox("Répartition exacte", value=True,
                             help="Cochée : les effectifs respectent exactement les poids (10 % de 500 = 50 "
                                  "retours). Décochée : tirage au hasard selon les poids (effectifs approchés).")
    c1, c2 = st.columns(2)
    delai = c1.number_input("Délai moyen fabrication → retour (mois)", value=12.0, step=1.0, min_value=0.5)
    forme = c2.number_input("Forme de la loi de Weibull", value=1.5, step=0.1, min_value=0.3,
                            help="< 1 : retours précoces (défauts de jeunesse) ; > 1 : retours d'usure.")

    # ------------------------------------------------------------ autres colonnes, au choix
    st.markdown("#### Autres colonnes du retour")
    st.caption("Choisis n'importe quelles colonnes de la table des retours et décris leurs valeurs. "
               "Les colonnes non choisies sont copiées du retour modèle.")
    if "meta_retours" not in st.session_state:
        try:
            st.session_state.meta_retours = dtst.metadonnees("retours")
        except Exception as exc:  # noqa: BLE001
            erreur(exc)
            st.stop()
    meta_r = st.session_state.meta_retours
    infos_cols = meta_r["colonnes"].set_index("COLUMN_NAME")
    cles_pk = set(meta_r["cles"]["COLUMN_NAME"]) if not meta_r["cles"].empty else set()
    choisissables = [c for c in infos_cols.index if c not in dtst.COLONNES_GEREES and c not in cles_pk]

    def _libelle_col(c: str) -> str:
        i = infos_cols.loc[c]
        taille = f"({int(i['DATA_LENGTH'])})" if i["DATA_TYPE"] == "VARCHAR2" else ""
        return f"{c}  ·  {i['DATA_TYPE']}{taille}{'  · obligatoire' if i['NULLABLE'] == 'N' else ''}"

    colonnes_choisies = st.multiselect("Colonnes à simuler", choisissables, default=[c for c in ["EXAM_TYPE_C"]
                                       if c in choisissables], format_func=_libelle_col)
    if cles_pk:
        st.caption(f"Colonnes de clé, générées automatiquement (non modifiables ici) : {', '.join(sorted(cles_pk))}.")

    EXEMPLES = {"NUMBER": "1:3, 2:1   ou   10..100   ou   0.5..2.5",
                "DATE": "2024-01-15:1, 2024-06-30:3   ou   2024-01-01..2024-12-31",
                "VARCHAR2": "A:3, B:1   ou   0, H, W, G   (NULL = vide)"}
    specs, erreurs_specs = {}, []
    for col in colonnes_choisies:
        info = infos_cols.loc[col]
        type_col = str(info["DATA_TYPE"])
        longueur = int(info["DATA_LENGTH"]) if type_col == "VARCHAR2" else None
        exemple = EXEMPLES.get("DATE" if type_col.startswith("TIMESTAMP") else type_col, EXEMPLES["VARCHAR2"])
        c1, c2, c3 = st.columns([2, 4, 2])
        taille = f"({longueur})" if longueur else ""
        obligatoire = "  \nobligatoire" if info["NULLABLE"] == "N" else ""
        c1.markdown(f"**{col}**  \n`{type_col}{taille}`{obligatoire}")
        with c2:
            texte = st.text_input(f"Valeurs de {col}", key=f"spec_{col}", placeholder=exemple,
                                  label_visibility="collapsed", help=f"Exemples : {exemple}")
            if texte.strip():
                try:
                    spec = dtst.lire_specification(texte, type_col, longueur, col)
                    if info["NULLABLE"] == "N" and spec["type"] == "valeurs" and None in spec["valeurs"]:
                        raise ValueError(f"{col} est obligatoire : NULL (vide) est interdit.")
                    specs[col] = spec
                    st.caption("→ " + dtst.decrire_specification(spec))
                except ValueError as exc:
                    erreurs_specs.append(str(exc))
                    st.caption(f"⚠️ {exc}")
            else:
                st.caption(f"Exemples : {exemple}")
        with c3:
            if st.button("Valeurs existantes", key=f"vx_{col}"):
                try:
                    st.session_state[f"vxdata_{col}"] = (dtst.valeurs_existantes(col, cais_r[0] if cais_r else None),
                                                          dtst.valeurs_existantes(col))
                except Exception as exc:  # noqa: BLE001
                    erreur(exc)
        if f"vxdata_{col}" in st.session_state:
            du_cai, tout = st.session_state[f"vxdata_{col}"]
            with st.expander(f"Valeurs existantes de {col}", expanded=True):
                e1, e2 = st.columns(2)
                e1.caption(f"Pour le CAI {cais_r[0] if cais_r else '—'}")
                e1.dataframe(du_cai, width="stretch", hide_index=True)
                e2.caption("Toute la partition (15 plus fréquentes)")
                e2.dataframe(tout, width="stretch", hide_index=True)
    manquantes = [c for c in colonnes_choisies if c not in specs and not any(c in e for e in erreurs_specs)]
    if manquantes:
        st.info(f"Sans valeur saisie, ces colonnes seront copiées du modèle : {', '.join(manquantes)}.")

    if st.button("👁️ Prévisualiser", key="prev_r", disabled=bool(erreurs_specs) or not cais_r):
        try:
            production = dtst.production_du_cai(cais_r)
            production["CAI"] = production["CAI"].astype(str)
            lignes, resume = dtst.generer_retours_cais(
                cais_r, production, dtst.lire_poids(pays_txt), dtst.lire_poids(causes_txt),
                n_par_cai=int(n_ret) if n_ret else None, ppm=ppm, ecart_cai_pct=ecart_r, derive=derive,
                delai_moyen_mois=delai, forme_weibull=forme, autres_colonnes=specs,
                repartition_exacte=exacte, seed=int(seed_r), progression=barre("Génération des retours"))
            if lignes.empty:
                st.warning("Aucun retour généré : aucun de ces CAI n'a de production en base. Génère-la d'abord "
                           "(onglet Ventes / production).")
                st.dataframe(resume, width="stretch", hide_index=True)
            else:
                meta = dtst.metadonnees("retours")
                lignes = dtst.completer_dates(lignes, meta, deja_fournies=set(specs))
                modele = dtst.retour_modele(cais_r[0])
                st.session_state.ret = {"lignes": lignes, "modele": modele, "meta": meta, "resume": resume,
                                        "specs": specs, "cais": cais_r,
                                        "dates": dtst.colonnes_dates_derivees(meta)}
        except Exception as exc:  # noqa: BLE001
            erreur(exc)

    if "ret" in st.session_state:
        r = st.session_state.ret
        lignes, resume = r["lignes"], r["resume"]
        st.markdown(f"**{len(lignes)} retours à insérer** dans `{dtst.nom_complet('retours')}` pour "
                    f"{(resume['retours'] > 0).sum()} CAI".replace(",", " "))
        st.markdown("**Par CAI** (ppm ajoutés = retours générés ÷ production du CAI) :")
        st.dataframe(resume.style.format({"production": "{:,.0f}", "ppm": "{:,.0f}"}, na_rep="—"),
                     width="stretch", hide_index=True)
        sans_prod = resume.loc[resume["production"] == 0, "CAI"].tolist()
        if sans_prod:
            st.warning(f"{len(sans_prod)} CAI sans production, donc sans retours : {', '.join(sans_prod[:10])}"
                       f"{'…' if len(sans_prod) > 10 else ''}. Génère d'abord leur production.")
        d = r["dates"]
        st.caption("Dates recalculées pour chaque retour : RETURN_DT, VERIFICATION_DT, MANUFACT_YEAR_MONTH"
                   + (", " + ", ".join(d["recalculees"]) if d["recalculees"] else "") + ".")
        if d["copiees"]:
            st.info("Colonnes MANUFACT_… / RETURN_… non reconnues, copiées du modèle (choisis-les dans « Autres "
                    f"colonnes » pour les simuler) : {', '.join(d['copiees'])}.")
        conflit = set(r["meta"]["cle_partition"]) & set(lignes.columns)
        if conflit:
            st.warning(f"Les colonnes {sorted(conflit)} forment la clé de partition : selon leurs valeurs, "
                       "des retours peuvent atterrir hors de VALUE_OTHERS (le nombre visible sera indiqué).")
        repart = ["MANUFACT_PLANT_C", "COUNTRY_C", "CTH_MAIN_TECH_LEVEL_C", *r["specs"]]
        st.markdown("**Répartition obtenue** :")
        for debut in range(0, len(repart), 4):
            cols_rep = st.columns(4)
            for col_ui, c in zip(cols_rep, repart[debut:debut + 4]):
                spec = r["specs"].get(c)
                if spec and spec["type"] == "plage":
                    serie = pd.Series(lignes[c].tolist())
                    col_ui.markdown(f"**{c}**")
                    col_ui.dataframe(serie.describe().rename("valeur").to_frame(), width="stretch")
                else:
                    col_ui.dataframe(lignes[c].astype(str).replace("None", "(vide)").value_counts()
                                     .rename("retours").to_frame(), width="stretch")
        c1, c2 = st.columns(2)
        c1.markdown("**Retours générés**")
        c1.dataframe(lignes, height=300, width="stretch")
        mensuel = lignes.groupby(pd.to_datetime(lignes["RETURN_DT"]).dt.to_period("M")).size()
        mensuel.index = mensuel.index.to_timestamp()
        c2.markdown("**Retours par mois de retour**")
        c2.bar_chart(mensuel, height=300)
        with st.expander(f"Retour modèle du CAI {r['cais'][0]} (chaque CAI a le sien : un de ses vrais retours "
                         "si possible ; les colonnes non générées en sont copiées)"):
            st.dataframe(r["modele"].T.rename(columns={0: "valeur"}), width="stretch", height=400)
        if bloc_confirmation("ret", f"Je confirme l'insertion de {len(lignes)} retours"):
            try:
                cible = r["cais"][0] if len(r["cais"]) == 1 else f"{len(r['cais'])} CAI ({', '.join(r['cais'][:5])}…)"
                f = dtst.inserer("retours", lignes, f"retours fictifs {cible} ({len(lignes)})",
                                 progression=barre("Insertion des retours"))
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
                    f = dtst.appliquer_modification(table_m, where, set_txt, description_m,
                                                    progression=barre("Modification"))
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
                    k = dtst.annuler(e["fichier"], progression=barre("Annulation"))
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

# ============================================================================ explorer
def _mois(texte: str):
    """'2023-01' ou '202301' -> date du 1er du mois ; vide -> None."""
    t = texte.strip().replace("-", "").replace("/", "")
    if not t:
        return None
    if len(t) != 6 or not t.isdigit() or not 1 <= int(t[4:]) <= 12:
        raise ValueError(f"Mois invalide : {texte} (attendu AAAA-MM)")
    return pd.Timestamp(year=int(t[:4]), month=int(t[4:]), day=1).date()


def _fmt(x) -> str:
    return "—" if x is None or pd.isna(x) else f"{x:,.0f}".replace(",", " ")


with o_exp:
    st.subheader("Explorer les données en base")
    st.caption("Indicateurs et graphes calculés directement dans Oracle (seuls les agrégats remontent), "
               "sur le périmètre que tu filtres. Les données fictives insérées apparaissent comme les autres.")
    c1, c2, c3, c4 = st.columns([2, 2, 1, 1])
    table_e = c1.radio("Table", list(expl.CONFIG), horizontal=True, format_func=lambda t: dtst.nom_complet(t),
                       key="tab_e")
    axe = c2.selectbox("Axe de temps", list(expl.CONFIG[table_e]["axes"]), key=f"axe_{table_e}")
    debut_txt = c3.text_input("Depuis (AAAA-MM)", "", key="deb_e")
    fin_txt = c4.text_input("Jusqu'à (AAAA-MM)", "", key="fin_e")

    try:
        cols_table = expl.colonnes(table_e) if f"cols_{table_e}" not in st.session_state else \
            st.session_state[f"cols_{table_e}"]
        st.session_state[f"cols_{table_e}"] = cols_table
    except Exception as exc:  # noqa: BLE001
        erreur(exc)
        st.stop()

    # ------------------------------------------------------------ filtres
    st.markdown("#### Filtres")
    cols_filtre = st.multiselect("Colonnes à filtrer", cols_table, default=["CAI"] if "CAI" in cols_table else [],
                                 key=f"filtres_{table_e}")
    filtres = {}
    for col in cols_filtre:
        cle = f"vd_{table_e}_{col}"
        c1, c2, c3 = st.columns([4, 3, 1])
        if cle in st.session_state:
            vd = st.session_state[cle]
            options = vd["VALEUR"].tolist()
            quantites = dict(zip(vd["VALEUR"], vd["QUANTITE"]))
            choix = c1.multiselect(f"{col}", options, key=f"sel_{cle}",
                                   format_func=lambda v, q=quantites: f"{v}  ({_fmt(q.get(v))})")
        else:
            choix = []
            c1.markdown(f"**{col}** — clique sur « Lister » pour choisir parmi les valeurs existantes")
        libres = c2.text_input(f"ou saisir des valeurs de {col} (séparées par des virgules)", key=f"lib_{cle}")
        if c3.button("Lister", key=f"btn_{cle}"):
            try:
                st.session_state[cle] = expl.valeurs_distinctes(table_e, col)
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                erreur(exc)
        valeurs = list(choix) + [v.strip() for v in libres.split(",") if v.strip()]
        if valeurs:
            filtres[col] = valeurs

    # ------------------------------------------------------------ analyse
    st.markdown("#### Analyse")
    c1, c2 = st.columns([3, 1])
    groupe = c1.selectbox("Répartir par (facultatif)", ["(aucun)"] + cols_table, key=f"grp_{table_e}")
    top_n = c2.number_input("Nombre de valeurs affichées", value=8, min_value=2, max_value=30, step=1)
    groupe = None if groupe == "(aucun)" else groupe

    if st.button("📊 Calculer", type="primary", key="calc_e"):
        try:
            debut, fin = _mois(debut_txt), _mois(fin_txt)
            res, sql_res = expl.resume(table_e, filtres, axe, debut, fin)
            serie, sql_serie = expl.serie_mensuelle(table_e, filtres, axe, debut, fin, groupe, int(top_n))
            top, sql_top = (expl.top_valeurs(table_e, groupe, filtres, axe, debut, fin, int(top_n) * 3)
                            if groupe else (None, ""))
            st.session_state.exp = {"table": table_e, "axe": axe, "groupe": groupe, "filtres": filtres,
                                    "res": res, "serie": serie, "top": top,
                                    "sql": [sql_res, sql_serie] + ([sql_top] if sql_top else [])}
        except Exception as exc:  # noqa: BLE001
            erreur(exc)

    if "exp" in st.session_state and st.session_state.exp["table"] == table_e:
        e = st.session_state.exp
        res = e["res"]
        if e["filtres"]:
            st.caption("Filtres : " + " · ".join(f"{c} ∈ {{{', '.join(map(str, v))}}}" for c, v in e["filtres"].items()))
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Lignes", _fmt(res["lignes"]))
        k2.metric("Quantité" + (" (Σ ITEM_NB)" if table_e == "retours" else ""), _fmt(res["quantite"]))
        k3.metric("CAI distincts", _fmt(res["cai"]))
        periode = ("—" if pd.isna(res["premier_mois"]) else
                   f"{pd.Timestamp(res['premier_mois']):%Y-%m} → {pd.Timestamp(res['dernier_mois']):%Y-%m}")
        k4.metric(f"Période ({e['axe'].lower()})", periode)

        if e["serie"].empty:
            st.warning("Aucune donnée sur ce périmètre.")
        else:
            st.markdown(f"**Quantité par mois — {e['axe'].lower()}**" +
                        (f", répartie par {e['groupe']}" if e["groupe"] else ""))
            if e["groupe"]:
                st.bar_chart(e["serie"], height=380, stack=True)
            else:
                st.line_chart(e["serie"], height=380)
            if e["top"] is not None:
                c1, c2 = st.columns([3, 2])
                c1.markdown(f"**Répartition par {e['groupe']}**")
                c1.bar_chart(e["top"].set_index("VALEUR")["QUANTITE"], height=320, horizontal=True)
                c2.dataframe(e["top"], hide_index=True, width="stretch", height=320)
            with st.expander("Données du graphe (par mois)"):
                st.dataframe(e["serie"], width="stretch")
        with st.expander("Requêtes SQL exécutées"):
            for q in e["sql"]:
                st.code(q, language="sql")
