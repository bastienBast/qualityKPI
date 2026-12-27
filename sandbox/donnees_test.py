"""Génération et modification de données de test dans la base de recette Oracle.

Trois opérations, toutes réversibles :
    - generer_volumes() / generer_volumes_cais() : ventes (BI1_F_SALES) ou production (BI1_F_PRODUCTION)
      fictives, pour un CAI, une liste de CAI ou tous les CAI d'une ou plusieurs sculptures
    - generer_retours() / generer_retours_cais() : retours fictifs (BI1_F_CLIENT_RETURN), copiés d'un vrai
      retour « modèle » du même CAI ; toutes les colonnes de date dérivées (MANUFACT_YEAR_WEEK,
      RETURN_YEAR_MONTH…) sont recalculées (completer_dates)
    - modifier()         : UPDATE libre (WHERE + SET écrits en SQL) sur n'importe laquelle des 3 tables

Sécurité :
    - rien n'est écrit sans appeler explicitement inserer() / appliquer_modification() ;
    - chaque écriture est faite dans UNE transaction (tout ou rien) ;
    - chaque écriture est notée dans sandbox/journal/ : ROWID des lignes insérées, anciennes valeurs
      des lignes modifiées. annuler(journal) supprime les lignes insérées / remet les anciennes valeurs.
    - après chaque écriture, le cache des requêtes (sandbox/cache/) est vidé.

L'interface est dans app_donnees_test.py ; ce module peut aussi s'utiliser seul dans un notebook.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import pickle

import numpy as np
import pandas as pd

import oracle

ICI = pathlib.Path(__file__).parent
JOURNAL = ICI / "journal"
CACHE = ICI / "cache"

TABLES = {
    "retours": {"nom": "BI1_F_CLIENT_RETURN", "partition": "VALUE_OTHERS"},
    "ventes": {"nom": "BI1_F_SALES", "partition": None},
    "production": {"nom": "BI1_F_PRODUCTION", "partition": None},
}
COLONNES_VENTES = ["SALES_FIRST_USE_QT", "SALES_REPLACE_QT", "SALES_PROVISIONING_QT"]
COLONNES_PRODUCTION = ["RUNNING_PROD_QT", "INDUS_TESTING_PROD_QT"]


# ============================================================================ outils
def nom_complet(table: str) -> str:
    return f"{oracle.SCHEMA}.{TABLES[table]['nom']}"


def source_sql(table: str) -> str:
    """FROM de la table, limité à la partition pour les retours."""
    part = TABLES[table]["partition"]
    return f"{nom_complet(table)}" + (f" PARTITION ({part})" if part else "")


def ym(d: dt.date | pd.Timestamp) -> int:
    return d.year * 100 + d.month


def liste_mois(ym_debut: int, ym_fin: int) -> list[pd.Timestamp]:
    debut = pd.Timestamp(year=ym_debut // 100, month=ym_debut % 100, day=1)
    fin = pd.Timestamp(year=ym_fin // 100, month=ym_fin % 100, day=1)
    if fin < debut:
        raise ValueError(f"Mois de fin {ym_fin} avant le mois de début {ym_debut}.")
    return list(pd.date_range(debut, fin, freq="MS"))


def lire_poids(texte: str) -> dict[str, float]:
    """Liste de valeurs avec leurs poids -> parts normalisées (somme = 1).

    Formats acceptés (le séparateur de paire est « : » ou « = ») :
        '001:1, 400:2, 700:3'        paires séparées par des virgules ou des points-virgules
        '001:1 / 400:2'              … ou par des barres obliques
        une paire par ligne          (dans une zone de texte)
        '001, 400, 700'              sans poids = parts égales
    Les codes sont gardés tels quels (les zéros de tête de '001' sont conservés).
    """
    import re

    morceaux = [m.strip() for m in re.split(r"[,;/\n]", texte) if m.strip()]
    if not morceaux:
        raise ValueError("Liste vide.")
    poids = {}
    for m in morceaux:
        if ":" in m or "=" in m:
            cle, valeur = re.split(r"[:=]", m, maxsplit=1)
            try:
                poids[cle.strip()] = float(valeur.replace(" ", ""))
            except ValueError:
                raise ValueError(f"Poids illisible dans « {m} » (attendu code:nombre).") from None
        else:
            poids[m] = 1.0
    if any(v < 0 for v in poids.values()) or sum(poids.values()) <= 0:
        raise ValueError("Les poids doivent être positifs.")
    total = sum(poids.values())
    return {k: v / total for k, v in poids.items()}


def decrire_poids(poids: dict[str, float]) -> str:
    """{'001': 0.1, '400': 0.9} -> '001 : 10 % · 400 : 90 %' (pour vérifier la saisie)."""
    return " · ".join(f"{k} : {v * 100:.4g} %" for k, v in poids.items())


#: Colonnes des retours déjà remplies par le générateur (dates, usine, pays, cause, quantité, âges)
COLONNES_GEREES = ["CAI", "RETURN_DT", "VERIFICATION_DT", "MANUFACT_YEAR_MONTH", "MANUFACT_PLANT_C", "COUNTRY_C",
                   "CTH_MAIN_TECH_LEVEL_C", "ITEM_NB", "MANUFACT_AGE_MONTH", "MANUFACT_AGE_QUARTER",
                   "MANUFACT_AGE_YEAR", "CREATION_DT", "UPDATE_DT"]

#: Écriture d'une valeur vide dans une spécification
VIDE = "NULL"


def _convertir(valeur: str, type_oracle: str, longueur: int | None, colonne: str):
    """Texte saisi -> valeur du bon type pour la colonne (contrôle de type et de longueur)."""
    if valeur.upper() == VIDE:
        return None
    if type_oracle == "NUMBER":
        try:
            nombre = float(valeur.replace(" ", "").replace(",", "."))
        except ValueError:
            raise ValueError(f"{colonne} est numérique : « {valeur} » n'est pas un nombre.") from None
        return int(nombre) if nombre.is_integer() else nombre
    if type_oracle == "DATE" or type_oracle.startswith("TIMESTAMP"):
        date = pd.to_datetime(valeur, errors="coerce", dayfirst=False)
        if pd.isna(date):
            raise ValueError(f"{colonne} est une date : « {valeur} » illisible (attendu AAAA-MM-JJ).")
        return date.to_pydatetime()
    if longueur and len(valeur) > longueur:
        raise ValueError(f"{colonne} : « {valeur} » dépasse la longueur maximale ({longueur} caractères).")
    return valeur


def lire_specification(texte: str, type_oracle: str = "VARCHAR2", longueur: int | None = None,
                       colonne: str = "") -> dict:
    """Ce que l'utilisateur veut dans une colonne -> spécification typée.

    Valeurs avec poids (tous types) :   A:3, B:1     |  1:3, 2:1     |  2024-01-15:1, 2024-06-30:3
    Plage uniforme (nombres, dates) :   10..100      |  0.5..2.5     |  2024-01-01..2024-12-31
    Valeur vide :                       NULL:1, A:3  (NULL = cellule vide)
    """
    texte = texte.strip()
    if not texte:
        raise ValueError(f"{colonne} : aucune valeur saisie.")
    if ".." in texte and "," not in texte and ";" not in texte:
        bas, haut = [t.strip() for t in texte.split("..", 1)]
        if type_oracle == "NUMBER":
            a, b = _convertir(bas, type_oracle, longueur, colonne), _convertir(haut, type_oracle, longueur, colonne)
            if a is None or b is None or b < a:
                raise ValueError(f"{colonne} : plage {texte} invalide.")
            entier = isinstance(a, int) and isinstance(b, int)
            return {"type": "plage", "min": a, "max": b, "entier": entier, "oracle": type_oracle}
        if type_oracle == "DATE" or type_oracle.startswith("TIMESTAMP"):
            a, b = _convertir(bas, type_oracle, longueur, colonne), _convertir(haut, type_oracle, longueur, colonne)
            if b < a:
                raise ValueError(f"{colonne} : plage de dates {texte} inversée.")
            return {"type": "plage", "min": a, "max": b, "entier": False, "oracle": type_oracle}
        raise ValueError(f"{colonne} est du texte : les plages a..b ne valent que pour les nombres et les dates.")

    import re

    poids_texte = {}
    for m in [m.strip() for m in re.split(r"[,;/\n]", texte) if m.strip()]:
        valeur, poids = m, 1.0
        if ":" in m:
            gauche, droite = m.rsplit(":", 1)
            try:
                poids = float(droite.replace(" ", ""))
                valeur = gauche.strip()
            except ValueError:
                valeur, poids = m, 1.0  # le « : » fait partie de la valeur
        poids_texte[valeur] = poids_texte.get(valeur, 0) + poids
    total = sum(poids_texte.values())
    if total <= 0 or any(v < 0 for v in poids_texte.values()):
        raise ValueError(f"{colonne} : les poids doivent être positifs.")
    valeurs = [_convertir(v, type_oracle, longueur, colonne) for v in poids_texte]
    return {"type": "valeurs", "valeurs": valeurs, "libelles": list(poids_texte),
            "parts": [v / total for v in poids_texte.values()], "oracle": type_oracle}


def decrire_specification(spec: dict) -> str:
    """Résumé lisible d'une spécification (pour vérifier la saisie)."""
    if spec["type"] == "plage":
        fmt = (lambda v: f"{v:%Y-%m-%d}") if isinstance(spec["min"], dt.datetime) else str
        nature = "entiers" if spec["entier"] else ("dates" if isinstance(spec["min"], dt.datetime) else "décimaux")
        return f"{nature} au hasard entre {fmt(spec['min'])} et {fmt(spec['max'])}"
    return " · ".join(f"{'(vide)' if l.upper() == VIDE else l} : {p * 100:.4g} %"
                      for l, p in zip(spec["libelles"], spec["parts"]))


