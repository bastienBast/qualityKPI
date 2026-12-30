"""Rejeu des projections dans le temps : quelle méthode aurait le mieux prévu ce qui s'est réellement passé ?

On se place à des trimestres passés (les **coupures**), on ne garde que ce qui était connu à cette date (retours
arrivés, production et ventes déjà faites), on projette avec chaque méthode, puis on compare à la **réalité**
observée depuis : le ppM réellement atteint par chaque cohorte à l'horizon.

    from qualikpi.rejeu_projections import rejouer_projections
    rj = rejouer_projections(q, horizon=12)                 # périmètre entier
    rj = rejouer_projections(q, by="CAI", max_groupes=30)   # CAI par CAI (les 30 qui ont le plus de retours)
    rj["synthese"]                                          # une ligne par méthode et tranche de recul
    rj["detail"]                                            # une ligne par coupure, groupe, méthode, cohorte

Méthodes comparées (même dénominateur, même horizon, intervalles au même niveau) :

- par trimestre de fabrication : ``chain_ladder``, ``maturity_projection`` (Weibull unique, sans intervalle,
  production seulement) et ``bayes`` (``tev_bayes``, méthode rapide, intervalle de prédiction) ; sur demande,
  ``bayes (intervalle moyenne)`` (ancien intervalle, pour comparer) ;
- par année de fabrication : ``tev`` (projection de la TEV : chain-ladder + Bornhuetter-Ferguson) et
  ``bayes (année)`` (``tev_bayes`` sommé par année, comme :func:`qualikpi.comparer_bayes`).

Horizon : ``horizon`` trimestres de vie (âges 0 à horizon − 1, convention de ``chain_ladder``). La réalité d'une
cohorte n'existe que si elle a atteint cet âge à la fin des données : les cohortes trop récentes n'entrent pas
dans le rejeu.

Indicateurs de la synthèse, par méthode et tranche de recul (âges déjà vus à la coupure), sur deux bases :
``toutes`` (chaque méthode sur les cohortes qu'elle a projetées) et ``communes`` (seulement les cohortes
projetées par toutes les méthodes de la même maille : la comparaison équitable) :

- ``erreur_abs_mediane_pct`` : écart typique entre projection et réalité, en % de la réalité ;
- ``biais_median_pct`` : signe de l'écart (positif : la méthode surestime) ;
- ``couverture_pct`` : part des cohortes dont la réalité tombe dans l'intervalle ; proche du niveau annoncé
  (90 %) = intervalle honnête ; nettement en dessous = trop confiant ; au-dessus = trop prudent ;
- ``largeur_mediane_pct`` : largeur de l'intervalle en % de la réalité (à couverture égale, plus étroit = mieux) ;
- ``projetees_pct`` : part des cohortes que la méthode a su projeter (le chain-ladder refuse les plus jeunes).

**Les conclusions ne valent que sur de vraies données** : sur des données de test tirées au hasard, le rejeu
vérifie seulement que le calcul tourne.
"""
from __future__ import annotations

import copy

import numpy as np
import pandas as pd

from .suivi import signaler

NIVEAU = 0.9
METHODES = ("chain_ladder", "maturity_projection", "bayes", "tev", "bayes (année)")
#: méthodes en plus, sur demande (``methodes=``) : bayésien avec l'ancien intervalle, sur la seule espérance
METHODES_OPTION = ("bayes (intervalle moyenne)",)
#: colonne de date de chaque table : on garde ce qui était connu à la coupure
_DATES = {"returns": ("return_date", "prod_date"), "production": ("prod_date",), "sales": ("period",)}
_TRANCHES_T = [(1, 2, "1-2"), (3, 4, "3-4"), (5, 8, "5-8"), (9, 10**6, "9+")]
_TRANCHES_A = [(0, 1, "0-1"), (2, 3, "2-3"), (4, 6, "4-6"), (7, 10**6, "7+")]


def _fin(trimestre: pd.Period) -> pd.Timestamp:
    return trimestre.end_time.normalize()


