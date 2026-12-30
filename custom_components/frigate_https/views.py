"""Relais entre le navigateur et Frigate.

Le navigateur ne parle qu'à Home Assistant ; Home Assistant ne parle qu'au
port HTTPS de Frigate. Les identifiants Frigate ne quittent jamais le serveur.
"""

from __future__ import annotations

import asyncio
import logging
import re

import aiohttp
from aiohttp import web

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.http import KEY_HASS_USER, HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .api import FrigateError
from .const import DOMAIN
from .coordinator import FrigateCoordinator
from .recordings import check_vod_token

_LOGGER = logging.getLogger(__name__)
_FILENAME = re.compile(r"[A-Za-z0-9_\-]+\.(m3u8|m4s|mp4|ts)")
_FORWARDED = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Déclarer les vues."""
    hass.http.register_view(LiveView(hass))
    hass.http.register_view(VodView(hass))


def _coordinator(hass: HomeAssistant, entry_id: str) -> FrigateCoordinator:
    entry = hass.config_entries.async_get_entry(entry_id)
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.state is not ConfigEntryState.LOADED
    ):
        raise web.HTTPNotFound
    return entry.runtime_data


class LiveView(HomeAssistantView):
    """Direct : relais WebSocket (MSE). L'adresse est signée par websocket.py."""

    url = f"/api/{DOMAIN}/live/{{entry_id}}/{{camera}}"
    name = f"api:{DOMAIN}:live"

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(
        self, request: web.Request, entry_id: str, camera: str
    ) -> web.StreamResponse:
        """Relayer les messages dans les deux sens."""
        coordinator = _coordinator(self.hass, entry_id)
        info = coordinator.data.get(camera)
        stream = request.query.get("src")
        if info is None or stream not in info.streams.values():
            raise web.HTTPNotFound
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "camera", DOMAIN, f"{entry_id}_{camera}"
        )
        if entity_id is None or not request[
            KEY_HASS_USER
        ].permissions.check_entity(entity_id, POLICY_READ):
            raise web.HTTPForbidden

        try:
            upstream = await coordinator.client.async_live(stream)
        except FrigateError as err:
            _LOGGER.warning("Direct de %s indisponible : %s", camera, err)
            raise web.HTTPBadGateway from err

        browser = web.WebSocketResponse(heartbeat=30, max_msg_size=64 * 1024)
        tasks: list[asyncio.Task] = []
        try:
            await browser.prepare(request)
            tasks = [
                asyncio.create_task(_pump(browser, upstream)),
                asyncio.create_task(_pump(upstream, browser)),
            ]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await upstream.close()
            if browser.prepared:
                await browser.close()
        return browser


async def _pump(
    source: web.WebSocketResponse | aiohttp.ClientWebSocketResponse,
    target: web.WebSocketResponse | aiohttp.ClientWebSocketResponse,
) -> None:
    async for msg in source:
        if msg.type is aiohttp.WSMsgType.TEXT:
            await target.send_str(msg.data)
        elif msg.type is aiohttp.WSMsgType.BINARY:
            await target.send_bytes(msg.data)


class VodView(HomeAssistantView):
    """Enregistrements : relais HLS, protégé par la signature du chemin."""

    url = f"/api/{DOMAIN}/vod/{{entry_id}}/{{token}}/{{camera}}/{{start}}/{{end}}/{{filename}}"
    name = f"api:{DOMAIN}:vod"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(
        self,
        request: web.Request,
        entry_id: str,
        token: str,
        camera: str,
        start: str,
        end: str,
        filename: str,
    ) -> web.StreamResponse:
        """Relayer une liste de lecture ou un segment."""
        if not re.fullmatch(r"[0-9]{1,12}", start) or not re.fullmatch(
            r"[0-9]{1,12}", end
        ):
            raise web.HTTPNotFound
        if not check_vod_token(
            self.hass, token, entry_id, camera, int(start), int(end)
        ):
            raise web.HTTPForbidden
        if not _FILENAME.fullmatch(filename):
            raise web.HTTPNotFound

        client = _coordinator(self.hass, entry_id).client
        headers = {"Range": request.headers["Range"]} if "Range" in request.headers else {}
        async def fetch(name: str) -> aiohttp.ClientResponse:
            return await client.async_open(
                client.url("vod", camera, "start", start, "end", end, name),
                headers={**headers, "Accept-Encoding": "identity"},
            )

        try:
            upstream = await fetch(filename)
            if filename == "master.m3u8" and upstream.status == 200:
                # Le lecteur de Home Assistant refuse une liste à deux niveaux
                # avec une adresse relative : on lui donne directement la seule
                # variante, sauf si l'audio est dans une piste séparée.
                text = await upstream.text()
                variants = [
                    line.strip()
                    for line in text.splitlines()
                    if line.strip() and not line.startswith("#")
                ]
                if (
                    len(variants) != 1
                    or "#EXT-X-MEDIA:" in text
                    or not _FILENAME.fullmatch(variants[0])
                    or not variants[0].endswith(".m3u8")
                ):
                    return web.Response(
                        text=text,
                        content_type="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "private, no-store"},
                    )
                upstream.close()
                upstream = await fetch(variants[0])
        except (FrigateError, aiohttp.ClientError, TimeoutError) as err:
            raise web.HTTPBadGateway from err

        try:
            if upstream.status not in (200, 206):
                # Ne pas renvoyer 401 : Home Assistant y verrait une attaque.
                raise (
                    web.HTTPNotFound
                    if upstream.status == 404
                    else web.HTTPBadGateway
                )
            response = web.StreamResponse(status=upstream.status)
            for header in _FORWARDED:
                if header in upstream.headers:
                    response.headers[header] = upstream.headers[header]
            response.headers["Cache-Control"] = "private, no-store"
            await response.prepare(request)
            try:
                async for chunk in upstream.content.iter_chunked(64 * 1024):
                    await response.write(chunk)
            except (aiohttp.ClientError, TimeoutError, ConnectionResetError) as err:
                _LOGGER.debug("Lecture interrompue : %s", err)
                if request.transport:
                    request.transport.close()
                return response
            await response.write_eof()
            return response
        finally:
            upstream.close()
