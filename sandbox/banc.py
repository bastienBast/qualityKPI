"""Outils du banc d'essai qualikpi : affiche, pour un KPI, les entrées, les paramètres, le KPI et les sorties.

Utilisé par banc_essai.py (fenêtre interactive VS Code : cellules # %%).
"""
from __future__ import annotations

import math
from typing import Callable

import pandas as pd

from qualikpi import QualityKPI
from qualikpi.registry import REGISTRY

try:  # graphes en HTML autonome : s'affichent dans VS Code sans extension de rendu Plotly
    import plotly.io as pio

    pio.renderers.default = "notebook"
except ImportError:
    pass

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_colwidth", 60)

try:  # fenêtre interactive / notebook : jolis tableaux
    from IPython.display import Markdown, display

    def _titre(texte: str) -> None:
        display(Markdown(texte))

    def _tableau(df: pd.DataFrame) -> None:
        display(df)

except ImportError:  # simple terminal
    def _titre(texte: str) -> None:
        print("\n" + texte.replace("#", "").replace("**", "").strip())

    def _tableau(df: pd.DataFrame) -> None:
        print(df.to_string())


DATE_COLS = ("return_date", "prod_date", "period", "closed_date", "detection_date",
             "action_date", "deployment_date", "alert_date")

#: KPI qui ont besoin d'un dénominateur : ventes OU production (au moins une des deux).
#: Le catalogue de la librairie les range en « facultatives » car aucune des deux n'est imposée seule.
DENOMINATEUR_OBLIGATOIRE = {"ppm", "iqle", "law_l", "tev", "constant_exposure", "tev_compare", "funnel",
                            "mix_rate", "production_changepoint", "cusum", "chain_ladder"}

#: Bilan de toutes les exécutions (rempli par tester()).
JOURNAL: list[dict] = []


def decrire_table(nom: str, df: pd.DataFrame, n: int = 5) -> None:
    """Résumé d'une table d'entrée : taille, colonnes, période couverte, premières lignes."""
    dates = [f"{c} : {df[c].min():%Y-%m-%d} → {df[c].max():%Y-%m-%d}"
             for c in DATE_COLS if c in df.columns and pd.api.types.is_datetime64_any_dtype(df[c])
             and df[c].notna().any()]
    vides = {c: int(df[c].isna().sum()) for c in df.columns if df[c].isna().any()}
    _titre(f"**Table `{nom}`** — {len(df):,} lignes × {df.shape[1]} colonnes".replace(",", " "))
    print("Colonnes :", ", ".join(df.columns))
    if dates:
        print("Période  :", " | ".join(dates))
    if "quantity" in df.columns:
        print(f"Quantité totale : {df['quantity'].sum():,.0f}".replace(",", " "))
    if vides:
        print("Valeurs vides :", vides)
    _tableau(df.head(n))


def apercu_donnees(q: QualityKPI) -> None:
    """Toutes les tables chargées, telles que les KPI les voient (après mapping)."""
    _titre("## Données d'entrée chargées")
    for nom, df in q.tables.items():
        decrire_table(nom, df)


