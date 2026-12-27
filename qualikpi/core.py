"""Façade orientée objet : on charge les tables une fois, on appelle les KPI par leur nom."""
from __future__ import annotations

import inspect

import pandas as pd

from .registry import REGISTRY, get_kpi, list_kpis
from .result import KPIResult
from .schema import TABLES, ColumnMapping


class QualityKPI:
    """Point d'entrée principal.

    >>> q = QualityKPI(returns=df_retours, production=df_prod, mapping={"returns": {"return_date": "DATE_RETOUR"}})
    >>> q.ppm(by="family", parent=None).plot()
    >>> q.compute("latent_exposure", level=["site", "machine"]).to_frame()
    >>> q.dashboard()            # tous les KPI calculables avec les tables fournies

    Avec un mapping, on travaille avec ses propres noms de colonnes : ``mapping={"returns": {"reference": "CAI"}}``
    puis ``q.law_l(by="CAI")`` ; les résultats affichent ``CAI`` (voir :mod:`qualikpi.noms`). ``q.tables`` garde
    les noms internes (canoniques), utilisés par les fonctions de :mod:`qualikpi.presentation`.
    """

    def __init__(self, returns: pd.DataFrame | None = None, production: pd.DataFrame | None = None,
                 sales: pd.DataFrame | None = None, actions: pd.DataFrame | None = None,
                 deployments: pd.DataFrame | None = None, alerts: pd.DataFrame | None = None,
                 cgl_production: pd.DataFrame | None = None, cgl_components: pd.DataFrame | None = None,
                 mapping: ColumnMapping | dict | None = None, validate: bool = True):
        self.mapping = mapping if isinstance(mapping, ColumnMapping) else ColumnMapping.from_dict(mapping)
        raw = dict(returns=returns, production=production, sales=sales, actions=actions,
                   deployments=deployments, alerts=alerts, cgl_production=cgl_production,
                   cgl_components=cgl_components)
        self.tables: dict[str, pd.DataFrame] = {
            name: self.mapping.apply(name, df, validate=validate) for name, df in raw.items() if df is not None
        }
        self.defaults: dict[str, dict] = {}

    # ----------------------------------------------------------------- introspection
    @property
    def available(self) -> list[str]:
        """KPI calculables avec les tables fournies."""
        return [n for n, s in REGISTRY.items() if all(t in self.tables for t in s.requires)]

    @staticmethod
    def catalog(as_frame: bool = True):
        return list_kpis(as_frame)

    def set_defaults(self, kpi_name: str, **params) -> "QualityKPI":
        """Paramètres par défaut d'un KPI (ex. niveaux de traçabilité propres à ton usine)."""
        self.defaults.setdefault(kpi_name, {}).update(params)
        return self

    # ----------------------------------------------------------------- calcul
    def compute(self, name: str, **params) -> KPIResult:
        spec = get_kpi(name)
        missing = [t for t in spec.requires if t not in self.tables]
        if missing:
            raise ValueError(f"KPI '{name}' : tables manquantes {missing}. Fournies : {list(self.tables)}")
        sig = inspect.signature(spec.func).parameters
        args = {t: self.tables[t] for t in (*spec.requires, *spec.optional) if t in self.tables and t in sig}
        from .noms import traduire_params, traduire_resultat

        merged = {**self.defaults.get(name, {}), **params}
        unknown = [p for p in merged if p not in sig]
        if unknown:
            raise TypeError(f"KPI '{name}' : paramètres inconnus {unknown}. Acceptés : "
                            f"{[p for p in sig if p not in TABLES]}")
        noms = self.mapping.noms_utilisateur()
        try:
            res = spec.func(**args, **traduire_params(merged, self.mapping.noms_canoniques()))
        except (ValueError, KeyError, TypeError) as exc:
            if not noms:
                raise
            from .noms import _motif, _traduire_texte, noms_affiches

            na = noms_affiches(noms)
            texte = exc.args[0] if exc.args and isinstance(exc.args[0], str) else str(exc)
            raise type(exc)(_traduire_texte(texte, na, _motif(na))) from exc
        return traduire_resultat(res, noms)

    def __getattr__(self, item: str):
        if item in REGISTRY:
            return lambda **params: self.compute(item, **params)
        raise AttributeError(item)

    def __dir__(self):
        return sorted(set(super().__dir__()) | set(REGISTRY))

    def dashboard(self, names: list[str] | None = None, params: dict[str, dict] | None = None,
                  raise_errors: bool = False) -> dict[str, KPIResult | Exception]:
        """Calcule plusieurs KPI d'un coup. Les erreurs sont capturées (sauf raise_errors=True)."""
        out = {}
        for n in names or self.available:
            try:
                out[n] = self.compute(n, **(params or {}).get(n, {}))
            except Exception as e:  # noqa: BLE001
                if raise_errors:
                    raise
                out[n] = e
        return out

    def summary(self, names: list[str] | None = None, params: dict[str, dict] | None = None) -> pd.DataFrame:
        """Tableau des valeurs clés (une ligne par KPI)."""
        rows = []
        for n, res in self.dashboard(names, params).items():
            if isinstance(res, KPIResult):
                rows.append({"kpi": n, "label": res.label, "value": res.value, "unit": res.unit,
                             "warnings": " / ".join(res.warnings), "error": ""})
            else:
                rows.append({"kpi": n, "label": REGISTRY[n].label, "value": None, "unit": "",
                             "warnings": "", "error": f"{type(res).__name__}: {res}"})
        return pd.DataFrame(rows)
