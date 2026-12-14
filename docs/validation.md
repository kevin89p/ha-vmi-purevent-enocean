# Matrice de validation

## Essais sur le composant historique

Les premiers essais matériels ont été menés avec le socle `pledou/ha-enocean` à la révision indiquée dans NOTICE, sur une Purevent Hydro’R Smart 6.4.002.

| Fonction | Observation sur le socle historique | Limite |
| --- | --- | --- |
| Première association | Requête UTE, réponse `0x91`, réponses MSC vers la clé observées | Une installation, firmware 6.4.002 |
| Actualisation | Réponse du caisson après `REFRESH_DATA` | Délais de réponse variables |
| Modes | Eco → Std → Eco confirmé dans les réponses radio | Pas tous les modes physiques qualifiés |
| Boost | Activation 2 minutes et annulation confirmées ; un timer HA de 30 min a aussi été essayé | Expiration longue non qualifiée par ces essais |
| Vacances | Activation 2 jours puis annulation confirmées | Pas d’essai de deux jours complets |
| Préchauffage électrique | 13 → 14 → 13 °C confirmé | Réponse thermique non mesurée |
| Consigne Hydro’R | 26 → 25 → 26 °C confirmé | Réponse hydraulique non mesurée |
| Température max. soufflage | 30 → 31 → 30 °C confirmé | Pas de test des seuils extrêmes |
| Température/humidité Assistant | Mesures et signal reçus | Conditions d’ambiance non publiées |
| Air et sondes du caisson | Deux sondes absentes apparaissaient à 0 °C et 0 % | Les mesures de la position absente sont désormais effacées |
| Saison numérique | Patch `code_saison` observé sur une installation ultérieure | Cette distribution réimplémente ce traitement avec garde de profil |
| Surventilation et débit fixe | Divergence entre état reçu et ancien interrupteur identifiée | Commandes confirmées sur la bêta 2 dans les essais ci-dessous |
| Solar’R | Aucun essai d’écriture | Consigne expérimentale sur un caisson qui signale le module |
| Version et matériel | Octet logiciel `0x64` pour une application affichant 6.4.002 | Version radio courte 6.4. Codes matériel et électronique bruts |
| VVENT | Catégorie `config` refusée par HA | Mapping passé en diagnostic ; à vérifier matériellement |
| Chauffe | Champ de modulation 0–100 identifié | Estimation facultative avec la puissance nominale des résistances |

## Essais sur la bêta 2

Home Assistant 2026.12.0 a chargé la bêta 2 sur une installation existante équipée d’une clé TCM310 et d’une Purevent Hydro’R Smart 6.4.002. Les commandes expérimentales ont été activées et les états suivants ont été confirmés par radio.

| Commande | Séquence confirmée | État rétabli |
| --- | --- | --- |
| Surventilation | Activée → désactivée → activée | Activée |
| Débit fixe | Désactivé → activé → désactivé | Désactivé |

Le mode Éco, le Boost, les Vacances et les consignes de température étaient identiques avant et après l’essai. La validation porte sur une installation et sur les états rapportés par le caisson.

## Vérification de l’actualisation automatique de la bêta 3

1. Dans les options de l’intégration **VMI Purevent EnOcean**, activez **Commandes radio expérimentales**.
2. Notez les états de surventilation, de débit fixe, du bypass et de la plage horaire. Faites l’essai en dehors des vacances.
3. Attendez que la dernière réponse de fonctionnement date de plus de 30 secondes, puis changez un seul des deux interrupteurs. L’intégration demande elle-même une lecture avant d’écrire.
4. Attendez la confirmation radio. Vérifiez les autres réglages, puis rétablissez l’état de départ. Répétez l’essai pour le second interrupteur.

Les tests hors ligne vérifient l’encodage MSC de la lecture et de l’écriture, les protections en cas de réponse incomplète ou de commande déjà en attente, et les deux délais d’attente. Si l’actualisation échoue, l’intégration s’arrête avant l’écriture. Si l’écriture reste sans confirmation, elle est signalée comme non confirmée.

