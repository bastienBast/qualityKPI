# Backlog qualikpi

Idées validées, pas encore planifiées. Le détail de chaque sujet est dans sa section ; l'ordre de réalisation
est fixé par la liste « Priorités » ci-dessous (qualikpi et webapp ATB ensemble, [W] = webapp).
Effort : S = quelques jours, M = quelques semaines, L = plus d'un mois.

## Tests à faire (mise à jour du 29/12/2026)

### Sur le PC, avec la recette (données fictives) : vérifier que tout tourne et se lit bien
Les données de recette sont générées : aucun verdict sur les méthodes ne se tire de ces chiffres.

1. **Rejeu des projections** (qualikpi 0.18.0), depuis `sandbox/` :
   - `python rejeu_projections.py --exemple` : le script tourne ;
   - `python rejeu_projections.py --by CAI --max-groupes 10` : il lit les tables de la recette (noms Oracle,
     mapping) et écrit synthèse, détail et notes en CSV dans `sandbox/rejeu_projections/` (ignoré par git).
     À refaire tel quel dans Dataiku : les soucis de colonnes se découvrent ici.
2. **[W] TEV bayésienne face à la réalité** (0.18.1) : un CAI, trimestre de référence 1 à 2 ans en arrière →
   croix « réel » face aux pointillés, résumé (part dans l'intervalle, écart médian) et tableau lisibles.
3. **[W] Comparaison bayésienne sous chaque projection** (0.16 → 0.17) : TEV avec projection, chain-ladder,
   projection Weibull (page Analyse KPI) et chain-ladder du bilan d'alerte ; choix « Données de la loi de
   délai » avec un seul CAI ; courbes superposables (même convention d'âge), mêmes couleurs par année.
4. **[W] TEV bayésienne, réglages** : « Données utilisées » qui suit « Niveaux du dessus » (ajouter PCP),
   avertissement « un seul CAI chargé », ordre des niveaux, niveau imposé (réglages avancés), ventes ou
   production avec un filtre pays (détrompeur), message clair quand rien n'est projeté, légende des cohortes
   projetées, cohortes mûres en couleur, section « Bien régler ce KPI » de l'onglet Comprendre.
5. **[W] Écrans** : accueil (tous les écrans du menu en blocs de même taille) ; onglet TEV de l'alerte
   (tableaux Trimestre / Année, étiquettes masquées avec leur courbe) ; vue globale (retours de l'alerte qui
   défilent au-delà de 8 lignes) ; bilan détaillé (TEV comparée : années d'un seul côté en trait fin, case
   « Aligner les années »).
6. **MCMC** : ne pas le tester sur le PC Windows (chaînes parallèles bloquées sous Streamlit) ; méthode rapide
   en local.

### Semaine prochaine, dans Dataiku, sur les vraies données
7. **Rejeu des projections — le vrai verdict.** Recette Python (code dans l'en-tête de
   `sandbox/rejeu_projections.py`) : `by="CAI", max_groupes=30`, horizon 12, d'abord strict (mêmes données
   pour toutes les méthodes), puis avec `bayes_levels` (sculpture, cluster). Regarder par méthode et tranche de
   recul : erreur, biais, **couverture** (face à 90 %), largeur, part projetée — **sur la base « communes »**
   (mêmes cohortes pour toutes les méthodes) pour comparer, la base « toutes » pour voir ce que chaque méthode
   sait projeter. Décide la bascule du moteur de
   projection (point 10) ; ajouter `--comparer-intervalles` pour juger l'intervalle de prédiction (0.19.0)
   face à l'ancien.
8. **MCMC** : `import pytensor; print(repr(pytensor.config.cxx))` doit donner un chemin (compilateur) ; script
   de test 1 puis 4 chaînes ; puis `tev_bayes(method="mcmc")` sur un CAI, barre de progression comprise.
9. **Alerting v2 en parallèle de la v1** (point 6) : comparaison semaine par semaine.
   Regarder aussi les alertes PROJECTION / PROJECTION_USINE sur petits nombres (section dédiée plus bas) avant de
   choisir entre test exact et bayésien.
10. **Base actions** dès l'accès : étape 1 du P0.

## Priorités (mise à jour du 29/12/2026 ; P0 du 27/12/2026 : algorithme prédictif sur les actions en urgence)

### P0 — Urgent : algorithme prédictif appris sur les actions (modèle A)
Détail dans « Apprendre des actions passées (ML) » et « Rejeu historique et actions ». Étapes dans l'ordre :

1. **Exploration de la base d'actions** — S. Structure, taux de remplissage par colonne, nombre de lignes
   exploitables. Champs indispensables : périmètre (CAI ou sculpture, zone, RD) et date de début ; la cause et
   le résultat ne sont pas bloquants pour un premier modèle. Décide la maille (ex. CAI × zone × RD × mois) et
   l'horizon N de l'étiquette.
   *Dépend de* : accès à la structure de la base d'actions.
2. **Jeu d'apprentissage** (module `qualikpi/apprentissage`, `pip install qualikpi[ml]`) — M. Une ligne par
   périmètre × mois ; variables calculées uniquement avec les données disponibles à la date (taux rapportés à
   l'exposition, maturité du parc, IQLE, pente TEV, Z Delta N, CUSUM, émergence, mix pays / kilométrage, usine,
   CGL…) ; étiquette « action dans les N mois » ; N derniers mois exclus de l'entraînement (censure de
   l'étiquette).
   **Fait (0.21.0)** : `construire_observations` (maille par défaut CAI × zone × RD, fins de mois, retours connus
   à leur saisie CREATION_DT, ventes et production à M + 1 ; retours bruts, volumes et âge du parc, IQLE et écart,
   z des 3 derniers mois, pneus jeunes face à ceux d'un an avant, position face à la sculpture, mix de presque
   tous les attributs des retours, attributs fixes), `ajouter_etiquette` (actions à n'importe quelle maille,
   censure), `profil_variables`, `paires_correlees`, `pouvoir_predictif` (AUC à date égale) ; script
   `sandbox/exploration_ml.py`. Pandas avec agrégation préalable : ≈ 30 s pour 1,5 million de retours sur 8 ans.
   0.22.0 : cible provisoire (hausse de l'IQLE), premier modèle découpé dans le temps, importance, SHAP, rapport
   HTML ; observations exclues pendant une action en cours.
   Reste : drapeaux exacts Delta N / CUSUM (étape 3), CGL et matières, kilométrage, projection (chain-ladder,
   bayésien) comme variables, repli à la sculpture quand le CAI est trop fin.
   *Dépend de* : 1 (pour l'étiquette).
3. **Référence à battre : rejeu minimal des algorithmes existants** sur la même grille (Delta N v1 et v2,
   CUSUM) : part des actions précédées d'une alerte, avance — S, en parallèle de 2 (mêmes données).
   *Dépend de* : 1 ; partage le code de 2.
4. **Modèle A** — M. Gradient boosting (LightGBM ; XGBoost ou CatBoost si GPU), découpage dans le temps,
   déséquilibre des classes, probabilités calibrées, explications SHAP ; un modèle global d'abord, découpage par
   segment seulement si l'exploration le justifie ; comparaison à 3 ; modèle en « saved model » Dataiku.
   *Dépend de* : 2 et 3.
5. **Algorithme `PREDICTION` dans l'alerting v2**, en parallèle dans Dataiku comme le reste de la v2 — S.
   Seuil de probabilité et minimum de retours dans `alert_param_v2`, scoring hebdomadaire, réentraînement
   planifié avec validation à la main. Nécessite le contrat « score » minimal (probabilité + explication) du
   chantier « Uniformiser les prédictions », pas le chantier complet.
   *Dépend de* : 4.

En parallèle (déjà en cours) :
6. Alerting v2 en parallèle de la v1 dans Dataiku — S. Scénario hebdomadaire qui écrit la table d'alertes v2 ;
   comparaison semaine par semaine avec la v1 (alertes communes, perdues, nouvelles) pour calibrer et valider.
   Une fois validée : passage en production (écriture depuis Dataiku ou job Talend, à décider), puis seulement
   [W] branchement dans la webapp (alert_board_v2, alert_rule_v2, algorithmes déclenchés, Z).

### P1 — Fondations
7. Uniformiser les prédictions (contrats, registre, banc d'évaluation) — M. **Décision (30/12/2026)** : garder
   toutes les manières de projeter (chain-ladder, Bornhuetter-Ferguson, Weibull, bayésien) et choisir celle qu'on
   veut selon l'analyse (paramètre de méthode de projection dans chaque KPI), plutôt que d'en imposer une. En
   attendant le verdict du rejeu, la comparaison bayésienne reste dans la page Analyse KPI (retirée de la gestion
   des alertes), avec le même graphique en version bayésienne, IQLE à maturité compris (0.20.0). Le contrat
   « score » est fait en 5 ;
   reste le contrat « projection », le registre et le banc commun, avec les méthodes existantes sans changer
   leurs résultats. *Prérequis de* : 8, 10, 11.
8. Moteur bayésien : Delta N `BAYES` d'abord (Bayes empirique), rejeu de la recette FIXE / STAT / BAYES — M.
   *Dépend de* : 7.
9. [W] Suivi des alertes (fonctionnement à définir) — M. Donne les statuts dont dépendent la boucle de retour et
   l'amélioration du modèle A.
10. Modèle B : survie / projection des retours à venir (données censurées), branché comme variable du modèle A
    — L. **Bien avancé** : KPI `tev_bayes` (0.11.0 → 0.17.5 : cascade de niveaux, niveau imposé `law_level`,
    ventes ou production, cohortes à venir et améliorations, vues année et calendrier, suivi du MCMC, convention
    d'âge de la TEV, ordre des niveaux vérifié, guide de réglage, déploiement webapp) ; **comparaison à la
    projection actuelle** `comparer_bayes` (0.16.0), affichée sous chaque projection de la webapp ; **rejeu dans
    le temps** `rejouer_projections` (0.18.0) et **projection passée face à la réalité** `confronter_au_reel`
    (0.18.1, webapp). **Intervalle de la méthode rapide** : trop serré (couverture ≈ 62 % pour 95 % sur des
    données conformes au modèle) car il ne portait que sur l'espérance ; **corrigé en 0.19.0** (intervalle de
    prédiction, aléa des retours à venir compris : ≈ 85 %), ancien intervalle en option. À vérifier sur vraies
    données (test 7, `--comparer-intervalles`) ; s'il reste un peu court, piste : incertitude du niveau habituel
    (prior) et variation du taux dans le temps. Reste : verdict du rejeu (test 7),
    bascule par défaut si le rejeu la justifie.
    Inclut « prédire avant les retours » à partir de la fabrication. *Dépend de* : 4, 7.

### P2 — Valorisation
11. Moteur bayésien : projection TEV et COHORTE — M. *Dépend de* : 7, 8. Règle d'alerte : double comparaison CAI et sculpture / cluster (décision du 28/12/2026, section « Projection TEV bayésienne »).
12. Rejeu historique complet et indicateur « action assez tôt ? » (délai, retours en excès, pneus fabriqués
    depuis le début de la dérive, vue d'ensemble) — S/M. *Dépend de* : 3.
13. [W] Actions sur les graphes et indicateur « à temps » — S. *Dépend de* : 12.
14. Boucle de retour (calibration des seuils) — S/M. *Dépend de* : 9, 12.
15. Agent qualikpi dans Dataiku (chargement par périmètre, instructions, questions de test) — M ;
    puis [W] assistant avec prompts préparés — S. *Dépend de* : l'agent pour l'assistant.
16. Valoriser en euros — S si un coût de garantie par retour existe ; classe les alertes par enjeu.
17. [W] Petits points : CAI sans retours dans « Tous les CAI », Niveau / PCP dans le bandeau, curseur de dates
    limité aux mois communs — S.
18. Mise en cache de la PROJECTION — S.

### P3 — Plus tard
19. [W] Vue CAI à 360° — M (plus riche une fois alertes v2, actions et prédictions disponibles).
20. CGL : de l'association vers la cause — M.
21. COHORTE en mode taux avec la production — S.
22. Recherche de cause automatique, cas similaires / [W] base de connaissances, [W] agent qui mène l'enquête
    — L. *Dépend de* : 2, 4.
23. Données non structurées (photos, textes), simulation « et si » — L.

## Alerting : PROJECTION / PROJECTION_USINE sur petits nombres (à décider sur les vraies données)

- **Constat (recette, 01/01/2027)** : 60 alertes PROJECTION_USINE et 41 PROJECTION contre 1 Delta N ; exemple CAI
  290910 × usine GRV × RD 6O1 : 6 retours contre 0,56 attendus (×10,7, z 6,2), ppM projeté 1 708 contre 160.
  Avec si peu d'attendu, le z approché (normal) surestime l'écart (test exact ≈ 4 écarts-types), et la
  projection (ppM à maturité de la référence × rapport) est très incertaine sur une cohorte d'un ou deux ans.
- **Projection actuelle** : chain-ladder qui emprunte la courbe de la référence (taux par année d'âge 0..4,
  moyennés sur ses cohortes mûres) ; hypothèse : même forme de courbe que la référence. La décision ne porte que
  sur le rapport et le z au même âge ; le ppM projeté est la valeur affichée.
- **Option 1 (légère)** : test exact de Poisson à la place du z approché (comme COHORTE) ; tev_bayes rapide
  calculé **seulement pour les cases en alerte**, pour afficher un ppM à maturité rétréci vers la référence, avec
  son intervalle. Coût faible.
- **Option 2 (complète)** : décision sur le bayésien (probabilité que le ppM à maturité dépasse THRESHOLD × celui
  de la référence) ; plus juste sur les petits nombres, plus lent sur des milliers de cases ; à valider par rejeu.
- **À faire d'abord** : regarder sur les vraies données (page « Algorithmes d'alerte », onglets Calibrage et
  Pourquoi cette alerte) la part d'alertes PROJECTION* bâties sur 5 à 10 retours, et leur confirmation par
  d'autres algorithmes. Rien n'est modifié avant.

## Alerting : boucle de retour (calibration des seuils)

- **But** : les statuts saisis dans la webapp ATB (vraie alerte / fausse alerte) servent à recalibrer les seuils
  de chaque algorithme par périmètre, au lieu de seuils fixés à la main.
- Entrées : historique des alertes v2 (`alert_board_v2`, `alert_rule_v2`) et leurs statuts (dépend du
  suivi des alertes de la webapp).
- Sorties : proposition de `Z_THRESHOLD` / `THRESHOLD` / `MIN_RETURNS` par ligne de `alert_param_v2`, avec le
  taux de vraies alertes et le nombre d'alertes attendus. Rien n'est appliqué sans validation.
- Indicateurs : précision (part de vraies alertes), alertes manquées connues (incidents confirmés sans alerte),
  volume d'alertes par mois.
- Prérequis : assez d'alertes qualifiées par périmètre ; sinon, mise en commun au niveau supérieur
  (cluster → catégorie TB → ligne produit).

## Moteur bayésien hiérarchique (transverse)

- **But** : un module commun (`qualikpi/bayes`) qui estime un taux ou une part par groupe en combinant les niveaux
  CAI → cluster → catégorie TB → ligne produit (« partage d'information » : un petit groupe est ramené vers son
  parent, un gros garde sa valeur), avec une incertitude pour chaque estimation.
- Ajusté une fois par semaine, sur des données agrégées (comptes et expositions par groupe, pas une ligne par
  retour) ; résultats stockés (table ou parquet) et lus par les KPI et la webapp, sans recalcul à l'affichage.
- Utilisateurs prévus, par ordre :
  1. Delta N : méthode `BAYES` (détail ci-dessous).
  2. Projection TEV et COHORTE : la courbe d'un CAI jeune (peu d'années de vie) emprunte la forme de celle de sa
     sculpture ou de son cluster ; intervalle de projection crédible même sans historique.
  3. CUSUM et EMERGENCE : niveau de base par CAI estimé avec le groupe (moins de bruit sur les petits volumes,
     nouveaux codes défaut).
  4. IQLE / IQLP et funnel : classement des CAI sur un taux corrigé du volume (un CAI à 2 retours ne passe plus
     en tête).
  5. CGL : modèle des matières hiérarchique (matière dans composant), utile quand des matières vont toujours
     ensemble.
  6. Boucle de retour : la mise à jour des seuils se fait naturellement par le même cadre.
- Performance (l'ancienne version PyMC tournait des heures) : agréger avant d'ajuster ; méthode rapide par défaut
  (Bayes empirique : estimation directe des lois a priori par groupe, quelques secondes) ; MCMC complet en
  contrôle, avec PyMC 5 + échantillonneur nutpie ou NumPyro (JAX), sur GPU si disponible dans Dataiku.
- Étapes : 1) module Bayes empirique + Delta N `BAYES` + rejeu de la recette ; 2) TEV / COHORTE ; 3) autres
  KPI ; 4) MCMC complet si le gain le justifie.