def _tronquer(q, coupure: pd.Period):
    """Copie de ``q`` qui ne voit que ce qui était connu à la fin du trimestre ``coupure``."""
    fin = _fin(coupure)
    qc = copy.copy(q)
    tables = {}
    for nom, df in q.tables.items():
        cols = [c for c in _DATES.get(nom, ()) if c in df.columns]
        masque = pd.Series(True, index=df.index)
        for c in cols:
            masque &= pd.to_datetime(df[c]) <= fin
        tables[nom] = df[masque]
    qc.tables = tables
    return qc


def _filtrer(q, colonne: str, valeur):
    """Copie de ``q`` limitée à un groupe (``colonne`` canonique) dans chaque table qui a la colonne."""
    qc = copy.copy(q)
    qc.tables = {n: (df[df[colonne] == valeur] if colonne in df.columns else df) for n, df in q.tables.items()}
    return qc


def _niveaux_du_groupe(q, qg, niveaux: list):
    """Les données des niveaux du dessus d'un groupe (ex. toute sa sculpture et tout son cluster) : la cascade du
    bayésien n'a besoin que d'elles. Sans cette restriction, chaque projection reprendrait toutes les données
    (des milliers de CAI) : très lent, pour le même résultat."""
    from .noms import vers_canonique

    noms = q.mapping.noms_utilisateur()
    r = qg.tables["returns"]
    masques = {n: pd.Series(False, index=df.index) for n, df in q.tables.items()}
    trouve = False
    for niv in niveaux:
        col = vers_canonique(niv, noms)
        if col not in r.columns or r[col].dropna().empty:
            continue
        valeur = r[col].mode().iloc[0]
        trouve = True
        for n, df in q.tables.items():
            if col in df.columns:
                masques[n] |= df[col] == valeur
    if not trouve:
        return qg
    qn = copy.copy(q)
    qn.tables = {n: (df[masques[n]] if masques[n].any() else df.iloc[0:0]) if any(
        vers_canonique(v, noms) in df.columns for v in niveaux) else df for n, df in q.tables.items()}
    return qn


def _dernier_trimestre(q) -> pd.Period:
    """Dernier trimestre complet des retours (celui de la date maximale, sauf s'il est fini ce jour-là)."""
    dmax = pd.to_datetime(q.tables["returns"]["return_date"]).max()
    t = dmax.to_period("Q")
    return t if dmax.normalize() >= _fin(t) else t - 1


def _tranche(recul, tranches) -> str:
    for lo, hi, nom in tranches:
        if lo <= recul <= hi:
            return nom
    return "?"


# --------------------------------------------------------------------------------------------- réalité
def _realite_trimestres(q, fin: pd.Period, horizon: int, exposure: str) -> pd.Series:
    """ppM réellement atteint à l'horizon par chaque trimestre de fabrication mûr à la fin des données."""
    t = q.compute("chain_ladder", ref_quarter=str(fin), horizon=horizon, exposure=exposure).table
    t = t[t["status"] == "mûre"]
    return pd.Series(t["observed_ppm"].to_numpy(float), index=t["cohort"].astype(str))


def _realite_annees(q, fin: pd.Period, horizon: int, exposure: str) -> pd.Series:
    """ppM réellement atteint à l'âge horizon − 1 par chaque année de fabrication complète à cet âge."""
    t = q.compute("tev", ref_quarter=str(fin), exposure=exposure).table
    t = t[(t["age"] == horizon - 1) & t["complete"].astype(bool)]
    return pd.Series(t["cum_ppm"].to_numpy(float), index=t["cohort_year"].astype(int).astype(str))


# ------------------------------------------------------------------------------------------ prévisions
def _prev_chain_ladder(qc, c, horizon, exposure):
    t = qc.compute("chain_ladder", ref_quarter=str(c), horizon=horizon, exposure=exposure).table
    t = t[t["status"] != "mûre"]
    return pd.DataFrame({"cohort": t["cohort"].astype(str), "recul": t["age_observed"],
                         "prevu": t["projected_ppm"], "bas": t["lower_ppm"], "haut": t["upper_ppm"]})