Sur une Purevent Hydro’R Smart 6.4.002 avec la bêta 6, le caisson envoyait spontanément son état environ toutes les 30 secondes. Pour tester la lecture automatique sur le caisson, l’intégration a été rechargée avant chaque commande afin de vider l’état mémorisé. Le journal radio confirme pour chaque interrupteur une lecture automatique, la réponse du caisson, l’écriture du seul bit demandé et sa confirmation.

La surventilation est passée d’activée à désactivée puis a été réactivée. Le débit fixe est passé de désactivé à activé puis a été désactivé. Les autres réglages contrôlés étaient identiques. Le cas d’un état mémorisé de 31 secondes a été reproduit dans le test hors ligne.

## Vérification du Boost natif de la bêta 4

1. Vérifiez que le Boost et les Vacances sont inactifs et qu’aucun timer Home Assistant de Boost ne tourne.
2. Sélectionnez **Durée restantes 2min** sur l’entité Boost. Vérifiez que le caisson signale le passage en Boost. Les deux valeurs radio qui indiquent une durée inconnue s’affichent avec un seul libellé.
3. Attendez l’expiration et relevez séparément le sélecteur Boost et le capteur **État du caisson**. **Actualiser les données** permet de vérifier le sélecteur sans envoyer de consigne.

Sur une Purevent Hydro’R Smart 6.4.002 équipée d’une TCM310, la bêta 4 a confirmé l’activation d’un Boost demandé pour 2 minutes. Avec le timer Home Assistant au repos, le sélecteur était encore actif vers 2 min 42 s, puis inactif à la lecture effectuée vers 3 min 10 s, avant toute demande d’arrêt. Le capteur indiquait encore **Mode Boost** et **Vitesse 5** à la lecture effectuée vers 9 min 42 s, après une demande d’arrêt et la réapplication du mode Éco initial. La lecture suivante observée, vers 10 min 42 s, indiquait **Mode Normal** et **Vitesse 3**. La durée demandée de deux minutes reste à qualifier.

## Télémétrie partielle dans la bêta 5

Un essai hors ligne reproduit une trame `CMD=2` avec une consigne de pression différentielle de `774`, au-delà de la plage `0–600` définie dans le profil EEP utilisé. La pression devient inconnue dans Home Assistant. La température extérieure, l’indice d’encrassement, le rapport cyclique de la boucle d’eau et la durée de fonctionnement sont traités à partir de la même trame.

L’exception concerne les champs de mesure des trames complètes d’un caisson Purevent reconnu. Les essais vérifient également le retour d’une valeur valide après une valeur hors plage, y compris zéro.

## Rechargement et reprise USB dans la bêta 6

Un essai utilise deux lecteurs successifs sur le même port série virtuel et vérifie que le premier ferme le port avant l’ouverture du second. Les tests contrôlent aussi la demande de rechargement après arrêt du lecteur et la demande de nouvelle tentative lorsque le port est absent.

Sur Home Assistant 2026.12.0, l’entrée Purevent a été rechargée sur une installation existante équipée d’une TCM310. Les identifiants du registre ont été conservés, les 80 entités chargées ont été retrouvées et le caisson a transmis de nouvelles données après le rechargement.

Pour vérifier la reprise sur matériel, rechargez l’intégration dans Home Assistant, puis attendez une nouvelle trame du caisson. Comparez les identifiants des entités avant et après. Débranchez et rebranchez ensuite la clé, puis attendez la reprise. Dans une machine virtuelle, la clé doit à nouveau être visible de l’invité.

## Diagnostic de la bêta 7

Le bloc `data` indique l’état du port USB, l’âge de la dernière réception par caisson et le résultat des commandes de surventilation et de débit fixe. Les observations sont gardées en mémoire entre deux rechargements de l’intégration et repartent à zéro au redémarrage de Home Assistant.

| État exporté | Signification |
| --- | --- |
| `missing` | Le port configuré est introuvable. |
| `open_failed` ou `not_responding` | Le port n’a pas pu être ouvert ou la clé n’a pas répondu sur le port ouvert. |
| `adapter_unavailable` | La réception du caisson est indisponible parce que la clé est indisponible. |
| `waiting` | La clé est connectée et Home Assistant attend une première trame après la connexion. |
| `silent` | La clé est connectée et le caisson est silencieux depuis au moins deux minutes. |
| `no_read_response` | La lecture préalable est restée sans réponse. |
| `write_unconfirmed` | L’écriture a été mise en file côté clé et le caisson n’a pas confirmé le réglage. |
| `confirmed` | Le caisson a confirmé le réglage demandé. |

