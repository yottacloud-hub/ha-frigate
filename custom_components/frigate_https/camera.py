"""Entités caméra."""

from __future__ import annotations

from typing import Any

from homeassistant.components.camera import Camera
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import FrigateError
from .const import DOMAIN
from .coordinator import CameraInfo, FrigateConfigEntry, FrigateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FrigateConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Créer une entité par caméra, y compris celles ajoutées plus tard."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = set(coordinator.data) - known
        known.update(new)
        async_add_entities(FrigateCamera(coordinator, name) for name in sorted(new))

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class FrigateCamera(CoordinatorEntity[FrigateCoordinator], Camera):
    """Une caméra de Frigate (image fixe ; le direct passe par la carte)."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_brand = "Frigate"
    _attr_frame_interval = 1

    def __init__(self, coordinator: FrigateCoordinator, name: str) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        Camera.__init__(self)
        self.frigate_camera = name
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{name}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{name}")},
            name=name.replace("_", " ").replace("-", " ").capitalize(),
            manufacturer="Frigate",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def info(self) -> CameraInfo | None:
        """État de la caméra dans Frigate."""
        return self.coordinator.data.get(self.frigate_camera)

    @property
    def available(self) -> bool:
        """Disponible si Frigate reçoit des images."""
        return super().available and self.info is not None and self.info.fps > 0

    @property
    def is_recording(self) -> bool:
        """Vrai si l'enregistrement est actif."""
        return bool(self.info and self.info.recording)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Informations utiles."""
        return {"frigate_camera": self.frigate_camera}

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Dernière image connue."""
        try:
            return await self.coordinator.client.async_snapshot(
                self.frigate_camera, height
            )
        except FrigateError:
            return None
