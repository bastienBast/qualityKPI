"""Rejouer le run d'alerte à une date passée et comparer avec ce qui a été écrit en base ce jour-là.

    run_alert --rejouer 15/12/2026                                 # v1, comparé à la production (v1)
    run_alert --rejouer 15/12/2026 --sortie rejeu/                 # + les tables en CSV (pour Excel)
    run_alert --version v2 --rejouer 01/12/2026,08/12/2026,15/12/2026   # v2 comparée à la production

Le rejeu voit la base « telle qu'elle était » ce jour-là (voir :class:`~qualikpi.alerting.sources.SourceAuJour`) :
retours déjà chargés à cette date, alertes déjà levées avant cette date, ALERT_DATE = ce jour.
Plusieurs dates : rejouées dans l'ordre ; les alertes d'une date rejouée comptent comme « déjà levées » pour
les suivantes (comme le ferait le run hebdo).

Comparaison
- même version des deux côtés : alerte par alerte, valeurs comprises ;
- v2 rejouée contre la production v1 : même maille (CAI × zone × groupe de dommage × vie) ; on compare
  **qui** est en alerte (les valeurs ne se comparent pas : DELTA_N en retours d'un côté, en écarts-types de
  l'autre) et l'on montre quels algorithmes v2 ont déclenché (RULES_TRIGGERED).
"""
from __future__ import annotations

import pathlib

import pandas as pd

from .run import calculer_alertes
from .sources import SourceAuJour

VALEURS = {"v1": ["DELTA_N", "CS", "RETURN_NB", "QLZ_PERCENTAGE"],
           "v2": ["NB_RULES", "DELTA_N", "Z_6Q", "CS", "CUSUM", "EMERGENCE", "FUNNEL", "PROJECTION",
                  "PROJECTION_USINE", "COHORTE", "COHORTE_PART",
                  "RETURN_NB", "QLZ_PERCENTAGE"]}
TEXTES = {"v1": [], "v2": ["RULES_TRIGGERED"]}
CLES = {"v1": ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"],
        "v2": ["CAI", "GEOGRAPHIC_AREA_C", "PLANT_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE"]}
DETAIL = {"v1": ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "FAMILY_AGE", "DELTA_N"],
          "v2": ["CAI", "GEOGRAPHIC_AREA_C", "RD_DAMAGE_GROUP_C", "LIFE_TYPE", "FAMILY_AGE", "DELTA_N"]}


def lire_jour(jour) -> pd.Timestamp:
    """'15/12/2026', '2026-12-15' ou une date -> Timestamp du jour."""
    if isinstance(jour, str) and "/" in jour:
        return pd.to_datetime(jour.strip(), dayfirst=True).normalize()
    return pd.Timestamp(jour).normalize()


def lire_jours(jours) -> list[pd.Timestamp]:
    """'01/12/2026,08/12/2026' ou une liste -> dates triées."""
    if isinstance(jours, str):
        jours = [j for j in jours.split(",") if j.strip()]
    elif not isinstance(jours, (list, tuple)):
        jours = [jours]
    return sorted(lire_jour(j) for j in jours)


def rejouer(source, jour, version: str = "v1", defauts: dict | None = None,
            alertes_anterieures: dict | None = None) -> tuple:
    """Recalcule les alertes comme si le run avait eu lieu ``jour``.

    Renvoie ce que renvoie :func:`~qualikpi.alerting.run.calculer_alertes` : (détail, tableau) en v1,
    (détail, synthèse, une ligne par algorithme) en v2.
    """
    jour = lire_jour(jour)
    print(f"# Rejeu du run d'alerte {version} au {jour:%d/%m/%Y}")
    return calculer_alertes(SourceAuJour(source, jour, alertes_anterieures), date_alerte=f"{jour:%d/%m/%Y}",
                            version=version, defauts=defauts)


