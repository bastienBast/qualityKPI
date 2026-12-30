"""Premier modèle sur les observations : entraînement découpé dans le temps, mesures, importance, SHAP.

En attendant la base d'actions, :func:`cible_hausse_iqle` donne une cible provisoire (l'IQLE du périmètre aura
augmenté d'au moins 50 % dans 6 mois) : toute la chaîne tourne (modèle, importance, SHAP, rapport) et répond déjà à
« qu'est-ce qui annonce une hausse des retours ? ». Avec les actions, seule la cible change (``ajouter_etiquette``).

Moteurs : ``"sklearn"`` (défaut, HistGradientBoosting, toujours disponible) ou ``"lightgbm"`` (si installé).
SHAP : contributions natives de LightGBM, sinon le paquet ``shap`` s'il est installé, sinon seulement l'importance
par permutation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .exploration import _auc, variables


def cible_hausse_iqle(obs: pd.DataFrame, maille, horizon: int = 6, hausse: float = 0.5, min_retours: int = 10,
                      nom: str = "hausse_iqle") -> tuple[pd.DataFrame, list[str]]:
    """Cible provisoire : 1 si l'IQLE du périmètre, ``horizon`` mois plus tard, dépasse de ``hausse`` (0,5 = 50 %)
    son IQLE à la date de l'observation. Vide : moins de ``min_retours`` retours sur 12 mois (taux trop instable),
    ou date + horizon après la dernière date d'observation (pas encore connu). Un périmètre qui n'a plus
    d'observation à + horizon (moins de 3 retours) n'a pas augmenté : 0."""
    maille = list(maille)
    futur = obs[maille + ["mois", "iqle"]].copy()
    futur["mois"] = futur["mois"] - horizon
    out = obs.merge(futur.rename(columns={"iqle": "_iqle_futur"}), on=maille + ["mois"], how="left")
    etiq = (out["_iqle_futur"].fillna(0) >= (1 + hausse) * out["iqle"]).astype(float)
    etiq[out["iqle"].isna() | (out["ret_12m"] < min_retours)] = np.nan
    etiq[out["mois"] + horizon > obs["mois"].max()] = np.nan
    out[nom] = etiq.to_numpy()
    out = out.drop(columns="_iqle_futur")
    n1, n0 = int(np.nansum(etiq)), int((etiq == 0).sum())
    notes = [f"Cible provisoire « IQLE +{hausse:.0%} dans {horizon} mois » ({min_retours} retours sur 12 mois au "
             f"moins) : {n1} positives, {n0} négatives ({n1 / max(n1 + n0, 1):.1%})."]
    return out, notes


def _matrice(obs: pd.DataFrame, cols: list, codes: dict | None = None, moteur: str = "sklearn"):
    """Variables du modèle : nombres tels quels ; catégories en codes (sklearn) ou en catégories (LightGBM)."""
    X = pd.DataFrame(index=obs.index)
    codes = {} if codes is None else codes
    for c in cols:
        s = obs[c]
        if pd.api.types.is_numeric_dtype(s):
            X[c] = s.astype("float32")
            continue
        s = s.astype("string").fillna("(vide)")
        if c not in codes:
            codes[c] = {v: i for i, v in enumerate(s.value_counts().index)}
        if moteur == "lightgbm":
            X[c] = pd.Categorical(s.where(s.isin(codes[c])), categories=list(codes[c]))
        else:
            X[c] = s.map(codes[c]).astype("float32")
    return X, codes


def entrainer(obs: pd.DataFrame, cible: str, maille, moteur: str = "sklearn", part_test: float = 0.25,
              ecart: int = 6, max_lignes: int = 400_000, n_shap: int = 3000, seed: int = 0, exclure=()) -> dict:
    """Entraîne un classifieur sur les observations étiquetées, découpé **dans le temps** : test sur les derniers
    ``part_test`` des mois, apprentissage sur les mois d'avant moins ``ecart`` mois (l'étiquette d'un mois regarde
    les mois qui suivent : sans cet écart, l'apprentissage verrait l'avenir du test).

    ``exclure`` : variables écartées du modèle, noms ou préfixes terminés par ``*`` (ex. ``["vol_12m", "fix_*"]``).
    Les volumes absolus et les attributs fixes permettent au modèle de **reconnaître** un périmètre (« ce CAI a déjà
    eu des actions ») plutôt que d'apprendre ce qui annonce une dérive : les écarter dit si le modèle tient sans.

    Renvoie ``{"modele", "mesures", "par_mois", "importance", "shap", "test", "variables", "notes"}``.
    """
    maille = list(maille)
    d = obs[obs[cible].notna()].copy()
    if d[cible].nunique() < 2:
        raise ValueError(f"{cible} : une seule classe, rien à apprendre.")
    exclues = {c for c in d.columns if c.endswith("_dans_mois")} | {cible}
    def ecartee(c):
        return any(c == e or (e.endswith("*") and c.startswith(e[:-1])) for e in exclure)
    cols = [c for c in variables(d, maille, cible) if c not in exclues and not ecartee(c) and d[c].notna().any()]
    mois = np.sort(d["mois"].unique())
    coupure = mois[int(len(mois) * (1 - part_test))]
    app, test = d[d["mois"] <= coupure - ecart], d[d["mois"] > coupure]
    notes = [f"Apprentissage : jusqu'à {int(coupure - ecart) // 12}-{int(coupure - ecart) % 12 + 1:02d} "
             f"({len(app):,} lignes) ; test : après {int(coupure) // 12}-{int(coupure) % 12 + 1:02d} "
             f"({len(test):,} lignes) ; {len(cols)} variables ; moteur {moteur}.".replace(",", " ")]
    if app[cible].nunique() < 2 or test[cible].nunique() < 2:
        raise ValueError("Pas assez de positifs dans l'apprentissage ou le test : allonger l'historique ou "
                         "changer de cible.")
    if len(app) > max_lignes:                       # échantillon : tous les positifs, une partie des négatifs
        pos = app[app[cible] == 1]
        neg = app[app[cible] == 0].sample(max(max_lignes - len(pos), 1), random_state=seed)
        app = pd.concat([pos, neg])
        notes.append(f"Apprentissage échantillonné à {len(app):,} lignes (tous les positifs).".replace(",", " "))
    Xa, codes = _matrice(app, cols, moteur=moteur)
    Xt, _ = _matrice(test, cols, codes, moteur)
    ya, yt = app[cible].to_numpy(int), test[cible].to_numpy(int)

    try:
        import sklearn  # noqa: F401 - métriques et importance, quel que soit le moteur
    except ImportError as exc:
        raise ImportError("entrainer : scikit-learn est nécessaire (pip install qualikpi[ml]).") from exc
    if moteur == "lightgbm":
        import lightgbm as lgb

        m = lgb.LGBMClassifier(n_estimators=400, learning_rate=0.05, num_leaves=31, min_child_samples=30,
                               subsample=0.8, subsample_freq=1, colsample_bytree=0.8, is_unbalance=True,
                               random_state=seed, verbose=-1)
        m.fit(Xa, ya)
    else:
        from sklearn.ensemble import HistGradientBoostingClassifier

        # pas d'arrêt précoce : sa validation, tirée au hasard, mélange les dates et n'a que peu de positifs
        m = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=40,
                                           l2_regularization=1.0, class_weight="balanced", early_stopping=False,
                                           random_state=seed)
        m.fit(Xa, ya)
    p = m.predict_proba(Xt)[:, 1]

    # ---- mesures sur le test
    from sklearn.metrics import average_precision_score, precision_recall_curve

    base = float(yt.mean())
    mesures = {"auc": _auc(p, yt.astype(float)), "pr_auc": float(average_precision_score(yt, p)),
               "taux_positifs_test": base, "lignes_test": int(len(yt)), "positifs_test": int(yt.sum())}
    ordre = np.argsort(-p)
    for k in (0.01, 0.05, 0.10):
        n = max(int(len(p) * k), 1)
        prec = float(yt[ordre[:n]].mean())
        mesures[f"precision_top_{int(k * 100)}pct"] = prec
        mesures[f"lift_top_{int(k * 100)}pct"] = prec / base if base else np.nan
        mesures[f"rappel_top_{int(k * 100)}pct"] = float(yt[ordre[:n]].sum() / max(yt.sum(), 1))
    prec_c, rap_c, _ = precision_recall_curve(yt, p)
    mesures["courbe_pr"] = {"precision": prec_c[::max(len(prec_c) // 300, 1)].tolist(),
                            "rappel": rap_c[::max(len(rap_c) // 300, 1)].tolist()}
    par_mois = pd.DataFrame([{"mois": int(mm), "auc": _auc(p[i], yt[i].astype(float)), "positifs": int(yt[i].sum()),
                              "lignes": len(i)} for mm, i in test.groupby("mois").indices.items()])

    # ---- importance par permutation (perte d'AUC quand on mélange la variable), sur un échantillon du test
    from sklearn.inspection import permutation_importance

    ech = np.random.default_rng(seed).choice(len(Xt), min(len(Xt), 20_000), replace=False)
    Xp = Xt.iloc[ech]
    if moteur == "lightgbm":                        # permutation_importance ne gère pas les catégories pandas
        Xp = Xp.apply(lambda s: s.cat.codes.astype("float32") if isinstance(s.dtype, pd.CategoricalDtype) else s)

        class _Codes:
            def __init__(self, m):
                self.m = m

            def fit(self):
                return self

            def predict_proba(self, X):
                Xc = X.copy()
                for c, mp in codes.items():
                    Xc[c] = pd.Categorical.from_codes(Xc[c].fillna(-1).astype(int).clip(-1, len(mp) - 1),
                                                      categories=list(mp))
                return self.m.predict_proba(Xc)
        estim = _Codes(m)
    else:
        estim = m
    imp = permutation_importance(estim, Xp, yt[ech], scoring=lambda e, X, y: _auc(e.predict_proba(X)[:, 1],
                                                                                y.astype(float)),
                                 n_repeats=3, random_state=seed)
    importance = pd.DataFrame({"variable": cols, "perte_auc": imp.importances_mean,
                               "ecart_type": imp.importances_std}).sort_values("perte_auc", ascending=False)
    importance["famille"] = importance["variable"].str.split("_").str[0]

    # ---- SHAP (contribution de chaque variable à chaque prédiction, en log-odds)
    shap_res = None
    ech_s = np.random.default_rng(seed + 1).choice(len(Xt), min(len(Xt), n_shap), replace=False)
    Xs = Xt.iloc[ech_s]
    try:
        if moteur == "lightgbm":
            contrib = m.booster_.predict(Xs, pred_contrib=True)
            valeurs, base_shap = contrib[:, :-1], float(contrib[0, -1])
        else:
            import shap

            ex = shap.TreeExplainer(m)
            valeurs = np.asarray(ex.shap_values(Xs))
            valeurs = valeurs[..., 1] if valeurs.ndim == 3 else valeurs
            base_shap = float(np.ravel(ex.expected_value)[-1])
        x_num = Xs.apply(lambda s: s.cat.codes.astype("float32") if isinstance(s.dtype, pd.CategoricalDtype) else s)
        shap_res = {"valeurs": valeurs, "X": x_num, "base": base_shap,
                    "moyenne_abs": pd.Series(np.abs(valeurs).mean(axis=0), index=cols).sort_values(ascending=False)}
    except ImportError:
        notes.append("SHAP indisponible (paquet shap absent) : importance par permutation seulement.")
    except Exception as exc:  # noqa: BLE001 - SHAP est un plus, il ne doit pas arrêter l'exploration
        notes.append(f"SHAP non calculé ({type(exc).__name__} : {exc}).")
    sortie_test = test[maille + ["date_observation", "mois", cible]].assign(probabilite=p)
    return {"modele": m, "mesures": mesures, "par_mois": par_mois, "importance": importance, "shap": shap_res,
            "test": sortie_test, "variables": cols, "codes": codes, "cible": cible, "notes": notes}