def tester(q: QualityKPI, nom: str, controle: Callable[[dict], float] | None = None,
           tolerance: float = 1e-6, n_lignes: int = 20, graphe: bool = True, **params):
    """Calcule un KPI et affiche : description, entrées, paramètres, KPI, sorties, graphe.

    ``controle`` : fonction facultative qui recalcule la valeur clé « à la main » à partir des
    tables (dict ``q.tables``) ; le résultat est comparé à la valeur de la librairie.
    """
    spec = REGISTRY[nom]
    _titre(f"## {spec.label} — `{nom}`")
    print(spec.description)

    # ---------------------------------------------------------------- entrées
    _titre("### Entrées")
    utiles = [t for t in (*spec.requires, *spec.optional) if t in q.tables]
    manquantes = [t for t in spec.requires if t not in q.tables]
    if nom in DENOMINATEUR_OBLIGATOIRE:
        print("Tables nécessaires :", ", ".join(spec.requires),
              "+ dénominateur obligatoire : sales OU production (au moins une)")
        if not any(t in q.tables for t in ("sales", "production")):
            manquantes.append("sales ou production")
    else:
        print("Tables nécessaires :", ", ".join(spec.requires) or "—",
              "| facultatives :", ", ".join(spec.optional) or "—")
    for t in utiles:
        decrire_table(t, q.tables[t], n=3)
    print("Paramètres passés :", params or "aucun (valeurs par défaut)")

    entree = {"kpi": nom, "params": str(params), "valeur": None, "unité": "", "contrôle": "",
              "avertissements": "", "erreur": ""}
    if manquantes:
        msg = f"tables manquantes : {manquantes}"
        print("⛔", msg)
        entree["erreur"] = msg
        JOURNAL.append(entree)
        return None

    # ---------------------------------------------------------------- calcul
    try:
        res = q.compute(nom, **params)
    except Exception as exc:  # noqa: BLE001
        print(f"❌ Erreur : {type(exc).__name__}: {exc}")
        entree["erreur"] = f"{type(exc).__name__}: {exc}"
        JOURNAL.append(entree)
        return None

    # ---------------------------------------------------------------- KPI
    _titre("### KPI")
    valeur = "—" if res.value is None else f"{res.value:,.4g}".replace(",", " ")
    _titre(f"**{res.label}** : **{valeur} {res.unit}**")
    entree.update(valeur=res.value, unité=res.unit, avertissements=" / ".join(res.warnings))
    for w in res.warnings:
        print("⚠️", w)
    if res.params:
        print("Paramètres effectifs :", res.params)

    if controle is not None:
        attendu = controle(q.tables)
        ok = (res.value is not None and attendu is not None
              and math.isclose(res.value, attendu, rel_tol=tolerance, abs_tol=tolerance))
        txt = f"recalcul à la main = {attendu:,.6g}".replace(",", " ")
        print(("✅ " if ok else "❌ ") + txt)
        entree["contrôle"] = "OK" if ok else f"ÉCART (attendu {attendu})"

    # ---------------------------------------------------------------- sorties
    _titre(f"### Sorties — tableau {len(res.table)} lignes × {res.table.shape[1]} colonnes")
    _tableau(res.table.head(n_lignes))
    if len(res.table) > n_lignes:
        print(f"… {len(res.table) - n_lignes} lignes de plus (res.table pour tout voir)")
    if res.meta:
        print("Infos complémentaires (meta) :")
        for k, v in res.meta.items():
            print(f"  - {k} : {v}")

    if graphe:
        try:
            res.plot().show()
        except Exception as exc:  # noqa: BLE001
            print(f"(pas de graphe : {exc})")

    JOURNAL.append(entree)
    return res


def bilan() -> pd.DataFrame:
    """Récapitulatif de tous les KPI testés dans la session."""
    df = pd.DataFrame(JOURNAL)
    if df.empty:
        return df
    absent = ("tables manquantes", "requise", "nécessaire", "il faut une table", "absentes de")

    def statut(r) -> str:
        if r["erreur"]:
            return "⏸ données absentes" if any(m in r["erreur"] for m in absent) else "❌ erreur"
        if r["contrôle"].startswith("ÉCART"):
            return "❌ contrôle"
        if r["valeur"] is None or pd.isna(r["valeur"]):
            return "⚠️ vide"
        return "✅"

    df["statut"] = df.apply(statut, axis=1)
    return df[["statut", "kpi", "valeur", "unité", "contrôle", "avertissements", "erreur", "params"]]


# -------------------------------------------------------------------- recalculs « à la main »
def _qte(df: pd.DataFrame) -> pd.Series:
    return df["quantity"].fillna(1) if "quantity" in df.columns else pd.Series(1, index=df.index)


def ctrl_ppm_production(t: dict) -> float:
    """ppm global = somme des retours / somme de la production × 1 000 000."""
    return _qte(t["returns"]).sum() / t["production"]["quantity"].sum() * 1e6


def ctrl_nff(t: dict) -> float:
    """% NFF = quantités NFF / quantités évaluées (NFF renseigné) × 100."""
    r = t["returns"][t["returns"]["no_fault_found"].notna()]
    q = _qte(r)
    return (q * r["no_fault_found"].astype(bool)).sum() / q.sum() * 100


def ctrl_cloture(t: dict) -> float:
    """Délai de clôture médian = médiane de (closed_date - return_date) en jours."""
    r = t["returns"]
    return float((r["closed_date"] - r["return_date"]).dt.days.median())


def ctrl_cout(t: dict) -> float:
    """Coût de non-qualité en % du CA = somme des coûts / somme du CA × 100."""
    return t["returns"]["cost"].sum() / t["sales"]["revenue"].sum() * 100
