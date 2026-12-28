"""Présentations « métier » des résultats, au format des tableaux de la webapp ATB.

Règle de nommage : une paire de fonctions par format, nommée d'après le KPI et le format
(``iqle_pivot`` / ``iqle_style`` / ``iqle_html``…), chacune prenant le résultat du KPI.

IQLE / IQLP : une ligne par maille (TOTAL en premier, puis le détail), et trois blocs de colonnes
— ventes (SALES) ou production (PRODUCTION), retours (RETURNS), taux (IQLE ou IQLP) — avec une colonne
par année glissante (la plus récente à droite). Chaque bloc a sa couleur (ventes en rouge, production en orange, retours en vert,
taux en bleu) et chaque colonne une teinte fixe : plus l'année glissante est récente, plus la teinte est
foncée, quelle que soit la valeur.

    res = q.iqle(by="reference", ref_quarter="2025Q4")
    tableau = iqle_pivot(res, maille="CAI")    # DataFrame (colonnes à deux niveaux : bloc, année glissante)
    html = iqle_style(tableau).to_html()        # mise en forme colorée (pandas Styler)

TEV : ``tev_recap(returns, freq="M")`` — retours par mois (ou trimestre), par date de retour et par date de
fabrication. Exception à la règle : il prend la table des retours, car il décrit les données d'entrée.
``tev_compare_recap(res, returns, freq)`` : la même chose pour A et B d'une comparaison de TEV.
"""
from __future__ import annotations

import pandas as pd

TOTAL_LABEL = "TOTAL"

#: Couleur la plus foncée de chaque bloc (année glissante la plus récente)
COULEURS = {
    "SALES": "#D7303A",       # rouge
    "PRODUCTION": "#E8791E",  # orange
    "RETURNS": "#1E8A3E",     # vert
    "IQLE": "#1565C0",        # bleu
    "IQLP": "#1565C0",        # bleu
    "IQLE À MATURITÉ": "#5B2C83",  # violet (projection)
    "IQLP À MATURITÉ": "#5B2C83",
}

#: Teinte de la colonne la plus ancienne (0 = blanc) et de la plus récente (1 = couleur pleine)
TEINTE_MIN, TEINTE_MAX = 0.22, 1.0

#: Fond et texte de la ligne TOTAL
STYLE_TOTAL = "background-color: #2B2B2B; color: #FFFFFF; font-weight: bold;"


def _table_et_params(result_or_table, by=None, exposure=None):
    if hasattr(result_or_table, "table"):
        params = getattr(result_or_table, "params", {}) or {}
        table = result_or_table.table
        by = by if by is not None else params.get("by") or []
        exposure = exposure or params.get("exposure") or "sales"
    else:
        table = result_or_table
        exposure = exposure or "sales"
    by = [by] if isinstance(by, str) else list(by or [])
    return table, by, exposure


