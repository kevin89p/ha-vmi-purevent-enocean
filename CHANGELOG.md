# Historique

## 0.3.1 — 2026-12-27

- **Décompte des jours restants du mode Vacances** : le caisson Purevent ne renvoie qu’un bit actif/inactif (`VAC`) par radio sans le nombre de jours restants. Sur le même principe que **Boost**, le sélecteur **Vacances** suit désormais localement l’échéance demandée (`vacation_remaining`, `vacation_days_remaining`, `vacation_end`), la restaure automatiquement après redémarrage de Home Assistant, n’envoie que l’octet `VACS` (`send_purevent_vacation`) et n’affiche « Actif (temps restant inconnu) » que lorsque le mode est actif.
- **Tableau de bord** : la carte **Vacances** affiche désormais `state_content: vacation_remaining` (ex. `Temps restant · 5 jours`).

## 0.3.0 — 2026-12-15

- **Capteurs natifs filtre & défaut caisson** : ajout automatique sur le caisson Purevent de **Filtre restant (%)** (`100 - IEFIL`), **Autonomie filtre (j)** (recalculé à chaud selon le cycle configuré dans **Options → Cycle de renouvellement du filtre**, sans `state_class` long terme car calculé sur le temps) et du capteur binaire diagnostic **Défaut caisson** (`CERR1` / `CERR2 != 255`, attribut `codes_erreur`).
- **Alerte défaut & mise à jour de tableau de bord respectueuse** : ajout d’une carte d’alerte conditionnelle dans la vue **Entretien** en cas de défaut caisson, préservation automatique du `theme` et du `background` (tableau et vues) lors de la mise à jour d’un tableau de bord existant, préremplissage du cycle filtre et tri intelligent des capteurs en watts (`W`).
- **Reconfiguration USB (`ReconfigureFlow`)** : changement du port de la clé EnOcean directement depuis **Paramètres → Appareils et services → VMI Purevent EnOcean → Reconfigurer** sans perdre les appareils appairés.
- **Correctifs d’audit & hygiène HA** :
  - Suppression de l’entité fantôme `CVTIM` (coquille pour `CVITM`), classement `diagnostic` sur `CERR1`/`CERR2`, `state_class: measurement` sur `RCBEAU` (boucle d’eau).
  - Restauration d’état au redémarrage sur `DynamicEnOceanSwitch` (`SURV`/`DEBF`), correction `schedule_update_ha_state` en mode sync, catégories `config` sur `Learning mode` et `Learning duration`, vérification de disponibilité dongle sur `REFRESH_DATA`.
  - Protection contre `base_id = None` dans `_parse_packet_by_profile`, réinitialisation de `automatic_answer` à l’arrêt de l’apprentissage, suppression des écritures disque redondantes sur `device_profiles` au redémarrage, remplacement des `dispatcher_send` sync par `async_dispatcher_send` sur la boucle asyncio, lissage 5 s sur `LAST_DATA_RECEIVED`.
  - Suppression du code mort hérité (`light.py`, `event.py`, anciennes classes YAML dans `sensor.py`, symboles inutilisés dans `__init__.py`), correction de l’import `ConfigEntry` dans `sensor.py` et du tuple `("dev_id",)` dans `entity.py`.
- **Qualité & CI** : ajout de `ruff check` (`pyproject.toml`, `requirements-dev.txt`, GitHub Actions) et nouveaux tests de régression Python + JavaScript.

## 0.2.1 — 2026-12-15

