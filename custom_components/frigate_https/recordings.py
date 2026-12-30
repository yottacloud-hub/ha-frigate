"""Outils communs aux enregistrements : heures et liens de lecture."""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import hmac
import secrets
import time

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN, MAX_VOD_SECONDS, VOD_LINK_LIFETIME

_SECRET: HassKey[bytes] = HassKey(f"{DOMAIN}_secret")


def _signature(
    hass: HomeAssistant, entry_id: str, camera: str, start: int, end: int, expires: int
) -> str:
    key = hass.data.setdefault(_SECRET, secrets.token_bytes(32))
    message = "\n".join((entry_id, camera, str(start), str(end), str(expires)))
    return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


def make_vod_url(
    hass: HomeAssistant, entry_id: str, camera: str, start: int, end: int
) -> str:
    """Lien temporaire, limité à cette caméra et à cette période.

    La signature est dans le chemin : les segments vidéo, relatifs à la liste
    de lecture, en héritent donc automatiquement.
    """
    end = min(end, int(time.time()))
    if not 0 < end - start <= MAX_VOD_SECONDS:
        raise ValueError("Période invalide")
    expires = int(time.time() + VOD_LINK_LIFETIME.total_seconds())
    signature = _signature(hass, entry_id, camera, start, end, expires)
    return (
        f"/api/{DOMAIN}/vod/{entry_id}/{expires}-{signature}"
        f"/{camera}/{start}/{end}/master.m3u8"
    )


def check_vod_token(
    hass: HomeAssistant, token: str, entry_id: str, camera: str, start: int, end: int
) -> bool:
    """Vérifier la signature et la date limite d'un lien."""
    expires_text, _, signature = token.partition("-")
    if not (expires_text.isascii() and expires_text.isdigit()):
        return False
    if not signature.isascii():
        return False
    expires = int(expires_text)
    expected = _signature(hass, entry_id, camera, start, end, expires)
    return hmac.compare_digest(signature, expected) and expires > time.time()


def hour_bounds(day: str, hour: str) -> tuple[int, int]:
    """Début et fin (en secondes) d'une heure locale."""
    start = datetime.fromisoformat(f"{day}T{int(hour):02d}:00:00").replace(
        tzinfo=dt_util.get_default_time_zone()
    )
    return int(start.timestamp()), int(start.timestamp()) + int(
        timedelta(hours=1).total_seconds()
    )
