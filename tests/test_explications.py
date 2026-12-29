"""Chaque KPI du catalogue a son explication en clair."""
from qualikpi.explications import EXPLICATIONS, explication
from qualikpi.registry import REGISTRY


def test_chaque_kpi_a_une_explication():
    manquants = sorted(set(REGISTRY) - set(EXPLICATIONS))
    assert not manquants, f"KPI sans explication : {manquants}"
    assert not set(EXPLICATIONS) - set(REGISTRY), "explication d'un KPI qui n'existe pas"
    for nom in REGISTRY:
        texte = explication(nom)
        assert texte.startswith("**À quoi ça sert**") and "**Calcul**" in texte
        assert len(texte) < 1600, f"{nom} : explication trop longue"
    assert explication("inconnu") == ""


def test_guide_tev_bayes():
    from qualikpi.explications import GUIDES, guide
    assert not set(GUIDES) - set(REGISTRY)
    texte = guide("tev_bayes")
    params = REGISTRY["tev_bayes"].params
    for p in ("by", "target", "levels", "law_level", "min_returns", "recul_min", "precision_max", "horizon",
              "exposure", "method"):
        assert p in params and f"`{p}`" in texte, p
    assert guide("inconnu") == ""
