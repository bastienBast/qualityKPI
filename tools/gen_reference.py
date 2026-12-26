"""Génère docs/REFERENCE.md et examples/data/*.csv à partir du registre et des données d'exemple.

Lancer depuis la racine du dépôt :  python tools/gen_reference.py
(À relancer après l'ajout d'un KPI : la documentation reste ainsi synchronisée avec le code.)
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402

from qualikpi import CANONICAL, REGISTRY, QualityKPI  # noqa: E402
from qualikpi.datasets import ROLES_CGL, make_synthetic, make_synthetic_cgl  # noqa: E402
from qualikpi.gallery import DEFAULT_ENTRIES  # noqa: E402
from qualikpi.schema import BOOL_COLUMNS, DATE_COLUMNS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TYPES = {"quantity": "nombre", "cost": "nombre", "revenue": "nombre", "severity": "nombre (1 = faible)"}
DESC = {
    "return_id": "identifiant du retour", "return_date": "date de réception du retour",
    "prod_date": "date de fabrication de la pièce / du lot", "lot_id": "lot de fabrication",
    "site": "usine", "reference": "référence produit (CAI…)", "family": "famille / gamme",
    "market": "marché ou zone de vente", "customer": "client", "step": "étape process en cause",
    "machine": "machine / ligne en cause", "root_cause": "code cause racine",
    "no_fault_found": "expertise sans défaut constaté", "cost": "coût du retour (€)",
    "closed_date": "date de clôture du dossier", "detection_date": "date d'alerte (si différente du retour)",
    "severity": "gravité", "quantity": "quantité (1 par défaut dans returns)",
    "period": "mois / période de vente", "revenue": "chiffre d'affaires", "action_id": "identifiant action",
    "action_date": "date de mise en place de l'action", "deployment_date": "date de déploiement sur le site",
    "target": "le site est concerné par l'action", "alert_id": "identifiant alerte",
    "alert_date": "date de l'alerte", "confirmed": "alerte confirmée (vide = pas encore qualifiée)",
    "source": "origine de l'alerte (SPC, ML…)",
    "cgl": "code CGL (fabrication) ; dans les retours, le plus précis", "macro_cgl": "code CGL plus large (mêmes codes)",
    "component": "type de composant du poste", "material": "matière du poste", "post": "poste de la nomenclature",
}


def ctype(c: str) -> str:
    if c in DATE_COLUMNS:
        return "date"
    if c in BOOL_COLUMNS:
        return "booléen"
    return TYPES.get(c, "texte")


def md_table(df: pd.DataFrame, n: int = 3) -> str:
    d = df.head(n).copy()
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].round(2)
    d = d.astype(object).where(d.notna(), "")
    cols = list(map(str, d.columns))
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in d.itertuples(index=False)]
    return "\n".join(lines)


def dtype_label(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "booléen"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "date"
    if pd.api.types.is_numeric_dtype(s):
        return "nombre"
    return "texte"


def main() -> None:
    data = make_synthetic(n_lots=300, seed=1)
    full = make_synthetic()
    q = QualityKPI(**full)
    q_cgl = QualityKPI(**make_synthetic_cgl(months=36), mapping=ROLES_CGL)
    cgl_canon = QualityKPI(**{k: v for k, v in q_cgl.tables.items()}, validate=False)

    # ---------------------------------------------------------------- CSV d'exemple
    out_dir = os.path.join(ROOT, "examples", "data")
    os.makedirs(out_dir, exist_ok=True)
    for name, df in data.items():
        df.to_csv(os.path.join(out_dir, f"{name}.csv"), index=False, sep=";", date_format="%Y-%m-%d")

    # ---------------------------------------------------------------- référence
    L = ["# Référence qualikpi : entrées et sorties",
         "",
         "_Fichier généré par `python tools/gen_reference.py`. Ne pas éditer à la main._",
         "",
         "## 1. Principe",
         "",
         "```python",
         "from qualikpi import QualityKPI",
         "q = QualityKPI(returns=df_ret, production=df_prod, sales=df_ventes,   # DataFrames pandas",
         "               mapping={\"returns\": {\"return_date\": \"DATE_RETOUR\"}})  # tes noms -> noms canoniques",
         "res = q.<kpi>(**params)      # ou q.compute(\"<kpi>\", **params)",
         "```",
         "",
         "Chaque appel renvoie un objet `KPIResult` :",
         "",
         "| Attribut / méthode | Type | Contenu |",
         "|---|---|---|",
         "| `res.value` | float ou None | valeur clé (PPM global, médiane…) |",
         "| `res.unit` | str | unité de `value` |",
         "| `res.table` / `res.to_frame()` | DataFrame | détail (une ligne par groupe / période / cohorte) |",
         "| `res.meta` | dict | informations complémentaires (paramètres estimés, totaux…) |",
         "| `res.warnings` | list[str] | alertes sur la qualité des données |",
         "| `res.plot(kind, x, y, color, **plotly)` | figure Plotly | graphe (`bar`, `line`, `scatter`, `area`, `table`, `heatmap`, `pareto`) |",
         "| `res.to_plotly_dict()` | dict | même figure en JSON, sans le paquet plotly |",
         "| `res.to_dict(max_rows)` / `res.to_json()` | dict / str | sortie JSON bornée pour agents et API |",
         "| `res.to_markdown(max_rows)` | str | tableau lisible par un LLM ou dans un mail |",
         "",
         "Données d'exemple prêtes à l'emploi : `examples/data/*.csv` (séparateur `;`, dates `AAAA-MM-JJ`), "
         "chargées par `examples/exemple_appel.py`.",
         "",
         "## 2. Tables d'entrée",
         ""]
    for t, cols in CANONICAL.items():
        L += [f"### `{t}`", "", "| Colonne canonique | Obligatoire | Type | Description |", "|---|---|---|---|"]
        L += [f"| `{c}` | {'**oui**' if req else 'non'} | {ctype(c)} | {DESC.get(c, '')} |" for c, req in cols.items()]
        exemple = data[t] if t in data else cgl_canon.tables[t]
        L += ["", "Exemple :", "", md_table(exemple), ""]

    L += ["## 3. KPI", ""]
    L += ["| KPI | Tables requises | Tables optionnelles | Valeur clé |", "|---|---|---|---|"]
    examples = {}
    for e in DEFAULT_ENTRIES:
        examples.setdefault(e.kpi, e.params)
    results = {}
    for n, s in REGISTRY.items():
        moteur = cgl_canon if any(t.startswith("cgl_") for t in s.requires) else q
        res = moteur.compute(n, **examples.get(n, {}))
        results[n] = res
        L.append(f"| [`{n}`](#{n.replace('_', '_')}) | {', '.join(s.requires)} | {', '.join(s.optional) or '—'} "
                 f"| {res.label} ({res.unit or '—'}) |")
    L.append("")

    for n, s in REGISTRY.items():
        res = results[n]
        p = examples.get(n, {})
        call = ", ".join(f"{k}={v!r}" for k, v in p.items())
        L += [f"### {n}", "", f"**{s.label}** : {s.description}", "",
              f"- Tables requises : `{', '.join(s.requires)}`"
              + (f" ; optionnelles : `{', '.join(s.optional)}`" if s.optional else ""), ""]
        if s.params:
            L += ["**Paramètres**", "", "| Paramètre | Type | Défaut | Description |", "|---|---|---|---|"]
            for pn, info in s.params.items():
                typ = info.get("type")
                typ = " / ".join(typ) if isinstance(typ, list) else typ
                L.append(f"| `{pn}` | {typ} | {info.get('default', '—')!s} | {info.get('description', '')} |")
            L.append("")
        L += ["**Appel**", "", "```python", f"res = q.{n}({call})", "```", "",
              "**Sortie** : `res.table`", "", "| Colonne | Type |", "|---|---|"]
        L += [f"| `{c}` | {dtype_label(res.table[c])} |" for c in res.table.columns]
        val = "None" if res.value is None else f"{res.value:,.4g}"
        L += ["", f"Valeur clé sur les données d'exemple : `{val}` {res.unit}", "",
              "Extrait de `res.to_dict(max_rows=2)` (format renvoyé aux agents) :", "", "```json",
              json.dumps(res.to_dict(max_rows=2), ensure_ascii=False, indent=2), "```", ""]

    with open(os.path.join(ROOT, "docs", "REFERENCE.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("docs/REFERENCE.md et examples/data/*.csv générés.")


if __name__ == "__main__":
    main()
