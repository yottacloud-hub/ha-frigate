"""Constantes de l'intégration Frigate HTTPS."""

from datetime import timedelta

DOMAIN = "frigate_https"
VERSION = "1.0.0"

SCAN_INTERVAL = timedelta(seconds=30)
CONFIG_REFRESH = timedelta(minutes=10)

# Durée de validité d'un lien de lecture (il est renouvelé à chaque lecture).
VOD_LINK_LIFETIME = timedelta(hours=6)
MAX_VOD_SECONDS = 4 * 3600

STATIC_URL = "/frigate_https_static"
