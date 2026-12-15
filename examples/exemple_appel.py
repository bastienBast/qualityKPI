"""Exemple d'appel complet à partir de fichiers CSV (examples/data/*.csv).

Montre : chargement des fichiers -> mapping des colonnes -> appel des KPI -> les 5 formats de sortie.
Lancer depuis la racine du dépôt :  python examples/exemple_appel.py
Pour tes données : remplace les CSV par tes extractions (ou par dataiku.Dataset(...).get_dataframe()).
"""
import json
from pathlib import Path

import pandas as pd

from qualikpi import ColumnMapping, QualityKPI

DATA = Path(__file__).parent / "data"
OUT = Path(__file__).parent / "sorties"
OUT.mkdir(exist_ok=True)

# ----------------------------------------------------------------------------- 1. ENTRÉES
# Une table = un DataFrame. Seules 'returns' est obligatoire ; les autres débloquent d'autres KPI.
tables = {name: pd.read_csv(DATA / f"{name}.csv", sep=";")
          for name in ("returns", "production", "sales", "actions", "deployments", "alerts")}

# Si tes colonnes ont d'autres noms, NE renomme rien : déclare un mapping {canonique: ton_nom}.
# Démonstration : on renomme quelques colonnes comme dans une extraction Oracle...
tables["returns"] = tables["returns"].rename(columns={"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT",
                                                      "root_cause": "CODE_CAUSE"})
tables["production"] = tables["production"].rename(columns={"quantity": "QTE", "lot_id": "NUM_LOT"})
# ... et on les rebranche avec le mapping (peut aussi venir d'un JSON ou d'une variable de projet Dataiku).
mapping = ColumnMapping({
    "returns": {"return_date": "DATE_RETOUR", "lot_id": "NUM_LOT", "root_cause": "CODE_CAUSE"},
    "production": {"quantity": "QTE", "lot_id": "NUM_LOT"},
})

q = QualityKPI(**tables, mapping=mapping)
print("KPI calculables :", q.available)

# ----------------------------------------------------------------------------- 2. APPELS
res = q.ppm(by="family", period="Q")                                   # appel direct
exp = q.compute("latent_exposure", level=["site", "machine"],          # appel par nom (agents, boucles)
                weibull="auto", unit_cost=120)

# ----------------------------------------------------------------------------- 3. SORTIES
# a) valeur clé
print(f"\n{res.label} : {res.value:.1f} {res.unit}")
# b) tableau pandas
print(res.to_frame().head())
res.to_frame().to_csv(OUT / "ppm_famille_trimestre.csv", sep=";", index=False)
# c) métadonnées / avertissements
print("\nmeta exposition :", exp.meta)
print("warnings :", exp.warnings)
# d) JSON (format renvoyé aux agents)
(OUT / "exposition.json").write_text(exp.to_json(max_rows=20, indent=2), encoding="utf-8")
# e) texte markdown (LLM, mail)
print("\n" + exp.to_markdown(max_rows=5))
# f) graphe
fig_dict = res.to_plotly_dict()                                         # toujours dispo (JSON)
(OUT / "ppm_figure.json").write_text(json.dumps(fig_dict), encoding="utf-8")
try:
    fig = res.plot(kind="line", color="family", height=450)            # objet plotly (si installé)
    fig.write_html(OUT / "ppm.html")
except ImportError:
    print("plotly non installé : seule la figure JSON a été écrite.")

# ----------------------------------------------------------------------------- 4. TOUT D'UN COUP
q.summary().to_csv(OUT / "synthese_kpi.csv", sep=";", index=False)
print(f"\nFichiers écrits dans {OUT}")