### Détail : Delta N méthode BAYES

- **But** : estimer la part attendue d'un RD pour un CAI en combinant les niveaux CAI → cluster → catégorie TB →
  ligne produit, au lieu d'une référence unique (cluster sans le CAI) et d'une surdispersion φ par MAD.
- Effet attendu : un CAI à faible volume est ramené vers son groupe (moins de fausses alertes sur 2 ou 3 retours) ;
  un CAI à gros volume garde sa propre part ; l'incertitude de la référence est portée par le modèle.
- Modèle de départ : binomiale négative ou bêta-binomiale, effets aléatoires emboîtés, ajusté avec PyMC (déjà
  utilisé dans bibeye) ; sortie : probabilité que la part du CAI dépasse celle du groupe, convertie en sigma pour
  rester comparable à Z_6Q.
- Points à trancher : temps de calcul sur tous les cas (approximation ADVI ou estimation empirique par
  groupe si trop lent), fréquence de réajustement, nouvelle méthode `BAYES` dans `alert_param_v2` à côté de
  `STAT` et `FIXE`.
- Validation : rejouer la recette (FIXE / STAT / BAYES) sur les mêmes mois et comparer avec la boucle de retour.

## CGL : de l'association vers la cause

- Aujourd'hui (0.10.0) : un retour compte pour toutes les matières de son CGL ; la vue matière montre une
  association, pas une cause.
