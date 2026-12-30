"""Explications des KPI, en clair, pour l'utilisateur métier (Markdown).

Une entrée par KPI : à quoi il sert, comment il est calculé (avec un petit exemple chiffré si utile) et
comment lire le résultat. Utilisable tel quel dans une webapp (``st.markdown(explication("tev"))``).

    from qualikpi.explications import explication
    texte = explication("iqle")
"""
from __future__ import annotations

EXPLICATIONS: dict[str, str] = {

    # ------------------------------------------------------------------ taux de retour
    "ppm": """
**À quoi ça sert** : le taux de retour de base. Combien de pneus reviennent pour un million vendus (ou produits) ?

**Calcul** : ppM = retours ÷ volume × 1 000 000.
> 30 retours pour 120 000 pneus vendus → 30 ÷ 120 000 × 1 000 000 = **250 ppM**.

Option `parent` : pour un petit CAI, le ppM est « tiré » vers celui de sa famille, pour éviter qu'un seul retour
sur 500 pneus affiche 2 000 ppM.

**Lecture** : plus c'est haut, plus le produit revient. À comparer à volume comparable : sur un petit volume, le ppM
bouge beaucoup par hasard.
""",

    "iqle": """
**À quoi ça sert** : l'indicateur qualité de référence ATB. Le ppM sur 12 mois glissants, avec des ventes lissées
sur 3 ans pour tenir compte du temps entre la vente et le retour. IQLP = la même chose avec la production.

**Calcul** pour une année glissante (les 12 mois qui finissent au trimestre de référence) :
- retours = retours reçus pendant ces 12 mois ;
- volume = moyenne des ventes de cette année glissante et des deux précédentes ;
- IQLE = retours ÷ volume × 1 000 000.
> 30 retours ; ventes des 3 dernières années glissantes : 100 000, 120 000, 110 000 → moyenne 110 000
> → 30 ÷ 110 000 × 1 000 000 = **273 ppM**.

On recommence en reculant de 12 mois pour chaque année glissante précédente.

**Lecture** : le tableau ATB donne une colonne par année glissante (la plus récente à droite). Un IQLE qui monte
d'une année sur l'autre = la qualité perçue se dégrade.

Option `projection` : `'maturity'` (défaut si `True`) = l'IQLE une fois arrivés **tous** les retours des ventes du
dénominateur (◆ sur le graphe) ; `'next_year'` = prévision des années glissantes suivantes (barres hachurées,
`forecast_years` = 1 à 5). Les deux avec un intervalle à 90 %.

**Scénario** (prévision) : `future_volume` (volume à venir) et `improvement_pct` (% de retours en moins sur ce qui
sera vendu à partir de `improvement_from`, jamais sur l'existant).
> −20 % dès 2027Q1 : ≈ 480 puis 420 puis 390 ppM, au rythme du renouvellement des 3 ans de ventes.
""",

    "law_l": """
**À quoi ça sert** : repérer, parmi plusieurs éléments (CAI, PCP, sculptures…), ceux qui sortent du lot à la fois
en **nombre de retours** et en **taux** (ppM). Un élément n'est pas suspect juste parce qu'il a beaucoup de retours
(il peut être très vendu) ni juste parce qu'il a un ppM élevé (il peut avoir 1 retour sur 500 pneus).

**Calcul** (valeurs IQLE de la dernière année glissante, éléments vendus à plus de `sales_threshold`) :
- µRet = retours moyens des éléments, µppM = ppM de l'ensemble ;
- la **droite des moyennes** relie (0 ppM ; µRet retours) à (µppM ; 0 retour) ;
- distance = écart de chaque élément à cette droite ; σL = écart-type de ces distances ;
- FctL = distance ÷ σL, et le rang classe les éléments du plus au moins éloigné.
> µRet = 20 retours, µppM = 500 ppM. Un CAI avec 40 retours et 1 000 ppM est au double des deux moyennes :
> il est loin au-dessus de la droite → FctL élevé, rang 1.

**Lecture** : les bulles (taille = ventes, numéro = rang) au-dessus de la droite rouge **+3σ** sont nettement
anormales ; FctL > 2 mérite un regard. Graphe en échelle log.

**Simulation** : `improve='753125: 30'` (ou `improve='753125, 552938'` + `improvement_pct=30`) = « et si ce CAI
avait 30 % de retours en moins ? » : flèche de sa position actuelle vers la nouvelle, rangs recalculés.
""",

    "tev": """
**À quoi ça sert** : suivre comment les retours d'une année de fabrication s'accumulent avec l'âge des pneus, et
comparer les années entre elles **au même âge**.

**Calcul** : pour chaque année de fabrication et chaque âge (trimestres entre fabrication et retour) :
ppM cumulé = retours cumulés jusqu'à cet âge ÷ volume de l'année × 1 000 000.
> Année 2023 : 200 000 pneus. 60 retours au total dans les 4 premiers trimestres → 60 ÷ 200 000 × 1 000 000
> = **300 ppM** à l'âge 4.

Trait plein = âges où tous les retours sont connus ; pointillé = année encore incomplète (des retours peuvent
encore arriver).

Option `projection=True` : chaque année incomplète est prolongée (pointillés fins) jusqu'à la maturité, avec une
bande d'incertitude à 90 %. La maturité (`maturity_quarters`, `'auto'` par défaut) est l'âge auquel 90 % des
retours sont arrivés sur les années anciennes (`maturity_share=0.99` : presque tous).
> 2025 est à 225 ppM après 3 trimestres ; d'habitude, à cet âge, la moitié des retours est arrivée → environ
> **450 ppM** à maturité, entre 400 et 480 selon l'incertitude.

Scénario (`future_volume`, `improvement_pct`…) : années futures en tirets = niveau habituel × (1 − amélioration).

**Lecture** : une courbe plus haute qu'une autre au même âge = cette année de fabrication retourne plus.
Option `drift` : signale automatiquement une année qui décroche des autres.
""",

    "tev_compare": """
**À quoi ça sert** : comparer la TEV d'un périmètre **A** (ex. un CAI) à celle d'une **référence B** (ex. sa
sculpture sans lui), année de fabrication par année, au même âge.

**Calcul** : on calcule la TEV de A et celle de B, puis pour chaque année et chaque âge :
ratio = ppM cumulé de A ÷ ppM cumulé de B.
> À 8 trimestres, l'année 2022 de A est à 600 ppM, celle de B à 200 ppM → **×3**.

L'écart global (valeur affichée) compare A à ce qu'il aurait eu avec les taux de B, toutes années confondues.
Option `drift` : une année est signalée si le ratio dépasse `ratio_threshold` (×1,5), de façon significative,
pendant `persistence` âges de suite.

**Lecture** : ×1 = A se comporte comme sa référence ; ×2 = deux fois plus de retours à âge égal.
""",

    "constant_exposure": """
**À quoi ça sert** : comparer des périodes entre elles à **recul identique**. Une période récente a forcément
moins de retours qu'une ancienne, simplement parce que ses pneus ont moins roulé.

**Calcul** : pour un recul de e trimestres, ppM = retours d'âge ≤ e ÷ volume de la période × 1 000 000, et on ne
garde que les périodes qui ont déjà au moins e trimestres de recul. La période est le trimestre de vente (ventes)
ou de fabrication (production).
> Recul 3 trimestres : la période 2024Q1 a 15 retours d'âge 0 à 3 pour 50 000 pneus → **300 ppM**. 2024Q3
> n'est pas encore affichée si le trimestre de référence est 2025Q1 (que 2 trimestres de recul).

**Lecture** : une courbe par recul (1, 3, 5, 7, 12 trimestres). Si la courbe d'un même recul monte avec le
temps, la qualité se dégrade réellement.
""",

    # ------------------------------------------------------------------ socle
    "nff_rate": """
**À quoi ça sert** : part des retours expertisés **sans défaut constaté** (NFF). Un taux élevé signale un mauvais
usage, une notice peu claire ou une politique commerciale trop souple, pas un problème de fabrication.

**Calcul** : NFF = retours sans défaut ÷ retours expertisés.
> 80 retours expertisés, 20 sans défaut → **25 %**.
""",

    "cost_of_poor_quality": """
**À quoi ça sert** : ce que coûtent les retours.

**Calcul** : somme des coûts de retour ; si le chiffre d'affaires est fourni, part du CA.
> 150 000 € de coûts pour 10 M€ de CA → **1,5 %** du CA.
""",

    "concentration": """
**À quoi ça sert** : savoir si les retours viennent de quelques causes (on peut agir vite) ou sont éparpillés.

**Calcul** : causes triées de la plus à la moins fréquente (Pareto), nombre de causes qui font 80 % des retours,
et indice de Gini (0 = retours répartis sur toutes les causes, 1 = une seule cause).
> 3 causes sur 40 font 80 % des retours → problème **concentré**, priorité claire.
""",

    "closure_time": """
**À quoi ça sert** : mesurer la vitesse de traitement des dossiers de retour.

**Calcul** : délai entre la réception du retour et la clôture du dossier : médiane (la moitié des dossiers est
plus rapide) et P90 (90 % des dossiers sont plus rapides), plus l'âge des dossiers encore ouverts.
> Médiane 12 jours, P90 45 jours : la plupart vont vite, mais 1 dossier sur 10 dépasse un mois et demi.
""",

    "causal_resolution_rate": """
**À quoi ça sert** : savoir jusqu'où on sait remonter la cause des retours (cause, étape, machine, lot…).

**Calcul** : pour chaque niveau, part des retours renseignés à ce niveau **et** à tous les niveaux précédents.
> 90 % ont une cause, 60 % une cause et une étape, 20 % jusqu'à la machine : la traçabilité se perd après l'étape.
""",

    # ------------------------------------------------------------------ diagnostic
    "funnel": """
**À quoi ça sert** : dire quels éléments ont un taux **vraiment** anormal compte tenu de leur volume. Un petit CAI
peut avoir un ppM élevé par simple hasard.

**Calcul** : chaque élément est placé selon son volume (axe horizontal) et son ppM sur 12 mois. Autour du ppM
moyen, deux limites (95 % et 99,8 %) s'écartent quand le volume diminue : plus le volume est petit, plus il faut
un gros écart pour être signalé.
> Moyenne 300 ppM. Un CAI à 900 ppM sur 2 000 pneus (≈ 2 retours) reste dans l'entonnoir ; un CAI à 600 ppM sur
> 500 000 pneus en sort largement.

**Lecture** : les points au-dessus de la limite 99,8 % sont à traiter en priorité.

**Simulation** : `improve` + `improvement_pct` (comme la loi L) : flèche vers la position avec l'amélioration.
""",

    "mix_rate": """
**À quoi ça sert** : comprendre **pourquoi** le ppM global a bougé entre deux périodes de 12 mois : parce qu'on vend
davantage de produits à risque (effet **mix**) ou parce que certains produits se dégradent (effet **taux**) ?

**Calcul** : ppM global = Σ part des ventes du segment × ppM du segment.
- effet mix = changement de répartition des ventes, à ppM inchangé ;
- effet taux = changement de ppM de chaque segment, à répartition inchangée ;
- interaction = le reste. Les trois s'additionnent exactement à l'écart total.
> Le ppM passe de 300 à 360 (+60) : +45 viennent de la hausse du ppM du segment X (effet taux), +15 de la hausse
> de ses ventes (effet mix).

Avec une colonne qui n'existe que dans les retours (`by="root_cause"`, code défaut…), il n'y a pas de ventes par
cause, donc pas d'effet mix : on donne la **contribution** de chaque cause à l'évolution du ppM.
> ppM 300 → 360 : la cause « talon » passe de 50 à 100 ppM (+50), les autres font +10 → la hausse vient du talon.
""",

    "production_changepoint": """
**À quoi ça sert** : trouver **à partir de quel mois de fabrication** le taux de retour a changé, pour chercher
la cause côté usine (mélange, machine, fournisseur…).

**Calcul** : pour chaque mois de fabrication, ppM des retours survenus dans les N premiers trimestres d'âge
(`age_quarters`),
donc tous comparés au même âge. On cherche ensuite la date qui sépare le mieux un niveau « avant » et un niveau
« après », et on teste si la différence est significative.
> Avant mars 2024 : 200 ppM à 2 trimestres ; à partir de mars 2024 : 450 ppM → rupture en **mars 2024**.
""",

    "seasonality": """
**À quoi ça sert** : savoir si le niveau d'un mois est normal **pour la saison**. Le pic d'hiver habituel ne doit
pas déclencher d'alerte ; un pic hors saison, si.

**Calcul** : indice saisonnier de chaque mois (janvier = 1,35 → janvier est habituellement 35 % au-dessus d'un mois
moyen). Attendu du mois = niveau des 12 mois précédents × indice du mois ; on compare l'observé à l'attendu.
> Niveau moyen 100 retours/mois, juillet habituellement à 0,8 → attendu 80. Juillet observé : 140 → **anormal**.
""",

    "cusum": """
**À quoi ça sert** : détecter tôt une **hausse durable** du taux de retour, même lente, avant qu'un mois isolé ne
paraisse anormal.

**Calcul** : un taux de référence (les 12 premiers mois, ou `reference_ppm`). Chaque mois, on ajoute à un compteur
l'excès de retours par rapport à l'attendu, moins une petite tolérance ; le compteur ne descend jamais sous 0.
> Attendu 20 retours/mois, tolérance ≈ 5 (on ne compte que ce qui dépasse ≈ 25). Mois à 28, 27, 30 retours →
> compteur ≈ 3, puis ≈ 6, puis ≈ 11… il monte : la hausse s'installe.

**Lecture** : courbe collée à 0 = tout va bien. Courbe qui grimpe et franchit la ligne rouge = dérive confirmée ;
la date d'alerte indique quand elle a commencé. Le seuil est calibré pour 5 % de fausses alertes.
""",

    "anomaly_matrix": """
**À quoi ça sert** : repérer un CAI qui ne pose problème **que dans une zone** (pays, marché…).

**Calcul** : pour chaque case CAI × zone, retours attendus = volume de la case × niveau habituel du CAI × niveau
habituel de la zone. Une case est signalée si les retours dépassent l'attendu d'au moins ×1,5, de façon
significative, avec au moins 5 retours.
> Le pays 400 retourne 2 fois plus pour tous les CAI : pas d'alerte (c'est la zone). Le CAI 753125 retourne 4 fois
> plus que prévu **seulement** dans le pays 400 : alerte.
""",

    "tev_bayes": """
**À quoi ça sert** : estimer le ppM qu'atteindra chaque cohorte de fabrication, alors que tous ses retours ne
sont pas encore arrivés, avec une marge d'incertitude (intervalle à 95 % par défaut).

**Calcul** : le modèle sépare **combien** de pneus reviendront (une proportion `p`, propre à chaque cohorte du CAI)
et **quand** (la courbe des délais de retour, une loi de Weibull). Les pneus pas encore revenus comptent comme
« reviendront plus tard, ou jamais ».
> 80 retours à un âge où l'on voit d'habitude 15 % des retours → ≈ 530 retours à terme, avec un intervalle.

**D'où vient la courbe des délais** : il faut du recul pour la connaître. Le KPI essaie, du plus large au plus fin,
l'ensemble des données, le cluster, la sculpture puis le CAI, et garde le plus fin qui remplit trois conditions :
assez de **recul** (au moins la moitié de l'âge auquel 90 % des retours sont arrivés, le T90), assez de
**retours** (10 par défaut) et une courbe assez **précise** (T90 connu à ± 20 %). Un CAI qui démarre, avec 3
trimestres de recul, prend donc la courbe de son cluster, mais garde son propre niveau de retours. La colonne
« level_choice » explique le choix, niveau par niveau.

**Scénario** : saisir la production à venir et un % d'amélioration (par année, trimestre ou mois) projette les
cohortes à fabriquer et les retours attendus par période.

**Lecture** : trait plein = observé, pointillé = projection, tirets = à venir, bande = intervalle. Rouge : au-dessus
de la variabilité habituelle du CAI.
""",
    "chain_ladder": """
**À quoi ça sert** : estimer le ppM **final** des trimestres de fabrication récents, dont tous les retours ne sont
pas encore arrivés.

**Calcul** : sur les trimestres anciens, on mesure de combien les retours cumulés augmentent d'un âge à l'autre
(facteurs de développement). On applique ces facteurs aux trimestres récents pour prolonger leur courbe ;
un intervalle à 90 % donne la marge d'incertitude.
> Un trimestre à 100 ppM après 2 trimestres, alors que d'habitude on n'a que 25 % des retours à cet âge →
> projection ≈ **400 ppM** à terme.

**Lecture** : une cohorte récente qui paraît bonne aujourd'hui mais dont la projection dépasse le niveau habituel
est à surveiller.
""",

    "defect_emergence": """
**À quoi ça sert** : voir si un **type de défaut** prend de plus en plus de place dans les retours, même si le ppM
global ne bouge pas.

**Calcul** : part de chaque code défaut sur les 12 derniers mois, comparée à sa part sur les 12 mois d'avant.
Signalé si la part est multipliée par au moins ×1,5, de façon significative, avec au moins 10 retours récents.
> Le code « talon » passe de 5 % à 15 % des retours → **×3**, code émergent.
""",

    # ------------------------------------------------------------------ dive-in
    "criteria_screening": """
**À quoi ça sert** : parmi tous les critères des retours (pays, véhicule, kilométrage…), trouver ceux qui
**distinguent** les retours du périmètre étudié de ceux de la référence.

**Calcul** : pour chaque critère, on compare la répartition des retours étudiés et des retours de référence
(V de Cramér : 0 = même répartition, 1 = rien en commun) et on teste si l'écart est significatif. Pour chaque
critère, la modalité qui ressort le plus est indiquée.
> Pays : 60 % des retours du CAI viennent d'Espagne contre 10 % pour la référence → critère fort, modalité
> « Espagne ».
""",

    "criteria_correlation": """
**À quoi ça sert** : repérer les critères qui disent la même chose (pays / climat / réseau…), pour ne pas
conclure trois fois au même effet.

**Calcul** : lien entre chaque paire de critères (V de Cramér, 0 = indépendants, 1 = l'un détermine l'autre).
Au-dessus de 0,6, les critères sont regroupés : dans un groupe, un seul suffit.
> Pays et réseau de distribution à 0,9 : un réseau = un pays. Inutile de les analyser séparément.
""",

    "influential_strata": """
**À quoi ça sert** : trouver la **combinaison** de un ou deux critères qui concentre le problème
(ex. modèle de véhicule × code défaut).

**Calcul** : pour chaque combinaison, part des retours étudiés qui y tombent et sur-représentation (lift) par
rapport à la référence. On garde celles qui pèsent lourd **et** sont rares dans la référence.
> 35 % des retours du CAI sont « véhicule X + défaut flanc », contre 3 % dans la référence → lift ×12.
""",

    "returns_flow": """
**À quoi ça sert** : suivre le parcours des retours d'un critère à l'autre (pays → constructeur → kilométrage →
défaut) et voir le chemin sur-représenté.

**Calcul** : les retours sont répartis étape par étape ; chaque modalité est comparée à la référence. Celles
sur-représentées (×1,5 et plus) sont mises en évidence, ainsi que le chemin le plus fréquent qui les relie.
""",

    # ------------------------------------------------------------------ risque
    "cohort_curves": """
**À quoi ça sert** : comparer les lots de production (cohortes) entre eux selon leur âge.

**Calcul** : pour chaque cohorte (trimestre de fabrication), ppM cumulé trimestre après trimestre depuis la
fabrication.
> À 2 trimestres, les cohortes habituelles sont à 100 ppM ; la dernière est à 250 ppM → dérive précoce.
""",

    "maturity_projection": """
**À quoi ça sert** : estimer le ppM final d'une cohorte jeune pour la comparer à une cohorte ancienne.

**Calcul** : la courbe des délais de retour (loi de Weibull) est ajustée sur l'historique ; elle dit quelle part
des retours est déjà arrivée à l'âge actuel. ppM projeté = ppM observé ÷ cette part, à la maturité
(`maturity_quarters`, 12 trimestres par défaut, ou `'auto'` : âge auquel 90 % des retours sont arrivés).
> 50 ppM observés à 2 trimestres ; à cet âge on a d'habitude 25 % des retours → **200 ppM** projetés.
""",

    "latent_exposure": """
**À quoi ça sert** : estimer combien de pneus **encore sur le terrain** viennent des mêmes lots (ou machines…) que
des retours anormaux, et combien de retours sont encore à venir.

**Calcul** : un lot est suspect si ses retours dépassent nettement ce que le taux global prévoit. Pour ces lots :
pneus pas encore revenus et retours futurs attendus.
> Lot L12 : 10 000 pneus, 30 retours au lieu de 5 attendus → suspect, 9 970 pneus encore exposés.
""",

    "risk_priority": """
**À quoi ça sert** : classer les éléments à traiter en premier.

**Calcul** : score = gravité × retours récents × tendance (une hausse augmente le score ; une baisse ne compte
pas).
> Deux CAI à 50 retours récents : celui dont les retours augmentent de 20 % par mois passe devant.
""",

    "silence_index": """
**À quoi ça sert** : repérer les marchés **anormalement silencieux** : peu de retours ne veut pas toujours dire bonne
qualité, mais parfois des remontées perdues.

**Calcul** : retours attendus = ventes du marché × taux de référence ; on compare aux retours observés.
> Attendu 40 retours, observé 5 → marché silencieux : vérifier la remontée des réclamations.
""",

    # ------------------------------------------------------------------ réactivité / apprentissage
    "detection_delay": """
**À quoi ça sert** : mesurer la vigilance : combien de temps entre la fabrication d'un lot et la détection d'un
problème (premier retour ou date d'alerte).

**Calcul** : délai fabrication → détection pour chaque lot, résumé par la médiane.
> Lot fabriqué le 1er mars, premier retour le 15 juin → **106 jours**.
""",

    "alert_precision": """
**À quoi ça sert** : vérifier que les alertes automatiques sont utiles (éviter la fatigue d'alerte).

**Calcul** : alertes confirmées comme vrais problèmes ÷ alertes qualifiées (les non qualifiées sont exclues).
> 12 alertes qualifiées, 9 confirmées → **75 %** de précision.
""",

    "deployment_delay": """
**À quoi ça sert** : mesurer le temps pour déployer une action corrective sur **tous** les sites concernés.

**Calcul** : délai entre la première mise en place et la mise en place sur chaque site, et part des sites couverts.
> Action en place à Clermont le 1er avril, sur les 4 sites le 1er juillet → **91 jours**, couverture 100 %.
""",

    "recurrence_rate": """
**À quoi ça sert** : mesurer l'efficacité réelle des actions correctives (8D).

**Calcul** : part des actions dont la cause réapparaît sur des pneus fabriqués **après** l'action, dans les 180
jours suivants.
> 20 actions, la cause revient pour 3 → **15 %** de récidive.
""",

    # ------------------------------------------------------------------ fabrication (CGL)
    "cgl_completion": """
**À quoi ça sert** : savoir sur quelle part des retours reposent les analyses par CGL et par matière.

**Calcul** : pour chaque retour, on prend le code CGL ; s'il est vide, le code MACRO (mêmes codes). Le retour est
**exploitable** si ce code et l'usine de fabrication existent dans la production par CGL.
> 1 000 retours : 600 avec un CGL, 200 avec seulement un MACRO, 200 sans code ; 720 retrouvés dans la production
> → **72 % exploitables**.

**Lecture** : les ppM par CGL et par matière ne portent que sur les retours exploitables. Une baisse du taux sur une
période ou une usine rend ces ppM moins représentatifs.
""",

    "cgl_production_check": """
**À quoi ça sert** : vérifier que la production par CGL (PROD_CGL) peut remplacer la production classique
(F_PRODUCTION) comme dénominateur.

**Calcul** : les deux productions sont sommées par CAI × usine × mois ; écart = (PROD_CGL − F_PRODUCTION) ÷
F_PRODUCTION.
> F_PRODUCTION 100 000, PROD_CGL 97 000 → écart **−3 %**.

**Lecture** : un écart de quelques % est normal. Un CAI × usine « absent de PROD_CGL » n'aura pas de ppM par CGL ;
un gros écart de volume fausse les ppM du CAI concerné.
""",

    "cgl_materials": """
**À quoi ça sert** : repérer, pour un type de composant (bande de roulement, flanc…), une matière dont les pneus
reviennent plus que ceux des autres matières du même composant.

**Calcul** : pour chaque matière, retours sur 12 mois des CGL qui l'utilisent ÷ production de ces CGL × 1 000 000,
comparé au ppM de toutes les matières du composant (funnel : test exact de Poisson, limites 95 % et 99,8 %).
> Composant BANDE à 400 ppM ; la matière G4 est à 920 ppM sur 3 millions de pneus → **×2,3**, très au-delà de la
> limite 99,8 %.

**Lecture** : un retour compte pour toutes les matières de son CGL. Une matière signalée est **associée** aux
retours, pas forcément leur cause : regarder avec un groupe de dommage cohérent (ex. usure pour la bande).
""",
}


