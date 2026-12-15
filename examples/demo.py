"""Démo complète sur données synthétiques. Lancer : python examples/demo.py"""
from qualikpi import ColumnMapping, QualityKPI
from qualikpi.datasets import make_synthetic

data = make_synthetic()

# 1) Brancher ses propres colonnes (exemple : tes noms Oracle / PostgreSQL)
mapping = ColumnMapping({
    # "returns": {"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT", "root_cause": "CODE_CAUSE"},
    # "production": {"prod_date": "DATE_CUISSON", "quantity": "QTE"},
})
q = QualityKPI(**data, mapping=mapping)

# 2) Catalogue et vue d'ensemble
print(q.catalog()[["name", "label", "requires"]])
print(q.summary()[["label", "value", "unit"]])

# 3) Un KPI = un objet résultat, plusieurs sorties
res = q.ppm(by="family", period="Q")
print(res.to_frame().head())          # tableau pandas
print(res.to_markdown(max_rows=5))    # texte pour un LLM / un mail
payload = res.to_dict(max_rows=20)    # JSON pour un agent / une API

# 4) KPI innovants
exp = q.latent_exposure(level=["site", "machine"], weibull="auto", unit_cost=120)
print(exp.meta)                       # coût à risque, retours futurs attendus...
proj = q.maturity_projection(cohort_freq="Q", maturity=36)
print(proj.meta["weibull"])
print(q.silence_index(by="market", reference_level="family").to_frame())
print(q.risk_priority(by=["site", "machine"], top=5).to_frame())

# 5) Graphes Plotly (pip install plotly) — tout est surchargeable
try:
    res.plot().show()                                           # graphe par défaut
    res.plot(kind="bar", x="period", y="ppm", color="family", barmode="group").show()
    q.cohort_curves(cohort_freq="Q", last_n_cohorts=6).plot().show()
    q.concentration(by="root_cause").plot().show()               # Pareto + cumul
    exp.plot(kind="table").show()
except ImportError:
    print("Installe plotly pour les graphes : pip install 'qualikpi[plot]'")

# 6) Paramètres par défaut propres à ton contexte
q.set_defaults("causal_resolution_rate", levels=["root_cause", "step", "machine", "lot_id"])
q.set_defaults("latent_exposure", weibull="auto", maturity=48)
