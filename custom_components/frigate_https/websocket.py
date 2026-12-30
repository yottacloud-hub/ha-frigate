"""Commandes utilisées par la carte."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import voluptuous as vol
from yarl import URL

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.components.http.auth import async_sign_path
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .api import FrigateError
from .const import DOMAIN
from .coordinator import CameraInfo, FrigateCoordinator
from .recordings import hour_bounds, make_vod_url


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Déclarer les commandes."""
    websocket_api.async_register_command(hass, ws_info)
    websocket_api.async_register_command(hass, ws_live)
    websocket_api.async_register_command(hass, ws_summary)
    websocket_api.async_register_command(hass, ws_play)


@callback
def _find(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> tuple[FrigateCoordinator, CameraInfo] | None:
    """Retrouver la caméra, après contrôle des droits de l'utilisateur."""
    entity_id = msg["entity_id"]
    if not connection.user.permissions.check_entity(entity_id, POLICY_READ):
        raise Unauthorized(entity_id=entity_id)
    entity = er.async_get(hass).async_get(entity_id)
    if entity and entity.platform == DOMAIN and entity.config_entry_id:
        entry = hass.config_entries.async_get_entry(entity.config_entry_id)
        if entry and entry.state is ConfigEntryState.LOADED:
            coordinator: FrigateCoordinator = entry.runtime_data
            name = entity.unique_id.removeprefix(f"{entry.entry_id}_")
            if info := coordinator.data.get(name):
                return coordinator, info
    connection.send_error(
        msg["id"], websocket_api.ERR_NOT_FOUND, f"Caméra Frigate introuvable : {entity_id}"
    )
    return None


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/info", vol.Required("entity_id"): cv.entity_id}
)
@callback
def ws_info(hass, connection, msg) -> None:
    """Flux disponibles pour une caméra."""
    if found := _find(hass, connection, msg):
        connection.send_result(msg["id"], {"streams": list(found[1].streams)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/live",
        vol.Required("entity_id"): cv.entity_id,
        vol.Optional("stream"): str,
    }
)
@callback
def ws_live(hass, connection, msg) -> None:
    """Adresse signée du direct."""
    if not (found := _find(hass, connection, msg)):
        return
    coordinator, info = found
    source = info.streams.get(msg.get("stream", "")) or next(iter(info.streams.values()))
    url = URL(
        f"/api/{DOMAIN}/live/{coordinator.config_entry.entry_id}/{info.name}"
    ).with_query(src=source)
    connection.send_result(
        msg["id"], {"url": async_sign_path(hass, str(url), timedelta(seconds=60))}
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/summary", vol.Required("entity_id"): cv.entity_id}
)
@websocket_api.async_response
async def ws_summary(hass, connection, msg) -> None:
    """Jours et heures enregistrés, du plus récent au plus ancien."""
    if not (found := _find(hass, connection, msg)):
        return
    coordinator, info = found
    try:
        days = await coordinator.client.async_summary(info.name, hass.config.time_zone)
    except FrigateError as err:
        connection.send_error(msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, str(err))
        return
    connection.send_result(
        msg["id"],
        [
            {"day": day["day"], "hours": sorted({h["hour"] for h in day["hours"]})}
            for day in sorted(days, key=lambda d: d["day"], reverse=True)
        ],
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/play",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("day"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
        vol.Required("hour"): vol.Match(r"^\d{2}$"),
    }
)
@callback
def ws_play(hass, connection, msg) -> None:
    """Lien de lecture d'une heure enregistrée."""
    if not (found := _find(hass, connection, msg)):
        return
    coordinator, info = found
    try:
        start, end = hour_bounds(msg["day"], msg["hour"])
        url = make_vod_url(
            hass, coordinator.config_entry.entry_id, info.name, start, end
        )
    except ValueError as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
        return
    connection.send_result(msg["id"], {"url": url, "start": start})