def iqle_pivot(result_or_table, by=None, exposure: str | None = None, include_total: bool = True,
               sort: str | None = "ppm", maille: str | None = None, recent_first: bool = False,
               projection: bool = True) -> pd.DataFrame:
    """Tableau IQLE / IQLP « large », comme dans la webapp ATB.

    result_or_table : résultat de ``q.iqle(...)`` (ou son tableau long, en précisant ``by`` et ``exposure``).
    include_total : affiche la ligne TOTAL (toujours en première ligne).
    sort : ordre des lignes de détail — ``"ppm"`` (taux de l'année la plus récente, décroissant, comme le
    rang IQLE), ``"name"`` (ordre alphabétique) ou ``None`` (ordre du tableau).
    maille : titre de la colonne des lignes ; par défaut le nom de la colonne de calcul (``by``),
    par exemple ``maille="CAI"`` quand ``by="reference"``.
    recent_first : année glissante la plus récente à droite (False, par défaut, comme la webapp ATB)
    ou à gauche (True).
    Colonnes : (bloc, année glissante) avec bloc = SALES ou PRODUCTION, RETURNS, IQLE ou IQLP. Les volumes
    affichés sont ceux de chaque année glissante (le taux, lui, divise par la moyenne des 3 dernières).
    projection : si le résultat vient de ``iqle(projection=...)`` —
    ``"maturity"`` : bloc « IQLE À MATURITÉ » en plus (valeur centrale ; l'intervalle est dans ``res.table``) ;
    ``"next_year"`` : colonnes « … (prévision) » ajoutées après l'année la plus récente dans chaque bloc
    (volume supposé, retours attendus, IQLE prévu). ``projection=False`` les masque.
    """
    table, by, exposure = _table_et_params(result_or_table, by, exposure)
    bloc_volume = "SALES" if exposure == "sales" else "PRODUCTION"
    bloc_taux = "IQLE" if exposure == "sales" else "IQLP"
    t = table.copy()
    a_maturite = projection and "ppm_proj" in t.columns and (t["window"] >= 0).any() \
        and t.loc[t["window"] >= 0, "ppm_proj"].notna().any()
    if "window" in t.columns:
        prevision = t["window"] < 0
        if projection and prevision.any() and "ppm_proj" in t.columns:
            t.loc[prevision, "ppm"] = t.loc[prevision, "ppm_proj"]       # IQLE prévu dans le bloc IQLE
        elif prevision.any():
            t = t[~prevision]
    if by:
        t["_maille"] = t[by].astype(str).agg(" / ".join, axis=1)
        t.loc[(t[by] == TOTAL_LABEL).all(axis=1), "_maille"] = TOTAL_LABEL
    else:
        t["_maille"] = TOTAL_LABEL
    if not include_total:
        t = t[t["_maille"] != TOTAL_LABEL]

    # window 0 = année glissante la plus récente
    fenetres = t[["window", "label"]].drop_duplicates().sort_values("window", ascending=recent_first)
    labels = fenetres["label"].tolist()
    blocs = {bloc_volume: "sales", "RETURNS": "returns", bloc_taux: "ppm"}
    if a_maturite:
        blocs[f"{bloc_taux} À MATURITÉ"] = "ppm_proj"
    parts = []
    for bloc, col in blocs.items():
        p = t.pivot_table(index="_maille", columns="label", values=col, aggfunc="first", dropna=False)
        p = p.reindex(columns=labels if col != "ppm_proj" else
                      [lab for lab, w in zip(labels, fenetres["window"]) if w >= 0])
        p.columns = pd.MultiIndex.from_product([[bloc], p.columns])
        parts.append(p)
    large = pd.concat(parts, axis=1)

    observees = fenetres[fenetres["window"] >= 0]
    plus_recent = observees.sort_values("window")["label"].iloc[0] if len(observees) else None
    detail = [m for m in large.index if m != TOTAL_LABEL]
    if sort == "ppm" and plus_recent is not None:
        recent = large[(bloc_taux, plus_recent)].reindex(detail)
        detail = recent.sort_values(ascending=False, na_position="last").index.tolist()
    elif sort == "name":
        detail = sorted(detail)
    elif sort is None:
        ordre = list(dict.fromkeys(t["_maille"]))
        detail = [m for m in ordre if m != TOTAL_LABEL]
    lignes = ([TOTAL_LABEL] if TOTAL_LABEL in large.index else []) + detail
    large = large.reindex(lignes)
    large.index.name = maille or (" / ".join(by) if by else "")
    large.columns.names = [None, None]
    # rang de récence de chaque année glissante (0 = la plus récente), utilisé pour les teintes
    large.attrs["recence"] = {lab: int(w) for lab, w in zip(fenetres["label"], fenetres["window"])}
    large.attrs["taux"] = bloc_taux
    return large


def _melange(couleur: str, t: float) -> str:
    """Couleur entre le blanc (t = 0) et ``couleur`` (t = 1)."""
    r, g, b = (int(couleur[i:i + 2], 16) for i in (1, 3, 5))
    t = min(max(float(t), 0.0), 1.0)          # au-delà, la couleur sortirait de 00–FF (CSS invalide = blanc)
    m = lambda c: min(max(round(255 + (c - 255) * t), 0), 255)  # noqa: E731
    return f"#{m(r):02x}{m(g):02x}{m(b):02x}"


