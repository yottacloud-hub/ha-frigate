"""Frigate dans Home Assistant, uniquement par HTTPS."""

from __future__ import annotations

from pathlib import Path

from aiohttp import DummyCookieJar

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import (
    CONF_PASSWORD,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.typing import ConfigType

from . import views, websocket
from .api import FrigateClient
from .const import DOMAIN, STATIC_URL, VERSION
from .coordinator import FrigateConfigEntry, FrigateCoordinator

PLATFORMS = [Platform.CAMERA]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Déclarer la carte, les vues et les commandes, une seule fois."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), True)]
    )
    add_extra_js_url(hass, f"{STATIC_URL}/frigate-https-card.js?v={VERSION}")
    views.async_setup(hass)
    websocket.async_setup(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FrigateConfigEntry) -> bool:
    """Se connecter à Frigate."""
    client = FrigateClient(
        async_create_clientsession(
            hass,
            verify_ssl=entry.data[CONF_VERIFY_SSL],
            cookie_jar=DummyCookieJar(),
        ),
        entry.data[CONF_URL],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = FrigateCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FrigateConfigEntry) -> bool:
    """Arrêter l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