- **But** : séparer l'effet propre d'une matière de celui des matières qui l'accompagnent.
- Piste : régression de Poisson (ou binomiale négative) des retours par CGL × mois, exposition = production,
  variables = présence de chaque matière par composant (+ usine, mois de fabrication) ; régularisation si beaucoup
  de matières ; résultat : risque relatif par matière avec intervalle de confiance.
- Garde-fous : matières toujours ensemble (non séparables) signalées comme telles ; volume minimal par matière.
- Intégration : nouvelle section de `analyse_cgl` et KPI dédié, affichés dans la page CGL de la webapp.

## Uniformiser les prédictions de la librairie

- **Constat** : plusieurs façons de prédire coexistent déjà, chacune avec ses entrées et ses sorties :
  `chain_ladder` (kpis/analyses.py), `maturity_projection` (kpis/field.py), `projections_iqle` (maturite.py),
  projection IQLE (kpis/rates.py), projection TEV (viz.py), projection de l'alerting (alerting/preparation.py).
  S'y ajouteront le moteur bayésien, le gradient boosting de survie et le classifieur sur les actions.
- **But** : un cadre commun, pour comparer les méthodes, choisir la meilleure par segment et les brancher
  partout (KPI, bilans, alerting, webapp, agent) sans code spécifique.
