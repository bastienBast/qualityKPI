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
