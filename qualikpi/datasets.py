"""Jeu de données synthétique réaliste pour tester la librairie et faire des démos."""
from __future__ import annotations

import numpy as np
import pandas as pd


def make_synthetic(n_lots: int = 1500, months: int = 36, seed: int = 0,
                   end: str = "2026-11-30") -> dict[str, pd.DataFrame]:
    """Génère production, retours, ventes, actions, déploiements et alertes.

    Signaux volontairement injectés (pour vérifier que les KPI les retrouvent) :
    - la machine ``M3`` du site ``FR-CLF`` a un taux de défaut ×6 à partir de 12 mois avant la fin ;
    - le marché ``LATAM`` sous-déclare ses retours (×0,3) ;
    - la cause ``SOUDURE`` récidive après son action corrective.
    """
    rng = np.random.default_rng(seed)
    end_ts = pd.Timestamp(end)
    start = end_ts - pd.DateOffset(months=months)
    sites = ["FR-CLF", "ES-VIT", "US-GVL", "CN-SHY", "BR-RES"]
    families = {"A": 40, "B": 30, "C": 20, "D": 10}
    refs = [f"{f}{i:03d}" for f, n in families.items() for i in range(n)]
    steps = ["Mélange", "Calandrage", "Assemblage", "Cuisson", "Contrôle"]
    causes = {"Mélange": ["DOSAGE", "CONTAMINATION"], "Calandrage": ["EPAISSEUR"],
              "Assemblage": ["SOUDURE", "DECENTRAGE"], "Cuisson": ["SOUS-CUISSON", "BULLE"],
              "Contrôle": ["NON-DETECTE"]}
    markets = ["EUROPE", "NA", "CHINA", "LATAM", "AFRICA"]

    # ------------------------------------------------------------ production
    days = (end_ts - start).days
    prod_dates = start + pd.to_timedelta(rng.integers(0, days, n_lots), unit="D")
    ref_choice = rng.choice(refs, n_lots)
    production = pd.DataFrame({
        "lot_id": [f"L{i:06d}" for i in range(n_lots)],
        "prod_date": prod_dates,
        "site": rng.choice(sites, n_lots, p=[0.3, 0.2, 0.2, 0.2, 0.1]),
        "reference": ref_choice,
        "family": [r[0] for r in ref_choice],
        "machine": rng.choice(["M1", "M2", "M3", "M4"], n_lots),
        "quantity": rng.integers(2_000, 12_000, n_lots),
    }).sort_values("prod_date").reset_index(drop=True)

    # ------------------------------------------------------------ retours
    base_ppm = {"A": 180, "B": 300, "C": 450, "D": 800}
    rows = []
    bad_from = end_ts - pd.DateOffset(months=12)
    # causes éradiquées par une action corrective efficace (A-001 et A-003)
    fixed = {"DOSAGE": end_ts - pd.DateOffset(months=20), "BULLE": end_ts - pd.DateOffset(months=16)}
    alt = {"DOSAGE": "CONTAMINATION", "BULLE": "SOUS-CUISSON"}
    for lot in production.itertuples(index=False):
        ppm = base_ppm[lot.family] * rng.lognormal(0, 0.4)
        bad = lot.site == "FR-CLF" and lot.machine == "M3" and lot.prod_date >= bad_from
        if bad:
            ppm *= 6
        n = rng.poisson(lot.quantity * ppm / 1e6 * 1.4)  # taux final ~ base, retours étalés dans le temps
        if n == 0:
            continue
        ttr_months = 14 * rng.weibull(1.6, n)
        rdates = lot.prod_date + pd.to_timedelta(ttr_months * 30.4375, unit="D")
        for d in rdates:
            if d > end_ts:
                continue
            market = rng.choice(markets, p=[0.35, 0.25, 0.2, 0.12, 0.08])
            if market == "LATAM" and rng.random() > 0.3:
                continue  # sous-déclaration
            step = "Assemblage" if bad and rng.random() < 0.7 else rng.choice(steps)
            cause = str(rng.choice(causes[step]))
            if cause in fixed and lot.prod_date > fixed[cause]:
                cause = alt[cause]
            nff = rng.random() < (0.25 if market == "NA" else 0.12)
            known = rng.random()
            rows.append({
                "return_date": d.normalize(), "prod_date": lot.prod_date, "lot_id": lot.lot_id,
                "site": lot.site, "reference": lot.reference, "family": lot.family, "market": market,
                "step": step if known < 0.92 else None,
                "machine": lot.machine if known < 0.75 else None,
                "root_cause": None if nff else (cause if known < 0.95 else "INCONNU"),
                "no_fault_found": nff,
                "severity": int(rng.choice([1, 2, 3], p=[0.6, 0.3, 0.1])) + (1 if bad else 0),
                "cost": float(rng.gamma(2, 60)),
            })
    returns = pd.DataFrame(rows).sort_values("return_date").reset_index(drop=True)
    returns.insert(0, "return_id", [f"R{i:07d}" for i in range(len(returns))])
    returns["quantity"] = 1
    lag = pd.to_timedelta(rng.gamma(2, 12, len(returns)), unit="D")
    returns["closed_date"] = (returns["return_date"] + lag).where(returns["return_date"] + lag <= end_ts)
    returns["detection_date"] = pd.NaT

    # ------------------------------------------------------------ ventes
    periods = pd.date_range(start, end_ts, freq="MS")
    mk_share = {"EUROPE": 0.35, "NA": 0.25, "CHINA": 0.2, "LATAM": 0.12, "AFRICA": 0.08}
    monthly = production.groupby([production["prod_date"].dt.to_period("M").dt.start_time, "family"])["quantity"].sum()
    srows = []
    for (p, fam), q in monthly.items():
        for m, sh in mk_share.items():
            vol = int(q * sh * rng.uniform(0.9, 1.1))
            srows.append({"period": p, "market": m, "family": fam, "quantity": vol,
                          "revenue": vol * {"A": 90, "B": 120, "C": 150, "D": 210}[fam]})
    sales = pd.DataFrame(srows)

    # ------------------------------------------------------------ actions / déploiements
    actions = pd.DataFrame([
        {"action_id": "A-001", "root_cause": "DOSAGE", "action_date": end_ts - pd.DateOffset(months=20), "site": None},
        {"action_id": "A-002", "root_cause": "SOUDURE", "action_date": end_ts - pd.DateOffset(months=11), "site": "FR-CLF"},
        {"action_id": "A-003", "root_cause": "BULLE", "action_date": end_ts - pd.DateOffset(months=16), "site": None},
        {"action_id": "A-004", "root_cause": "EPAISSEUR", "action_date": end_ts - pd.DateOffset(months=2), "site": None},
    ])
    drows = []
    for a in actions.itertuples(index=False):
        for s in sites:
            delay = int(rng.gamma(2, 30))
            dd = a.action_date + pd.Timedelta(days=0 if s == "FR-CLF" else delay)
            drows.append({"action_id": a.action_id, "site": s, "deployment_date": dd if dd <= end_ts else pd.NaT,
                          "target": True})
    deployments = pd.DataFrame(drows)

    # ------------------------------------------------------------ alertes
    n_alerts = 120
    alerts = pd.DataFrame({
        "alert_id": [f"AL{i:04d}" for i in range(n_alerts)],
        "alert_date": start + pd.to_timedelta(rng.integers(0, days, n_alerts), unit="D"),
        "source": rng.choice(["SPC", "ML", "Terrain"], n_alerts),
        "site": rng.choice(sites, n_alerts),
    })
    p_ok = alerts["source"].map({"SPC": 0.35, "ML": 0.55, "Terrain": 0.8})
    conf = rng.random(n_alerts) < p_ok
    pending = alerts["alert_date"] > end_ts - pd.Timedelta(days=30)
    alerts["confirmed"] = pd.array(np.where(pending, None, conf), dtype="boolean")

    return {"returns": returns, "production": production, "sales": sales, "actions": actions,
            "deployments": deployments, "alerts": alerts}