- **Correction `binary_sensor` Purevent** : correction de l’indentation de `schedule_update_ha_state()` et suppression de la remise à `False` sur les trames partielles ne contenant pas le champ (les capteurs binaires comme `HydroR` ne sont plus écrasés à `off` par les autres commandes MSC) + restauration d’état au redémarrage.
- **Télémétrie partielle sur `CMD=7` (`OUVHYDR`)** : une valeur `OUVHYDR` hors plage (ex. `220` observée sur matériel) met uniquement ce capteur à inconnu sans rejeter la trame complète ni incrémenter le compteur d’erreurs du dongle ; ajout de l’unité `%`, `state_class: measurement` et `suggested_display_precision: 0` sur `OUVHYDR`.
- **Détection USB TCM310 et fermeture propre du port série** : `detect()` repère désormais les dongles FTDI (`/dev/serial/by-id/*FTDI*` et `/dev/serial/by-id/*`) et `validate_path()` referme immédiatement le port ouvert (`with serial.Serial(...)`).
- **Fiabilité des commandes et restauration d’état** : exécution hors boucle asyncio et attributs `_rorg`/`_rorg_func`/`_rorg_type` corrigés sur `CommandTemplateButton` (`REFRESH_DATA`), garde lecture seule sur `POSBY1..3`, vérification de la disponibilité du dongle et conversion entière MSC dans `number.py`, restauration d’état sur `select` et `number`.
- **Extraction EEP `<scale>` & traductions** : correction de `locals()[val_var]` inopérant dans `eep_devices.py`, remplacement des macros `[%key:component::...]` non résolues dans `strings.json` et `translations/fr.json`.
- **CI et documentation** : ajout des contrôles `hassfest` et `hacs/action` dans GitHub Actions, nouveaux tests de régression et mise à jour de la procédure de migration Marketplace HA 2026.11+.

## 0.2.0 — 2026-12-14

- **Refonte visuelle « Filtre et entretien »** : la carte `purevent-filter-autonomy` utilise désormais une jauge SVG vectorielle anti-aliasée avec code couleur dynamique (vert / ambre / rouge), pastille d’état (« Bon état », « À prévoir », « À remplacer bientôt »), date estimée de renouvellement, semaines depuis entretien, taux d’encrassement et ouverture `more-info` au clic.
- **Mode compact & alignement natif** : la carte filtre compacte (vue Pilotage) et `purevent-service-age` (vue Entretien) adoptent le gabarit des tuiles Home Assistant (pastille d’icône `36 px`, hauteur alignée sur 1 ligne, mini barre de progression pour le filtre) et un formatage naturel de la durée de service (sans zéros superflus).
- **Mise à jour du tableau de bord** : l’assistant propose de mettre à jour un tableau de bord Purevent existant (après confirmation explicite) sans créer de doublon.
- **Cache-busting frontend** : les modules JavaScript embarqués incluent désormais `?v=<version>` pour éviter les anciens scripts en cache après mise à jour.
- **Compatibilité Home Assistant 2027.8 / 2027.10** : migration des appels dépréciés `device_registry.async_get_device` vers `async_get_device_by_identifier` et `DeviceEntry.config_entries` vers `DeviceEntry.config_entry_id`.
- **Précision d’affichage et finitions** : ajout de `suggested_display_precision` sur les capteurs (dont la pile de l’Assistant à 0 décimale), traductions françaises complètes et cohérentes, nettoyage du bloc d’erreur dans `_trigger_dongle_reset`.

## 0.1.0-beta.10 — 2026-12-05

- Le graphique sur 24 h superpose les températures et le débit, avec un axe par unité, les valeurs actuelles et la consultation des mesures au survol ou au clavier. La carte est fournie avec l’intégration.
- Les axes s’ajustent aux courbes visibles par paliers de 10° et 100 m³/h, avec prise en charge des températures négatives.
- Le débit d’air se distingue des températures par un trait cyan en pointillés.
- La température extérieure s’affiche en aire verte translucide.
- L’autonomie du filtre affiche les jours estimés et une jauge du pourcentage restant. L’assistant de création permet de régler la durée de renouvellement utilisée pour l’estimation.
- La durée de service s’affiche en années, mois et jours entiers dans la vue Entretien.
- Les commandes de mode, dont Standby, demandent une confirmation radio et affichent le mode réellement rapporté par le caisson.
- Le tableau de bord propose les trois débits de VMI+ et un réglage séparé de la durée du mode Vacances.
- Le menu Boost propose cinq durées prédéfinies jusqu’au maximum de 200 minutes, ainsi que l’arrêt du Boost.
- La carte Boost affiche le temps restant en heures et minutes, avec une estimation basée sur la durée demandée lorsque le caisson renvoie seulement l’état actif.
- Le tableau de bord signale quand le dernier relevé d’état et de débit affiche encore Boost après sa désactivation.