def _prev_maturity(qc, c, horizon, exposure):
    t = qc.compute("maturity_projection", maturity_quarters=horizon, cohort_freq="Q",
                   as_of=str(_fin(c).date())).table
    t = t[t["completion_pct"] < 99.5]
    return pd.DataFrame({"cohort": t["cohort"].astype(str), "recul": (t["age_months"] // 3).astype(int),
                         "prevu": t["projected_ppm"], "bas": np.nan, "haut": np.nan})


def _prev_bayes(qc, c, horizon, exposure, options):
    t = qc.compute("tev_bayes", unit="Q", horizon=horizon - 1, exposure=exposure, ref_quarter=str(c),
                   confidence=NIVEAU, method="rapide", **({"levels": []} | options)).table
    if "target" in options:
        t = t[t[options["by"]].astype(str) == str(options["target"])] if options.get("by") in t.columns else t
    t = t[~t["status"].isin(["à venir", "mûre"])]
    t = t[t["age_observed"] < horizon]
    return pd.DataFrame({"cohort": t["cohort"].astype(str), "recul": t["age_observed"],
                         "prevu": t["projected_ppm"], "bas": t["lower_ppm"], "haut": t["upper_ppm"]})


def _prev_annees(qc, c, horizon, exposure, options, qc_bayes=None):
    """TEV (projection) et bayésien sommé par année, sur la même coupure. ``qc_bayes`` : données du bayésien
    (le groupe et ses niveaux du dessus avec ``bayes_levels``), comme pour les trimestres."""
    from .comparaison_bayes import comparer_bayes

    r = qc.compute("tev", projection=True, maturity_quarters=horizon - 1, ref_quarter=str(c), exposure=exposure)
    proj = [d for d in r.meta.get("projection") or [] if d.get("observed_age") is not None
            and d["observed_age"] < horizon - 1]
    tev = pd.DataFrame({"cohort": [str(d["cohort_year"]) for d in proj],
                        "recul": [d["observed_age"] for d in proj], "prevu": [d["projected_ppm"] for d in proj],
                        "bas": [d.get("low_ppm") for d in proj], "haut": [d.get("high_ppm") for d in proj]})
    bay = pd.DataFrame(columns=tev.columns)
    if len(tev):
        t = comparer_bayes(r, qc_bayes if qc_bayes is not None else qc, **options)["table"]
        for col in ("bayes_ppm", "bayes_lower", "bayes_upper"):
            if col not in t.columns:                       # rien de projeté en bayésien à cette coupure
                t[col] = np.nan
        t = t[t["cohort"].isin(tev["cohort"])]
        bay = pd.DataFrame({"cohort": t["cohort"], "recul": t["age_observed"], "prevu": t["bayes_ppm"],
                            "bas": t["bayes_lower"], "haut": t["bayes_upper"]})
    return tev, bay


# ------------------------------------------------------------------------------------------ rejeu
def rejouer_projections(q, coupures=None, horizon: int = 12, exposure: str = "production", by=None,
                        groupes=None, max_groupes: int = 30, methodes=METHODES, bayes_levels=None) -> dict:
    """Rejoue les projections à des trimestres passés et les compare à la réalité observée depuis.

    - ``q`` : ``QualityKPI`` avec ``returns`` et ``production`` (et ``sales`` si ``exposure="sales"``), sur une
      longue période : il faut au moins ``horizon`` trimestres après la coupure la plus ancienne ;
    - ``coupures`` : trimestres de coupure (``"2023Q4"``…) ; défaut : fin des données − horizon, − 3/4 et − 1/2
      de l'horizon ;
    - ``horizon`` : trimestres de vie projetés (âges 0 à horizon − 1) ;
    - ``by`` (ex. ``"CAI"``) : rejeu groupe par groupe (``groupes`` ou les ``max_groupes`` qui ont le plus de
      retours), chaque méthode ne voyant que le groupe. Sans ``by`` : le périmètre entier ;
    - ``bayes_levels`` (avec ``by``) : le bayésien apprend la loi de délai sur toutes les données avec cette
      cascade (ex. ``["SCULPTURE_C", "CLUSTER_RESULT"]``) et ne projette que le groupe — ce qu'il fait le mieux
      sur les groupes jeunes. Défaut : comparaison stricte, même données pour toutes les méthodes ;
    - ``methodes`` : sous-ensemble de :data:`METHODES`.

    Renvoie ``{"detail", "synthese", "coupures", "fin_donnees", "horizon", "notes"}``. Avancement signalé par
    :mod:`qualikpi.suivi`.
    """
    from .noms import vers_canonique

    methodes = [m for m in methodes if m in METHODES + METHODES_OPTION]
    notes = []
    if exposure != "production" and "maturity_projection" in methodes:
        methodes.remove("maturity_projection")
        notes.append("maturity_projection ignorée : elle ne se calcule qu'avec la production.")
    fin = _dernier_trimestre(q)
    if coupures is None:
        coupures = sorted({fin - horizon, fin - (3 * horizon) // 4, fin - horizon // 2})
    coupures = sorted(pd.Period(str(c), freq="Q") for c in coupures)
    if not coupures:
        raise ValueError("rejouer_projections : aucune coupure.")
    trop_recentes = [str(c) for c in coupures if c >= fin]
    if trop_recentes:
        raise ValueError(f"rejouer_projections : coupure(s) {trop_recentes} pas avant la fin des données ({fin}).")

    # groupes
    canon = vers_canonique(by, q.mapping.noms_utilisateur()) if by else None
    if canon:
        if canon not in q.tables["returns"].columns:
            raise KeyError(f"rejouer_projections : colonne '{by}' absente des retours.")
        vol = q.tables.get("production" if exposure == "production" else "sales")
        if vol is None or canon not in vol.columns:
            raise KeyError(f"rejouer_projections : colonne '{by}' absente des volumes ({exposure}).")
        avec_volume = set(vol.loc[vol["quantity"] > 0, canon])
        if groupes is not None:
            valeurs = list(groupes)
            sans = [v for v in valeurs if v not in avec_volume]
            if sans:
                notes.append(f"{len(sans)} groupe(s) demandé(s) sans volume ({exposure}) : ignoré(s) "
                             f"({', '.join(map(str, sans[:10]))}{'…' if len(sans) > 10 else ''}).")
            valeurs = [v for v in valeurs if v in avec_volume]
        else:
            # les groupes qui ont le plus de retours, parmi ceux qui ont des volumes (sans volume, aucune
            # projection ni réalité ne se calcule)
            comptes = q.tables["returns"][canon].value_counts()
            ignores = int((~comptes.index.isin(list(avec_volume))).sum())
            valeurs = comptes[comptes.index.isin(list(avec_volume))].head(int(max_groupes)).index.tolist()
            if ignores:
                notes.append(f"{ignores} {by} des retours sans volume ({exposure}) écartés du choix des groupes.")
        if not valeurs:
            raise ValueError(f"rejouer_projections : aucun {by} n'a à la fois des retours et des volumes "
                             f"({exposure}).")
        perimetres = [(v, _filtrer(q, canon, v)) for v in valeurs]
    else:
        perimetres = [(None, q)]
    total, fait = len(perimetres) * len(coupures), 0

    lignes = []
    for valeur, qg in perimetres:
        etiquette = "périmètre" if valeur is None else str(valeur)
        try:
            vrai_t = _realite_trimestres(qg, fin, horizon, exposure)
        except Exception as exc:  # noqa: BLE001 - un groupe sans données ne doit pas arrêter le rejeu
            notes.append(f"{etiquette} : réalité par trimestre non calculable ({exc}).")
            vrai_t = pd.Series(dtype=float)
        vrai_a = pd.Series(dtype=float)
        if {"tev", "bayes (année)"} & set(methodes):
            try:
                vrai_a = _realite_annees(qg, fin, horizon, exposure)
            except Exception as exc:  # noqa: BLE001
                notes.append(f"{etiquette} : réalité par année non calculable ({exc}).")
        opt_bayes, q_niveaux = {}, q
        if canon and bayes_levels is not None:
            opt_bayes = {"by": by, "target": valeur, "levels": list(bayes_levels)}
            q_niveaux = _niveaux_du_groupe(q, qg, list(bayes_levels))   # sa sculpture, son cluster… seulement
        for c in coupures:
            signaler(fait, total, f"rejeu {etiquette}, coupure {c}")
            qc_g = _tronquer(qg, c)
            qc_bayes = _tronquer(q_niveaux, c) if opt_bayes else qc_g
            prev = {}
            for m, f in (("chain_ladder", lambda: _prev_chain_ladder(qc_g, c, horizon, exposure)),
                         ("maturity_projection", lambda: _prev_maturity(qc_g, c, horizon, exposure)),
                         ("bayes", lambda: _prev_bayes(qc_bayes, c, horizon, exposure, opt_bayes)),
                         ("bayes (intervalle moyenne)",
                          lambda: _prev_bayes(qc_bayes, c, horizon, exposure, {**opt_bayes, "interval": "moyenne"}))):
                if m in methodes:
                    try:
                        prev[m] = ("trimestre", f())
                    except Exception as exc:  # noqa: BLE001 - une méthode qui échoue ne coupe pas les autres
                        notes.append(f"{etiquette}, {c}, {m} : non calculable ({exc}).")
            if {"tev", "bayes (année)"} & set(methodes):
                try:
                    tev, bay = _prev_annees(qc_g, c, horizon, exposure,
                                            {k: v for k, v in opt_bayes.items()} if opt_bayes else {},
                                            qc_bayes=qc_bayes)
                    if "tev" in methodes:
                        prev["tev"] = ("année", tev)
                    if "bayes (année)" in methodes:
                        prev["bayes (année)"] = ("année", bay)
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"{etiquette}, {c}, TEV : non calculable ({exc}).")
            for m, (maille, p) in prev.items():
                vrai = vrai_t if maille == "trimestre" else vrai_a
                # cohortes à juger : jeunes à la coupure et mûres à la fin des données
                if maille == "trimestre":
                    a_juger = [k for k in vrai.index if c - horizon < pd.Period(k, freq="Q") <= c]
                    recul = {k: (c - pd.Period(k, freq="Q")).n + 1 for k in a_juger}
                else:
                    a_juger = [k for k in vrai.index if k in set(p["cohort"])]
                    recul = dict(zip(p["cohort"], p["recul"]))
                p = p.set_index("cohort")
                for k in a_juger:
                    ligne = {"coupure": str(c), "groupe": etiquette, "maille": maille, "methode": m, "cohort": k,
                             "recul": recul.get(k), "reel_ppm": float(vrai[k]), "prevu_ppm": np.nan,
                             "bas_ppm": np.nan, "haut_ppm": np.nan}
                    if k in p.index:
                        r = p.loc[k]
                        ligne.update(prevu_ppm=float(r["prevu"]) if pd.notna(r["prevu"]) else np.nan,
                                     bas_ppm=float(r["bas"]) if pd.notna(r["bas"]) else np.nan,
                                     haut_ppm=float(r["haut"]) if pd.notna(r["haut"]) else np.nan)
                    lignes.append(ligne)
            fait += 1
    signaler(total, total, "rejeu terminé")
    detail = pd.DataFrame(lignes, columns=["coupure", "groupe", "maille", "methode", "cohort", "recul", "reel_ppm",
                                           "prevu_ppm", "bas_ppm", "haut_ppm"])
    reel = detail["reel_ppm"].where(detail["reel_ppm"] > 0)
    detail["erreur_pct"] = (detail["prevu_ppm"] / reel - 1) * 100
    detail["dans_intervalle"] = np.where(detail["bas_ppm"].notna() & detail["haut_ppm"].notna(),
                                         dans_intervalle(detail["reel_ppm"], detail["bas_ppm"],
                                                         detail["haut_ppm"]), np.nan)
    detail["largeur_pct"] = (detail["haut_ppm"] - detail["bas_ppm"]) / reel * 100
    detail["tranche_recul"] = [_tranche(r, _TRANCHES_T if m == "trimestre" else _TRANCHES_A) if pd.notna(r) else "?"
                               for r, m in zip(detail["recul"], detail["maille"])]
    synthese = synthese_rejeu(detail)
    notes.insert(0, f"Coupures {', '.join(map(str, coupures))} ; réalité à la fin des données ({fin}) ; horizon "
                    f"{horizon} trimestres de vie ; intervalles à {int(NIVEAU * 100)} % ; "
                    f"{len(perimetres)} périmètre(s).")
    return {"detail": detail, "synthese": synthese, "coupures": [str(c) for c in coupures], "fin_donnees": str(fin),
            "horizon": horizon, "notes": notes}


def synthese_rejeu(detail: pd.DataFrame) -> pd.DataFrame:
    """Synthèse du détail : une ligne par base, maille, méthode et tranche de recul (plus « toutes »).

    ``base`` :

    - ``toutes`` : chaque méthode jugée sur les cohortes qu'elle a projetées (``projetees_pct`` dit lesquelles) ;
    - ``communes`` : seulement les cohortes projetées par **toutes** les méthodes de la même maille — la seule
      comparaison équitable quand une méthode refuse des cohortes (souvent les plus difficiles).
    """
    def resume(g: pd.DataFrame) -> dict:
        e = g["erreur_pct"].dropna()
        cov = g["dans_intervalle"].dropna().astype(float)
        return {"cohortes": len(g), "projetees_pct": round(100 * g["prevu_ppm"].notna().mean(), 1) if len(g) else np.nan,
                "erreur_abs_mediane_pct": round(float(e.abs().median()), 1) if len(e) else np.nan,
                "biais_median_pct": round(float(e.median()), 1) if len(e) else np.nan,
                "couverture_pct": round(100 * float(cov.mean()), 1) if len(cov) else np.nan,
                "largeur_mediane_pct": round(float(g["largeur_pct"].median()), 1) if g["largeur_pct"].notna().any()
                else np.nan}

    cle = ["coupure", "groupe", "cohort"]
    communes = []
    for maille, g in detail.groupby("maille", sort=False):
        n_methodes = g["methode"].nunique()
        vues = g[g["prevu_ppm"].notna()].groupby(cle)["methode"].nunique()
        garder = vues[vues == n_methodes].index
        communes.append(g.set_index(cle).loc[lambda d: d.index.isin(garder)].reset_index())
    communes = pd.concat(communes, ignore_index=True) if communes else detail.iloc[0:0]

    lignes = []
    for base, d in (("toutes", detail), ("communes", communes)):
        for (maille, m), g in d.groupby(["maille", "methode"], sort=False):
            lignes.append({"base": base, "maille": maille, "methode": m, "tranche_recul": "toutes", **resume(g)})
            for t, gt in g.groupby("tranche_recul", sort=True):
                lignes.append({"base": base, "maille": maille, "methode": m, "tranche_recul": t, **resume(gt)})
    cols = ["base", "maille", "methode", "tranche_recul", "cohortes", "projetees_pct", "erreur_abs_mediane_pct",
            "biais_median_pct", "couverture_pct", "largeur_mediane_pct"]
    return pd.DataFrame(lignes, columns=cols)


__all__ = ["rejouer_projections", "synthese_rejeu", "METHODES", "METHODES_OPTION"]


# --------------------------------------------------------------------- une projection face à la réalité
#: Code couleur de l'écart à la réalité : |écart| ≤ 20 % vert, ≤ 30 % orange, au-delà rouge, la 1re année après
#: la référence ; chaque année de plus élargit les deux seuils de 5 points (2e année : 25 / 35 %, puis 30 / 40 %…)
SEUILS_ECART = (20.0, 30.0)
PAS_PAR_AN = 5.0
_PAR_AN = {"Q": 4, "M": 12, "A": 1}


#: tolérance (ppM) des bornes : les résumés bayésiens sont arrondis au millième, une réalité égale à une borne
#: (cohorte déjà mûre : intervalle réduit à l'observé) ne doit pas compter comme ratée
TOLERANCE_PPM = 0.01


def dans_intervalle(reel, bas, haut, tolerance: float = TOLERANCE_PPM):
    """Réalité dans [bas, haut], à ``tolerance`` ppM près (arrondis)."""
    return (bas - tolerance <= reel) & (reel <= haut + tolerance)


def niveau_ecart(ecart_pct, annees: int, seuils=SEUILS_ECART, pas: float = PAS_PAR_AN) -> str | None:
    """« vert », « orange » ou « rouge » pour un écart (en %) constaté ``annees`` années après la référence
    (1 = dans l'année qui suit) ; ``None`` sans écart calculable."""
    if ecart_pct is None or not np.isfinite(ecart_pct):
        return None
    marge = pas * max(int(annees) - 1, 0)
    e = abs(float(ecart_pct))
    return "vert" if e <= seuils[0] + marge else "orange" if e <= seuils[1] + marge else "rouge"


def confronter_au_reel(res, q, seuils=SEUILS_ECART, pas: float = PAS_PAR_AN) -> dict | None:
    """Projection ``tev_bayes`` faite à un trimestre de référence passé, face à ce qui s'est passé depuis.

    ``res`` : résultat de ``tev_bayes`` ; ``q`` : les mêmes données, **sans coupure** (elles vont au-delà du
    trimestre de référence). Le KPI ignore déjà tout ce qui suit le trimestre de référence : ``res`` est la
    projection qu'on aurait faite à l'époque. La réalité vient du même calcul refait à la fin des données
    (mêmes réglages, mêmes dénominateurs) : sa partie observée.

    Chaque cohorte vue plus loin depuis la référence est jugée au dernier âge réellement observé (ou à
    l'horizon) : ``prevu_ppm`` [``bas_ppm`` – ``haut_ppm``] à cet âge face à ``reel_ppm``, ``ecart_pct``,
    ``dans_intervalle``. Les cohortes « à venir » à la référence comptent aussi, une fois fabriquées.

    Code couleur (``niveau`` : vert / orange / rouge) selon l'écart et le temps écoulé depuis la référence
    (``annees_apres`` : 1 = dans l'année qui suit, en âges de la cohorte) : seuils ``seuils`` (20 / 30 %) la 1re
    année, élargis de ``pas`` points (5) par année de plus.

    Renvoie ``None`` si le trimestre de référence n'est pas avant la fin des données, sinon
    ``{"table", "table_annee", "courbes", "courbes_annee", "fin", "reference", "resume"}`` (``courbes`` : partie
    réelle de chaque cohorte, pour :func:`ajouter_reel`).
    """
    from .registry import REGISTRY

    if getattr(res, "name", None) != "tev_bayes":
        raise ValueError("confronter_au_reel : attend un résultat de tev_bayes.")
    ref = pd.Period(str(res.params.get("ref_quarter")), freq="Q")
    fin = _dernier_trimestre(q)
    if ref >= fin:
        return None
    acceptes = set(REGISTRY["tev_bayes"].params)
    reglages = {k: v for k, v in res.params.items() if k in acceptes and v is not None}
    for k in ("future_periods", "future_production", "improvement"):
        reglages.pop(k, None)
    horizon = res.table["horizon"].dropna()
    if len(horizon):
        reglages["horizon"] = int(horizon.max())
    reglages.update(ref_quarter=str(fin), method="rapide")
    plein = q.compute("tev_bayes", **reglages)
    by = list(res.params.get("by") or [])

    def cle(d) -> tuple:
        return (str(d.get("_groupe", "")), str(d["cohort"]))

    def groupe_de(row) -> str:
        return " / ".join(str(row[c]) for c in by) if by else ""

    def infos(table) -> dict:
        return {(groupe_de(r), str(r["cohort"])): r for _, r in table.iterrows()}

    info_ref, info_plein = infos(res.table), infos(plein.table)
    lignes, courbes = [], []
    for c in res.meta.get("curves") or []:
        k = cle(c)
        r_ref, r_plein = info_ref.get(k), info_plein.get(k)
        reel = next((d for d in plein.meta.get("curves") or [] if cle(d) == k), None)
        if r_ref is None or r_plein is None or reel is None or r_ref.get("status") == "mûre":
            continue
        a_ref = int(r_ref.get("age_observed") or 0) - 1
        a_reel = min(int(r_plein.get("age_observed") or 0) - 1, len(reel["median"]) - 1, len(c["median"]) - 1)
        if a_reel <= a_ref or a_reel < 0:
            continue                                  # rien de plus vu depuis la référence
        x = list(range(a_reel + 1))
        courbes.append({"_groupe": k[0], "cohort": k[1], "x": x, "y": reel["median"][: a_reel + 1]})
        lignes.append({**({col: r_ref[col] for col in by}), "cohort": k[1], "statut_reference": r_ref.get("status"),
                       "age_reference": a_ref, "age_reel": a_reel, "horizon_atteint": a_reel == len(c["median"]) - 1,
                       "prevu_ppm": c["median"][a_reel], "bas_ppm": c["lower"][a_reel], "haut_ppm": c["upper"][a_reel],
                       "reel_ppm": reel["median"][a_reel]})
    lignes_a, courbes_a = [], []
    reels_a = {cle(d): d for d in plein.meta.get("year_curves") or []}
    for c in res.meta.get("year_curves") or []:
        k = cle(c)
        reel = reels_a.get(k)
        if reel is None or c.get("status") == "mûre":
            continue
        a_ref = int(c.get("age_observed") or 0) - 1
        a_reel = min(int(reel.get("age_observed") or 0) - 1, len(reel["median"]) - 1, len(c["median"]) - 1)
        if a_reel <= a_ref or a_reel < 0:
            continue
        courbes_a.append({"_groupe": k[0], "cohort": k[1], "x": list(range(a_reel + 1)),
                          "y": reel["median"][: a_reel + 1]})
        lignes_a.append({"groupe": k[0], "cohort": k[1], "age_reference": a_ref, "age_reel": a_reel,
                         "horizon_atteint": a_reel == len(c["median"]) - 1, "prevu_ppm": c["median"][a_reel],
                         "bas_ppm": c["lower"][a_reel], "haut_ppm": c["upper"][a_reel],
                         "reel_ppm": reel["median"][a_reel]})

    par_an = _PAR_AN.get(str(res.params.get("unit", "Q")), 4)

    def finir(lig):
        t = pd.DataFrame(lig)
        if t.empty:
            return t
        t["ecart_pct"] = (t["prevu_ppm"] / t["reel_ppm"].where(t["reel_ppm"] > 0) - 1) * 100
        t["dans_intervalle"] = dans_intervalle(t["reel_ppm"], t["bas_ppm"], t["haut_ppm"])
        # années écoulées entre la référence et l'âge jugé : 1 à 4 trimestres de plus = 1re année, etc.
        t["annees_apres"] = np.ceil((t["age_reel"] - t["age_reference"]).clip(lower=1) / par_an).astype(int)
        t["niveau"] = [niveau_ecart(e, a, seuils, pas) for e, a in zip(t["ecart_pct"], t["annees_apres"])]
        return t

    table, table_a = finir(lignes), finir(lignes_a)
    resume = {"cohortes": int(len(table)),
              "couverture_pct": round(100 * float(table["dans_intervalle"].mean()), 0) if len(table) else None,
              "ecart_median_pct": round(float(table["ecart_pct"].median()), 1) if len(table) else None,
              "niveau_pct": int(round(100 * float(res.params.get("confidence", 0.95)))),
              **{f"n_{n}": int((table["niveau"] == n).sum()) if len(table) else 0 for n in ("vert", "orange", "rouge")}}
    return {"table": table, "table_annee": table_a, "courbes": courbes, "courbes_annee": courbes_a, "fin": str(fin),
            "reference": str(ref), "resume": resume}


def ajouter_reel(figure: dict, reel: dict, annee: bool = False) -> dict:
    """Ajoute à un graphe ``tev_bayes`` (dict Plotly) la réalité observée depuis la référence : pour chaque
    cohorte tracée en couleur, un trait fin à croix de sa couleur, masqué avec elle depuis la légende."""
    couleurs = {}
    for t in figure.get("data", []):
        g = t.get("legendgroup")
        if g and g not in ("contexte", "niveau habituel") and "line" in t and t["line"].get("color") \
                and t.get("mode", "").startswith("lines") and "fill" not in t:
            couleurs.setdefault(g, t["line"]["color"])
    ajoutes = 0
    for c in reel["courbes_annee" if annee else "courbes"]:
        col = couleurs.get(c["cohort"])
        if col is None:
            continue                                  # cohorte non tracée en couleur (contexte, autre groupe)
        figure["data"].append({"type": "scatter", "mode": "lines+markers", "x": c["x"], "y": c["y"],
                               "name": f"{c['cohort']} réel", "legendgroup": c["cohort"], "showlegend": False,
                               "line": {"color": col, "width": 1.5},
                               "marker": {"symbol": "x", "size": 6, "color": col},
                               "hovertemplate": f"{c['cohort']} réel" + "<br>âge %{x}<br>%{y:.0f} ppM<extra></extra>"})
        ajoutes += 1
    if ajoutes:
        figure["data"].append({"type": "scatter", "mode": "lines+markers", "x": [None], "y": [None],
                               "name": f"réel depuis {reel['reference']}", "legendgroup": "réel",
                               "line": {"color": "#374151", "width": 1.5},
                               "marker": {"symbol": "x", "size": 6, "color": "#374151"}})
    return figure


__all__ += ["confronter_au_reel", "ajouter_reel", "niveau_ecart", "SEUILS_ECART", "PAS_PAR_AN"]