- **Deux familles, chacune avec un contrat unique** :
  - **projection** (combien de retours restent à venir, quand) : entrées = retours, exposition (ventes ou
    production), date de référence, horizon, maille ; sortie = table standard par maille × horizon avec
    estimation centrale et intervalle (P10 / P50 / P90), méthode et paramètres en métadonnées ;
  - **score** (probabilité d'une dérive ou d'une action) : sortie = probabilité calibrée + explication
    (contributions des variables) ;
- **Registre des méthodes** (comme `@kpi`) : chaque méthode s'enregistre et devient disponible dans les KPI,
  l'alerting (`METHOD` dans `alert_param_v2`) et l'agent.
- **Banc des algorithmes d'alerte (fait, 0.14.0)** : scénario fictif aux anomalies connues, mêmes données pour tous les
  algorithmes, contrôle contre l'attendu, enregistrement et rejeu (`qualikpi.alerting.banc`, page du bac à sable).
  À étendre : méthode BAYES quand elle existera.
- **Banc d'évaluation commun** : rejeu dans le temps identique pour toutes les méthodes (données disponibles à
  la date seulement), métriques communes (erreur, couverture réelle des intervalles, calibration, avance sur
  les actions) ; choix de la méthode par segment sur ces résultats, combinaison possible.
