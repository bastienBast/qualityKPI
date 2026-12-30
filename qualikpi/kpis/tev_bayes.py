"""KPI ``tev_bayes`` : projection TEV bayésienne des retours encore à venir, avec intervalles, cascade de niveaux
pour la loi de délai (CAI → sculpture → cluster → ensemble) et repli automatique.

S'ajoute aux projections existantes (``chain_ladder``, ``maturity_projection``, ``tev(projection=True)``) sans les
modifier.
"""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd

from .._utils import as_list, qty
from ..bayes.rapide import (avec_aleas, Cohorte, age_quantile, ajuster_weibull_commun, incertitude_t90, prior_beta,
                            projeter_rapide)
from ..bayes.tev_model import weibull_cdf
from ..registry import AS_OF, kpi
from ..suivi import signaler
from ..result import KPIResult
from ._stats import fr, ref_month
from .analyses import CATEGORY, REF_QUARTER
from .rates import _exposure_frame, _resolve_ref

METHODES = ("rapide", "mcmc")
NIVEAUX_DEFAUT = ["SCULPTURE_C", "CLUSTER_RESULT"]
ENSEMBLE = "ensemble"
UNITES = ("Q", "M", "A")
NOMS_UNITE = {"Q": "trimestres", "M": "mois", "A": "années"}
PAR_AN = {"Q": 4, "M": 12, "A": 1}
#: nombre de périodes futures par défaut (retours par période calendaire, cohortes à venir) : deux ans
FUTUR_DEFAUT = {"Q": 8, "M": 24, "A": 2}
TOTAL = "TOTAL"


def _index(dates: pd.Series, unit: str) -> pd.Series:
    if unit == "Q":
        return dates.dt.year * 4 + dates.dt.quarter - 1
    if unit == "A":
        return dates.dt.year
    return dates.dt.year * 12 + dates.dt.month - 1


