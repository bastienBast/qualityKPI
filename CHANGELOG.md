# Historique des versions

Format : une section par version, la plus récente en haut. Chaque ajout de fonction ou de KPI
complète la section « Non publié » ; elle prend un numéro de version au moment de la fusion.

## 0.26.1

- Graphiques du journal : hauteur de « Issue des cases évaluées », échelle linéaire de la distance au seuil, valeurs
  arrondies dans les fiches.

## 0.26.0

### Alerting v2 : journal enregistré, pour la webapp
- `ecrire_journal` / `lire_journal` / `depuis_tables` : le journal d'un run (toutes les cases, alerte ou non, avec la
  raison, les classes d'âge Delta N et les trimestres COHORTE) s'enregistre en 4 tables (`alert_journal_v2`,
  `alert_journal_classes_v2`, `alert_journal_trimestres_v2`, `alert_journal_runs_v2`), 26 derniers runs gardés, et
  se relit pour les mêmes fonctions et graphiques. Lu par la page « Algorithmes d'alerte » de la webapp ATB.
- `run_alert_dataiku(..., journal=True)` écrit ces datasets ; `run_alert --version v2 --tables-v2` les écrit en CSV.
- Graphiques réutilisables : `figure_case`, `figure_raisons`, `figure_distance`, `figure_recouvrements`,
  `figure_sensibilite`, `figure_evolution` (le rapport HTML les utilise).
- `historiser(..., garder_jours=N)` : ne garde que les N derniers jours.

## 0.25.0

### Alerting v2 : comprendre un run (rapport HTML)
- **Journal du run** (`qualikpi.alerting.journal`) : chaque algorithme décrit sa décision comme une suite de
  conditions ; toutes les cases évaluées sont gardées, alerte ou non, avec la première condition manquée (RAISON),
  le critère principal et son seuil. Les alertes retirées parce que déjà levées ce mois y sont marquées. Aucune
  alerte ne change.
- **`qualikpi.alerting.explication`** : `expliquer(source)` (calcul sans écriture, avec journal), `pourquoi` (une
  case, tous les algorithmes), `bilan`, `quasi_alertes`, `sensibilite`, `recouvrements`, `evolution`, `precision`
  et `rapport_html` : bilan, fiche de chaque algorithme, pourquoi cette alerte (graphique du calcul), pourquoi pas
  d'alerte, calibrage, précision face aux qualifications (dès qu'elles existent).
- Dans Dataiku : `run_alert_dataiku(..., dossier_rapport=ID)` écrit `alerting_v2_AAAAMMJJ.html` dans le dossier
  géré, tiré du même calcul. En ligne de commande : `run_alert --version v2 --explication rapport.html`.

## 0.24.0

### Alerting v2 : algorithmes par usine, rapportés à la production
- **COHORTE passe en taux, par usine** (défaut) : ppM d'un trimestre de fabrication (retours / production
  BI1_F_PRODUCTION) face aux trimestres plus anciens du même CAI × usine, à âge égal. Test exact (binomial), qui
  tient compte des petits nombres et de l'incertitude de la référence. Maille CAI × usine (`MANUFACT_PLANT_C`) × RD,
  vie N, zone `*`.
- L'ancienne COHORTE (part du RD par zone, sans production) devient **COHORTE_PART**, sur demande : elle ne tourne
  que là où `alert_scope_v2` la cite dans `RULES`.
- Nouveau **PROJECTION_USINE** : comme PROJECTION, rapportée à la production ; référence : le cluster toutes
  usines, même année, sans ce CAI × usine. PROJECTION (ventes, par zone) reste : dérive dans la zone d'un côté,
  dans l'usine de l'autre.
- Nouvelles requêtes : `sql/v2/retours_usine_v2.sql` (retours des pneus neufs agrégés par CAI × usine × RD ×
  trimestre de fabrication × trimestre d'âge) et `sql/v2/production_alertes_v2.sql`. `SourceMemoire` prend
  `production` (CAI, PLANT_C, YEAR_MONTH, QTY) et lit `MANUFACT_PLANT_C` dans les retours.
- Colonne **`PLANT_C`** dans `alert_rule_v2` et `alert_board_v2` (vide pour les alertes par zone) et nouveau filtre
  `PLANT_C` dans `alert_param_v2` / `alert_scope_v2`. Une ligne filtrée sur une zone ne s'applique pas aux
  algorithmes par usine. Colonnes `PROJECTION_USINE` et `COHORTE_PART` dans la synthèse.
- Banc d'essai : deux usines, production ; le cas COHORTE touche toutes les zones (défaut de fabrication).
- Vies C et R : pas encore (leur production est dans une autre table).

## 0.23.0

### Alerting v2 : plus de tables Oracle v2
- Décision du 31/12/2026 : **une seule table d'alertes dans Oracle, `BI1_F_ALERT_BOARD`**. La v2 écrit ses
  résultats dans des **datasets Dataiku** (`run_alert_dataiku`) ou des CSV (`--tables-v2`) ; `BI1_F_ALERT_BOARD`
  évoluera ensuite pour les recevoir.
- Retirés : les tables `BI1_F_ALERT_BOARD_V2`, `BI1_F_ALERT_RULE_V2`, `BI1_F_ALERT_DELTA_N_V2`,
  `BI1_R_ALERT_PARAM_V2`, `BI1_R_ALERT_SCOPE_V2`, le script `creer_tables_v2.sql` et les SQL de lecture/écriture
  de ces tables. Retours, ventes et projection se lisent toujours dans Oracle.
- `ecrire_alertes(version="v2")` et `run_alert --version v2` sans `--tables-v2` s'arrêtent avec un message clair
  au lieu d'écrire dans Oracle. La v1 ne change pas.
- Sans table des seuils : seuils par défaut (avertissement) ; sans table des alertes déjà levées (premier run) :
  aucune n'est écartée.
- Docs : les noms de tables v2 sont ceux des datasets (`alert_board_v2`, `alert_rule_v2`, `alert_delta_n_v2`,
  `alert_param_v2`, `alert_scope_v2`).

## 0.22.2

### Rejeu des projections : bayésien par année corrigé
- Avec `bayes_levels`, le bayésien **par année** ne voyait que le groupe rejoué, pas sa sculpture (contrairement au
  bayésien par trimestre) : un CAI sans assez de recul n'était pas projeté. D'où les 29 % d'années projetées du
  rejeu sur la recette. Il voit maintenant les mêmes données que par trimestre.
- Couverture : une réalité égale à une borne arrondie au millième (année déjà mûre, intervalle réduit à l'observé)
  comptait comme ratée. Tolérance de 0,01 ppM (`dans_intervalle`), aussi dans `confronter_au_reel`. Sur un jeu
  fictif de 8 ans, couverture du bayésien par année : 74 % → 88 % (années presque mûres : 51 % → 84 %).

## 0.22.1

- Dépendances en option `pip install qualikpi[ml]` (scikit-learn, shap) pour `qualikpi.apprentissage.entrainer` ;
  message clair si scikit-learn manque ; tests d'intégration continue avec ces dépendances (le test du modèle
  échouait faute de scikit-learn).

## 0.22.0

### Apprendre des actions passées : premier modèle, SHAP et rapport HTML
- `cible_hausse_iqle` : cible provisoire en attendant la base d'actions (l'IQLE du périmètre aura augmenté d'au moins
  50 % dans 6 mois ; vide sous 10 retours sur 12 mois et pour les mois dont l'avenir n'est pas connu).
