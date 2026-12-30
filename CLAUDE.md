# ha-frigate

Intégration Home Assistant (`frigate_https`) : direct et enregistrements de Frigate, uniquement par son port HTTPS authentifié (8971). Réponses, commentaires et documentation en français.

## Contraintes à respecter

- Pas de MQTT, pas de RTSP (8554), pas de port 5000, pas de `http://`.
- Le navigateur ne parle qu'à Home Assistant ; les identifiants Frigate restent côté serveur.
- Aucun réencodage.
- Domaine `frigate_https`, pour ne pas entrer en conflit avec l'intégration officielle `frigate`.
- Ne jamais commiter d'adresse IP réelle, de mot de passe ou de configuration personnelle.

## Architecture (`custom_components/frigate_https`)

| Fichier | Rôle |
| --- | --- |
| `api.py` | Client Frigate : connexion, jeton Bearer, reconnexion sur 401 |
| `coordinator.py` | `/api/stats` toutes les 30 s, `/api/config` toutes les 10 min |
| `views.py` | Relais du direct (WebSocket MSE) et des enregistrements (HLS) |
| `websocket.py` | Commandes de la carte, avec contrôle des droits par entité |
| `recordings.py` | Liens de lecture signés (HMAC, 6 h) |
| `media_source.py` | Panneau Médias |
| `frontend/frigate-https-card.js` | Carte, sans étape de compilation |

Routes Frigate utilisées : `/api/login`, `/api/config`, `/api/stats`, `/api/{cam}/latest.jpg`, `/api/{cam}/recordings/summary`, `/vod/{cam}/start/{s}/end/{e}/…`, `/live/mse/api/ws?src=…`.

## Pièges déjà rencontrés

- Panneau Médias : `media_content_type` doit valoir `video` et le type résolu `application/x-mpegURL`, sinon le lecteur refuse la vidéo.
- Le lecteur de Home Assistant échoue sur une liste HLS à deux niveaux avec une adresse relative : `views.py` renvoie directement la variante unique de `master.m3u8`.
- La signature des enregistrements est dans le chemin, pour que les segments relatifs en héritent.
- Changer `VERSION` dans `const.py` et `version` dans `manifest.json` ensemble : la première force le rechargement de la carte.

## Tests

```bash
python -m venv .venv && . .venv/bin/activate   # Python 3.14 pour un Home Assistant récent
pip install pytest-homeassistant-custom-component home-assistant-frontend PyTurboJPEG numpy av
pytest
```

`tests/fake_frigate.py` simule Frigate 0.18.

## État

- Fait : 14 tests automatiques sur Home Assistant 2025.6 et 2026.10. Carte, reprise après coupure et panneau Médias vérifiés dans Chrome avec un vrai go2rtc.
- Pas encore vérifié : un vrai serveur Frigate, de vraies caméras, l'application mobile, Safari et iOS.
- À faire : essayer sur une installation réelle.
