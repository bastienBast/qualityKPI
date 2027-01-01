"""Comprendre un run d'alerte v2 : bilan, fonctionnement de chaque algorithme, pourquoi une alerte (ou pas),
calibrage et précision — en une page HTML autonome.

Destiné à ceux qui règlent et surveillent les algorithmes, pas au traitement des alertes (écran des alertes de la
webapp). Le rapport s'écrit dans un fichier ou dans un dossier géré Dataiku (:func:`.dataiku_dss.run_alert_dataiku`,
argument ``dossier_rapport``).

::

    from qualikpi.alerting.explication import expliquer, pourquoi, rapport_html

    expl = expliquer(source, date_alerte="15/12/2026")            # calcule sans rien écrire
    pourquoi(expl, cai="012345", rd="27", zone="EU")               # une ligne par algorithme : alerte ou raison
    rapport_html(expl, "rapport_alerting.html", historique=regles_passees, statuts=alertes_qualifiees)

Tout repose sur le **journal** du run (:mod:`.journal`) : pour chaque algorithme, toutes les cases évaluées, avec
la première condition manquée.
"""
from __future__ import annotations

import html
import pathlib
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .journal import ALERTE, COUPE, DEJA_LEVEE, INACTIF
from .parametres import PAR_USINE, REGLES

