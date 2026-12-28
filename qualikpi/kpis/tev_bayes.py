"""KPI ``tev_bayes`` : projection TEV bayésienne des retours encore à venir, avec intervalles, cascade de niveaux
pour la loi de délai (CAI → sculpture → cluster → ensemble) et repli automatique.

S'ajoute aux projections existantes (``chain_ladder``, ``maturity_projection``, ``tev(projection=True)``) sans les
modifier.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .._utils import as_list, qty
from ..bayes.rapide import (Cohorte, age_quantile, ajuster_weibull_commun, incertitude_t90, prior_beta,
                            projeter_rapide)
from ..bayes.tev_model import weibull_cdf
from ..registry import AS_OF, kpi
from ..result import KPIResult
from ._stats import fr, ref_month
from .analyses import CATEGORY, REF_QUARTER
from .rates import _exposure_frame, _resolve_ref

METHODES = ("rapide", "mcmc")
NIVEAUX_DEFAUT = ["SCULPTURE_C", "CLUSTER_RESULT"]
ENSEMBLE = "ensemble"


def _index(dates: pd.Series, unit: str) -> pd.Series:
    if unit == "Q":
        return dates.dt.year * 4 + dates.dt.quarter - 1
    return dates.dt.year * 12 + dates.dt.month - 1


def _libelle(idx: int, unit: str) -> str:
    if unit == "Q":
        return str(pd.Period(year=int(idx) // 4, quarter=int(idx) % 4 + 1, freq="Q"))
    return f"{int(idx) // 12}-{int(idx) % 12 + 1:02d}"


def _agreger(groupes_membres: list[list[Cohorte]]) -> list[Cohorte]:
    """Cohortes d'un niveau supérieur : somme, cohorte par cohorte, des retours et de la production des membres."""
    par_c: dict[int, list] = {}
    for cohortes in groupes_membres:
        for c in cohortes:
            k = c.extra["c"]
            if k not in par_c:
                par_c[k] = [c.nom, np.zeros(c.hindsight), 0.0, c.hindsight]
            par_c[k][1] = par_c[k][1] + np.asarray(c.counts, float)[: c.hindsight]
            par_c[k][2] += c.n
    return [Cohorte(nom, counts, n, h, {"c": k}) for k, (nom, counts, n, h) in sorted(par_c.items())]


def _correspondance(by, niveau, returns, production) -> dict:
    """Groupe le plus fin (``by``) → valeur du niveau supérieur, lue dans la production, sinon dans les retours."""
    for df in (production, returns):
        if niveau in df.columns and all(c in df.columns for c in by):
            d = df[by + [niveau]].dropna()
            if d.empty:
                continue
            m = d.groupby(by)[niveau].agg(lambda s: s.value_counts().index[0])     # valeur la plus fréquente
            return {(k if isinstance(k, tuple) else (k,)): v for k, v in m.items()}
    return {}


