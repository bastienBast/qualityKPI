"""Exemple TEV sur des données fictives.

Lancer depuis la racine du dépôt :  python examples/exemple_tev.py

Scénario inventé :
- ventes mensuelles de 2022 à 2025, en croissance (~80 000 à ~120 000 pneus / mois) ;
- retours dont l'âge (trimestres entre fabrication et retour) suit un pic vers 4-5 trimestres ;
- l'année de fabrication 2024 a un défaut : taux de retour × 1,8 ;
- extraction des données au 31/03/2026, trimestre de référence 2025Q4.

L'option drift=True repère les années qui dérivent par rapport aux autres et pose une bulle
sur leur courbe (ici 2024). Si toutes les années se ressemblent, aucune bulle n'est affichée.
"""
import numpy as np
import pandas as pd

from qualikpi import QualityKPI, tev_limits

rng = np.random.default_rng(42)
EXTRACTION = pd.Timestamp("2026-03-31")
REF_QUARTER = "2025Q4"

# ------------------------------------------------------------------ 1) ventes mensuelles fictives
months = pd.date_range("2022-01-01", "2025-12-01", freq="MS")
trend = np.linspace(80_000, 120_000, len(months))
sales = pd.DataFrame({
    "period": months,
    "quantity": (trend * rng.normal(1, 0.05, len(months))).round().astype(int),
})

# ------------------------------------------------------------------ 2) retours fictifs
# probabilité de retour par pneu fabriqué, selon l'âge en trimestres (0 à 11)
hazard = np.array([2, 8, 15, 22, 26, 24, 19, 14, 10, 7, 5, 3]) * 1e-6
defect = {2022: 1.0, 2023: 1.0, 2024: 1.8, 2025: 1.0}   # 2024 : année à problème

rows = []
for m, q_month in zip(sales["period"], sales["quantity"]):
    for age, h in enumerate(hazard):
        n = rng.poisson(q_month * h * defect[m.year])
        if n == 0:
            continue
        prod = m + pd.to_timedelta(rng.integers(0, 28, n), unit="D")
        ret = prod + pd.DateOffset(months=3 * age)
        ret = ret + pd.to_timedelta(rng.integers(0, 60, n), unit="D")
        rows.append(pd.DataFrame({"prod_date": prod, "return_date": ret, "quantity": 1}))
returns = pd.concat(rows, ignore_index=True)
returns = returns[returns["return_date"] <= EXTRACTION]          # on ne voit pas le futur
print(f"{len(returns):,} retours fictifs, {sales['quantity'].sum():,} pneus vendus\n".replace(",", " "))

# ------------------------------------------------------------------ 3) calcul TEV
q = QualityKPI(returns=returns, sales=sales)
res = q.tev(ref_quarter=REF_QUARTER, drift=True)   # extra_age=1 par défaut (règle ATB)
# drift_ratio=1.5 par défaut : facteur minimum retours observés / attendus pour signaler une année

print(f"{res.label} : {res.value:.0f} {res.unit}")
print("Retours complets jusqu'à :", res.meta["complete_until"])
print("Retours pris en compte jusqu'à :", res.meta["returns_until"])
print("Limites d'âge (trait plein / pointillé) :", res.meta["limits"], "\n")

# Tableau large : une colonne par année de fabrication, une ligne par âge
wide = res.table.pivot(index="age", columns="cohort_year", values="cum_ppm").round(0)
print("ppM cumulé par âge (trimestres) et année de fabrication")
print(wide.to_string(na_rep=""), "\n")

# Comparaison à âge égal : le défaut 2024 ressort dès 4 trimestres
print("ppM cumulé à 4 trimestres :", wide.loc[4].dropna().astype(int).to_dict())

# Vérification à la main d'un point : cohorte 2023, âge 5
r23 = returns[returns["prod_date"].dt.year == 2023]
age = ((r23["return_date"].dt.year * 4 + r23["return_date"].dt.quarter)
       - (r23["prod_date"].dt.year * 4 + r23["prod_date"].dt.quarter))
