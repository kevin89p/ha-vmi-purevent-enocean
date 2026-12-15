"""Expose the Purevent dashboard installer through the Home Assistant frontend."""

import asyncio
from pathlib import Path

import probatio as pr

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN, INTEGRATION_VERSION
from .dashboard import DASHBOARD_TITLE, build_dashboard
from .purevent import (
    DEFAULT_FILTER_REPLACEMENT_DAYS,
    EXPERIMENTAL_COMMANDS,
    FILTER_REPLACEMENT_DAYS,
)

PANEL_PATH = "purevent-dashboard-setup"
PANEL_MODULE = "/api/enocean/purevent-dashboard-setup.js"
CHART_MODULE = "/api/enocean/purevent-history-chart.js"


async def async_register_dashboard_chart(hass: HomeAssistant) -> None:
    """Make the bundled cards available to dashboards created by the integration."""
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            CHART_MODULE,
            str(Path(__file__).with_name("purevent_history_chart.js")),
            cache_headers=False,
        ),
    ])
    frontend.add_extra_js_url(hass, f"{CHART_MODULE}?v={INTEGRATION_VERSION}")


async def async_setup_dashboard_panel(hass: HomeAssistant) -> None:
    """Register a hidden admin panel when an administrator opens the wizard."""
    lock = hass.data.setdefault("enocean_purevent_dashboard_lock", asyncio.Lock())
    async with lock:
        if frontend.async_panel_exists(hass, PANEL_PATH):
            return
        await hass.http.async_register_static_paths([
            StaticPathConfig(
                PANEL_MODULE,
                str(Path(__file__).with_name("dashboard_setup.js")),
                cache_headers=False,
            ),
        ])
        websocket_api.async_register_command(hass, websocket_dashboard)
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_PATH,
            webcomponent_name=PANEL_PATH,
            module_url=f"{PANEL_MODULE}?v={INTEGRATION_VERSION}",
            require_admin=True,
        )


def _dashboard_devices(hass, entry_id):
    """Map known Purevent fields to their actual entity IDs by device."""
    devices = dr.async_get(hass)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry_id)
    paired = {}
    for entity in entities:
        if not entity.device_id or entity.platform != DOMAIN:
            continue
        device = devices.async_get(entity.device_id)
        if device is None or device.disabled_by:
            continue
        identifier, _, field = entity.unique_id.partition("-")
        if not field or (DOMAIN, identifier) not in device.identifiers:
            continue
        # Older registry entries can retain a channel suffix for the two switches.
        if entity.domain == "switch" and field.startswith(("surv_channel_", "debf_channel_")):
            field = field.partition("_")[0]
        _, fields, signatures = paired.setdefault(device.id, (device, {}, set()))
        signatures.add((entity.domain, field))
        if entity.disabled_by is None:
            fields[field] = entity.entity_id

    caissons = {}
    assistants = {}
    for device_id, (device, fields, signatures) in paired.items():
        if fields and {("sensor", "etats"), ("select", "mf")} <= signatures:
            caissons[device_id] = (device, fields)
        elif {"temp", "hum"} & fields.keys() and {("sensor", "temp"), ("sensor", "hum")} <= signatures:
            assistants[device_id] = (device, fields)
    return caissons, assistants


def _device_choices(devices, fallback):
    choices = []
    for index, (device_id, (device, _)) in enumerate(devices.items(), start=1):
        name = device.name
        if not name or name.startswith("EnOcean "):
            name = fallback if len(devices) == 1 else f"{fallback} {index}"
        choices.append({"id": device_id, "name": device.name_by_user or name})
    return choices


@websocket_api.require_admin
@websocket_api.websocket_command({
    "type": "enocean/purevent_dashboard",
    pr.Optional("caisson"): str,
    pr.Optional("assistant"): str,
    pr.Optional("estimated_power"): str,
    pr.Optional("filter_replacement_days", default=365): pr.All(int, pr.Range(min=1)),
    pr.Optional("french", default=True): bool,
})
def websocket_dashboard(hass, connection, msg):
    """List paired devices or build a dashboard for an explicit selection."""
    entry = next((
        entry for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ), None)
    caissons, assistants = _dashboard_devices(hass, entry.entry_id) if entry else ({}, {})
    if "caisson" not in msg:
        filter_days = (
            entry.options.get(FILTER_REPLACEMENT_DAYS, DEFAULT_FILTER_REPLACEMENT_DAYS)
            if entry
            else DEFAULT_FILTER_REPLACEMENT_DAYS
        )
        connection.send_result(msg["id"], {
            "caissons": _device_choices(caissons, DASHBOARD_TITLE),
            "assistants": _device_choices(assistants, "Assistant VMI"),
            "filter_replacement_days": filter_days,
        })
        return

    caisson = caissons.get(msg["caisson"])
    assistant_id = msg.get("assistant")
    if caisson is None or (assistant_id is not None and assistant_id not in assistants):
        connection.send_error(msg["id"], "unknown_device", "Purevent device unavailable")
        return
    estimated_power = msg.get("estimated_power")
    if estimated_power is not None:
        power_state = hass.states.get(estimated_power)
        if (
            power_state is None or power_state.domain != "sensor"
            or power_state.attributes.get("unit_of_measurement") != "W"
        ):
            connection.send_error(msg["id"], "unknown_sensor", "Expected an estimated power sensor in W")
            return

    fields = caisson[1]
    measured_probes = tuple(
        field for slot in range(5)
        if (field := f"temp{slot}") in fields
        and (state := hass.states.get(fields[field])) is not None
        and state.state not in {STATE_UNKNOWN, STATE_UNAVAILABLE}
    )
    probe_positions = {
        slot: state.state for slot in range(5)
        if (field := f"pos{slot}") in fields
        and (state := hass.states.get(fields[field])) is not None
    }
    outdoor = hass.states.get(fields["tempext"]) if "tempext" in fields else None
    dashboard = build_dashboard(
        fields,
        assistants[assistant_id][1] if assistant_id is not None else {},
        experimental=bool(entry.options.get(EXPERIMENTAL_COMMANDS)),
        french=msg["french"],
        measured_probes=measured_probes,
        probe_positions=probe_positions,
        outdoor_measured=outdoor is not None and outdoor.state not in {STATE_UNKNOWN, STATE_UNAVAILABLE},
        estimated_power=estimated_power,
        filter_replacement_days=msg["filter_replacement_days"],
    )
    connection.send_result(msg["id"], {"config": dashboard, "anchors": list(fields.values())})
