"""Support for EnOcean select entities derived from EEP enums.

Select entities are created dynamically from discovery using EEP enum
definitions. The dispatcher receives (device_id, entities) where `entities`
are `EEPEntityDef`-like objects produced by the EEP loader.

Modified for HA-VMI_Purevent_EnOcean. See docs/provenance.md.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any

from enocean.protocol.eep_metadata import get_field_value_with_enum

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DATA_ENOCEAN, ENOCEAN_DONGLE, LOGGER
from .entity import DynamicEnoceanEntity, EnOceanEntity, async_create_entities_from_eep
from .purevent import (
    BOOST_ACTIVE_UNKNOWN,
    BOOST_COMMANDS,
    BOOST_LABELS,
    BOOST_REPLY_WINDOW,
    BYPASS_POSITIONS,
    PROBE_POSITIONS,
    PUREVENT_RORG,
    VACATION_ACTIVE_UNKNOWN,
    VACATION_COMMANDS,
    VACATION_LABELS,
    VACATION_REPLY_WINDOW,
    VENTILATION_MODES,
    boost_option,
    boost_remaining_text,
    raw_field,
    vacation_days_remaining,
    vacation_option,
    vacation_remaining_text,
    ventilation_mode,
)
from .types import EEPEntityDef


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up EnOcean select entities."""
    enocean_data = hass.data.get(DATA_ENOCEAN, {})
    # Selects are created dynamically from discovery events

    async def _add_selects_from_eep(device_id, entities_list, rorg, func, type_):
        """Add select entities for a discovered device from EEP profile."""
        await async_create_entities_from_eep(
            hass,
            config_entry,
            device_id,
            entities_list,
            rorg,
            func,
            type_,
            platform_type="select",
            entity_class=DynamicEnOceanSelect,
            async_add_entities=async_add_entities,
        )

    # Register the callback in the platform callbacks registry
    platform_callbacks = enocean_data.get("platform_callbacks", {})
    platform_callbacks["select"] = _add_selects_from_eep


class EnOceanSelect(EnOceanEntity, SelectEntity):
    """Representation of an EnOcean select entity (EEP enum)."""

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        data_field: str,
        options: list[str] | None = None,
        entity_name: str | None = None,
        attr_name: str | None = None,
        fields: EEPEntityDef | None = None,
    ) -> None:
        """Initialize the select entity."""
        EnOceanEntity.__init__(
            self,
            dev_id,
            data_field=data_field or dev_name,
            dev_name=dev_name,
            dev_class=None,
            attr_name=attr_name or entity_name,
            fields=fields,
        )
        SelectEntity.__init__(self)
        self._data_field: str = data_field or dev_name
        self._attr_options = options or []
        self._current_option: str | None = None

    @property
    def current_option(self) -> str | None:
        """Return currently selected option."""
        return self._current_option

    async def async_select_option(self, option: str) -> None:
        """Select an option.

        NOTE: This implementation only updates local state. Sending the
        selection back to the device requires composing and sending the
        appropriate EEP command; that can be implemented later when a
        command mapping is available.
        """
        if option not in self._attr_options:
            return
        self._current_option = option
        self.async_write_ha_state()

    @callback
    def value_changed(self, packet: Any) -> None:
        """Update current option based on incoming packet.

        Try to pick a meaningful value from `packet.parsed` when available.
        """
        # If packet provides parsed values, try to extract the field
        parsed = getattr(packet, "parsed", None)
        if parsed and self._data_field:
            try:
                entry = parsed.get(self._data_field)
                if isinstance(entry, dict):
                    raw = (
                        entry.get("raw_value") or entry.get("value") or entry.get("raw")
                    )
                else:
                    raw = entry

                # Match raw value to options by description or numeric value
                if raw is not None:
                    raw_str = str(raw)
                    for opt in self._attr_options:
                        if opt == raw_str or opt.lower() == raw_str.lower():
                            self._current_option = opt
                            self.schedule_update_ha_state()
                            return
            except (AttributeError, KeyError, TypeError, ValueError) as err:
                LOGGER.debug(
                    "Failed to map packet to select option for %s: error: %s",
                    self._attr_unique_id,
                    err,
                )


