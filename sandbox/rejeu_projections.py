"""Rejeu des projections sur de vraies données : quelle méthode aurait le mieux prévu la réalité ?

Depuis le dossier sandbox (mêmes requêtes et même cache que le banc d'essai, PARAMS de donnees_sql.py) :

    python rejeu_projections.py                                   # périmètre entier, horizon 12 trimestres
    python rejeu_projections.py --by CAI --max-groupes 30         # CAI par CAI (les 30 qui ont le plus de retours)
    python rejeu_projections.py --by CAI --bayes-levels SCULPTURE_L,CLUSTER_CODE   # bayésien avec cascade
    python rejeu_projections.py --coupures 2022Q4,2023Q2,2023Q4 --horizon 8
    python rejeu_projections.py --by CAI --comparer-intervalles      # intervalle bayésien actuel et ancien
    python rejeu_projections.py --exemple                         # données de test (vérifie que ça tourne)

Lecture seule : rien n'est écrit en base. Résultats (synthèse, détail, notes) dans sandbox/rejeu_projections/,
ignoré par git : ces fichiers contiennent des données internes et ne doivent pas aller sur GitHub.
Il faut un long historique : au moins « horizon » trimestres après la coupure la plus ancienne.

Dans Dataiku, même calcul dans une recette Python :

    from qualikpi import QualityKPI
    from qualikpi.rejeu_projections import rejouer_projections
    q = QualityKPI(returns=..., production=..., mapping=ROLES)
    rj = rejouer_projections(q, by="CAI", max_groupes=30, horizon=12)
    # rj["synthese"] et rj["detail"] -> datasets de sortie
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time

import pandas as pd

ICI = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent))
sys.path.insert(0, str(ICI))

from qualikpi import QualityKPI  # noqa: E402
from qualikpi.rejeu_projections import METHODES, METHODES_OPTION, rejouer_projections  # noqa: E402
from qualikpi.suivi import suivi  # noqa: E402

SORTIE = ICI / "rejeu_projections"


def _liste(texte: str | None) -> list[str] | None:
    return [t.strip() for t in texte.split(",") if t.strip()] if texte else None


def main(argv=None) -> dict:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--horizon", type=int, default=12, help="trimestres de vie projetés (défaut 12)")
    p.add_argument("--coupures", help="trimestres de coupure, ex. 2022Q4,2023Q2 (défaut : automatiques)")
    p.add_argument("--by", help="rejeu groupe par groupe, ex. CAI (défaut : périmètre entier)")
    p.add_argument("--max-groupes", type=int, default=30)
    p.add_argument("--groupes", help="groupes à rejouer, ex. 753125,780123 (défaut : ceux qui ont le plus de retours)")
    p.add_argument("--exposure", default="production", choices=["production", "sales"])
    p.add_argument("--methodes", help=f"parmi {', '.join(METHODES + METHODES_OPTION)} (défaut : "
                                      f"{', '.join(METHODES)}) ; guillemets autour des noms avec espaces")
    p.add_argument("--comparer-intervalles", action="store_true",
                   help="ajoute « bayes (intervalle moyenne) » : l'ancien intervalle bayésien, pour comparer")
    p.add_argument("--bayes-levels", help="avec --by : cascade du bayésien sur toutes les données, ex. SCULPTURE_L")
    p.add_argument("--exemple", action="store_true", help="données de test de qualikpi au lieu de la base")
    a = p.parse_args(argv)

    if a.exemple:
        from qualikpi.datasets import make_synthetic

        q = QualityKPI(**make_synthetic(seed=0))
    else:
        import donnees_sql

        tables, mapping, _ = donnees_sql.charger()
        q = QualityKPI(**tables, mapping=mapping)

    debut = time.monotonic()

    def avancement(fait, total, texte):
        print(f"\r{int(fait)}/{total} {texte[:70]:<70} {time.monotonic() - debut:5.0f} s", end="", flush=True)

    with suivi(avancement):
        rj = rejouer_projections(q, coupures=_liste(a.coupures), horizon=a.horizon, exposure=a.exposure,
                                 by=a.by, groupes=_liste(a.groupes), max_groupes=a.max_groupes,
                                 methodes=tuple((_liste(a.methodes) or list(METHODES))
                                                + (list(METHODES_OPTION) if a.comparer_intervalles else [])),
                                 bayes_levels=_liste(a.bayes_levels))
    print()
    for n in rj["notes"][:15]:
        print("•", n)
    if len(rj["notes"]) > 15:
        print(f"• … {len(rj['notes']) - 15} autre(s) note(s) dans notes.txt")
    if rj["synthese"].empty:
        print("Aucune cohorte jugée : il faut, pour au moins un groupe, des volumes et assez d'historique "
              f"(au moins {a.horizon} trimestres après la coupure la plus ancienne). Voir les notes ; essayer "
              "--horizon 8, ou --coupures plus anciennes.")
    else:
        with pd.option_context("display.width", 200, "display.max_columns", 20, "display.max_rows", 200):
            for base, titre in (("toutes", "Chaque méthode sur les cohortes qu'elle a projetées"),
                                ("communes", "Cohortes communes (projetées par toutes les méthodes de la maille) : "
                                             "la comparaison équitable")):
                t = rj["synthese"][rj["synthese"]["base"] == base].drop(columns="base")
                print(f"\n== {titre} ==")
                print(t.to_string(index=False) if len(t) else "(aucune)")

    SORTIE.mkdir(exist_ok=True)
    marque = time.strftime("%Y%m%d_%H%M")
    rj["synthese"].to_csv(SORTIE / f"synthese_{marque}.csv", sep=";", index=False, encoding="utf-8-sig")
    rj["detail"].to_csv(SORTIE / f"detail_{marque}.csv", sep=";", index=False, encoding="utf-8-sig")
    (SORTIE / f"notes_{marque}.txt").write_text("\n".join(rj["notes"]), encoding="utf-8")
    print(f"\nRésultats : {SORTIE} (synthese_{marque}.csv, detail_{marque}.csv, notes_{marque}.txt)")
    return rj


if __name__ == "__main__":
    main()