BLEU, ROUGE, ORANGE, GRIS, VERT = "#2563eb", "#dc2626", "#ea580c", "#94a3b8", "#16a34a"
CLES = ["CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
#: tables annexes du journal (pas des algorithmes)
ANNEXES = {"delta_n", "DELTA_N_CLASSES", "COHORTE_TRIMESTRES"}
#: colonnes propres à un algorithme, gardées dans le journal complet (graphiques « pourquoi cette alerte »)
EXTRAS = [f"Z_M{k}" for k in range(6)] + ["S", "P", "RATIO", "PPM", "PPM_REF", "PPM_PROJETE", "PPM_MATURITE_REF",
                                          "YEAR_NUM", "TRIMESTRE_L", "AGE_MAX", "ARD_DAMAGE_GROUP_C"]
#: tables du journal enregistrées (dataset Dataiku ou CSV) -> nom par défaut
NOMS_JOURNAL = {"journal": "alert_journal_v2", "classes": "alert_journal_classes_v2",
                "trimestres": "alert_journal_trimestres_v2", "runs": "alert_journal_runs_v2"}
#: runs gardés dans les tables du journal
RUNS_GARDES = 26
#: colonne « valeur » de chaque algorithme (celle écrite dans VALUE)
VALEUR = {"DELTA_N": "DELTA_N", "CSBO": "CS", "CUSUM": "CUSUM", "EMERGENCE": "RATIO", "FUNNEL": "RATIO",
          "PROJECTION": "PPM_PROJETE", "PROJECTION_USINE": "PPM_PROJETE", "COHORTE": "RATIO", "COHORTE_PART": "RATIO"}
PRINCIPES = {
    "DELTA_N": ("Part du RD dans les retours du CAI, comparée à celle de son cluster sans le CAI (même zone, vie, "
                "classe d'âge). STAT : z sur 6 trimestres et z du dernier mois au-dessus du seuil, assez de retours "
                "le dernier mois. FIXE : retours en trop au-dessus du seuil, comme la v1."),
    "CSBO": "Retours Q / L / Z (ARD 3, 4, 9) du dernier mois, comparés à un seuil fixe.",
    "CUSUM": ("Part du RD comparée au propre passé du CAI (mois 6 à 17), à âge égal, mois après mois sur les 6 "
              "derniers mois ; cumul des écarts (z − 0,5). Repère une dérive lente."),
    "EMERGENCE": ("Retours du RD des 3 derniers mois comparés aux 12 précédents, à âge égal. Repère un RD qui "
                  "apparaît ou s'envole (999 = jamais vu avant)."),
    "FUNNEL": ("Taux brut du RD (retours / ventes sur 18 mois) comparé à celui du cluster sans le CAI ; limites "
               "selon le volume (funnel plot). Un CAI en fin de vie paraît plus haut."),
    "PROJECTION": ("3 dernières années de fabrication du CAI, rapportées aux ventes, comparées au cluster de la "
                   "même année (même âge) ; ppM projeté à 5 ans avec la courbe du cluster. Dérive dans la zone."),
    "PROJECTION_USINE": ("Comme PROJECTION, rapportée à la production de l'usine ; référence : le cluster toutes "
                         "usines. Dérive de l'usine."),
    "COHORTE": ("ppM d'un trimestre de fabrication (retours / production) comparé aux trimestres plus anciens du "
                "même CAI × usine, aux âges que tous ses pneus ont atteints ; test exact (binomial)."),
    "COHORTE_PART": ("Part du RD d'un trimestre de fabrication comparée aux autres fabrications du CAI, à âge égal, "
                     "par zone, sans production. Sur demande (alert_scope_v2)."),
}


@dataclass
class Explication:
    """Résultat d'un run v2 avec son journal. ``journal`` : {algorithme: cases évaluées} (+ tables annexes)."""

    detail: pd.DataFrame
    synthese: pd.DataFrame
    regles: pd.DataFrame
    journal: dict = field(default_factory=dict)
    date_alerte: str = ""
    date_chargement: object = None

    def algorithmes(self) -> list[str]:
        """Algorithmes qui ont tourné (dans l'ordre d'affichage)."""
        return [r for r in REGLES if r in self.journal]


def expliquer(source, date_chargement=None, date_alerte: str | None = None, defauts: dict | None = None
              ) -> Explication:
    """Calcule les alertes v2 sans rien écrire, avec le journal de toutes les cases."""
    import time

    from .run import calculer_alertes

    date_alerte = date_alerte or time.strftime("%d/%m/%Y")
    if date_chargement is None:
        date_chargement = source.derniere_date_chargement()
    journal: dict = {}
    detail, synthese, regles = calculer_alertes(source, date_chargement=date_chargement, date_alerte=date_alerte,
                                                version="v2", defauts=defauts, diagnostic=journal)
    return Explication(detail, synthese, regles, journal, date_alerte, date_chargement)


# =========================================================================== tables
def _cases(j: pd.DataFrame, regle: str) -> pd.DataFrame:
    """Colonnes communes d'un journal d'algorithme."""
    d = j.copy()
    for c in CLES:
        if c not in d.columns:
            d[c] = pd.NA
    if VALEUR.get(regle) in d.columns:
        d["VALEUR"] = d[VALEUR[regle]]
    elif "VALEUR" not in d.columns:
        d["VALEUR"] = np.nan
    for c in ("ALERTE", "AUTRES_OK"):
        if c in d.columns:
            d[c] = _booleen(d[c])
    with np.errstate(divide="ignore", invalid="ignore"):
        d["RAPPORT_AU_SEUIL"] = np.where(d["SEUIL_PRINCIPAL"] > 0, d["SCORE_PRINCIPAL"] / d["SEUIL_PRINCIPAL"], np.nan)
    d["RULE"] = regle
    garde = ["RULE"] + CLES + ["ALERTE", "RAISON", "VALEUR", "SCORE_PRINCIPAL", "SEUIL_PRINCIPAL", "RAPPORT_AU_SEUIL",
                               "AUTRES_OK", "PARAM_ID", "METHOD", "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS",
                               "OBSERVED", "EXPECTED", "RETURNS_MONTH", "REFERENCE", "INFO"] + EXTRAS
    return d.reindex(columns=garde)


def _booleen(s: pd.Series) -> pd.Series:
    """Booléens relus d'un CSV (« True » / « False ») ou d'un dataset."""
    if s.dtype == bool:
        return s
    return s.astype("string").str.strip().str.lower().isin(["true", "1", "oui", "yes"]).astype(bool)


def journal_complet(expl: Explication) -> pd.DataFrame:
    """Toutes les cases de tous les algorithmes, colonnes communes (une ligne par algorithme × case)."""
    morceaux = [_cases(expl.journal[r], r) for r in expl.algorithmes() if not expl.journal[r].empty]
    if not morceaux:
        return _cases(pd.DataFrame(columns=["SCORE_PRINCIPAL", "SEUIL_PRINCIPAL"]), "DELTA_N").iloc[0:0]
    return pd.concat(morceaux, ignore_index=True)


def bilan(expl: Explication) -> pd.DataFrame:
    """Une ligne par algorithme : cases évaluées, alertes, déjà levées, quasi-alertes, coupées, inactives."""
    j = journal_complet(expl)
    q = quasi_alertes(expl)
    lignes = []
    for r in REGLES:
        d = j[j["RULE"] == r]
        lignes.append({"ALGORITHME": r, "TOURNE": r in expl.journal, "PAR_USINE": r in PAR_USINE,
                       "CASES_EVALUEES": len(d), "ALERTES": int(d["ALERTE"].sum()),
                       "DEJA_LEVEES": int((d["RAISON"] == DEJA_LEVEE).sum()),
                       "QUASI_ALERTES": int((q["RULE"] == r).sum()) if not q.empty else 0,
                       "COUPEES": int((d["RAISON"] == COUPE).sum()), "INACTIVES": int((d["RAISON"] == INACTIF).sum())})
    return pd.DataFrame(lignes)


def pourquoi(expl: Explication, cai: str, rd: str, zone: str | None = None, usine: str | None = None,
             vie: str | None = None) -> pd.DataFrame:
    """Une ligne par algorithme pour une case : alerte, ou la condition manquée (avec les valeurs et le seuil).

    Les algorithmes par zone cherchent ``zone`` (toutes les zones si None) ; ceux par usine cherchent ``usine``
    (toutes si None). Une case absente du journal n'a pas été évaluée : pas de retour du RD chargé le dernier
    mois, pas assez d'historique, ou pas de ventes / production.
    """
    j = journal_complet(expl)
    cai, rd = str(cai).strip(), str(rd).strip()
    d = j[(j["CAI"].astype(str).str.strip() == cai) & (j["RD_DAMAGE_GROUP_C"].astype(str).str.strip() == rd)]
    if vie is not None:
        d = d[d["LIFE_TYPE"] == vie]
    lignes = []
    for r in REGLES:
        x = d[d["RULE"] == r]
        if r in PAR_USINE and usine is not None:
            x = x[x["PLANT_C"].astype(str) == str(usine)]
        if r not in PAR_USINE and zone is not None:
            x = x[x["GEOGRAPHIC_AREA_C"].astype(str) == str(zone)]
        if r not in expl.journal:
            lignes.append({"RULE": r, "ALERTE": False, "RAISON": "n'a pas tourné (coupé partout, sur demande ou sans "
                                                                  "données)"})
        elif x.empty:
            lignes.append({"RULE": r, "ALERTE": False, "RAISON": "case non évaluée (aucun retour du RD chargé le "
                                                                  "dernier mois, historique, ventes ou production "
                                                                  "insuffisants)"})
        else:
            lignes.extend(x.to_dict("records"))
    return pd.DataFrame(lignes).reindex(columns=journal_complet(expl).columns)


def quasi_alertes(expl: Explication, marge: float = 0.8) -> pd.DataFrame:
    """Cases qui passent toutes les autres conditions et dont le critère principal est entre ``marge`` et 100 %
    du seuil : ce qui sonnerait si l'on baissait un peu le seuil."""
    j = journal_complet(expl)
    m = ~j["ALERTE"].astype(bool) & j["AUTRES_OK"].fillna(False).astype(bool) & (j["RAISON"] != DEJA_LEVEE) & \
        j["RAPPORT_AU_SEUIL"].between(marge, 1.0)
    return j[m].sort_values("RAPPORT_AU_SEUIL", ascending=False).reset_index(drop=True)


def sensibilite(expl: Explication, facteurs=(0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.5)) -> pd.DataFrame:
    """Alertes qu'on aurait avec le seuil principal multiplié par chaque facteur (autres conditions inchangées,
    alertes déjà levées comprises). Une ligne par algorithme, une colonne par facteur."""
    j = journal_complet(expl)
    ok = j["AUTRES_OK"].fillna(False).astype(bool)
    lignes = []
    for r in expl.algorithmes():
        d = j[(j["RULE"] == r) & ok]
        ligne = {"ALGORITHME": r}
        for f in facteurs:
            ligne[f"×{f:g}"] = int((d["SCORE_PRINCIPAL"] > f * d["SEUIL_PRINCIPAL"]).sum())
        lignes.append(ligne)
    return pd.DataFrame(lignes)


def recouvrements(expl: Explication) -> pd.DataFrame:
    """Nombre de cases où deux algorithmes ont sonné ensemble (diagonale : alertes de l'algorithme)."""
    r = expl.regles
    if r is None or r.empty:
        return pd.DataFrame()
    r = r.copy()
    for c in CLES:
        if c not in r.columns:
            r[c] = pd.NA
    cle = r[CLES].astype("string").fillna("").agg("|".join, axis=1)
    presence = pd.crosstab(cle, r["RULE"]).clip(upper=1)
    presence = presence.reindex(columns=[x for x in REGLES if x in presence.columns])
    return presence.T.dot(presence)


def evolution(historique: pd.DataFrame | None) -> pd.DataFrame:
    """Alertes par date de run et par algorithme, d'après l'historique de alert_rule_v2."""
    if historique is None or historique.empty:
        return pd.DataFrame()
    h = historique.copy()
    h.columns = [str(c).upper() for c in h.columns]
    h["ALERT_DATE"] = pd.to_datetime(h["ALERT_DATE"], dayfirst=True, errors="coerce")
    return h.dropna(subset=["ALERT_DATE"]).pivot_table(index="ALERT_DATE", columns="RULE", values="CAI",
                                                        aggfunc="count", fill_value=0)


def precision(historique: pd.DataFrame | None, statuts: pd.DataFrame | None) -> pd.DataFrame:
    """Précision de chaque algorithme face aux qualifications des utilisateurs.

    ``historique`` : lignes de alert_rule_v2 (ALERT_DATE, RULE, CAI, GEOGRAPHIC_AREA_C, PLANT_C, RD_DAMAGE_GROUP_C,
    LIFE_TYPE) ; ``statuts`` : alertes qualifiées, mêmes clés (+ ALERT_DATE si connue), ALERT_STATUS (1 RAS, 2 à
    suivre, 3 action) et, s'il existe, ALERT_RELEVANT (Y / N). Jointure sur les clés et le mois de l'alerte.
    """
    if historique is None or historique.empty or statuts is None or statuts.empty:
        return pd.DataFrame()
    h, s = historique.copy(), statuts.copy()
    h.columns, s.columns = [str(c).upper() for c in h.columns], [str(c).upper() for c in s.columns]
    cles = [c for c in CLES if c in s.columns]
    for d in (h, s):
        for c in cles:
            d[c] = d[c].astype("string").str.strip().fillna("") if c in d.columns else ""
    if "ALERT_DATE" in s.columns:
        h["MOIS"] = pd.to_datetime(h["ALERT_DATE"], dayfirst=True, errors="coerce").dt.to_period("M").astype(str)
        s["MOIS"] = pd.to_datetime(s["ALERT_DATE"], dayfirst=True, errors="coerce").dt.to_period("M").astype(str)
        cles = cles + ["MOIS"]
    garde = cles + [c for c in ("ALERT_STATUS", "ALERT_RELEVANT") if c in s.columns]
    m = h.merge(s[garde].drop_duplicates(cles), on=cles, how="left")
    niveau = pd.to_numeric(m.get("ALERT_STATUS"), errors="coerce")
    m["QUALIFIEE"] = niveau.notna()
    m["N3"] = niveau == 3
    m["N23"] = niveau >= 2
    pert = m["ALERT_RELEVANT"].astype("string").str.upper().str.strip() if "ALERT_RELEVANT" in m.columns else \
        pd.Series(pd.NA, index=m.index, dtype="string")
    m["PERT_RENSEIGNE"], m["PERTINENTE"] = pert.isin(["Y", "N"]), pert == "Y"
    g = m.groupby("RULE")
    t = pd.DataFrame({"ALERTES": g.size(), "QUALIFIEES": g["QUALIFIEE"].sum()})
    q = m[m["QUALIFIEE"]].groupby("RULE")
    t["PART_NIVEAU_3"] = q["N3"].mean()
    t["PART_NIVEAU_2_OU_3"] = q["N23"].mean()
    p = m[m["PERT_RENSEIGNE"]].groupby("RULE")
    t["PART_PERTINENTES"] = p["PERTINENTE"].mean()
    t = t.reindex([r for r in REGLES if r in t.index])
    return t.reset_index().rename(columns={"RULE": "ALGORITHME"})



# =========================================================================== enregistrement du journal
def tables_du_journal(expl: Explication) -> dict[str, pd.DataFrame]:
    """Tables à enregistrer (voir :data:`NOMS_JOURNAL`), avec ALERT_DATE : journal complet, classes d'âge Delta N,
    trimestres COHORTE, et une ligne de description du run."""
    j = journal_complet(expl).assign(ALERT_DATE=expl.date_alerte)
    classes = expl.journal.get("DELTA_N_CLASSES", pd.DataFrame())
    trimestres = expl.journal.get("COHORTE_TRIMESTRES", pd.DataFrame())
    if not classes.empty:
        classes = classes.reindex(columns=["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE",
                                           "FAMILY_AGE", "OBSERVED", "EXPECTED", "DELTA_N"])
    if not trimestres.empty:
        trimestres = trimestres.reindex(columns=["CAI", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "TRIMESTRE",
                                                 "TRIMESTRE_L", "AGE_MAX", "OBSERVED", "X_REF", "P", "P_REF",
                                                 "PPM", "PPM_REF", "RATIO", "SIGMA"])
    runs = pd.DataFrame([{"ALERT_DATE": expl.date_alerte,
                          "DATE_CHARGEMENT": pd.Timestamp(expl.date_chargement).strftime("%d/%m/%Y"),
                          "ALGORITHMES": ";".join(expl.algorithmes()), "CASES": len(j),
                          "ALERTES": 0 if expl.regles is None else len(expl.regles)}])
    return {"journal": j, "classes": classes.assign(ALERT_DATE=expl.date_alerte),
            "trimestres": trimestres.assign(ALERT_DATE=expl.date_alerte), "runs": runs}


def ecrire_journal(stockage, expl: Explication, noms: dict | None = None, garder: int = RUNS_GARDES) -> dict:
    """Écrit les tables du journal dans ``stockage`` (datasets Dataiku, CSV…), en historique par ALERT_DATE (un
    run relancé le même jour remplace le précédent), en gardant les ``garder`` derniers runs."""
    from .stockage import historiser

    noms = {**NOMS_JOURNAL, **(noms or {})}
    ecrit = {}
    for cle, table in tables_du_journal(expl).items():
        if noms.get(cle):
            ecrit[noms[cle]] = historiser(stockage, noms[cle], table, ["ALERT_DATE"], garder_jours=garder)
    return ecrit


def lire_journal(stockage, noms: dict | None = None) -> dict[str, pd.DataFrame]:
    """Relit les tables du journal (vides si absentes)."""
    noms = {**NOMS_JOURNAL, **(noms or {})}
    tables = {}
    for cle, nom in noms.items():
        try:
            t = stockage.lire(nom)
        except Exception:  # noqa: BLE001 — table pas encore créée
            t = pd.DataFrame()
        t = t.copy()
        t.columns = [str(c).upper() for c in t.columns]
        tables[cle] = t
    return tables


def runs_disponibles(tables: dict[str, pd.DataFrame]) -> list[pd.Timestamp]:
    """Dates des runs enregistrés, la plus récente d'abord."""
    runs = tables.get("runs", pd.DataFrame())
    source = runs if not runs.empty else tables.get("journal", pd.DataFrame())
    if source.empty or "ALERT_DATE" not in source.columns:
        return []
    d = pd.to_datetime(source["ALERT_DATE"], dayfirst=True, errors="coerce").dropna().dt.normalize()
    return sorted(set(d), reverse=True)


def _numerique(df: pd.DataFrame, texte: set) -> pd.DataFrame:
    d = df.copy()
    for c in d.columns:
        if c not in texte and not pd.api.types.is_numeric_dtype(d[c]) and not pd.api.types.is_bool_dtype(d[c]):
            conv = pd.to_numeric(d[c], errors="coerce")
            if conv.notna().sum() >= d[c].notna().sum() * 0.99:
                d[c] = conv
    return d


def depuis_tables(tables: dict[str, pd.DataFrame], date=None) -> Explication:
    """Explication d'un run enregistré (le plus récent si ``date`` est None), pour les mêmes fonctions et
    graphiques que juste après le calcul."""
    from .v2 import synthese

    dates = runs_disponibles(tables)
    if not dates:
        raise ValueError("Aucun run enregistré dans le journal.")
    jour = pd.Timestamp(dates[0] if date is None else pd.to_datetime(date, dayfirst=True)).normalize()
    texte = set(CLES) | {"RULE", "RAISON", "METHOD", "REFERENCE", "INFO", "TRIMESTRE_L", "ARD_DAMAGE_GROUP_C",
                         "FAMILY_AGE", "ALERT_DATE", "ALGORITHMES", "DATE_CHARGEMENT"}

    def du_jour(t):
        if t is None or t.empty or "ALERT_DATE" not in t.columns:
            return pd.DataFrame()
        t = t[pd.to_datetime(t["ALERT_DATE"], dayfirst=True, errors="coerce").dt.normalize() == jour]
        return _numerique(t.reset_index(drop=True), texte)
    j = du_jour(tables.get("journal"))
    if j.empty:
        raise ValueError(f"Pas de journal pour le run du {jour:%d/%m/%Y}.")
    for c in ("ALERTE", "AUTRES_OK"):
        j[c] = _booleen(j[c])
    journal = {r: j[j["RULE"] == r].reset_index(drop=True) for r in REGLES if (j["RULE"] == r).any()}
    classes, trimestres = du_jour(tables.get("classes")), du_jour(tables.get("trimestres"))
    if not classes.empty:
        journal["DELTA_N_CLASSES"] = classes
    if not trimestres.empty:
        journal["COHORTE_TRIMESTRES"] = trimestres
    runs = du_jour(tables.get("runs"))
    chargement = pd.to_datetime(runs["DATE_CHARGEMENT"].iloc[0], dayfirst=True) if not runs.empty else jour
    regles = j[j["ALERTE"]].assign(VALUE=lambda d: d["VALEUR"], SCORE=lambda d: d["SCORE_PRINCIPAL"],
                                   ALERT_DATE=f"{jour:%d/%m/%Y}")
    return Explication(pd.DataFrame(), synthese(regles), regles, journal, f"{jour:%d/%m/%Y}", chargement)

# =========================================================================== figures (HTML et webapp)
def _go():
    import plotly.graph_objects as go

    return go


def _meme_case(j: pd.DataFrame, ligne, cles) -> pd.DataFrame:
    m = pd.Series(True, index=j.index)
    for c in cles:
        m &= j[c].astype(str) == str(ligne[c])
    return j[m]


def id_case(ligne) -> str:
    """« CAI 012345 · zone EU · RD 27 · vie N » (usine pour les algorithmes par usine)."""
    lieu = f"usine {ligne['PLANT_C']}" if ligne["RULE"] in PAR_USINE else f"zone {ligne['GEOGRAPHIC_AREA_C']}"
    return f"CAI {ligne['CAI']} · {lieu} · RD {ligne['RD_DAMAGE_GROUP_C']} · vie {ligne['LIFE_TYPE']}"


def figure_recouvrements(expl: Explication):
    rec = recouvrements(expl)
    if rec.empty:
        return None
    go = _go()
    f = go.Figure(go.Heatmap(z=rec.values, x=list(rec.columns), y=list(rec.index), colorscale="Blues",
                             text=rec.values, texttemplate="%{text}"))
    f.update_layout(height=120 + 32 * len(rec), title="Alertes communes à deux algorithmes (même case)")
    return f


def figure_evolution(historique: pd.DataFrame | None):
    ev = evolution(historique)
    if ev.empty:
        return None
    go = _go()
    f = go.Figure([go.Scatter(x=ev.index, y=ev[c], name=c, mode="lines+markers") for c in ev.columns])
    f.update_layout(height=320, title="Alertes par run (historique de alert_rule_v2)")
    return f


def tableau_reglages(expl: Explication, regle: str) -> pd.DataFrame:
    """Lignes de paramètres appliquées aux cases de l'algorithme (défaut = aucune ligne)."""
    j = journal_complet(expl)
    d = j[j["RULE"] == regle]
    if d.empty:
        return pd.DataFrame()
    return d.assign(PARAM_ID=d["PARAM_ID"].map(lambda v: "défaut" if pd.isna(v) else str(int(v)))).groupby(
        ["PARAM_ID", "METHOD"], dropna=False).agg(CASES=("CAI", "size"), THRESHOLD=("THRESHOLD", "first"),
                                                 Z_THRESHOLD=("Z_THRESHOLD", "first"),
                                                 MIN_RETURNS=("MIN_RETURNS", "first"),
                                                 ALERTES=("ALERTE", "sum")).reset_index()


def figure_raisons(expl: Explication, regle: str):
    j = journal_complet(expl)
    raisons = j.loc[j["RULE"] == regle, "RAISON"].value_counts()
    if raisons.empty:
        return None
    go = _go()
    f = go.Figure(go.Bar(x=raisons.values, y=raisons.index, orientation="h",
                         marker_color=[VERT if x == ALERTE else GRIS for x in raisons.index]))
    f.update_layout(height=180 + 34 * len(raisons), title="Issue des cases évaluées", yaxis=dict(automargin=True),
                    xaxis_title="cases")
    return f


def figure_distance(expl: Explication, regle: str):
    j = journal_complet(expl)
    d = j[j["RULE"] == regle]
    if d.empty:
        return None
    go = _go()
    x = d["RAPPORT_AU_SEUIL"].clip(-2, 5)
    f = go.Figure([go.Histogram(x=x[~d["ALERTE"]], name="pas d'alerte", marker_color=GRIS, nbinsx=40),
                   go.Histogram(x=x[d["ALERTE"]], name="alerte", marker_color=ROUGE, nbinsx=40)])
    f.add_vline(x=1, line_dash="dash", line_color=ROUGE, annotation_text="seuil")
    f.update_layout(height=280, barmode="stack", title="Critère principal / seuil (1 = seuil)",
                    xaxis_title="critère / seuil (borné entre -2 et 5)", yaxis_title="cases")
    return f


def figure_sensibilite(expl: Explication):
    s = sensibilite(expl)
    if s.empty:
        return None
    go = _go()
    fx = [c for c in s.columns if c.startswith("×")]
    f = go.Figure([go.Scatter(x=[float(c[1:]) for c in fx], y=s.loc[i, fx].to_numpy(dtype=float),
                              name=s.loc[i, "ALGORITHME"], mode="lines+markers") for i in s.index])
    f.add_vline(x=1, line_dash="dash", line_color=GRIS)
    f.update_layout(height=340, title="Sensibilité au seuil", xaxis_title="facteur appliqué au seuil",
                    yaxis_title="alertes")
    return f


def figure_case(expl: Explication, ligne):
    """Graphique du calcul, propre à l'algorithme, pour une ligne du journal complet."""
    go = _go()
    r = ligne["RULE"]
    j = expl.journal
    cz = ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
    cu = ["CAI", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]
    f = None
    if r == "DELTA_N" and "DELTA_N_CLASSES" in j:
        d = _meme_case(j["DELTA_N_CLASSES"], ligne, cz)
        if not d.empty:
            f = go.Figure([go.Bar(x=d["FAMILY_AGE"], y=d["OBSERVED"], name="observé", marker_color=ROUGE),
                           go.Bar(x=d["FAMILY_AGE"], y=d["EXPECTED"], name="attendu (cluster sans le CAI)",
                                  marker_color=GRIS)])
            f.update_layout(title="Retours du RD par classe d'âge", barmode="group")
    elif r == "CUSUM" and "Z_M0" in ligne and pd.notna(ligne.get("Z_M0")):
        z = [float(ligne.get(f"Z_M{k}") or 0) for k in range(5, -1, -1)]
        s, chemin = 0.0, []
        for v in z:
            s = max(0.0, s + v - 0.5)
            chemin.append(s)
        mois = [f"M-{k}" if k else "dernier mois" for k in range(5, -1, -1)]
        f = go.Figure([go.Bar(x=mois, y=z, name="z du mois", marker_color=GRIS),
                       go.Scatter(x=mois, y=chemin, name="cumul CUSUM", line=dict(color=ROUGE, width=3))])
        f.add_hline(y=float(ligne["SEUIL_PRINCIPAL"]), line_dash="dash", line_color=ROUGE, annotation_text="seuil")
        f.update_layout(title="Cumul des écarts, mois après mois")
    elif r == "COHORTE" and "COHORTE_TRIMESTRES" in j:
        d = _meme_case(j["COHORTE_TRIMESTRES"], ligne, cu).sort_values("TRIMESTRE")
        if not d.empty:
            f = go.Figure([go.Bar(x=d["TRIMESTRE_L"], y=d["PPM"], name="ppM du trimestre (aux âges atteints)",
                                  marker_color=ROUGE),
                           go.Scatter(x=d["TRIMESTRE_L"], y=d["PPM_REF"], name="ppM des trimestres plus anciens",
                                      mode="lines+markers", line=dict(color=GRIS))])
            f.update_layout(title="ppM par trimestre de fabrication testé")
    elif r == "FUNNEL" and "FUNNEL" in j and "S" in j["FUNNEL"].columns:
        d = j["FUNNEL"]
        d = d[(d["REFERENCE"] == ligne["REFERENCE"]) & (d["LIFE_TYPE"].astype(str) == str(ligne["LIFE_TYPE"]))
              & (d["RD_DAMAGE_GROUP_C"].astype(str) == str(ligne["RD_DAMAGE_GROUP_C"]))]
        d = d[pd.to_numeric(d["S"], errors="coerce") > 0]
        if not d.empty:
            ici = _meme_case(d, ligne, cz)
            f = go.Figure([go.Scatter(x=d["S"], y=1e6 * d["OBSERVED"] / d["S"], mode="markers", name="CAI du cluster",
                                      marker=dict(color=GRIS), text=d["CAI"]),
                           go.Scatter(x=ici["S"], y=1e6 * ici["OBSERVED"] / ici["S"], mode="markers", name="ce CAI",
                                      marker=dict(color=ROUGE, size=12))])
            if not ici.empty and pd.notna(ici["P"].iloc[0]):
                f.add_hline(y=1e6 * float(ici["P"].iloc[0]), line_dash="dash", line_color=BLEU,
                            annotation_text="taux du cluster")
            f.update_layout(title="Funnel plot : taux sur 18 mois selon le volume vendu", xaxis_title="ventes",
                            yaxis_title="ppM", xaxis_type="log")
    elif r in ("PROJECTION", "PROJECTION_USINE") and pd.notna(ligne.get("PPM_MATURITE_REF")):
        titre = "ppM projeté à 5 ans" + (f", cohorte {int(ligne['YEAR_NUM'])}" if pd.notna(ligne.get("YEAR_NUM"))
                                         else "")
        f = go.Figure(go.Bar(x=["ce CAI (projeté)", "cluster"], y=[ligne["PPM_PROJETE"], ligne["PPM_MATURITE_REF"]],
                             marker_color=[ROUGE, GRIS]))
        f.update_layout(title=titre)
    if f is None:                                    # par défaut : valeur face à l'attendu ou au seuil
        if pd.notna(ligne.get("EXPECTED")) and pd.notna(ligne.get("OBSERVED")):
            f = go.Figure(go.Bar(x=["observé", "attendu"], y=[ligne["OBSERVED"], ligne["EXPECTED"]],
                                 marker_color=[ROUGE, GRIS]))
            f.update_layout(title="Observé face à l'attendu")
        else:
            f = go.Figure(go.Bar(x=["valeur", "seuil"], y=[ligne["SCORE_PRINCIPAL"], ligne["SEUIL_PRINCIPAL"]],
                                 marker_color=[ROUGE, GRIS]))
            f.update_layout(title="Valeur face au seuil")
    f.update_layout(height=300)
    return f


def valeurs_case(ligne) -> pd.DataFrame:
    """Valeurs clés d'une case (une ligne), pour la fiche « pourquoi »."""
    v = {k: ligne.get(k) for k in ("VALEUR", "SCORE_PRINCIPAL", "SEUIL_PRINCIPAL", "OBSERVED", "EXPECTED",
                                   "RETURNS_MONTH", "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS", "PARAM_ID", "REFERENCE")}
    v["PARAM_ID"] = "défaut" if pd.isna(v["PARAM_ID"]) else str(int(v["PARAM_ID"]))
    v = {k: (round(float(x), 2) if isinstance(x, (int, float, np.floating)) and pd.notna(x) else x) for k, x in v.items()}
    return pd.DataFrame([v]).dropna(axis=1, how="all")


MESSAGE_PRECISION = ("À venir : fournir l'historique de alert_rule_v2 et les alertes qualifiées (clés de l'alerte, "
                     "ALERT_STATUS 1 / 2 / 3, ALERT_RELEVANT Y / N). Tant que les alertes v2 ne sont pas qualifiées "
                     "dans BI1_F_ALERT_BOARD, cette partie reste vide.")


# =========================================================================== HTML
def _fig(fig, premier: list) -> str:
    if fig is None:
        return ""
    inclure = premier[0]
    premier[0] = False
    fig.update_layout(template="plotly_white", font=dict(family="Arial, sans-serif", size=12),
                      margin=dict(l=10, r=10, t=45, b=35))
    return fig.to_html(full_html=False, include_plotlyjs=inclure, config={"displaylogo": False})


def _tableau(df: pd.DataFrame, n: int = 40) -> str:
    if df is None or df.empty:
        return "<p class='aide'>Aucune ligne.</p>"
    d = df.head(n).copy()
    for c in d.columns:
        if d[c].dtype == bool:
            d[c] = d[c].map({True: "oui", False: ""})
        elif pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].map(lambda v: "" if pd.isna(v) else (f"{v:,.2f}" if abs(v) < 100 else f"{v:,.0f}")
                            .replace(",", " "))
        else:
            d[c] = d[c].astype(object).where(d[c].notna(), "")
    return d.to_html(index=False, border=0, classes="tab", escape=True, na_rep="")