def _libelle(idx: int, unit: str) -> str:
    if unit == "Q":
        return str(pd.Period(year=int(idx) // 4, quarter=int(idx) % 4 + 1, freq="Q"))
    if unit == "A":
        return str(int(idx))
    return f"{int(idx) // 12}-{int(idx) % 12 + 1:02d}"


def indice_reference(ref: pd.Period, unit: str) -> int:
    """Dernière période complète, dans l'unité : trimestre ou mois de référence ; en année, l'année de référence si
    le trimestre de référence est le 4e, sinon l'année d'avant (une année entamée n'est pas une cohorte complète)."""
    if unit == "Q":
        return ref.year * 4 + ref.quarter - 1
    if unit == "A":
        return ref.year if ref.quarter == 4 else ref.year - 1
    return ref_month(ref)


def periodes_futures(ref: pd.Period, unit: str, n: int | None = None) -> list[str]:
    """Libellés des ``n`` périodes qui suivent la référence (défaut : deux ans), pour préparer une saisie."""
    i0 = indice_reference(ref, unit)
    return [_libelle(i0 + j, unit) for j in range(1, (n or FUTUR_DEFAUT[unit]) + 1)]


_RE_AN = re.compile(r"^(\d{4})$")
_RE_TRIM = re.compile(r"^(\d{4})\s*[-_/ ]?\s*[QqTt]\s*([1-4])$")
_RE_MOIS = re.compile(r"^(\d{4})\s*[-_/]?\s*(\d{1,2})$")


def _periode(libelle, unit: str) -> tuple[int, list[int]]:
    """Période saisie → (finesse, indices dans l'unité) ; finesse 0 = mois, 1 = trimestre, 2 = année."""
    s = str(libelle).strip()
    m = _RE_AN.match(s)
    if m:
        y = int(m[1])
        return 2, [y] if unit == "A" else [y * PAR_AN[unit] + i for i in range(PAR_AN[unit])]
    m = _RE_TRIM.match(s)
    if m:
        y, q = int(m[1]), int(m[2])
        if unit == "A":
            raise ValueError(f"tev_bayes : période « {s} » (trimestre) avec unit='A' : saisir l'année.")
        return 1, [y * 4 + q - 1] if unit == "Q" else [y * 12 + (q - 1) * 3 + i for i in range(3)]
    m = _RE_MOIS.match(s)
    if m and 1 <= int(m[2]) <= 12:
        if unit != "M":
            raise ValueError(f"tev_bayes : période « {s} » (mois) plus fine que l'unité choisie ({NOMS_UNITE[unit]}).")
        return 0, [int(m[1]) * 12 + int(m[2]) - 1]
    raise ValueError(f"tev_bayes : période « {s} » illisible (formats : 2027, 2027Q1 ou 2027T1, 2027-03).")


def _nombre(v):
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA:
        return None
    if isinstance(v, str):
        v = v.replace("\u202f", "").replace(" ", "").replace("%", "").replace(",", ".")
        if not v:
            return None
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(f"tev_bayes : valeur « {v} » non numérique.") from None


def _paires(entrees) -> list[tuple]:
    """dict période → valeur, liste de paires ou d'enregistrements, ou DataFrame (période, valeur)."""
    if entrees is None:
        return []
    if isinstance(entrees, pd.DataFrame):
        if entrees.shape[1] < 2:
            raise ValueError("tev_bayes : la saisie doit avoir une colonne période et une colonne valeur.")
        cols = list(entrees.columns)
        kp = next((c for c in cols if str(c).lower() in ("period", "période", "periode")), cols[0])
        kv = [c for c in cols if c != kp][0]
        brut = list(zip(entrees[kp], entrees[kv]))
    elif isinstance(entrees, dict):
        brut = list(entrees.items())
    else:
        brut = []
        for e in entrees:
            if isinstance(e, dict):
                vals = list(e.values())
                brut.append((e.get("period", e.get("période", vals[0])), e.get("value", e.get("valeur", vals[-1]))))
            else:
                brut.append(tuple(e))
    sortie = []
    for per, val in brut:
        v = _nombre(val)
        if per is None or str(per).strip() in ("", "nan", "None") or v is None:
            continue
        sortie.append((str(per).strip(), v))
    return sortie


def _repartir(paires: list[tuple], unit: str, somme: bool, nom: str, warnings: list) -> dict[int, float]:
    """Saisie → valeur par période de l'unité. Les périodes les plus fines l'emportent. ``somme=True``
    (production) : la valeur d'une période large (année, trimestre en mois) est répartie à parts égales sur ses
    sous-périodes non saisies, après déduction des saisies plus fines ; ``somme=False`` (%) : même valeur pour
    chaque sous-période non saisie."""
    lues = sorted(((*_periode(lib, unit), v, lib) for lib, v in paires), key=lambda t: t[0])
    res: dict[int, float] = {}
    for _, idx, v, lib in lues:
        libres = [i for i in idx if i not in res]
        if not libres:
            if not somme or abs(v - sum(res[i] for i in idx)) > 1e-6:
                warnings.append(f"{nom} : {lib} déjà couvert par des saisies plus fines ou en double : ignoré.")
            continue
        if not somme:
            res.update({i: v for i in libres})
            continue
        reste = v - sum(res[i] for i in idx if i in res)
        if reste < 0:
            warnings.append(f"{nom} : {lib} = {v:g} est inférieur à ses sous-périodes déjà saisies : 0 pour les "
                            f"autres sous-périodes.")
            reste = 0.0
        res.update({i: reste / len(libres) for i in libres})
    return res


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


def _ordonner_niveaux(niveaux: list, correspondances: dict, warnings: list) -> list:
    """Vérifie l'ordre et l'emboîtement des niveaux, sans rien réordonner.

    La cascade lit ``levels`` dans l'ordre saisi, du plus fin au plus large. Les données fournies sont souvent un
    extrait (ex. une seule sculpture chargée) : un niveau y a alors une seule valeur et paraît « large » à tort.
    On ne réordonne donc pas ; on avertit seulement quand les données le montrent nettement, entre deux niveaux
    qui ont chacun au moins deux valeurs :

    - ordre inversé : le niveau suivant est inclus dans le précédent, pas l'inverse ;
    - pas d'emboîtement : une valeur du niveau fin est répartie sur plusieurs valeurs du suivant.
    """
    def vers(fin, large):
        m = {}
        for g, v in correspondances[fin].items():
            if g in correspondances[large]:
                m.setdefault(v, set()).add(correspondances[large][g])
        return m

    for fin, large in zip(niveaux, niveaux[1:]):
        if min(len(set(correspondances[n].values())) for n in (fin, large)) < 2:
            continue                                  # extrait des données : rien à conclure
        a_cheval = [v for v, dessus in vers(fin, large).items() if len(dessus) > 1]
        if not a_cheval:
            continue
        inverse = all(len(d) == 1 for d in vers(large, fin).values())
        if inverse:
            warnings.append(f"Niveaux : « {large} » paraît plus fin que « {fin} » (chaque {large} tombe dans un "
                            f"seul {fin}) ; la cascade lit levels du plus fin au plus large : vérifier l'ordre.")
        else:
            warnings.append(f"« {fin} » n'est pas inclus dans « {large} » ({len(a_cheval)} valeur(s) de {fin} "
                            f"réparties sur plusieurs {large}, ex. {a_cheval[0]}) : la cascade entre ces deux "
                            "niveaux n'a pas de sens.")
    return niveaux


def _annees_glissantes(fins_g: dict, n_fenetres, ref_idx: int, unit: str, by: list, quantiles,
                       total: bool) -> pd.DataFrame:
    """Années glissantes « à maturité », comme l'IQLE projeté : pour la fenêtre k (0 = la plus récente), les
    cohortes des 3 années qui finissent à la référence moins k ans, la somme de leurs retours à l'horizon
    (observés + projetés, tirage par tirage) rapportée à la somme de leur production (ou de leurs ventes)."""
    if not n_fenetres:
        return pd.DataFrame()
    par_an = PAR_AN[unit]
    lignes, cumul = [], {}

    def ligne(cle, k, ret, n, obs, nb):
        med, lo, hi = quantiles(ret)
        fin = ref_idx - par_an * k
        lignes.append({**cle, "window": k, "period_end": _libelle(fin, unit),
                       "first_cohort": _libelle(fin - 3 * par_an + 1, unit), "cohorts": nb, "production": n,
                       "observed_returns": obs, "projected_returns": med, "projected_returns_lower": lo,
                       "projected_returns_upper": hi, "projected_ppm": med / n * 1e6,
                       "projected_ppm_lower": lo / n * 1e6, "projected_ppm_upper": hi / n * 1e6,
                       "share_projected": float(1 - obs / med) if med > 0 else 0.0})

    for g, fins in fins_g.items():
        for k in range(int(n_fenetres)):
            fin = ref_idx - par_an * k
            cs = [i for i in fins if fin - 3 * par_an + 1 <= i <= fin]
            n = sum(fins[i][1] for i in cs)
            if not cs or n <= 0:
                continue
            ret = sum(fins[i][0] for i in cs)
            obs = sum(fins[i][2] for i in cs)
            ligne(dict(zip(by, g)), k, ret, n, obs, len(cs))
            t = cumul.setdefault(k, [0.0, 0.0, 0.0, 0])
            t[0], t[1], t[2], t[3] = t[0] + ret, t[1] + n, t[2] + obs, t[3] + len(cs)
    if total:
        for k, (ret, n, obs, nb) in sorted(cumul.items()):
            ligne({b: TOTAL for b in by}, k, ret, n, obs, nb)
    return pd.DataFrame(lignes)


def _mcmc_cohorte(c: Cohorte, horizon, weib, prior, confidence, draws, tune, chains, seed, seule=True,
                  niveau_loi="groupe", rappel=None):
    """MCMC d'une cohorte (TEVModel), puis repli : forme / échelle du niveau retenu, puis Bayes empirique (None).

    ``seule=False`` : la cohorte est trop jeune pour estimer sa propre loi de délai, on passe directement à la loi
    du niveau retenu."""
    from ..bayes.tev_model import TEVModel
    essais = [] if seule else ["cohorte : trop jeune pour sa propre loi de délai"]
    for niveau, priors in ((("cohorte", None),) if seule else ()) + (
            (niveau_loi, {"shape": weib["shape"], "scale": weib["scale"],
                          "return_probability": ("Beta", {"alpha": prior["alpha"], "beta": prior["beta"]})}),):
        try:
            suivi = None if rappel is None else (lambda f, t, niv=niveau: rappel(f, t, niv))
            m = TEVModel(c.counts, c.n, c.hindsight).fit(priors=priors, draws=draws, tune=tune, chains=chains,
                                                         random_seed=seed, rappel=suivi)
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
    requires=("returns",), optional=("production", "sales"), category=CATEGORY,
    params={
        "exposure": {"type": "string", "enum": ["production", "sales"], "default": "production",
                     "description": "Volumes des cohortes : production (défaut, cohorte = mois de fabrication) ou "
                                    "ventes (cohorte = mois de vente, comme la TEV). Avec un filtre de pays ou "
                                    "de zone, seules les ventes sont filtrées : la production reste celle de "
                                    "toutes les zones et le ppM est alors sous-estimé."},
        "by": {"type": ["string", "array", "null"], "default": None,
               "description": "Groupe projeté (niveau le plus fin), ex. CAI. Défaut : tout le périmètre d'un bloc."},
        "target": {"type": ["string", "number", "array", "null"], "default": None,
                   "description": "Groupe(s) de by à projeter, ex. un CAI. Les autres groupes chargés ne sont pas "
                                  "projetés (calcul plus court) mais servent aux niveaux du dessus (sculpture, "
                                  "cluster) : charger le périmètre de la sculpture ou du cluster, pas seulement le "
                                  "CAI. Plusieurs colonnes dans by : « valeur1 / valeur2 »."},
        "interval": {"type": "string", "enum": ["prediction", "moyenne"], "default": "prediction",
                     "description": "Méthode rapide : « prediction » (défaut) = incertitude sur le taux de "
                                    "retours et la loi de délai, plus l'aléa des retours à venir (Poisson) — "
                                    "l'intervalle qui se compare à la réalité ; « moyenne » = ancien intervalle, "
                                    "sur la seule espérance (plus étroit, trop confiant face aux retours "
                                    "constatés)."},
        "rolling_windows": {"type": ["integer", "null"], "default": None,
                            "description": "Nombre d'années glissantes à résumer comme l'IQLE à maturité : pour "
                                           "chacune, les cohortes des 3 années qui finissent à la référence "
                                           "(moins k ans), leurs retours à l'horizon et leur ppM (meta "
                                           "rolling_summary). Sert à comparer l'IQLE projeté au bayésien."},
        "levels": {"type": ["array", "null"], "default": NIVEAUX_DEFAUT,
                   "description": "Niveaux supérieurs pour la loi de délai, du plus fin au plus large, après "
                                  "« by » et avant l'ensemble des données. Défaut : sculpture puis cluster "
                                  "(SCULPTURE_C, CLUSTER_RESULT) ; ex. [\"SCULPTURE_C\", \"PCP\"]. Un niveau "
                                  "absent des données est ignoré (avertissement). L'ordre compte (lu du "
                                  "plus fin au plus large) : un avertissement signale un ordre qui paraît inversé "
                                  "ou deux niveaux qui ne s'emboîtent pas. Ces niveaux ne "
                                  "contiennent que les données fournies : pour emprunter à toute la sculpture, la "
                                  "fournir (ex. webapp : « Données utilisées pour la loi de délai »)."},
        "law_level": {"type": ["string", "null"], "default": None,
                      "description": "Niveau de la loi de délai imposé (ex. SCULPTURE_C, un des levels, ou "
                                     "« ensemble ») : la forme des délais est apprise sur tous les retours de ce "
                                     "niveau (CAI compris) ; les niveaux plus fins (dont by, le CAI seul) ne sont "
                                     "pas testés. S'il ne remplit pas lui-même les conditions, la cascade remonte au "
                                     "niveau du dessus (avertissement). Seul le taux de retours p reste propre "
                                     "à chaque groupe. Défaut (vide) : automatique, le niveau le plus fin qui "
                                     "remplit les conditions."},
        "unit": {"type": "string", "enum": list(UNITES), "default": "Q",
                 "description": "Unité des cohortes et des âges : trimestre (Q), mois (M) ou année (A : toutes les "
                                "fabrications d'une année forment une cohorte ; année de référence entamée exclue)."},
        "horizon": {"type": ["integer", "string"], "default": 20,
                    "description": "Dernier âge compris dans la projection, dans l'unité choisie (comme la "
                                   "maturité de la TEV : 20 = retours des âges 0 à 20), ou \"auto\" : âge de "
                                   "maturité (T90, âge auquel 90 % des retours sont arrivés) de la loi de délai "
                                   "retenue."},
        "future_periods": {"type": ["integer", "null"], "default": None,
                           "description": "Nombre de périodes à venir (dans l'unité) : retours attendus par période "
                                          "calendaire et, si renseigné, cohortes à fabriquer. Défaut : deux ans "
                                          "(8 trimestres, 24 mois, 2 ans), étendu aux périodes saisies."},
        "future_production": {"type": ["object", "null"], "default": None,
                              "description": "Production à venir du périmètre : {période: quantité}, période = "
                                             "2027, 2027Q1 (ou 2027T1) ou 2027-03. Une année (ou un trimestre en "
                                             "mois) est répartie à parts égales sur ses sous-périodes non saisies ; "
                                             "période non saisie = production moyenne de la dernière année. Avec "
                                             "by, répartie entre les groupes au prorata de leur production de la "
                                             "dernière année. Renseigner cette saisie, improvement ou "
                                             "future_periods ajoute les cohortes à venir."},
        "improvement": {"type": ["object", "null"], "default": None,
                        "description": "Amélioration attendue des cohortes à venir, en % de baisse du nombre de "
                                       "retours par rapport au niveau habituel : {période: %}, ex. {\"2027\": 20} = "
                                       "-20 % pour chaque période de 2027 (non cumulatif). Le délai de retour ne "
                                       "change pas. Négatif = dégradation. Défaut : 0."},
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
def tev_bayes(returns, production=None, by=None, target=None, levels=None, law_level=None, unit="Q", horizon=20, future_periods=None,
              future_production=None, improvement=None, exposure="production", sales=None, interval="prediction", rolling_windows=None,
              method="rapide", confidence=0.95, min_returns=10, recul_min=0.5, precision_max=0.2, dispersion_min=0.3, band_min=0.1,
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
        ``law_level`` impose un niveau (ex. ``law_level="SCULPTURE_C"``) : les niveaux plus fins, ``by``
        compris, ne sont pas testés (« écarté (niveau imposé) » dans ``level_choice``) ; si le niveau imposé ne
        remplit pas les conditions, le premier niveau du dessus qui les remplit est pris, avec un avertissement.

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

    Unité
        ``unit`` = ``"Q"`` (trimestre), ``"M"`` (mois) ou ``"A"`` (année : toutes les fabrications d'une année
        forment une cohorte, âges en années). En année, l'année du trimestre de référence n'est prise que si ce
        trimestre est le 4e (sinon cohortes et retours jusqu'à la fin de l'année d'avant).

    Cohortes à venir (scénario de fabrication)
        Activées par ``future_production``, ``improvement`` ou ``future_periods``. Une cohorte par période à venir
        (``future_periods`` périodes, défaut deux ans, étendu aux périodes saisies) :

        - production : saisie du périmètre ``{période: quantité}`` (``2027``, ``2027Q1`` ou ``2027T1``,
          ``2027-03``). Une année (ou un trimestre en mois) est répartie à parts égales sur ses sous-périodes non
          saisies, après déduction des saisies plus fines (la période la plus fine l'emporte). Période non
          saisie : production moyenne de la dernière année complète. Avec ``by``, chaque période est répartie
          entre les groupes au prorata de leur production de la dernière année (``meta["future"]["shares"]``) ;
        - amélioration : ``{période: %}`` de baisse du nombre de retours par rapport au niveau habituel, même
          valeur pour chaque sous-période d'une année saisie (non cumulatif : 20 puis 30 = -20 % puis -30 % du
          niveau habituel). Seule la part de pneus qui reviendront baisse, pas le délai. Cohortes à venir
          seulement ;
        - projection : courbe des délais du niveau retenu, niveau de retours = niveau habituel du groupe, avec
          l'écart observé entre cohortes (au moins ``band_min``) × (1 − amélioration). Lignes ``status = "à
          venir"``, ``method = "fabrication à venir"``, colonnes ``production_source`` et ``improvement_pct``.

    Vues additionnées (tirages de la méthode rapide, intervalles par somme des simulations)
        - ``meta["year_summary"]`` : par année de fabrication (et groupe, + ``TOTAL`` avec ``by``) : production,
          retours observés, retours et ppM projetés à l'horizon (+ bornes) ;
        - ``meta["rolling_summary"]`` (avec ``rolling_windows``) : par année glissante ``window`` (0 = celle qui finit
          à la référence) et groupe (+ ``TOTAL``) : cohortes des 3 années de la fenêtre, production, retours
          observés, retours et ppM à l'horizon (+ bornes), ``share_projected`` — l'IQLE à maturité, en bayésien ;
        - ``meta["calendar"]`` : retours attendus par période calendaire à venir (``future_periods`` périodes),
          venant des cohortes existantes et des cohortes à venir ; ``meta["calendar_year"]`` : la même chose par
          année (colonne ``periods`` : périodes couvertes) ;
        - graphe ``res.plot(view="year")`` : une courbe par année de fabrication (TEV classique, cohortes de
          l'année additionnées). ``qualikpi.presentation.tev_bayes_tableaux(res)`` : ces tableaux en DataFrame.

    Cible et niveaux du dessus
        ``target`` limite la projection à un ou quelques groupes de ``by`` (ex. un CAI) : les autres groupes
        chargés ne sont pas projetés (calcul plus court) mais servent à la cascade. Pour qu'un CAI puisse prendre
        la loi de sa sculpture ou de son cluster, il faut donc charger le périmètre de la sculpture ou du cluster,
        pas seulement le CAI. Une colonne de ``by`` présente dans ``levels`` en est retirée (avertissement).

    Entrées
        - ``returns`` : ``return_date``, ``prod_date``, ``quantity`` (+ colonnes de ``by``).
        - ``production`` : ``prod_date``, ``quantity`` (+ colonnes de ``by``) ; ou, avec ``exposure="sales"``,
          ``sales`` : ``period`` (mois de vente), ``quantity`` (+ colonnes de ``by``). Les ventes sont un
          substitut de la production : la cohorte est le mois de vente, l'âge des retours reste compté depuis la
          fabrication (comme la TEV). La colonne ``production`` du résultat porte alors les ventes de la cohorte,
          et ``future_production`` les ventes à venir.
        - Colonnes des ``levels`` dans l'une des deux tables (correspondance groupe → niveau).

    Sortie (``table``, une ligne par groupe × cohorte)
        ``cohort``, ``production``, ``age_observed``, ``observed_returns``, ``observed_ppm``, ``horizon``,
        ``projected_ppm``, ``lower_ppm``, ``upper_ppm``, ``maturity_pct``, ``return_probability`` (+ bornes),
        ``rate_ppm`` (+ bornes), ``shape``, ``scale``, ``t90``, ``level``, ``level_value``, ``level_choice``,
        ``reference_ppm``, ``reference_upper_ppm``, ``method``, ``convergence``, ``status``, ``above_reference``,
        ``finished_above``, ``projected_returns`` (+ bornes, en nombre de retours), ``production_source``,
        ``improvement_pct``. ``value`` = nombre de cohortes nettement au-dessus. ``meta`` : ``reference_ppm``,
        ``curves`` (ppM cumulé par âge avec intervalle), ``weibull`` (loi retenue par groupe), ``prior``,
        ``methods``, ``levels_used``, ``headline``, ``future``, ``year_summary``, ``calendar``, ``calendar_year``,
        ``year_curves``.
    """
    # ------------------------------------------------------------------ contrôles
    if method not in METHODES:
        raise ValueError(f"tev_bayes : method doit valoir {' ou '.join(METHODES)}.")
    if unit not in UNITES:
        raise ValueError("tev_bayes : unit doit valoir 'Q' (trimestre), 'M' (mois) ou 'A' (année).")
    if future_periods is not None and (int(future_periods) != future_periods or future_periods < 1):
        raise ValueError("tev_bayes : future_periods doit être un entier ≥ 1.")
    if "prod_date" not in returns.columns:
        raise KeyError("tev_bayes : colonne 'prod_date' requise dans returns.")
    if not 0 < confidence < 1:
        raise ValueError("tev_bayes : confidence doit être entre 0 et 1.")
    if isinstance(horizon, str) and horizon.strip().isdigit():          # « 20 » saisi comme texte
        horizon = int(horizon)
    auto = isinstance(horizon, str)
    if auto and horizon.strip().lower() != "auto":
        raise ValueError("tev_bayes : horizon doit être un entier ou \"auto\".")
    if exposure not in ("production", "sales"):
        raise ValueError("tev_bayes : exposure doit valoir 'production' ou 'sales'.")
    volumes = production if exposure == "production" else sales
    if volumes is None:
        raise ValueError(f"tev_bayes : la table '{exposure}' est nécessaire avec exposure='{exposure}'.")
    by = as_list(by)
    for c in by:
        if c not in returns.columns or c not in volumes.columns:
            raise KeyError(f"tev_bayes : colonne '{c}' absente de returns ou de {exposure}.")
    levels = NIVEAUX_DEFAUT if levels is None else as_list(levels)
    ref = _resolve_ref(ref_quarter, returns["return_date"], as_of=as_of)
    ref_idx = indice_reference(ref, unit)
    nom_unite = NOMS_UNITE[unit]
    nom_fin = "+".join(by) if by else "périmètre"
    warnings: list[str] = []
    doublons = [niv for niv in levels if niv in by]
    if doublons:
        levels = [niv for niv in levels if niv not in by]
        warnings.append(f"{', '.join(doublons)} est déjà le groupe projeté (by) : retiré des niveaux du dessus "
                        f"(cascade {' → '.join([nom_fin] + levels + ['ensemble'])}).")
    if target is not None and not by:
        warnings.append(f"target = {target} ignoré : by est vide, tout le périmètre est projeté d'un bloc. Pour "
                        "projeter un CAI avec la cascade, renseigner by (ex. by=\"CAI\", target=\"753125\").")
        target = None
    if unit == "A" and ref.quarter != 4:
        warnings.append(f"Unité année : {ref.year} n'est pas complète au trimestre de référence {ref} ; cohortes et "
                        f"retours jusqu'à fin {ref.year - 1}.")

    # ------------------------------------------------------------------ triangle par groupe le plus fin
    exp, _ = _exposure_frame(exposure, sales, production, "tev_bayes")   # cohorte = mois de fabrication ou de vente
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

    cibles = None
    if target is not None:
        voulues = {str(v).strip() for v in as_list(target)}
        cibles = {g for g in groupes if " / ".join(str(x) for x in g) in voulues}
        if not cibles:
            raise ValueError(f"tev_bayes : target {sorted(voulues)} introuvable dans {nom_fin} (groupes avec de la "
                             f"production avant {_libelle(ref_idx, unit)}).")
        manquantes = voulues - {" / ".join(str(x) for x in g) for g in cibles}
        if manquantes:
            warnings.append(f"target : {', '.join(sorted(manquantes))} introuvable(s), ignoré(s).")
        if len(groupes) == len(cibles) and levels:
            warnings.append("target : seules les données de la cible sont chargées ; pour que la cascade puisse "
                            "monter (sculpture, cluster), charger aussi les autres CAI de la sculpture ou du cluster.")

    # ------------------------------------------------------------------ niveaux supérieurs
    niveaux_actifs, correspondances = [], {}
    if by:
        for niv in levels:
            m = _correspondance(by, niv, returns, volumes)
            if m:
                niveaux_actifs.append(niv)
                correspondances[niv] = m
            else:
                warnings.append(f"Niveau « {niv} » absent des données : ignoré pour la loi de délai.")
        niveaux_actifs = _ordonner_niveaux(niveaux_actifs, correspondances, warnings)
    if isinstance(law_level, str) and law_level.strip().lower() in ("", "auto", "automatique"):
        law_level = None
    if law_level is not None:
        if law_level in by or law_level == nom_fin:
            law_level = None                                 # le groupe projeté lui-même : cascade normale
        elif law_level != ENSEMBLE and law_level not in niveaux_actifs:
            if law_level in levels:
                raise ValueError(f"tev_bayes : law_level « {law_level} » absent des données.")
            raise ValueError(f"tev_bayes : law_level doit être un des niveaux du dessus "
                             f"({', '.join(niveaux_actifs + [ENSEMBLE]) or ENSEMBLE}) ; « {law_level} » n'en est pas un.")
        elif not by:
            warnings.append(f"law_level = {law_level} ignoré : by est vide, il n'y a pas de cascade.")
            law_level = None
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
        ecartes = []
        if law_level is not None:                            # niveau imposé : les plus fins ne sont pas testés
            i_impose = next((i for i, (n, _) in enumerate(chaine) if n == law_level), None)
            if i_impose is not None:
                ecartes, chaine = chaine[:i_impose], chaine[i_impose:]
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
        for niv, val in reversed(ecartes):
            nom = niv if niv in (ENSEMBLE, "périmètre") else \
                f"{niv} {' / '.join(map(str, val)) if isinstance(val, tuple) else val}"
            journal.append(f"{nom} : écarté (niveau imposé : {law_level})")
        return retenu, " ; ".join(journal)

    # ------------------------------------------------------------------ périodes à venir
    saisie_prod = _repartir(_paires(future_production), unit, True, "future_production", warnings)
    saisie_imp = _repartir(_paires(improvement), unit, False, "improvement", warnings)
    for nom_s, saisie in (("future_production", saisie_prod), ("improvement", saisie_imp)):
        passees = sorted(i for i in saisie if i <= ref_idx)
        if passees:
            warnings.append(f"{nom_s} : période(s) déjà passée(s) ignorée(s) ({', '.join(_libelle(i, unit) for i in passees[:4])}"
                            f"{'…' if len(passees) > 4 else ''}) ; référence {_libelle(ref_idx, unit)}.")
            for i in passees:
                saisie.pop(i)
    if any(v < 0 for v in saisie_prod.values()):
        raise ValueError("tev_bayes : future_production ne peut pas être négative.")
    if any(v > 100 for v in saisie_imp.values()):
        raise ValueError("tev_bayes : improvement est un % de baisse, au plus 100.")
    avec_futur = bool(saisie_prod or saisie_imp or future_periods)
    n_futur = int(future_periods or FUTUR_DEFAUT[unit])
    n_futur = max([n_futur] + [i - ref_idx for i in (*saisie_prod, *saisie_imp)])
    fenetre = PAR_AN[unit]                                   # dernière année complète
    recent = {g: sum(c.n for c in cs if c.extra["c"] > ref_idx - fenetre) for g, cs in groupes.items()
              if cibles is None or g in cibles}                # avec target : production à venir de la cible
    total_recent = sum(recent.values())
    parts = {g: (v / total_recent if total_recent > 0 else 0.0) for g, v in recent.items()}
    source_moy = f"moyenne de la dernière année ({fenetre} {nom_unite})" if fenetre > 1 else "production de la dernière année"
    futur = []                                               # (indice, production du périmètre, source, %)
    if avec_futur:
        for j in range(1, n_futur + 1):
            i = ref_idx + j
            futur.append((i, saisie_prod.get(i, total_recent / fenetre), "saisie" if i in saisie_prod else source_moy,
                          saisie_imp.get(i, 0.0)))
        if total_recent <= 0:
            warnings.append("Cohortes à venir : pas de production sur la dernière année, répartition entre groupes "
                            "impossible (production nulle).")

    # ------------------------------------------------------------------ projection
    lignes, courbes = [], []
    annees_g, calendrier_g, courbes_annee = {}, {}, []
    fins_g, sans_loi = {}, []                       # retours à l'horizon par cohorte (années glissantes)
    infos_weib, infos_prior, references, cv_groupes, niveaux_ref, fh_groupes, horizons = {}, {}, {}, {}, {}, {}, {}
    a_projeter = [g for g in groupes if cibles is None or g in cibles]
    if method == "mcmc":                                     # suivi : seules les cohortes échantillonnées comptent
        total_suivi = 0
        for g in a_projeter:
            ret = choisir(g)[0]
            if ret is not None:
                H_g = max(1, int(math.ceil(ret[2]["t90"]))) if auto else int(horizon) + 1
                total_suivi += sum(c.hindsight < H_g for c in groupes[g])
    else:
        total_suivi = sum(len(groupes[g]) for g in a_projeter)
    fait_suivi = 0
    signaler(0, total_suivi, f"{len(a_projeter)} groupe(s) à projeter ({method})")
    for i_g, (g, cohortes) in enumerate(groupes.items()):
        if cibles is not None and g not in cibles:
            continue                                         # sert seulement aux niveaux du dessus
        etiquette = " / ".join(str(x) for x in g) if g else "périmètre"
        retenu, journal = choisir(g)
        if law_level is not None and retenu is not None and retenu[0] != law_level:
            warnings.append(f"{etiquette} : niveau imposé {law_level} refusé (conditions non remplies), loi de "
                            f"délai prise au niveau du dessus ({retenu[0]}). Détail dans level_choice.")
        if retenu is None:
            sans_loi.append(g)
            warnings.append(f"{etiquette} : projection impossible (aucun niveau n'a assez de retours et de "
                            f"précision pour la loi de délai).")
            for c in cohortes:
                lignes.append({**dict(zip(by, g)), "cohort": c.nom, "production": c.n, "age_observed": c.hindsight,
                               "observed_returns": c.retours, "method": "aucune", "level": "—",
                               "level_choice": journal, "convergence": "données insuffisantes"})
            if method != "mcmc":
                fait_suivi += len(cohortes)
            signaler(fait_suivi, total_suivi, f"{etiquette} : projection impossible")
            continue
        niv, val, a = retenu
        weib = a["weib"]
        # H : durée de vie en périodes (âges 0 à H − 1) ; horizon saisi = dernier âge compris, comme la TEV
        H = max(1, int(math.ceil(a["t90"]))) if auto else int(horizon) + 1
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
        if interval not in ("prediction", "moyenne"):
            raise ValueError("tev_bayes : interval doit valoir 'prediction' ou 'moyenne'.")
        aleas = interval == "prediction"
        rapides, tir = projeter_rapide(cohortes, H, weib, prior, confidence, seed=seed + i_g, retour_tirages=True,
                                       aleas=aleas)
        rng_aleas = np.random.default_rng([int(seed), i_g, 11])
        for c, s in zip(cohortes, rapides):
            mure = c.hindsight >= H
            methode, conv = "bayes empirique", ("sans échantillonnage" if weib["cov"] is not None
                                                else weib["statut"])
            niveau_ligne = niv
            if mure:
                methode, conv = "observé", "—"
            elif method == "mcmc":
                signaler(fait_suivi, total_suivi, f"MCMC : cohorte {c.nom} de {etiquette}, préparation du modèle")

                def tirages(f, t, essai, nom=c.nom, base=fait_suivi):
                    signaler(base + f / t, total_suivi, f"MCMC : cohorte {c.nom} de {etiquette} ({essai}), "
                                                        f"tirage {f} / {t}")
                seule = float(weibull_cdf(float(c.hindsight), weib["scale"], weib["shape"])) >= mcmc_maturity_min
                res, m_mcmc, niv_mcmc, jr = _mcmc_cohorte(c, H, weib, prior, confidence, draws, tune, chains, seed,
                                                          seule=seule, niveau_loi=niv, rappel=tirages)
                fait_suivi += 1
                signaler(fait_suivi, total_suivi, f"MCMC : cohorte {c.nom} de {etiquette} terminée")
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
            courbes.append({**{str(k): str(v) for k, v in zip(by, g)}, "_groupe": " / ".join(str(v) for v in g), "cohort": c.nom, "horizon": H,
                            **s["courbe"]})
            if method != "mcmc":
                fait_suivi += 1
                signaler(fait_suivi, total_suivi, f"cohorte {c.nom} de {etiquette} : {methode}")

        # ---- tirages : cohortes à venir, somme par année de fabrication, retours par période calendaire
        shapes, scales = tir["shapes"], tir["scales"]
        nt = shapes.size
        a_max = max([H] + [c.hindsight for c in cohortes]) + n_futur + 1
        FF = np.vstack([weibull_cdf(float(a), scales, shapes) for a in range(a_max + 1)])   # âge × tirage
        q_a = (1 - confidence) / 2
        par_an: dict[int, dict] = {}
        cal_obs, cal_fut = np.zeros((nt, n_futur)), np.zeros((nt, n_futur))

        def annee_de(idx):
            acc = par_an.setdefault(int(idx) // PAR_AN[unit], {"cumul": np.zeros((nt, H + 1)), "n": 0.0, "obs": 0.0,
                                                              "h": [], "futures": 0})
            return acc

        for c, p_c, cum_c in zip(cohortes, tir["p"], tir["courbes"]):
            h = int(c.hindsight)
            r_c = np.asarray(c.counts, float)[:h]
            passe = np.concatenate([[0.0], np.cumsum(r_c)])
            cum = cum_c                                    # mêmes tirages que la cohorte (aléa compris)
            acc = annee_de(c.extra["c"])
            acc["cumul"] += cum
            acc["n"] += c.n
            acc["obs"] += float(passe[min(h, H)])
            acc["h"].append(h)
            fins_g.setdefault(g, {})[int(c.extra["c"])] = (cum[:, -1], float(c.n), float(passe[min(h, H)]))
            for k in range(1, n_futur + 1):
                attendu = c.n * p_c * (FF[h + k] - FF[h + k - 1])
                cal_obs[:, k - 1] += rng_aleas.poisson(np.clip(attendu, 0, None)) if aleas else attendu
        if futur:
            # cohorte à venir = cohorte typique du groupe : niveau habituel, écart entre cohortes observé (au moins
            # band_min ; dispersion_min si trop peu de cohortes avancées pour le mesurer)
            m_f = prior["mean"]
            cv_f = cv_groupes[g] if prior["cv_entre_cohortes"] is not None else max(dispersion_min, band_min)
            kap = max((1 - m_f) / (m_f * cv_f ** 2) - 1, 1.0)
            a_f, b_f = m_f * kap, (1 - m_f) * kap
            rng_f = np.random.default_rng([int(seed), i_g, 7])
            for j, (i_c, n_tot, source, imp) in enumerate(futur, start=1):
                n_c = float(n_tot) * parts.get(g, 0.0)
                p_f = rng_f.beta(a_f, b_f, nt) * (1 - imp / 100)
                cum = n_c * p_f[:, None] * FF[: H + 1].T
                if aleas:
                    cum = avec_aleas(cum, 0, rng_f)
                acc = annee_de(i_c)
                acc["cumul"] += cum
                acc["n"] += n_c
                acc["h"].append(0)
                acc["futures"] += 1
                for k in range(j, n_futur + 1):
                    attendu = n_c * p_f * (FF[k - j + 1] - FF[k - j])
                    cal_fut[:, k - 1] += rng_f.poisson(np.clip(attendu, 0, None)) if aleas else attendu
                ppm = cum[:, -1] / n_c * 1e6 if n_c > 0 else p_f * FF[H] * 1e6
                lo_f, med_f, hi_f = np.quantile(ppm, [q_a, 0.5, 1 - q_a])
                lignes.append({
                    **dict(zip(by, g)), "cohort": _libelle(i_c, unit), "production": n_c, "age_observed": 0,
                    "observed_returns": 0.0, "observed_ppm": 0.0, "horizon": H,
                    "projected_ppm": float(med_f), "lower_ppm": float(lo_f), "upper_ppm": float(hi_f),
                    "return_probability": float(np.median(p_f)),
                    "return_probability_lower": float(np.quantile(p_f, q_a)),
                    "return_probability_upper": float(np.quantile(p_f, 1 - q_a)),
                    "shape": float(np.median(shapes)), "scale": float(np.median(scales)), "t90": a["t90"],
                    "level": niv, "level_value": valeur_txt, "level_choice": journal,
                    "method": "fabrication à venir", "convergence": "—", "status": "à venir",
                    "production_source": source, "improvement_pct": imp,
                })
                qc = np.quantile(cum / n_c * 1e6, [q_a, 0.5, 1 - q_a], axis=0) if n_c > 0 \
                    else np.zeros((3, H + 1))
                courbes.append({**{str(k): str(v) for k, v in zip(by, g)}, "_groupe": " / ".join(str(v) for v in g), "cohort": _libelle(i_c, unit),
                                "horizon": H, "median": qc[1].round(3).tolist(), "lower": qc[0].round(3).tolist(),
                                "upper": qc[2].round(3).tolist()})
        annees_g[g] = par_an
        calendrier_g[g] = (cal_obs, cal_fut)
        for y, acc in sorted(par_an.items()):
            if acc["n"] <= 0:
                continue
            qc = np.quantile(acc["cumul"] / acc["n"] * 1e6, [q_a, 0.5, 1 - q_a], axis=0)
            h_min = min(acc["h"])
            statut = ("à venir" if acc["futures"] == len(acc["h"]) else "mûre" if h_min >= H else "projetée")
            courbes_annee.append({**{str(k): str(v) for k, v in zip(by, g)}, "_groupe": " / ".join(str(v) for v in g), "cohort": str(y), "horizon": H,
                                  "age_observed": h_min, "status": statut, "production": acc["n"],
                                  "level": niv, "level_value": valeur_txt, "t90": a["t90"],
                                  "median": qc[1].round(3).tolist(), "lower": qc[0].round(3).tolist(),
                                  "upper": qc[2].round(3).tolist()})

    # ------------------------------------------------------------------ vues par année et calendrier
    q_a = (1 - confidence) / 2

    def quantiles(x):
        lo, med, hi = np.quantile(x, [q_a, 0.5, 1 - q_a])
        return float(med), float(lo), float(hi)

    def cle_groupe(g):
        return dict(zip(by, g))

    lignes_an, tot_an = [], {}
    for g, par_an in annees_g.items():
        for y, acc in sorted(par_an.items()):
            ret = acc["cumul"][:, -1]
            med, lo, hi = quantiles(ret)
            lignes_an.append({**cle_groupe(g), "year": y, "cohorts": len(acc["h"]), "future_cohorts": acc["futures"],
                              "production": acc["n"], "observed_returns": acc["obs"], "horizon": acc["cumul"].shape[1] - 1,
                              "projected_returns": med, "projected_returns_lower": lo, "projected_returns_upper": hi})
            t_acc = tot_an.setdefault(y, {"ret": 0.0, "n": 0.0, "obs": 0.0, "nb": 0, "fut": 0, "H": set()})
            t_acc["ret"] = t_acc["ret"] + ret
            t_acc["n"] += acc["n"]
            t_acc["obs"] += acc["obs"]
            t_acc["nb"] += len(acc["h"])
            t_acc["fut"] += acc["futures"]
            t_acc["H"].add(acc["cumul"].shape[1] - 1)
    if by and len(annees_g) > 1:
        for y, t_acc in sorted(tot_an.items()):
            med, lo, hi = quantiles(t_acc["ret"])
            lignes_an.append({**{b: TOTAL for b in by}, "year": y, "cohorts": t_acc["nb"], "future_cohorts": t_acc["fut"],
                              "production": t_acc["n"], "observed_returns": t_acc["obs"],
                              "horizon": next(iter(t_acc["H"])) if len(t_acc["H"]) == 1 else np.nan,
                              "projected_returns": med, "projected_returns_lower": lo, "projected_returns_upper": hi})
    annuel = pd.DataFrame(lignes_an)
    glissant = _annees_glissantes(fins_g, rolling_windows, ref_idx, unit, by, quantiles,
                                  total=bool(by) and len(fins_g) > 1 and cibles is None and not sans_loi)
    if len(annuel):
        for suf in ("", "_lower", "_upper"):
            annuel[f"projected_ppm{suf}"] = np.where(annuel["production"] > 0, annuel[f"projected_returns{suf}"]
                                                     / annuel["production"] * 1e6, np.nan)

    # ---- convention d'âge de la TEV en sortie : le point à l'âge a compte les retours des âges 0 à a inclus,
    #      l'horizon est le dernier âge compris (durée H ↔ horizon H − 1)
    for d in lignes:
        if d.get("horizon") is not None:
            d["horizon"] = d["horizon"] - 1
    for d in courbes + courbes_annee:
        d["horizon"] = d["horizon"] - 1
        for k in ("median", "lower", "upper"):
            d[k] = d[k][1:]
    horizons = {g: h - 1 for g, h in horizons.items()}
    if len(annuel):
        annuel["horizon"] = annuel["horizon"] - 1

    periodes = [ref_idx + k for k in range(1, n_futur + 1)]
    lignes_cal = []
    cles_cal = list(calendrier_g.items())
    if by and len(calendrier_g) > 1:
        cles_cal.append(((TOTAL,) * len(by), (sum(v[0] for v in calendrier_g.values()),
                                               sum(v[1] for v in calendrier_g.values()))))
    lignes_cal_an = []
    for g, (c_obs, c_fut) in cles_cal:
        tot = c_obs + c_fut
        for k, i in enumerate(periodes):
            med, lo, hi = quantiles(tot[:, k])
            lignes_cal.append({**cle_groupe(g), "period": _libelle(i, unit), "returns_existing": float(np.median(c_obs[:, k])),
                               "returns_future_cohorts": float(np.median(c_fut[:, k])), "returns": med,
                               "returns_lower": lo, "returns_upper": hi})
        ans = sorted({i // PAR_AN[unit] for i in periodes})
        for y in ans:
            ks = [k for k, i in enumerate(periodes) if i // PAR_AN[unit] == y]
            med, lo, hi = quantiles(tot[:, ks].sum(axis=1))
            lignes_cal_an.append({**cle_groupe(g), "year": y, "periods": f"{len(ks)} / {PAR_AN[unit]}",
                                  "returns_existing": float(np.median(c_obs[:, ks].sum(axis=1))),
                                  "returns_future_cohorts": float(np.median(c_fut[:, ks].sum(axis=1))),
                                  "returns": med, "returns_lower": lo, "returns_upper": hi})
    calendrier = pd.DataFrame(lignes_cal)
    calendrier_an = pd.DataFrame(lignes_cal_an)

    # ------------------------------------------------------------------ niveau habituel et alerte
    t = pd.DataFrame(lignes)
    for col in ("observed_ppm", "horizon", "projected_ppm", "lower_ppm", "upper_ppm", "return_probability",
                "return_probability_lower", "return_probability_upper", "shape", "scale", "t90"):
        if col not in t.columns:
            t[col] = np.nan
        t[col] = pd.to_numeric(t[col], errors="coerce")
    for col in ("level", "level_value", "level_choice", "method", "convergence", "production_source"):
        if col not in t.columns:
            t[col] = ""
    t["production_source"] = t["production_source"].fillna("")
    t["improvement_pct"] = pd.to_numeric(t["improvement_pct"], errors="coerce") if "improvement_pct" in t.columns \
        else np.nan
    for suf in ("", "_lower", "_upper"):
        col = "projected_ppm" if not suf else f"{'lower' if suf == '_lower' else 'upper'}_ppm"
        t[f"projected_returns{suf}"] = t[col] * pd.to_numeric(t["production"], errors="coerce") / 1e6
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
                 "projected_ppm", "lower_ppm", "upper_ppm", "projected_returns", "projected_returns_lower",
                 "projected_returns_upper", "maturity_pct", "return_probability",
                 "return_probability_lower", "return_probability_upper", "rate_ppm", "rate_lower_ppm",
                 "rate_upper_ppm", "shape", "scale", "t90", "level", "level_value", "level_choice", "reference_ppm",
                 "reference_upper_ppm", "method", "convergence", "status", "above_reference", "finished_above",
                 "production_source", "improvement_pct"]
    t = t[cols]

    # ------------------------------------------------------------------ synthèse
    above = t[t["above_reference"]]
    methodes = t["method"].value_counts().to_dict()
    projetes = t[t["method"] != "aucune"]
    niveaux_utilises = (projetes.drop_duplicates(by)["level"].value_counts().to_dict()
                        if by and len(projetes) else {})
    pct = int(round(confidence * 100))
    h_txt = "à maturité (T90)" if auto else f"à l'âge {horizon} ({nom_unite})"
    if len(above):
        lst = ", ".join(f"{' / '.join(str(x) for x in row[:-2])} {row[-2]} ({fr(row[-1], 0)} ppM)".strip()
                        for row in above[by + ["cohort", "projected_ppm"]].head(4).itertuples(index=False))
        head = (f"{len(above)} cohorte(s) en cours ont un taux de retour nettement au-dessus du niveau habituel "
                f"(au-delà de la variabilité habituelle entre cohortes, intervalle {pct} %) ; ppM projeté {h_txt} : "
                f"{lst}{'…' if len(above) > 4 else ''}.")
    elif projetes.empty:
        head = ("Aucune projection : aucun niveau n'a assez de retours, de recul et de précision pour la loi de "
                "délai (détail par niveau dans level_choice). Charger un niveau plus large (sculpture, cluster) ou "
                "assouplir min_returns / precision_max.")
    else:
        refs = [v for v in references.values() if np.isfinite(v)]
        ref_txt = (f" ({fr(refs[0], 0)} ppM {h_txt})" if len(refs) == 1 else
                   f" (propre à chaque groupe, {h_txt})" if refs else f" ({h_txt})")
        head = f"Aucune cohorte en cours ne se projette nettement au-dessus du niveau habituel{ref_txt}."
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
    if calendrier_g:
        tot = sum(o + f for o, f in calendrier_g.values())
        med, lo, hi = quantiles(tot.sum(axis=1))
        fut_txt = ""
        if futur:
            m_f = float(np.median(sum(f for _, f in calendrier_g.values()).sum(axis=1)))
            fut_txt = f", dont {fr(m_f, 0)} des {len(futur)} cohortes à venir"
        head += (f" Retours attendus sur les {n_futur} prochains {nom_unite} ({_libelle(periodes[0], unit)} → "
                 f"{_libelle(periodes[-1], unit)}) : {fr(med, 0)} [{fr(lo, 0)} – {fr(hi, 0)}]{fut_txt}.")
    reference = next(iter(references.values())) if len(references) == 1 else None
    h_unique = next(iter(horizons.values())) if len(set(horizons.values())) == 1 else None

    def enregistrements(df):
        if df is None or df.empty:
            return []
        num = df.select_dtypes("float").columns
        return df.assign(**{c: df[c].round(3) for c in num}).to_dict("records")

    infos_futur = {
        "active": avec_futur, "periods": [_libelle(i, unit) for i in periodes],
        "production": [{"period": _libelle(i, unit), "production": n, "source": src, "improvement_pct": imp}
                       for i, n, src, imp in futur],
        "shares": {(" / ".join(str(x) for x in g) if by else "périmètre"): v for g, v in parts.items()},
        "share_window": f"{_libelle(ref_idx - fenetre + 1, unit)} → {_libelle(ref_idx, unit)}",
    }
    return KPIResult(
        "tev_bayes", t, float(len(above)), "cohorte(s) au-dessus du niveau habituel",
        f"Cohortes en dérive — TEV bayésienne {h_txt}", "",
        dict(by=by or None, target=target, levels=niveaux_actifs or None, law_level=law_level, exposure=exposure, interval=interval, rolling_windows=rolling_windows, unit=unit, horizon=horizon, method=method,
             confidence=confidence, min_returns=min_returns, recul_min=recul_min, precision_max=precision_max,
             dispersion_min=dispersion_min, band_min=band_min, mcmc_maturity_min=mcmc_maturity_min,
             future_periods=future_periods, future_production=future_production, improvement=improvement,
             ref_quarter=str(ref)),
        meta={"reference_ppm": reference if reference is not None else references, "curves": courbes,
              "weibull": infos_weib, "prior": infos_prior, "methods": methodes, "levels_used": niveaux_utilises,
              "unit": unit, "confidence": confidence, "above": above["cohort"].tolist(), "headline": head,
              "future": infos_futur, "year_summary": enregistrements(annuel), "calendar": enregistrements(calendrier),
              "calendar_year": enregistrements(calendrier_an), "year_curves": courbes_annee,
              "rolling_summary": enregistrements(glissant)},
        plot_defaults={"kind": "tev_bayes", "reference_ppm": reference, "horizon": h_unique or "auto",
                       "unit": unit, "confidence": confidence, "by": by, "curves": courbes,
                       "year_curves": courbes_annee},
        warnings=warnings)
