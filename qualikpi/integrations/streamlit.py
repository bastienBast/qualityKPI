"""Affichage d'un bilan (:func:`qualikpi.analyse_package` ou :func:`qualikpi.analyse_cgl`) dans une page Streamlit.

    import streamlit as st
    from qualikpi import analyse_cgl
    from qualikpi.integrations.streamlit import afficher_rapport

    rapport = analyse_cgl(q, perimeter={"CAI": cai}, plant="MANUFACT_PLANT_C")
    afficher_rapport(rapport)

Streamlit et plotly ne sont importés qu'à l'appel : la librairie reste utilisable sans eux.
"""
from __future__ import annotations

import html

from ..report import LEVELS, TITLES, AnalysisReport, fmt_sigma


def _carte(couleur: str, badge: str, titre: str, texte: str, sigma: str) -> str:
    sig = (f"<span style='font-size:12px;font-weight:700;background:#f1f5f9;border-radius:6px;padding:1px 6px;"
           f"margin-left:6px'>{html.escape(sigma)}</span>") if sigma else ""
    return (f"<div style='border-left:6px solid {couleur};background:#fff;border-radius:8px;padding:10px 14px;"
            f"margin:6px 0;box-shadow:0 1px 2px rgba(0,0,0,.06)'>"
            f"<span style='color:#fff;background:{couleur};font-size:11px;border-radius:10px;padding:2px 8px'>"
            f"{html.escape(badge)}</span>{sig}<br><b>{html.escape(titre)}</b>"
            f"<div style='font-size:13px;color:#4b5563;margin-top:4px'>{html.escape(texte)}</div></div>")


def _largeur(fonction, *args, **kwargs):
    """Pleine largeur : ``width="stretch"`` (Streamlit récent), sinon ``use_container_width``."""
    try:
        return fonction(*args, width="stretch", **kwargs)
    except TypeError:
        return fonction(*args, use_container_width=True, **kwargs)


def _volet(st, titre: str):
    """Fenêtre repliable dans une section : ``st.popover`` (Streamlit ≥ 1.32), sinon un simple conteneur titré."""
    if hasattr(st, "popover"):
        return st.popover(titre)
    st.caption(titre)
    return st.container()


def afficher_rapport(rapport: AnalysisReport, tableaux: bool = True, explications: bool = True,
                     ouvert: bool = False, cle: str = "rapport") -> None:
    """Synthèse (points clés colorés) puis une section repliable par analyse, avec ses graphes et ses tableaux.

    - ``tableaux`` : affiche le tableau de chaque résultat sous ses graphes ;
    - ``explications`` : ajoute l'explication métier de chaque KPI (:mod:`qualikpi.explications`) ;
    - ``ouvert`` : sections dépliées au départ ;
    - ``cle`` : préfixe des clés Streamlit (plusieurs rapports sur la même page).
    """
    import plotly.graph_objects as go
    import streamlit as st

    from ..explications import explication

    c = rapport.counts
    st.markdown(f"**{rapport.headline}**")
    cols = st.columns(4)
    for col, (lv, txt) in zip(cols, (("rouge", "à traiter"), ("orange", "à surveiller"), ("vert", "RAS"),
                                    ("info", "pour comprendre"))):
        col.metric(f"{LEVELS[lv][3]} {txt}", c[lv])
    for i in rapport.insights:
        st.markdown(_carte(LEVELS[i.level][1], f"{LEVELS[i.level][2]} · {TITLES.get(i.analysis, i.analysis)}",
                           i.title, i.text, fmt_sigma(i.sigma)), unsafe_allow_html=True)

    n = 0
    for s in rapport.sections:
        with st.expander(s.title, expanded=ouvert):
            for i in s.insights:
                st.markdown(_carte(LEVELS[i.level][1], LEVELS[i.level][2], i.title, i.text, fmt_sigma(i.sigma)),
                            unsafe_allow_html=True)
            for res, kinds in s.results:
                for k in kinds:
                    try:
                        fig = go.Figure(res.to_plotly_dict(kind=k) if k else res.to_plotly_dict())
                    except Exception as e:  # noqa: BLE001 - un graphe en échec ne bloque pas la page
                        st.caption(f"Graphe indisponible ({e}).")
                        continue
                    _largeur(st.plotly_chart, fig, key=f"{cle}_{n}")
                    n += 1
                for w in res.warnings:
                    st.caption(f"⚠️ {w}")
                if tableaux and len(res.table):
                    with _volet(st, f"Tableau — {res.label or res.name}"):
                        _largeur(st.dataframe, res.table, hide_index=True)
                if explications and explication(res.name):
                    with _volet(st, f"Comment lire « {res.label or res.name} » ?"):
                        st.markdown(explication(res.name))
    if rapport.errors:
        st.caption("Analyses non réalisées : " + " ; ".join(f"{k} ({v})" for k, v in rapport.errors.items()))
