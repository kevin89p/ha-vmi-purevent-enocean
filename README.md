# VMI Purevent EnOcean (`ha-vmi-purevent-enocean`)

Une intégration Home Assistant locale dédiée à la **VMI Purevent de Ventilairsec**, via une clé USB **EnOcean TCM310**. Les données et commandes transitent directement par la radio, sans broker MQTT.

![Maquette de la vue Pilotage du tableau de bord Purevent, données fictives](docs/assets/dashboard-preview.svg)

**Version `0.3.1`.** Décompte des jours restants du mode **Vacances** (persisté au redémarrage), capteurs natifs **Filtre restant (%)**, **Autonomie filtre (j)** et **Défaut caisson**, reconfiguration USB (`ReconfigureFlow`), alerte conditionnelle `CERR1`/`CERR2` dans la vue **Entretien**, préservation du thème/fond lors de la mise à jour du tableau de bord et contrôle `ruff` en CI. [Historique complet](CHANGELOG.md) · [Matrice de validation](docs/validation.md)

## Ce que contient le dépôt

- L’intégration native, dérivée d’[EnOcean Extended de pledou](https://github.com/pledou/ha-enocean), avec le profil fabricant MSC `D1079-01-00` du caisson et le profil de l’Assistant.
- L’apprentissage UTE et la demande de rafraîchissement issus du socle ayant permis une première association sans ancienne VMI Link Box.
- Les modes de ventilation, les commandes de boost et vacances, les consignes électrique/Hydro’R et les températures remontées par l’appareil.
- Les corrections de présentation : `code_saison`, modulation de chauffe en **%**, volume à ventiler en diagnostic, lecture des états SURV/DEBF sans canal VLD.
- Un [tableau de bord prêt à créer depuis les options](docs/dashboard.md), ainsi que deux modèles pour l’installation manuelle.
- Des tests, des modèles de tickets et une documentation de diagnostic.

### Commandes et diagnostic

Activez **Commandes radio expérimentales** dans les options pour piloter la **surventilation** et le **débit fixe**. Si la dernière réponse complète a plus de 30 secondes, l’intégration demande automatiquement une nouvelle lecture. Elle modifie uniquement le bit demandé et attend le retour du caisson avant de confirmer l’action. En cas de silence radio, Home Assistant indique si l’actualisation ou la confirmation a échoué. [Procédure d’essai](docs/validation.md)

Pour le **Boost**, choisissez une durée de 2 à 200 minutes ou **Inactif** pour arrêter. Le sélecteur affiche l’état reçu par radio. Si le caisson signale un Boost actif sans durée restante, le sélecteur l’affiche une seule fois.

Dans **Paramètres → Appareils et services → VMI Purevent EnOcean**, ouvrez le menu de l’entrée et choisissez **Télécharger les diagnostics**. Le bloc `data` contient des états et des âges en secondes. Il exclut les adresses radio, numéros de série, chemins USB et trames brutes. Home Assistant ajoute ses métadonnées générales au fichier.

Lorsqu’une sonde est signalée absente, sa température et son humidité deviennent inconnues. Le diagnostic affiche la version courte reçue par radio et les codes bruts du matériel. La version complète et la référence du caisson se consultent dans VMI+.

La chauffe reste exprimée en **% de modulation**. Un modèle de capteur calcule une **puissance électrique estimée en W** après saisie de la puissance nominale des résistances. [Configuration de l’estimation](docs/dashboard.md#chauffe-et-filtre)

## Installation

Consulter le [guide d’installation](docs/installation.md) avant de remplacer une intégration existante.

### Dépôt personnalisé HACS / Marketplace

Ajouter `https://github.com/kevin89p/ha-vmi-purevent-enocean` comme dépôt personnalisé de type **Intégration** dans HACS / Marketplace, puis installer la dernière release (`v0.3.0` ou ultérieure) et redémarrer Home Assistant.

Le domaine interne reste `enocean` pour conserver les identifiants des installations issues de la version historique d’EnOcean Extended : c’est un **remplacement**, pas une seconde intégration à installer en parallèle. Si vous migrez depuis EnOcean Extended, consultez la section dédiée dans le [guide d’installation](docs/installation.md#remplacement-depuis-enocean-extended-hacs).

## Première association

Le [guide d’association](docs/pairing.md) décrit le parcours effectivement observé sur le socle : activer temporairement l’apprentissage dans HA, provoquer une requête UTE du caisson, vérifier la réponse, fermer l’apprentissage et demander les données. Il ne faut pas chercher une option « Box VMI Link » absente de VMI+.

## Tableau de bord

Après l’association, ouvrez **Paramètres → Appareils et services → VMI Purevent EnOcean → Configurer → Créer le tableau de bord Purevent**. Choisissez le caisson et, si vous en avez un, son Assistant. Le tableau de bord apparaît dans la barre latérale avec des cartes Home Assistant et le graphique fourni par l’intégration.

La vue de pilotage superpose le débit et les températures sur **24 h**, avec un axe par unité. La chauffe sur **7 jours** utilise la modulation en pourcentage ou le capteur de puissance estimée en watts que vous choisissez. La vue **Entretien** regroupe la jauge d’autonomie du filtre, la durée de service, la vitesse moteur et la liaison radio EnOcean. [Options et modèles manuels](docs/dashboard.md)

![Maquette de la vue Entretien et autonomie du filtre, données fictives](docs/assets/maintenance-preview.svg)

## Développement

```sh
python3 -m pip install -r requirements-dev.txt
ruff check custom_components tests tools
python3 -m unittest discover -s tests -v
node --test tests/purevent_history_chart.test.js
python3 tools/check_repository.py
```

Ces contrôles ne dialoguent pas avec une clé USB et n’envoient aucune commande radio.

## Origine et licence

Le transport, la découverte et les plateformes proviennent de `pledou/ha-enocean`, révision `98137827a4b72d97c2fafa46778a1e9d393ff63d`, sous licence **Apache-2.0**, conservée dans ce dépôt. La bibliothèque `enocean-extended==1.1.1` reste une dépendance séparée. Voir [NOTICE](NOTICE) et [l’origine des modifications](docs/provenance.md).

Le projet de Tux61 a servi de référence de présentation et de documentation pendant les essais. Aucun fichier de son pont MQTT n’est embarqué ici.

Projet communautaire indépendant, sans affiliation ni validation officielle de Ventilairsec, EnOcean ou Home Assistant.
