from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

from custom_components.unifi_extras.const import DOMAIN

from .conftest import LAPTOP, TEAMS, ZOOM


def login(console, **changes):
    return {"url": console.url, "username": "viewer", "password": "right", "site": "default", **changes}


async def start(hass, user_input):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await hass.config_entries.flow.async_configure(flow["flow_id"], user_input)


async def test_certificate_is_shown_before_the_password_is_sent(hass, console):
    result = await start(hass, login(console))
    assert result["step_id"] == "certificate"
    shown = result["description_placeholders"]["fingerprint"].replace(":", "").lower()
    assert shown == console.fingerprint
    assert console.requests == []

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["fingerprint"] == console.fingerprint
    assert result["result"].unique_id == "console-1"
    await hass.async_block_till_done()


async def test_wrong_password_returns_to_the_form(hass, console):
    result = await start(hass, login(console, password="wrong"))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert (result["step_id"], result["errors"]) == ("user", {"base": "invalid_auth"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login(console))
    assert result["step_id"] == "certificate"


async def test_plain_http_is_refused(hass, console):
    result = await start(hass, login(console, url="http://127.0.0.1"))
    assert result["errors"] == {"url": "https_required"}


async def test_same_console_twice(hass, console, entry):
    result = await start(hass, login(console))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["reason"] == "already_configured"


async def test_reauth(hass, console, entry):
    console.password = "new"
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "viewer", "password": "new"}
    )
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"
    await hass.async_block_till_done()


async def test_reconfigure_accepts_a_new_certificate(hass, console, entry):
    hass.config_entries.async_update_entry(entry, data={**entry.data, "fingerprint": "00" * 32})
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login(console))
    assert result["step_id"] == "certificate"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["fingerprint"] == console.fingerprint
    await hass.async_block_till_done()


async def test_options_list_used_apps_first_and_add_sensors(hass, console, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    fields = {str(k): v for k, v in result["data_schema"].schema.items()}
    assert fields["apps"].config["options"][0] == {"value": str(ZOOM), "label": "Zoom"}
    assert fields["app_devices"].config["options"] == [{"value": LAPTOP, "label": "laptop (00:01)"}]
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"apps": [str(ZOOM), str(TEAMS)], "app_devices": [], "wifi_devices": []}
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.unifi_extras_microsoft_teams_upload")