- `entrainer` : classifieur découpé dans le temps (test sur les derniers mois, écart de la durée de l'étiquette),
  scikit-learn HistGradientBoosting par défaut ou LightGBM ; AUC, PR-AUC, précision et rappel des 5 / 10 % les plus
  probables, AUC par mois ; importance par permutation ; SHAP (contributions natives de LightGBM, ou paquet `shap`) ;
  `exclure` pour écarter des variables (volumes absolus, attributs fixes : le modèle reconnaîtrait le périmètre).
- `rapport_html` : une page autonome (Plotly inclus, sans Internet) — synthèse, volume d'observations, remplissage et
  stabilité des variables, corrélations, mesures du modèle, importance, SHAP (nuage par variable et effet selon la
  valeur), pouvoir prédictif variable par variable.
- `ajouter_etiquette(exclure_apres=12)` : pas d'étiquette pendant 12 mois après le début d'une action sur le
  périmètre (sinon une dérive forte et déjà traitée apprendrait « pas d'action »).
- `exemple(derives_en_plus=…, action_sculpture=…)` : plusieurs dérives inventées, chacune suivie d'une action.
- Script `exploration_ml.py` : cellules cible, pouvoir prédictif, modèle, rapport ; tout va dans le dossier géré
  Dataiku s'il est déclaré (`DOSSIER_DATAIKU`).

## 0.21.0

### Apprendre des actions passées : jeu d'observations et exploration (P0, étape 2)
- Nouveau module `qualikpi.apprentissage` : `construire_observations` (périmètre × fin de mois, rien du futur :
  retours connus à leur saisie `CREATION_DT`, ventes et production à M + 1), `ajouter_etiquette` (action dans les
  N mois, à n'importe quelle maille, censure des derniers mois), `profil_variables`, `paires_correlees`,
  `pouvoir_predictif` (AUC, et AUC à date égale), `delais_de_saisie`, données inventées `exemple()`.
- Script `sandbox/exploration_ml.py` en cellules (VS Code, notebook Dataiku), résultats dans
  `sandbox/exploration_ml/` (ignoré par git).
- `sandbox/sql/retours.sql` : ajout de `CREATION_DT`.
- Le script lit directement les datasets Dataiku (`DATASETS_DATAIKU`) et dépose les résultats dans un dossier géré
  (`DOSSIER_DATAIKU`) ; avancement mois par mois avec le temps restant estimé.
- Dernière date d'observation par défaut : le dernier mois de retour chargé.

## 0.20.0

### IQLE à maturité face au bayésien
- `comparer_bayes` accepte l'IQLE avec `projection="maturity"` : une ligne par groupe (+ TOTAL) et année glissante,
  IQLE observé, IQLE à maturité actuel [bas – haut] et bayésien [bas – haut], écart. `meme_vue` : le graphe de
  l'IQLE à maturité avec les losanges bayésiens (titre « (bayésien) »).
- Nouveau paramètre `tev_bayes(rolling_windows=n)` : `meta["rolling_summary"]`, par année glissante, les cohortes
  des 3 années qui finissent à la référence (moins k ans), leurs retours à l'horizon et leur ppM (+ bornes), part
  encore à venir. Même définition que l'IQLE à maturité.
- Sur des données conformes au modèle, les deux méthodes sont à quelques % l'une de l'autre.
- Cohortes arrivées à maturité : plus de fausse « divergence » due aux arrondis (tolérance de 0,01 ppM).
- Résumés en lignes de `tev_bayes` (`year_summary`, `calendar`, `calendar_year`, `rolling_summary`) : colonnes de
  groupe aux noms de l'utilisateur (mapping), comme le tableau du résultat.

### Graphiques
- Chain-ladder : la note sous le graphe ne chevauche plus le titre de l'axe ; au-delà de 14 trimestres, libellés
  inclinés et note plus bas.
- TEV bayésienne : étiquettes de fin de courbe espacées d'une ligne de texte quelle que soit la hauteur des
  courbes (l'écart était trop petit sur un graphe bas), décalées au-delà du tiret du niveau habituel ; hauteur du
  graphe fixée à 560 px ; axe vertical agrandi si des étiquettes remontent au-dessus des courbes.

## 0.19.1

### Rejeu des projections : bayésien beaucoup plus rapide avec `bayes_levels`
- Avec `bayes_levels`, chaque projection bayésienne ne charge plus que les données des niveaux du dessus du
  groupe rejoué (sa sculpture, son cluster…), et non plus toute la base. Sur une base de plusieurs milliers de
  CAI, le rejeu passe de plusieurs dizaines de secondes à quelques secondes par groupe et par coupure.
- Effet sur le résultat : aucun tant que la loi est apprise sur un des niveaux demandés. Le dernier recours
  « ensemble » porte désormais sur ces niveaux réunis, et non plus sur toute la base.

## 0.19.0 — 2026-12-30

### Modifié (à noter)
- `tev_bayes`, méthode rapide : **intervalle de prédiction par défaut** (`interval="prediction"`). En plus de
  l'incertitude sur le taux de retours et la loi de délai (déjà là), chaque tirage ajoute l'aléa des retours à
  venir (Poisson sur chaque accroissement) : l'intervalle couvre alors le nombre de retours réellement constaté,
  pas seulement son espérance. Sur des données conformes au modèle, la couverture du rejeu passe d'environ 62 %
  à 85 % (pour 95 % annoncés), la médiane bouge à peine, l'intervalle s'élargit. Appliqué aux cohortes, aux
  années (mêmes tirages), aux cohortes à venir et aux retours par période. **Les intervalles bayésiens sont donc
  plus larges qu'avant.** L'ancien intervalle reste disponible : `interval="moyenne"`.
- `rejouer_projections` : méthode en option `bayes (intervalle moyenne)` pour comparer les deux intervalles
  (`sandbox/rejeu_projections.py --comparer-intervalles`).
- `qualikpi.bayes.rapide.avec_aleas` ; `projeter_rapide(aleas=True)` renvoie aussi les tirages des courbes.

## 0.18.5 — 2026-12-30

### Ajouté
- `rejouer_projections` : synthèse sur deux bases (colonne `base`) — `toutes` (chaque méthode sur les cohortes
  qu'elle a projetées) et `communes` (seulement les cohortes projetées par toutes les méthodes de la même maille).
  Une méthode qui refuse des cohortes (souvent les plus difficiles) n'a plus l'air meilleure qu'elle n'est :
  `communes` est la comparaison équitable. Le script sandbox affiche les deux.

## 0.18.4 — 2026-12-30

### Corrigé
- `rejouer_projections(by=…)` : les groupes sont choisis parmi ceux qui ont des volumes (production ou ventes
  selon `exposure`). Avant, les `max_groupes` CAI qui avaient le plus de retours pouvaient n'avoir aucun volume
  (cas de la recette : 496 CAI sur 7 815 couverts par la production), et rien ne se calculait. Une note compte les
  groupes écartés ; `groupes` sans volume sont ignorés avec une note. `sandbox/rejeu_projections.py` explique une
  synthèse vide.

## 0.18.3 — 2026-12-30

### Ajouté
- `confronter_au_reel` : code couleur de l'écart à la réalité (`niveau` : vert / orange / rouge) selon le temps
  écoulé depuis la référence (`annees_apres`, 1 = dans l'année qui suit) : |écart| ≤ 20 % vert, ≤ 30 % orange,
  au-delà rouge la 1re année ; seuils élargis de 5 points par année de plus (25 / 35 %, puis 30 / 40 %…).
  Réglable (`seuils`, `pas`) ; décompte dans `resume` (`n_vert`, `n_orange`, `n_rouge`) ; `niveau_ecart()`.

## 0.18.2 — 2026-12-30

### Ajouté
- `vue_bayes(res, cmp)` et `comparer_bayes(...)["meme_vue"]` : le résultat de la projection actuelle (`chain_ladder`,
  `tev` avec projection, `maturity_projection`) avec la projection bayésienne à la place — même KPI, **même
  graphique**, observé inchangé ; chain-ladder : cohortes « trop récentes » projetées si le bayésien le fait,
  cohortes au-dessus du niveau habituel recalculées avec la même règle.

## 0.18.1 — 2026-12-29

### Ajouté
- `confronter_au_reel(res, q)` (module `qualikpi.rejeu_projections`) : une projection `tev_bayes` faite à un
  trimestre de référence passé, face à ce qui s'est passé depuis. Le KPI ignore déjà ce qui suit la référence ;
  la réalité vient du même calcul refait à la fin des données. Chaque cohorte en cours ou à venir à la référence,
  vue plus loin depuis, est jugée au dernier âge réellement observé : projeté [bas – haut] face au réel, écart,
  dans l'intervalle ou non ; résumé (couverture, écart médian), par cohorte et par année.
- `ajouter_reel(figure, reel, annee=False)` : superpose ce réel au graphe `tev_bayes` (trait fin à croix de la
  couleur de la cohorte, masqué avec elle depuis la légende).

## 0.18.0 — 2026-12-29

### Ajouté
- `rejouer_projections(q, …)` (module `qualikpi.rejeu_projections`) : rejeu des projections dans le temps. Coupe
  les données à des trimestres passés (retours arrivés, production et ventes faites à cette date), projette avec
  chaque méthode — `chain_ladder`, `maturity_projection`, `bayes` (`tev_bayes`) par trimestre de fabrication ;
  `tev` et `bayes (année)` par année — et compare à la réalité atteinte depuis à l'horizon. Synthèse par méthode
  et tranche de recul : erreur absolue médiane, biais, couverture des intervalles (à comparer aux 90 % annoncés),
  largeur, part des cohortes projetées ; détail cohorte par cohorte. Périmètre entier ou groupe par groupe
  (`by`, `max_groupes`), bayésien strict ou avec cascade sur toutes les données (`bayes_levels`). Avancement via
  `qualikpi.suivi`.
- `sandbox/rejeu_projections.py` : le rejeu sur les vraies données du banc d'essai (lecture seule), résultats en
  CSV dans `sandbox/rejeu_projections/` (ignoré par git).

### Corrigé
- `comparer_bayes` : ne plante plus quand le bayésien ne projette rien (colonnes bayésiennes vides).

## 0.17.5 — 2026-12-29

### Ajouté
- `qualikpi.explications.guide(nom)` : guide de réglage d'un KPI, plus long que son explication. Premier guide :
  `tev_bayes` — ce qui est projeté (`by`, `target`), où chercher la loi de délai (`levels`, ordre), fournir les
  données des niveaux du dessus (charger ne force pas : `level = CAI` avec la sculpture chargée est normal), les
  trois conditions et laquelle bloque (`level_choice`), imposer le niveau (`law_level`), âge final et T90, volumes,
  méthode, scénario, que faire quand rien n'est projeté.

## 0.17.4 — 2026-12-29

### Corrigé
- `tev_bayes` : les niveaux ne sont plus réordonnés d'après les données (0.17.2). Les données fournies sont
  souvent un extrait — une seule sculpture chargée y a une seule valeur et passait pour le niveau le plus large,
  d'où « CLUSTER_CODE → CATEGORY_TB → SCULPTURE_L ». L'ordre saisi est gardé ; un avertissement signale un ordre
  qui paraît inversé, ou deux niveaux qui ne s'emboîtent pas, seulement entre niveaux qui ont chacun au moins deux
  valeurs dans les données.

## 0.17.3 — 2026-12-29

### Corrigé
- `tev_bayes`, graphe : une cohorte ou une année sans rien d'observé (cohorte à venir, année encore incomplète en
  vue par année) n'avait pas d'entrée de légende, portée par la trace « observé » restée vide. L'entrée passe
  alors sur la projection (tirets ou pointillés).

## 0.17.2 — 2026-12-29

### Modifié
- `tev_bayes` : l'ordre de `levels` est vérifié sur les données. Des niveaux saisis dans le désordre (ex. cluster
  avant sculpture) sont remis du plus fin au plus large (plus de valeurs distinctes = plus fin), avec un
  avertissement ; avant, le niveau large était pris pour le plus fin, et le contrôle du recul comparait chaque
  niveau au mauvais voisin. Deux niveaux qui ne s'emboîtent pas (une sculpture répartie sur plusieurs clusters)
  sont signalés.

### Corrigé
- `tev_bayes`, rien de projeté (aucun niveau n'a assez de retours, de recul et de précision) : message clair
  (« Aucune projection… », avec les pistes) au lieu de « niveau habituel (— ppM …) », et le graphe affiche ce
  message au lieu d'axes vides.

## 0.17.1 — 2026-12-29

### Modifié
- Couleur fixe par année de fabrication (`qualikpi.viz.couleur_annee`) : une année a la même couleur dans la TEV,
  la TEV comparée et la vue par année de la TEV bayésienne, d'un graphe à l'autre et d'un périmètre à l'autre.
  Le rouge n'est plus donné à une année (réservé aux alertes). Les couleurs des TEV changent donc par rapport
  aux versions précédentes.

## 0.17.0 — 2026-12-29

### Modifié (à noter)
- `tev_bayes` suit la **convention d'âge de la TEV** : le point à l'âge *a* compte les retours des âges 0 à *a*
  inclus (avant : âges 0 à *a* − 1, la courbe partait de 0 et était décalée d'un trimestre vers la droite), et
  `horizon` est le dernier âge compris, comme la maturité de la TEV. **Un même `horizon` projette donc un
  trimestre de plus qu'avant** (20 = âges 0 à 20). `horizon="auto"` : dernier âge avant le T90 (même durée
  qu'avant). Colonne `horizon`, courbes (`curves`, `year_curves`), résumé par année et libellés suivent.
- `comparer_bayes` : horizons alignés sur la nouvelle convention ; les courbes bayésienne et TEV se superposent
  (même valeur à l'âge 0 pour une année mûre).

## 0.16.0 — 2026-12-29

### Ajouté
- `comparer_bayes(res, q)` (module `qualikpi.comparaison_bayes`) : projection actuelle face à la projection
  bayésienne, dans les mêmes conditions. Prend le résultat de `tev` (avec `projection=True`), `chain_ladder` ou
  `maturity_projection` et calcule `tev_bayes` (méthode rapide) avec le même périmètre, le même dénominateur, le même
  trimestre de référence, le même horizon (conventions d'âge alignées) et un intervalle à 90 % comme les méthodes
  actuelles. Renvoie la projection bayésienne, les options de son graphe (vue par année pour la TEV) et un tableau
  cohorte par cohorte : observé, actuelle (médiane, bornes), bayésienne (médiane, bornes), écart en %, intervalles
  disjoints, niveau de la loi de délai. Une cohorte trop récente pour le chain-ladder garde sa ligne avec la seule
  valeur bayésienne. `by` / `target` / `levels` / `law_level` pour apprendre la loi sur un niveau plus large.
  `comparable(res)` dit si un résultat se compare.

### Corrigé
- `tev_bayes`, graphe : la note explicative ne chevauche plus le titre de l'axe des âges (placée sous l'axe, en
  pixels, quelle que soit la hauteur du graphe).

## 0.15.4 — 2026-12-29

### Modifié
- `tev_bayes` en MCMC : le suivi avance pendant l'échantillonnage de chaque cohorte (tirages faits, toutes chaînes
  et chauffe comprises, environ cent signaux par cohorte), et non plus seulement entre deux cohortes. Le total ne
  compte que les cohortes échantillonnées (les cohortes mûres, instantanées, faussaient le temps restant). Le texte
  dit l'essai en cours (cohorte seule, ou loi du niveau retenu).
- `TEVModel.fit(rappel=…)` : rappel `(tirages faits, total)` pendant `pm.sample` (paramètre `callback` de PyMC).
- `qualikpi.suivi.signaler` : `fait` peut être fractionnaire (étape en cours).

## 0.15.3 — 2026-12-29

### Ajouté
- `qualikpi.suivi` : suivi de l'avancement des calculs longs. `with suivi(rappel): …` appelle
  `rappel(fait, total, texte)` à chaque étape ; sans `suivi`, rien n'est signalé. `tev_bayes` signale chaque
  cohorte projetée (en MCMC : avant et après l'échantillonnage de chaque cohorte), ce qui permet une barre de
  progression dans une webapp. Une erreur dans le rappel n'interrompt jamais le calcul.

## 0.15.2 — 2026-12-29

### Ajouté
- `tev_bayes`, graphe : option `show_mature=True` (`res.plot(show_mature=True)`, `to_plotly_dict(show_mature=True)`)
  pour tracer les cohortes mûres en couleur, avec leur entrée de légende, comme les cohortes en cours. Par défaut,
  elles restent en gris (contexte).

### Modifié
- `tev_bayes`, graphe : le rouge de la palette n'est plus attribué à une cohorte ordinaire ; il reste réservé aux
  cohortes au-dessus du niveau habituel.
- `tev_bayes` : `law_level` placé juste après `levels` dans les paramètres ; description précisée (la loi est
  apprise sur tous les retours du niveau imposé, CAI compris).

## 0.15.1 — 2026-12-29

### Ajouté
- `tev_bayes` : paramètre `law_level`, niveau de la loi de délai imposé (ex. `law_level="SCULPTURE_C"`, un des
  `levels`, ou `"ensemble"`). Les niveaux plus fins, `by` compris (le CAI), ne sont pas testés : `level_choice`
  les note « écarté (niveau imposé) ». Si le niveau imposé ne remplit pas les conditions (recul, volume,
  précision), la cascade remonte au niveau du dessus, avec un avertissement. Le taux de retours `p` reste propre
  à chaque groupe. Vide ou `"auto"` : cascade automatique, comme avant.
- `tev_bayes` : paramètre `exposure` (`"production"` par défaut, ou `"sales"`, comme la TEV). Avec les ventes, la
  cohorte est le mois de vente et l'âge reste compté depuis la fabrication ; utile quand un filtre de pays ou de
  zone ne s'applique qu'aux ventes (la production, sans pays, sous-estimerait le ppM). La production n'est plus
  obligatoire : `tev_bayes` tourne avec les ventes seules.

## 0.15.0 — 2026-12-28

### Ajouté
- `tev_compare` / `compare_tev` : les années de fabrication présentes d'un seul côté (ex. un CAI plus jeune que sa
  référence) sont tracées en trait fin dans leur propre graphe (côte à côte, superposé), avec la mention « non
  comparée » ; elles n'entrent toujours dans aucun calcul (ratios, écarts, valeur clé). L'avertissement dit de quel
  côté elles sont. `common_years=True` aligne les deux périmètres (seules les années communes sont tracées) ; même
  option au tracé, sans recalcul : `res.plot(common_years=True)`, `tev_compare_figures(res, common_years=True)`.
  `meta["years_only_a"]`, `meta["years_only_b"]`.

### Modifié
- `tev_compare` côte à côte : les deux graphes partagent l'axe des âges (comme celui des ppM).

## 0.14.4 — 2026-12-28

### Corrigé
- `tev_bayes` avec des colonnes aux noms de l'utilisateur (mapping, ex. `CAI` pour la référence) : le graphe en
  courbes et la vue par année restaient vides avec `by`, et les tableaux par année / calendrier gardaient le nom
  interne (`reference`). Les courbes sont maintenant rattachées à leur groupe par sa valeur, et les tableaux
  reprennent les noms de l'utilisateur.

## 0.14.3 — 2026-12-28

### Corrigé
- `tev_bayes` : `target` sans `by` n'est plus une erreur ; il est ignoré avec un avertissement (projection du
  périmètre d'un bloc).
- App d'essai : un champ resté vide d'un affichage précédent (ex. `by`) ne masque plus un pré-remplissage nouveau
  (la clé du champ suit la valeur proposée).

## 0.14.2 — 2026-12-28

### Corrigé
- Graphes TEV (classique et bayésien) : les étiquettes de fin de courbe (« valeur [bas – haut] ») restaient affichées
  quand on masquait une courbe en cliquant sur la légende. Elles sont maintenant liées à leur courbe (même groupe
  de légende) et disparaissent avec elle ; l'axe est élargi pour qu'elles restent dans le graphe.

## 0.14.1 — 2026-12-28

### Corrigé
- `tev_bayes` avec `by="SCULPTURE_C"` (ou toute colonne aussi présente dans `levels`) : erreur « Grouper … not
  1-dimensional ». La colonne est retirée des niveaux du dessus, avec un avertissement.

### Ajouté
- `tev_bayes` : paramètre `target` (un ou quelques groupes de `by` à projeter). Les autres groupes chargés servent
  seulement aux niveaux du dessus ; avertissement si seule la cible est chargée (la cascade ne peut pas monter).
- App d'essai : `tev_bayes` calcule par défaut sur tout le périmètre chargé, avec `by` et `target` préremplis sur
  l'élément choisi.

### Modifié
- Méthode rapide 3 à 4 fois plus rapide, mêmes résultats : vraisemblance calculée en une seule passe vectorielle,
  loi a posteriori de `p` sur une grille resserrée là où elle a sa masse.

## 0.14.0 — 2026-12-28

### Ajouté
- `qualikpi.alerting.banc` : banc des algorithmes d'alerte. Scénario fictif en mémoire (CAI 990001… sur de vrais
  codes), sept anomalies injectées (saut, CSBO+, dérive lente, RD nouveau, trimestre de fabrication, année de
  fabrication, taux élevé) et des témoins ; lancement de Delta N v1 / v2, CSBO+ v1, CSBO / CUSUM / EMERGENCE /
  FUNNEL / PROJECTION / COHORTE v2 sur les mêmes données ; contrôle ✅ / ❌ contre le résultat attendu, comparaison
  entre algorithmes ; réglage appliqué à chaque cas ; enregistrement et rejeu avec la liste des écarts.
- Bac à sable : page « Banc des algorithmes » (`sandbox/app_algos.py`, aussi dans `sandbox/app.py`) qui lit tes
  tables (paramètres et périmètres v2 sur Azure, BI1_R_ALERT_PARAM, référentiels en recette, clusters) et les rend
  modifiables sur une copie. Requêtes en lecture seule `sandbox/sql/banc_algos_*.sql`. Sauvegardes dans
  `sandbox/scenarios/` (ignoré par Git).

## 0.13.0 — 2026-12-28

### Ajouté
- `tev_bayes` : unité année (`unit="A"`, cohorte = toutes les fabrications de l'année).
- `tev_bayes` : scénario de fabrication. `future_production` (production à venir du périmètre, saisie par année,
  trimestre ou mois, répartie à parts égales ; non saisi = moyenne de la dernière année ; avec `by`, au prorata de la
  production de la dernière année) et `improvement` (% de baisse du nombre de retours des cohortes à venir, par
  rapport au niveau habituel). Lignes `status = "à venir"`, colonnes `production_source`, `improvement_pct`,
  `projected_returns` (+ bornes) ; paramètre `future_periods` (défaut deux ans).
- `tev_bayes` : vues additionnées (somme des simulations) : par année de fabrication (`meta["year_summary"]`,
  graphe `res.plot(view="year")`), retours attendus par période et par année calendaire (`meta["calendar"]`,
  `meta["calendar_year"]`). `qualikpi.presentation.tev_bayes_tableaux(res)`.
- App d'essai : tableaux de saisie de la production et de l'amélioration, onglet « Par année et calendrier »,
  choix de la vue et du groupe sur le graphe.

### Modifié
- `tev_bayes` : chaque groupe a ses propres tirages (graine `seed + rang du groupe`) pour que les totaux du
  périmètre aient des intervalles justes ; les résultats des groupes après le premier changent légèrement.

## 0.12.2 — 2026-12-28

### Modifié
- `tev_bayes` : la valeur clé dit ce qu'elle compte (« cohorte(s) au-dessus du niveau habituel ») et le titre
  devient « Cohortes en dérive — TEV bayésienne à H … » ; « 0 » se lisait comme « aucune cohorte calculée ».

## 0.12.1 — 2026-12-28

### Modifié
- `tev_bayes` : graphe par défaut en **courbes TEV** (ppM cumulé par âge, une courbe par cohorte : observé en
  trait plein, projection en pointillé, bande d'intervalle, étiquette de fin « projeté [bas – haut] ») avec, en
  titre, le niveau de la loi de délai et son T90. Options `group`, `cohorts`, `max_cohorts` (8 cohortes en cours
  en couleur, les autres en gris). L'ancien graphe en barres reste disponible : `kind="tev_bayes_barres"`, avec
  les valeurs projetées et leurs bornes au-dessus des barres.
- `tev_bayes` sans `by` : la phrase de synthèse dit sur quelles cohortes la loi de délai a été apprise.
- `res.plot(...)` transmet `group`, `cohorts`, `max_cohorts` aux graphes spécifiques.

## 0.12.0 — 2026-12-27

### Ajouté
- `tev_bayes` : **cascade de niveaux pour la loi de délai** (forme de la courbe des délais). Paramètre `levels`
  (défaut `["SCULPTURE_C", "CLUSTER_RESULT"]`, ex. `["SCULPTURE_C", "PCP"]`) : du groupe `by` (CAI) à l'ensemble
  des données, la loi est prise au niveau le plus fin qui remplit trois conditions, chacune réglable :
  recul ≥ `recul_min` × T90 du niveau du dessus (0,5), au moins `min_returns` retours (10) et T90 connu à
  ± `precision_max` (0,2). Le niveau de retours `p` reste propre au CAI. Colonnes `level`, `level_value`, `t90`,
  `level_choice` (détail des conditions) ; `meta["levels_used"]`.
- `tev_bayes(horizon="auto")` : projection jusqu'à la maturité (T90) de la loi retenue ; colonne `horizon`.
- `qualikpi.bayes.age_quantile` (T90 et autres quantiles d'âge) et `incertitude_t90`.

### Modifié
- `tev_bayes` : `min_returns` passe de 20 à 10 (la condition de précision devient le garde-fou principal) ; un
  groupe trop pauvre ne prend plus seulement la loi de l'ensemble, il suit la cascade.
- App de test (`sandbox/app_banc.py`) : le champ `levels` liste les colonnes disponibles.

## 0.11.0 — 2026-12-27

### Ajouté
- **Projection TEV bayésienne** : KPI `tev_bayes`, en plus de `chain_ladder` et `maturity_projection` (inchangés).
  Modèle du `TEVModel` de bibeye : proportion `p` de pneus qui reviendront × délai de retour Weibull, censure des
  pneus pas encore revenus. Cohortes et âges en trimestres ou en mois (`unit`), intervalles au niveau `confidence`
  (95 % par défaut) sur le ppM projeté, le taux sous-jacent et `p`, courbes par âge dans `meta["curves"]`.
  - `method="rapide"` (défaut, sans PyMC) : Bayes empirique, forme / échelle communes au groupe, `p` par cohorte
    ramené vers le groupe, loi a posteriori exacte sur une grille.
  - `method="mcmc"` : `TEVModel` par cohorte, repli automatique en cas de non-convergence (R-hat, ESS,
    divergences) ou de cohorte trop jeune : forme / échelle du groupe, puis méthode rapide ; méthode réellement
    utilisée dans les colonnes `method`, `level`, `convergence`.
  - Groupe avec trop peu de retours : loi de délai de l'ensemble du périmètre (`level="ensemble"`).
  - Graphe `tev_bayes` (observé + à venir, intervalle, contour gris pour les replis).
- Module `qualikpi.bayes` : `TEVModel` repris de bibeye et corrigé (`approx=True` lève une erreur au lieu de la
  renvoyer, Metropolis sans paramètres refusés, `coarse_fit` robuste, priors sans `eval` : valeur fixe ou
  `(loi, paramètres)`, diagnostics de convergence, échantillonnage par défaut 4 × (1 000 + 1 000)) ;
  `beta_fitter` et `lognormal_fitter` avec garde-fous ; `bernard_cdf` (ancien `kaplan_meier_cdf` en comptages).
- Dépendance facultative `qualikpi[bayes]` (PyMC, ArviZ), nécessaire seulement pour `method="mcmc"`.

## 0.10.0 — 2026-12-26

### Ajouté
- `mix_rate(rate="iqle")` : décomposition de l'IQLE / IQLP (volume = moyenne des 3 dernières fenêtres, comme
  `iqle`) au lieu du ppM simple ; `analyse_package` l'utilise, ses barres valent donc l'IQLE de sa section IQLE.
- `funnel(highlight=...)` : élément(s) mis en évidence (point jaune cerclé, avec son nom), comme la loi L. Dans
  `analyse_package`, le funnel et la loi L surlignent la cible du périmètre (ex. le CAI analysé).
- **Analyse fabrication : CGL, composants, matières.** Deux nouvelles tables canoniques, `cgl_production`
  (production par CGL × usine × mois, ex. BI1_F_PROD_CGL) et `cgl_components` (nomenclature, ex.
  BI1_R_CGL_COMPONENT), et deux colonnes de retours, `cgl` et `macro_cgl` (code retenu : CGL, sinon MACRO).
  - KPI `cgl_completion` (remplissage CGL / MACRO, part exploitable), `cgl_production_check` (PROD_CGL contre
    F_PRODUCTION) et `cgl_materials` (funnel des matières de chaque composant).
  - `analyse_cgl` (`qualikpi/report_cgl.py`) : bilan complet d'un périmètre (mêmes sorties que `analyse_package`),
    avec IQLP / TEV / funnel / loi L recalculés avec PROD_CGL.
  - Outils `cgl_returns`, `cgl_tables`, `material_tables` pour réutiliser tous les KPI au niveau CGL ou matière.
  - Graphes `cgl_completion`, `prod_compare`, `prod_gaps`, `material_map`, `material_treemap`.
  - Données fictives `make_synthetic_cgl()` / `ROLES_CGL` ; affichage Streamlit
    `qualikpi.integrations.streamlit.afficher_rapport`.
  - Requêtes du banc d'essai : `sandbox/sql/prod_cgl.sql`, `sandbox/sql/cgl_composants.sql`, colonnes `CGL_C` /
    `MACRO_CGL_C` dans `retours.sql`.

## 0.9.0 — 2026-12-20

### Modifié (incompatible)
- **Plus de maille « family » par défaut cachée.** La librairie n'impose aucun nom de colonne de regroupement :
  `by` et `within` acceptent n'importe quelle colonne de vos données (`reference`, `pcp`, `sculpture`…).
  - `law_l`, `mix_rate`, `tev_compare` : `by` est désormais **obligatoire** (message clair s'il manque).
  - Dive-in (`criteria_screening`, `influential_strata`, `criteria_correlation`, `returns_flow`, `split_target`) et
    `analyse_package` : `within` vaut `None` par défaut (témoin = tous les autres retours) ; passer `within="pcp"`
    pour comparer au sein d'un groupe.

### Ajouté
- Graphe de la **loi L** au format de la webapp ATB (`kind="law_l"`, nouveau graphe par défaut de `law_l`) : nuage
  log-log ppM × retours, une bulle par élément (taille ∝ √ventes, numéro = rang), droite des moyennes et droite
  +3σ. Paramètre `highlight` (au calcul ou au tracé : `res.plot(highlight="123456")`) pour mettre un ou plusieurs
  éléments en jaune. Avec un seul élément au-dessus du seuil, le graphe affiche la bulle, la droite des moyennes
  et une note (σ, FctL, rang et +3σ non calculables) au lieu de rester vide.
- `law_l` ne plante plus quand aucun élément du périmètre n'a de retour sur la dernière année glissante
  (µRet = 0) : tableau sans score, avertissement qui donne la fenêtre et conseille un `ref_quarter` plus ancien.
- **Maturité en trimestres** (`qualikpi/maturite.py`) : `maturity_projection` et `latent_exposure` prennent
  `maturity_quarters` (au lieu de `maturity` en mois), `production_changepoint` prend `age_quarters` (au lieu de
  `age_months`), `cohort_curves` compte l'âge en trimestres. `maturity_quarters="auto"` : âge auquel 90 % des
  retours sont arrivés, estimé par une loi de Weibull tronquée (corrige le manque de recul).
- **TEV projetée** : `tev(projection=True)` prolonge chaque année incomplète jusqu'à la maturité (chain-ladder,
  ou Bornhuetter-Ferguson pour les années jeunes), avec un intervalle à 90 % (bootstrap + aléa de Poisson).
  Graphe : pointillés, bande transparente, étiquette « année ≈ ppM [bas–haut] », trait de maturité.
- **IQLE / IQLP projeté** : `iqle(projection=True | "maturity")` ajoute à chaque année glissante l'IQLE une fois
  arrivés tous les retours des ventes du dénominateur (◆ + intervalle 90 %) ; `projection="next_year"` prévoit les
  `forecast_years` (1 à 5) années glissantes suivantes (barres hachurées). Profil de délai mesuré sur tout le
  périmètre, appliqué à chaque groupe ; le tableau ATB (`iqle_pivot`) affiche un bloc « IQLE À MATURITÉ » ou des colonnes « (prévision) »
  (`projection=False` pour les masquer).
- **Scénarios** (`iqle` en prévision, `tev`) : `future_volume` (volume annuel, `"+5%"` par an, ou par année /
  trimestre : `"2027: 1200000; 2028Q1: 300000"`), `improvement_pct` (% de retours en moins) à partir de
  `improvement_from` — uniquement sur ce qui sera vendu ou fabriqué, jamais sur l'existant. `tev(forecast_years=n)`
  ajoute les années de fabrication futures en tirets (« 2027 (scénario) »). Intervalle : dispersion réelle du ppM
  final des années mûres + aléa de Poisson. Donner un scénario active la projection.
- `qualikpi.alerting` v2 : Delta N en **méthode STAT par défaut** (3 écarts-types, 3 retours le dernier mois) ; reprise du paramétrage v1 en STAT (seuil v1 gardé dans THRESHOLD), CSBO+ reste FIXE.
- `qualikpi.alerting.dataiku_dss.rejouer_dataiku` : `version` (v1 ou v2), `version_base` « v1-recalcul », `sans_historique`, sortie `regles` (plan de test Dataiku).
- `qualikpi.alerting` v2 : **fenêtres harmonisées** (18 mois en date de retour pour Delta N, CUSUM, EMERGENCE,
  COHORTE et FUNNEL, une seule lecture partagée ; colonne RETURN_MONTH) ; CUSUM, EMERGENCE et COHORTE **à âge
  égal** (attendu par tranche d'âge, part de référence lissée, variance avec l'incertitude de la référence) ;
  FUNNEL sur 18 mois, présenté comme taux brut ; PROJECTION lit des retours **agrégés dans Oracle**
  (`sql/v2/retours_projection_v2.sql`) ; durée de chaque étape affichée.
- `qualikpi.alerting` v2 : algorithmes **COHORTE** (trimestre de fabrication anormal, retours seuls), **FUNNEL**
  (taux de retour / ventes contre le cluster, limites selon le volume) et **PROJECTION** (cohortes récentes contre le
  cluster au même âge, ppM projeté à maturité avec la courbe du cluster) ; lecture des ventes
  (`sql/v2/ventes_alertes_v2.sql`) ; colonnes FUNNEL, PROJECTION, COHORTE dans la synthèse ; un algorithme coupé
  partout ne lit pas ses données. Ménage : options `--methode-defaut`, `--z`, `--seuil`, `--min-retours` retirées
  (les seuils se règlent dans alert_param_v2).
- `qualikpi.alerting` rejeu : `--base v1-recalcul` (comparer à la v1 recalculée le même jour), `--sans-historique`, colonne `RULES_BASE` (algorithmes v1 de chaque alerte).
- `qualikpi.alerting` v2 : **maille CAI × zone comme la v1** (le pays est retiré), **référence Delta N = le cluster
  sans le CAI** (sinon la catégorie TB × ligne produit sans le CAI), filtres `CAI` et `RD_DAMAGE_GROUP_C` dans les paramètres (à la place de
  `COUNTRY_C`), `*` = toutes les valeurs, une ligne sur un CAI précis l'emporte toujours (niveau produit le plus
  fin d'abord). Tables v2 sans COUNTRY_C ni COUNTRIES : relancer creer_tables_v2.sql / --initialiser-tables-v2.
- `qualikpi.alerting` v2 : `--forcer-methode` (même méthode Delta N partout, sans modifier les paramètres), `--diagnostic FICHIER.csv` (toutes les cases Delta N avec leurs z), CUSUM et EMERGENCE disent pourquoi ils ne trouvent rien.
- `qualikpi.alerting.stockage` : tables v2 **en CSV hors d'Oracle** (dossier local ou Azure Data Lake Gen2), retours
  toujours lus dans Oracle ; `--tables-v2`, `--clusters`, `--initialiser-tables-v2`, `--effacer-jour` ; mêmes
  briques pour les datasets Dataiku.
- `qualikpi.alerting.dataiku_dss` : run v2 **dans Dataiku** (lecture Oracle par le nom de la connexion Dataiku,
  entrées lisibles dans des datasets, résultats écrits en historique dans des datasets du projet), rejeu et
  comparaison à la production, reprise du paramétrage v1 ; recettes d'exemple `examples/dataiku_alerting_v2.py`.
- `qualikpi.alerting` v2 : algorithmes **CUSUM** (hausse durable de la part d'un groupe de dommage contre le
  passé du CAI) et **EMERGENCE** (groupe de dommage qui émerge sur 3 mois contre les 12 précédents, ou nouveau),
  maille CAI × zone × RD × vie ; **choix des algorithmes par périmètre** (`BI1_R_ALERT_SCOPE_V2`, aucune ligne =
  tous) ; une ligne par algorithme déclenché (`BI1_F_ALERT_RULE_V2`) et **synthèse** (`BI1_F_ALERT_BOARD_V2` :
  `RULES_TRIGGERED`, `NB_RULES`, pays, valeur de chaque algorithme). `calculer_alertes(version="v2")` renvoie
  désormais (détail, synthèse, règles). Colonne de réglage vide : défaut propre à l'algorithme.
- `qualikpi.alerting` **v2** (`run_alert --version v2`, la v1 reste par défaut) : maille pays, paramétrage
  `BI1_R_ALERT_PARAM_V2` (filtres cumulables ligne produit / catégorie / sculpture / cluster / zone / pays / ARD /
  vie, la ligne la plus précise s'applique, exclusion par ACTIVE = 0), référence Delta N sans le CAI, méthode
  **STAT** (z avec surdispersion, 6 trimestres et dernier mois) ou FIXE, tables `_V2`, script de création
  `sql/v2/creer_tables_v2.sql`. Rejeu de plusieurs semaines, v2 comparée à la production v1.
- `qualikpi.alerting` : **rejeu** d'un run passé et comparaison avec les alertes écrites en base ce jour-là
  (`run_alert --rejouer JJ/MM/AAAA [--sortie dossier]`, `rejouer`, `rejouer_et_comparer`, `SourceAuJour`).
- **`qualikpi.alerting`** : reprise du run d'alerte de bibeye (`run_alert`, branche master) — règles Delta N
  et CSBO+, contexte des retours, écriture dans `BI1_F_ALERT_DELTA_N` et `BI1_F_ALERT_BOARD`. Noms de colonnes
  Oracle, requêtes dans `qualikpi/alerting/sql/`, connexion oracledb sans identifiant dans le repo, une
  transaction + journal pour annuler. Commande `run_alert`, extra `pip install -e ".[alerting]"`. Validée sur la
  recette (mêmes alertes que bibeye master, requêtes comprises). Détails : `docs/ALERTING.md`.
- Banc : table des clusters (CSV sur Azure Data Lake Gen2, `CAI` -> `CLUSTER_RESULT`) ajoutée aux retours,
  ventes et production (`sandbox/donnees_azure.py`, configuration `sandbox/azure_config.py` non versionnée,
  connexion par le compte Azure). Niveau d'analyse `CLUSTER_RESULT`, champ « Clusters chargés », code complet
  de l'appel. Extra `pip install -e .[azure]`.
- `chain_ladder` : les cohortes mûres finies au-dessus du niveau habituel (même règle : borne basse de
  l'intervalle au-dessus) sont signalées en orange (colonne `finished_above`, `meta["finished_above"]`, phrase
  de synthèse). La valeur clé compte toujours les cohortes en cours (rouges).
- Correction : une colonne de mois AAAAMM numérique contenant une valeur d'une autre forme (0, 9999…) était lue
  comme un temps Unix (toutes les dates en 1970-01). Ces valeurs deviennent des dates inconnues ; AAAAMMJJ est
  aussi reconnu.
- **Simulation d'amélioration sur la loi L et le funnel plot** : `improve` (un ou plusieurs éléments de `by` : CAI,
  sculpture…) et `improvement_pct`, ou un % par élément (`improve="753125: 30; 552938: 50"`). Retours et ppM des
  éléments baissés de X %, droites / limites, rangs et statuts recalculés ; colonnes `*_sim` (loi L) ou
  `ppm_before` / `status_before` (funnel) ; graphe : cercle vide = position actuelle, flèche verte vers la
  position simulée (bulle jaune).
- `maturity_share` (0,9 par défaut) sur `iqle`, `tev`, `maturity_projection`, `latent_exposure` : avec
  `maturity_quarters="auto"`, part des retours arrivés qui définit la maturité (0,99 = presque tous).
- `qualikpi.traceur.colonnes_utilisees(q, nom, **params)` : calcule le KPI en relevant les colonnes réellement
  lues, table par table, aux noms de l'utilisateur (suit les paramètres : by, within, code…). Le banc les marque
  🔴 et les met en tête des tableaux d'entrée.
- **Noms de colonnes de l'utilisateur partout** (`qualikpi/noms.py`) : avec un mapping (ex. `{"returns":
  {"reference": "CAI"}}`), on appelle `q.law_l(by="CAI")` et les résultats (tableau, paramètres, graphe,
  libellés, avertissements, erreurs, bilan `analyse_package`) affichent `CAI`. Un rôle peut additionner
  plusieurs colonnes (quantité vendue = 3 colonnes) ; les mois AAAAMM sont convertis (999912 -> date inconnue).
- Bac à sable : requêtes SQL sans alias (noms Oracle), rôles déclarés une seule fois dans `donnees_sql.ROLES`.
- `jinja2` ajouté aux dépendances (tableaux colorés de `presentation`) ; tests des graphes Plotly mis à jour
  pour les KPI dont la maille est désormais obligatoire.
- Graphes : un code fait de chiffres (CAI `'753125'`, pays `'001'`…) est toujours affiché comme une catégorie
  (une barre par code) et non comme un nombre (`viz.axes_codes_en_categories`, aussi appliqué par `res.plot()`).
- Dive-in et `tev_compare` : un code donné en nombre (`target=753125`) retrouve le code texte `'753125'` au lieu
  de planter (`as_list` accepte une valeur seule de n'importe quel type).
- `mix_rate` accepte une colonne présente seulement dans les retours (ex. `by="root_cause"`) : contribution de
  chaque valeur à l'évolution du ppM (pas d'effet mix, `meta["mode"] = "contribution"`). Cascade : vrais ppM
  avant / après, axe qui montre tout le chemin, sans les barres mix et interaction dans ce mode.
- `qualikpi.explications` : explication en clair de chaque KPI (à quoi il sert, calcul avec un exemple chiffré,
  lecture) : `explication("iqle")` renvoie du Markdown ; un test vérifie que chaque KPI en a une.
- `tev_compare` : paramètre `b_by` pour comparer un CAI à sa sculpture (ou famille…) sans lui
  (`by="reference", a="753125", b_by="sculpture"` ; B ne contient jamais A) ; la détection d'écart devient
  une option `drift` (éteinte par défaut ; `compare_tev(..., drift=True)` garde l'ancien comportement).
- `presentation.tev_compare_recap(res, returns, freq)` : retours par période de A et de B côte à côte.
- Titre du graphe TEV : « TEV - ref 2025Q2 » (le libellé de la valeur clé ne change pas).
- `presentation.tev_recap(returns, freq="M"|"Q")` : tableau qui accompagne la TEV, retours par mois ou trimestre
  comptés par date de retour et par date de fabrication (périodes vides à 0).
- `qualikpi/presentation.py` : tableau IQLE / IQLP au format de la webapp ATB — `iqle_pivot` (TOTAL puis détail,
  blocs SALES ou PRODUCTION / RETURNS / IQLE ou IQLP, année glissante la plus récente à droite), `iqle_couleurs`
  (couleurs par colonne, indépendantes de l'outil d'affichage), `iqle_style` et `iqle_html` (export HTML coloré).

## 0.8.0 — 2026-12-16

### Ajouté
- **Analyses de diagnostic** (`qualikpi/kpis/analyses.py`), chacune avec son graphe et sa phrase de synthèse :
  `funnel` (funnel plot), `mix_rate` (effet mix / effet taux), `production_changepoint` (rupture par mois de
  fabrication), `cusum` (détection précoce, seuil calibré par simulation), `anomaly_matrix` (problème local
  CAI × zone), `chain_ladder` (projection des retours à venir, intervalle 90 %), `defect_emergence` (codes défaut en
  émergence), `seasonality` (profil saisonnier et mois hors norme).
- **Dive-in** (`qualikpi/kpis/divein.py`) sur les colonnes de critères de la table des retours :
  `criteria_screening`, `influential_strata`, `criteria_correlation`, `returns_flow` (Sankey), `split_target`.
- **Package d'analyse** (`qualikpi/report.py`) : `analyse_package(q, perimeter=…)` lance jusqu'à 14 analyses,
  compare le périmètre au reste de sa famille, classe les points clés en sigma (rouge ≥ 3σ, orange ≥ 2σ) et produit
  un rapport HTML, markdown ou JSON (`AnalysisReport`, `Insight`). Action `package` dans l'outil d'agent Dataiku.
- Graphes spécifiques (`qualikpi/figures.py`) déclarés par `@register_figure` : funnel, cascade, rupture, CUSUM,
  matrice, chain-ladder, pente, saisonnalité, classement des critères, strates, corrélations, Sankey.
- Outils statistiques partagés (`qualikpi/kpis/_stats.py`) : conversion p-value → sigma, tests de Poisson,
  comparaison de deux taux, V de Cramér.
- La loi L a maintenant une phrase de synthèse (`meta["headline"]`).
- Exemples `exemple_analyses.py`, `exemple_dive_in.py`, `exemple_package.py` ; 12 vignettes dans la galerie ; tests.

## 0.7.0 — 2026-12-16

### Ajouté
- KPI `tev_compare` : comparaison de deux TEV directement à partir des tables (`by`, `a`, `b` ; B = tout le reste
  par défaut). Disponible pour les agents Dataiku et dans `docs/REFERENCE.md` et la galerie.
- `CHANGELOG.md` ; check-list « Ajouter un KPI » dans le README.
- Test `tests/test_docs.py` : chaque fonction exportée et chaque KPI doivent être documentés dans le README,
  et `docs/REFERENCE.md` doit couvrir tous les KPI.

- `meta["headline"]` : phrase de synthèse affichée sous le titre dans `to_markdown()` (donc lue par les agents),
  renseignée par `tev(drift=True)` et la comparaison de TEV, même sans dérive ni écart.
- README : section « Fonctions outils » pour les fonctions exportées qui n'étaient pas documentées.

### Modifié
- README : la ligne `tev` du catalogue mentionne l'option de dérive ; nouvelle ligne `tev_compare`.

## 0.6.0 — 2026-12-16

### Ajouté
- `compare_tev(a, b, labels, ratio_threshold, alpha, persistence, layouts)` : compare un TEV A à un TEV de
  référence B (seul le sens « A plus haut que B » est signalé). `gap_summary(cmp)` (année + commentaire),
  `meta["gap_headline"]`, `tev_compare_figures(cmp)`.
- Trois graphes de comparaison au choix via `layouts` : côte à côte, superposé, carte des écarts.
- Graphe Plotly `kind="tev"` : trait plein sur les âges complets, pointillé ensuite.

## 0.5.1 — 2026-12-16

### Ajouté
- Résumé des dérives TEV : `drift_summary(res)` (une ligne par année avec commentaire) et
  `meta["drift_headline"]` (phrase de synthèse).

## 0.5.0 — 2026-12-16

### Ajouté
- Détection de dérive sur le TEV : `tev(drift=True, drift_ratio=1.5, drift_alpha=0.01, drift_persistence=2,
  drift_min_returns=5)` et `tev_drift(table)`. Bulle sur les années en dérive, aucune sinon.
- Bulles (`highlights`) gérées par `to_plotly_dict()` et `plot()`.

### Modifié
- CI GitHub : image `ubuntu-22.04` pour continuer à tester Python 3.9.

## 0.4.0 — 2026-12-15

### Ajouté
- KPI de taux de retour ATB : `iqle` (IQLE / IQLP), `law_l` (+ `law_l_scores`), `tev`, `constant_exposure`,
  et les outils `parse_quarter`, `tev_limits`.
- Exemple `examples/taux_retour_atb.py`.

## 0.3.0

Version de départ du dépôt GitHub.
