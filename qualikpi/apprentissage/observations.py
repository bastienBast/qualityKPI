"""Jeu d'observations pour l'algorithme d'alerte appris sur les actions (P0, étape 2 : variables).

Une **observation** = un périmètre (par défaut CAI × zone géographique × RD) à une **date d'observation** (une fin
de mois). Chaque variable est calculée **avec ce qui était connu à cette date**, rien de plus :

- un retour n'est connu qu'une fois saisi (``CREATION_DT`` ≤ fin du mois d'observation), pas dès sa date de retour ;
- les ventes (et la production) d'un mois ne sont connues qu'un mois plus tard (``delai_ventes=1``) ;
- les indicateurs sont recalculés à chaque date, comme le ferait l'alerting ce mois-là.

Les tables gardent leurs noms Oracle (``Colonnes`` les déclare une fois). Les calculs sont vectorisés : toutes les
observations d'une date en une passe, pas un appel de KPI par observation. Les définitions suivent celles de
qualikpi (IQLE : retours des 12 mois ÷ moyenne des ventes des 3 années glissantes) ; les drapeaux exacts des
algorithmes d'alerte (Delta N, CUSUM) viendront du rejeu des algorithmes (étape 3) et se joindront aux mêmes clés.

Familles de variables (préfixes des colonnes) :

- ``ret_*`` retours bruts : sur 1, 3, 6, 12 mois et les 12 mois d'avant, évolution ;
- ``vol_*`` volumes et parc : ventes sur 12 et 36 mois, évolution, âge moyen du parc vendu ;
- ``iqle*`` taux : IQLE à la date et un an avant, écart ;
- ``z_*`` / ``jeune_*`` dynamique : retours des 3 derniers mois face au rythme des 12 d'avant (z de Poisson) ;
  ppM des pneus fabriqués dans les 12 derniers mois, face aux pneus fabriqués un an plus tôt au même âge (l'idée de
  la TEV comparée à la référence) ;
- ``rel_*`` position relative : IQLE du périmètre ÷ IQLE du même périmètre au niveau du dessus (sculpture…) ;
- ``part_*`` / ``evol_*`` mix des attributs (toutes les colonnes de ``attributs`` qui varient dans un périmètre) :
  part des retours des 12 derniers mois pour leurs modalités les plus fréquentes, et évolution sur un an ;
- ``fix_*`` attributs fixes du périmètre (sculpture, catégorie… : une seule valeur par périmètre), en catégories.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

#: Périmètre par défaut d'une observation
MAILLE_DEFAUT = ("CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C")
FENETRES = (1, 3, 6, 12)


@dataclass
class Colonnes:
    """Noms des colonnes des tables (noms Oracle des requêtes de ``sandbox/sql``)."""

    date_retour: str = "RETURN_DT"
    date_saisie: str | None = "CREATION_DT"          # None : un retour est connu dès sa date de retour
    date_fabrication: str = "MANUFACT_YEAR_MONTH"     # AAAAMM (999912 = inconnue) ou date
    quantite: str = "ITEM_NB"
    cai: str = "CAI"
    periode_ventes: str = "YEAR_MONTH"
    quantite_ventes: tuple = ("SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT")
    periode_production: str = "YEAR_MONTH"
    quantite_production: tuple = ("RUNNING_PROD_QT", "INDUS_TESTING_PROD_QT")
    #: colonnes jamais prises comme attributs (dates, quantités, identifiants techniques)
    exclues: tuple = field(default=("RETURN_DT", "CREATION_DT", "UPDATE_DT", "VERIFICATION_DT",
                                    "MANUFACT_YEAR_MONTH", "ITEM_NB", "MANUFACT_AGE_MONTH",
                                    "MANUFACT_AGE_QUARTER", "MANUFACT_AGE_YEAR", "RETURN_ID", "ROWID"))


# --------------------------------------------------------------------------- mois
def indice_mois(valeurs: pd.Series) -> pd.Series:
    """Indice de mois (année × 12 + mois − 1) d'une date ou d'un AAAAMM ; NaN si inconnu (999912…)."""
    if pd.api.types.is_datetime64_any_dtype(valeurs):
        return (valeurs.dt.year * 12 + valeurs.dt.month - 1).astype("float")
    v = pd.to_numeric(valeurs, errors="coerce")
    if v.notna().any() and v.dropna().between(190001, 999912).all():
        an, mois = v // 100, v % 100
        ok = (mois >= 1) & (mois <= 12) & (an < 9000)
        return (an * 12 + mois - 1).where(ok)
    d = pd.to_datetime(valeurs, errors="coerce")
    return (d.dt.year * 12 + d.dt.month - 1).astype("float")


def libelle_mois(i: int) -> str:
    return f"{int(i) // 12}-{int(i) % 12 + 1:02d}"


def mois_de(texte) -> int:
    """'2024-06', '202406', date ou Timestamp → indice de mois."""
    if isinstance(texte, (int, np.integer)) and texte > 190000:
        return int(texte // 100 * 12 + texte % 100 - 1)
    d = pd.Timestamp(str(texte) + ("-01" if len(str(texte)) == 7 else ""))
    return d.year * 12 + d.month - 1


def _n(x) -> str:
    return f"{int(x):,}".replace(",", " ")


def _quantite(df: pd.DataFrame, cols) -> pd.Series:
    cols = [cols] if isinstance(cols, str) else [c for c in cols if c in df.columns]
    if not cols:
        return pd.Series(1.0, index=df.index)
    return df[cols].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1).astype(float)


# --------------------------------------------------------------------------- préparation
@dataclass
class Donnees:
    """Tables préparées une fois (indices de mois, quantités), pour toutes les dates d'observation."""

    retours: pd.DataFrame         # agrégés : périmètre × mois de retour × mois de saisie (quantité, modalités)
    retours_fab: pd.DataFrame     # agrégés : périmètre × mois de retour × mois de saisie × mois de fabrication
    ventes: pd.DataFrame | None
    production: pd.DataFrame | None
    maille: list
    cles_ventes: list
    cles_production: list
    attributs_mix: dict           # attribut -> modalités suivies
    attributs_fixes: list
    niveaux: dict                 # niveau -> clés du niveau (le CAI remplacé)
    fixes: pd.DataFrame | None    # attributs fixes, une ligne par périmètre
    notes: list