def explication(nom: str) -> str:
    """Explication en Markdown du KPI ``nom`` (texte vide si elle n'existe pas encore)."""
    return EXPLICATIONS.get(nom, "").strip()


#: Guides de réglage, plus longs que les explications : comment jouer sur les paramètres d'un KPI
GUIDES = {
    "tev_bayes": """
#### 1. Ce qui est projeté : `by` et `target`
**Comparer par** (`by`, ex. CAI) : chaque élément a sa propre projection (son taux de retours, ses cohortes, son
intervalle). **Élément étudié** (`target`) : seul cet élément est projeté ; les autres données servent à la loi
de délai. `by` est aussi le premier niveau essayé pour la loi de délai.

#### 2. Où chercher la loi de délai : `levels` (Niveaux du dessus)
La loi de délai, c'est **quand** les pneus reviennent (forme de la courbe, T90). La cascade lit la liste **du plus
fin au plus large** : `by` → sculpture → cluster → catégorie → ensemble des données, et garde **le plus fin** qui
remplit les trois conditions (point 4). L'ordre compte : un niveau large placé avant un plus fin serait retenu à
tort. Un avertissement signale un ordre qui paraît inversé, ou deux niveaux qui ne s'emboîtent pas (un cluster
réparti sur plusieurs catégories) : la cascade entre ces deux niveaux est alors discutable.

**Important** : un niveau ne contient que les données fournies. Si seul le CAI est chargé, « sa sculpture » ne
contient que lui et n'apporte rien.

#### 3. Fournir les données des niveaux du dessus
Dans la webapp : **Données utilisées pour la loi de délai** charge en base toute la sculpture, tout le cluster ou
toute la catégorie de l'élément (le choix suit la liste du point 2). Charger un niveau large comprend les plus
fins : tout le cluster permet aussi d'apprendre sur toute la sculpture. Les filtres de géographie, d'usine, de
dommage et la plage de dates sont gardés : avec un filtre étroit, le niveau peut ne contenir que l'élément étudié
(un avertissement le dit).

**Charger ne force pas** : `level = CAI` avec la sculpture chargée est normal. Le CAI a alors assez de recul, de
retours et de précision pour sa propre loi, ce qui est préférable. La sculpture sert de contrôle (le recul du CAI
est jugé sur le T90 de la sculpture) et de repli.

#### 4. Les trois conditions d'un niveau
- **Retours minimum par niveau** (`min_returns`, 10) : volume de retours du niveau.
- **Recul minimum** (`recul_min`, 0,5) : recul du niveau ≥ 0,5 × T90 du niveau du dessus.
- **Précision du T90** (`precision_max`, ± 20 %) : souvent la condition qui bloque. Avec 50 à 100 retours à des
  âges jeunes, on sait **combien** de pneus reviennent mais mal **quand** : le T90 est connu à ± 50 % ou plus.

La colonne **level_choice** (Détails du calcul) donne, niveau par niveau, retours, recul et précision, et dit
lequel bloque. Baisser `min_returns` n'aide pas si c'est la précision qui bloque. Assouplir `precision_max`
débloque le calcul, mais la méthode rapide traite alors une loi très incertaine comme connue : l'intervalle est
trop serré (préférer MCMC, ou un niveau plus large).

#### 5. Imposer le niveau : `law_level` (Niveau de la loi de délai)
**Automatique** : la cascade du point 2. **Sculpture / Cluster / Catégorie** : la loi est apprise sur tous les
retours de ce niveau, élément étudié compris, sans tester l'élément seul ; s'il ne remplit pas les conditions, le
niveau du dessus est pris (avertissement). Le taux de retours reste celui de l'élément. Le niveau imposé doit être
chargé (point 3).

#### 6. Jusqu'où projeter : `horizon` (Âge final)
Dernier âge compris dans la projection, comme la maturité de la TEV (10 = âges 0 à 10). **auto** : jusqu'au T90
du niveau retenu. Le **T90** n'est pas un réglage : c'est l'âge auquel 90 % des retours sont arrivés, estimé sur
les données. Changer l'âge final ne change pas le niveau retenu, seulement la valeur projetée et les cohortes
mûres (dont le recul dépasse l'âge final).

#### 7. Volumes, méthode, scénario
- **Dénominateur** (`exposure`) : production ou ventes. Un filtre de pays ou de zone ne filtre que les ventes : la
  production reste toutes zones et le ppM serait sous-estimé (un avertissement le dit).
- **Méthode** (`method`) : **rapide** (secondes, intervalle sur le taux de retours) ; **mcmc** (PyMC, long,
  intervalle qui inclut l'incertitude de la loi de délai, repli automatique s'il ne converge pas).
- **Niveau de confiance** (`confidence`) : largeur de l'intervalle (95 % par défaut).
- **Intervalle** (`interval`, méthode rapide) : **prediction** (défaut) = incertitude sur le taux et la loi de
  délai, plus l'aléa des retours à venir — c'est ce qui se compare à la réalité ; **moyenne** = ancien
  intervalle, sur la seule espérance, plus étroit et trop confiant face aux retours constatés.
- **Production à venir** et **% d'amélioration** : projettent les cohortes à fabriquer et les retours par période.

#### 8. Quand rien n'est projeté
« Aucune projection » : aucun niveau ne remplit les conditions. Dans l'ordre : lire `level_choice`, charger un
niveau plus large, alléger les filtres (dommage, pays, dates), puis seulement assouplir les seuils.
""",
}


def guide(nom: str) -> str:
    """Guide de réglage en Markdown du KPI ``nom`` (texte vide s'il n'en a pas)."""
    return GUIDES.get(nom, "").strip()
