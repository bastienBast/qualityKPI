"""Dive-in : quels critères des retours distinguent un CAI en alerte du reste de sa famille ?

Lancer depuis la racine du dépôt :  python examples/exemple_dive_in.py
-> affiche les phrases de synthèse et écrit exemple_dive_in.html.

Données fictives : retours d'un CAI (123456) et des autres CAI de sa famille, avec ~60 critères (une colonne par
critère, comme dans ta table de retours : pays, constructeur, véhicule, kilométrage, usage…, plus 40 critères
« bruit » sans lien avec le problème). 40 % des retours du CAI viennent d'un même problème : Brésil, constructeur B,
SUV B2, faible kilométrage, décollement de bande, première monte.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from qualikpi import QualityKPI

sys.path.insert(0, str(Path(__file__).parent))
from exemple_analyses import page_html  # noqa: E402


def retours_avec_criteres(seed: int = 3, n_cai: int = 420, n_famille: int = 6000, part_probleme: float = 0.4):
    rng = np.random.default_rng(seed)
    pays = ["France", "Allemagne", "Brésil", "Chine", "États-Unis", "Inde", "Espagne"]
    constructeurs = {"France": ["A", "C"], "Allemagne": ["D", "A"], "Brésil": ["B", "A"], "Chine": ["E", "D"],
                     "États-Unis": ["F", "B"], "Inde": ["E", "B"], "Espagne": ["C", "A"]}
    climat = {"France": "tempéré", "Allemagne": "tempéré", "Brésil": "tropical", "Chine": "continental",
              "États-Unis": "continental", "Inde": "tropical", "Espagne": "méditerranéen"}
    reseau = {"France": "Réseau 1", "Allemagne": "Réseau 2", "Brésil": "Réseau 3", "Chine": "Réseau 4",
              "États-Unis": "Réseau 5", "Inde": "Réseau 4", "Espagne": "Réseau 1"}
    defauts = ["usure irrégulière", "coupure flanc", "hernie", "décollement bande", "crevaison", "bruit"]

    def un_retour(cai, probleme):
        if probleme:
            p, c, modele = "Brésil", "Constructeur B", "SUV B2"
            km, defaut, montage, usage = rng.gamma(2.0, 3500), "décollement bande", "première monte", "urbain"
        else:
            p = rng.choice(pays, p=[0.22, 0.2, 0.12, 0.16, 0.15, 0.07, 0.08])
            c = "Constructeur " + rng.choice(constructeurs[p])
            modele = f"{rng.choice(['SUV', 'Berline', 'Citadine'])} {c[-1]}{rng.integers(1, 3)}"
            km = rng.gamma(2.2, 12_000)
            defaut = rng.choice(defauts, p=[0.3, 0.24, 0.15, 0.05, 0.16, 0.10])
            montage = rng.choice(["première monte", "remplacement"], p=[0.3, 0.7])
            usage = rng.choice(["urbain", "mixte", "autoroute"], p=[0.35, 0.4, 0.25])
        ligne = {"return_date": pd.Timestamp("2025-06-15"), "family": "SUV",
                 "reference": cai, "pays": p, "zone climatique": climat[p], "réseau distributeur": reseau[p],
                 "constructeur": c, "modèle véhicule": modele, "kilométrage": round(km), "usage": usage,
                 "code défaut": defaut, "type de montage": montage,
                 "type de client": rng.choice(["particulier", "flotte", "loueur"], p=[0.6, 0.3, 0.1]),
                 "pression contrôlée": rng.choice(["oui", "non"], p=[0.6, 0.4])}
        for k in range(1, 41):
            ligne[f"critère {k}"] = rng.choice(list("abcd"))
        return ligne

    lignes = [un_retour("123456", i < n_cai * part_probleme) for i in range(n_cai)]
    lignes += [un_retour(f"2000{rng.integers(10, 60)}", False) for _ in range(n_famille)]
    return pd.DataFrame(lignes)


if __name__ == "__main__":
    q = QualityKPI(returns=retours_avec_criteres())
    cible = dict(by="reference", target="123456", within="family")       # CAI 123456 contre le reste de sa famille

    classement = q.criteria_screening(**cible)                # 1. quels critères distinguent ses retours
    strates = q.influential_strata(**cible)                   # 2. quelles combinaisons concentrent le problème
    liens = q.criteria_correlation(**cible)                   # 3. quels critères sont redondants
    parcours = q.returns_flow(**cible)                        # 4. parcours des retours (Sankey)

    for res in (classement, strates, liens, parcours):
        print(f"- {res.name} : {res.meta['headline']}")
    print(classement.table.head(8)[["criterion", "cramer_v", "significant", "top_modality", "share_target",
                                    "share_reference"]])

    # Parcours choisi à la main (ordre des étapes libre)
    print(q.returns_flow(**cible, steps=["pays", "constructeur", "kilométrage", "code défaut"]).meta["headline"])

    page_html([classement, strates, liens, parcours], "exemple_dive_in.html", "qualikpi — dive-in (données fictives)")
    print("Graphes : exemple_dive_in.html")
