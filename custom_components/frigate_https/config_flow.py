"""Configuration depuis l'interface."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aiohttp import DummyCookieJar
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import (
    CONF_PASSWORD,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from yarl import URL

from .api import (
    FrigateAuthError,
    FrigateCertificateError,
    FrigateClient,
    FrigateError,
    FrigateRateLimitError,
    HttpsRequiredError,
    normalize_url,
)
from .const import DOMAIN

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): PASSWORD,
        vol.Required(CONF_VERIFY_SSL, default=True): bool,
    }
)


class FrigateConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ajout, modification et reconnexion."""

    VERSION = 1

    async def _async_check(
        self, data: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Tester la connexion ; renvoie les données nettoyées et les erreurs."""
        try:
            data = {**data, CONF_URL: normalize_url(data[CONF_URL])}
        except HttpsRequiredError:
            return data, {CONF_URL: "https_required"}
        except ValueError:
            return data, {CONF_URL: "invalid_url"}
        session = async_create_clientsession(
            self.hass,
            verify_ssl=data[CONF_VERIFY_SSL],
            cookie_jar=DummyCookieJar(),
        )
        client = FrigateClient(
            session, data[CONF_URL], data[CONF_USERNAME], data[CONF_PASSWORD]
        )
        try:
            config = await client.async_config()
        except FrigateCertificateError:
            return data, {"base": "invalid_certificate"}
        except FrigateAuthError:
            return data, {"base": "invalid_auth"}
        except FrigateRateLimitError:
            return data, {"base": "rate_limited"}
        except FrigateError:
            return data, {"base": "cannot_connect"}
        finally:
            session.detach()
        if not isinstance(config, dict) or "cameras" not in config:
            return data, {"base": "cannot_connect"}
        return data, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Première configuration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_check(user_input)
            if not errors:
                self._async_abort_entries_match({CONF_URL: data[CONF_URL]})
                return self.async_create_entry(
                    title=f"Frigate ({URL(data[CONF_URL]).host})", data=data
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Changer l'adresse, le compte ou la vérification du certificat."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_check(user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        suggested = user_input or {
            k: v for k, v in entry.data.items() if k != CONF_PASSWORD
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Identifiants refusés par Frigate."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Redemander le compte."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_check({**entry.data, **user_input})
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=entry.data[CONF_USERNAME]
                    ): str,
                    vol.Required(CONF_PASSWORD): PASSWORD,
                }
            ),
            errors=errors,
        )
