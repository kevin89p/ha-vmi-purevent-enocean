"""Native, anonymized Home Assistant diagnostics for Purevent."""

from collections.abc import Mapping
from contextlib import suppress
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_DEVICE_PROFILES, DATA_PUREVENT_DIAGNOSTICS
from .diagnostic_state import DiagnosticState
from .purevent import EXPERIMENTAL_COMMANDS, PUREVENT_RORG


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """Build the export without including configuration, identifiers or raw logs."""
    data = hass.data.get(DATA_PUREVENT_DIAGNOSTICS, {}).get(entry.entry_id) or DiagnosticState()
    caissons = []
    profiles = entry.data.get(CONF_DEVICE_PROFILES)
    if isinstance(profiles, Mapping):
        for key, profile in profiles.items():
            if not isinstance(profile, Mapping):
                continue
            with suppress(TypeError, ValueError):
                codes = tuple(int(profile.get(name, 0)) for name in ("rorg", "func", "type"))
                if codes == (PUREVENT_RORG, 1, 0):
                    caissons.append(key)
    return {
        "schema_version": 1,
        "entry_state": entry.state.value,
        "experimental_switch_commands_enabled": bool(entry.options.get(EXPERIMENTAL_COMMANDS)),
        **data.as_dict(monotonic(), caissons),
    }
