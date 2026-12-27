"""Dive-in : quels critères des retours (pays, véhicule, kilométrage, client… jusqu'à ~200 colonnes) distinguent
les retours d'un périmètre suspect de ceux de sa référence ?

Principe commun aux quatre analyses
    - **Cible** : les retours du périmètre étudié, ``by`` = ``target`` (par défaut le CAI le plus retourné).
    - **Témoin** : les retours de la référence. Par défaut tous les autres retours (``within=None``) ; avec
      ``within="pcp"`` (ou toute autre colonne de regroupement), les autres valeurs de ``by`` du même groupe.
    - **Critères** : les colonnes de la table des retours (une colonne = un critère). Par défaut toutes, sauf les
      dates, identifiants, quantités et les colonnes ``by`` / ``within``. Les critères numériques (kilométrage…) sont
      découpés en ``bins`` classes de même effectif sur les retours témoins ; les critères à très nombreuses
      modalités gardent les ``max_levels`` − 1 plus fréquentes, le reste devient « autres ».
    - Ces critères ne sont connus que sur les retours (pas sur les ventes) : on compare donc la **composition** des
      retours cible / témoin, pas des taux.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
from scipy.stats import binom

from .._utils import as_list, isin_codes, qty
from ..registry import kpi
from ..result import KPIResult
from ._stats import cramer_v, fr, sigma_from_p

CATEGORY = "Dive-in"
TECHNICAL = {"return_id", "return_date", "prod_date", "closed_date", "detection_date", "quantity", "lot_id"}
MISSING = "(non renseigné)"
OTHERS = "autres"

COMMON_PARAMS = {
    "by": {"type": "string", "default": "reference", "description": "Colonne qui définit la cible (ex. CAI)."},
    "target": {"type": ["string", "number", "array", "null"], "default": None,
               "description": "Valeur(s) de 'by' étudiée(s). Défaut : la plus retournée."},
    "within": {"type": ["string", "null"], "default": None,
               "description": "Colonne de regroupement (ex. 'pcp') : témoin = autres valeurs de 'by' du même "
                              "groupe. null (défaut) : tous les autres retours."},
    "criteria": {"type": ["array", "null"], "items": {"type": "string"}, "default": None,
                 "description": "Critères à étudier. Défaut : toutes les colonnes utiles de la table des retours."},
    "max_levels": {"type": "integer", "default": 30, "description": "Modalités gardées par critère."},
    "bins": {"type": "integer", "default": 5, "description": "Classes pour les critères numériques."},
}


# --------------------------------------------------------------------------- outils communs
def split_target(returns: pd.DataFrame, by: str = "reference", target=None, within: str | None = None):
    """Sépare les retours en cible et témoin.

    Retourne ``(cible, témoin, infos)`` ; ``infos`` contient ``target`` (valeurs), ``target_label``,
    ``reference_label`` et ``within_values``.
    """
    if by not in returns.columns:
        raise KeyError(f"colonne '{by}' absente de la table des retours.")
    if target is None:
        target = returns.assign(_q=qty(returns)).groupby(by)["_q"].sum().idxmax()
    tv = as_list(target)
    tmask = isin_codes(returns[by], tv)
    if tmask.any() and not returns[by].isin(tv).any():   # cible donnée en nombre : on garde les codes réels
        tv = sorted(returns.loc[tmask, by].dropna().unique().tolist(), key=str)
    if not tmask.any():
        raise ValueError(f"aucun retour pour {by} = {tv}.")
    label_t = f"{by} {', '.join(map(str, tv))}"
    wv = None
    if within and within in returns.columns and within != by:
        wv = sorted(returns.loc[tmask, within].dropna().unique().tolist(), key=str)
        rmask = returns[within].isin(wv) & ~tmask
        label_r = f"autres {by} de {within} {', '.join(map(str, wv))}"
    else:
        rmask = ~tmask
        label_r = f"autres {by}"
    if not rmask.any():
        raise ValueError(f"aucun retour témoin ({label_r}) à comparer à {label_t}.")
    return returns[tmask], returns[rmask], {"target": tv, "target_label": label_t, "reference_label": label_r,
                                            "within_values": wv}


def candidate_criteria(df: pd.DataFrame, criteria=None, exclude=()) -> list[str]:
    """Critères étudiés : ceux demandés, sinon toutes les colonnes utiles (pas les dates, identifiants, quantités,
    ni les colonnes de texte libre où presque chaque ligne a sa propre valeur)."""
    if criteria is not None:
        crit = as_list(criteria)
        missing = [c for c in crit if c not in df.columns]
        if missing:
            raise KeyError(f"critère(s) absent(s) de la table des retours : {missing}")
        return crit
    out = []
    for c in df.columns:
        if c in TECHNICAL or c in exclude or c.startswith("_"):
            continue
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s):
            continue
        if not pd.api.types.is_numeric_dtype(s) and s.nunique() > 0.5 * max(len(s), 1) and s.nunique() > 50:
            continue                                     # identifiant ou texte libre
        out.append(c)
    return out


def _nice(x: float) -> float:
    """Arrondi à deux chiffres significatifs (11 119 -> 11 000) : des bornes de classes lisibles."""
    if x == 0 or not np.isfinite(x):
        return x
    k = int(np.floor(np.log10(abs(x)))) - 1
    return float(np.round(x / 10 ** k) * 10 ** k)


def _edges(s: pd.Series, bins: int) -> np.ndarray:
    q = np.unique(np.nanquantile(s.astype(float), np.linspace(0, 1, bins + 1)))
    inner = q[1:-1] if len(q) > 2 else np.array([])
    return np.unique([_nice(x) for x in inner])


def _bin_labels(edges: np.ndarray) -> list[str]:
    if len(edges) == 0:
        return ["toutes valeurs"]
    nd = 0 if np.nanmax(np.abs(edges)) >= 100 else 1
    labs = [f"< {fr(edges[0], nd)}"]
    labs += [f"{fr(a, nd)} – {fr(b, nd)}" for a, b in zip(edges[:-1], edges[1:])]
    labs += [f"≥ {fr(edges[-1], nd)}"]
    return labs


def is_numeric_criterion(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) and s.nunique() > 10


def categorize(series: list[pd.Series], basis: pd.Series, bins: int = 5, max_levels: int = 30) -> list[pd.Series]:
    """Met un critère au même format catégoriel pour plusieurs populations.

    ``basis`` (en général les retours témoins) fixe les classes des critères numériques et les modalités gardées.
    """
    if is_numeric_criterion(basis):
        edges = _edges(basis.dropna(), bins)
        labels = _bin_labels(edges)
        out = []
        for s in series:
            k = np.searchsorted(edges, s.astype(float).to_numpy(), side="right")
            lab = np.array(labels, dtype=object)[np.clip(k, 0, len(labels) - 1)]
            out.append(pd.Series(np.where(s.isna(), MISSING, lab), index=s.index, dtype=object))
        return out
    allv = pd.concat([s.astype("object") for s in series])
    keep = allv.where(allv.notna(), MISSING).astype(str).value_counts().index[: max(max_levels - 1, 1)]
    res = []
    for s in series:
        v = s.astype("object").where(s.notna(), MISSING).astype(str)
        res.append(v.where(v.isin(keep), OTHERS))
    return res


def _counts(cat: pd.Series, w: pd.Series) -> pd.Series:
    return w.groupby(cat.to_numpy()).sum()


def _modality_stats(ct: pd.Series, cr: pd.Series, n_t: float, n_r: float) -> pd.DataFrame:
    """Part de chaque modalité dans la cible et le témoin, sur-représentation et sigma (binomial conditionnel)."""
    d = pd.concat([ct.rename("n_target"), cr.rename("n_reference")], axis=1).fillna(0.0)
    d["share_target"] = d["n_target"] / n_t
    d["share_reference"] = d["n_reference"] / n_r
    d["lift"] = d["share_target"] / d["share_reference"].where(d["share_reference"] > 0)
    p = binom.sf(d["n_target"] - 1, d["n_target"] + d["n_reference"], n_t / (n_t + n_r))
    d["p_value"] = p
    d["sigma"] = sigma_from_p(p)
    return d


# =========================================================================== 1. classement des critères
@kpi(
    "criteria_screening",
    label="Dive-in : classement des critères",
    description="Teste chaque critère des retours (pays, véhicule, kilométrage…) : sa répartition diffère-t-elle "
                "entre les retours du périmètre étudié et ceux de la référence ? Classe les critères par force "
                "d'écart et donne pour chacun la modalité qui ressort.",
    requires=("returns",), category=CATEGORY,
    params={**COMMON_PARAMS, "alpha": {"type": "number", "default": 0.01,
                                       "description": "Seuil, corrigé par le nombre de critères testés."}},
)
def criteria_screening(returns, by="reference", target=None, within=None, criteria=None, max_levels=30, bins=5,
                       alpha=0.01) -> KPIResult:
    """Classement automatique des critères : lesquels distinguent vraiment les retours de la cible ?

    Ce que le KPI regarde
        Pour chaque critère : tableau croisé modalité × population (cible / témoin), force du lien (V de Cramér,
        0 = même répartition, 1 = répartitions sans rien en commun) et test du χ². Avec des centaines de critères,
        quelques-uns sortiraient par hasard : un critère n'est « significatif » que si sa p-value est inférieure à
        ``alpha`` divisé par le nombre de critères testés (correction de Bonferroni).
        Pour chaque critère, la modalité qui ressort le plus (part dans la cible × log de la sur-représentation)
        avec sa part dans la cible et dans le témoin.

    Entrées
        - ``returns`` : ``by``, ``within`` (optionnel), ``quantity`` (optionnel), et les colonnes de critères.

    Sortie (``table``, une ligne par critère, triée par V de Cramér décroissant)
        ``criterion``, ``cramer_v``, ``p_value``, ``significant``, ``top_modality``, ``share_target``,
        ``share_reference``, ``lift`` (part cible / part témoin), ``sigma`` (sur-représentation de la modalité),
        ``n_levels``. ``value`` = nombre de critères significatifs. ``meta`` : ``target_label``,
        ``reference_label``, ``n_target``, ``n_reference``, ``significant``, ``headline``.
    """
    T, R, info = split_target(returns, by, target, within)
    crits = candidate_criteria(returns, criteria, exclude=(by, within))
    wt, wr = qty(T), qty(R)
    n_t, n_r = float(wt.sum()), float(wr.sum())
    rows = []
    for c in crits:
        ct_cat, cr_cat = categorize([T[c], R[c]], R[c], bins, max_levels)
        ct, cr = _counts(ct_cat, wt), _counts(cr_cat, wr)
        v, p = cramer_v(pd.concat([ct, cr], axis=1).fillna(0.0))
        m = _modality_stats(ct, cr, n_t, n_r)
        over = m[m["lift"] > 1]
        if len(over):
            top = (over["share_target"] * np.log(over["lift"])).idxmax()
        else:
            top = m["share_target"].idxmax()
        rows.append({"criterion": c, "cramer_v": v, "p_value": p, "top_modality": top,
                     "share_target": m.at[top, "share_target"], "share_reference": m.at[top, "share_reference"],
                     "lift": m.at[top, "lift"], "sigma": m.at[top, "sigma"], "n_levels": len(m)})
    t = pd.DataFrame(rows, columns=["criterion", "cramer_v", "p_value", "top_modality", "share_target",
                                    "share_reference", "lift", "sigma", "n_levels"])
    t["significant"] = t["p_value"] < alpha / max(len(t), 1)
    t = t.sort_values("cramer_v", ascending=False).reset_index(drop=True)
    t = t[["criterion", "cramer_v", "p_value", "significant", "top_modality", "share_target", "share_reference",
           "lift", "sigma", "n_levels"]]
    sig = t[t["significant"]]
    if len(sig):
        lst = "; ".join(f"{c} ({m} : {fr(100 * a, 0)} % contre {fr(100 * b, 0)} %)" for c, m, a, b in
                        sig[["criterion", "top_modality", "share_target", "share_reference"]].head(3).values)
        head = (f"{len(sig)} critère(s) sur {len(t)} distinguent les retours de {info['target_label']} de ceux des "
                f"{info['reference_label']} : {lst}{'…' if len(sig) > 3 else ''}.")
    else:
        head = (f"Aucun critère ne distingue les retours de {info['target_label']} de ceux des "
                f"{info['reference_label']} ({len(t)} critères testés).")
    return KPIResult(
        "criteria_screening", t, float(len(sig)), "critères", f"Dive-in — critères qui distinguent "
                                                             f"{info['target_label']}", "",
        dict(by=by, target=info["target"], within=within, alpha=alpha, bins=bins, max_levels=max_levels),
        meta={**info, "n_target": n_t, "n_reference": n_r, "significant": sig["criterion"].tolist(),
              "headline": head},
        plot_defaults={"kind": "screening", "top": 15})


# =========================================================================== 2. strates influentes
def representatives(R: pd.DataFrame, crits: list[str], redundancy: float = 0.6, bins: int = 5, max_levels: int = 30,
                    limit: int | None = None) -> tuple[list[str], dict[str, str]]:
    """Garde un seul critère par groupe de critères liés (V de Cramér > ``redundancy`` sur les retours témoins).

    Les critères sont parcourus dans l'ordre donné (du plus discriminant au moins discriminant) : chaque critère
    lié à un critère déjà gardé est représenté par lui. Retourne (critères gardés, {critère écarté: représentant}).
    """
    kept, cats, represented = [], {}, {}
    for c in crits:
        cat = categorize([R[c]], R[c], bins, max_levels)[0]
        link = None
        for k in kept:
            v, _ = cramer_v(pd.crosstab(cat, cats[k]))
            if v > redundancy:
                link = k
                break
        if link is None:
            kept.append(c)
            cats[c] = cat
            if limit and len(kept) >= limit:
                break
        else:
            represented[c] = link
    return kept, represented


@kpi(
    "influential_strata",
    label="Dive-in : strates influentes",
    description="Cherche les combinaisons d'un ou deux critères (ex. modèle véhicule × code défaut) qui concentrent "
                "les retours du périmètre étudié alors qu'elles sont rares dans la référence.",
    requires=("returns",), category=CATEGORY,
    params={**COMMON_PARAMS,
            "max_criteria": {"type": "integer", "default": 6, "description": "Critères combinés (les plus forts)."},
            "redundancy": {"type": "number", "default": 0.6,
                           "description": "Au-delà de ce V de Cramér, deux critères sont redondants."},
            "min_share": {"type": "number", "default": 0.1,
                          "description": "Part minimum des retours de la cible dans la strate."},
            "min_lift": {"type": "number", "default": 1.5, "description": "Sur-représentation minimum."},
            "top": {"type": "integer", "default": 10}},
)
def influential_strata(returns, by="reference", target=None, within=None, criteria=None, max_levels=30, bins=5,
                       max_criteria=6, redundancy=0.6, min_share=0.1, min_lift=1.5, top=10) -> KPIResult:
    """Strates influentes : quelle combinaison de critères concentre le problème ?

    Ce que le KPI regarde
        1. Les critères significatifs du classement (:func:`criteria_screening`), du plus fort au plus faible.
        2. Un seul critère par groupe de critères liés (pays / climat / réseau…) : sinon la même population
           ressortirait trois fois sous trois noms.
        3. Toutes les strates d'une modalité, puis de deux modalités de critères différents : part des retours de
           la cible dans la strate, part des retours témoins, sur-représentation (lift) et sigma.
        4. Classement par « part cible × log(lift) » : une strate qui pèse lourd ET qui est rare dans la référence.

    Entrées
        - ``returns`` : ``by``, ``within`` (optionnel), ``quantity`` (optionnel), colonnes de critères.

    Sortie (``table``, une ligne par strate, triée par score décroissant)
        ``strata`` (texte « critère = modalité × … »), ``criterion_1``, ``value_1``, ``criterion_2``, ``value_2``,
        ``n_target``, ``share_target``, ``share_reference``, ``lift``, ``sigma``, ``score``.
        ``value`` = nombre de strates retenues. ``meta`` : ``criteria`` (combinés), ``represented`` (critère écarté
        -> critère qui le représente), ``target_label``, ``reference_label``, ``headline``.
    """
    scr = criteria_screening(returns, by, target, within, criteria, max_levels, bins)
    T, R, info = split_target(returns, by, target, within)
    sig = scr.table.loc[scr.table["significant"], "criterion"].tolist()
    reps, represented = representatives(R, sig, redundancy, bins, max_levels, limit=max_criteria)
    wt, wr = qty(T), qty(R)
    n_t, n_r = float(wt.sum()), float(wr.sum())
    cats = {c: categorize([T[c], R[c]], R[c], bins, max_levels) for c in reps}
    found = []

    def add(conds, mt, mr):
        a, b = float(wt[mt].sum()), float(wr[mr].sum())
        st, sr = a / n_t, b / n_r
        lift = st / sr if sr > 0 else np.inf
        p = binom.sf(a - 1, a + b, n_t / (n_t + n_r))
        found.append({"conds": conds, "n_target": a, "share_target": st, "share_reference": sr, "lift": lift,
                      "sigma": float(sigma_from_p(p))})

    for c in reps:
        for v in cats[c][0].unique():
            add([(c, v)], (cats[c][0] == v).to_numpy(), (cats[c][1] == v).to_numpy())
    for c1, c2 in itertools.combinations(reps, 2):
        t1, r1 = cats[c1]
        t2, r2 = cats[c2]
        for v1 in t1.unique():
            m1t, m1r = (t1 == v1).to_numpy(), (r1 == v1).to_numpy()
            if wt[m1t].sum() / n_t < min_share:
                continue
            for v2 in t2[m1t].unique():
                add([(c1, v1), (c2, v2)], m1t & (t2 == v2).to_numpy(), m1r & (r2 == v2).to_numpy())

    cols = ["strata", "criterion_1", "value_1", "criterion_2", "value_2", "n_target", "share_target",
            "share_reference", "lift", "sigma", "score"]
    df = pd.DataFrame(found)
    if len(df):
        df = df[(df["share_target"] >= min_share) & (df["lift"] >= min_lift)].copy()
    if len(df):
        lift_c = df["lift"].clip(upper=1000.0)
        df["score"] = df["share_target"] * np.log(lift_c)
        df = df.sort_values("score", ascending=False).head(top)
        df["strata"] = [" × ".join(f"{c} = {v}" for c, v in conds) for conds in df["conds"]]
        df["criterion_1"] = [conds[0][0] for conds in df["conds"]]
        df["value_1"] = [conds[0][1] for conds in df["conds"]]
        df["criterion_2"] = [conds[1][0] if len(conds) > 1 else None for conds in df["conds"]]
        df["value_2"] = [conds[1][1] if len(conds) > 1 else None for conds in df["conds"]]
        t = df[cols].reset_index(drop=True)
        best = t.iloc[0]
        head = (f"« {best['strata']} » concentre {fr(100 * best['share_target'], 0)} % des retours de "
                f"{info['target_label']} contre {fr(100 * best['share_reference'], 1)} % pour les "
                f"{info['reference_label']} (×{fr(min(best['lift'], 999))}).")
    else:
        t = pd.DataFrame(columns=cols)
        head = f"Aucune strate ne concentre nettement les retours de {info['target_label']}."
    return KPIResult(
        "influential_strata", t, float(len(t)), "strates", f"Dive-in — strates influentes de {info['target_label']}",
        "", dict(by=by, target=info["target"], within=within, max_criteria=max_criteria, redundancy=redundancy,
                 min_share=min_share, min_lift=min_lift),
        meta={**info, "criteria": reps, "represented": represented, "headline": head},
        plot_defaults={"kind": "strata"})


# =========================================================================== 3. corrélations entre critères
@kpi(
    "criteria_correlation",
    label="Dive-in : corrélations entre critères",
    description="Mesure le lien entre chaque paire de critères des retours (V de Cramér) et regroupe ceux qui "
                "disent la même chose (pays / climat / réseau, constructeur / modèle…), pour ne pas conclure trois "
                "fois au même effet.",
    requires=("returns",), category=CATEGORY,
    params={"criteria": COMMON_PARAMS["criteria"],
            "by": {"type": ["string", "null"], "default": None,
                   "description": "Avec 'target' : limite aux critères qui distinguent la cible."},
            "target": COMMON_PARAMS["target"], "within": COMMON_PARAMS["within"],
            "max_criteria": {"type": "integer", "default": 20},
            "threshold": {"type": "number", "default": 0.6, "description": "V au-delà duquel deux critères sont liés."},
            "max_levels": COMMON_PARAMS["max_levels"], "bins": COMMON_PARAMS["bins"]},
)
def criteria_correlation(returns, criteria=None, by=None, target=None, within=None, max_criteria=20,
                         threshold=0.6, max_levels=30, bins=5) -> KPIResult:
    """Corrélations entre critères : lesquels sont redondants ?

    Ce que le KPI regarde
        Pour chaque paire de critères, le V de Cramér sur l'ensemble des retours (0 = indépendants, 1 = l'un
        détermine l'autre). Les critères liés au-delà de ``threshold`` forment des groupes (composantes connexes) :
        dans un groupe, un seul critère suffit pour conclure.
        Critères étudiés : ``criteria`` ; sinon, si ``by`` est donné, les critères significatifs du classement de la
        cible ; sinon les ``max_criteria`` premières colonnes utiles.

    Entrées
        - ``returns`` : colonnes de critères (+ ``by`` / ``within`` si on part du classement).

    Sortie (``table``, une ligne par paire de critères, triée par V décroissant)
        ``criterion_a``, ``criterion_b``, ``cramer_v``, ``linked`` (V > ``threshold``).
        ``value`` = nombre de groupes de critères liés. ``meta`` : ``criteria`` (ordre d'affichage, groupes côte à
        côte), ``groups``, ``headline``.
    """
    if criteria is None and by:
        scr = criteria_screening(returns, by, target, within, None, max_levels, bins)
        crits = scr.table.loc[scr.table["significant"], "criterion"].tolist() or scr.table["criterion"].tolist()
    else:
        crits = candidate_criteria(returns, criteria)
    crits = crits[:max_criteria]
    if len(crits) < 2:
        raise ValueError("criteria_correlation : au moins deux critères sont nécessaires.")
    cats = {c: categorize([returns[c]], returns[c], bins, max_levels)[0] for c in crits}
    rows = []
    for a, b in itertools.combinations(crits, 2):
        v, _ = cramer_v(pd.crosstab(cats[a], cats[b]))
        rows.append({"criterion_a": a, "criterion_b": b, "cramer_v": v, "linked": v > threshold})
    t = pd.DataFrame(rows).sort_values("cramer_v", ascending=False).reset_index(drop=True)
    # groupes de critères liés (composantes connexes du graphe V > seuil)
    parent = {c: c for c in crits}

    def find(c):
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    for a, b in t.loc[t["linked"], ["criterion_a", "criterion_b"]].values:
        parent[find(a)] = find(b)
    comps: dict[str, list[str]] = {}
    for c in crits:
        comps.setdefault(find(c), []).append(c)
    groups = [g for g in comps.values() if len(g) > 1]
    order = [c for g in sorted(comps.values(), key=len, reverse=True) for c in g]
    if groups:
        head = (f"{len(groups)} groupe(s) de critères liés (V > {fr(threshold)}) : "
                + " ; ".join(" / ".join(g) for g in groups) + ". Un seul critère par groupe suffit pour conclure.")
    else:
        head = f"Aucun groupe de critères liés (V > {fr(threshold)}) parmi les {len(crits)} critères étudiés."
    return KPIResult(
        "criteria_correlation", t, float(len(groups)), "groupes", "Dive-in — corrélations entre critères", "",
        dict(criteria=crits, threshold=threshold),
        meta={"criteria": order, "groups": groups, "headline": head},
        plot_defaults={"kind": "cramer_map", "criteria": order, "threshold": threshold})


# =========================================================================== 4. parcours des retours (Sankey)
@kpi(
    "returns_flow",
    label="Dive-in : parcours des retours (Sankey)",
    description="Suit les retours du périmètre étudié d'un critère à l'autre (ex. pays → constructeur → "
                "kilométrage → défaut) et met en évidence le chemin sur-représenté par rapport à la référence.",
    requires=("returns",), category=CATEGORY,
    params={**COMMON_PARAMS,
            "steps": {"type": ["array", "null"], "items": {"type": "string"}, "default": None,
                      "description": "Critères du parcours, dans l'ordre. Défaut : les 4 plus discriminants."},
            "top": {"type": "integer", "default": 5, "description": "Modalités gardées par étape (le reste : autres)."},
            "min_lift": {"type": "number", "default": 1.5,
                         "description": "Sur-représentation à partir de laquelle une modalité est mise en évidence."}},
)
def returns_flow(returns, by="reference", target=None, within=None, criteria=None, max_levels=30, bins=5,
                 steps=None, top=5, min_lift=1.5) -> KPIResult:
    """Parcours des retours : par quels critères passent les retours de la cible ?

    Ce que le KPI regarde
        Les retours de la cible, répartis étape par étape selon les critères ``steps`` (par défaut les 4 critères
        les plus discriminants du classement, significatifs d'abord, un seul par groupe de critères liés). Chaque modalité est comparée au
        témoin : celles sur-représentées (lift ≥ ``min_lift``) sont mises en évidence, ainsi que les liens qui les
        relient. Le « chemin principal » est la combinaison complète la plus fréquente parmi celles dont toutes les
        modalités sont sur-représentées.

    Entrées
        - ``returns`` : ``by``, ``within`` (optionnel), ``quantity`` (optionnel), colonnes ``steps``.

    Sortie (``table``, une ligne par lien entre deux étapes)
        ``step_from``, ``value_from``, ``step_to``, ``value_to``, ``returns``, ``highlighted``.
        ``value`` = part des retours de la cible sur le chemin principal (%). ``meta`` : ``steps``, ``lifts``
        (sur-représentation de chaque modalité), ``main_path``, ``headline``.
    """
    T, R, info = split_target(returns, by, target, within)
    if steps is None:
        scr = criteria_screening(returns, by, target, within, criteria, max_levels, bins)
        # critères significatifs d'abord, puis les suivants du classement si moins de deux étapes
        ordered = scr.table.sort_values(["significant", "cramer_v"], ascending=[False, False])["criterion"].tolist()
        steps, _ = representatives(R, ordered, 0.6, bins, max_levels, limit=4)
    steps = as_list(steps)
    if len(steps) < 2:
        raise ValueError("returns_flow : au moins deux étapes (critères) sont nécessaires.")
    for c in steps:
        if c not in returns.columns:
            raise KeyError(f"returns_flow : critère '{c}' absent de la table des retours.")
    wt, wr = qty(T), qty(R)
    n_t, n_r = float(wt.sum()), float(wr.sum())
    D, lifts = pd.DataFrame(index=T.index), {}
    for c in steps:
        ct, cr = categorize([T[c], R[c]], R[c], bins, max_levels)
        keep = _counts(ct, wt).sort_values(ascending=False).index[:top]
        ct, cr = ct.where(ct.isin(keep), OTHERS), cr.where(cr.isin(keep), OTHERS)
        m = _modality_stats(_counts(ct, wt), _counts(cr, wr), n_t, n_r)
        lifts[c] = {k: (None if not np.isfinite(v) else float(v)) for k, v in m["lift"].items()}
        D[c] = ct
    D["_w"] = wt.to_numpy()
    hot = {c: {k for k, v in lifts[c].items() if (v is None or v >= min_lift) and k != OTHERS} for c in steps}
    rows = []
    for a, b in zip(steps, steps[1:]):
        g = D.groupby([a, b])["_w"].sum()
        for (va, vb), n in g.items():
            rows.append({"step_from": a, "value_from": va, "step_to": b, "value_to": vb, "returns": float(n),
                         "highlighted": va in hot[a] and vb in hot[b]})
    t = pd.DataFrame(rows).sort_values(["step_from", "returns"], ascending=[True, False])
    t["_o"] = t["step_from"].map({c: i for i, c in enumerate(steps)})
    t = t.sort_values(["_o", "returns"], ascending=[True, False]).drop(columns="_o").reset_index(drop=True)
    paths = D.groupby(steps)["_w"].sum().sort_values(ascending=False)
    hot_paths = [p for p in paths.index if all(v in hot[c] for c, v in zip(steps, p))]
    main = hot_paths[0] if hot_paths else paths.index[0]
    share = float(paths[main] / n_t * 100)
    head = (f"Chemin principal des retours de {info['target_label']} : {' → '.join(map(str, main))} "
            f"({fr(share, 0)} % des retours"
            f"{', modalités toutes sur-représentées' if hot_paths else ''}).")
    return KPIResult(
        "returns_flow", t, share, "%", f"Dive-in — parcours des retours de {info['target_label']}", "",
        dict(by=by, target=info["target"], within=within, steps=steps, top=top, min_lift=min_lift),
        meta={**info, "steps": steps, "lifts": lifts, "main_path": list(map(str, main)), "headline": head},
        plot_defaults={"kind": "sankey", "steps": steps, "main_path": list(map(str, main))})
