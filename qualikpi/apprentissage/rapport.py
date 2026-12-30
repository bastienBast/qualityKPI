"""Rapport HTML de l'exploration : un fichier à ouvrir dans le navigateur (ou depuis un dossier géré Dataiku).

Sections : périmètres par mois, remplissage et stabilité des variables, corrélations, puis, si un modèle a été
entraîné, ses mesures, l'importance des variables et les graphiques SHAP ; enfin le pouvoir prédictif de chaque
variable seule. Graphiques Plotly, bibliothèque incluse dans le fichier (aucun accès Internet nécessaire).
"""
from __future__ import annotations

import html

import numpy as np
import pandas as pd

ROUGE, BLEU, GRIS = "#dc2626", "#2563eb", "#64748b"
COULEURS_FAMILLES = {"ret": "#2563eb", "vol": "#0891b2", "iqle": "#7c3aed", "z": "#dc2626", "jeune": "#ea580c",
                     "rel": "#db2777", "part": "#16a34a", "evol": "#65a30d", "fix": "#64748b"}


def _fig_html(fig, premier: list) -> str:
    inclure = premier[0]
    premier[0] = False
    fig.update_layout(template="plotly_white", font=dict(family="Arial, sans-serif", size=12),
                      margin=dict(l=10, r=10, t=50, b=40))
    return fig.to_html(full_html=False, include_plotlyjs=inclure, config={"displaylogo": False})


def _tableau(df: pd.DataFrame, n: int = 30) -> str:
    d = df.head(n).copy()
    for c in d.select_dtypes("number").columns:
        d[c] = d[c].map(lambda v: "" if pd.isna(v) else f"{v:,.3g}".replace(",", " ") if abs(v) < 1000
                        else f"{v:,.0f}".replace(",", " "))
    return d.to_html(index=False, border=0, classes="tab", escape=True)


def _couleur(famille: str) -> str:
    return COULEURS_FAMILLES.get(famille, GRIS)