def _fiche_case(expl: Explication, ligne, premier: list) -> str:
    info = f"<p>{html.escape(str(ligne['INFO']))}</p>" if pd.notna(ligne.get("INFO")) else ""
    etat = ("<span class='ok'>alerte</span>" if ligne["ALERTE"] else
            f"<span class='non'>pas d'alerte : {html.escape(str(ligne['RAISON']))}</span>")
    return (f"<div class='fiche'><h4>{html.escape(id_case(ligne))} — {etat}</h4>{info}"
            f"{_tableau(valeurs_case(ligne))}{_fig(figure_case(expl, ligne), premier)}</div>")


def rapport_html(expl: Explication, chemin=None, historique: pd.DataFrame | None = None,
                 statuts: pd.DataFrame | None = None, cases: list[dict] | None = None, n_fiches: int = 5,
                 titre: str = "Alerting v2 — comprendre le run") -> str:
    """Page HTML autonome (Plotly inclus) ; l'écrit dans ``chemin`` si donné. Renvoie le HTML.

    ``historique`` : lignes de alert_rule_v2 des runs passés (évolution, précision) ; ``statuts`` : alertes
    qualifiées (précision, voir :func:`precision`) ; ``cases`` : cases à expliquer en plus, dicts de
    :func:`pourquoi` (cai, rd, zone, usine, vie) ; ``n_fiches`` : alertes détaillées par algorithme.
    """
    premier = [True]
    blocs, sommaire = [], []

    def section(ancre, t, contenu, aide=""):
        sommaire.append(f"<a href='#{ancre}'>{html.escape(t)}</a>")
        blocs.append(f"<h2 id='{ancre}'>{html.escape(t)}</h2>" + (f"<p class='aide'>{aide}</p>" if aide else "")
                     + contenu)

    j = journal_complet(expl)
    n_synth = 0 if expl.synthese is None else len(expl.synthese)
    n_decl = 0 if expl.regles is None else len(expl.regles)

    cartes = (f"<div class='cartes'><div><b>{html.escape(str(expl.date_alerte))}</b>date du run</div>"
              f"<div><b>{pd.Timestamp(expl.date_chargement):%d/%m/%Y}</b>dernier chargement</div>"
              f"<div><b>{n_synth}</b>alertes (synthèse)</div><div><b>{n_decl}</b>déclenchements d'algorithme</div>"
              f"<div><b>{len(j)}</b>cases évaluées</div></div>")
    contenu = (cartes + _tableau(bilan(expl).rename(columns={"TOURNE": "A_TOURNE"}))
               + _fig(figure_recouvrements(expl), premier) + _fig(figure_evolution(historique), premier))
    section("bilan", "1. Bilan du run", contenu, AIDES["bilan"])

    contenu = ""
    for r in REGLES:
        contenu += f"<h3>{r}</h3><p>{html.escape(PRINCIPES[r])}</p>"
        if r not in expl.journal:
            contenu += "<p class='aide'>N'a pas tourné (coupé partout, sur demande ou sans données).</p>"
            continue
        contenu += ("<h4>Réglages appliqués</h4>" + _tableau(tableau_reglages(expl, r)) + "<div class='deux'>"
                    + _fig(figure_raisons(expl, r), premier) + _fig(figure_distance(expl, r), premier) + "</div>")
    section("algos", "2. Les algorithmes", contenu, AIDES["algos"])

    contenu = ""
    for r in expl.algorithmes():
        a = j[(j["RULE"] == r) & j["ALERTE"]].sort_values("RAPPORT_AU_SEUIL", ascending=False).head(n_fiches)
        if a.empty:
            continue
        contenu += f"<h3>{r} ({int(((j['RULE'] == r) & j['ALERTE']).sum())} alerte(s), {len(a)} détaillée(s))</h3>"
        contenu += "".join(_fiche_case(expl, ligne, premier) for _, ligne in a.iterrows())
    section("pourquoi", "3. Pourquoi cette alerte", contenu or "<p class='aide'>Aucune alerte.</p>",
            AIDES["pourquoi"].format(n=n_fiches))

    non = j[~j["ALERTE"]].sort_values("RAPPORT_AU_SEUIL", ascending=False)
    contenu = _tableau(raisons_par_algorithme(expl), 80) + "<h3>Cases les plus proches du seuil, par algorithme</h3>"
    contenu += _tableau(non.groupby("RULE").head(5)[["RULE"] + CLES + ["RAISON", "SCORE_PRINCIPAL", "SEUIL_PRINCIPAL",
                                                                      "OBSERVED", "EXPECTED"]], 60)
    for c in cases or []:
        p = pourquoi(expl, **c)
        contenu += (f"<h3>Case demandée : {html.escape(', '.join(f'{k}={v}' for k, v in c.items()))}</h3>"
                    + _tableau(p[COLONNES_POURQUOI]))
        for _, ligne in p[p["CAI"].notna()].iterrows():
            contenu += _fiche_case(expl, ligne, premier)
    section("pas_alerte", "4. Pourquoi pas d'alerte", contenu, AIDES["pas_alerte"])

    q = quasi_alertes(expl)
    contenu = ("<h3>Quasi-alertes (80 à 100 % du seuil, autres conditions remplies)</h3>"
               + _tableau(q[COLONNES_QUASI], 50) + "<h3>Alertes selon le seuil (seuil principal × facteur)</h3>"
               + _tableau(sensibilite(expl)) + _fig(figure_sensibilite(expl), premier))
    section("calibrage", "5. Calibrage", contenu, AIDES["calibrage"])

    pr = precision(historique, statuts)
    section("precision", "6. Précision (boucle de retour)",
            _tableau(pr) if not pr.empty else f"<p class='aide'>{html.escape(MESSAGE_PRECISION)}</p>",
            AIDES["precision"])

    style = """<style>body{font-family:Arial,sans-serif;max-width:1400px;margin:24px auto;padding:0 16px;color:#1e293b}
h1{font-size:22px}h2{font-size:18px;margin-top:36px;border-bottom:1px solid #e2e8f0;padding-bottom:4px}
h3{font-size:15px;margin-top:22px}h4{font-size:13px;margin:6px 0}.aide{color:#64748b;font-size:13px}
.cartes{display:flex;gap:12px;flex-wrap:wrap;margin:8px 0}.cartes div{background:#f1f5f9;border-radius:8px;
padding:10px 14px;font-size:13px;min-width:150px}.cartes b{display:block;font-size:20px}
.deux{display:grid;grid-template-columns:1fr 1fr;gap:12px}.fiche{border:1px solid #e2e8f0;border-radius:8px;
padding:8px 12px;margin:10px 0}.ok{color:#dc2626;font-weight:bold}.non{color:#64748b}nav{position:sticky;top:0;
background:#fff;padding:6px 0;border-bottom:1px solid #e2e8f0;font-size:13px}nav a{margin-right:14px}
table.tab{border-collapse:collapse;font-size:12px}table.tab th,table.tab td{padding:3px 8px;border-bottom:1px solid
#e2e8f0;text-align:left}</style>"""
    page = (f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>{html.escape(titre)}</title>{style}"
            f"</head><body><h1>{html.escape(titre)}</h1><nav>{''.join(sommaire)}</nav>" + "".join(blocs)
            + "</body></html>")
    if chemin is not None:
        pathlib.Path(chemin).write_text(page, encoding="utf-8")
    return page