def tirer_colonne(spec: dict, n: int, rng: np.random.Generator, exacte: bool = True) -> list:
    """n valeurs selon la spécification (répartition exacte possible pour les listes de valeurs)."""
    if spec["type"] == "plage":
        if isinstance(spec["min"], dt.datetime):
            jours = (spec["max"] - spec["min"]).days
            return [spec["min"] + dt.timedelta(days=int(d)) for d in rng.integers(0, jours + 1, size=n)]
        if spec["entier"]:
            return [int(v) for v in rng.integers(spec["min"], spec["max"] + 1, size=n)]
        return [float(v) for v in rng.uniform(spec["min"], spec["max"], size=n)]
    index = tirer({str(i): p for i, p in enumerate(spec["parts"])}, n, rng, exacte)
    return [spec["valeurs"][int(i)] for i in index]


def lire_autres_colonnes(texte: str) -> dict[str, dict]:
    """Une ligne par colonne : 'COLONNE = valeurs avec poids' (spécifications en texte, sans typage)."""
    colonnes = {}
    for ligne in [l.strip() for l in texte.splitlines() if l.strip() and not l.strip().startswith("#")]:
        if "=" not in ligne:
            raise ValueError(f"Ligne invalide (attendu COLONNE = valeurs) : {ligne}")
        col, valeurs = ligne.split("=", 1)
        col = col.strip().upper()
        colonnes[col] = lire_specification(valeurs.replace("=", ":"), colonne=col)
    return colonnes


