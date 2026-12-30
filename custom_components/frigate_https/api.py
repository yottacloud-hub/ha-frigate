"""Client HTTPS de l'API authentifiée de Frigate (port 8971)."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=15)
# Pas de limite totale pour les vidéos, seulement une limite d'inactivité.
STREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=10, sock_read=60)


class FrigateError(Exception):
    """Erreur de communication avec Frigate."""


class FrigateCertificateError(FrigateError):
    """Certificat TLS refusé."""


class FrigateAuthError(FrigateError):
    """Identifiants refusés."""


class FrigateRateLimitError(FrigateError):
    """Trop de tentatives de connexion."""


class HttpsRequiredError(ValueError):
    """L'adresse n'utilise pas HTTPS."""


def normalize_url(value: str) -> str:
    """Valider l'adresse et la ramener à https://hote[:port][/chemin]."""
    value = value.strip()
    if "://" not in value:
        value = f"https://{value}"
    try:
        url = URL(value)
        port = url.port
    except ValueError as err:
        raise ValueError("invalid_url") from err
    if url.scheme != "https":
        raise HttpsRequiredError("https_required")
    if not url.host or not port or url.user or url.password:
        raise ValueError("invalid_url")
    return str(url.with_query(None).with_fragment(None)).rstrip("/")


class FrigateClient:
    """Client minimal : connexion, JSON, images, vidéos et WebSocket."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        username: str,
        password: str,
    ) -> None:
        self._session = session
        self._base = url.rstrip("/")
        self._username = username
        self._password = password
        self._token: str | None = None
        self._generation = 0
        self._lock = asyncio.Lock()

    def url(self, *parts: str, **query: str) -> URL:
        """Construire une adresse en encodant chaque segment."""
        url = URL(self._base)
        for part in parts:
            url = url / part
        return url.with_query(query) if query else url

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    async def _login(self, generation: int) -> None:
        """Ouvrir une session, une seule fois si plusieurs requêtes la demandent."""
        async with self._lock:
            if generation != self._generation:
                return
            try:
                async with self._session.post(
                    self.url("api", "login"),
                    json={"user": self._username, "password": self._password},
                    timeout=TIMEOUT,
                    allow_redirects=False,
                ) as resp:
                    if resp.status == 404:
                        # Authentification désactivée dans Frigate.
                        self._token = None
                    elif resp.status == 429:
                        raise FrigateRateLimitError("Trop de tentatives de connexion")
                    elif resp.status in (400, 401, 403, 422):
                        raise FrigateAuthError("Identifiants refusés")
                    elif resp.status != 200:
                        raise FrigateError(f"Connexion impossible ({resp.status})")
                    else:
                        # Le nom du cookie est configurable : on cherche le JWT.
                        token = next(
                            (
                                c.value
                                for c in resp.cookies.values()
                                if c.value.count(".") == 2
                            ),
                            None,
                        )
                        if token is None:
                            raise FrigateError("Frigate n'a pas renvoyé de session")
                        self._token = token
            except aiohttp.ClientConnectorCertificateError as err:
                raise FrigateCertificateError(str(err)) from err
            except (aiohttp.ClientError, TimeoutError) as err:
                raise FrigateError(f"Frigate injoignable : {err}") from err
            self._generation += 1

    async def async_open(
        self,
        url: URL,
        *,
        headers: dict[str, str] | None = None,
        timeout: aiohttp.ClientTimeout = STREAM_TIMEOUT,
    ) -> aiohttp.ClientResponse:
        """Ouvrir une réponse, en se reconnectant si la session a expiré."""
        if self._generation == 0:
            await self._login(0)
        for attempt in range(2):
            generation = self._generation
            try:
                resp = await self._session.get(
                    url,
                    headers={**(headers or {}), **self._headers()},
                    timeout=timeout,
                    allow_redirects=False,
                )
            except aiohttp.ClientConnectorCertificateError as err:
                raise FrigateCertificateError(str(err)) from err
            except (aiohttp.ClientError, TimeoutError) as err:
                raise FrigateError(f"Frigate injoignable : {err}") from err
            if resp.status == 401 and attempt == 0:
                resp.release()
                await self._login(generation)
                continue
            return resp
        raise FrigateError("Session refusée")  # pragma: no cover

    async def async_json(self, *parts: str, **query: str) -> Any:
        """Lire une réponse JSON."""
        resp = await self.async_open(self.url(*parts, **query), timeout=TIMEOUT)
        try:
            if resp.status == 401:
                raise FrigateAuthError("Session refusée")
            if resp.status != 200:
                raise FrigateError(f"{resp.url.path} a répondu {resp.status}")
            return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise FrigateError(f"Réponse invalide : {err}") from err
        finally:
            resp.release()

    async def async_config(self) -> dict[str, Any]:
        """Configuration (caméras et flux)."""
        return await self.async_json("api", "config")

    async def async_stats(self) -> dict[str, Any]:
        """Statistiques (images par seconde)."""
        return await self.async_json("api", "stats")

    async def async_summary(self, camera: str, timezone: str) -> list[dict[str, Any]]:
        """Heures enregistrées, par jour."""
        return await self.async_json(
            "api", camera, "recordings", "summary", timezone=timezone
        )

    async def async_snapshot(self, camera: str, height: int | None) -> bytes | None:
        """Dernière image d'une caméra."""
        query = {"height": str(height)} if height else {}
        resp = await self.async_open(
            self.url("api", camera, "latest.jpg", **query), timeout=TIMEOUT
        )
        try:
            return await resp.read() if resp.status == 200 else None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise FrigateError(str(err)) from err
        finally:
            resp.release()

    async def async_live(self, stream: str) -> aiohttp.ClientWebSocketResponse:
        """Ouvrir le direct (MSE) d'un flux go2rtc."""
        if self._generation == 0:
            await self._login(0)
        for attempt in range(2):
            generation = self._generation
            try:
                return await self._session.ws_connect(
                    self.url("live", "mse", "api", "ws", src=stream),
                    headers=self._headers(),
                    max_msg_size=0,
                    heartbeat=30,
                )
            except aiohttp.WSServerHandshakeError as err:
                if err.status == 401 and attempt == 0:
                    await self._login(generation)
                    continue
                raise FrigateError(f"Direct refusé ({err.status})") from err
            except (aiohttp.ClientError, TimeoutError) as err:
                raise FrigateError(f"Direct injoignable : {err}") from err
        raise FrigateError("Session refusée")  # pragma: no cover