def _mcmc_cohorte(c: Cohorte, horizon, weib, prior, confidence, draws, tune, chains, seed, seule=True,
                  niveau_loi="groupe"):
    """MCMC d'une cohorte (TEVModel), puis repli : forme / échelle du niveau retenu, puis Bayes empirique (None).

    ``seule=False`` : la cohorte est trop jeune pour estimer sa propre loi de délai, on passe directement à la loi
    du niveau retenu."""
    from ..bayes.tev_model import TEVModel
    essais = [] if seule else ["cohorte : trop jeune pour sa propre loi de délai"]
    for niveau, priors in ((("cohorte", None),) if seule else ()) + (
            (niveau_loi, {"shape": weib["shape"], "scale": weib["scale"],
                          "return_probability": ("Beta", {"alpha": prior["alpha"], "beta": prior["beta"]})}),):
        try:
            m = TEVModel(c.counts, c.n, c.hindsight).fit(priors=priors, draws=draws, tune=tune, chains=chains,
                                                         random_seed=seed)
        except Exception as exc:                                  # échantillonnage impossible, PyMC absent…
            essais.append(f"{niveau} : échec ({type(exc).__name__})")
            continue
        s = m.summary(horizon, confidence)
        diag = f"R-hat {s['r_hat']:.3f}, ESS {s['ess']:.0f}, divergences {s['divergences']}"
        if s["ok"]:
            p = m.traces["return_probability"]
            a = (1 - confidence) / 2
            pred = m.predict(np.arange(horizon + 1), factor=1e6, cumulated=True)
            lo, med, hi = np.quantile(pred, [a, 0.5, 1 - a], axis=0)
            s.update({"return_probability_lower": float(np.quantile(p, a)),
                      "return_probability_upper": float(np.quantile(p, 1 - a)),
                      "courbe": {"median": med.round(3).tolist(), "lower": lo.round(3).tolist(),
                                 "upper": hi.round(3).tolist()}})
            methode = "mcmc" if niveau == "cohorte" else f"mcmc (loi de délai : {niveau_loi})"
            return s, methode, niveau, "; ".join(essais + [f"{niveau} : convergé ({diag})"])
        essais.append(f"{niveau} : non convergé ({diag})")
    return None, None, None, "; ".join(essais)