- **Stockage** : un format de table unique pour les sorties calculées en hebdomadaire, lu par la webapp.
- **Ordre** : définir les contrats et le banc d'évaluation, y faire entrer les méthodes existantes sans changer
  leurs résultats (tests de non-régression), puis ajouter bayésien, survie et classifieur dans ce cadre.

## Projection TEV bayésienne : reprise du TEVModel (bibeye)

- **Existant** : `TEVModel` (PyMC 5) de bibeye, utilisé pour les projections. Modèle de sous-population défectueuse
  avec censure : proportion `p` de pneus qui reviendront un jour, délai de retour en loi de Weibull (forme,
  échelle, décalage optionnel) ; vraisemblance = retours par période (censure par intervalle) + pneus pas encore
  revenus log(1 − p·F(hindsight)). Prédiction : retours passés + n_production · p · (F(âge) − F(hindsight)),
  intervalle à partir de l'échantillon a posteriori.
- **Usage actuel** (script par CAI) : triangle cohorte de fabrication × âge lu depuis un Excel (extraction
  retours `BI1_F_CLIENT_RETURN` + production `BI1_F_PRODUCTION`), un modèle par cohorte, priors uniformes,
  `hindsight = 17 − i`, 4 chaînes × (8 000 + 8 000) itérations ; sortie PPM cumulé à 20 périodes et paramètres
  Weibull avec intervalle à 95 %. Unité au choix (mois ou trimestre), retours et production au même niveau.
- **Points à corriger lors de la reprise** :
  - script : `returns.drop(['Production'], axis=1)` non réaffecté → la colonne Production reste dans les retours ;
    `hindsight` à calculer depuis les dates (pas `17 − i`) ;
  - `fit(approx=True)` fait `return NotImplementedError` (au lieu de `raise`) ; `pm.Metropolis` reçoit
    `target_accept` / `max_treedepth` (refusés) ; `coarse_fit` : variable `test` non définie si résidus non vides ;
    priors en texte passés à `eval()` (remplacer par des fonctions autorisées) ;
  - `utils` : `kaplan_meier_cdf` = rangs médians de Bernard, mode `sample` faux (`argsort` ≠ rang) ;
    `beta_fitter` sans garde-fou (variance nulle, paramètres négatifs) ; fonctions PyMC 2/3 mortes
    (`plot_pymc_stochastic_pdf`, `evaluate_pymc_stochastic_pdf`, `plot_aggregated_returns`).
- **Fait (0.11.0)** : KPI `tev_bayes` (module `qualikpi.bayes`) : `TEVModel` corrigé (méthode `mcmc`) et Bayes
  empirique (méthode `rapide`, par défaut), unité mois / trimestre, intervalles, repli automatique (forme /
  échelle du groupe, puis méthode rapide ; loi de l'ensemble pour un groupe trop petit). Ajouté sans modifier
  `chain_ladder` ni `maturity_projection`. **0.12.0** : cascade de niveaux pour la loi de délai (CAI → sculpture
  → cluster par défaut, PCP possible → ensemble ; conditions recul ≥ 0,5 × T90 du niveau du dessus, ≥ 10 retours,
  T90 à ± 20 %, toutes réglables), `horizon="auto"` (T90). Reste : comparaison sur le banc d'évaluation,
  branchement dans les KPI et l'alerting après validation (seuils dans `alert_param_v2`), hiérarchie complète en
  MCMC, niveau habituel d'un CAI tout neuf (comparaison à sa sculpture).
- **Étapes** :
  1. reprise telle quelle (corrigée) comme méthode de projection du cadre commun ; triangle construit par
     qualikpi depuis Oracle (date de fabrication, âge, production), unité en paramètre (mois ou trimestre, même
     unité pour cohortes et âges) ; sortie P10 / P50 / P90 par cohorte et horizon ; échantillonnage allégé
     (4 × 1 000 + 1 000) ;
  2. comparaison au chain-ladder sur le banc d'évaluation (rejeu : couverture réelle des intervalles à 95 %) ;
  3. version hiérarchique : forme et échelle Weibull communes aux cohortes d'un CAI, `p` par cohorte tirée vers
     celle des cohortes anciennes → un modèle par CAI au lieu d'un par cohorte, cohortes récentes stabilisées ;
     puis regroupement des CAI par sculpture ; échantillonneur nutpie / NumPyro (GPU possible).
- **Règle : rien n'est cassé.** La méthode bayésienne est **ajoutée** à côté des méthodes actuelles (chain-ladder,
  Weibull de `maturite`, STAT / FIXE), activée par un paramètre (ex. `method="bayes"`, `METHOD` dans
  `alert_param_v2`). Les méthodes actuelles restent la valeur par défaut ; tests de non-régression inchangés.
  Bascule par défaut seulement après comparaison sur le banc d'évaluation et validation.
