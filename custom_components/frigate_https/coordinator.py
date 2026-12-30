"""Suivi de l'état de Frigate."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import FrigateAuthError, FrigateClient, FrigateError
from .const import CONFIG_REFRESH, DOMAIN, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)


@dataclass
class CameraInfo:
    """Ce que l'on sait d'une caméra."""

    name: str
    recording: bool
    streams: dict[str, str] = field(default_factory=dict)
    fps: float = 0


class FrigateCoordinator(DataUpdateCoordinator[dict[str, CameraInfo]]):
    """Interroge régulièrement Frigate."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: FrigateClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self._cameras: dict[str, dict] = {}
        self._config_time = 0.0

    async def _async_update_data(self) -> dict[str, CameraInfo]:
        try:
            now = monotonic()
            if (
                not self._cameras
                or now - self._config_time > CONFIG_REFRESH.total_seconds()
            ):
                self._cameras = (await self.client.async_config()).get("cameras", {})
                self._config_time = now
            stats = (await self.client.async_stats()).get("cameras", {})
        except FrigateAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FrigateError as err:
            raise UpdateFailed(str(err)) from err

        return {
            name: CameraInfo(
                name=name,
                recording=bool(conf.get("record", {}).get("enabled")),
                streams=conf.get("live", {}).get("streams") or {name: name},
                fps=stats.get(name, {}).get("camera_fps") or 0,
            )
            for name, conf in self._cameras.items()
            if conf.get("enabled", True)
        }


type FrigateConfigEntry = ConfigEntry[FrigateCoordinator]
