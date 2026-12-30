"""Données inventées aux noms Oracle (retours, ventes, production, actions), avec une dérive connue, pour essayer
le jeu d'observations sans Oracle ni base d'actions.

La dérive : un CAI × zone × RD dont les pneus fabriqués à partir d'un mois donné retournent 4 fois plus, avec une
manifestation plus fréquente ; une action démarre 8 mois plus tard. Quelques actions sans dérive font du bruit.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _ym(i):
    return (np.asarray(i) // 12) * 100 + np.asarray(i) % 12 + 1


def _date(i, jour):
    i = np.asarray(i, int)
    return pd.to_datetime(dict(year=i // 12, month=i % 12 + 1, day=np.clip(np.asarray(jour, int), 1, 28)))


def exemple(seed: int = 0, n_cai: int = 24, debut="2014-01", fin="2026-11", derive_depuis="2024-03",
            derives_en_plus: int = 0, action_sculpture: bool = True) -> dict:
    """``{"retours", "ventes", "production", "actions", "derive", "derives"}`` (noms Oracle des requêtes de
    sandbox/sql). ``derives_en_plus`` : autres dérives tirées au hasard (CAI × zone × RD, date, intensité), chacune
    suivie d'une action 5 à 10 mois après son début, pour qu'un modèle ait quelque chose à apprendre.
    ``action_sculpture`` : une action sur toute une sculpture, sans dérive (cas réel : des positifs que rien
    n'annonce dans les retours)."""
    rng = np.random.default_rng(seed)
    m0 = int(debut[:4]) * 12 + int(debut[5:7]) - 1
    m1 = int(fin[:4]) * 12 + int(fin[5:7]) - 1
    md = int(derive_depuis[:4]) * 12 + int(derive_depuis[5:7]) - 1
    mois = np.arange(m0, m1 + 1)
    cais = [f"{100000 + 37 * k}" for k in range(n_cai)]
    sculpt = {c: f"S{k % 6}" for k, c in enumerate(cais)}
    zones = {"FR": "EUR", "DE": "EUR", "US": "NAM", "CA": "NAM", "CN": "ASIA"}
    rds = {"A1": 0.4, "A2": 0.25, "B1": 0.2, "C1": 0.15}
    usines = ["P1", "P2"]
    cible = (cais[3], "EUR", "A2")

    ventes, prod, lignes = [], [], []
    for k, c in enumerate(cais):
        niveau = rng.uniform(4000, 12000)
        taux = rng.uniform(150, 700) * 1e-6
        part_pays = rng.dirichlet(np.ones(len(zones)) * 2)
        phase = rng.uniform(0, 2 * np.pi)                   # saisonnalité propre au CAI
        for u in usines:
            q = rng.poisson(niveau / 2 * (1 + 0.15 * np.sin(mois / 6 + phase)), len(mois))
            prod.append(pd.DataFrame({"YEAR_MONTH": _ym(mois), "CAI": c, "PLANT_C": u, "SCULPTURE_C": sculpt[c],
                                      "RUNNING_PROD_QT": q, "INDUS_TESTING_PROD_QT": 0}))
            # retours de chaque mois de fabrication : délai géométrique (moyenne 14 mois)
            n = rng.poisson(q * taux)
            fab = np.repeat(mois, n)
            if not len(fab):
                continue
            age = rng.geometric(1 / 14, len(fab)) - 1
            pays = rng.choice(list(zones), len(fab), p=part_pays)
            rd = rng.choice(list(rds), len(fab), p=list(rds.values()))
            lignes.append(pd.DataFrame({"CAI": c, "_fab": fab, "_ret": fab + age, "COUNTRY_C": pays, "RD": rd,
                                        "MANUFACT_PLANT_C": u}))
        for i_p, (p, z) in enumerate(zones.items()):
            qv = rng.poisson(niveau * part_pays[i_p] * (1 + 0.1 * np.sin(mois / 4 + phase)), len(mois))
            ventes.append(pd.DataFrame({"YEAR_MONTH": _ym(mois), "CAI": c, "COUNTRY_C": p, "GEOGRAPHIC_AREA_C": z,
                                        "SCULPTURE_C": sculpt[c], "SALES_FIRST_USE_QT": qv // 3,
                                        "SALES_REPLACE_QT": qv - qv // 3, "SALES_PROVISIONING_QT": 0}))
    r = pd.concat(lignes, ignore_index=True)
    # dérive : pneus du CAI cible, fabriqués depuis md, zone EUR, RD A2 : 4 fois plus de retours
    pr = pd.concat(prod)
    pays_zone = {z: [p for p, zz in zones.items() if zz == z] for z in set(zones.values())}
    derives = [(cible, md, 2500e-6, md + 8)]
    for _ in range(derives_en_plus):
        c_d = (str(rng.choice(cais)), str(rng.choice(sorted(pays_zone))), str(rng.choice(list(rds))))
        debut_d = int(rng.integers(m0 + 48, m1 - 18))
        derives.append((c_d, debut_d, float(rng.uniform(800e-6, 3000e-6)), debut_d + int(rng.integers(5, 11))))
    extra = []
    for (c_d, debut_d, intensite, _) in derives:
        pr_c = pr[pr["CAI"] == c_d[0]].groupby("YEAR_MONTH")["RUNNING_PROD_QT"].sum()
        for ym_, q in pr_c.items():
            i = int(ym_ // 100 * 12 + ym_ % 100 - 1)
            if i < debut_d:
                continue
            n = rng.poisson(q * intensite)
            age = rng.geometric(1 / 6, n) - 1
            extra.append(pd.DataFrame({"CAI": c_d[0], "_fab": i, "_ret": i + age,
                                       "COUNTRY_C": rng.choice(pays_zone[c_d[1]], n), "RD": c_d[2],
                                       "MANUFACT_PLANT_C": "P1", "_derive": True}))
    r = pd.concat([r, *extra], ignore_index=True)
    r["_derive"] = r.get("_derive", False)
    r["_derive"] = r["_derive"].fillna(False).astype(bool)
    r = r[r["_ret"] <= m1].reset_index(drop=True)
    n = len(r)
    jour = rng.integers(1, 29, n)
    r["RETURN_DT"] = _date(r["_ret"], jour)
    # saisie : quelques jours, parfois plusieurs mois après le retour
    r["CREATION_DT"] = r["RETURN_DT"] + pd.to_timedelta(np.where(rng.random(n) < 0.1, rng.integers(60, 200, n),
                                                                 rng.integers(0, 20, n)), unit="D")
    r["CREATION_DT"] = r["CREATION_DT"].clip(upper=_date([m1], [28])[0])          # rien saisi après la fin
    r["MANUFACT_YEAR_MONTH"] = np.where(rng.random(n) < 0.02, 999912, _ym(r["_fab"]))
    r["ITEM_NB"] = 1
    r["GEOGRAPHIC_AREA_C"] = r["COUNTRY_C"].map(zones)
    r["SCULPTURE_C"] = r["CAI"].map(sculpt)
    r["RD_DAMAGE_GROUP_C"] = r.pop("RD")
    r["ARD_DAMAGE_GROUP_C"] = r["RD_DAMAGE_GROUP_C"].str[0]
    r["CATEGORY_TB"] = np.where(r["SCULPTURE_C"].isin(["S0", "S1", "S2"]), "TOURISME", "4X4")
    manif = rng.choice(["M1", "M2", "M3", "M4"], n, p=[0.5, 0.3, 0.15, 0.05])
    r["MANIFESTATION_C"] = np.where(r["_derive"] & (rng.random(n) < 0.7), "M4", manif)
    r["EXAM_TYPE_C"] = rng.choice(["E1", "E2", "E3"], n, p=[0.6, 0.3, 0.1])
    r["CLAIM_TYPE"] = rng.choice(["GARANTIE", "COMMERCIAL"], n, p=[0.8, 0.2])
    r = r.drop(columns=[c for c in r.columns if c.startswith("_")]).sample(frac=1, random_state=seed) \
        .reset_index(drop=True)

    action = pd.DataFrame([{"CAI": c_d[0], "GEOGRAPHIC_AREA_C": c_d[1], "RD_DAMAGE_GROUP_C": c_d[2],
                            "SCULPTURE_C": None, "START_DT": _date([m_a], [15])[0], "ORIGINE": "dérive"}
                           for (c_d, _, _, m_a) in derives if m_a <= m1])
    bruit = pd.DataFrame({"CAI": rng.choice(cais, 6), "GEOGRAPHIC_AREA_C": rng.choice(list(set(zones.values())), 6),
                          "RD_DAMAGE_GROUP_C": None, "SCULPTURE_C": None,
                          "START_DT": _date(rng.integers(m0 + 48, m1 - 6, 6), rng.integers(1, 28, 6)),
                          "ORIGINE": "bruit"})
    # une action à la sculpture (toute la sculpture, toutes zones)
    sculpture = pd.DataFrame([{"CAI": None, "GEOGRAPHIC_AREA_C": None, "RD_DAMAGE_GROUP_C": None,
                               "SCULPTURE_C": "S5", "START_DT": _date([m1 - 30], [10])[0], "ORIGINE": "sculpture"}])
    actions = pd.concat([action, bruit] + ([sculpture] if action_sculpture else []), ignore_index=True)
    return {"retours": r, "ventes": pd.concat(ventes, ignore_index=True), "production": pr.reset_index(drop=True),
            "actions": actions, "derive": {"maille": cible, "depuis": derive_depuis,
                                           "action": str(action["START_DT"].iloc[0].date())},
            "derives": [{"maille": c_d, "depuis": f"{d_ // 12}-{d_ % 12 + 1:02d}", "action": f"{a_ // 12}-"
                         f"{a_ % 12 + 1:02d}"} for (c_d, d_, _, a_) in derives]}