- **Non-convergence** : détectée (R-hat > 1,01, taille d'échantillon effective trop faible, divergences,
  `SamplingError`), puis repli en cascade :
  1. nouvel essai avec d'autres valeurs de départ (déjà prévu dans `fit`) ;
  2. remontée au niveau du dessus : forme et échelle Weibull prises sur la sculpture, puis la famille ; seul `p`
     est estimé pour la cohorte ;
  3. méthode actuelle non bayésienne (chain-ladder ou Weibull de `maturite`).
  Chaque résultat porte `METHODE_UTILISEE`, `NIVEAU` et `CONVERGENCE`, affichés (ex. « projection de repli »).
  Le modèle hiérarchique réduit lui-même les non-convergences (priors informés pour les cohortes à peu de retours).
- **Où la méthode sera utilisée** :
  - KPI de projection : `tev` (partie projection), `chain_ladder`, `maturity_projection`, `cohort_curves`,
    `latent_exposure`, projection de l'IQLE (`projections_iqle`) ; sections correspondantes de
    `analyse_package` et de la webapp (onglets TEV / IQLE) ;
  - alerting v2 : `PROJECTION` (aujourd'hui `maturite_reference`, non bayésien) et `COHORTE` ;
  - apprentissage : variable « retours à venir » du modèle A ;
  - hors TEVModel (autre modèle, bêta-binomial hiérarchique) : Delta N `BAYES`, `funnel` / classement IQLE.
- **Décision (28/12/2026) — alerting v2 bayésien : deux comparaisons, pas une.** Chaque cohorte en cours est
  comparée à la fois :
  1. à l'**historique du même CAI** (ses cohortes avancées) : voit un CAI dont les anciennes cohortes étaient
     bonnes et les nouvelles plus mauvaises ;
  2. à sa **sculpture / son cluster, sans le CAI** (même référence que Delta N) : voit un CAI mauvais depuis le
     début, dont les nouvelles cohortes suivent la même tendance (invisible en 1), et seul possible pour un CAI
     tout neuf.
  Sortie : les deux écarts, la comparaison qui a déclenché (`CAI`, `SCULPTURE`/`CLUSTER` ou les deux) et le
  niveau de la loi de délai utilisé (`level` / `level_value`), dans `INFO` puis dans des colonnes de `alert_board_v2`.
  Le KPI `tev_bayes` fait déjà la comparaison 1 ; la 2 est à ajouter.
- **Fait depuis (0.13 → 0.18.1)** : unité année, production à venir et % d'amélioration, résumés par année et par
  calendrier ; `target` et accélération ×3-4 ; `law_level` ; `exposure` (ventes) ; suivi de l'avancement
  (`qualikpi.suivi`, tirage par tirage en MCMC) ; convention d'âge de la TEV (horizon = dernier âge compris) ;
  ordre et emboîtement des niveaux signalés ; message quand rien n'est projeté ; guide de réglage ;
  `comparer_bayes` ; `rejouer_projections` ; `confronter_au_reel` / `ajouter_reel`. Webapp : déploiement dans la
  page Analyse KPI (niveaux du dessus chargés, réglages, comparaison et réalité affichées).
- **Idées notées (non décidées)** : contrôle de précision mesuré à l'horizon (part des retours arrivée à l'âge
  projeté) plutôt que sur le T90 quand l'horizon est avant le T90 ; loi de délai apprise sur tous les codes CT du
  niveau, le code ne servant qu'à compter les retours du CAI (option « garder les filtres de dommage »).
- **Rattachement** : c'est le modèle B (survie, données censurées) et la partie TEV du moteur bayésien.
  *Dépend de* : « Uniformiser les prédictions » (contrat projection). *Alimente* : variable « retours à venir »
  du modèle A.

## Agent qualikpi dans Dataiku (Agent Hub)

- **Contexte** : un agent semantic model existe déjà dans Dataiku (il interroge les tables selon la question).
  Un second agent connaîtra qualikpi (IQLE, TEV, bilans…). Les deux seront publiés dans Agent Hub pour poser des
  questions en langage naturel.