class DynamicEnOceanSelect(DynamicEnoceanEntity, EnOceanSelect, RestoreEntity):
    """Generic dynamic select that parses EEP enums using Parser.

    This select can be configured per-instance with explicit EEP
    identifiers (rorg/func/type) and an optional fields mapping.
    """

    def __init__(
        self,
        dev_id: list[int],
        rorg: int,
        rorg_func: int,
        rorg_type: int,
        dev_name: str,
        data_field: str,
        device_class: str | None = None,
        fields: EEPEntityDef | None = None,
        enum_options: list[str] | None = None,
        attr_name: str | None = None,
    ) -> None:
        """Initialize the dynamic select entity."""
        # Initialize shared dynamic behaviour then set device-specific attrs
        options = enum_options or []

        DynamicEnoceanEntity.__init__(
            self,
            dev_id,
            dev_name=dev_name,
            data_field=data_field,
            rorg=rorg,
            rorg_func=rorg_func,
            rorg_type=rorg_type,
            dev_class=device_class,
            fields=fields,
            attr_name=attr_name,
        )
        EnOceanSelect.__init__(
            self,
            dev_id,
            dev_name=dev_name,
            data_field=data_field,
            options=options,
            attr_name=attr_name,
            fields=fields,
        )
        if self._is_purevent_boost:
            self._attr_options = list(BOOST_COMMANDS)
            self._boost_deadline: float | None = None
            self._boost_pending_until = 0.0
            self._attr_extra_state_attributes = {"boost_remaining": "Inconnu"}
        elif self._is_purevent_vacation:
            self._attr_options = list(VACATION_COMMANDS)
            self._vacation_end: datetime | None = None
            self._vacation_pending_until = 0.0
            self._attr_extra_state_attributes = {
                "vacation_remaining": "Inconnu",
                "vacation_end": None,
                "vacation_days_remaining": None,
            }

        # Store command template for sending selected option when available
        # Also store enum_items for value lookup
        self._enum_items = None
        if fields is not None and isinstance(fields, EEPEntityDef):
            if fields.command_template is not None:
                self._command_template = fields.command_template
            if fields.enum_items is not None:
                self._enum_items = fields.enum_items

    @property
    def _is_purevent_boost(self) -> bool:
        return (self._rorg, self._rorg_func, self._rorg_type, self._data_field) == (
            PUREVENT_RORG, 1, 0, "BOOS",
        )

    @property
    def _is_purevent_vacation(self) -> bool:
        return (self._rorg, self._rorg_func, self._rorg_type, self._data_field) == (
            PUREVENT_RORG, 1, 0, "VAC",
        )

    async def async_added_to_hass(self) -> None:
        """Restore the last option on startup and refresh Boost/Vacation countdowns."""
        await super().async_added_to_hass()
        if (
            self._current_option is None
            and (last_state := await self.async_get_last_state()) is not None
        ):
            if last_state.state in self._attr_options:
                self._current_option = last_state.state
            elif self._is_purevent_boost and last_state.state == BOOST_ACTIVE_UNKNOWN:
                self._attr_options = [*BOOST_COMMANDS, BOOST_ACTIVE_UNKNOWN]
                self._current_option = BOOST_ACTIVE_UNKNOWN
            elif self._is_purevent_vacation and last_state.state == VACATION_ACTIVE_UNKNOWN:
                self._attr_options = [*VACATION_COMMANDS, VACATION_ACTIVE_UNKNOWN]
                self._current_option = VACATION_ACTIVE_UNKNOWN
            if self._is_purevent_vacation and self._current_option not in (None, VACATION_LABELS[0]):
                saved_end = (last_state.attributes or {}).get("vacation_end")
                if isinstance(saved_end, str):
                    try:
                        parsed_end = datetime.fromisoformat(saved_end)
                    except ValueError:
                        parsed_end = None
                    if parsed_end is not None:
                        self._vacation_end = (
                            parsed_end.replace(tzinfo=UTC)
                            if parsed_end.tzinfo is None
                            else parsed_end
                        )
        if self._is_purevent_boost:
            self._set_boost_remaining(monotonic())
            self.async_on_remove(async_track_time_interval(
                self.hass, self._async_tick_boost, timedelta(seconds=5),
            ))
        elif self._is_purevent_vacation:
            self._set_vacation_remaining(monotonic(), datetime.now(UTC))
            self.async_on_remove(async_track_time_interval(
                self.hass, self._async_tick_vacation, timedelta(minutes=5),
            ))

    def _set_boost_remaining(self, now: float) -> bool:
        if self._current_option == BOOST_LABELS[0] and now >= self._boost_pending_until:
            self._boost_deadline = None
        remaining = boost_remaining_text(self._current_option, self._boost_deadline, now)
        if self._attr_extra_state_attributes["boost_remaining"] == remaining:
            return False
        self._attr_extra_state_attributes = {"boost_remaining": remaining}
        return True

    @callback
    def _async_tick_boost(self, _now) -> None:
        if self._set_boost_remaining(monotonic()):
            self.async_write_ha_state()

    def _set_vacation_remaining(self, now_mono: float, now_utc: datetime) -> bool:
        if self._current_option == VACATION_LABELS[0] and now_mono >= self._vacation_pending_until:
            self._vacation_end = None
        remaining = vacation_remaining_text(self._current_option, self._vacation_end, now_utc)
        days_left = vacation_days_remaining(self._current_option, self._vacation_end, now_utc)
        end_iso = self._vacation_end.isoformat() if self._vacation_end is not None else None
        attrs = {
            "vacation_remaining": remaining,
            "vacation_end": end_iso,
            "vacation_days_remaining": days_left,
        }
        if self._attr_extra_state_attributes == attrs:
            return False
        self._attr_extra_state_attributes = attrs
        return True

    @callback
    def _async_tick_vacation(self, _now) -> None:
        if self._set_vacation_remaining(monotonic(), datetime.now(UTC)):
            self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Select an option and send command to device if template available."""
        if self._is_purevent_boost:
            if option not in BOOST_COMMANDS:
                raise ServiceValidationError(
                    "Choisis une durée de boost ou Inactif. La durée inconnue est un état reçu du caisson."
                )
            dongle = self.hass.data.get(DATA_ENOCEAN, {}).get(ENOCEAN_DONGLE)
            if dongle is None:
                raise HomeAssistantError("La clé EnOcean est indisponible.")
            minutes = BOOST_COMMANDS[option]
            dongle.send_purevent_boost(self.dev_id, minutes)
            if minutes:
                now = monotonic()
                self._boost_deadline = now + minutes * 60
                self._boost_pending_until = now + BOOST_REPLY_WINDOW
                if self._set_boost_remaining(now):
                    self.async_write_ha_state()
            return

        if getattr(self, "_is_purevent_vacation", False):
            if option not in VACATION_COMMANDS:
                raise ServiceValidationError(
                    "Choisis une durée de vacances ou Inactif. La durée inconnue est un état reçu du caisson."
                )
            dongle = self.hass.data.get(DATA_ENOCEAN, {}).get(ENOCEAN_DONGLE)
            if dongle is None:
                raise HomeAssistantError("La clé EnOcean est indisponible.")
            days = VACATION_COMMANDS[option]
            dongle.send_purevent_vacation(self.dev_id, days)
            now_mono = monotonic()
            now_utc = datetime.now(UTC)
            if days:
                self._vacation_end = now_utc + timedelta(days=days)
                self._vacation_pending_until = now_mono + VACATION_REPLY_WINDOW
            else:
                self._vacation_end = None
                self._vacation_pending_until = 0.0
            if self._set_vacation_remaining(now_mono, now_utc):
                self.async_write_ha_state()
            return

        if option not in self._attr_options:
            return

        if self._rorg == PUREVENT_RORG and self._rorg_func == 1 and self._rorg_type == 0:
            if self._data_field == "MF":
                dongle = self.hass.data.get(DATA_ENOCEAN, {}).get(ENOCEAN_DONGLE)
                if dongle is None:
                    raise HomeAssistantError("La clé EnOcean est indisponible.")
                await dongle.async_set_purevent_mode(self.dev_id, VENTILATION_MODES.index(option))
                return
            if self._data_field == "TEMPCSOLAR":
                value = next(
                    (item.get("value") for item in self._enum_items or []
                     if item.get("description") == option),
                    None,
                )
                dongle = self.hass.data.get(DATA_ENOCEAN, {}).get(ENOCEAN_DONGLE)
                if dongle is None:
                    raise HomeAssistantError("La clé EnOcean est indisponible.")
                dongle.send_purevent_command(self.dev_id, "TEMPSOL", value)
                return
            if self._data_field in PROBE_POSITIONS.values():
                raise HomeAssistantError("La position d’une sonde est lue sur le caisson.")
            if self._data_field in BYPASS_POSITIONS:
                raise HomeAssistantError("La position d’un bypass est lue sur le caisson.")

        if self._command_template:
            if self._rorg == PUREVENT_RORG:
                dongle = self.hass.data.get(DATA_ENOCEAN, {}).get(ENOCEAN_DONGLE)
                if dongle is None:
                    raise HomeAssistantError("La clé EnOcean est indisponible.")
            # Find the actual raw value for the selected option using enum_items
            option_value = None
            if self._enum_items:
                # Look up the raw value from enum_items by matching description
                for item in self._enum_items:
                    if item.get("description") == option:
                        option_value = item.get("value")
                        break

            # Fallback to index if enum_items not available (shouldn't happen for enums)
            if option_value is None:
                LOGGER.warning(
                    "No enum_items available for %s, falling back to index (may be incorrect)",
                    self._attr_unique_id,
                )
                option_value = self._attr_options.index(option)

            # Send command using the template
            await self.hass.async_add_executor_job(
                self._send_message,
                self._command_template,
                {
                    "value": option_value,
                    "option": option,
                    "device_id": self.dev_id,
                    "data_field": self._data_field,
                },
                self._rorg,
                self._rorg_func,
                self._rorg_type,
            )

        self._current_option = option
        self.async_write_ha_state()

    @callback
    def value_changed(self, packet: Any) -> None:
        """Update current option based on incoming packet using parser when available."""
        # Prefer packet.parsed if present
        parsed = getattr(packet, "parsed", None)
        if not parsed or not self._data_field:
            return

        if self._is_purevent_boost:
            if "BOOS" not in parsed:
                return
            self._current_option = boost_option(parsed)
            if self._current_option not in (None, BOOST_LABELS[0]):
                self._boost_pending_until = 0.0
            # HA requires the current state to be one of the select's options.
            self._attr_options = list(BOOST_COMMANDS)
            if self._current_option == BOOST_ACTIVE_UNKNOWN:
                self._attr_options.append(BOOST_ACTIVE_UNKNOWN)
            self._set_boost_remaining(monotonic())
            self.schedule_update_ha_state()
            return

        if getattr(self, "_is_purevent_vacation", False):
            if "VAC" not in parsed:
                return
            self._current_option = vacation_option(parsed)
            if self._current_option not in (None, VACATION_LABELS[0]):
                self._vacation_pending_until = 0.0
            self._attr_options = list(VACATION_COMMANDS)
            if self._current_option == VACATION_ACTIVE_UNKNOWN:
                self._attr_options.append(VACATION_ACTIVE_UNKNOWN)
            self._set_vacation_remaining(monotonic(), datetime.now(UTC))
            self.schedule_update_ha_state()
            return

        if (self._rorg, self._rorg_func, self._rorg_type, self._data_field) == (PUREVENT_RORG, 1, 0, "MF"):
            if (mode := ventilation_mode(parsed)) is not None:
                self._current_option = VENTILATION_MODES[mode]
                self.schedule_update_ha_state()
            return

        if self._rorg == PUREVENT_RORG and self._data_field == "TEMPCSOLAR":
            if self._data_field not in parsed:
                return
            value = raw_field(parsed, self._data_field)
            self._current_option = next(
                (item.get("description") for item in self._enum_items or []
                 if item.get("value") == value),
                None,
            )
            self.schedule_update_ha_state()
            return

        # Try to get the enum-resolved value first (for proper description mapping)
        # Prefer using the original EEP fields mapping (dict) for enum resolution
        fields_mapping = None
        if isinstance(self._fields, dict):
            fields_mapping = self._fields
        else:
            fields_mapping = getattr(self._fields, "raw_fields", None)

        # Use get_field_value_with_enum to properly map raw values to descriptions
        if fields_mapping and get_field_value_with_enum is not None:
            try:
                value = get_field_value_with_enum(
                    parsed, self._data_field, fields_mapping
                )
                if value is not None:
                    value_str = str(value)
                    for opt in self._attr_options:
                        if opt == value_str or opt.lower() == value_str.lower():
                            self._current_option = opt
                            self.schedule_update_ha_state()
                            return
            except (AttributeError, KeyError, TypeError, ValueError) as err:
                LOGGER.debug(
                    "Failed to get enum value for %s: %s",
                    self._attr_unique_id,
                    err,
                )

        # Fallback: try direct value extraction without enum mapping
        # For enum fields, prefer 'value' (enum description) over 'raw_value' (numeric)
        try:
            entry = parsed.get(self._data_field)
            if isinstance(entry, dict):
                raw = entry.get("value") or entry.get("raw_value") or entry.get("raw")
            else:
                raw = entry

            if raw is not None:
                raw_str = str(raw)
                for opt in self._attr_options:
                    if opt == raw_str or opt.lower() == raw_str.lower():
                        self._current_option = opt
                        self.schedule_update_ha_state()
                        return
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            LOGGER.debug(
                "Failed to map packet to select option for %s: error: %s",
                self._attr_unique_id,
                err,
            )
