"""Paramétrage v2 des alertes : choisir, pour chaque case d'alerte, la ligne de alert_param_v2 qui s'applique.

Une ligne de paramètres = des **filtres** (une colonne par champ ; vide = toutes les valeurs ; plusieurs
colonnes remplies = cumul des conditions) + une **règle** (voir ``REGLES``) + une **méthode** :

- ``FIXE`` : seuil en nombre de retours (THRESHOLD), comme bibeye ;
- ``STAT`` : seuil en écarts-types (Z_THRESHOLD, 3 par défaut), qui suit le volume et le niveau.

Règle de choix : parmi les lignes de la règle dont tous les filtres remplis correspondent à la case, la plus
**précise** s'applique :

1. d'abord le niveau produit le plus fin rempli : CAI > SCULPTURE_C > CLUSTER_RESULT > CATEGORY_TB >
   PRODUCT_LINE_TB > aucun (une ligne sur un CAI précis l'emporte toujours sur une ligne plus large) ;
2. puis le nombre de filtres remplis (zone, ARD, RD, type de vie… comptent ici) ;
3. puis le dommage le plus fin : RD_DAMAGE_GROUP_C > ARD_DAMAGE_GROUP_C ;
4. à égalité, la plus petite PARAM_ID (un avertissement le signale).

Vide ou « * » = toutes les valeurs. Si la ligne choisie a ACTIVE = 0, la case ne lève pas d'alerte
(exclusion).
Aucune ligne ne correspond : réglage par défaut (``DEFAUTS``, modifiable au lancement) ; Delta N : STAT.
METHOD vide sur une ligne : méthode par défaut de l'algorithme.

Sens des colonnes de réglage selon la règle :

===========  ==================================  ==============================  ====================
règle        THRESHOLD                           Z_THRESHOLD                     MIN_RETURNS
===========  ==================================  ==============================  ====================
DELTA_N      FIXE : retours en trop (5)           STAT : écarts-types (3)         retours du mois (3)
CSBO         retours Q/L/Z du mois (5)            —                               retours du mois (0)
CUSUM        seuil h du CUSUM, en écarts-types    —                               retours du mois (3)
             cumulés (5)
EMERGENCE    rapport des parts récente /          écarts-types (3)                retours des 3 derniers
             précédente (1,5)                                                    mois (5)
FUNNEL       rapport taux du CAI / taux du        écarts-types (3)                retours du RD sur 12
             cluster (1,5)                                                       mois (5)
PROJECTION   rapport au cluster, même cohorte     écarts-types (3)                retours du RD de la
             (1,5)                                                               cohorte (5)
COHORTE      rapport des parts, trimestre de      écarts-types (3)                retours du RD du
             fabrication / autres (1,5)                                          trimestre (5)
===========  ==================================  ==============================  ====================

**Choix des algorithmes** (alert_scope_v2, :func:`choisir_regles`) : mêmes filtres + une colonne RULES
(liste séparée par « ; », « , » ou des espaces). La ligne la plus précise qui correspond décide quels
algorithmes tournent sur la case ; RULES vide, ou aucune ligne : tous.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

#: colonnes de filtre, dans l'ordre de la table
FILTRES = ["CAI", "PRODUCT_LINE_TB", "CATEGORY_TB", "SCULPTURE_C", "CLUSTER_RESULT", "GEOGRAPHIC_AREA_C",
           "ARD_DAMAGE_GROUP_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "PLANT_C"]
#: PLANT_C ne concerne que les algorithmes par usine (COHORTE, PROJECTION_USINE), GEOGRAPHIC_AREA_C que les
#: algorithmes par zone : une ligne filtrée sur une zone ne s'applique pas à une alerte par usine, et inversement.
#: valeur d'un filtre qui veut dire « toutes les valeurs » (comme une case vide)
TOUTES = "*"
#: niveau produit d'un filtre (le plus fin rempli décide d'abord)
NIVEAUX_PRODUIT = {"CAI": 5, "SCULPTURE_C": 4, "CLUSTER_RESULT": 3, "CATEGORY_TB": 2, "PRODUCT_LINE_TB": 1}


def precision(table: pd.DataFrame) -> pd.Series:
    """Précision de chaque ligne : 100 × niveau produit le plus fin rempli + 10 × nombre de filtres remplis
    + niveau de dommage (RD 2, ARD 1)."""
    niveau = pd.Series(0, index=table.index)
    for col, n in NIVEAUX_PRODUIT.items():
        niveau = niveau.where(~(table[col].notna() & (niveau < n)), n)
    dommage = np.where(table["RD_DAMAGE_GROUP_C"].notna(), 2, np.where(table["ARD_DAMAGE_GROUP_C"].notna(), 1, 0))
    return 100 * niveau + 10 * table[FILTRES].notna().sum(axis=1) + dommage
REGLAGES = ["METHOD", "THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS"]
METHODES = ("FIXE", "STAT")
#: algorithmes d'alerte disponibles (ordre d'affichage dans la synthèse)
REGLES = ("DELTA_N", "CSBO", "CUSUM", "EMERGENCE", "FUNNEL", "PROJECTION", "PROJECTION_USINE", "COHORTE",
          "COHORTE_PART")
#: algorithmes qui ne tournent que là où alert_scope_v2 les demande (RULES les cite)
SUR_DEMANDE = ("COHORTE_PART",)
#: algorithmes par usine (maille CAI × PLANT_C × RD, zone « * »)
PAR_USINE = ("COHORTE", "PROJECTION_USINE")

#: réglage quand aucune ligne ne correspond (Delta N : méthode STAT, 3 écarts-types, 3 retours le dernier mois)
DEFAUTS = {
    "DELTA_N": {"METHOD": "STAT", "THRESHOLD": 5.0, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 3.0},
    "CSBO": {"METHOD": "FIXE", "THRESHOLD": 5.0, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 0.0},
    "CUSUM": {"METHOD": "STAT", "THRESHOLD": 5.0, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 3.0},
    "EMERGENCE": {"METHOD": "STAT", "THRESHOLD": 1.5, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 5.0},
    "FUNNEL": {"METHOD": "STAT", "THRESHOLD": 1.5, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 5.0},
    "PROJECTION": {"METHOD": "STAT", "THRESHOLD": 1.5, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 5.0},
    "PROJECTION_USINE": {"METHOD": "STAT", "THRESHOLD": 1.5, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 5.0},
    "COHORTE": {"METHOD": "STAT", "THRESHOLD": 1.5, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 5.0},
    "COHORTE_PART": {"METHOD": "STAT", "THRESHOLD": 1.5, "Z_THRESHOLD": 3.0, "MIN_RETURNS": 5.0},
}


def _texte(s: pd.Series, colonne: str | None = None) -> pd.Series:
    """Texte sans espaces ; vide ou « * » -> manquant (toutes les valeurs). CAI : sans « .0 » ni zéros de tête
    (Excel les retire quand on enregistre le CSV)."""
    t = s.astype("string").str.strip()
    if colonne == "CAI":
        t = t.str.replace(r"\.0$", "", regex=True).str.lstrip("0")
    return t.mask((t == "") | (t == TOUTES))


def normaliser_parametres(parametres: pd.DataFrame) -> pd.DataFrame:
    """Colonnes en majuscules, filtres en texte (vide = toutes), méthode en majuscules, ACTIVE en 0/1."""
    p = parametres.copy()
    p.columns = [str(c).upper() for c in p.columns]
    for c in FILTRES:
        p[c] = _texte(p[c], c) if c in p.columns else pd.NA
    for c in ("RULE", "METHOD"):
        p[c] = _texte(p[c]).str.upper() if c in p.columns else pd.NA
    def nombre(s):        # « 1,5 » saisi dans Excel accepté
        return pd.to_numeric(s.astype("string").str.strip().str.replace(",", ".", regex=False), errors="coerce")
    for c in ("THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS", "PARAM_ID"):
        p[c] = nombre(p[c]) if c in p.columns else np.nan
    p["ACTIVE"] = nombre(p["ACTIVE"]).fillna(1) if "ACTIVE" in p.columns else 1
    p["PRECISION"] = precision(p)
    return p


def choisir_parametres(cases: pd.DataFrame, parametres: pd.DataFrame, regle: str,
                       defauts: dict | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Ajoute à chaque case : PARAM_ID, METHOD, THRESHOLD, Z_THRESHOLD, MIN_RETURNS, ACTIVE.

    ``cases`` doit avoir les colonnes de ``FILTRES`` (une colonne absente vaut « inconnue » : seules les lignes
    qui ne filtrent pas dessus peuvent s'appliquer). Renvoie (cases complétées, avertissements).
    """
    avert: list[str] = []
    defaut = {**DEFAUTS[regle], **(defauts or {})}
    c = cases.copy()
    for col in FILTRES:
        if col not in c.columns:
            c[col] = pd.NA
    combos = c[FILTRES].drop_duplicates().reset_index(drop=True)
    valeurs = {col: _texte(combos[col], col) for col in FILTRES}

    p = normaliser_parametres(parametres) if parametres is not None and not parametres.empty else pd.DataFrame()
    if not p.empty:
        p = p[p["RULE"] == regle]
        inconnues = sorted(set(p["METHOD"].dropna()) - set(METHODES))
        if inconnues:
            avert.append(f"Paramètres {regle} : méthode(s) inconnue(s) {inconnues}, lignes ignorées.")
            p = p[p["METHOD"].isin(METHODES) | p["METHOD"].isna()]
        p = p.sort_values(["PRECISION", "PARAM_ID"], ascending=[False, True])

    choix = pd.DataFrame({"PARAM_ID": np.nan, "METHOD": defaut["METHOD"], "THRESHOLD": defaut["THRESHOLD"],
                          "Z_THRESHOLD": defaut["Z_THRESHOLD"], "MIN_RETURNS": defaut["MIN_RETURNS"],
                          "ACTIVE": 1.0, "_PRECISION": -1}, index=combos.index)
    attribue = pd.Series(False, index=combos.index)
    egalites = 0
    for _, ligne in p.iterrows():
        masque = pd.Series(True, index=combos.index)
        for col in FILTRES:
            if pd.notna(ligne[col]):
                masque &= valeurs[col].eq(ligne[col]).fillna(False)
        if not masque.any():
            continue
        egalites += int((masque & attribue & (choix["_PRECISION"] == ligne["PRECISION"])).sum())
        nouveaux = masque & ~attribue
        if nouveaux.any():
            for col in ("PARAM_ID", "ACTIVE"):
                choix.loc[nouveaux, col] = ligne[col]
            choix.loc[nouveaux, "METHOD"] = ligne["METHOD"] if pd.notna(ligne["METHOD"]) else defaut["METHOD"]
            for col in ("THRESHOLD", "Z_THRESHOLD", "MIN_RETURNS"):     # colonne vide : réglage par défaut
                choix.loc[nouveaux, col] = ligne[col] if pd.notna(ligne[col]) else defaut[col]
            choix.loc[nouveaux, "_PRECISION"] = ligne["PRECISION"]
            attribue |= nouveaux
    if egalites:
        avert.append(f"Paramètres {regle} : {egalites} case(s) concernée(s) par plusieurs lignes de même précision "
                     "(la plus petite PARAM_ID s'applique).")
    if defaut.get("METHOD_FORCEE"):            # --forcer-methode : même méthode partout, lignes comprises
        choix["METHOD"] = str(defaut["METHOD_FORCEE"]).upper()
        avert.append(f"Paramètres {regle} : méthode forcée à {choix['METHOD'].iloc[0] if len(choix) else ''} "
                     "sur toutes les cases.")
    combos = pd.concat([combos, choix.drop(columns="_PRECISION")], axis=1)
    cles = c[FILTRES].astype("string").apply(lambda s: s.str.strip())
    combos_cles = combos[FILTRES].astype("string").apply(lambda s: s.str.strip())
    resultat = pd.concat([c.drop(columns=[x for x in ["PARAM_ID", "ACTIVE", *REGLAGES] if x in c.columns]),
                          cles.add_prefix("_k_")], axis=1).merge(
        pd.concat([combos.drop(columns=FILTRES), combos_cles.add_prefix("_k_")], axis=1),
        on=[f"_k_{x}" for x in FILTRES], how="left")
    resultat = resultat.drop(columns=[f"_k_{x}" for x in FILTRES])
    resultat.index = c.index
    return resultat, avert