def _texte_lisible(couleur: str) -> str:
    r, g, b = (int(couleur[i:i + 2], 16) for i in (1, 3, 5))
    return "#FFFFFF" if (0.299 * r + 0.587 * g + 0.114 * b) < 150 else "#111111"


def _teintes(pivot: pd.DataFrame, couleurs: dict) -> dict:
    """Couleur de fond de chaque colonne : couleur du bloc, plus foncée pour les années récentes."""
    recence = pivot.attrs.get("recence") or {}
    n = max(sum(1 for r in recence.values() if r >= 0), 1)
    teintes = {}
    for col in pivot.columns:
        bloc, label = col
        rang = max(recence.get(label, 0), 0)       # 0 = la plus récente ; prévision = teinte pleine
        t = TEINTE_MAX if n == 1 else TEINTE_MAX - (TEINTE_MAX - TEINTE_MIN) * rang / (n - 1)
        teintes[col] = _melange(couleurs.get(bloc, "#777777"), t)
    return teintes


def iqle_couleurs(pivot: pd.DataFrame, couleurs: dict | None = None) -> dict:
    """Couleurs du tableau de :func:`iqle_pivot`, indépendantes de tout outil d'affichage.

    Renvoie ``{"colonnes": {(bloc, année): {"fond", "texte"}}, "blocs": {bloc: {"fond", "texte"}},
    "total": {"fond", "texte"}}`` : de quoi colorer le même tableau dans une grille interactive
    (AgGrid, st.dataframe), un export HTML ou Power BI.
    """
    couleurs = {**COULEURS, **(couleurs or {})}
    colonnes = {c: {"fond": f, "texte": _texte_lisible(f)} for c, f in _teintes(pivot, couleurs).items()}
    blocs = {}
    for bloc in dict.fromkeys(pivot.columns.get_level_values(0)):
        fond = _melange(couleurs.get(bloc, "#777777"), TEINTE_MAX)
        blocs[bloc] = {"fond": fond, "texte": _texte_lisible(fond)}
    return {"colonnes": colonnes, "blocs": blocs, "total": {"fond": "#2B2B2B", "texte": "#FFFFFF"}}


def iqle_style(pivot: pd.DataFrame, couleurs: dict | None = None, decimales_taux: int = 0):
    """Mise en forme du tableau de :func:`iqle_pivot` (pandas Styler, à exporter avec ``.to_html()``).

    Chaque colonne a une teinte fixe (dégradé par colonne, indépendant des valeurs) : couleur du bloc,
    de plus en plus foncée vers l'année glissante la plus récente ; les en-têtes reprennent la même teinte.
    La ligne TOTAL est en blanc gras sur fond sombre. Taux suivis de « ppM ».
    """
    couleurs = {**COULEURS, **(couleurs or {})}
    teintes = _teintes(pivot, couleurs)
    styles = pd.DataFrame("", index=pivot.index, columns=pivot.columns)
    for col, fond in teintes.items():
        styles[col] = f"background-color: {fond}; color: {_texte_lisible(fond)};"
    if TOTAL_LABEL in pivot.index:
        styles.loc[TOTAL_LABEL] = STYLE_TOTAL

    taux = pivot.attrs.get("taux", "IQLE")

    def entier(v):
        return "" if pd.isna(v) else f"{v:,.0f}".replace(",", " ")

    def ppm(v):
        return "" if pd.isna(v) else f"{v:,.{decimales_taux}f} ppM".replace(",", " ")

    formats = {c: (ppm if str(c[0]).startswith(taux) else entier) for c in pivot.columns}
    sty = pivot.style.apply(lambda _: styles, axis=None).format(formats)

    colonnes = list(pivot.columns)

    def entete_annee(_valeurs):
        return [f"background-color: {teintes[c]}; color: {_texte_lisible(teintes[c])};" for c in colonnes]

    def entete_bloc(valeurs):
        return [f"background-color: {_melange(couleurs.get(v, '#777777'), TEINTE_MAX)}; color: #FFFFFF;"
                for v in valeurs]

    sty = sty.apply_index(entete_annee, axis=1, level=1)
    sty = sty.apply_index(entete_bloc, axis=1, level=0)
    if TOTAL_LABEL in pivot.index:
        styler_index = getattr(sty, "map_index", None) or sty.applymap_index  # pandas < 2.1
        sty = styler_index(lambda v: STYLE_TOTAL if v == TOTAL_LABEL else "", axis=0)
    sty = sty.set_table_styles([
        {"selector": "", "props": "border-collapse: collapse; font-size: 13px; font-family: Segoe UI, Arial;"},
        {"selector": "th", "props": "text-align: center; padding: 5px 10px; font-weight: 600; "
                                    "border: 1px solid #FFFFFF;"},
        {"selector": "th.index_name, th.blank", "props": "background-color: #2B2B2B; color: #FFFFFF;"},
        {"selector": "th.row_heading", "props": "text-align: left;"},
        {"selector": "td", "props": "text-align: right; padding: 5px 10px; border: 1px solid #FFFFFF; "
                                    "font-variant-numeric: tabular-nums;"},
    ])
    return sty


