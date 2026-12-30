# Frigate HTTPS pour Home Assistant

Le direct et les enregistrements de Frigate dans Home Assistant, en passant uniquement par le port HTTPS authentifié de Frigate (8971).

- Pas de MQTT, pas de port RTSP (8554), pas de port 5000.
- Le navigateur ne parle qu'à Home Assistant. Le compte Frigate reste sur le serveur.
- Aucun réencodage : la vidéo est relayée telle quelle.

## Installation

1. Dans HACS, ouvre **⋮ > Dépôts personnalisés**, ajoute l'adresse de ce dépôt avec le type **Intégration**, puis installe **Frigate HTTPS**. Sans HACS, copie `custom_components/frigate_https` dans le dossier `custom_components` de Home Assistant.
2. Redémarre Home Assistant.
3. Dans Frigate, crée un compte dédié avec le rôle `viewer`.
4. Dans **Paramètres > Appareils et services > Ajouter une intégration**, choisis **Frigate HTTPS**.

| Champ | Valeur |
| --- | --- |
| Adresse HTTPS | `https://IP_FRIGATE:8971` |
| Vérifier le certificat | À décocher seulement si Frigate utilise son certificat auto-signé |

Sans vérification, la liaison reste chiffrée, mais Home Assistant ne peut pas s'assurer qu'il parle bien à Frigate. Un certificat valide est préférable.

Sur le firewall, une seule règle suffit : Home Assistant vers Frigate, TCP 8971.

## Utilisation

**Carte :** ajoute la carte **Frigate HTTPS** à un tableau de bord. Elle est chargée automatiquement.

```yaml
type: custom:frigate-https-card
entity: camera.cam_b
title: Cam B      # facultatif
stream: Légère      # facultatif : flux affiché au démarrage
```

Les qualités proposées sont les noms définis dans `live > streams` pour chaque caméra de Frigate.

**Panneau Médias :** ouvre **Médias > Frigate HTTPS**, puis la caméra, le jour et l'heure. Chaque heure se lit entière ou par tranche de 10 minutes.

## Limites

- Le direct fluide passe par la carte. La fiche standard d'une caméra affiche des images fixes rafraîchies.
- Le navigateur doit savoir lire le codec des caméras. Le H.264 passe partout ; le H.265 dépend de l'appareil.
- Un iPhone demande iOS 17.1 ou plus pour le direct.
- Un lien de lecture reste valable 6 heures et ne donne accès qu'à la caméra et à la période demandées.

## Tests

Testé avec Home Assistant 2025.6 et 2026.10 contre un faux Frigate qui reprend les routes de la version 0.18.

```bash
pip install pytest-homeassistant-custom-component home-assistant-frontend PyTurboJPEG numpy av
pytest
```

Le lecteur [hls.js](https://github.com/video-dev/hls.js) est inclus, sous licence Apache 2.0.