manual = (age <= 5).sum() / sales.loc[sales["period"].dt.year == 2023, "quantity"].sum() * 1e6
print(f"Contrôle cohorte 2023 âge 5 : manuel {manual:.1f} ppM / TEV {wide.loc[5, 2023]:.0f} ppM")

# ------------------------------------------------------------------ 4) dérive
print("\nAnnées en dérive :")
for b in res.meta["drift"]:
    statut = " (minimum, année en cours)" if b["partial"] else ""
    unite = "trimestre" if b["first_age"] <= 1 else "trimestres"
    print(f"  {b['cohort_year']} : ×{b['ratio']:.1f}{statut}, dérive dès {b['first_age']} {unite}")
cols = ["cohort_year", "age", "cum_returns", "expected", "ratio", "p_value", "drift"]
print(res.table.loc[res.table["age"].between(1, 4), cols].round(3).to_string(index=False))

# Plus sensible : seuil ×1,3
print("Seuil ×1,3 :", [b["cohort_year"] for b in q.tev(ref_quarter=REF_QUARTER, drift=True,
                                                       drift_ratio=1.3).meta["drift"]])

# Avec Plotly (pip install plotly), les bulles sont déjà dans le graphe par défaut :
#   res.plot().show()          ou dans Streamlit : st.plotly_chart(res.plot())

# ------------------------------------------------------------------ 5) graphe matplotlib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

fig, ax = plt.subplots(figsize=(10, 5.5))
colors = {2022: "#1f77b4", 2023: "#2ca02c", 2024: "#d62728", 2025: "#ff7f0e"}
ref = pd.Period(REF_QUARTER)
for year, g in res.table.groupby("cohort_year"):
    c = colors.get(year, "grey")
    solid_max, _ = tev_limits(year, ref, extra_age=1)
    full = g[g["age"] <= solid_max]
    part = g[g["age"] >= solid_max]          # le pointillé repart du dernier point plein
    ax.plot(full["age"], full["cum_ppm"], color=c, lw=2.2, label=str(year))
    ax.plot(part["age"], part["cum_ppm"], color=c, lw=2.2, ls="--")
    last = g.iloc[-1]
    ax.annotate(f"{last['cum_ppm']:.0f} ppM", (last["age"], last["cum_ppm"]),
                xytext=(6, 0), textcoords="offset points", va="center", color=c, fontsize=9)
for i, b in enumerate(res.meta["drift"]):          # une bulle par année en dérive, aucune sinon
    c = colors.get(b["cohort_year"], "grey")
    factor = f"≥ ×{b['ratio']:.1f} (année en cours)" if b["partial"] else f"×{b['ratio']:.1f}"
    ax.scatter([b["age"]], [b["cum_ppm"]], s=170, facecolor="white", edgecolor=c, lw=2.5, zorder=5)
    unite = "trimestre" if b["first_age"] <= 1 else "trimestres"
    ax.annotate(f"▲ {b['cohort_year']} : {factor}\ndérive dès {b['first_age']} {unite}",
                (b["age"], b["cum_ppm"]), xytext=(0.03, 0.93 - 0.15 * i), textcoords="axes fraction",
                va="top", fontsize=9.5, color=c, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.4", fc="white", ec=c, lw=1.5),
                arrowprops=dict(arrowstyle="-", color=c, lw=1.1))
ax.set_title(f"TEV — ppM cumulé par année de fabrication (réf. {REF_QUARTER}, données fictives)")
ax.set_xlabel("Âge (trimestres depuis la fabrication)")
ax.set_ylabel("ppM cumulé")
ax.grid(alpha=0.3)
ax.spines[["top", "right"]].set_visible(False)
ax.legend(title="Année de fabrication", frameon=False, loc="lower right", bbox_to_anchor=(1, 0.07))
ax.text(0.99, 0.02, "trait plein = retours complets · pointillé = année en cours",
        transform=ax.transAxes, ha="right", fontsize=8, color="grey")
fig.tight_layout()
fig.savefig("tev_exemple.png", dpi=150)
print("\nGraphe enregistré : tev_exemple.png")