Les tests vérifient l’absence des identifiants radio et des données de configuration dans le bloc Purevent, ainsi que l’indépendance des états USB, de réception et de commande.

Sur une installation existante, le fichier natif de Home Assistant a indiqué une clé connectée, une réception récente et une commande de surventilation confirmée. La confirmation était toujours présente après le rechargement de l’intégration. Le contrôle de l’export a vérifié l’absence d’identifiants radio, de numéros de série et de chemins USB.

## Compteur de trames invalides dans la bêta 8

Les tests vérifient que des erreurs espacées par des trames acceptées ne déclenchent aucune réinitialisation. Si cinq trames invalides proviennent successivement du même appareil, la demande de réinitialisation est conservée. Le trafic d’un autre appareil laisse ce compteur intact. Une trame Purevent dont les mesures valides sont conservées compte comme une trame acceptée.

## Tableau de bord de la bêta 9

Sur une instance Home Assistant 2026.12.0 avec des appareils et des historiques fictifs, Chrome a affiché les trois vues sur ordinateur. La vue de pilotage et ses deux graphiques ont été contrôlés à des largeurs de 1 330 et 390 px. L’essai couvre la sélection du caisson, de l’Assistant et d’un capteur de puissance estimée, ainsi que l’appel simulé du bouton d’actualisation.

Le parcours a créé un tableau à côté d’un tableau qui occupait déjà le chemin proposé. Une seconde tentative a retrouvé le tableau créé sans dupliquer ni modifier le tableau existant. L’accès à l’assistant de création a été refusé à un compte non administrateur. Les tests hors ligne couvrent aussi le graphique en pourcentage, les entités renommées, les sondes absentes et l’affichage des fonctions expérimentales en lecture seule.

## Graphique combiné de la bêta 10

Sur l’instance de démonstration Home Assistant 2026.12.0, Chrome a chargé automatiquement la carte et les cinq séries fictives du Recorder. Le test vérifie les axes de température et de débit, les couleurs des séries, l’affichage des mesures au clavier et au toucher et la possibilité de masquer une courbe. Le graphique de chauffe sur sept jours reste une carte Home Assistant.

Avec des températures fictives sous zéro et un débit maximal inférieur à 200 m³/h, Chrome a affiché les graduations −10, 0, 10, 20, 30 ° et 0, 100, 200 m³/h. Le masquage de la courbe la plus chaude a ramené la limite supérieure à 20°. Les tests JavaScript couvrent aussi les valeurs sur un palier exact, le débit nul et l’exclusion des débits négatifs.

## Confirmation radio des modes dans la bêta 10

Le sélecteur conserve le mode rapporté par le caisson et attend une trame confirmant la consigne. Les tests hors ligne vérifient que l’octet zéro est transmis pour Standby, que les autres réglages ne sont pas écrits et qu’une réponse en Éco ne valide pas Standby.

Sur la Purevent Hydro’R Smart 6.4.002 testée, les changements Éco → Standard → Éco ont été confirmés. Lors de l’essai de Standby, le caisson a continué à rapporter Éco, un état de fonctionnement normal et une vitesse moteur de 3. La mise en veille par EnOcean reste à qualifier pour ce firmware.

## À qualifier avant une release stable

- Reprise de la réception après un débranchement physique et un rebranchement de la clé.
- Conservation des appareils et entités lors d’une mise à jour.
- Confirmation des attributs de saison, unités et états SURV/DEBF.
- Mise en veille et reprise sur les différentes versions du logiciel embarqué.
- Fonctionnement des deux modèles de tableau de bord après adaptation des entités.
- Mise à jour des accès au registre d’appareils dépréciés par HA.

Les tests automatisés fournis utilisent des données synthétiques et des doublures de HA pour les corrections ciblées. Ils ne constituent pas une qualification matérielle ni une validation complète du cycle de vie HA.
