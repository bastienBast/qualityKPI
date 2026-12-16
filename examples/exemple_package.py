"""Package d'analyse : un appel -> toutes les analyses d'un périmètre comparé à sa famille + synthèse en sigma.

Lancer depuis la racine du dépôt :  python examples/exemple_package.py
-> écrit rapport_cai_200003.html, rapport_famille_suv.html et affiche les synthèses en markdown.

Données : le jeu fictif de exemple_analyses.py (CAI 200003 avec un problème local en ASIA, famille SUV avec un
défaut de fabrication à partir de 09/2024, saisonnalité et anomalie de printemps 2025).
"""
import sys
from pathlib import Path

from qualikpi import QualityKPI, analyse_package

sys.path.insert(0, str(Path(__file__).parent))
from exemple_analyses import donnees_fictives  # noqa: E402

q = QualityKPI(**donnees_fictives())

# 1) Un CAI comparé aux autres CAI de sa famille
rapport = analyse_package(q, perimeter={"reference": "200003"}, within="family", ref_quarter="2025Q4")
print(rapport.to_markdown())
print(rapport.summary()[["level", "analysis", "title", "sigma"]])
rapport.to_html("rapport_cai_200003.html")

# 2) Une famille comparée aux autres familles, avec des seuils plus stricts et une sélection d'analyses
famille = analyse_package(q, perimeter={"family": "SUV"}, ref_quarter="2025Q4", sigma_red=4, sigma_orange=2.5,
                          analyses=["iqle", "tev_compare", "cusum", "chain_ladder", "changepoint",
                                    "defect_emergence", "mix_rate"])
print("\n" + famille.headline)
famille.to_html("rapport_famille_suv.html")

# 3) Pour une webapp ou un agent : tout en JSON (points clés, phrase de chaque KPI, analyses non réalisées)
d = famille.to_dict()
print(d["counts"], [i["title"] for i in d["insights"][:3]])
print("Rapports : rapport_cai_200003.html, rapport_famille_suv.html")
