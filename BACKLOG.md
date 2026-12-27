# Backlog qualikpi

Idées validées, pas encore planifiées. Une section par sujet ; l'ordre ne fixe pas de priorité.

## Alerting : boucle de retour (calibration des seuils)

- **But** : les statuts saisis dans la webapp ATB (vraie alerte / fausse alerte) servent à recalibrer les seuils
  de chaque algorithme par périmètre, au lieu de seuils fixés à la main.
- Entrées : historique des alertes v2 (`BI1_F_ALERT_BOARD_V2`, `BI1_F_ALERT_RULE_V2`) et leurs statuts (dépend du
  suivi des alertes de la webapp).
- Sorties : proposition de `Z_THRESHOLD` / `THRESHOLD` / `MIN_RETURNS` par ligne de `alert_param_v2`, avec le
  taux de vraies alertes et le nombre d'alertes attendus. Rien n'est appliqué sans validation.
- Indicateurs : précision (part de vraies alertes), alertes manquées connues (incidents confirmés sans alerte),
  volume d'alertes par mois.
- Prérequis : assez d'alertes qualifiées par périmètre ; sinon, mise en commun au niveau supérieur
  (cluster → catégorie TB → ligne produit).

## PRIORITAIRE — Moteur bayésien hiérarchique (transverse)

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

## Apprendre des actions passées (ML)

- **Donnée de départ** : la base où sont enregistrées les actions menées suite aux dérives. Chaque action sert
  d'étiquette : alerte suivie d'une action = dérive confirmée ; alerte sans action = probablement non.
- **Emplacement** : dans qualikpi, module `qualikpi/apprentissage` avec dépendances en option
  (`pip install qualikpi[ml]`), pour garder la librairie légère. Entraînement et stockage des modèles dans un
  projet Dataiku. Un repo séparé seulement si le deep learning ou les modèles deviennent lourds.
- **Étapes selon le volume de cas** :
  1. dès quelques dizaines de cas : **recherche de cas similaires** (signature de la dérive : RD, zone, type de
     vie, profil de kilométrage, usine, CGL et matières, forme de la courbe TEV, algorithmes déclenchés) ;
     pour une nouvelle alerte, les cas passés les plus proches, les actions menées et leur résultat ;
     explicable ;
  2. quelques centaines de cas positifs : **classifieur** (gradient boosting, LightGBM) de la probabilité
     qu'une alerte mène à une action ; même travail que la boucle de retour ;
  3. plusieurs centaines à milliers de cas avec cause codifiée : **classifieur de catégorie de cause**
     (matière, process, usine, usage client…) pour orienter l'enquête.
- **Deep learning** : seulement via des modèles déjà entraînés (embeddings des photos, comme l'agent DOVE, et
  des textes : commentaires des retours, descriptions d'actions), pour enrichir la recherche de cas similaires.
  Pas d'entraînement d'un réseau à partir de zéro avec peu de cas.
- **À vérifier dans la base d'actions** : nombre de lignes ; lien de chaque action à l'alerte ou au périmètre de
  départ (CAI ou sculpture, zone, RD, date) ; cause dans une liste fermée plutôt qu'en texte libre ; résultat de
  l'action (efficace ou non), aussi utile pour la vérification d'efficacité.
- **Usage dans la webapp** : alimente la base de connaissances (cas similaires) et l'agent qui mène l'enquête.