## 0.1.0-beta.9 — 2026-12-05

- Ajout d’un assistant de création facultatif dans les options de l’intégration. Le tableau natif regroupe les commandes et mesures Purevent, les consignes, le filtre et la liaison EnOcean.
- Ajout des graphiques débit et températures sur 24 h et chauffe sur 7 jours. Le graphique de chauffe accepte un capteur de puissance estimée ou utilise la modulation en pourcentage.
- Les noms et les couleurs des sorties de chauffe suivent les emplacements signalés par le caisson. Le tableau masque la sonde d’entrée d’air quand il dispose déjà d’une mesure extérieure.

## 0.1.0-beta.8 — 2026-12-05

- Remise à zéro du compteur de trames invalides dès qu’une trame du même appareil est acceptée. La réinitialisation de la clé reste prévue après cinq trames invalides consécutives.

## 0.1.0-beta.7 — 2026-12-05

- Ajout du diagnostic Home Assistant pour le port USB, la réception du caisson et la dernière commande de surventilation ou de débit fixe.
- Conservation en mémoire de la dernière commande confirmée et des âges de réception pendant les rechargements de l’intégration.
- Export du bloc Purevent à partir de champs anonymisés. Les identifiants radio, chemins USB et trames brutes restent hors du fichier.

## 0.1.0-beta.6 — 2026-12-05

- Arrêt du lecteur EnOcean et libération du port série lors du rechargement de l’intégration.
- Relance de l’intégration et nouvelles tentatives de connexion gérées par Home Assistant après la perte du port série. Les profils appairés sont relus à chaque chargement.

## 0.1.0-beta.5 — 2026-12-05

- Validation par champ des mesures de télémétrie Purevent. Une consigne de pression différentielle hors plage devient inconnue et la température extérieure, l’encrassement du filtre, le rapport cyclique et la durée de fonctionnement continuent de remonter si leurs valeurs sont valides.

## 0.1.0-beta.4 — 2026-12-05

- Le sélecteur Boost affiche une seule indication « Actif (temps restant inconnu) » quand le caisson la signale. Cet état ne déclenche aucune écriture radio.
- Les commandes de durée et d’arrêt conservent leurs libellés historiques. L’état affiché est mis à jour à réception du caisson.
- La carte Boost distingue l’état de la commande et le mode de fonctionnement signalé par le caisson.

## 0.1.0-beta.3 — 2026-12-05

- Actualisation automatique lorsque le dernier état de surventilation ou de débit fixe est trop ancien.
- Attente du retour radio confirmant la modification et le reste du champ de fonctions. Message distinct si le caisson ne répond pas à l’actualisation ou à la commande.
- Documentation des essais aller-retour réalisés sur une Purevent Hydro’R Smart avec la bêta 2.

## 0.1.0-beta.2 — 2026-12-04

- Ajout de commandes MSC expérimentales pour la surventilation, le débit fixe et la consigne Solar’R. Activation dans les options de l’intégration.
- Effacement des températures et humidités des sondes déclarées absentes.
- Affichage de la version logicielle radio courte et des codes matériels bruts.
- Exemple de capteur de puissance électrique estimée à partir de la modulation et de la puissance nominale des résistances.

## 0.1.0-beta.1 — 2026-12-04

- Création d’une distribution centrée sur la Purevent et son Assistant, à partir du socle EnOcean Extended essayé sur matériel.
- Conservation du domaine `enocean` et des identifiants d’entités historiques.
- Réduction du mapping YAML aux profils MSC Ventilairsec.
- Ajout du code numérique de saison `code_saison` ; un code invalide devient `null`.
- Correction de l’unité de modulation de chauffe : pourcentage, pas watts mesurés.
- Correction de la catégorie du capteur VVENT : diagnostic au lieu de configuration.
- Lecture des états SURV/DEBF sans exiger de canal VLD ; blocage du fallback d’écriture VLD pour ces champs MSC.
- Journal des paquets UTE ramené au niveau debug.
- Modèles de tableau de bord anonymisés, documentation et tests hors ligne.

La bêta 1 a été préparée à partir des essais du composant historique.