def raisons_par_algorithme(expl: Explication) -> pd.DataFrame:
    """Nombre de cases arrêtées par chaque condition, par algorithme (alertes non comprises)."""
    j = journal_complet(expl)
    return j[~j["ALERTE"]].groupby(["RULE", "RAISON"]).size().rename("CASES").reset_index()


COLONNES_POURQUOI = ["RULE", "GEOGRAPHIC_AREA_C", "PLANT_C", "LIFE_TYPE", "ALERTE", "RAISON", "SCORE_PRINCIPAL",
                     "SEUIL_PRINCIPAL", "OBSERVED", "EXPECTED", "PARAM_ID"]
COLONNES_QUASI = ["RULE"] + CLES + ["RAPPORT_AU_SEUIL", "SCORE_PRINCIPAL", "SEUIL_PRINCIPAL", "OBSERVED", "EXPECTED",
                                    "PARAM_ID"]
AIDES = {
    "bilan": ("Un algorithme qui sonne seul est moins sûr que plusieurs d'accord. Les alertes par usine (COHORTE, "
              "PROJECTION_USINE) ne se recoupent qu'entre elles : leur case n'a pas de zone."),
    "algos": ("Pour chacun : le principe, la ligne de paramètres appliquée (défaut = aucune ligne), l'issue de chaque "
              "case (première condition manquée) et la distance au seuil."),
    "pourquoi": "Les {n} alertes les plus nettes de chaque algorithme : valeurs, ligne de paramètres, graphique du calcul.",
    "pas_alerte": ("Pour chaque algorithme, combien de cases s'arrêtent à chaque condition. Une case absente n'a pas été "
                   "évaluée (aucun retour du RD chargé le dernier mois, ou pas assez d'historique)."),
    "calibrage": ("Seuil principal : z pour Delta N (STAT), EMERGENCE, FUNNEL, PROJECTION, COHORTE ; cumul pour CUSUM ; "
                  "retours Q/L/Z pour CSBO. La sensibilité compte aussi les alertes déjà levées ce mois."),
    "precision": "Part des alertes de chaque algorithme classées niveau 3 (action), niveau 2 ou 3, et jugées pertinentes.",
}


__all__ = ["AIDES", "Explication", "MESSAGE_PRECISION", "NOMS_JOURNAL", "PRINCIPES", "bilan", "depuis_tables",
           "ecrire_journal", "evolution", "expliquer", "figure_case", "figure_distance", "figure_evolution",
           "figure_raisons", "figure_recouvrements", "figure_sensibilite", "id_case", "journal_complet", "lire_journal",
           "pourquoi", "precision", "quasi_alertes", "raisons_par_algorithme", "rapport_html", "recouvrements",
           "runs_disponibles", "sensibilite", "tableau_reglages", "tables_du_journal", "valeurs_case"]
