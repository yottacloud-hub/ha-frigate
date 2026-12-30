"""Enregistrements dans le panneau Médias."""

from __future__ import annotations

from datetime import date

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .api import FrigateError
from .const import DOMAIN
from .coordinator import FrigateCoordinator
from .recordings import hour_bounds, make_vod_url

MIME_HLS = "application/x-mpegURL"
SLICE = 600


async def async_get_media_source(hass: HomeAssistant) -> FrigateMediaSource:
    """Créer la source."""
    return FrigateMediaSource(hass)


class FrigateMediaSource(MediaSource):
    """Navigation : caméra > jour > heure > tranche de 10 minutes."""

    name = "Frigate HTTPS"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _coordinators(self) -> dict[str, FrigateCoordinator]:
        return {
            entry.entry_id: entry.runtime_data
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
        }

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Donner le lien de lecture d'une heure ou d'une tranche."""
        parts = item.identifier.split("/")
        try:
            entry_id, camera, day, hour = parts[:4]
            start, end = hour_bounds(day, hour)
            if len(parts) == 5 and parts[4] in {str(i) for i in range(6)}:
                start += int(parts[4]) * SLICE
                end = start + SLICE
            elif len(parts) != 4:
                raise ValueError("identifiant")
            if camera not in self._coordinators()[entry_id].data:
                raise ValueError("caméra")
            url = make_vod_url(self.hass, entry_id, camera, start, end)
        except (KeyError, ValueError) as err:
            raise Unresolvable("Enregistrement introuvable") from err
        return PlayMedia(url, MIME_HLS)

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """Parcourir les enregistrements."""
        parts = item.identifier.split("/") if item.identifier else []
        coordinators = self._coordinators()
        if not parts:
            return self._folder(
                "",
                self.name,
                [
                    self._folder(f"{entry_id}/{camera}", camera)
                    for entry_id, coordinator in coordinators.items()
                    for camera in sorted(coordinator.data)
                ],
            )

        if (
            len(parts) not in (2, 3, 4)
            or parts[0] not in coordinators
            or parts[1] not in coordinators[parts[0]].data
        ):
            raise BrowseError("Dossier introuvable")
        entry_id, camera = parts[:2]
        prefix = f"{entry_id}/{camera}"

        if len(parts) == 4:
            try:
                hour_bounds(parts[2], parts[3])
            except ValueError as err:
                raise BrowseError("Heure invalide") from err
            hour = parts[3]
            return self._video(
                f"{prefix}/{parts[2]}/{hour}",
                f"{hour}h",
                [
                    self._video(
                        f"{prefix}/{parts[2]}/{hour}/{i}", f"{hour}h{i}0 – {hour}h{i}9"
                    )
                    for i in range(6)
                ],
            )

        try:
            days = {
                day["day"]: day["hours"]
                for day in await coordinators[entry_id].client.async_summary(
                    camera, self.hass.config.time_zone
                )
            }
        except FrigateError as err:
            raise BrowseError(str(err)) from err

        if len(parts) == 2:
            return self._folder(
                prefix,
                camera,
                [
                    self._folder(
                        f"{prefix}/{day}", date.fromisoformat(day).strftime("%d/%m/%Y")
                    )
                    for day in sorted(days, reverse=True)
                ],
            )

        day = parts[2]
        if day not in days:
            raise BrowseError("Aucun enregistrement ce jour")
        hours = sorted({h["hour"] for h in days[day]}, reverse=True)
        return self._folder(
            f"{prefix}/{day}",
            date.fromisoformat(day).strftime("%d/%m/%Y"),
            [
                self._video(f"{prefix}/{day}/{hour}", f"{hour}h", expand=True)
                for hour in hours
            ],
        )

    @staticmethod
    def _folder(
        identifier: str, title: str, children: list[BrowseMediaSource] | None = None
    ) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=identifier,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.VIDEO,
            title=title,
            can_play=False,
            can_expand=True,
            children=children,
        )

    @staticmethod
    def _video(
        identifier: str,
        title: str,
        children: list[BrowseMediaSource] | None = None,
        *,
        expand: bool = False,
    ) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=identifier,
            media_class=MediaClass.VIDEO,
            media_content_type=MediaType.VIDEO,
            title=title,
            can_play=True,
            can_expand=expand or children is not None,
            children=children,
        )