@kpi(
    "tev_bayes",
    label="Projection TEV bayésienne (retours encore à venir)",
    description="Projette le ppM cumulé de chaque cohorte de fabrication à un âge donné (ou à maturité) avec le "
                "modèle TEV bayésien : proportion de pneus qui reviendront × délai de retour Weibull, censure des "
                "pneus pas encore revenus, intervalle de confiance. La forme de la courbe des délais vient du "
                "niveau le plus fin qui a assez de recul, de retours et de précision (CAI → sculpture → cluster → "
                "ensemble, réglable) ; le niveau de retours reste propre à chaque CAI. Méthode rapide par défaut "
                "(Bayes empirique, sans MCMC) ; méthode MCMC (TEVModel de bibeye) au choix, avec repli automatique.",
    requires=("returns", "production"), category=CATEGORY,
    params={
        "by": {"type": ["string", "array", "null"], "default": None,
               "description": "Groupe projeté (niveau le plus fin), ex. CAI. Défaut : tout le périmètre d'un bloc."},
        "levels": {"type": ["array", "null"], "default": NIVEAUX_DEFAUT,
                   "description": "Niveaux supérieurs pour la loi de délai, du plus fin au plus large, après "
                                  "« by » et avant l'ensemble des données. Défaut : sculpture puis cluster "
                                  "(SCULPTURE_C, CLUSTER_RESULT) ; ex. [\"SCULPTURE_C\", \"PCP\"]. Un niveau "
                                  "absent des données est ignoré (avertissement)."},
        "unit": {"type": "string", "enum": ["Q", "M"], "default": "Q",
                 "description": "Unité des cohortes et des âges : trimestre (Q) ou mois (M)."},
        "horizon": {"type": ["integer", "string"], "default": 20,
                    "description": "Âge projeté, dans l'unité choisie, ou \"auto\" : âge de maturité (T90, âge "
                                   "auquel 90 % des retours sont arrivés) de la loi de délai retenue."},
        "method": {"type": "string", "enum": list(METHODES), "default": "rapide",
                   "description": "rapide (Bayes empirique, sans MCMC) ou mcmc (TEVModel, PyMC requis)."},
        "confidence": {"type": "number", "default": 0.95, "description": "Niveau des intervalles."},
        "min_returns": {"type": "integer", "default": 10,
                        "description": "Condition de volume : retours minimum d'un niveau pour fournir la loi de "
                                       "délai. À baisser pour les dommages rares (la condition de précision reste "
                                       "le vrai garde-fou)."},
        "recul_min": {"type": "number", "default": 0.5,
                      "description": "Condition de recul : la cohorte la plus ancienne d'un niveau doit avoir au "
                                     "moins cette fraction du T90 du niveau du dessus (0,5 = la moitié de l'âge "
                                     "de maturité ; 0,33 = un tiers)."},
        "precision_max": {"type": "number", "default": 0.2,
                          "description": "Condition de précision : incertitude relative maximale sur le T90 du "
                                         "niveau (0,2 = âge de maturité connu à ± 20 %)."},
        "dispersion_min": {"type": "number", "default": 0.3,
                           "description": "Écart relatif minimal supposé entre cohortes : limite le rapprochement "
                                          "d'une cohorte récente vers le niveau habituel de son groupe."},
        "band_min": {"type": "number", "default": 0.1,
                     "description": "Largeur relative minimale de la variabilité habituelle entre cohortes (haut "
                                    "du niveau habituel)."},
        "mcmc_maturity_min": {"type": "number", "default": 0.5,
                              "description": "MCMC : part minimale des retours déjà vue pour ajuster une cohorte "
                                             "seule ; en dessous, loi de délai du niveau retenu."},
        "draws": {"type": "integer", "default": 1000, "description": "MCMC : tirages par chaîne."},
        "tune": {"type": "integer", "default": 1000, "description": "MCMC : itérations de chauffe par chaîne."},
        "chains": {"type": "integer", "default": 4, "description": "MCMC : nombre de chaînes."},
        "seed": {"type": "integer", "default": 0},
        "ref_quarter": REF_QUARTER,
        "as_of": AS_OF,
    },
)
def tev_bayes(returns, production, by=None, levels=None, unit="Q", horizon=20, method="rapide", confidence=0.95,
              min_returns=10, recul_min=0.5, precision_max=0.2, dispersion_min=0.3, band_min=0.1,
              mcmc_maturity_min=0.5, draws=1000, tune=1000, chains=4, seed=0, ref_quarter=None,
              as_of=None) -> KPIResult:
    """Projection TEV bayésienne : quel ppM chaque cohorte de fabrication atteindra-t-elle à ``horizon`` ?

    Modèle (repris du TEVModel de bibeye)
        Une proportion ``p`` des pneus d'une cohorte reviendra un jour, avec un délai de retour de loi de Weibull
        (forme, échelle) ; les pneus pas encore revenus sont censurés (« plus tard, ou jamais »). Projection :
        retours observés + production · p · (F(horizon) − F(recul)). Triangle cohorte de fabrication × âge dans
        l'unité ``unit`` (trimestre ou mois), construit à partir de ``returns`` et ``production``.

    Deux paramètres, deux sources
        - La **forme de la courbe des délais** (Weibull) a besoin de recul et de retours. Elle est prise au niveau
          le plus fin qui le permet, parmi ``by`` (ex. CAI), les ``levels`` (défaut : sculpture puis cluster) et
          l'ensemble des données chargées.
        - Le **niveau de retours** ``p`` reste propre à chaque cohorte du groupe ``by`` : un CAI qui retourne deux
          fois plus que sa sculpture reste deux fois plus haut, même s'il emprunte la forme de la sculpture.

    Choix du niveau de la loi de délai (cascade, du haut vers le bas)
        On part de l'ensemble et on descend (cluster, sculpture, CAI). Un niveau remplace la loi du niveau du
        dessus seulement s'il remplit trois conditions :

        1. **recul** : sa cohorte la plus ancienne a au moins ``recul_min`` × T90 du dernier niveau retenu au-dessus
           (T90 = âge auquel 90 % des retours sont arrivés ; il vient des données, donc s'adapte à chaque dommage) ;
        2. **volume** : au moins ``min_returns`` retours ;
        3. **précision** : T90 estimé à ± ``precision_max`` près (avec peu de retours, la précision est mauvaise et
           le niveau est refusé, quel que soit le seuil de volume).

        L'ensemble doit au moins remplir les conditions 2 et 3 ; sinon, pas de projection (signalé). Colonnes
        ``level`` / ``level_value`` : niveau retenu ; ``t90`` : son âge de maturité ; ``level_choice`` : détail
        des conditions, niveau par niveau. Exemple : un CAI premier de sa sculpture, avec 3 trimestres de recul,
        prend la forme de son cluster et garde son propre niveau de retours.

    Méthodes
        - ``method="rapide"`` (défaut) : forme et échelle du niveau retenu (maximum de vraisemblance, incertitude
          par la courbure) ; ``p`` de chaque cohorte avec un prior bêta estimé sur les cohortes avancées du groupe
          (une cohorte récente est ramenée vers son groupe, une cohorte avancée garde sa valeur) ; loi a posteriori
          exacte sur une grille. Pas d'échantillonnage, donc pas de non-convergence.
        - ``method="mcmc"`` : TEVModel par cohorte (PyMC). Non-convergence (R-hat, ESS, divergences) ou cohorte
          trop jeune (moins de ``mcmc_maturity_min`` des retours déjà vus) : forme et échelle du niveau retenu
          fixées, ``p`` tiré vers le groupe ; si cela échoue aussi, méthode rapide. Colonne ``method`` : méthode
          réellement utilisée ; ``convergence`` : journal des essais.

    Intervalles et alerte
        Niveau ``confidence`` (95 % par défaut). ``lower_ppm`` / ``upper_ppm`` : ppM projeté (retours encore à
        venir ; les retours déjà observés sont des faits). ``rate_ppm`` (+ bornes) : taux sous-jacent de la cohorte
        (p × F(horizon)), qui tient compte de l'aléa des retours déjà observés. Niveau habituel (``reference_ppm``) :
        cohorte typique du groupe ; haut du niveau habituel (``reference_upper_ppm``) : variabilité entre cohortes
        (au moins ``band_min``). ``above_reference`` : cohorte en cours dont le taux dépasse le haut du niveau
        habituel et dont la borne basse dépasse le niveau habituel ; ``finished_above`` : idem pour une cohorte mûre.

    Entrées
        - ``returns`` : ``return_date``, ``prod_date``, ``quantity`` (+ colonnes de ``by``).
        - ``production`` : ``prod_date``, ``quantity`` (+ colonnes de ``by``).
        - Colonnes des ``levels`` dans l'une des deux tables (correspondance groupe → niveau).

    Sortie (``table``, une ligne par groupe × cohorte)
        ``cohort``, ``production``, ``age_observed``, ``observed_returns``, ``observed_ppm``, ``horizon``,
        ``projected_ppm``, ``lower_ppm``, ``upper_ppm``, ``maturity_pct``, ``return_probability`` (+ bornes),
        ``rate_ppm`` (+ bornes), ``shape``, ``scale``, ``t90``, ``level``, ``level_value``, ``level_choice``,
        ``reference_ppm``, ``reference_upper_ppm``, ``method``, ``convergence``, ``status``, ``above_reference``,
        ``finished_above``. ``value`` = nombre de cohortes nettement au-dessus. ``meta`` : ``reference_ppm``,
        ``curves`` (ppM cumulé par âge avec intervalle), ``weibull`` (loi retenue par groupe), ``prior``,
        ``methods``, ``levels_used``, ``headline``.
    """
    # ------------------------------------------------------------------ contrôles
    if method not in METHODES:
        raise ValueError(f"tev_bayes : method doit valoir {' ou '.join(METHODES)}.")
    if unit not in ("Q", "M"):
        raise ValueError("tev_bayes : unit doit valoir 'Q' (trimestre) ou 'M' (mois).")
    if "prod_date" not in returns.columns:
        raise KeyError("tev_bayes : colonne 'prod_date' requise dans returns.")
    if not 0 < confidence < 1:
        raise ValueError("tev_bayes : confidence doit être entre 0 et 1.")
    if isinstance(horizon, str) and horizon.strip().isdigit():          # « 20 » saisi comme texte
        horizon = int(horizon)
    auto = isinstance(horizon, str)
    if auto and horizon.strip().lower() != "auto":
        raise ValueError("tev_bayes : horizon doit être un entier ou \"auto\".")
    by = as_list(by)
    for c in by:
        if c not in returns.columns or c not in production.columns:
            raise KeyError(f"tev_bayes : colonne '{c}' absente de returns ou de production.")
    levels = NIVEAUX_DEFAUT if levels is None else as_list(levels)
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    ref_idx = ref.year * 4 + ref.quarter - 1 if unit == "Q" else ref_month(ref)
    nom_unite = "trimestres" if unit == "Q" else "mois"
    nom_fin = "+".join(by) if by else "périmètre"
    warnings: list[str] = []

    # ------------------------------------------------------------------ triangle par groupe le plus fin
    exp, _ = _exposure_frame("production", None, production, "tev_bayes")
    exp = exp.assign(_c=_index(exp["_date"], unit))
    vol = exp[exp["_c"] <= ref_idx].groupby(by + ["_c"])["_qty"].sum()
    vol = vol[vol > 0]
    if vol.empty:
        raise ValueError("tev_bayes : aucune cohorte avec de la production avant la période de référence.")
    r = returns.dropna(subset=["return_date", "prod_date"])
    r = r.assign(_c=_index(r["prod_date"], unit), _q=qty(r))
    r = r.assign(_a=_index(r["return_date"], unit) - r["_c"])
    r = r[(_index(r["return_date"], unit) <= ref_idx) & (r["_a"] >= 0)]
    comptes = r.groupby(by + ["_c", "_a"])["_q"].sum()
    groupes: dict[tuple, list[Cohorte]] = {}
    for cle, n in vol.items():
        cle = cle if isinstance(cle, tuple) else (cle,)
        g, c = cle[:-1], int(cle[-1])
        h = ref_idx - c + 1
        counts = np.zeros(h)
        try:
            sous = comptes.loc[cle] if by else comptes.loc[c]
        except KeyError:
            sous = pd.Series(dtype=float)
        for a, v in sous.items():
            if 0 <= int(a) < h:
                counts[int(a)] = v
        groupes.setdefault(g, []).append(Cohorte(_libelle(c, unit), counts, float(n), h, {"c": c}))

    # ------------------------------------------------------------------ niveaux supérieurs
    niveaux_actifs, correspondances = [], {}
    if by:
        for niv in levels:
            m = _correspondance(by, niv, returns, production)
            if m:
                niveaux_actifs.append(niv)
                correspondances[niv] = m
            else:
                warnings.append(f"Niveau « {niv} » absent des données : ignoré pour la loi de délai.")
    noeuds: dict[tuple, list[Cohorte]] = {}

    def cohortes_noeud(niv, val):
        cle = (niv, val)
        if cle not in noeuds:
            if niv == ENSEMBLE:
                noeuds[cle] = _agreger(list(groupes.values())) if by else groupes[()]
            elif niv == nom_fin:
                noeuds[cle] = groupes[val]
            else:
                noeuds[cle] = _agreger([cs for g, cs in groupes.items() if correspondances[niv].get(g) == val])
        return noeuds[cle]

    ajustements: dict[tuple, dict] = {}

    def ajustement(niv, val):
        cle = (niv, val)
        if cle not in ajustements:
            cs = cohortes_noeud(niv, val)
            w = ajuster_weibull_commun(cs, min_retours=1)
            ajustements[cle] = {
                "weib": w, "retours": float(sum(c.retours for c in cs)),
                "recul": max((c.hindsight for c in cs if c.n > 0), default=0),
                "t90": age_quantile(0.9, w["shape"], w["scale"]) if w else float("nan"),
                "incertitude": incertitude_t90(w, confidence) if w else float("inf"),
            }
        return ajustements[cle]

    def choisir(g):
        """Cascade du haut vers le bas : niveau le plus fin qui remplit recul, volume et précision."""
        chaine = [(nom_fin, g)] + [(n, correspondances[n][g]) for n in niveaux_actifs if g in correspondances[n]]
        if by:
            chaine.append((ENSEMBLE, ENSEMBLE))
        retenu, journal = None, []
        for niv, val in reversed(chaine):
            a = ajustement(niv, val)
            if niv in (ENSEMBLE, "périmètre"):
                nom = niv
            else:
                nom = f"{niv} {' / '.join(map(str, val)) if isinstance(val, tuple) else val}"
            motifs = []
            if a["retours"] < min_returns:
                motifs.append(f"{a['retours']:.0f} retours < {min_returns}")
            if not a["weib"]:
                motifs.append("loi de délai non ajustable")
            elif a["incertitude"] > precision_max:
                inc = "inconnue" if not np.isfinite(a["incertitude"]) else f"± {a['incertitude'] * 100:.0f} %"
                motifs.append(f"T90 à {inc} > ± {precision_max * 100:.0f} %")
            if retenu is not None and a["recul"] < recul_min * retenu[2]["t90"]:
                motifs.append(f"recul {a['recul']} < {recul_min:g} × T90 ({retenu[2]['t90']:.1f})")
            if motifs:
                journal.append(f"{nom} : refusé ({', '.join(motifs)})")
            else:
                retenu = (niv, val, a)
                journal.append(f"{nom} : retenu (T90 {a['t90']:.1f} {nom_unite} à ± {a['incertitude'] * 100:.0f} %, "
                               f"recul {a['recul']}, {a['retours']:.0f} retours)")
        return retenu, " ; ".join(journal)

    # ------------------------------------------------------------------ projection
    lignes, courbes = [], []
    infos_weib, infos_prior, references, cv_groupes, niveaux_ref, fh_groupes, horizons = {}, {}, {}, {}, {}, {}, {}
    for g, cohortes in groupes.items():
        etiquette = " / ".join(str(x) for x in g) if g else "périmètre"
        retenu, journal = choisir(g)
        if retenu is None:
            warnings.append(f"{etiquette} : projection impossible (aucun niveau n'a assez de retours et de "
                            f"précision pour la loi de délai).")
            for c in cohortes:
                lignes.append({**dict(zip(by, g)), "cohort": c.nom, "production": c.n, "age_observed": c.hindsight,
                               "observed_returns": c.retours, "method": "aucune", "level": "—",
                               "level_choice": journal, "convergence": "données insuffisantes"})
            continue
        niv, val, a = retenu
        weib = a["weib"]
        H = max(1, int(math.ceil(a["t90"]))) if auto else int(horizon)
        horizons[g] = H
        prior = prior_beta(cohortes, weib["shape"], weib["scale"], dispersion_min=dispersion_min)
        valeur_txt = "" if niv in (ENSEMBLE, "périmètre") else (
            " / ".join(map(str, val)) if isinstance(val, tuple) else str(val))
        infos_weib[etiquette] = {"shape": weib["shape"], "scale": weib["scale"], "t90": a["t90"], "level": niv,
                                 "level_value": valeur_txt, "uncertainty_t90": a["incertitude"], "choice": journal}
        infos_prior[etiquette] = {k: prior[k] for k in ("alpha", "beta", "mean", "force", "cohortes_avancees",
                                                         "cv_entre_cohortes")}
        cv = prior["cv_entre_cohortes"]
        cv_groupes[g] = max(cv if cv is not None else dispersion_min, band_min)
        fh_groupes[g] = float(weibull_cdf(float(H), weib["scale"], weib["shape"]))
        niveaux_ref[g] = prior["mean"] * fh_groupes[g] * 1e6
        rapides = projeter_rapide(cohortes, H, weib, prior, confidence, seed=seed)
        for c, s in zip(cohortes, rapides):
            mure = c.hindsight >= H
            methode, conv = "bayes empirique", ("sans échantillonnage" if weib["cov"] is not None
                                                else weib["statut"])
            niveau_ligne = niv
            if mure:
                methode, conv = "observé", "—"
            elif method == "mcmc":
                seule = float(weibull_cdf(float(c.hindsight), weib["scale"], weib["shape"])) >= mcmc_maturity_min
                res, m_mcmc, niv_mcmc, jr = _mcmc_cohorte(c, H, weib, prior, confidence, draws, tune, chains, seed,
                                                          seule=seule, niveau_loi=niv)
                if res is not None:
                    s, methode, conv = res, m_mcmc, jr
                    niveau_ligne = niv_mcmc
                else:
                    methode, conv = "bayes empirique (repli)", jr
            obs = float(np.asarray(c.counts)[: min(c.hindsight, H)].sum())
            lignes.append({
                **dict(zip(by, g)), "cohort": c.nom, "production": c.n, "age_observed": c.hindsight,
                "observed_returns": obs, "observed_ppm": obs / c.n * 1e6, "horizon": H,
                "projected_ppm": s["ppm_median"], "lower_ppm": s["ppm_lower"], "upper_ppm": s["ppm_upper"],
                "return_probability": s["return_probability"],
                "return_probability_lower": s.get("return_probability_lower"),
                "return_probability_upper": s.get("return_probability_upper"),
                "shape": s["shape"], "scale": s["scale"], "t90": a["t90"],
                "level": niveau_ligne, "level_value": valeur_txt, "level_choice": journal,
                "method": methode, "convergence": conv, "status": "mûre" if mure else "projetée",
            })
            courbes.append({**{str(k): str(v) for k, v in zip(by, g)}, "cohort": c.nom, "horizon": H,
                            **s["courbe"]})

    # ------------------------------------------------------------------ niveau habituel et alerte
    t = pd.DataFrame(lignes)
    for col in ("observed_ppm", "horizon", "projected_ppm", "lower_ppm", "upper_ppm", "return_probability",
                "return_probability_lower", "return_probability_upper", "shape", "scale", "t90"):
        if col not in t.columns:
            t[col] = np.nan
        t[col] = pd.to_numeric(t[col], errors="coerce")
    for col in ("level", "level_value", "level_choice", "method", "convergence"):
        if col not in t.columns:
            t[col] = ""
    t["status"] = t["status"].fillna("non projetée") if "status" in t.columns else "non projetée"
    with np.errstate(divide="ignore", invalid="ignore"):
        t["maturity_pct"] = np.where(t["projected_ppm"] > 0, t["observed_ppm"] / t["projected_ppm"] * 100, np.nan)
    from scipy.stats import norm
    z = float(norm.ppf(0.5 + confidence / 2))
    t["reference_ppm"] = np.nan
    t["reference_upper_ppm"] = np.nan
    fh = pd.Series(np.nan, index=t.index)
    for g, sous in (t.groupby(by, sort=False) if by else [((), t)]):
        g = g if isinstance(g, tuple) else (g,)
        ref_ppm = float(niveaux_ref.get(g, np.nan))
        t.loc[sous.index, "reference_ppm"] = ref_ppm
        t.loc[sous.index, "reference_upper_ppm"] = ref_ppm * (1 + z * cv_groupes.get(g, dispersion_min))
        fh.loc[sous.index] = fh_groupes.get(g, np.nan) * 1e6
        references[" / ".join(str(x) for x in g) if by else "périmètre"] = ref_ppm
    # comparaison sur le taux sous-jacent (p × F(horizon)) : l'aléa des retours déjà observés est pris en compte
    t["rate_ppm"] = t["return_probability"] * fh
    t["rate_lower_ppm"] = t["return_probability_lower"] * fh
    t["rate_upper_ppm"] = t["return_probability_upper"] * fh
    au_dessus = (t["rate_ppm"] > t["reference_upper_ppm"]) & (t["rate_lower_ppm"] > t["reference_ppm"])
    t["above_reference"] = au_dessus & (t["status"] == "projetée")
    t["finished_above"] = au_dessus & (t["status"] == "mûre")
    cols = by + ["cohort", "production", "age_observed", "observed_returns", "observed_ppm", "horizon",
                 "projected_ppm", "lower_ppm", "upper_ppm", "maturity_pct", "return_probability",
                 "return_probability_lower", "return_probability_upper", "rate_ppm", "rate_lower_ppm",
                 "rate_upper_ppm", "shape", "scale", "t90", "level", "level_value", "level_choice", "reference_ppm",
                 "reference_upper_ppm", "method", "convergence", "status", "above_reference", "finished_above"]
    t = t[cols]

    # ------------------------------------------------------------------ synthèse
    above = t[t["above_reference"]]
    methodes = t["method"].value_counts().to_dict()
    projetes = t[t["method"] != "aucune"]
    niveaux_utilises = (projetes.drop_duplicates(by)["level"].value_counts().to_dict()
                        if by and len(projetes) else {})
    pct = int(round(confidence * 100))
    h_txt = "à maturité (T90)" if auto else f"à {horizon} {nom_unite}"
    if len(above):
        lst = ", ".join(f"{' / '.join(str(x) for x in row[:-2])} {row[-2]} ({fr(row[-1], 0)} ppM)".strip()
                        for row in above[by + ["cohort", "projected_ppm"]].head(4).itertuples(index=False))
        head = (f"{len(above)} cohorte(s) en cours ont un taux de retour nettement au-dessus du niveau habituel "
                f"(au-delà de la variabilité habituelle entre cohortes, intervalle {pct} %) ; ppM projeté {h_txt} : "
                f"{lst}{'…' if len(above) > 4 else ''}.")
    else:
        ref_txt = fr(next(iter(references.values()), float("nan")), 0) if len(references) == 1 else "par groupe"
        head = (f"Aucune cohorte en cours ne se projette nettement au-dessus du niveau habituel ({ref_txt} ppM "
                f"{h_txt}).")
    if niveaux_utilises:
        head += " Loi de délai prise au niveau : " + ", ".join(f"{k} ({v} groupe(s))"
                                                                for k, v in niveaux_utilises.items()) + "."
    elif infos_weib:
        w0 = next(iter(infos_weib.values()))
        head += (f" Loi de délai apprise sur les cohortes du {w0['level']} (T90 {fr(w0['t90'], 1)} {nom_unite}) ; "
                 f"préciser by (ex. CAI) pour la cascade CAI → sculpture → cluster.")
    replis = int(sum(v for k, v in methodes.items() if "repli" in k or "loi de délai" in k))
    if replis:
        head += f" {replis} projection(s) par méthode de repli (voir la colonne method)."
    reference = next(iter(references.values())) if len(references) == 1 else None
    h_unique = next(iter(horizons.values())) if len(set(horizons.values())) == 1 else None
    return KPIResult(
        "tev_bayes", t, float(len(above)), "cohorte(s) au-dessus du niveau habituel",
        f"Cohortes en dérive — TEV bayésienne {h_txt}", "",
        dict(by=by or None, levels=niveaux_actifs or None, unit=unit, horizon=horizon, method=method,
             confidence=confidence, min_returns=min_returns, recul_min=recul_min, precision_max=precision_max,
             dispersion_min=dispersion_min, band_min=band_min, mcmc_maturity_min=mcmc_maturity_min,
             ref_quarter=str(ref)),
        meta={"reference_ppm": reference if reference is not None else references, "curves": courbes,
              "weibull": infos_weib, "prior": infos_prior, "methods": methodes, "levels_used": niveaux_utilises,
              "unit": unit, "confidence": confidence, "above": above["cohort"].tolist(), "headline": head},
        plot_defaults={"kind": "tev_bayes", "reference_ppm": reference, "horizon": h_unique or "auto",
                       "unit": unit, "confidence": confidence, "by": by, "curves": courbes},
        warnings=warnings)