def _texte(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().fillna("(vide)").replace({"": "(vide)", "#": "(vide)", "*": "(vide)",
                                                                     "?": "(vide)"})


def preparer(retours: pd.DataFrame, ventes: pd.DataFrame | None = None, production: pd.DataFrame | None = None,
             maille=MAILLE_DEFAUT, attributs=None, top_modalites: int = 5, niveaux_relatifs=("SCULPTURE_C",),
             cols: Colonnes | None = None) -> Donnees:
    """Indices de mois, quantités, choix des attributs (mix ou fixes), puis agrégation des retours par périmètre,
    mois de retour et mois de saisie (beaucoup moins de lignes que de retours : chaque date d'observation se
    calcule vite, même sur des millions de retours). ``attributs=None`` : toutes les colonnes de texte des
    retours sauf la maille, les dates et les quantités (« presque tous »)."""
    cols = cols or Colonnes()
    maille = list(maille)
    notes: list[str] = []
    manquantes = [c for c in maille if c not in retours.columns]
    if manquantes:
        raise ValueError(f"Colonnes de la maille absentes des retours : {manquantes}")
    r = pd.DataFrame(index=retours.index)
    for c in maille:
        r[c] = _texte(retours[c])
    r["_q"] = _quantite(retours, cols.quantite)
    r["_m_ret"] = indice_mois(pd.to_datetime(retours[cols.date_retour], errors="coerce"))
    if cols.date_saisie and cols.date_saisie in retours.columns:
        saisie = indice_mois(pd.to_datetime(retours[cols.date_saisie], errors="coerce"))
        r["_m_conn"] = np.fmax(saisie, r["_m_ret"])        # saisi avant la date de retour : connu au retour
        notes.append(f"Un retour est connu à partir de sa saisie ({cols.date_saisie}).")
    else:
        r["_m_conn"] = r["_m_ret"]
        notes.append("Pas de date de saisie : un retour est supposé connu dès sa date de retour (fuite possible si "
                     "la saisie est tardive).")
    r["_m_fab"] = indice_mois(retours[cols.date_fabrication]) if cols.date_fabrication in retours.columns else np.nan
    r = r[r["_m_ret"].notna()]

    if attributs is None:
        attributs = [c for c in retours.columns if c not in maille and c not in cols.exclues
                     and (retours[c].dtype == object or pd.api.types.is_string_dtype(retours[c])
                          or isinstance(retours[c].dtype, pd.CategoricalDtype))]
    attributs = [a for a in attributs if a in retours.columns and a not in maille]
    absents = sorted(set(attributs) - set(retours.columns))
    if absents:
        notes.append(f"Attributs absents des retours, ignorés : {', '.join(absents)}.")
    niveaux = {}
    for n in niveaux_relatifs or ():
        if n in retours.columns and cols.cai in maille:
            r[n] = _texte(retours.loc[r.index, n])
            niveaux[n] = [n if c == cols.cai else c for c in maille]
        elif n:
            notes.append(f"Niveau relatif {n} absent des retours : ignoré.")

    # ---- agrégation : périmètre (+ niveaux) × mois de retour × mois de saisie
    cles_agr = maille + list(niveaux) + ["_m_ret", "_m_conn"]
    agr = r.groupby(cles_agr, observed=True, sort=False)["_q"].sum().reset_index()
    rf = r.assign(_m_fab=r["_m_fab"].fillna(-1)).groupby(maille + ["_m_ret", "_m_conn", "_m_fab"], observed=True,
                                                         sort=False)["_q"].sum().reset_index()
    rf = rf[rf["_m_fab"] >= 0]

    mix, fixes, tables_fixes = {}, [], []
    for a in attributs:
        v = _texte(retours.loc[r.index, a])
        par = pd.DataFrame({**{c: r[c] for c in maille}, "_v": v}).groupby(maille, observed=True)["_v"].nunique()
        if (par <= 1).mean() >= 0.98:                       # une seule valeur par périmètre : attribut fixe
            fixes.append(a)
            tables_fixes.append(pd.DataFrame({**{c: r[c] for c in maille}, f"fix_{a}": v})
                                .groupby(maille, observed=True)[f"fix_{a}"]
                                .agg(lambda x: x.mode().iloc[0] if len(x) else None))
            continue
        top = v.groupby(v).size().sort_values(ascending=False).index[:top_modalites].tolist()
        mix[a] = top
        suivi = v.where(v.isin(top))
        cnt = (r.assign(_v=suivi.to_numpy()).dropna(subset=["_v"])
               .groupby(cles_agr + ["_v"], observed=True, sort=False)["_q"].sum()
               .unstack("_v", fill_value=0.0).reindex(columns=top, fill_value=0.0))
        cnt.columns = [f"_o_{a}={m}" for m in top]
        agr = agr.join(cnt.astype("float32"), on=cles_agr)
    o_cols = [c for c in agr.columns if c.startswith("_o_")]
    agr[o_cols] = agr[o_cols].fillna(0.0)
    notes.append(f"{_n(len(r))} retours agrégés en {_n(len(agr))} lignes.")

    def vol(df, periode, quant, nom):
        if df is None or df.empty:
            return None, []
        cles = [c for c in maille if c in df.columns]
        v = pd.DataFrame({c: _texte(df[c]) for c in cles})
        for n, cl in niveaux.items():
            if n in df.columns and n not in cles:
                v[n] = _texte(df[n])
        v["_q"] = _quantite(df, quant)
        v["_m"] = indice_mois(df[periode])
        v = v[v["_m"].notna()]
        hors = [c for c in maille if c not in cles]
        if hors:
            notes.append(f"{nom} : pas de colonne {', '.join(hors)} ; volume du périmètre pris au niveau "
                         f"{' × '.join(cles) or 'total'}.")
        return v, cles

    v, cles_v = vol(ventes, cols.periode_ventes, cols.quantite_ventes, "Ventes")
    p, cles_p = vol(production, cols.periode_production, cols.quantite_production, "Production")
    fx = pd.concat(tables_fixes, axis=1) if tables_fixes else None
    return Donnees(agr, rf, v, p, maille, cles_v, cles_p, mix, fixes, niveaux, fx, notes)


# --------------------------------------------------------------------------- une date
def _somme(df: pd.DataFrame, cles: list, masque, valeurs="_q") -> pd.Series | pd.DataFrame:
    sous = df.loc[masque]
    if not cles:
        return sous[valeurs].sum() if isinstance(valeurs, str) else sous[valeurs].sum()
    return sous.groupby(cles, observed=True)[valeurs].sum()


def _sur(obs: pd.DataFrame, serie, cles: list) -> np.ndarray:
    """Valeurs d'une série (indexée par ``cles``) pour chaque observation ; 0 si absente."""
    if not cles:
        return np.full(len(obs), float(serie) if np.isscalar(serie) else 0.0)
    if serie is None or len(serie) == 0:
        return np.zeros(len(obs))
    idx = pd.MultiIndex.from_frame(obs[cles]) if len(cles) > 1 else pd.Index(obs[cles[0]])
    return serie.reindex(idx).fillna(0.0).to_numpy(dtype=float)


def observations_du_mois(d: Donnees, D: int, fenetres=FENETRES, min_retours: int = 3, delai_ventes: int = 1,
                         delai_production: int = 1) -> pd.DataFrame:
    """Toutes les observations à la fin du mois ``D`` (indice de mois), avec ce qui était connu à cette date."""
    r, m = d.retours, d.maille
    connus = r["_m_conn"] <= D

    def fen(debut, fin, base=connus):                    # retours de mois de retour dans ]debut, fin]
        return base & (r["_m_ret"] > debut) & (r["_m_ret"] <= fin)

    n12 = _somme(r, m, fen(D - 12, D))
    obs = n12[n12 >= min_retours].rename("ret_12m").reset_index()
    if obs.empty:
        return obs
    obs.insert(len(m), "date_observation", libelle_mois(D))
    obs.insert(len(m) + 1, "mois", D)
    for w in fenetres:
        if w != 12:
            obs[f"ret_{w}m"] = _sur(obs, _somme(r, m, fen(D - w, D)), m)
    obs["ret_12m_avant"] = _sur(obs, _somme(r, m, fen(D - 24, D - 12)), m)
    with np.errstate(divide="ignore", invalid="ignore"):
        obs["ret_evol_12m"] = obs["ret_12m"] / obs["ret_12m_avant"].where(obs["ret_12m_avant"] > 0) - 1
        # 3 derniers mois face au rythme des 12 mois d'avant (z de Poisson)
        lam = _sur(obs, _somme(r, m, fen(D - 15, D - 3)), m) * 3 / 12
        n3 = obs["ret_3m"] if "ret_3m" in obs else _sur(obs, _somme(r, m, fen(D - 3, D)), m)
        obs["z_3m_vs_12m"] = (n3 - lam) / np.sqrt(np.maximum(lam, 1.0))

    # ---- volumes connus à D : jusqu'au mois L = D − délai
    if d.ventes is not None:
        v, cv = d.ventes, d.cles_ventes
        L = D - delai_ventes

        def vfen(debut, fin):
            return (v["_m"] > debut) & (v["_m"] <= fin)
        v12 = _sur(obs, _somme(v, cv, vfen(L - 12, L)), cv)
        v12a = _sur(obs, _somme(v, cv, vfen(L - 24, L - 12)), cv)
        v36 = _sur(obs, _somme(v, cv, vfen(L - 36, L)), cv)
        v36a = _sur(obs, _somme(v, cv, vfen(L - 48, L - 12)), cv)
        sous = v[vfen(L - 36, L)]
        age = (sous.assign(_a=(L - sous["_m"]) * sous["_q"]).groupby(cv, observed=True)[["_a", "_q"]].sum()
               if cv else None)
        with np.errstate(divide="ignore", invalid="ignore"):
            obs["vol_12m"], obs["vol_36m"] = v12, v36
            obs["vol_evol_12m"] = v12 / np.where(v12a > 0, v12a, np.nan) - 1
            if age is not None:
                obs["vol_age_parc_mois"] = _sur(obs, age["_a"], cv) / np.where(_sur(obs, age["_q"], cv) > 0,
                                                                                _sur(obs, age["_q"], cv), np.nan)
            obs["iqle"] = obs["ret_12m"] / np.where(v36 > 0, v36 / 3, np.nan) * 1e6
            obs["iqle_avant"] = obs["ret_12m_avant"] / np.where(v36a > 0, v36a / 3, np.nan) * 1e6
            obs["iqle_ecart"] = obs["iqle"] - obs["iqle_avant"]
        # ---- position relative : même périmètre au niveau du dessus (sculpture à la place du CAI)
        for niv, cles_n in d.niveaux.items():
            cles_nv = [c for c in cles_n if c in v.columns]
            if niv not in v.columns:
                continue
            n_niv = _somme(r, cles_n, fen(D - 12, D))
            v_niv = _somme(v, cles_nv, vfen(L - 36, L))
            # niveau de chaque observation : sa valeur (sculpture) prise dans ses retours
            ref = r.loc[fen(D - 12, D), m + [niv]].drop_duplicates(m).set_index(m)[niv]
            o = obs.join(ref, on=m)
            with np.errstate(divide="ignore", invalid="ignore"):
                iq_niv = _sur(o, n_niv, cles_n) / np.where(_sur(o, v_niv, cles_nv) > 0,
                                                           _sur(o, v_niv, cles_nv) / 3, np.nan) * 1e6
                obs[f"rel_iqle_{niv}"] = obs["iqle"] / np.where(iq_niv > 0, iq_niv, np.nan)

    # ---- pneus jeunes : fabriqués dans les 12 derniers mois connus, face à ceux d'un an avant, au même âge
    rf = d.retours_fab
    if d.production is not None and len(rf):
        p, cp = d.production, d.cles_production
        L = D - delai_production
        jeunes = (rf["_m_conn"] <= D) & (rf["_m_ret"] <= D) & (rf["_m_fab"] > L - 12) & (rf["_m_fab"] <= L)
        connus_avant = (rf["_m_conn"] <= D - 12) & (rf["_m_ret"] <= D - 12)
        anciens = connus_avant & (rf["_m_fab"] > L - 24) & (rf["_m_fab"] <= L - 12)
        p12 = _sur(obs, _somme(p, cp, (p["_m"] > L - 12) & (p["_m"] <= L)), cp)
        p12a = _sur(obs, _somme(p, cp, (p["_m"] > L - 24) & (p["_m"] <= L - 12)), cp)
        with np.errstate(divide="ignore", invalid="ignore"):
            obs["jeune_ppm"] = _sur(obs, _somme(rf, m, jeunes), m) / np.where(p12 > 0, p12, np.nan) * 1e6
            obs["jeune_ppm_an_avant"] = _sur(obs, _somme(rf, m, anciens), m) / np.where(p12a > 0, p12a, np.nan) * 1e6
            obs["jeune_ratio"] = obs["jeune_ppm"] / obs["jeune_ppm_an_avant"].where(obs["jeune_ppm_an_avant"] > 0)

    # ---- mix des attributs : part des retours des 12 derniers mois, évolution sur un an
    colonnes_o = [c for c in r.columns if c.startswith("_o_")]
    if colonnes_o:
        s12 = _somme(r, m, fen(D - 12, D), colonnes_o)
        s12a = _somme(r, m, fen(D - 24, D - 12), colonnes_o)
        idx = pd.MultiIndex.from_frame(obs[m]) if len(m) > 1 else pd.Index(obs[m[0]])
        a12 = s12.reindex(idx).fillna(0).to_numpy() / obs["ret_12m"].to_numpy()[:, None]
        n_av = obs["ret_12m_avant"].to_numpy()[:, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            a12a = np.where(n_av > 0, s12a.reindex(idx).fillna(0).to_numpy() / n_av, np.nan)
        noms = [c[3:] for c in colonnes_o]
        mix = pd.DataFrame(np.hstack([a12, a12 - a12a]).astype("float32"), index=obs.index,
                           columns=[f"part_{n}" for n in noms] + [f"evol_{n}" for n in noms])
        obs = pd.concat([obs, mix], axis=1)
    return obs


def construire_observations(retours: pd.DataFrame, ventes: pd.DataFrame | None = None,
                            production: pd.DataFrame | None = None, maille=MAILLE_DEFAUT, debut=None, fin=None,
                            attributs=None, fenetres=FENETRES, min_retours: int = 3, delai_ventes: int = 1,
                            delai_production: int = 1, top_modalites: int = 5, niveaux_relatifs=("SCULPTURE_C",),
                            cols: Colonnes | None = None, progression=None) -> tuple[pd.DataFrame, list[str]]:
    """Une ligne par périmètre ``maille`` et fin de mois de ``debut`` à ``fin`` (``'2018-01'``, ``'202401'``…),
    avec ``min_retours`` retours connus sur les 12 derniers mois au moins.

    ``debut`` par défaut : 8 ans avant ``fin`` ; ``fin`` : le dernier mois de retour chargé. Les 3 ans avant ``debut`` doivent
    être chargés (IQLE : moyenne des ventes de 3 années glissantes ; évolutions sur un an).

    Renvoie (observations, notes). ``progression(fait, total)`` : rappel après chaque mois.
    """
    d = preparer(retours, ventes, production, maille, attributs, top_modalites, niveaux_relatifs, cols)
    fin_m = mois_de(fin) if fin is not None else int(d.retours["_m_ret"].max())   # dernier mois de retours
    debut_m = mois_de(debut) if debut is not None else fin_m - 95
    premier = int(d.retours["_m_ret"].min())
    if debut_m - premier < 36:
        d.notes.append(f"Historique court : retours chargés depuis {libelle_mois(premier)}, première observation "
                       f"{libelle_mois(debut_m)} ; les variables sur 3 ans (IQLE, évolutions) sont incomplètes sur "
                       "les premières dates.")
    morceaux, mois = [], list(range(debut_m, fin_m + 1))
    for k, D in enumerate(mois, start=1):
        o = observations_du_mois(d, D, fenetres, min_retours, delai_ventes, delai_production)
        if len(o):
            morceaux.append(o)
        if progression is not None:
            progression(k, len(mois))
    if not morceaux:
        return pd.DataFrame(columns=[*d.maille, "date_observation", "mois"]), d.notes
    obs = pd.concat(morceaux, ignore_index=True)
    fixes = d.fixes
    if fixes is not None:
        obs = obs.join(fixes, on=d.maille)
        for c in fixes.columns:
            obs[c] = obs[c].astype("category")
    num = obs.select_dtypes("float64").columns
    obs[num] = obs[num].astype("float32")
    d.notes.append(f"{_n(len(obs))} observations, {obs['mois'].nunique()} mois, "
                   f"{_n(obs[d.maille].drop_duplicates().shape[0])} périmètres ; "
                   f"{len(d.attributs_mix)} attributs en mix, {len(d.attributs_fixes)} fixes.")
    return obs, d.notes


def delais_de_saisie(retours: pd.DataFrame, cols: Colonnes | None = None) -> pd.DataFrame:
    """Délai entre la date de retour et la saisie (``CREATION_DT``), par année de retour : médiane, 90e centile,
    part saisie plus de 3 mois après. Une date de saisie qui ne suit pas la date de retour (reprise massive,
    données de test insérées d'un coup) se voit ici : il faut alors ``date_saisie=None``."""
    cols = cols or Colonnes()
    if not cols.date_saisie or cols.date_saisie not in retours.columns:
        return pd.DataFrame()
    ret = pd.to_datetime(retours[cols.date_retour], errors="coerce")
    sai = pd.to_datetime(retours[cols.date_saisie], errors="coerce")
    j = (sai - ret).dt.days
    t = pd.DataFrame({"annee_retour": ret.dt.year, "delai_jours": j}).dropna()
    return t.groupby("annee_retour")["delai_jours"].agg(
        retours="size", mediane="median", p90=lambda x: x.quantile(0.9),
        part_plus_3_mois=lambda x: (x > 92).mean()).reset_index()
