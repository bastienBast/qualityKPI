"""Données d'essai de l'alerting : une petite base de retours avec des dérives connues."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

def base_essai(seed: int = 0, aujourd_hui: pd.Timestamp | None = None) -> dict:
    """Retours (déjà joints aux référentiels), référentiel CAI, seuils, tableau des alertes passées.

    Dérives injectées sur le dernier mois : CAI 100001 (beaucoup de groupe G1 -> Delta N), CAI 100002
    (beaucoup de manifestations Q -> CSBO+). Le CAI 100003 dérive aussi mais a déjà été alerté ce mois-ci.
    """
    rng = np.random.default_rng(seed)
    aujourd_hui = (aujourd_hui or pd.Timestamp.today()).normalize()
    fin = aujourd_hui - pd.Timedelta(days=3)

    cais = pd.DataFrame({"CAI": [str(100000 + i) for i in range(1, 31)]})
    cais["CATEGORY_TB"] = np.where(np.arange(30) % 2 == 0, "C1", "C2")
    cais["PRODUCT_LINE_TB"] = np.array(["PL", "TC", "AV", "PL", "AG", "TC"])[np.arange(30) % 6]
    cais.loc[cais["CAI"].isin(["100001", "100002", "100003"]), "PRODUCT_LINE_TB"] = "PL"
    cais["SCULPTURE_C"] = "S" + (np.arange(30) // 3).astype(str)
    cais["CLUSTER_RESULT"] = np.where(np.arange(30) % 3 == 0, "K1", "K2")

    grds = ["G1", "G2", "G3", "G4", "G5", "G6"]
    ard_de = {"G1": "3", "G2": "3", "G3": "4", "G4": "9", "G5": "1", "G6": "1"}

    def tirer(n, debut, fin, cai=None, grd=None, manif=None):
        jours = (fin - debut).days
        retour = debut + pd.to_timedelta(rng.integers(0, max(jours, 1), n), unit="D")
        creation = retour + pd.to_timedelta(rng.integers(0, 10, n), unit="D")
        creation = creation.where(creation <= fin, fin)
        age = rng.integers(0, 80, n).astype(float)
        fab = (retour - pd.to_timedelta(age * 30.4, unit="D"))
        g = np.full(n, grd) if grd else rng.choice(grds, n)
        rang = rng.choice([0, 0, 0, 0, 1, 2], n).astype(float)
        return pd.DataFrame({
            "CREATION_DT": creation, "RETURN_DT": retour,
            "CAI": np.full(n, cai) if cai else rng.choice(cais["CAI"], n),
            "MANUFACT_YEAR_MONTH": (fab.year * 100 + fab.month).astype(int),
            "MANUFACT_AGE_MONTH": age,
            "RETREAD_CAI": np.full(n, cai) if cai else rng.choice(cais["CAI"], n),
            "RETREAD_YEAR_MONTH": (fab.year * 100 + fab.month).astype(int),
            "RETREAD_AGE_MONTH": (age // 2),
            "RETREAD_RANK": rang,
            "COUNTRY_C": rng.choice(["FR", "DE", "IT", "US", "CA"], n),
            "RD_DAMAGE_GROUP_C": g,
            "ARD_DAMAGE_GROUP_C": [ard_de[x] for x in g],
            "MANIFESTATION_C": np.full(n, manif) if manif else rng.choice(["Q", "L", "Z", "A", "B", "C"], n),
            "EXAM_TYPE_C": rng.choice(["1", "1", "1", "2", None], n),
            "CLAIM_TYPE": rng.choice(["DTC1", "DTC1", "DTC7", None], n),
            "ITEM_NB": rng.integers(1, 4, n).astype(float),
        })

    debut = fin - pd.DateOffset(months=20)
    mois = fin - pd.DateOffset(months=1) + pd.Timedelta(days=2)
    morceaux = [
        tirer(6000, debut, fin),
        tirer(120, debut, fin, cai="100001", grd="G1"),                 # dérive G1 sur la durée
        tirer(60, mois, fin, cai="100001", grd="G1"),                   # … et ce mois-ci
        tirer(70, mois, fin, cai="100002", manif="Q", grd="G3"),        # CSBO+ (ARD 4)
        tirer(100, debut, fin, cai="100003", grd="G2"),
        tirer(50, mois, fin, cai="100003", grd="G2", manif="L"),
    ]
    retours = pd.concat(morceaux, ignore_index=True)
    retours["GEOGRAPHIC_AREA_C"] = np.where(retours["COUNTRY_C"].isin(["US", "CA"]), "NA", "EU")
    # quelques valeurs à écarter : âge vide ou négatif, CAI absent du référentiel
    retours.loc[rng.choice(len(retours), 15, replace=False), "MANUFACT_AGE_MONTH"] = np.nan
    retours.loc[rng.choice(len(retours), 15, replace=False), "MANUFACT_AGE_MONTH"] = -3
    retours.loc[rng.choice(len(retours), 10, replace=False), "CAI"] = "999999"

    parametres = pd.DataFrame({
        "PRODUCT_LINE_TB": ["PL", "PL", "TC", "AV"], "ARD_DAMAGE_GROUP_C": ["3", "4", "3", "9"],
        "GEOGRAPHIC_AREA_C": ["EU", "EU", "NA", "#"], "LIFE_TYPE": ["N", "N", "N", "C"],
        "THRESHOLD_DELTAN": [4.0, 6.0, 3.0, 8.0], "THRESHOLD_CSBO": [6.0, 7.0, 3.0, np.nan],
        "THRESHOLD_START": 0.0,
    })
    debut_mois = aujourd_hui.replace(day=1)
    tableau = pd.DataFrame({
        "ALERT_DATE": [debut_mois, debut_mois, debut_mois - pd.DateOffset(months=2)],
        "CAI": ["100003", "100003", "100001"],
        "GEOGRAPHIC_AREA_C": ["EU", "NA", "EU"], "RD_DAMAGE_GROUP_C": ["G2", "G2", "G1"],
        "LIFE_TYPE": ["N", "N", "N"], "DELTA_N": [12.0, 9.0, 7.0], "TEV_PERCENTAGE": np.nan,
        "TEV_ESP": np.nan, "CS": [8.0, 0.0, 0.0], "RETURN_NB": [20.0, 10.0, 5.0], "QLZ_PERCENTAGE": 50.0,
    })
    parametres_v2 = pd.DataFrame({
        "PARAM_ID": [1, 2, 3, 4, 100001],
        "RULE": ["DELTA_N", "DELTA_N", "DELTA_N", "DELTA_N", "CSBO"],
        "PRODUCT_LINE_TB": ["PL", "PL", "TC", None, None],
        "CATEGORY_TB": [None, "C1", None, None, None],
        "SCULPTURE_C": None, "CLUSTER_RESULT": None, "GEOGRAPHIC_AREA_C": None,
        "CAI": [None, None, None, "100014", None], "ARD_DAMAGE_GROUP_C": None, "LIFE_TYPE": None,
        "METHOD": ["FIXE", "STAT", "FIXE", "FIXE", "FIXE"], "THRESHOLD": [4.0, None, 3.0, 2.0, 6.0],
        "Z_THRESHOLD": [None, 3.0, None, None, None], "MIN_RETURNS": [None, 3.0, None, None, None],
        "ACTIVE": [1, 1, 1, 0, 1],
    })
    # ventes : 1 000 pneus par CAI x pays x mois sur 8 ans (zone comme les retours)
    mois_ventes = pd.period_range(aujourd_hui.to_period("M") - 96, aujourd_hui.to_period("M"), freq="M")
    ventes = pd.DataFrame([(c, p, m.year * 100 + m.month) for c in cais["CAI"] for p in ["FR", "DE", "IT", "US", "CA"]
                           for m in mois_ventes], columns=["CAI", "COUNTRY_C", "YEAR_MONTH"])
    ventes["GEOGRAPHIC_AREA_C"] = np.where(ventes["COUNTRY_C"].isin(["US", "CA"]), "NA", "EU")
    ventes["QTY"] = 1000.0
    return {"retours": retours, "cais": cais, "parametres": parametres, "tableau_alertes": tableau,
            "parametres_v2": parametres_v2, "ventes": ventes}


@pytest.fixture(scope="session")
def base():
    return base_essai()
