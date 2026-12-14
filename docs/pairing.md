# Première association directe avec le caisson

## Parcours observé sur le socle historique

Sur une Purevent Hydro’R Smart avec logiciel 6.4.002, les essais du socle EnOcean Extended ont montré la séquence suivante :

1. Connexion de la clé et lecture de son Base ID, sans réécriture de cet identifiant.
2. Activation temporaire de l’interrupteur **Learning mode** dans HA ; une durée de dix minutes était disponible.
3. Redémarrage électrique du caisson effectué localement par l’utilisateur, puis émission d’une demande UTE bidirectionnelle du caisson, fabricant `0x079`, RORG `0xD1`, fonction `0x01`, type `0x00`.
4. Réponse UTE `0x91` adressée au caisson par la clé, puis découverte du caisson dans HA.
5. Fermeture du mode d’apprentissage.
6. Appui sur **REFRESH_DATA** : émission MSC `CMD=0`, `COMMAND=1`, puis vraie réponse du caisson adressée à la clé.
7. Réception des données de fonctionnement et découverte de l’Assistant à partir des capteurs déclarés par le caisson.

Cette séquence est une observation matérielle sur une installation, pas une procédure universelle validée par le constructeur. Le cycle d’alimentation n’est pas déclenché par le composant : avant de le reproduire, suivre les précautions du constructeur, notamment si un préchauffage est actif, et les consignes de son installateur.

## Vérifier l’association

La réception de température et d’humidité de l’Assistant prouve la réception radio ; elle ne prouve pas à elle seule que la clé peut commander le caisson. Chercher une réponse adressée à la clé après une demande d’actualisation, puis vérifier un changement court et son retour au réglage initial.

Le Base ID et les adresses radio sont propres à chaque installation. Les relever localement ; ne pas recopier des identifiants d’exemples ou ceux d’un autre utilisateur.

## Ce que ce dépôt ne demande pas

Le parcours ci-dessus utilise directement la clé EnOcean. Il n’est pas nécessaire de rechercher un menu « Box VMI Link » absent de certaines versions de VMI+. La réécriture du Base ID n’est pas une étape de ce parcours.

En cas d’absence de requête ou de réponse UTE, relever la version du caisson, le profil observé et des journaux anonymisés, puis ouvrir un ticket. Conserver l’Assistant déjà associé.