def lire_liste_regles(texte) -> set[str]:
    """'DELTA_N; cusum' -> {'DELTA_N', 'CUSUM'} ; vide -> ensemble vide (= tous)."""
    if texte is None or (isinstance(texte, float) and np.isnan(texte)) or texte is pd.NA:
        return set()
    return {m.upper() for m in str(texte).replace(";", " ").replace(",", " ").split() if m}


def choisir_regles(cases: pd.DataFrame, perimetres: pd.DataFrame | None, regle: str
                   ) -> tuple[pd.Series, list[str]]:
    """Masque (même index que ``cases``) : l'algorithme ``regle`` tourne-t-il sur chaque case ?

    ``perimetres`` : alert_scope_v2 (filtres de ``FILTRES`` + RULES). Pour chaque case, la ligne la plus
    précise qui correspond décide (précision égale : la plus petite SCOPE_ID) ; RULES vide ou aucune ligne :
    tous les algorithmes. Renvoie (masque, avertissements).
    """
    avert: list[str] = []
    defaut = regle not in SUR_DEMANDE          # COHORTE_PART : seulement là où une ligne la cite
    if perimetres is None or perimetres.empty or cases.empty:
        return pd.Series(defaut, index=cases.index), avert
    p = perimetres.copy()
    p.columns = [str(c).upper() for c in p.columns]
    for col in FILTRES:
        p[col] = _texte(p[col], col) if col in p.columns else pd.NA
    p["SCOPE_ID"] = pd.to_numeric(p["SCOPE_ID"], errors="coerce") if "SCOPE_ID" in p.columns else np.arange(len(p))
    p["_REGLES"] = (p["RULES"] if "RULES" in p.columns else pd.Series(pd.NA, index=p.index)).map(lire_liste_regles)
    inconnues = sorted(set().union(*p["_REGLES"]) - set(REGLES)) if len(p) else []
    if inconnues:
        avert.append(f"Choix des algorithmes : nom(s) inconnu(s) {inconnues} (connus : {', '.join(REGLES)}).")
    p["PRECISION"] = precision(p)
    p = p.sort_values(["PRECISION", "SCOPE_ID"], ascending=[False, True])

    c = cases.copy()
    for col in FILTRES:
        if col not in c.columns:
            c[col] = pd.NA
    cles = c[FILTRES].astype("string").apply(lambda s: s.str.strip()).fillna("\x00")
    combos = cles.drop_duplicates().reset_index(drop=True)
    valeurs = {col: _texte(combos[col].mask(combos[col] == "\x00"), col) for col in FILTRES}
    tourne = pd.Series(defaut, index=combos.index)
    attribue = pd.Series(False, index=combos.index)
    for _, ligne in p.iterrows():
        masque = ~attribue
        for col in FILTRES:
            if pd.notna(ligne[col]):
                masque &= valeurs[col].eq(ligne[col]).fillna(False)
        if masque.any():
            tourne[masque] = (defaut and not ligne["_REGLES"]) or (regle in ligne["_REGLES"])
            attribue |= masque
    combos["_TOURNE"] = tourne
    resultat = cles.merge(combos, on=FILTRES, how="left")["_TOURNE"].fillna(defaut).astype(bool).to_numpy()
    return pd.Series(resultat, index=cases.index), avert
