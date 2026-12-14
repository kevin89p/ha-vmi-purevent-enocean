# Installation et migration

## Prérequis

- Home Assistant 2026.11 ou ultérieur ; cette distribution reste à qualifier sur les versions ultérieures.
- Une Purevent et une clé USB à puce TCM310 utilisant ESP3, à 57 600 bauds.
- Le port série accessible à Home Assistant, idéalement sous `/dev/serial/by-id/…`.
- Une sauvegarde de la configuration et de la version de l’intégration avant tout remplacement.

## Compatibilité du domaine

Le dossier est `custom_components/enocean`, comme sur la version historique d’EnOcean Extended utilisée pour les essais. Cela permet de conserver ses références d’entités, mais signifie que cette distribution remplace le composant portant ce domaine. Elle ne s’installe pas à côté d’un autre composant `enocean`.

Une version récente d’EnOcean Extended peut utiliser `enocean_ext`. Ce dépôt ne fournit pas de migration automatique depuis ce domaine et ne doit pas être activé simultanément sur la même clé. Les changements de domaine ou de noms d’entités nécessitent une analyse des tableaux de bord et automatisations existants.

## Remplacement depuis EnOcean Extended (HACS)

Si `pledou/ha-enocean` (*EnOcean Extended*) est encore référencé dans HACS sur le domaine `enocean` :

1. Créer une sauvegarde complète de Home Assistant avant toute modification.
2. **Ne pas** supprimer l’entrée d’intégration EnOcean dans **Paramètres → Appareils et services** (cela conserve les appareils, les 80 entités, l’historique et les automatisations).
3. Dans HACS / Marketplace, supprimer le dépôt `EnOcean Extended` (HACS retire alors `custom_components/enocean`).
4. Ajouter `https://github.com/kevin89p/ha-vmi-purevent-enocean` comme dépôt personnalisé de type **Intégration**, puis installer **VMI Purevent EnOcean** (`v0.2.0` ou ultérieure) **avant** de redémarrer.
5. Redémarrer Home Assistant et vérifier le chargement de l’intégration et la réception des mesures.

## Installation manuelle de la version de développement

1. Télécharger le dépôt, ou la release lorsqu’une release appropriée sera disponible.
2. Conserver une copie du dossier de composant existant en dehors de `custom_components` et conserver la sauvegarde HA.
3. Copier uniquement `custom_components/enocean` dans le dossier `custom_components` de Home Assistant.
4. Redémarrer Home Assistant pendant une plage où son interruption est acceptable.
5. Pour une nouvelle installation, ajouter **VMI Purevent EnOcean** dans les appareils et services et choisir le port de la clé. Sur une installation déjà associée utilisant le même domaine, vérifier que l’entrée existante se recharge.
6. Vérifier la connexion, la réception des mesures et une réponse au bouton d’actualisation avant tout test de commande.

Le présent dépôt ne modifie pas les fichiers de configuration ni les appareils lorsqu’on le consulte ou qu’on le télécharge.

## Partage de la clé

Une seule application doit lire le port : ce composant, l’ancien pont MQTT et un autre lecteur série ne doivent pas fonctionner simultanément. Arrêter ou désactiver le lecteur précédent avant d’activer celui-ci ; conserver les réglages nécessaires pour revenir au lecteur précédent.

## Retour à l’intégration précédente

Restaurer le dossier du composant précédent et redémarrer HA. Conserver l’entrée et les identifiants existants autant que possible ; une suppression d’intégration peut perdre des associations logicielles et n’est pas une étape ordinaire de remplacement. Le retour de version n’annule pas une éventuelle association mémorisée dans le caisson.

## Premier essai de cette distribution

Commencer par lire les données et vérifier les unités. Pour les commandes, privilégier un test court dans un mode de fonctionnement approprié et conserver le réglage initial. Une mise à jour affichée dans HA ne suffit pas : attendre une réponse du caisson après actualisation. La matrice de validation distingue les observations du socle historique de celles de cette distribution.