def make_synthetic_cgl(months: int = 48, seed: int = 0, end: str = "2026-11-30",
                       bad_material: str = "G4", bad_factor: float = 4.0) -> dict[str, pd.DataFrame]:
    """Jeu de données fictif pour les KPI CGL : retours (codes CGL / MACRO remplis en partie), production par CGL,
    nomenclature des CGL et production classique.

    Signaux injectés :
    - la matière ``bad_material`` du composant ``BANDE`` a ×``bad_factor`` de retours ;
    - 60 % des retours ont un CGL, 20 % seulement un MACRO (même code), 20 % aucun ; 3 % portent un code absent de
      la production ;
    - F_PRODUCTION : le CAI ``000119`` n'existe pas dans PROD_CGL, le CAI ``000101`` y est 30 % plus élevé.
    """
    rng = np.random.default_rng(seed)
    end_m = pd.Period(pd.Timestamp(end), "M")
    mois = pd.period_range(end_m - (months - 1), end_m, freq="M")
    sites = ["A1", "B2"]
    cais = [f"{100 + i:06d}" for i in range(20)]
    materials = {"BANDE": ["G1", "G2", "G3", "G4"], "FLANC": ["F1", "F2"], "NAPPE": ["N1", "N2", "N3"],
                 "TRINGLE": ["T1"]}
    # nomenclature : chaque CGL prend une matière par composant (BANDE sur deux postes)
    comp_rows, cgl_of = [], {}
    n = 0
    for cai in cais:
        for site in sites:
            for _ in range(int(rng.integers(2, 4))):
                n += 1
                code = f"CGL{n:04d}"
                cgl_of.setdefault((cai, site), []).append(code)
                for comp, mats in materials.items():
                    mat = mats[int(rng.integers(len(mats)))]
                    for post in (["P1", "P2"] if comp == "BANDE" else ["P1"]):
                        comp_rows.append({"CGL_C": code, "POST_C": f"{comp[:2]}{post}", "COMPONENT_TYPE": comp,
                                          "MATERIAL_C": mat})
    components = pd.DataFrame(comp_rows)
    bad = set(components.loc[(components["COMPONENT_TYPE"] == "BANDE") & (components["MATERIAL_C"] == bad_material),
                             "CGL_C"])

    # production par CGL et retours (âge au retour : loi géométrique, moyenne ~10 mois)
    prod_rows, ret_rows = [], []
    for (cai, site), codes in cgl_of.items():
        for code in codes:
            base = rng.uniform(2_000, 8_000)
            for m in mois:
                qte = int(rng.poisson(base))
                prod_rows.append({"YEAR_MONTH": int(m.strftime("%Y%m")), "CAI": cai, "PLANT_C": site, "CGL_C": code,
                                  "PROD_QT": qte})
                lam = qte * 300e-6 * (bad_factor if code in bad else 1.0)
                for _ in range(int(rng.poisson(lam))):
                    age = int(rng.geometric(0.1)) - 1
                    rm = m + age
                    if rm > end_m:
                        continue
                    ret_rows.append({"RETURN_DT": rm.to_timestamp() + pd.Timedelta(days=int(rng.integers(0, 28))),
                                     "MANUFACT_YEAR_MONTH": int(m.strftime("%Y%m")), "CAI": cai,
                                     "MANUFACT_PLANT_C": site, "_code": code, "ITEM_NB": 1})
    prod_cgl = pd.DataFrame(prod_rows)
    returns = pd.DataFrame(ret_rows)
    u = rng.random(len(returns))
    code = returns.pop("_code")
    code = code.where(rng.random(len(returns)) > 0.03, "CGL9999")          # code absent de la production
    returns["CGL_C"] = np.where(u < 0.6, code, None)
    returns["MACRO_CGL_C"] = np.where((u >= 0.6) & (u < 0.8), code, np.where(u < 0.6, code, None))
    returns["RD_DAMAGE_GROUP_C"] = rng.choice(["R1", "R2", "R3"], len(returns))

    # production classique : mêmes volumes par CAI × usine × mois, à un léger bruit près
    prod = prod_cgl.groupby(["YEAR_MONTH", "CAI", "PLANT_C"], as_index=False)["PROD_QT"].sum()
    prod["RUNNING_PROD_QT"] = (prod["PROD_QT"] * rng.normal(1, 0.02, len(prod))).round()
    prod.loc[prod["CAI"] == "000101", "RUNNING_PROD_QT"] = (prod.loc[prod["CAI"] == "000101", "PROD_QT"] / 1.3).round()
    prod = prod.drop(columns="PROD_QT")
    extra = prod[prod["CAI"] == "000100"].assign(CAI="000119")
    prod_cgl = prod_cgl[prod_cgl["CAI"] != "000119"]
    production = pd.concat([prod, extra], ignore_index=True)
    return {"returns": returns, "cgl_production": prod_cgl, "cgl_components": components, "production": production}


#: Rôles des colonnes Oracle du jeu fictif CGL (mêmes noms que BI1_F_CLIENT_RETURN, BI1_F_PROD_CGL…)
ROLES_CGL = {
    "returns": {"return_date": "RETURN_DT", "prod_date": "MANUFACT_YEAR_MONTH", "quantity": "ITEM_NB",
                "reference": "CAI", "site": "MANUFACT_PLANT_C", "cgl": "CGL_C", "macro_cgl": "MACRO_CGL_C"},
    "production": {"prod_date": "YEAR_MONTH", "reference": "CAI", "site": "PLANT_C", "quantity": "RUNNING_PROD_QT"},
    "cgl_production": {"prod_date": "YEAR_MONTH", "reference": "CAI", "site": "PLANT_C", "cgl": "CGL_C",
                       "quantity": "PROD_QT"},
    "cgl_components": {"cgl": "CGL_C", "component": "COMPONENT_TYPE", "material": "MATERIAL_C", "post": "POST_C"},
}
