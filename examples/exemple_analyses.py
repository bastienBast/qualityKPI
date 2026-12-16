"""Les 8 analyses de diagnostic sur un jeu de données fictif où l'on a placé des problèmes connus.

Lancer depuis la racine du dépôt :  python examples/exemple_analyses.py
-> affiche la phrase de synthèse de chaque analyse et écrit exemple_analyses.html (graphes Plotly, CDN).

Problèmes placés dans les données (pour vérifier que chaque analyse les retrouve) :
- CAI 200003 : retours ×2,2 en ASIA seulement (problème local)            -> funnel, matrice d'anomalies
- famille SUV : défaut de fabrication à partir de 09/2024 (×1,8)            -> rupture, chain-ladder, mix / taux, CUSUM
- ce défaut se voit en code « CT 47 décollement bande »                     -> émergence de codes défaut
- saisonnalité hivernale sur tous les retours + anomalie au printemps 2025 -> saisonnalité
- les ventes glissent vers les SUV (effet mix)                              -> mix / taux
"""
import json

import numpy as np
import pandas as pd

from qualikpi import QualityKPI

REF_QUARTER = "2025Q4"


def donnees_fictives(seed: int = 1) -> dict:
    """Tables canoniques ``returns``, ``sales``, ``production`` (2022 → 2025) avec les problèmes ci-dessus.

    Les ventes sont prises égales à la production du mois (simplification de l'exemple).

    ``returns`` porte aussi des critères pour le dive-in : constructeur, kilométrage, usage, type de montage.
    """
    rng = np.random.default_rng(seed)
    families = {"Été": 10, "Hiver": 8, "4 saisons": 8, "SUV": 8, "Utilitaire": 6}
    cais = [(f"2{i:05d}", fam) for i, (fam, n) in enumerate([(f, n) for f, n in families.items()
                                                             for _ in range(n)])]
    markets = ["EUROPE", "NA", "ASIA", "LATAM", "AFRICA"]
    # la production démarre en 2019 pour que les retours soient « en régime » dès 2022 (début des données gardées)
    months = pd.date_range("2019-01-01", "2025-12-01", freq="MS")
    hazard = np.array([2, 8, 15, 22, 26, 24, 19, 14, 10, 7, 5, 3]) * 1e-6       # retours par pneu, par âge (trim.)
    season = np.array([1.35, 1.25, 1.05, 0.85, 0.8, 0.85, 0.95, 0.9, 0.85, 1.0, 1.15, 1.4])
    base = {"Été": 0.8, "Hiver": 1.0, "4 saisons": 0.9, "SUV": 1.3, "Utilitaire": 1.1}

    # --- production mensuelle par CAI et marché (les SUV montent en volume : effet mix)
    cells = []
    for ref, fam in cais:
        level = rng.uniform(60_000, 150_000)
        for mk in markets:
            share = rng.uniform(0.1, 0.3)
            for k, m in enumerate(months):
                growth = 1 + (0.012 * max(k - 36, 0) if fam == "SUV" else 0.0)
                cells.append((ref, fam, mk, m, level * share * growth * rng.normal(1, 0.05)))
    prod = pd.DataFrame(cells, columns=["reference", "family", "market", "prod_date", "quantity"])
    prod["quantity"] = prod["quantity"].round()

    # --- retours : production × profil d'âge × défauts × saison du mois de retour
    p = prod.loc[prod.index.repeat(len(hazard))].reset_index(drop=True)
    p["age"] = np.tile(np.arange(len(hazard)), len(prod))
    shift = rng.integers(0, 3, len(p))
    p["ret_month"] = [m + pd.DateOffset(months=3 * a + s) for m, a, s in zip(p["prod_date"], p["age"], shift)]
    mult = p["family"].map(base).to_numpy(dtype=float).copy()
    mult *= np.where((p["family"] == "SUV") & (p["prod_date"] >= "2024-09-01"), 1.8, 1.0)       # défaut SUV
    mult *= np.where((p["reference"] == "200003") & (p["market"] == "ASIA"), 2.2, 1.0)            # problème local
    mult *= season[p["ret_month"].dt.month.to_numpy() - 1]
    mult *= np.where(p["ret_month"].isin(pd.to_datetime(["2025-04-01", "2025-05-01"])), 1.5, 1.0)  # printemps 2025
    n = rng.poisson(p["quantity"].to_numpy() * hazard[p["age"].to_numpy()] * mult)
    r = p.loc[p.index.repeat(n)].reset_index(drop=True)
    r["return_date"] = r["ret_month"] + pd.to_timedelta(rng.integers(0, 28, len(r)), unit="D")
    r["prod_date"] = r["prod_date"] + pd.to_timedelta(rng.integers(0, 28, len(r)), unit="D")
    r = r[(r["return_date"] >= "2022-01-01") & (r["return_date"] <= "2025-12-31")].reset_index(drop=True)

    # --- critères de retour (pour le dive-in) et code défaut
    suv_defect = (r["family"] == "SUV") & (r["prod_date"] >= "2024-09-01")
    local = (r["reference"] == "200003") & (r["market"] == "ASIA")
    codes = ["CT 12 usure irrégulière", "CT 21 coupure flanc", "CT 33 hernie", "CT 47 décollement bande",
             "CT 52 crevaison", "CT 58 bruit"]
    r["root_cause"] = rng.choice(codes, len(r), p=[0.32, 0.24, 0.14, 0.04, 0.16, 0.10])
    r.loc[suv_defect & (rng.random(len(r)) < 0.45), "root_cause"] = "CT 47 décollement bande"
    r["constructeur"] = rng.choice(["Constructeur A", "Constructeur B", "Constructeur C", "Constructeur D"], len(r))
    r.loc[local & (rng.random(len(r)) < 0.6), "constructeur"] = "Constructeur B"
    r["kilométrage"] = rng.gamma(2.2, 11_000, len(r)).round()
    r.loc[local, "kilométrage"] = rng.gamma(2.0, 4_000, local.sum()).round()
    r["usage"] = rng.choice(["urbain", "mixte", "autoroute"], len(r), p=[0.35, 0.4, 0.25])
    r["type de montage"] = rng.choice(["première monte", "remplacement"], len(r), p=[0.3, 0.7])
    r["quantity"] = 1
    returns = r[["return_date", "prod_date", "reference", "family", "market", "root_cause", "constructeur",
                 "kilométrage", "usage", "type de montage", "quantity"]]

    prod = prod[prod["prod_date"] >= "2022-01-01"]                       # données « extraites » à partir de 2022
    sales = prod.rename(columns={"prod_date": "period"})[["period", "reference", "family", "market", "quantity"]]
    return {"returns": returns, "sales": sales, "production": prod[["prod_date", "reference", "family", "quantity"]]}


def page_html(results: list, path: str, title: str) -> None:
    """Petite page autonome : la phrase de synthèse et le graphe de chaque résultat (plotly.js depuis un CDN)."""
    blocks, scripts = [], []
    for i, res in enumerate(results):
        fig = res.to_plotly_dict()
        h = fig["layout"].get("height", 460)
        blocks.append(f"<section><h2>{res.label}</h2><p>{res.meta.get('headline', '')}</p>"
                      f"<div id='g{i}' style='height:{h}px'></div></section>")
        scripts.append(f"Plotly.newPlot('g{i}',{json.dumps(fig, default=str)}.data,"
                       f"{json.dumps(fig, default=str)}.layout,{{responsive:true}});")
    page = (f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>{title}</title>"
            "<script src='https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js'></script>"
            "<style>body{font-family:Arial,sans-serif;max-width:1150px;margin:auto;padding:16px}"
            "section{margin:28px 0}h2{font-size:18px}p{color:#374151}</style></head><body>"
            f"<h1>{title}</h1>{''.join(blocks)}<script>{''.join(scripts)}</script></body></html>")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


if __name__ == "__main__":
    q = QualityKPI(**donnees_fictives())
    suv = QualityKPI(**{k: v[v["family"] == "SUV"] for k, v in donnees_fictives().items()})

    resultats = [
        q.funnel(by="reference", ref_quarter=REF_QUARTER),                    # 1. CAI anormaux compte tenu du volume
        q.mix_rate(by="family", ref_quarter=REF_QUARTER),                     # 2. pourquoi le ppM global a bougé
        suv.production_changepoint(ref_quarter=REF_QUARTER, age_months=6),    # 3. date de la rupture (famille SUV)
        suv.cusum(ref_quarter=REF_QUARTER),                                   # 4. détection précoce (famille SUV)
        q.anomaly_matrix(rows="reference", cols="market", ref_quarter=REF_QUARTER, top_rows=15),   # 5. local
        suv.chain_ladder(ref_quarter=REF_QUARTER),                            # 6. retours encore à venir (SUV)
        q.defect_emergence(code="root_cause", ref_quarter=REF_QUARTER),       # 7. nouveaux modes de défaillance
        q.seasonality(ref_quarter=REF_QUARTER),                               # 8. saisonnalité
    ]
    for res in resultats:
        print(f"- {res.name} : {res.meta['headline']}")

    # Le détail de chaque analyse est dans res.table, par exemple les cohortes projetées :
    print(resultats[5].table[["cohort", "observed_ppm", "projected_ppm", "lower_ppm", "upper_ppm", "status"]].tail(8))

    page_html(resultats, "exemple_analyses.html", "qualikpi — analyses de diagnostic (données fictives)")
    print("Graphes : exemple_analyses.html")