- **Existant** : `qualikpi.integrations.dataiku.QualityKPITool` (actions `list`, `compute`, `summary`,
  `package`), description et paramètres générés depuis le registre des KPI ; exemple dans
  `examples/dataiku_agent_tool.py`.
- **À développer** :
  - chargement **par périmètre** dans l'outil (ex. `{"CAI": "753125"}`, une sculpture) avec les mêmes requêtes
    SQL paramétrées que la webapp (retours, ventes, production, CGL), au lieu de datasets entiers ; mêmes règles
    (DTC7, LANGUAGE = 'ENEN'…) donc mêmes chiffres que la webapp ;
  - garde-fous : taille maximale de périmètre, délai maximal, message clair quand le périmètre ne renvoie aucune
    donnée ;
  - instructions système : définitions (IQLE, IQLP…), conventions (B2C = sculpture, B2B = catégorie TB, CAI sur
    6 caractères), règle « le LLM ne calcule jamais, il cite les chiffres de l'outil » ;
  - jeu d'une vingtaine de questions types avec réponse attendue, rejoué à chaque évolution.
- **Mise en place Dataiku** : code env avec qualikpi (Artifactory ou git+URL) → Custom Python tool qui enveloppe
  `QualityKPITool` (vérifier `BaseAgentTool` et la signature d'`invoke` selon la version de DSS) → agent visuel
  (LLM + outil + instructions) → publication dans Agent Hub.
- **Architecture à trancher** : deux agents séparés dans le Hub, ou un agent qualikpi qui a aussi le semantic
  model comme outil (à vérifier dans la version de DSS), pour répondre aux questions qui touchent aux deux
  (« l'IQLE du 753125 est-il anormal par rapport à sa sculpture, et sur quels pays ? »).

## Déjà noté

- COHORTE en mode taux avec la production.
- Mise en cache de la PROJECTION.

## Idées v3 (sans priorité)

- **Prédire avant les retours** : modèle de risque à partir des données de fabrication (usine, mois de
  fabrication, CGL, matières, données process si disponibles) pour signaler un lot ou un CGL à risque avant que
  les retours terrain ne le montrent.
- **Recherche de cause automatique** : enchaîner dive-in, CGL et moteur bayésien pour produire un arbre de
  causes probables (ex. « 70 % du surplus : usine X, matière G4, kilométrage > 40 000 km »).
- **Apprendre des incidents passés** : voir la section « Apprendre des actions passées » ci-dessous.
- **Données non structurées** : embeddings des photos (agent DOVE) et commentaires texte des retours, pour
  repérer un nouveau défaut avant qu'il ait un code.
- **Simulation « et si »** : effet d'un changement de matière ou d'usine sur l'IQLE et le TEV projetés (à partir
  des jeux de données fictifs).
- **Valoriser en euros** : ajouter le coût de garantie pour classer les alertes par enjeu financier, pas
  seulement en sigma.

## Apprendre des actions passées (ML) → algorithme d'alerte prédictif

- **Principe** : entraîner un modèle sur les données brutes (retours, ventes, production, référentiels), mises en
  relation avec la base d'actions menées suite aux dérives ; une fois entraîné, il devient un nouvel algorithme
  d'alerte qui **prédit** les dérives (pas seulement les alertes existantes).
- **Unité d'observation** (à décider) : par exemple CAI × zone × RD × mois (ou sculpture, CGL, usine).
- **Étiquette** : une action a démarré sur ce périmètre dans les N mois suivants (N à décider).
- **Variables** : calculées par qualikpi uniquement avec les données disponibles à la date de l'observation
  (pas de fuite d'information) : volumes et taux sur plusieurs fenêtres, IQLE, pente du TEV, Z Delta N,
  CUSUM, émergence de codes défaut, mix par pays / kilométrage, usine, CGL et matières, âge du produit…
- **Modèle** : gradient boosting (LightGBM) ; découpage **dans le temps** (entraînement sur le passé, test sur la
  période la plus récente) ; déséquilibre des classes à gérer (peu de positifs) ; probabilités calibrées.
- **Censure (indispensable dès le premier modèle)** :
  - censure des pneus (pas encore revenus ou jamais) : variables en taux rapportés à l'exposition, maturité du
    parc (âge, distribution des âges vendus), projection des retours à venir (chain-ladder, projection TEV)
    comme variable ;
  - censure de l'étiquette : les N derniers mois ne sont pas encore étiquetables (une action peut encore venir) →
    exclus de l'entraînement, seulement scorés.
- **Deux modèles complémentaires** :
  - **modèle A, classifieur sur les actions** (gradient boosting) : apprend des situations passées où les
    retours déjà arrivés ont déclenché une action ; prédit si une nouvelle action se profile ;
  - **modèle B, survie / projection** (données censurées) : prédit combien de retours restent à venir sur une
    population et quand ; gradient boosting de survie possible (XGBoost `survival:cox` ou `survival:aft`,
    scikit-survival `GradientBoostingSurvivalAnalysis` ; pas d'équivalent natif LightGBM) ; rejoint la
    projection TEV et le moteur bayésien ;
  - la projection du modèle B entre comme variable du modèle A, qui peut alors alerter sur les retours attendus
    et pas seulement sur ceux déjà arrivés.
- **Limites à garder en tête** : « pas d'action » ne veut pas dire « pas de dérive » (étiquettes imparfaites) ;
  les actions passées dépendent de ce que l'ancien système d'alerte montrait (biais) ; expliquer chaque
  prédiction (contributions des variables, SHAP) pour que l'alerte soit exploitable.
- **Usage en alerting** : nouvel algorithme `PREDICTION` dans l'alerting v2, à côté des autres ; seuil de
  probabilité et minimum de retours dans `alert_param_v2` ; dédoublonnage par algorithme comme les autres.
- **Répartition** :
  - GitLab (qualikpi, module `qualikpi/apprentissage`, dépendances en option `pip install qualikpi[ml]`) :
    construction des variables et des étiquettes, code d'entraînement, configuration des hyperparamètres de
    départ ; mêmes fonctions à l'entraînement et en production ;
  - Dataiku : modèle entraîné en « saved model » (versions, métriques, hyperparamètres, retour arrière),
    suivi des essais ; un repo séparé seulement si les modèles deviennent lourds.
- **Circuit Dataiku** : 1) recette de préparation (qualikpi construit une ligne par observation, jointure avec
  la base d'actions) ; 2) entraînement (code LightGBM ou ML visuel) vers le saved model ; 3) scoring
  hebdomadaire avec le run d'alerting, résultat dans une table lue par la webapp ; 4) scénario de
  réentraînement mensuel ou trimestriel, comparaison avec la version en place, **mise en production validée
  à la main**.
- **Recherche de cas similaires** (complément, dès quelques dizaines d'actions) : pour une dérive, retrouver
  les cas passés les plus proches, les actions menées et leur résultat ; enrichie par des embeddings déjà
  entraînés (photos comme l'agent DOVE, textes des retours et des actions). Pas de réseau entraîné à partir de
  zéro avec peu de cas.
- **À vérifier dans la base d'actions** : nombre de lignes ; lien de chaque action au périmètre (CAI ou
  sculpture, zone, RD) et à une date de début ; cause dans une liste fermée ; résultat de l'action (efficace ou
  non).
- **Usage dans la webapp** : alertes `PREDICTION` avec leurs explications, base de connaissances (cas
  similaires), agent qui mène l'enquête.

## Rejeu historique et actions : alertes à temps ?

- **Socle commun** : rejouer les algorithmes d'alerte mois par mois sur l'historique, avec uniquement les données
  disponibles à chaque date, et rapprocher le résultat de la base d'actions (périmètre + date de début requis).
  Même jeu de données (périmètre × mois, étiquette action) que le modèle prédictif : construit une fois, sert
  aux deux.
- **Évaluation des algorithmes existants** (Delta N v1, v2 STAT / FIXE, CUSUM, émergence…) :
  - part des actions précédées d'une alerte (dérives détectées) et avance de l'alerte sur l'action ;
  - alertes sans action (à qualifier : fausse alerte ou dérive non traitée) ;
  - comparaison des systèmes (« la v2 aurait vu cette dérive 3 mois plus tôt que la v1 ») ;
  - sert aussi à calibrer les seuils (boucle de retour) avec l'historique des actions, sans attendre les statuts
    de la webapp ; et de **référence à battre** pour le modèle prédictif.
- **Différence avec le modèle prédictif** : le rejeu évalue des règles fixes (rien n'est appris) ; le gradient
  boosting apprend une règle à partir des données. Même jeu de données, questions complémentaires.
- **Sorties du rejeu = variables du modèle** : Z Delta N, CUSUM, émergence… calculés au rejeu entrent comme
  variables du modèle prédictif, qui apprend quand faire confiance à chaque algorithme.
- **Ordre** : rejeu minimal (référence à battre) en même temps que le jeu d'apprentissage, puis modèle
  prédictif ; rejeu complet et indicateur « action assez tôt ? » ensuite (voir Priorités).
- **Indicateur « action assez tôt ? »** par action :
  - date de première détection possible = premier mois où un algorithme devient significatif au rejeu ;
  - délai de réaction = date de l'action − date de première détection ; « à temps » si sous un délai cible
    (paramètre, ex. 2 mois) ;
  - retours en excès accumulés pendant ce délai (coût du retard, plus tard en euros) ;
  - pneus fabriqués entre le début de la dérive (rupture par mois de fabrication) et l'action.
- **Vue d'ensemble** : délai médian, part des actions à temps, évolution par année et par système d'alerte.
- **Graphes** : marqueur de la date d'action (ligne verticale + infobulle action / cause / responsable si
  renseignés) dans les figures à axe de temps : retours mensuels, CUSUM, TEV et projection, évolution IQLE,
  rupture par mois de fabrication (écart début de dérive → action visible).
