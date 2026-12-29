"""Admin-only history panel and WebSocket commands."""

from pathlib import Path

import probatio as vol

from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig

from .const import DOMAIN
from .measurement_services import async_history, measurement_entry
from .profiles import profiles


@websocket_api.websocket_command({"type": f"{DOMAIN}/catalog"})
@websocket_api.require_admin
@websocket_api.async_response
async def catalog(hass, connection, msg):
    items = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get("kind") == "measurement":
            config = {**entry.data, **entry.options}
            items.append({
                "config_entry_id": entry.entry_id, "person_id": config["person_id"],
                "name": config["name"], "metric": config["metric"],
                "unit": config["unit"], "interval_minutes": config["interval_minutes"],
            })
    connection.send_result(msg["id"], {"people": profiles(hass), "measurements": items})


@websocket_api.websocket_command({
    "type": f"{DOMAIN}/history",
    vol.Required("person_id"): str, vol.Optional("config_entry_id"): str,
    vol.Optional("start"): str, vol.Optional("end"): str,
    vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=500)),
    vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def history(hass, connection, msg):
    result = await async_history(
        hass, msg["person_id"], msg.get("start"), msg.get("end"),
        msg.get("config_entry_id"), msg["limit"], msg["offset"],
    )
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    "type": f"{DOMAIN}/record",
    vol.Required("config_entry_id"): str, vol.Required("value"): vol.Any(str, float, int),
    vol.Optional("measured_at"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def record(hass, connection, msg):
    entry = measurement_entry(hass, msg["config_entry_id"])
    row_id = await entry.runtime_data.async_record(msg["value"], msg.get("measured_at"))
    connection.send_result(msg["id"], {"id": row_id})


async def async_setup_panel(hass):
    for handler in (catalog, history, record):
        websocket_api.async_register_command(hass, handler)
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            "/control_medicacion/panel.js",
            str(Path(__file__).parent / "frontend" / "panel.js"),
            False,
        )
    ])
    await panel_custom.async_register_panel(
        hass, frontend_url_path=DOMAIN, webcomponent_name="control-medicacion-panel",
        sidebar_title="Medicación y mediciones", sidebar_icon="mdi:heart-pulse",
        module_url="/control_medicacion/panel.js", require_admin=True,
    )