def tirer(poids: dict[str, float], n: int, rng: np.random.Generator, exacte: bool = True) -> list[str]:
    """n valeurs selon les poids.

    exacte=True : les effectifs respectent les poids au plus près (ex. 10 % de 500 = 50 exactement),
    puis l'ordre est mélangé. exacte=False : tirage aléatoire indépendant (effectifs approximatifs).
    """
    cles, parts = list(poids), np.array(list(poids.values()))
    if not exacte:
        return [str(v) for v in rng.choice(cles, size=n, p=parts)]
    effectifs = np.floor(parts * n).astype(int)
    reste = n - effectifs.sum()
    for i in np.argsort(-(parts * n - effectifs))[:reste]:  # plus grands restes
        effectifs[i] += 1
    valeurs = [c for c, e in zip(cles, effectifs) for _ in range(e)]
    rng.shuffle(valeurs)
    return [str(v) for v in valeurs]


# ============================================================================ métadonnées
def metadonnees(table: str) -> dict:
    """Colonnes (type, longueur, nullable), clés primaire / uniques, clé de partition."""
    owner, nom = oracle.SCHEMA.upper(), TABLES[table]["nom"]
    cols = oracle.read_sql(
        "SELECT column_name, data_type, data_length, nullable FROM all_tab_columns "
        "WHERE owner = :o AND table_name = :t ORDER BY column_id", {"o": owner, "t": nom})
    cles = oracle.read_sql(
        "SELECT c.constraint_type, c.constraint_name, cc.column_name FROM all_constraints c "
        "JOIN all_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name "
        "WHERE c.owner = :o AND c.table_name = :t AND c.constraint_type IN ('P', 'U') "
        "ORDER BY c.constraint_name, cc.position", {"o": owner, "t": nom})
    part = oracle.read_sql(
        "SELECT column_name FROM all_part_key_columns WHERE owner = :o AND name = :t ORDER BY column_position",
        {"o": owner, "t": nom})
    return {"colonnes": cols, "cles": cles,
            "cle_partition": part["COLUMN_NAME"].tolist() if not part.empty else []}


# ============================================================================ cibles : CAI, listes, sculptures
def lire_liste(texte: str) -> list[str]:
    """'753125;600809, 552938' -> ['753125', '600809', '552938'] (séparateurs : , ; espace, retour à la ligne)."""
    import re

    vus = []
    for v in re.split(r"[,;\s]+", texte or ""):
        v = v.strip()
        if v and v not in vus:
            vus.append(v)
    return vus


def _filtre_liste(colonne: str, valeurs: list[str], nom: str = "liste") -> tuple[str, dict]:
    """Condition SQL « colonne dans la liste » avec une seule variable liée (pas de SQL construit à la main)."""
    return (f"INSTR(',' || :{nom} || ',', ',' || TRIM({colonne}) || ',') > 0", {nom: ",".join(valeurs)})


def cais_des_sculptures(sculptures: list[str]) -> pd.DataFrame:
    """CAI des sculptures (référentiel BI1_R_CAI) : colonnes CAI, SCULPTURE_C, PCP."""
    if not sculptures:
        return pd.DataFrame(columns=["CAI", "SCULPTURE_C", "PCP"])
    cond, params = _filtre_liste("SCULPTURE_C", sculptures)
    return oracle.read_sql(
        f"SELECT TRIM(CAI) AS CAI, MAX(TRIM(SCULPTURE_C)) AS SCULPTURE_C, MAX(TRIM(PCP)) AS PCP "
        f"FROM {oracle.SCHEMA}.BI1_R_CAI WHERE {cond} GROUP BY TRIM(CAI) ORDER BY 1", params)


def facteurs_cai(cais: list[str], ecart_pct: float, seed: int = 0) -> dict[str, float]:
    """Facteur multiplicatif par CAI (médiane 1) pour que les CAI n'aient pas tous le même volume / ppm.

    ecart_pct : dispersion typique entre CAI (30 = la plupart des CAI entre ×0,7 et ×1,3 environ).
    Même graine = mêmes facteurs. Un seul CAI ou écart nul : facteur 1.
    """
    if len(cais) <= 1 or ecart_pct <= 0:
        return {c: 1.0 for c in cais}
    rng = np.random.default_rng(seed + 7919)
    sigma = np.log1p(ecart_pct / 100)
    return {c: float(f) for c, f in zip(cais, np.exp(rng.normal(0, sigma, len(cais))))}


# ============================================================================ dates dérivées des retours
#: Préfixe -> colonne de la date de référence dans les lignes générées
PREFIXES_DATES = {"MANUFACT_": "_FAB_DT", "RETURN_": "RETURN_DT"}


def _valeur_date(suffixe: str, d: pd.Timestamp):
    """Valeur d'une colonne dérivée d'une date, selon la fin de son nom ; None si le suffixe est inconnu."""
    iso = d.isocalendar()
    return {
        "YEAR_MONTH": d.year * 100 + d.month,
        "YEAR_WEEK": iso[0] * 100 + iso[1],
        "YEAR_QUARTER": d.year * 10 + (d.month - 1) // 3 + 1,
        "YEAR": d.year,
        "MONTH": d.month,
        "WEEK": iso[1],
        "QUARTER": (d.month - 1) // 3 + 1,
        "DT": d.to_pydatetime(),
        "DATE": d.to_pydatetime(),
    }.get(suffixe)


def colonnes_dates_derivees(meta: dict) -> dict[str, list[str]]:
    """Colonnes MANUFACT_… / RETURN_… de la table : celles recalculées et celles laissées au modèle."""
    recalculees, copiees = [], []
    for col in meta["colonnes"]["COLUMN_NAME"]:
        for prefixe in PREFIXES_DATES:
            if col.startswith(prefixe) and col not in COLONNES_GEREES:
                suffixe = col[len(prefixe):]
                ok = _valeur_date(suffixe, pd.Timestamp("2024-01-15")) is not None or suffixe.startswith("AGE_")
                (recalculees if ok else copiees).append(col)
    return {"recalculees": recalculees, "copiees": copiees}


