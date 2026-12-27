# Tableaux de bord

## Créer le tableau de bord depuis Home Assistant

1. Associez la VMI et, si vous en avez un, son Assistant.
2. En tant qu’administrateur, ouvrez **Paramètres → Appareils et services → VMI Purevent EnOcean → Configurer → Créer le tableau de bord Purevent**.
3. Ouvrez l’assistant de création. Choisissez le caisson, l’Assistant facultatif et, si vous l’avez configuré, le [capteur de puissance estimée](#chauffe-et-filtre). Renseignez la durée de renouvellement du filtre configurée sur la VMI (365 jours pour 12 mois).
4. Cliquez sur **Créer le tableau de bord**, puis **Ouvrir le tableau de bord**. Il apparaît aussi dans la barre latérale.

| Vue | Contenu |
| --- | --- |
| Pilotage | Modes, Boost, Vacances, surventilation et débit fixe, mesures du caisson et de l’Assistant, résumé de l’autonomie du filtre, débit et températures sur 24 h, chauffe sur 7 jours |
| Chauffe et sondes | Consignes électrique, Hydro’R et de soufflage, températures et humidités disponibles par sonde |
| Entretien | Alerte défaut caisson conditionnelle (`CERR1`/`CERR2`), jauge d’autonomie du filtre, durée de service, vitesse, signal radio, dernière réception, pile de l’Assistant et actualisation des données |

Le tableau utilise les entités du registre, y compris celles renommées avant sa création. Les commutateurs de surventilation et de débit fixe deviennent des commandes lorsque l’option radio expérimentale est activée au moment de la création. Les graphiques utilisent l’historique de Home Assistant. Conservez au moins sept jours dans Recorder pour couvrir la vue de chauffe.

La carte **Mode de ventilation** propose **Eco**, **Std** et **Confort**, correspondant aux débits 1, 2 et 3 de VMI+. La carte **Vacances** permet de choisir une durée en jours (2 à 200 jours) ou de désactiver le mode ; comme le caisson ne renvoie par radio qu’un état actif/inactif, Home Assistant affiche et décompte localement le nombre de jours restants (`vacation_remaining`, conservé au redémarrage via `vacation_end`) tant que le mode Vacances reste actif.

La carte **Boost** propose 15 min, 30 min, 1 heure, 2 heures et 3 h 20 min. Chaque durée est envoyée au caisson en une seule commande. Sélectionnez **Inactif** pour arrêter le Boost.

Le temps restant du **Boost** s’affiche en heures et minutes. Si le caisson indique seulement que le Boost est actif, Home Assistant estime le temps restant à partir de la durée sélectionnée. L’estimation est disponible pour les commandes reçues depuis le dernier chargement de l’intégration.

Après l’arrêt du Boost, l’état de fonctionnement et le débit peuvent arriver dans une transmission distincte. Un message s’affiche tant que la commande indique **Inactif** et que le dernier relevé du caisson indique encore **Mode Boost**.

Le graphique sur 24 h affiche la température extérieure en aire verte translucide. Les courbes restent orange pour l’intérieur, rouge pour la sortie résistance et bleue pour la sortie boucle d’eau. Le débit d’air se distingue par un trait cyan en pointillés, repris dans la légende. Les noms des sondes reprennent leur emplacement quand le caisson l’a communiqué. Si une température extérieure est disponible au moment de la création, le tableau retire la sonde d’entrée d’air de ses cartes et du graphique.

Le graphique sur 24 h affiche les températures à gauche et le débit à droite sur le même axe horaire. Les échelles se règlent sur les courbes visibles, par paliers de 10° pour les températures et de 100 m³/h pour le débit. L’axe des températures peut descendre sous zéro et celui du débit part de zéro. Les valeurs actuelles figurent au-dessus du tracé. Sélectionnez une valeur pour afficher ou masquer sa courbe. Le survol, le toucher et les flèches du clavier permettent de lire les mesures à un instant donné. La carte est incluse dans l’intégration.

Le tableau est éditable dans Home Assistant. Une seconde ouverture de l’assistant pour le même caisson retrouve le tableau existant sans le modifier automatiquement, et propose un bouton dédié pour remplacer sa configuration par la dernière version en conservant le thème (`theme`) et le fond (`background`) déjà configurés sur le tableau et ses vues. Vous pouvez aussi ajuster les cartes directement dans l’éditeur.

## Modèle simple

`examples/dashboard.template.json` utilise les cartes natives pour les réglages, les mesures et les historiques. La carte d’autonomie du filtre est fournie avec l’intégration. Aucun helper, script ou thème supplémentaire n’est requis. Les états SURV/DEBF ne sont pas proposés comme commandes dans ce modèle.

Générer une copie locale :

```sh
python3 tools/render_dashboard.py --vmi-id AABBCCDD --assistant-id 11223344 --output dashboard.local.json
```

Les identifiants sont fictifs. Le générateur accepte aussi le format `AA:BB:CC:DD`, et vérifie qu’un identifiant contient quatre octets. Vérifier ensuite les noms des entités générées dans HA : un renommage, la langue ou l’ajout d’un suffixe par le registre peut changer le nom.

Le fichier `.local.json` est ignoré par Git. Il contient les identifiants saisis et doit rester local. Dans un tableau de bord éditable, ouvrir l’éditeur de configuration YAML puis coller le JSON généré ; le format JSON est un sous-ensemble de YAML.

## Référence avancée

`examples/dashboard-advanced.template.json` reprend la vue élaborée pendant le projet : deux colonnes, codes couleur, graphiques débit/températures, filtre, commandes et chauffe estimée. Les adresses radio sont remplacées par des jetons. Cette vue est une référence à adapter, pas un installateur prêt à l’emploi.

Dépendances de cette référence :

- `apexcharts-card`, `mushroom` et `card-mod` selon les cartes conservées.
- Helpers `sensor.vmi_vue_*` et `sensor.vmi_resistance_puissance_estimee`.
- Script de bascule, timer de boost et automatisation d’arrêt.

La carte distingue le sélecteur Boost, le mode de fonctionnement signalé par le caisson et, si le timer Home Assistant est actif, son décompte local. Si le sélecteur est inactif alors que le caisson signale encore le mode Boost, la carte affiche explicitement cet écart. Le script de bascule doit alors suivre la branche d’arrêt.
- Tableau de correspondance des entités et adaptation des règles à son logement.

Ces dépendances ne sont pas créées automatiquement et les anciennes commandes de navigation ont été neutralisées dans la référence. Choisir le modèle simple pour commencer. Pour réutiliser la référence avancée, le générateur accepte `--template examples/dashboard-advanced.template.json`.

## Chauffe et filtre

Le champ de chauffe est une modulation en pourcentage. Pour obtenir une puissance électrique estimée, remplacez l’entité fictive ci-dessous par votre capteur de modulation. Ajoutez le modèle à la configuration Home Assistant en le fusionnant avec les sections `input_number` et `template` déjà présentes, puis renseignez la puissance nominale des résistances de votre caisson dans le helper créé.

```yaml
input_number:
  vmi_resistance_puissance_nominale:
    name: Puissance nominale des résistances VMI
    min: 0
    max: 10000
    step: 1
    mode: box
    unit_of_measurement: W

template:
  - sensor:
      - name: VMI résistance puissance estimée
        unique_id: vmi_resistance_puissance_estimee
        device_class: power
        state_class: measurement
        unit_of_measurement: W
        availability: >-
          {% set modulation = states('sensor.enocean_aa_bb_cc_dd_puissance_chauffage') | float(-1) %}
          {% set nominale = states('input_number.vmi_resistance_puissance_nominale') | float(0) %}
          {{ nominale > 0 and 0 <= modulation <= 100 }}
        state: >-
          {% set modulation = states('sensor.enocean_aa_bb_cc_dd_puissance_chauffage') | float(-1) %}
          {% set nominale = states('input_number.vmi_resistance_puissance_nominale') | float(0) %}
          {% if nominale > 0 and 0 <= modulation <= 100 %}
            {{ (nominale * modulation / 100) | round(1) }}
          {% else %}
            {{ none }}
          {% endif %}
```

Le calcul suppose une relation proportionnelle entre modulation et puissance électrique. Pour mesurer la consommation réelle, utilisez un compteur électrique sur le circuit concerné.

La carte **Autonomie du filtre** calcule séparément les jours estimés (ainsi que la date estimée de renouvellement) et le pourcentage restant, avec un code couleur dynamique (vert ≥ 40 %, ambre 15–39 %, rouge < 15 %) et l’ouverture du détail (`more-info`) au clic. Les jours dépendent de la durée de renouvellement choisie et du compteur de semaines transmis par le caisson. Le calcul prend le milieu de la semaine en cours comme repère et s’arrête à zéro. Le pourcentage restant est le complément à 100 % de l’indice d’encrassement. Un tiret indique une valeur indisponible. Pour modifier la durée après la création, ajustez `replacement_days` dans les cartes des vues Pilotage et Entretien.

La carte **En service depuis** convertit les jours de fonctionnement transmis par le caisson en années, mois et jours entiers (en omettant les composantes nulles). Elle utilise des années de 365 jours, réparties en douze mois moyens dont le début est arrondi au jour près.

## Visuels de présentation

`docs/assets/dashboard-preview.svg` (vue **Pilotage**) et `docs/assets/maintenance-preview.svg` (vue **Entretien**) sont des maquettes vectorielles reprenant fidèlement l’organisation visuelle et les cartes générées par l’intégration. Les valeurs sont fictives. Les captures originales contenant une identité, un avatar ou des mesures domestiques ne sont pas redistribuées.

![Maquette de la vue Pilotage, données fictives](assets/dashboard-preview.svg)

![Maquette de la vue Entretien, données fictives](assets/maintenance-preview.svg)