def _normaliser(df: pd.DataFrame, colonnes: list[str], valeurs: list[str]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame({c: pd.Series(dtype="float" if c in valeurs else "string") for c in colonnes})
    d = df.copy()
    d.columns = [str(c).upper() for c in d.columns]
    d = d.reindex(columns=colonnes)
    for c in colonnes:
        if c in valeurs:
            d[c] = pd.to_numeric(d[c], errors="coerce").astype(float).round(4)
        else:
            d[c] = d[c].astype("string").str.strip()
    return d


def comparer(base_detail: pd.DataFrame, base_tableau: pd.DataFrame, rejeu_detail: pd.DataFrame,
             rejeu_tableau: pd.DataFrame, version_base: str = "v1", version_rejeu: str = "v1"
             ) -> dict[str, pd.DataFrame]:
    """Compare ce qui est en base et le rejeu.

    Renvoie un dict de tables :
    - ``tableau`` : une ligne par alerte, colonne ``ECART`` : « identique », « valeurs différentes »,
      « seulement en base », « seulement au rejeu » (v2 contre v1 : « les deux » au lieu de identique /
      valeurs différentes) ; valeurs ``*_BASE`` et ``*_REJEU`` côte à côte ;
    - ``detail_seulement_base`` / ``detail_seulement_rejeu`` : lignes du détail Delta N d'un seul côté
      (même version seulement).
    """
    croise = version_base != version_rejeu
    cles = CLES["v1"] if croise else CLES[version_base]
    if croise and "v2" in (version_base, version_rejeu):       # alertes v2 par usine : une ligne par usine
        cles = cles + ["PLANT_C"]
    valeurs = [] if croise else VALEURS[version_base]
    textes = [] if croise else TEXTES[version_base]
    b = _normaliser(base_tableau, cles + valeurs + textes, valeurs)
    r = _normaliser(rejeu_tableau, cles + valeurs + textes, valeurs)
    b[cles], r[cles] = b[cles].fillna(""), r[cles].fillna("")
    if croise and version_rejeu == "v2":        # quels algorithmes v2 ont déclenché
        r["RULES_TRIGGERED_REJEU"] = _normaliser(rejeu_tableau, cles + ["RULES_TRIGGERED"], [])["RULES_TRIGGERED"]
    if croise and version_base == "v1":         # quels algorithmes v1 avaient levé l'alerte
        vb = _normaliser(base_tableau, cles + ["DELTA_N", "CS"], ["DELTA_N", "CS"])
        b["RULES_BASE"] = [" + ".join(n for n, v in (("DELTA_N", dn), ("CSBO", cs)) if pd.notna(v) and v != 0) or None
                           for dn, cs in zip(vb["DELTA_N"], vb["CS"])]
    b, r = b.drop_duplicates(cles), r.drop_duplicates(cles)
    t = b.merge(r, on=cles, how="outer", suffixes=("_BASE", "_REJEU"), indicator=True)
    egaux = pd.Series(True, index=t.index)
    for v in valeurs + textes:
        a, c = t[f"{v}_BASE"], t[f"{v}_REJEU"]
        egaux &= ((a == c) | (a.isna() & c.isna())).fillna(False)
    t["ECART"] = "les deux" if croise else "valeurs différentes"
    if not croise:
        t.loc[egaux, "ECART"] = "identique"
    t.loc[t["_merge"] == "left_only", "ECART"] = "seulement en base"
    t.loc[t["_merge"] == "right_only", "ECART"] = "seulement au rejeu"
    t = t.drop(columns="_merge").sort_values(["ECART"] + cles).reset_index(drop=True)

    vide = pd.DataFrame()
    if croise:
        return {"tableau": t, "detail_seulement_base": vide, "detail_seulement_rejeu": vide}
    col = DETAIL[version_base]
    db = _normaliser(base_detail, col, ["DELTA_N"])
    dr = _normaliser(rejeu_detail, col, ["DELTA_N"])
    # comparaison « multiensemble » : une même ligne peut exister plusieurs fois (types de vie en v1)
    db["_n"] = db.groupby(col, dropna=False).cumcount()
    dr["_n"] = dr.groupby(col, dropna=False).cumcount()
    m = db.merge(dr, on=col + ["_n"], how="outer", indicator=True)
    return {"tableau": t,
            "detail_seulement_base": m[m["_merge"] == "left_only"][col].reset_index(drop=True),
            "detail_seulement_rejeu": m[m["_merge"] == "right_only"][col].reset_index(drop=True)}


def resume(ecarts: dict[str, pd.DataFrame]) -> str:
    t = ecarts["tableau"]
    compte = t["ECART"].value_counts()
    statuts = [k for k in ("identique", "les deux", "valeurs différentes", "seulement en base", "seulement au rejeu")
               if k in compte.index or k in ("seulement en base", "seulement au rejeu")]
    lignes = [f"Tableau des alertes : {len(t)} alerte(s) — " + ", ".join(f"{compte.get(k, 0)} {k}" for k in statuts)]
    if not ecarts["detail_seulement_base"].empty or not ecarts["detail_seulement_rejeu"].empty:
        lignes.append(f"Détail Delta N : {len(ecarts['detail_seulement_base'])} ligne(s) seulement en base, "
                      f"{len(ecarts['detail_seulement_rejeu'])} seulement au rejeu")
    autres = compte.drop(["identique", "les deux"], errors="ignore").sum()
    identique = autres == 0 and ecarts["detail_seulement_base"].empty and ecarts["detail_seulement_rejeu"].empty
    lignes.append("=> IDENTIQUE à la base" if identique else "=> DIFFÉRENCES (voir le détail)")
    return "\n".join(lignes)


class SansHistorique:
    """Une source dont les alertes déjà levées sont vides : chaque run part de zéro (comparaison à égalité)."""

    def __init__(self, source):
        self._source = source

    def __getattr__(self, nom):
        return getattr(self._source, nom)

    def tableau_alertes(self, version: str = "v1") -> pd.DataFrame:
        return pd.DataFrame()


def rejouer_et_comparer(source, jours, sortie=None, version: str = "v1", version_base: str = "v1",
                        defauts: dict | None = None, sans_historique: bool = False) -> dict:
    """Rejeu à une ou plusieurs dates + comparaison avec les alertes de ``version_base`` ces jours-là.

    ``version_base`` : « v1 » / « v2 » = alertes écrites en base ; « v1-recalcul » = la v1 recalculée le même
    jour (quand la base n'a rien ce jour-là, ou pour comparer à calcul égal).
    ``sans_historique`` : aucune version ne tient compte des alertes déjà levées dans le mois (comparaison des
    algorithmes seuls).
    Rien n'est écrit en base. Renvoie {jour: {detail, tableau, tableau (écarts)…}} et, avec ``sortie``, écrit
    les tables en CSV (une série par jour + ``synthese.csv``).
    """
    if sans_historique:
        source = SansHistorique(source)
    recalcul = version_base == "v1-recalcul"
    version_base = "v1" if recalcul else version_base
    resultats, synthese = {}, []
    anterieures = {version: pd.DataFrame(), "base": pd.DataFrame()}
    for jour in lire_jours(jours):
        resultat = rejouer(source, jour, version, defauts, None if sans_historique else
                           {version: anterieures[version]})
        detail, tableau = resultat[0], resultat[1]
        # alertes « déjà levées » pour les semaines suivantes : v1 le tableau, v2 les lignes par algorithme
        deja = resultat[2] if len(resultat) > 2 else tableau
        anterieures[version] = pd.concat([anterieures[version], deja], ignore_index=True)
        if recalcul:
            base_detail, base_tableau = rejouer(source, jour, "v1", None, None if sans_historique else
                                                {"v1": anterieures["base"]})
            anterieures["base"] = pd.concat([anterieures["base"], base_tableau], ignore_index=True)
        else:
            base_detail, base_tableau = source.alertes_ecrites(jour, version_base)
        ecarts = comparer(base_detail, base_tableau, detail, tableau, version_base, version)
        print(f"\n# Comparaison avec {'la v1 recalculée' if recalcul else 'la base ' + version_base} "
              f"(alertes du {jour:%d/%m/%Y})" + (" — sans historique" if sans_historique else ""))
        print(resume(ecarts))
        differences = ecarts["tableau"][~ecarts["tableau"]["ECART"].isin(["identique", "les deux"])]
        if not differences.empty:
            print(differences.to_string(index=False))
        compte = ecarts["tableau"]["ECART"].value_counts()
        synthese.append({"JOUR": f"{jour:%d/%m/%Y}", "ALERTES_BASE": int(len(base_tableau)),
                         "ALERTES_REJEU": int(len(tableau)), **{k.upper().replace(" ", "_"): int(v)
                                                                  for k, v in compte.items()}})
        resultats[jour] = {"detail": detail, "tableau": tableau,
                           **({"regles": resultat[2]} if len(resultat) > 2 else {}), "base_detail": base_detail,
                           "base_tableau": base_tableau, **{f"ecarts_{k}": v for k, v in ecarts.items()}}
        if sortie:
            dossier = pathlib.Path(sortie)
            dossier.mkdir(parents=True, exist_ok=True)
            for nom, df in resultats[jour].items():
                df.to_csv(dossier / f"{nom}_{jour:%Y%m%d}.csv", index=False, sep=";", encoding="utf-8-sig")
    synthese = pd.DataFrame(synthese).fillna(0)
    if len(synthese) > 1:
        print("\n# Synthèse\n" + synthese.to_string(index=False))
    if sortie:
        synthese.to_csv(pathlib.Path(sortie) / "synthese.csv", index=False, sep=";", encoding="utf-8-sig")
        print(f"Tables écrites dans {pathlib.Path(sortie).resolve()}")
    resultats["synthese"] = synthese
    return resultats