def completer_dates(lignes: pd.DataFrame, meta: dict, deja_fournies: set | None = None) -> pd.DataFrame:
    """Recalcule toutes les colonnes de date dérivées présentes dans la table (semaine, trimestre, année…
    de fabrication et de retour, âges), pour qu'aucune ne reste figée à la valeur du retour modèle.

    Les colonnes que l'utilisateur a décrites lui-même (deja_fournies) ne sont pas touchées.
    Retire la colonne interne _FAB_DT.
    """
    out = lignes.copy()
    infos = meta["colonnes"].set_index("COLUMN_NAME")
    deja = set(deja_fournies or ())
    fab = pd.to_datetime(out["_FAB_DT"]) if "_FAB_DT" in out.columns else None
    ret = pd.to_datetime(out["RETURN_DT"])
    for col in colonnes_dates_derivees(meta)["recalculees"]:
        if col in deja:
            continue
        prefixe = next(p for p in PREFIXES_DATES if col.startswith(p))
        suffixe = col[len(prefixe):]
        if suffixe.startswith("AGE_"):
            if fab is None:
                continue
            jours = (ret - fab).dt.days.clip(lower=0)
            mois = (ret.dt.year - fab.dt.year) * 12 + ret.dt.month - fab.dt.month
            valeurs = {"AGE_DAY": jours, "AGE_WEEK": jours // 7, "AGE_MONTH": mois, "AGE_QUARTER": mois // 3,
                       "AGE_YEAR": mois // 12}.get(suffixe)
            if valeurs is None:
                continue
            out[col] = valeurs.astype(int).to_numpy()
            continue
        base = fab if prefixe == "MANUFACT_" else ret
        if base is None:
            continue
        valeurs = [_valeur_date(suffixe, d) for d in base]
        if str(infos.loc[col, "DATA_TYPE"]).startswith("VARCHAR") and suffixe not in ("DT", "DATE"):
            valeurs = [str(v) for v in valeurs]
        out[col] = valeurs
    return out.drop(columns=["_FAB_DT"], errors="ignore")


# ============================================================================ génération (sans base)
def generer_volumes(type_: str, cai: str, cles: dict[str, float], ym_debut: int, ym_fin: int,
                    volume_mensuel: float, tendance_pct_an: float = 0.0, saisonnalite_pct: float = 0.0,
                    bruit_pct: float = 10.0, repartition: dict[str, float] | None = None,
                    seed: int = 0) -> pd.DataFrame:
    """Lignes de ventes (type_='ventes', cles = pays) ou de production (type_='production', cles = usines).

    volume_mensuel : volume total du CAI par mois (réparti entre les clés selon leurs poids).
    tendance_pct_an : évolution par an (+10 = +10 %/an). saisonnalite_pct : amplitude d'une sinusoïde
    annuelle (pic en juin). bruit_pct : écart-type du bruit aléatoire, en % du volume.
    repartition : part de chaque colonne de quantité (ex. {'SALES_FIRST_USE_QT': 0.3, ...}).
    """
    rng = np.random.default_rng(seed)
    colonnes = COLONNES_VENTES if type_ == "ventes" else COLONNES_PRODUCTION
    cle_col = "COUNTRY_C" if type_ == "ventes" else "PLANT_C"
    repartition = repartition or {colonnes[0]: 1.0}
    inconnues = set(repartition) - set(colonnes)
    if inconnues:
        raise ValueError(f"Colonnes inconnues dans la répartition : {inconnues}. Possibles : {colonnes}")
    total_rep = sum(repartition.values())
    mois = liste_mois(ym_debut, ym_fin)
    lignes = []
    for i, m in enumerate(mois):
        facteur = (1 + tendance_pct_an / 100) ** (i / 12) * (1 + saisonnalite_pct / 100 * np.sin(2 * np.pi * (m.month - 3) / 12))
        for cle, poids in cles.items():
            base = volume_mensuel * poids * facteur
            qte = max(0, int(round(base * (1 + rng.normal(0, bruit_pct / 100)))))
            ligne = {"CAI": cai, cle_col: cle, "YEAR_MONTH": ym(m)}
            reste = qte
            for j, c in enumerate(colonnes):
                part = repartition.get(c, 0) / total_rep
                ligne[c] = reste if j == len(colonnes) - 1 else int(round(qte * part))
                reste -= ligne[c] if j < len(colonnes) - 1 else 0
            lignes.append(ligne)
    return pd.DataFrame(lignes)


def generer_volumes_cais(type_: str, cais: list[str], cles: dict[str, float], ym_debut: int, ym_fin: int,
                         volume_mensuel: float, tendance_pct_an: float = 0.0, saisonnalite_pct: float = 0.0,
                         bruit_pct: float = 10.0, repartition: dict[str, float] | None = None, seed: int = 0,
                         ecart_cai_pct: float = 0.0) -> pd.DataFrame:
    """generer_volumes pour plusieurs CAI. volume_mensuel : volume de CHAQUE CAI, multiplié par un facteur
    propre au CAI (ecart_cai_pct, voir facteurs_cai) pour que les CAI ne se ressemblent pas tous."""
    facteurs = facteurs_cai(cais, ecart_cai_pct, seed)
    parts = [generer_volumes(type_, cai, cles, ym_debut, ym_fin, volume_mensuel * facteurs[cai], tendance_pct_an,
                             saisonnalite_pct, bruit_pct, repartition, seed + i)
             for i, cai in enumerate(cais)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def generer_retours_cais(cais: list[str], production: pd.DataFrame, pays: dict[str, float],
                         causes: dict[str, float], n_par_cai: int | None = None, ppm: float | None = None,
                         ecart_cai_pct: float = 0.0, derive: dict[str, float] | None = None,
                         delai_moyen_mois: float = 12.0, forme_weibull: float = 1.5,
                         autres_colonnes: dict[str, dict] | None = None, repartition_exacte: bool = True,
                         seed: int = 0, progression=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retours fictifs pour plusieurs CAI. Renvoie (retours, résumé par CAI).

    Quantité par CAI : n_par_cai retours, ou ppm × production du CAI ; multipliée par un facteur propre au CAI
    (ecart_cai_pct) et, pour les CAI de ``derive`` ({CAI: ×facteur}), par leur facteur de dérive (ex. un CAI
    ×4 pour tester la loi L ou le funnel). Les CAI sans production sont listés dans le résumé, sans retours.
    """
    facteurs = facteurs_cai(cais, ecart_cai_pct, seed)
    derive = derive or {}
    qte = [c for c in ("QT", *COLONNES_PRODUCTION) if c in production.columns]
    parts, resume = [], []
    for i, cai in enumerate(cais):
        _signaler(progression, i, len(cais), f"Génération des retours : CAI {cai}")
        prod = production[production["CAI"].astype(str).str.strip() == cai]
        vol = float(prod[qte].sum().sum()) if not prod.empty else 0.0
        f = facteurs[cai] * derive.get(cai, 1.0)
        if vol <= 0:
            resume.append({"CAI": cai, "production": 0, "retours": 0, "ppm": None,
                           "remarque": "pas de production : génère-la d'abord"})
            continue
        n = int(round((n_par_cai if n_par_cai else ppm * vol / 1e6) * f))
        if n <= 0:
            resume.append({"CAI": cai, "production": vol, "retours": 0, "ppm": 0.0, "remarque": "0 retour"})
            continue
        df = generer_retours(cai, n, prod, pays, causes, delai_moyen_mois, forme_weibull,
                             autres_colonnes=autres_colonnes, repartition_exacte=repartition_exacte, seed=seed + i)
        parts.append(df)
        resume.append({"CAI": cai, "production": vol, "retours": len(df), "ppm": len(df) / vol * 1e6,
                       "remarque": f"dérive ×{derive[cai]:g}" if cai in derive else ""})
    _signaler(progression, len(cais), len(cais), "Génération des retours terminée")
    retours = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    return retours, pd.DataFrame(resume)


def generer_retours(cai: str, n: int, production: pd.DataFrame, pays: dict[str, float],
                    causes: dict[str, float], delai_moyen_mois: float = 12.0, forme_weibull: float = 1.5,
                    date_max: dt.date | None = None, autres_colonnes: dict[str, dict] | None = None,
                    repartition_exacte: bool = True, seed: int = 0) -> pd.DataFrame:
    """n retours fictifs du CAI.

    production : lignes CAI / PLANT_C / YEAR_MONTH / quantité (colonne QT ou RUNNING_PROD_QT…) qui
    servent à tirer le mois de fabrication et l'usine (proportionnellement aux volumes produits).
    Le délai fabrication -> retour suit une loi de Weibull (forme_weibull, moyenne delai_moyen_mois).
    Les retours postérieurs à date_max (aujourd'hui par défaut) sont écartés et retirés.
    pays, causes : valeurs avec poids (voir lire_poids).
    autres_colonnes : {colonne: spécification} (voir lire_specification) : valeurs avec poids ou plage.
    repartition_exacte : effectifs exactement proportionnels aux poids (sinon tirage aléatoire).
    """
    from math import gamma

    if production is None or production.empty:
        raise ValueError("Pas de production pour ce CAI : génère d'abord la production (ou donne-la).")
    rng = np.random.default_rng(seed)
    date_max = pd.Timestamp(date_max or dt.date.today())
    prod = production.copy()
    qte = [c for c in ("QT", "QUANTITY", *COLONNES_PRODUCTION) if c in prod.columns]
    prod["_qte"] = prod[qte].sum(axis=1)
    prod = prod[prod["_qte"] > 0]
    if prod.empty:
        raise ValueError("La production du CAI est nulle sur toute la période.")
    p = (prod["_qte"] / prod["_qte"].sum()).to_numpy()
    echelle = delai_moyen_mois / gamma(1 + 1 / forme_weibull)

    # 1. dates et usine : tirées selon la production, en écartant les retours « dans le futur »
    lignes, essais = [], 0
    while len(lignes) < n and essais < 50:
        essais += 1
        k = n - len(lignes)
        idx = rng.choice(len(prod), size=k * 2, p=p)
        delais = echelle * rng.weibull(forme_weibull, size=k * 2)
        for i, d in zip(idx, delais):
            ligne_prod = prod.iloc[i]
            fab = pd.Timestamp(year=int(ligne_prod["YEAR_MONTH"]) // 100, month=int(ligne_prod["YEAR_MONTH"]) % 100,
                               day=int(rng.integers(1, 29)))
            retour = (fab + pd.Timedelta(days=float(d) * 30.44)).normalize()
            if retour > date_max:
                continue
            age = (retour.year - fab.year) * 12 + retour.month - fab.month
            lignes.append({
                "CAI": cai,
                "RETURN_DT": retour.to_pydatetime(),
                "VERIFICATION_DT": retour.to_pydatetime(),
                "MANUFACT_YEAR_MONTH": int(ligne_prod["YEAR_MONTH"]),
                "MANUFACT_PLANT_C": str(ligne_prod["PLANT_C"]),
                "ITEM_NB": 1,
                "MANUFACT_AGE_MONTH": age,
                "MANUFACT_AGE_QUARTER": age // 3,
                "MANUFACT_AGE_YEAR": age // 12,
                "_FAB_DT": fab,                   # interne : sert à recalculer les dates dérivées
            })
            if len(lignes) == n:
                break
    if len(lignes) < n:
        raise ValueError(f"Seulement {len(lignes)} retours possibles avant {date_max:%Y-%m-%d} : "
                         "réduis le délai moyen ou avance la période de production.")
    df = pd.DataFrame(lignes)

    # 2. pays, cause et autres colonnes : répartis selon les poids
    df["COUNTRY_C"] = tirer(pays, n, rng, repartition_exacte)
    df["CTH_MAIN_TECH_LEVEL_C"] = tirer(causes, n, rng, repartition_exacte)
    for col, spec in (autres_colonnes or {}).items():
        if col in COLONNES_GEREES:
            raise ValueError(f"{col} est déjà rempli par le générateur : utilise les champs dédiés.")
        df[col] = pd.Series(tirer_colonne(spec, n, rng, repartition_exacte), dtype="object")
    return df


# ============================================================================ lectures utiles
def production_du_cai(cai: str | list[str]) -> pd.DataFrame:
    """Production existante d'un ou plusieurs CAI, par usine et mois (sert de base aux retours fictifs)."""
    cais = [cai] if isinstance(cai, str) else list(cai)
    cond, params = _filtre_liste("CAI", cais, "cais")
    return oracle.read_sql(
        f"SELECT TRIM(CAI) AS CAI, PLANT_C, YEAR_MONTH, SUM(NVL(RUNNING_PROD_QT, 0) + NVL(INDUS_TESTING_PROD_QT, 0)) AS QT "
        f"FROM {nom_complet('production')} WHERE {cond} GROUP BY TRIM(CAI), PLANT_C, YEAR_MONTH "
        f"ORDER BY 1, YEAR_MONTH", params)


def lignes_existantes(type_: str, cai: str | list[str]) -> pd.DataFrame:
    """Lignes déjà en base (CAI × code × mois) pour un ou plusieurs CAI."""
    cle = "COUNTRY_C" if type_ == "ventes" else "PLANT_C"
    cais = [cai] if isinstance(cai, str) else list(cai)
    cond, params = _filtre_liste("CAI", cais, "cais")
    return oracle.read_sql(
        f"SELECT TRIM(CAI) AS CAI, {cle}, YEAR_MONTH, COUNT(*) AS N FROM {nom_complet(type_)} "
        f"WHERE {cond} GROUP BY TRIM(CAI), {cle}, YEAR_MONTH", params)


def valeurs_existantes(colonne: str, cai: str | None = None, top: int = 15) -> pd.DataFrame:
    """Valeurs les plus fréquentes d'une colonne des retours (pour le CAI, ou toute la partition)."""
    import re

    if not re.fullmatch(r"[A-Z0-9_$#]+", colonne.upper()):
        raise ValueError(f"Nom de colonne invalide : {colonne}")
    filtre, params = ("WHERE TRIM(t.CAI) = :cai", {"cai": cai}) if cai else ("", {})
    return oracle.read_sql(
        f"SELECT t.{colonne} AS valeur, SUM(t.ITEM_NB) AS retours FROM {source_sql('retours')} t {filtre} "
        f"GROUP BY t.{colonne} ORDER BY 2 DESC FETCH FIRST {int(top)} ROWS ONLY", params)


def retour_modele(cai: str | None = None) -> pd.DataFrame:
    """Un vrai retour qui sert de modèle (toutes les colonnes) : du même CAI si possible."""
    base = f"SELECT ROWIDTOCHAR(t.ROWID) AS ROWID_, t.* FROM {source_sql('retours')} t"
    if cai:
        df = oracle.read_sql(base + " WHERE TRIM(t.CAI) = :cai AND ROWNUM = 1", {"cai": cai})
        if not df.empty:
            return df
    return oracle.read_sql(base + " WHERE ROWNUM = 1")


# ============================================================================ écriture
def _valeurs_uniques(meta: dict, table: str, colonnes_fournies: set, n: int, conn) -> dict[str, list]:
    """Valeurs neuves pour les colonnes de clé primaire / unique que le générateur n'a pas fixées.

    Utile pour les retours : copiées du modèle, ces colonnes seraient en double.
    """
    if meta["cles"].empty:
        return {}
    a_generer = sorted(set(meta["cles"]["COLUMN_NAME"]) - colonnes_fournies)
    infos = meta["colonnes"].set_index("COLUMN_NAME")
    valeurs = {}
    horodatage = dt.datetime.now().strftime("%y%m%d%H%M%S")
    for col in a_generer:
        type_, longueur = infos.loc[col, "DATA_TYPE"], int(infos.loc[col, "DATA_LENGTH"])
        if type_ == "NUMBER":
            with conn.cursor() as cur:
                cur.execute(f"SELECT NVL(MAX({col}), 0) FROM {nom_complet(table)}")
                depart = int(cur.fetchone()[0]) + 1
            valeurs[col] = [depart + i for i in range(n)]
        else:
            chiffres = len(str(n))
            if longueur < chiffres + 1:
                raise ValueError(f"Colonne clé {col} trop courte ({longueur}) pour générer {n} valeurs uniques.")
            prefixe = ("Q" + horodatage)[: longueur - chiffres]
            valeurs[col] = [prefixe + str(i).zfill(chiffres) for i in range(n)]
    return valeurs


def _compter_dans_partition(table: str, rowids: list[str], conn) -> int:
    """Combien de lignes insérées sont visibles dans la partition lue par les requêtes du banc."""
    if not TABLES[table]["partition"] or not rowids:
        return len(rowids)
    n = 0
    with conn.cursor() as cur:
        for i in range(0, len(rowids), 900):
            paquet = rowids[i:i + 900]
            marques = ", ".join(f"CHARTOROWID(:{j + 1})" for j in range(len(paquet)))
            cur.execute(f"SELECT COUNT(*) FROM {source_sql(table)} t WHERE t.ROWID IN ({marques})", paquet)
            n += int(cur.fetchone()[0])
    return n


def _python(v):
    """Valeur pandas / numpy -> valeur acceptée par oracledb."""
    if v is None or v is pd.NaT or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if isinstance(v, np.generic):
        return v.item()
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


#: lignes envoyées à Oracle par aller-retour (au lieu d'une par une)
TAILLE_PAQUET = 1000


def _signaler(progression, fait: int, total: int, texte: str) -> None:
    """Appelle la fonction de progression (fait, total, texte) si elle est fournie."""
    if progression is not None:
        progression(fait, total, texte)


def _executer_par_paquets(cur, sql: str, lignes: list[list], progression=None, texte: str = "",
                          taille: int = TAILLE_PAQUET) -> None:
    """executemany par paquets, avec progression. Reste dans la transaction de l'appelant."""
    total = len(lignes)
    for debut in range(0, total, taille):
        cur.executemany(sql, lignes[debut:debut + taille])
        _signaler(progression, min(debut + taille, total), total, texte)


def _inserer_par_paquets(cur, sql: str, valeurs: list[list], progression=None,
                         taille: int = TAILLE_PAQUET) -> list[str]:
    """INSERT par paquets en récupérant le ROWID de chaque ligne (RETURNING ROWID), pour le journal.

    Si le premier paquet est refusé, repli ligne par ligne (lent mais sûr) : un INSERT en échec n'insère
    aucune ligne, donc rien n'est inséré en double. Une vraie erreur de données ressortira alors ligne par ligne.
    """
    import oracledb

    n_cols = len(valeurs[0]) if valeurs else 0
    sql_ret = sql + f" RETURNING ROWIDTOCHAR(ROWID) INTO :{n_cols + 1}"
    rowids, total = [], len(valeurs)
    for debut in range(0, total, taille):
        paquet = valeurs[debut:debut + taille]
        try:
            sortie = cur.var(str, 40, arraysize=len(paquet))
            cur.setinputsizes(*([None] * n_cols), sortie)
            cur.executemany(sql_ret, paquet)
            for i in range(len(paquet)):
                v = sortie.getvalue(i)
                rowids.append(v[0] if isinstance(v, list) else v)
        except oracledb.DatabaseError:
            # premier paquet refusé (RETURNING en lot non accepté par la base / le pilote) : un INSERT en
            # échec n'insère aucune ligne, on reprend donc tout ligne par ligne. Plus tard : vraie erreur.
            if debut:
                raise
            cur.setinputsizes()
            for j, ligne in enumerate(valeurs):
                cur.execute(sql, ligne)
                rowids.append(cur.lastrowid)
                if (j + 1) % taille == 0 or j + 1 == total:
                    _signaler(progression, j + 1, total, "Insertion (ligne par ligne)")
            return rowids
        _signaler(progression, min(debut + taille, total), total, "Insertion")
    return rowids


#: augmente à chaque écriture en base : dans l'appli globale, le banc recharge ses données quand il change
VERSION_DONNEES = 0


def _vider_cache() -> None:
    global VERSION_DONNEES
    VERSION_DONNEES += 1
    if CACHE.exists():
        for f in CACHE.glob("*.pkl"):
            f.unlink()


def _ecrire_journal(entree: dict) -> pathlib.Path:
    JOURNAL.mkdir(exist_ok=True)
    fichier = JOURNAL / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{entree['action']}_{entree['table']}.pkl"
    entree["fichier"] = fichier.name
    with open(fichier, "wb") as f:
        pickle.dump(entree, f)
    return fichier


def inserer(table: str, lignes: pd.DataFrame, description: str, progression=None) -> pathlib.Path:
    """Insère les lignes, en une transaction, et renvoie le fichier journal (qui permet d'annuler).

    Retours : chaque ligne complète une copie d'un vrai retour « modèle » (toutes les colonnes non
    fournies), et les colonnes de clé primaire / unique reçoivent des valeurs neuves.
    Envoi par paquets de TAILLE_PAQUET lignes ; ``progression(fait, total, texte)`` est appelée au fur et à
    mesure. Tout est validé à la fin seulement : une interruption (Ctrl+C) n'insère rien.
    """
    meta = metadonnees(table)
    colonnes_table = meta["colonnes"]["COLUMN_NAME"].tolist()
    lignes = lignes.copy()
    if table == "retours" and "_FAB_DT" in lignes.columns:      # dates dérivées pas encore calculées
        lignes = completer_dates(lignes, meta)
    lignes = lignes.drop(columns=[c for c in lignes.columns if c.startswith("_")])
    fournies = set(lignes.columns)
    maintenant = dt.datetime.now()
    for col in ("CREATION_DT", "UPDATE_DT"):
        if col in colonnes_table and col not in lignes.columns:
            lignes[col] = maintenant
            fournies.add(col)

    inconnues = fournies - set(colonnes_table)
    if inconnues:
        raise ValueError(f"Colonnes absentes de {nom_complet(table)} : {sorted(inconnues)}")

    modele_rowid = None
    if table == "retours":
        # un retour modèle par CAI (du même CAI si possible) : les colonnes non générées en sont copiées
        modeles = {}
        cais = lignes["CAI"].astype(str).unique()
        for k, cai in enumerate(cais):
            m = retour_modele(cai)
            if m.empty:
                raise ValueError("Aucun retour modèle trouvé dans la partition.")
            modeles[cai] = m
            _signaler(progression, k + 1, len(cais), "Lecture des retours modèles (un par CAI)")
        modele_rowid = {cai: m["ROWID_"].iloc[0] for cai, m in modeles.items()}
        complet = pd.DataFrame([modeles[str(c)].drop(columns=["ROWID_"]).iloc[0].to_dict() for c in lignes["CAI"]])
        for col in lignes.columns:
            complet[col] = lignes[col].to_numpy()
        lignes = complet

    rowids = []
    with oracle.connect() as conn:
        for col, vals in _valeurs_uniques(meta, table, fournies, len(lignes), conn).items():
            lignes[col] = vals
        obligatoires = meta["colonnes"].loc[meta["colonnes"]["NULLABLE"] == "N", "COLUMN_NAME"]
        manquantes = [c for c in obligatoires if c not in lignes.columns]
        if manquantes:
            raise ValueError(f"Colonnes obligatoires sans valeur : {manquantes}")
        cols = list(lignes.columns)
        sql = (f"INSERT INTO {nom_complet(table)} ({', '.join(cols)}) "
               f"VALUES ({', '.join(':' + str(i + 1) for i in range(len(cols)))})")
        valeurs = [[_python(v) for v in ligne] for ligne in lignes.itertuples(index=False, name=None)]
        try:
            with conn.cursor() as cur:
                rowids = _inserer_par_paquets(cur, sql, valeurs, progression)
            _signaler(progression, len(valeurs), len(valeurs), "Validation (commit)")
            conn.commit()
        except BaseException:          # y compris Ctrl+C : rien n'est gardé
            conn.rollback()
            raise
        _signaler(progression, 0, 1, "Contrôle de la partition")
        visibles = _compter_dans_partition(table, rowids, conn)
    _vider_cache()
    return _ecrire_journal({"action": "insertion", "table": table, "description": description,
                            "date": maintenant, "rowids": rowids, "visibles": visibles,
                            "modele_rowid": modele_rowid, "apercu": lignes.head(20), "annule": False})


def apercu_modification(table: str, where: str, set_lignes: str) -> tuple[pd.DataFrame, dict[str, str]]:
    """Lignes visées par l'UPDATE (ROWID + valeurs actuelles des colonnes modifiées)."""
    affectations = {}
    for ligne in [l.strip() for l in set_lignes.splitlines() if l.strip()]:
        if "=" not in ligne:
            raise ValueError(f"Ligne SET invalide (attendu COLONNE = expression SQL) : {ligne}")
        col, expr = ligne.split("=", 1)
        affectations[col.strip().upper()] = expr.strip()
    if not affectations:
        raise ValueError("Aucune colonne à modifier.")
    meta = metadonnees(table)
    inconnues = set(affectations) - set(meta["colonnes"]["COLUMN_NAME"])
    if inconnues:
        raise ValueError(f"Colonnes inconnues : {sorted(inconnues)}")
    if table == "retours" and set(affectations) & set(meta["cle_partition"]):
        raise ValueError("Modifier la clé de partition déplacerait les lignes : interdit ici.")
    cols = ", ".join(f"t.{c}" for c in affectations)
    nouvelles = ", ".join(f"{e} AS NOUVEAU_{c}" for c, e in affectations.items())
    sql = (f"SELECT ROWIDTOCHAR(t.ROWID) AS ROWID_, {cols}, {nouvelles} "
           f"FROM {source_sql(table)} t WHERE {where}")
    return oracle.read_sql(sql), affectations


def appliquer_modification(table: str, where: str, set_lignes: str, description: str,
                           progression=None) -> pathlib.Path:
    """Sauvegarde les anciennes valeurs puis fait l'UPDATE, ligne par ligne (par ROWID), en une transaction."""
    avant, affectations = apercu_modification(table, where, set_lignes)
    if avant.empty:
        raise ValueError("Aucune ligne ne correspond au WHERE.")
    set_sql = ", ".join(f"{c} = {e}" for c, e in affectations.items())
    with oracle.connect() as conn:
        try:
            with conn.cursor() as cur:
                _executer_par_paquets(cur, f"UPDATE {nom_complet(table)} t SET {set_sql} "
                                           f"WHERE t.ROWID = CHARTOROWID(:1)",
                                      [[r] for r in avant["ROWID_"]], progression, "Modification")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    _vider_cache()
    anciennes = avant[["ROWID_", *affectations]].copy()
    return _ecrire_journal({"action": "modification", "table": table, "description": description,
                            "date": dt.datetime.now(), "where": where, "set": set_lignes,
                            "anciennes_valeurs": anciennes, "apercu": avant.head(20), "annule": False})


# ============================================================================ journal
def lire_journal() -> list[dict]:
    if not JOURNAL.exists():
        return []
    entrees = []
    for f in sorted(JOURNAL.glob("*.pkl"), reverse=True):
        with open(f, "rb") as fh:
            entrees.append(pickle.load(fh))
    return entrees


def annuler(nom_fichier: str, progression=None) -> int:
    """Annule une écriture : supprime les lignes insérées, ou remet les anciennes valeurs. Renvoie le nb de lignes."""
    fichier = JOURNAL / nom_fichier
    with open(fichier, "rb") as fh:
        entree = pickle.load(fh)
    if entree["annule"]:
        raise ValueError("Cette opération a déjà été annulée.")
    table = entree["table"]
    with oracle.connect() as conn:
        try:
            with conn.cursor() as cur:
                if entree["action"] == "insertion":
                    _executer_par_paquets(cur, f"DELETE FROM {nom_complet(table)} WHERE ROWID = CHARTOROWID(:1)",
                                          [[r] for r in entree["rowids"]], progression, "Suppression")
                    n = len(entree["rowids"])
                else:
                    anc = entree["anciennes_valeurs"]
                    cols = [c for c in anc.columns if c != "ROWID_"]
                    sql = (f"UPDATE {nom_complet(table)} SET "
                           + ", ".join(f"{c} = :{i + 1}" for i, c in enumerate(cols))
                           + f" WHERE ROWID = CHARTOROWID(:{len(cols) + 1})")
                    lignes = [[_python(v) for v in r[cols]] + [r["ROWID_"]] for _, r in anc.iterrows()]
                    _executer_par_paquets(cur, sql, lignes, progression, "Remise des anciennes valeurs")
                    n = len(lignes)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    entree["annule"] = True
    entree["date_annulation"] = dt.datetime.now()
    with open(fichier, "wb") as fh:
        pickle.dump(entree, fh)
    _vider_cache()
    return n

