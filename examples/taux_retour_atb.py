"""Taux de retour ATB : IQLE / IQLP, loi L, TEV et exposition constante.

Lancer depuis la racine du dépôt :  python examples/taux_retour_atb.py

Le script tourne sur les données synthétiques. Pour tes données Oracle / PostgreSQL,
décommente le mapping (exemple avec des noms de colonnes de type ATB).
"""
from qualikpi import QualityKPI, law_l_scores
from qualikpi.datasets import make_synthetic

data = make_synthetic()

# ---------------------------------------------------------------- 1) brancher ses colonnes
mapping = {
    # "returns": {"return_date": "DATE_RETURN", "prod_date": "DATE_MANUF", "reference": "CAI",
    #             "market": "ZONE", "quantity": "QT_RETURN"},
    # "sales": {"period": "MONTH_SALES", "reference": "CAI", "market": "ZONE", "quantity": "QT_SALES"},
    # "production": {"prod_date": "MONTH_MANUF", "reference": "CAI", "quantity": "QT_PROD"},
}
q = QualityKPI(**data, mapping=mapping)

# ---------------------------------------------------------------- 2) IQLE / IQLP
iq = q.iqle(by="family", ref_quarter="2026Q3")
print(iq.label, "->", round(iq.value), iq.unit)          # ppM du TOTAL sur la dernière année glissante
last = iq.table[iq.table["window"] == 0]                    # window 0 = 12 mois finissant en 2026Q3
print(last[["family", "sales_avg3", "returns", "ppm", "rank"]].to_string(index=False))

# Tableau large, comme dans l'appli (une colonne par période)
wide = iq.table.pivot(index="family", columns="label", values="ppm").round(0)
print(wide)

# IQLP : même calcul avec la production au dénominateur
iqlp = q.iqle(by="site", exposure="production", ref_quarter="2026Q3")
print(iqlp.meta["indicator"], round(iqlp.value))

# Zoom sur un périmètre (ex. une zone) : on filtre les tables avant le calcul
europe = QualityKPI(returns=data["returns"][data["returns"]["market"] == "EUROPE"],
                    sales=data["sales"][data["sales"]["market"] == "EUROPE"])
print("IQLE EUROPE", round(europe.iqle(ref_quarter="2026Q3").value))

# ---------------------------------------------------------------- 3) loi L
law = q.law_l(by="family", ref_quarter="2026Q3", sales_threshold=1000)
print(law.to_markdown(max_rows=10))
print({k: law.meta[k] for k in ("mu_ret", "mu_ppm", "sigma_l", "n_elements")})

# Loi L sur un tableau que tu as déjà (colonnes sales / returns / ppm)
scores, params = law_l_scores(last[last["family"] != "TOTAL"], ddof=1)
print(scores[["family", "fct_l", "rank"]])

# ---------------------------------------------------------------- 4) TEV
tev = q.tev(ref_quarter="2026Q3")                      # extra_age=1 par défaut (règle ATB validée)
print(tev.label, round(tev.value))
print(tev.meta["complete_until"], tev.meta["returns_until"])
print(tev.table[tev.table["cohort_year"] == 2025].tail())

# ---------------------------------------------------------------- 5) exposition constante
ce = q.constant_exposure(exposure="production", exposures=[1, 3, 5, 7, 12], ref_quarter="2026Q3")
print(ce.meta["last_cohort_by_exposure"])
print(ce.table.pivot(index="period", columns="exposure_limit", values="ppm").round(0).tail(8))

# ---------------------------------------------------------------- 6) graphes (pip install plotly)
try:
    import plotly.graph_objects as go

    iq.plot().show()
    law.plot(hover_data=["fct_l", "rank"]).show()
    # TEV avec trait plein / pointillé : une trace par année et par statut
    fig = go.Figure()
    for (year, complete), g in tev.table.groupby(["cohort_year", "complete"]):
        fig.add_scatter(x=g["age"], y=g["cum_ppm"], name=f"{year}{'' if complete else ' (incomplet)'}",
                        line={"dash": "solid" if complete else "dash"})
    fig.update_layout(title=tev.label, xaxis_title="Âge (trimestres)", yaxis_title="ppM cumulé").show()
    ce.plot().show()
except ImportError:
    print("Installe plotly pour les graphes : pip install 'qualikpi[plot]'")