def iqle_html(result, include_total: bool = True, sort: str | None = "ppm", maille: str | None = None,
              recent_first: bool = False) -> str:
    """Raccourci : tableau IQLE / IQLP mis en forme, en HTML."""
    return iqle_style(iqle_pivot(result, include_total=include_total, sort=sort, maille=maille,
                                 recent_first=recent_first)).to_html()


# =========================================================================== TEV : retours par période
#: Libellés des deux colonnes du récapitulatif TEV
TEV_COL_RETOUR, TEV_COL_FAB = "Retours (date de retour)", "Retours (date de fab)"


def _libelle_periode(p: pd.Period) -> str:
    """2022-01 -> '2022 01' ; 2022Q1 -> '2022 Q1'."""
    return f"{p.year} Q{p.quarter}" if p.freqstr.startswith("Q") else f"{p.year} {p.month:02d}"


def tev_recap(returns: pd.DataFrame, freq: str = "M", start=None, end=None) -> pd.DataFrame:
    """Tableau qui accompagne la TEV : nombre de retours par période, compté de deux façons.

    - ``Retours (date de retour)`` : retours rangés au mois (ou trimestre) où ils sont revenus ;
    - ``Retours (date de fab)`` : les mêmes retours rangés au mois (ou trimestre) de fabrication.

    Prend la table ``returns`` (celle donnée au KPI, ex. ``q.tables["returns"]``) et non le résultat de la TEV :
    le tableau décrit les données d'entrée, pas les courbes. ``freq`` : ``"M"`` (mois, ``2022 01``) ou ``"Q"``
    (trimestre, ``2022 Q1``). Les périodes sans retour valent 0, du premier au dernier mois rencontré
    (bornes forcées avec ``start`` / ``end``). Quantité = colonne ``quantity`` (1 par ligne si absente).
    Un retour sans date de fabrication compte dans la première colonne seulement.

        recap = tev_recap(q.tables["returns"], freq="Q")
    """
    freq = str(freq).upper()[:1]
    if freq not in ("M", "Q"):
        raise ValueError("tev_recap : freq vaut 'M' (mois) ou 'Q' (trimestre).")
    r = returns.copy()
    r["_q"] = pd.to_numeric(r["quantity"], errors="coerce").fillna(0) if "quantity" in r.columns else 1.0
    series = {}
    for col, libelle in (("return_date", TEV_COL_RETOUR), ("prod_date", TEV_COL_FAB)):
        if col not in r.columns:
            series[libelle] = pd.Series(dtype=float)
            continue
        d = pd.to_datetime(r[col], errors="coerce")
        ok = d.notna()
        series[libelle] = r.loc[ok, "_q"].groupby(d[ok].dt.to_period(freq)).sum()
    periodes = [p for s in series.values() for p in s.index]
    if start is not None:
        periodes.append(pd.Period(pd.Timestamp(start), freq))
    if end is not None:
        periodes.append(pd.Period(pd.Timestamp(end), freq))
    if not periodes:
        return pd.DataFrame(columns=[TEV_COL_RETOUR, TEV_COL_FAB])
    debut = pd.Period(pd.Timestamp(start), freq) if start is not None else min(periodes)
    fin = pd.Period(pd.Timestamp(end), freq) if end is not None else max(periodes)
    index = pd.period_range(debut, fin, freq=freq)
    tableau = pd.DataFrame({k: s.reindex(index, fill_value=0) for k, s in series.items()}, index=index)
    tableau = tableau.fillna(0)
    if (tableau % 1 == 0).all().all():
        tableau = tableau.astype(int)
    tableau.index = [_libelle_periode(p) for p in index]
    tableau.index.name = "Mois" if freq == "M" else "Trimestre"
    return tableau


