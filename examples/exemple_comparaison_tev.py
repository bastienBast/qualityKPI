"""Comparer deux TEV : un CAI (A) contre sa famille (B, la référence). Données fictives.

Lancer depuis la racine du dépôt :  python examples/exemple_comparaison_tev.py

Scénario inventé :
- le CAI (4 fois moins de volume que la famille) a un défaut sur 2024 : taux de retour × 2 ;
- la famille a un défaut sur 2022 (× 1,6) : il n'est pas signalé, car seule la question
  « A dépasse-t-il la référence B ? » est posée.
"""
import numpy as np
import pandas as pd

from qualikpi import QualityKPI, compare_tev, gap_summary, tev_compare_figures

REF_QUARTER = "2025Q4"


def donnees_fictives(defauts, volume, seed):
    rng = np.random.default_rng(seed)
    months = pd.date_range("2022-01-01", "2025-12-01", freq="MS")
    sales = pd.DataFrame({"period": months, "quantity": (np.linspace(80_000, 120_000, len(months)) * volume
                          * rng.normal(1, 0.05, len(months))).round().astype(int)})
    hazard = np.array([2, 8, 15, 22, 26, 24, 19, 14, 10, 7, 5, 3]) * 1e-6
    rows = []
    for m, qm in zip(sales["period"], sales["quantity"]):
        for age, h in enumerate(hazard):
            n = rng.poisson(qm * h * defauts.get(m.year, 1.0))
            if n:
                prod = m + pd.to_timedelta(rng.integers(0, 28, n), unit="D")
                ret = prod + pd.DateOffset(months=3 * age) + pd.to_timedelta(rng.integers(0, 60, n), unit="D")
                rows.append(pd.DataFrame({"prod_date": prod, "return_date": ret, "quantity": 1}))
    returns = pd.concat(rows, ignore_index=True)
    return QualityKPI(returns=returns[returns["return_date"] <= "2026-03-31"], sales=sales)


# ------------------------------------------------------------------ 1) deux TEV, même trimestre de référence
# Dans la vraie vie : filtrer les mêmes tables sur le CAI d'un côté et sur le reste de la famille de l'autre.
tev_cai = donnees_fictives({2024: 2.0}, volume=0.25, seed=11).tev(ref_quarter=REF_QUARTER)
tev_famille = donnees_fictives({2022: 1.6}, volume=1.0, seed=61).tev(ref_quarter=REF_QUARTER)

# ------------------------------------------------------------------ 2) comparaison : A = CAI, B = famille (référence)
cmp = compare_tev(tev_cai, tev_famille, labels=("CAI 123456", "Famille"),
                  ratio_threshold=1.5,                       # facteur minimum A / B
                  layouts=["side_by_side", "overlay", "map"])  # retirer ceux dont on ne veut pas

print(cmp.meta["gap_headline"])                              # phrase pour le haut de la page
for comment in gap_summary(cmp)["comment"]:                  # une ligne par année où A dépasse B
    print("  -", comment)

# Détail par année et âge : ratio A / B, p-value, point en écart, écart confirmé
cols = ["cohort_year", "age", "cum_ppm_a", "cum_ppm_b", "ratio", "p_value", "gap", "signalled"]
print(cmp.table.loc[cmp.table["cohort_year"] == 2024, cols].round(3).to_string(index=False))

# ------------------------------------------------------------------ 3) graphes
# Dicts Plotly (sans dépendre de plotly) : utilisables avec plotly.js, Dash ou go.Figure(d)
figures = tev_compare_figures(cmp)
print("Graphes disponibles :", list(figures))

try:
    import plotly.graph_objects as go  # noqa: F401

    for name, fig in tev_compare_figures(cmp, plotly=True).items():
        fig.write_html(f"comparaison_tev_{name}.html", include_plotlyjs="cdn")
    cmp.plot().show()                                        # graphe par défaut = premier de layouts
    # Streamlit : st.plotly_chart(fig) pour chaque figure de tev_compare_figures(cmp, plotly=True)
except ImportError:
    print("Installe plotly pour afficher les graphes : pip install 'qualikpi[plot]'")
