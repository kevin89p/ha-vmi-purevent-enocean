# Provenance et modifications

## Socle conservé

- Dépôt : https://github.com/pledou/ha-enocean
- Révision : `98137827a4b72d97c2fafa46778a1e9d393ff63d`
- Licence du composant : Apache-2.0, texte original conservé dans `LICENSE`.
- Dépendance séparée : `enocean-extended==1.1.1`.

Les tests de trames utilisent [l’encodeur MSC de la bibliothèque à cette version](https://github.com/pledou/enocean/blob/v1.1.1/enocean/protocol/packet.py) et son profil de réception EEP. La commande de surventilation est également décrite dans [le projet de Tux61](https://github.com/Tux61/ha-ventilairsec-enocean). Ces références ne remplacent pas un essai du caisson avec la bêta.

Le domaine `enocean`, les formats d’identifiants et le transport historique sont conservés. Les plateformes inutilisées par Purevent (`light`, `event`) ont été retirées en `0.3.0` ; le mapping fourni et le périmètre de qualification de ce dépôt sont centrés sur Purevent et l’Assistant.

## Fichiers modifiés

- `manifest.json`, `hacs.json`, `strings.json`, traductions : nom, version, liens et présentation du projet ; ajout du français.
- `eep_platform_mapping.yaml` : profils Ventilairsec, catégorie VVENT et unités explicites.
- `eep_devices.py` : PCHAUFF exposé comme modulation en pourcentage.
- `sensor.py` et `purevent.py` : code de saison, gestion de l’absence de sonde, diagnostic des codes radio et validation des champs binaires.
- `switch.py`, `select.py`, `dongle.py` et `config_flow.py` : commandes MSC expérimentales avec contrôle de la réponse récente du caisson et état confirmé à la réception.
- `dongle.py` : diagnostic UTE au niveau debug et validation par champ des trames de sondes internes.
- Documentation, tests, outils et modèles : ajouts de cette distribution.

La configuration d’une installation réelle, ses sauvegardes, ses photos, ses adresses radio et ses journaux complets ne font pas partie du dépôt. Les historiques d’échange ne sont pas redistribués.

La documentation et la présentation de `Tux61/ha-ventilairsec-enocean` ont éclairé les essais initiaux. Aucun code de son pont MQTT n’est copié dans cette distribution.