def tev_compare_recap(result, returns: pd.DataFrame, freq: str = "M") -> pd.DataFrame:
    """:func:`tev_recap` pour une comparaison de TEV : les retours de A et ceux de B côte à côte.

    Colonnes à deux niveaux : (libellé de A ou B, ``Retours (date de retour)`` / ``Retours (date de fab)``).
    A et B sont refaits à partir des paramètres du résultat (``by``, ``a``, ``b_by``, ``b``), sur la table
    ``returns`` donnée au KPI. Mêmes périodes des deux côtés (0 quand rien).

        recap = tev_compare_recap(res, q.tables["returns"], freq="Q")
    """
    from .kpis.tev_compare import split_ab

    from .noms import colonnes_canoniques, vers_canonique

    p = result.params
    if result.name != "tev_compare" or "by" not in p:
        raise TypeError("tev_compare_recap : attend le résultat du KPI tev_compare (q.tev_compare(...)).")
    noms = getattr(result, "noms", {}) or {}
    returns = colonnes_canoniques(returns, noms)             # q.tables["returns"] ou la table brute
    by, b_by = vers_canonique(p["by"], noms), vers_canonique(p.get("b_by"), noms)
    in_a, in_b = split_ab(returns, by, p["a"], b_by, p.get("b"))
    la, lb = p.get("labels") or ["A", "B"]
    bornes = pd.concat([pd.to_datetime(returns.loc[in_a | in_b, c], errors="coerce")
                        for c in ("return_date", "prod_date") if c in returns.columns]).dropna()
    debut, fin = (bornes.min(), bornes.max()) if len(bornes) else (None, None)
    parts = {f"{la} (A)": tev_recap(returns[in_a], freq, debut, fin),
             f"{lb} (B, référence)": tev_recap(returns[in_b], freq, debut, fin)}
    out = pd.concat(parts, axis=1)
    out.index.name = "Mois" if str(freq).upper().startswith("M") else "Trimestre"
    return out


def tev_bayes_tableaux(result) -> dict:
    """Tableaux additionnés de ``tev_bayes`` en DataFrame : ``par_annee`` (par année de fabrication),
    ``calendrier`` (retours attendus par période à venir), ``calendrier_par_annee``, ``futur`` (production et
    amélioration retenues pour chaque période à venir)."""
    from .noms import noms_affiches

    m = result.meta
    noms = noms_affiches(getattr(result, "noms", None) or {})       # colonnes de by aux noms de l'utilisateur

    def table(enr):
        df = pd.DataFrame(enr or [])
        return df.rename(columns={c: u for c, u in noms.items() if c in df.columns and u not in df.columns})
    return {
        "par_annee": table(m.get("year_summary")),
        "calendrier": table(m.get("calendar")),
        "calendrier_par_annee": table(m.get("calendar_year")),
        "futur": table((m.get("future") or {}).get("production")),
    }
