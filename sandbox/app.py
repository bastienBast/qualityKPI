"""Appli globale du bac à sable : banc de débogage + données de test, dans une seule fenêtre.

Lancement (depuis la racine du projet, venv activé) :
    streamlit run sandbox/app.py

- Un seul mot de passe Oracle, saisi une fois dans la barre latérale, servi aux deux pages.
- Après chaque écriture en base (insertion, modification, annulation), le banc recharge ses données
  au prochain affichage : on ajoute des données puis on revient sur le banc sans relancer l'appli.

Les deux pages restent lançables seules (streamlit run sandbox/app_banc.py, sandbox/app_donnees_test.py).
"""
from __future__ import annotations

import os
import pathlib
import sys

import streamlit as st

ICI = pathlib.Path(__file__).parent
sys.path.insert(0, str(ICI))

# à poser AVANT d'exécuter les pages : elles ne refont alors ni set_page_config ni leur propre champ mot de passe
os.environ["QUALIKPI_APPLI_GLOBALE"] = "1"

import oracle  # noqa: E402

st.set_page_config(page_title="qualikpi — bac à sable", page_icon="🧰", layout="wide")

with st.sidebar:
    st.header("Connexion Oracle")
    st.caption(f"Schéma : **{oracle.SCHEMA}** — utilisateur : **{oracle.USER}**")
    if "mdp_oracle" not in st.session_state:
        st.session_state.mdp_oracle = ""
    mdp = st.text_input("Mot de passe Oracle", type="password", key="mdp_oracle",
                        help="Saisi une fois, utilisé par le banc et par les données de test.")
    oracle._password = mdp or None
    st.caption("🔓 Mot de passe saisi" if mdp else "🔒 Pas de mot de passe (le banc peut relire son cache disque)")
    st.divider()

pages = st.navigation([
    st.Page(str(ICI / "app_banc.py"), title="Banc de débogage", icon="🔧", default=True),
    st.Page(str(ICI / "app_donnees_test.py"), title="Données de test", icon="🧪"),
])
pages.run()
