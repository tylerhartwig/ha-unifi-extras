"""Config flow for UniFi Extras."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import client_from_config, load_app_names
from .api import UnifiAuthError, UnifiCertificateError, UnifiError, get_fingerprint
from .const import (
    CONF_APP_DEVICES,
    CONF_APPS,
    CONF_FINGERPRINT,
    CONF_SITE,
    CONF_WIFI_DEVICES,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

_LOGIN = {
    vol.Required(CONF_USERNAME): str,
    vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
}
USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
        **_LOGIN,
        vol.Required(CONF_SITE, default="default"): str,
    }
)


class ExtrasConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ExtrasOptionsFlow:
        return ExtrasOptionsFlow()

    async def _console_id(self, errors: dict[str, str]) -> str | None:
        """Log in and return the console's id. A certificate problem is raised."""
        try:
            info = (await client_from_config(self.hass, self._data).fetch("sysinfo"))["data"][0]
            return info["anonymous_controller_id"]
        except UnifiCertificateError:
            raise
        except UnifiAuthError:
            errors["base"] = "invalid_auth"
        except UnifiError as err:
            _LOGGER.debug("Setup failed: %s", err)
            errors["base"] = "cannot_connect"
        except (KeyError, IndexError, TypeError):
            _LOGGER.exception("Unexpected response from the console")
            errors["base"] = "unexpected"
        return None

    async def _finish(self, console_id: str) -> ConfigFlowResult:
        await self.async_set_unique_id(console_id)
        if self.source == SOURCE_RECONFIGURE:
            self._abort_if_unique_id_mismatch(reason="wrong_console")
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), data=self._data
            )
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="UniFi Extras", data=self._data)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data = {**user_input, CONF_URL: user_input[CONF_URL].rstrip("/")}
            if not self._data[CONF_URL].startswith("https://"):
                errors[CONF_URL] = "https_required"
            else:
                try:
                    if console_id := await self._console_id(errors):
                        return await self._finish(console_id)
                except UnifiCertificateError:
                    return await self.async_step_certificate()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            known = self._get_reconfigure_entry().data
            user_input_defaults = {k: known[k] for k in (CONF_URL, CONF_USERNAME, CONF_SITE)}
            return self.async_show_form(
                step_id="user",
                data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input_defaults),
            )
        return await self.async_step_user(user_input)

    async def async_step_certificate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Consoles sign their own certificate: show it, and trust only that one."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                if console_id := await self._console_id(errors):
                    return await self._finish(console_id)
            except UnifiCertificateError:
                errors["base"] = "certificate_changed"
        if user_input is None or errors.get("base") == "certificate_changed":
            try:
                self._data[CONF_FINGERPRINT] = await get_fingerprint(self._data[CONF_URL])
            except UnifiError:
                return self.async_abort(reason="cannot_connect")
        if errors.get("base") == "invalid_auth":
            fingerprintless = {k: v for k, v in self._data.items() if k != CONF_FINGERPRINT}
            return self.async_show_form(
                step_id="user",
                data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, fingerprintless),
                errors=errors,
            )
        digits = self._data[CONF_FINGERPRINT].upper()
        return self.async_show_form(
            step_id="certificate",
            description_placeholders={
                "fingerprint": ":".join(digits[i : i + 2] for i in range(0, len(digits), 2))
            },
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data = {**entry.data, **user_input}
            try:
                if console_id := await self._console_id(errors):
                    await self.async_set_unique_id(console_id)
                    self._abort_if_unique_id_mismatch(reason="wrong_console")
                    return self.async_update_reload_and_abort(entry, data=self._data)
            except UnifiCertificateError:
                errors["base"] = "certificate_changed"
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_LOGIN), {CONF_USERNAME: entry.data[CONF_USERNAME]}
            ),
            description_placeholders={"url": entry.data[CONF_URL]},
            errors=errors,
        )


class ExtrasOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        names = await self.hass.async_add_executor_job(load_app_names)
        client = client_from_config(self.hass, self.config_entry.data)
        try:
            usage = await client.fetch("app_usage", window_s=30 * 86400)
            seen = {
                (u["category"] << 16) + u["application"]
                for c in usage["client_usage_by_app"]
                for u in c["usage_by_app"]
            }
            users = {
                x["client"]["mac"]: _name(x["client"]) for x in usage["client_usage_by_app"]
            }
            devices = {
                x["mac"]: _name(x)
                for x in (await client.fetch("clients"))["data"]
                if not x.get("is_wired")
            }
        except (UnifiError, KeyError, TypeError):
            return self.async_abort(reason="cannot_connect")
        # Apps used here in the last month come first.
        apps = sorted(names, key=lambda a: (a not in seen, names[a].lower()))
        for key, known in ((CONF_WIFI_DEVICES, devices), (CONF_APP_DEVICES, users)):
            for mac in options.get(key, []):
                known.setdefault(mac, users.get(mac, "Not seen lately"))
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_APPS, default=options.get(CONF_APPS, [])): _select(
                        {str(a): names[a] for a in apps}
                    ),
                    vol.Optional(
                        CONF_APP_DEVICES, default=options.get(CONF_APP_DEVICES, [])
                    ): _select(_labels(users)),
                    vol.Optional(
                        CONF_WIFI_DEVICES, default=options.get(CONF_WIFI_DEVICES, [])
                    ): _select(_labels(devices)),
                }
            ),
        )


def _name(device: dict[str, Any]) -> str:
    return device.get("name") or device.get("hostname") or device["mac"]


def _labels(devices: dict[str, str]) -> dict[str, str]:
    return {
        mac: f"{name} ({mac[-5:]})"
        for mac, name in sorted(devices.items(), key=lambda d: d[1].lower())
    }


def _select(choices: dict[str, str]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[SelectOptionDict(value=v, label=label) for v, label in choices.items()],
            multiple=True,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )
