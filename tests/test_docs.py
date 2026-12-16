"""La documentation suit le code : chaque fonction exportée et chaque KPI doivent être documentés."""
import re
from pathlib import Path

import qualikpi
from qualikpi import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
REFERENCE = (ROOT / "docs" / "REFERENCE.md").read_text(encoding="utf-8")
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def _mentioned(name: str, text: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text) is not None


def test_every_export_is_in_readme():
    missing = [n for n in qualikpi.__all__ if not _mentioned(n, README)]
    assert not missing, f"À documenter dans le README : {missing}"


def test_every_kpi_is_in_readme_catalogue():
    missing = [n for n in REGISTRY if f"| `{n}` |" not in README]
    assert not missing, f"À ajouter au catalogue du README : {missing}"


def test_reference_covers_every_kpi():
    missing = [n for n in REGISTRY if not _mentioned(n, REFERENCE)]
    assert not missing, f"Relancer python tools/gen_reference.py (KPI absents : {missing})"


def test_version_is_in_changelog():
    assert f"## {qualikpi.__version__}" in CHANGELOG, "Ajouter la version courante au CHANGELOG.md"
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{qualikpi.__version__}"' in pyproject, "Versions pyproject / __init__ différentes"
