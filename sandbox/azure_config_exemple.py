"""Modèle de configuration Azure Data Lake (Gen2) pour la table des clusters.

Copie ce fichier en sandbox/azure_config.py et remplis COMPTE, CONTENEUR et CHEMIN.
sandbox/azure_config.py est ignoré par Git. Aucun secret ici : la connexion passe par ton compte Azure
(fenêtre de connexion Microsoft dans le navigateur au premier accès, ou `az login` si Azure CLI est installé).

Ne pas l'appeler azure.py : ce nom cacherait le paquet `azure` du SDK.
"""

#: Compte de stockage : la partie avant .dfs.core.windows.net
COMPTE = "toncomptedestockage"
#: Conteneur (file system) Gen2
CONTENEUR = "ton-conteneur"
#: Fichier CSV, ou dossier : tous les .csv du dossier sont lus et mis bout à bout
CHEMIN = "dossier/clusters.csv"
#: Séparateur du CSV ; None = détecté automatiquement (« ; » ou « , »)
SEPARATEUR = None
ENCODAGE = "utf-8"
#: Tenant Azure (facultatif) : à remplir si la connexion part sur le mauvais annuaire
TENANT_ID = None