def rapport_html(obs: pd.DataFrame, maille, profil: pd.DataFrame, paires: pd.DataFrame | None = None,
                 modele: dict | None = None, predictif: pd.DataFrame | None = None, notes=(),
                 titre: str = "Exploration des variables — algorithme d'alerte appris") -> str:
    """Rapport complet en une page HTML autonome."""
    import plotly.graph_objects as go

    maille = list(maille)
    premier = [True]
    blocs = []

    def section(t, contenu, aide=""):
        blocs.append(f"<h2>{html.escape(t)}</h2>" + (f"<p class='aide'>{aide}</p>" if aide else "") + contenu)

    # ---- synthèse
    n_mois, n_per = obs["mois"].nunique(), obs[maille].drop_duplicates().shape[0]
    resume = (f"<div class='cartes'><div><b>{len(obs):,}</b>observations</div><div><b>{n_mois}</b>mois</div>"
              f"<div><b>{n_per:,}</b>périmètres ({' × '.join(maille)})</div>"
              f"<div><b>{len(profil)}</b>variables</div></div>").replace(",", " ")
    section("Synthèse", resume + "<ul>" + "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>")

    # ---- périmètres par mois
    par = obs.groupby("date_observation").size()
    f = go.Figure(go.Scatter(x=pd.to_datetime(par.index + "-01"), y=par.values, mode="lines", line=dict(color=BLEU)))
    f.update_layout(height=280, title="Périmètres observés par mois", yaxis_title="périmètres")
    contenu = _fig_html(f, premier)
    if len(maille) > 1 and maille[1] in obs.columns:
        z = obs.groupby(["date_observation", maille[1]]).size().unstack(fill_value=0)
        f = go.Figure([go.Scatter(x=pd.to_datetime(z.index + "-01"), y=z[c], name=str(c), stackgroup="a")
                       for c in z.columns])
        f.update_layout(height=280, title=f"Par {maille[1]}")
        contenu += _fig_html(f, premier)
    section("Volume d'observations", contenu, "Trop peu de périmètres par mois : maille trop fine (remplacer le CAI "
                                              "par la sculpture) ou minimum de retours trop haut.")

    # ---- remplissage et stabilité
    p = profil.sort_values("remplissage")
    hauteur = max(300, 14 * len(p) + 80)
    f = go.Figure(go.Bar(x=p["remplissage"], y=p["variable"], orientation="h",
                         marker_color=[_couleur(x) for x in p["famille"]],
                         hovertemplate="%{y}<br>remplissage %{x:.0%}<extra></extra>"))
    f.update_layout(height=hauteur, title="Remplissage de chaque variable", xaxis_tickformat=".0%",
                    yaxis=dict(tickfont=dict(size=9)))
    s = profil.dropna(subset=["psi_stabilite"]).sort_values("psi_stabilite")
    g = go.Figure(go.Bar(x=s["psi_stabilite"], y=s["variable"], orientation="h",
                         marker_color=[ROUGE if v > 0.25 else "#f59e0b" if v > 0.1 else "#16a34a"
                                       for v in s["psi_stabilite"]],
                         hovertemplate="%{y}<br>PSI %{x:.3f}<extra></extra>"))
    g.add_vline(x=0.25, line=dict(color=ROUGE, dash="dash"))
    g.update_layout(height=max(300, 14 * len(s) + 80), title="Stabilité dans le temps (PSI, 1re moitié des dates "
                                                              "face à la 2e)", yaxis=dict(tickfont=dict(size=9)))
    avis = profil[profil["avis"] != ""][["variable", "remplissage", "distinctes", "psi_stabilite", "avis"]]
    section("Qualité des variables",
            "<div class='deux'>" + _fig_html(f, premier) + _fig_html(g, premier) + "</div>"
            + ("<h3>À regarder</h3>" + _tableau(avis, 60) if len(avis) else ""),
            "Couleurs par famille : ret retours, vol volumes, iqle taux, z rythme récent, jeune pneus récents, "
            "rel position face à la sculpture, part / evol mix des attributs, fix attributs fixes. PSI au-delà de "
            "0,25 : la variable change de distribution avec le temps (à surveiller pour un modèle).")

    # ---- corrélations
    num = [c for c in profil.loc[(profil["type"] == "nombre") & (profil["remplissage"] > 0.2), "variable"]
           if obs[c].nunique() > 1][:45]
    if len(num) > 2:
        x = obs[num].sample(min(len(obs), 100_000), random_state=0)
        c = x.rank().corr()
        f = go.Figure(go.Heatmap(z=c.values, x=num, y=num, zmin=-1, zmax=1, colorscale="RdBu_r",
                                 hovertemplate="%{x}<br>%{y}<br>%{z:.2f}<extra></extra>"))
        f.update_layout(height=max(500, 16 * len(num) + 150), title="Corrélations (Spearman)",
                        xaxis=dict(tickfont=dict(size=8)), yaxis=dict(tickfont=dict(size=8), autorange="reversed"))
        contenu = _fig_html(f, premier)
        if paires is not None and len(paires):
            contenu += "<h3>Paires redondantes (|corrélation| ≥ 0,95)</h3>" + _tableau(paires, 40)
        section("Variables redondantes", contenu, "Deux variables très corrélées disent la même chose : l'une "
                                                  "suffit, et l'importance se partage entre elles.")

    # ---- modèle
    if modele is not None:
        m = modele["mesures"]
        cartes = (f"<div class='cartes'><div><b>{m['auc']:.2f}</b>AUC (0,5 = hasard)</div>"
                  f"<div><b>{m['pr_auc']:.3f}</b>PR-AUC (hasard : {m['taux_positifs_test']:.3f})</div>"
                  f"<div><b>{m['precision_top_5pct']:.0%}</b>précision des 5 % les plus probables "
                  f"(×{m['lift_top_5pct']:.1f})</div><div><b>{m['rappel_top_10pct']:.0%}</b>des positifs dans les "
                  f"10 % les plus probables</div></div>")
        cpr = m["courbe_pr"]
        f = go.Figure(go.Scatter(x=cpr["rappel"], y=cpr["precision"], mode="lines", line=dict(color=BLEU)))
        f.add_hline(y=m["taux_positifs_test"], line=dict(color=GRIS, dash="dot"), annotation_text="hasard")
        f.update_layout(height=320, title="Précision selon le rappel (test)", xaxis_title="part des positifs trouvés",
                        yaxis_title="part de vrais positifs", xaxis_tickformat=".0%", yaxis_tickformat=".0%")
        pm = modele["par_mois"]
        g = go.Figure(go.Scatter(x=[f"{int(v) // 12}-{int(v) % 12 + 1:02d}" for v in pm["mois"]], y=pm["auc"],
                                 mode="lines+markers", line=dict(color=BLEU)))
        g.add_hline(y=0.5, line=dict(color=GRIS, dash="dot"))
        g.update_layout(height=320, title="AUC par mois de test", yaxis_range=[0, 1])
        imp = modele["importance"].head(25).iloc[::-1]
        h = go.Figure(go.Bar(x=imp["perte_auc"], y=imp["variable"], orientation="h",
                             error_x=dict(type="data", array=imp["ecart_type"]),
                             marker_color=[_couleur(v) for v in imp["famille"]]))
        h.update_layout(height=max(320, 18 * len(imp) + 80), title="Importance par permutation (perte d'AUC quand "
                                                                    "la variable est mélangée)")
        contenu = cartes + "<ul>" + "".join(f"<li>{html.escape(n)}</li>" for n in modele["notes"]) + "</ul>" \
            + "<div class='deux'>" + _fig_html(f, premier) + _fig_html(g, premier) + "</div>" + _fig_html(h, premier)
        sh = modele.get("shap")
        if sh is not None:
            top = list(sh["moyenne_abs"].index[:20])
            vals = pd.DataFrame(sh["valeurs"], columns=modele["variables"])
            X = sh["X"].reset_index(drop=True)
            traces, rng = [], np.random.default_rng(0)
            for i, v in enumerate(top[::-1]):
                xv = X[v].to_numpy(dtype=float)
                rang = pd.Series(xv).rank(pct=True).to_numpy()
                traces.append(go.Scatter(
                    x=vals[v], y=i + rng.uniform(-0.3, 0.3, len(vals)), mode="markers", showlegend=False,
                    marker=dict(size=4, color=np.nan_to_num(rang, nan=0.5), colorscale=[[0, BLEU], [1, ROUGE]],
                                cmin=0, cmax=1, opacity=0.6, showscale=i == 0,
                                colorbar=dict(title="valeur", tickvals=[0, 1], ticktext=["basse", "haute"])),
                    customdata=xv, hovertemplate=v + "<br>valeur %{customdata:.3g}<br>SHAP %{x:.3f}<extra></extra>"))
            s1 = go.Figure(traces)
            s1.add_vline(x=0, line=dict(color=GRIS))
            s1.update_layout(height=max(420, 26 * len(top) + 100),
                             title="SHAP : effet de chaque variable sur chaque prédiction (rouge = valeur haute)",
                             xaxis_title="contribution (log-odds) : à droite, pousse vers la cible",
                             yaxis=dict(tickvals=list(range(len(top))), ticktext=top[::-1], tickfont=dict(size=10)))
            dep = []
            for v in top[:4]:
                d = go.Figure(go.Scatter(x=X[v], y=vals[v], mode="markers",
                                         marker=dict(size=4, color=BLEU, opacity=0.5)))
                d.add_hline(y=0, line=dict(color=GRIS))
                d.update_layout(height=300, title=f"SHAP selon {v}", xaxis_title=v, yaxis_title="contribution")
                dep.append(_fig_html(d, premier))
            contenu += _fig_html(s1, premier) + "<h3>Effet selon la valeur, 4 premières variables</h3>" \
                + "<div class='deux'>" + "".join(dep) + "</div>"
        section(f"Modèle — cible « {modele['cible']} »", contenu,
                "Découpage dans le temps : apprentissage sur le passé, test sur les derniers mois. Importance par "
                "permutation : ce que le modèle perd sans la variable. SHAP : dans quel sens et de combien chaque "
                "variable pousse chaque prédiction.")

    # ---- variable par variable
    if predictif is not None and len(predictif):
        t = predictif.head(30).iloc[::-1]
        f = go.Figure(go.Bar(x=t["auc_meme_mois"] - 0.5, y=t["variable"], orientation="h", base=0.5,
                             marker_color=[_couleur(v) for v in t["famille"]],
                             hovertemplate="%{y}<br>AUC à date égale %{x:.3f}<extra></extra>"))
        f.add_vline(x=0.5, line=dict(color=GRIS))
        f.update_layout(height=max(320, 18 * len(t) + 80), title="Pouvoir prédictif de chaque variable seule (AUC à "
                                                                  "date égale)")
        section("Variable par variable", _fig_html(f, premier) + _tableau(predictif, 40),
                "AUC à date égale : comparaison entre périmètres d'un même mois (écarte les effets de calendrier). "
                "Une catégorie (fix_*) est mesurée par le taux de positifs de chaque modalité : optimiste.")

    style = """<style>body{font-family:Arial,sans-serif;max-width:1400px;margin:24px auto;padding:0 16px;color:#1e293b}
h1{font-size:22px}h2{font-size:18px;margin-top:36px;border-bottom:1px solid #e2e8f0;padding-bottom:4px}
h3{font-size:14px}.aide{color:#64748b;font-size:13px}.cartes{display:flex;gap:12px;flex-wrap:wrap;margin:8px 0}
.cartes div{background:#f1f5f9;border-radius:8px;padding:10px 14px;font-size:13px;min-width:160px}
.cartes b{display:block;font-size:22px}.deux{display:grid;grid-template-columns:1fr 1fr;gap:12px}
table.tab{border-collapse:collapse;font-size:12px}table.tab th,table.tab td{padding:3px 8px;border-bottom:1px solid
#e2e8f0;text-align:left}</style>"""
    return (f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>{html.escape(titre)}</title>{style}"
            f"</head><body><h1>{html.escape(titre)}</h1>" + "".join(blocs) + "</body></html>")
