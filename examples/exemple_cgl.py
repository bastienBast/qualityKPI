"""Analyse fabrication (CGL, composants, matières) sur des données fictives.

    python examples/exemple_cgl.py     -> examples/sorties/bilan_cgl.html

Sur tes données : remplace make_synthetic_cgl() par tes 4 tables (retours avec CGL_C / MACRO_CGL_C,
BI1_F_PROD_CGL, BI1_R_CGL_COMPONENT, BI1_F_PRODUCTION) et ROLES_CGL par ton mapping.
"""
import pathlib

from qualikpi import QualityKPI, analyse_cgl
from qualikpi.datasets import ROLES_CGL, make_synthetic_cgl

q = QualityKPI(**make_synthetic_cgl(), mapping=ROLES_CGL)

# KPI un par un
print(q.cgl_completion().to_markdown(max_rows=5))
print(q.cgl_production_check(by=["CAI", "PLANT_C"]).to_markdown(max_rows=5))
print(q.cgl_materials().to_markdown(max_rows=10))

# Bilan complet d'un périmètre (ici : tout ; ex. {"CAI": "000101"} ou {"RD_DAMAGE_GROUP_C": "R2"})
rapport = analyse_cgl(q, plant="MANUFACT_PLANT_C")
print(rapport.to_markdown())
sortie = pathlib.Path(__file__).parent / "sorties"
sortie.mkdir(exist_ok=True)
rapport.to_html(str(sortie / "bilan_cgl.html"))
print("Page :", sortie / "bilan_cgl.html")
