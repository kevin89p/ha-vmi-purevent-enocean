"""Support for EnOcean sensors.

Modified for HA-VMI_Purevent_EnOcean; see docs/provenance.md.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime
import struct
from time import monotonic

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import template
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory  # type: ignore[attr-defined]
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DATA_ENOCEAN,
    LOGGER,
    SIGNAL_OPTIONS_UPDATED,
    SIGNAL_RECEIVE_MESSAGE,
)
from .entity import (
    DynamicEnoceanEntity,
    EnOceanEntity,
    async_create_entities_from_eep,
    format_device_id_hex,
)
from .purevent import (
    BYPASS_HYDROR_FIELDS,
    DEFAULT_FILTER_REPLACEMENT_DAYS,
    FILTER_AUTONOMY_DAYS_FIELD,
    FILTER_REMAINING_FIELD,
    FILTER_REPLACEMENT_DAYS,
    PROBE_POSITIONS,
    PUREVENT_RORG,
    RADIO_DIAGNOSTICS,
    TELEMETRY_FIELDS,
    filter_autonomy_days,
    filter_remaining_percent,
    is_bypass_hydror_packet,
    is_telemetry_packet,
    msc_command,
    probe_measurement,
    radio_diagnostic,
    raw_field,
    season_code,
)
from .types import EEPEntityDef

LAST_DATA_DEBOUNCE_SECONDS = 5.0


@dataclass(frozen=True, kw_only=True)
class EnOceanSensorEntityDescription(SensorEntityDescription):
    """Describes EnOcean sensor entity."""


def _select_sensor_class(entity_def: EEPEntityDef):
    """Select appropriate sensor class based on entity definition."""
    if entity_def.data_field == "RSSI":
        return EnOceanRSSISensor

    if entity_def.data_field == "LAST_DATA_RECEIVED":
        return LastDataReceivedSensor

    if entity_def.data_field == FILTER_REMAINING_FIELD:
        return PureventFilterRemainingSensor

    if entity_def.data_field == FILTER_AUTONOMY_DAYS_FIELD:
        return PureventFilterDaysSensor

    return DynamicEnOceanSensor


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up EnOcean sensor entities."""
    enocean_data = hass.data.get(DATA_ENOCEAN, {})

    # Register callback for EEP-discovered entities
    async def _add_entities_from_eep(
        device_id, entities_list, rorg, rorg_func, rorg_type
    ):
        """Add sensor entities for a discovered device from EEP profile."""
        def _kwargs_factory(ent):
            if getattr(ent, "data_field", None) == FILTER_AUTONOMY_DAYS_FIELD:
                return {"config_entry": config_entry}
            return None

        await async_create_entities_from_eep(
            hass,
            config_entry,
            device_id,
            entities_list,
            rorg,
            rorg_func,
            rorg_type,
            platform_type="sensor",
            entity_class=DynamicEnOceanSensor,
            async_add_entities=async_add_entities,
            entity_kwargs_factory=_kwargs_factory,
            entity_class_factory=_select_sensor_class,
        )

    # Register the callback in the platform callbacks registry
    platform_callbacks = enocean_data.get("platform_callbacks", {})
    platform_callbacks["sensor"] = _add_entities_from_eep


class EnOceanSensor(EnOceanEntity, RestoreSensor):
    """Representation of an EnOcean sensor device such as a power meter."""

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        description: EnOceanSensorEntityDescription,
        fields: EEPEntityDef | None = None,
    ) -> None:
        """Initialize the EnOcean sensor device."""
        # Convert UNDEFINED to None for attr_name
        attr_name_value: str | None = None
        if description.name:
            attr_name_value = str(description.name)
        super().__init__(
            dev_id,
            data_field=description.key,
            attr_name=attr_name_value,
            dev_name=dev_name,
            fields=fields,
        )

        # Apply EEPEntityDef-derived properties when provided
        if fields is not None and isinstance(fields, EEPEntityDef):
            if getattr(fields, "unit", None):
                self._attr_native_unit_of_measurement = fields.unit

            if state_class := getattr(fields, "state_class", None):
                with contextlib.suppress(ValueError):
                    self._attr_state_class = SensorStateClass(state_class)

            if getattr(fields, "suggested_display_precision", None) is not None:
                self._attr_suggested_display_precision = (
                    fields.suggested_display_precision
                )

    async def async_added_to_hass(self) -> None:
        """Call when entity about to be added to hass."""
        # If not None, we got an initial value.
        await super().async_added_to_hass()
        if (sensor_data := await self.async_get_last_sensor_data()) is not None:
            self._attr_native_value = sensor_data.native_value


class EnOceanRSSISensor(EnOceanSensor):
    """Representation of an EnOcean RSSI (signal strength) sensor.

    This sensor monitors the radio signal strength (dBm) of packets
    received from an EnOcean device. Updates are dispatched from the
    dongle whenever a packet is received from the device.
    """

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        rorg: int,
        rorg_func: int,
        rorg_type: int,
        data_field: str,
        device_class: SensorDeviceClass | str | None = None,
        fields: EEPEntityDef | None = None,
        attr_name: str | None = None,
    ) -> None:
        """Initialize the EnOcean RSSI sensor.

        Args:
            dev_id: List of device ID bytes
            dev_name: Human-readable device name
            rorg/rorg_func/rorg_type: EEP identifiers (stored but not used for RSSI)
            data_field: EEP field name (should be "RSSI")
            device_class: Device class for the sensor
            fields: Optional preloaded fields mapping (from EEP)
            attr_name: Optional entity attribute name
        """
        # Create description for EnOceanSensor base class
        description = EnOceanSensorEntityDescription(
            key=data_field or "RSSI",
            name=attr_name or "Signal strength",
            device_class=SensorDeviceClass.SIGNAL_STRENGTH,
            state_class=SensorStateClass.MEASUREMENT,
        )

        # Initialize base EnOceanSensor with fields parameter
        super().__init__(dev_id, dev_name, description, fields=fields)

        # Store EEP identifiers for reference (though RSSI doesn't use EEP parsing)
        self._rorg = rorg
        self._rorg_func = rorg_func
        self._rorg_type = rorg_type
        self._data_field = data_field

    async def async_added_to_hass(self) -> None:
        """Subscribe to RSSI updates from dongle."""
        await super().async_added_to_hass()

        # Subscribe to RSSI updates for this specific device
        device_id_hex = format_device_id_hex(self.dev_id)
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_RECEIVE_MESSAGE}_rssi_{device_id_hex}",
                self._update_rssi,
            )
        )

    @callback
    def _update_rssi(self, dbm_value):
        """Update RSSI value from dongle."""
        self._attr_native_value = dbm_value
        self.schedule_update_ha_state()


class DynamicEnOceanSensor(DynamicEnoceanEntity, EnOceanSensor):
    """Generic dynamic sensor that parses EEP profiles using the generic Parser.

    This sensor can be configured per-instance with an explicit EEP profile
    (rorg/func/type) and an optional fields mapping. If no per-instance
    profile is provided it will fall back to the preloaded Ventilairsec
    parser/fields when available.
    """

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        rorg: int,
        rorg_func: int,
        rorg_type: int,
        data_field: str,
        device_class: SensorDeviceClass | str | None = None,
        fields: EEPEntityDef | None = None,
        attr_name: str | None = None,
    ) -> None:
        """Initialize the dynamic EnOcean sensor.

        Args:
            dev_id: List of device ID bytes
            dev_id_hex: Hex string representation of device ID
            dev_name: Human-readable device name
            data_field: EEP field name to extract
            device_class: Device class for the sensor
            rorg/rorg_func/rorg_type: EEP identifiers for per-instance parsing
            fields: Optional preloaded fields mapping (from load_eep_fields)
            attr_name: Optional entity attribute name (defaults to data_field)
            description: Optional entity description
        """
        EnOceanSensor.__init__(
            self,
            dev_id=dev_id,
            dev_name=dev_name,
            description=EnOceanSensorEntityDescription(
                key=data_field or "sensor",
                name=attr_name or data_field or dev_name,
            ),
            fields=fields,
        )

        # Initialize shared dynamic behaviour
        DynamicEnoceanEntity.__init__(
            self,
            dev_id,
            data_field=data_field or "sensor",
            rorg=rorg,
            rorg_func=rorg_func,
            rorg_type=rorg_type,
            dev_name=dev_name,
            fields=fields,
        )
        # Set sensor-specific attributes
        self._attr_name = attr_name or data_field or dev_name
        self._value_template = None

        # Apply all EEP field properties if available
        if fields is not None and isinstance(fields, EEPEntityDef):
            if fields.unit:
                # `fields.unit` is normalized when the EEPEntityDef is
                # constructed in `eep_devices` so platforms can rely on it
                # being a Home Assistant unit constant where applicable.
                self._attr_native_unit_of_measurement = fields.unit

            if fields.device_class:
                with contextlib.suppress(ValueError):
                    self._attr_device_class = SensorDeviceClass(fields.device_class)
            if fields.state_class:
                with contextlib.suppress(ValueError):
                    self._attr_state_class = SensorStateClass(fields.state_class)
            if fields.value_template:
                self._value_template = fields.value_template
        # Override with explicit device_class parameter if provided
        if device_class is not None:
            # Normalize device_class to enum if it's a string
            if isinstance(device_class, str):
                with contextlib.suppress(ValueError):
                    self._attr_device_class = SensorDeviceClass(device_class)
            else:
                self._attr_device_class = device_class
            # Ensure a valid native unit is set for temperature device class
            if (device_class == SensorDeviceClass.TEMPERATURE) or (
                isinstance(device_class, str) and device_class.lower() == "temperature"
            ):
                # If no unit provided via fields, default to Celsius
                if not getattr(self, "_attr_native_unit_of_measurement", None):
                    self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def value_changed(self, packet):
        """Update the internal state of the sensor when a packet arrives."""
        if not packet.data or len(packet.data) < 2:
            return

        try:
            # Packet should already be parsed by dongle callback
            if not packet.parsed or not self._data_field:
                return

            if self._rorg == PUREVENT_RORG:
                field = self._data_field
                position_field = PROBE_POSITIONS.get(field)
                if position_field and msc_command(packet.data) in (5, 6):
                    if position_field in packet.parsed or field in packet.parsed:
                        self._attr_native_value = probe_measurement(packet.parsed, field)
                        self.schedule_update_ha_state()
                    return
                if field in RADIO_DIAGNOSTICS:
                    if field in packet.parsed:
                        value, code = radio_diagnostic(packet.parsed, field)
                        self._attr_native_value = value
                        self._attr_extra_state_attributes = {"code_radio": code}
                        self.schedule_update_ha_state()
                    return
                if (
                    field in TELEMETRY_FIELDS
                    and field in packet.parsed
                    and (self._rorg_func, self._rorg_type) == (1, 0)
                    and is_telemetry_packet(packet.data)
                    and raw_field(packet.parsed, field) is None
                ):
                    self._attr_native_value = None
                    self.schedule_update_ha_state()
                    return
                if (
                    field in BYPASS_HYDROR_FIELDS
                    and field in packet.parsed
                    and (self._rorg_func, self._rorg_type) == (1, 0)
                    and is_bypass_hydror_packet(packet.data)
                    and raw_field(packet.parsed, field) is None
                ):
                    self._attr_native_value = None
                    self.schedule_update_ha_state()
                    return

            if self._fields:
                # `self._fields` is expected to be an `EEPEntityDef` dataclass.
                # Extract the raw parsed value and apply any enum mapping
                # provided by the dataclass instead of delegating to the
                # library function which expects a dict-like metadata object.
                raw = self._get_parsed_value(packet, self._data_field)
                if raw is None:
                    value = None
                else:
                    enum_opts = getattr(self._fields, "enum_options", None)
                    if enum_opts and isinstance(enum_opts, (list, tuple)):
                        try:
                            idx = int(raw)
                            value = enum_opts[idx] if 0 <= idx < len(enum_opts) else raw
                        except (ValueError, TypeError):
                            value = raw
                    else:
                        value = raw
            else:
                value = self._get_parsed_value(packet, self._data_field)

            if self._rorg == PUREVENT_RORG and self._data_field == "SAIS" and "SAIS" in packet.parsed:
                self._attr_extra_state_attributes = {
                    **(getattr(self, "_attr_extra_state_attributes", None) or {}),
                    "code_saison": season_code(packet.parsed),
                }
                # Invalid season data clears the code, even when no label can be updated.
                if value is None:
                    self.schedule_update_ha_state()

            if value is not None:
                # Apply value_template transformation if configured
                if self._value_template:
                    try:
                        # Create template context with the parsed data
                        # Support both direct field access and value_parsed-style access
                        template_vars = {
                            "value": value,
                            "value_parsed": packet.parsed if packet.parsed else {},
                        }
                        tmpl = template.Template(self._value_template, self.hass)
                        rendered = tmpl.async_render(template_vars)
                        # Try to convert to appropriate type
                        try:
                            self._attr_native_value = float(rendered)
                        except (ValueError, TypeError):
                            self._attr_native_value = rendered
                    except (template.TemplateError, ValueError, TypeError) as err:
                        LOGGER.warning(
                            "Failed to render value_template for %s: %s",
                            self._attr_name,
                            err,
                        )
                        self._attr_native_value = value
                else:
                    self._attr_native_value = value
                self.schedule_update_ha_state()
        except (ValueError, KeyError, OSError, TypeError, struct.error) as err:
            LOGGER.error(
                "Error processing dynamic sensor packet for %s: %s",
                self._attr_name,
                err,
            )


class LastDataReceivedSensor(DynamicEnOceanSensor):
    """Special sensor that tracks the timestamp of the last received packet.

    This sensor doesn't read from packet.parsed like other sensors.
    Instead, it captures the arrival time whenever any packet is received.
    """

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        rorg: int,
        rorg_func: int,
        rorg_type: int,
        fields: EEPEntityDef | None = None,
    ) -> None:
        """Initialize the last data received timestamp sensor."""
        # Initialize as DynamicEnOceanSensor with special data_field
        super().__init__(
            dev_id=dev_id,
            dev_name=dev_name,
            data_field="LAST_DATA_RECEIVED",
            rorg=rorg,
            rorg_func=rorg_func,
            rorg_type=rorg_type,
            fields=fields,
        )
        # Override device_class to timestamp
        self._attr_device_class = SensorDeviceClass.TIMESTAMP
        # Set entity category to diagnostic
        if not self._attr_entity_category:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._last_written: float | None = None

    @callback
    def value_changed(self, packet):
        """Update timestamp when any packet arrives, debounced per burst."""
        now_monotonic = monotonic()
        if (
            self._last_written is not None
            and now_monotonic - self._last_written < LAST_DATA_DEBOUNCE_SECONDS
        ):
            return
        self._last_written = now_monotonic
        self._attr_native_value = datetime.now(UTC)
        self.schedule_update_ha_state()


class PureventFilterRemainingSensor(DynamicEnOceanSensor):
    """Derived sensor exposing remaining filter percentage (100 - IEFIL)."""

    @callback
    def value_changed(self, packet) -> None:
        """Update remaining filter life when a packet carries IEFIL."""
        if not getattr(packet, "parsed", None) or "IEFIL" not in packet.parsed:
            return
        remaining = filter_remaining_percent(packet.parsed)
        if remaining is None and not is_telemetry_packet(packet.data):
            return
        self._attr_native_value = remaining
        self.schedule_update_ha_state()


class PureventFilterDaysSensor(DynamicEnOceanSensor):
    """Derived sensor exposing estimated filter autonomy in days from NBSDMAINT."""

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        rorg: int,
        rorg_func: int,
        rorg_type: int,
        data_field: str,
        device_class: SensorDeviceClass | str | None = None,
        fields: EEPEntityDef | None = None,
        attr_name: str | None = None,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        """Initialize the estimated filter autonomy sensor."""
        super().__init__(
            dev_id=dev_id,
            dev_name=dev_name,
            rorg=rorg,
            rorg_func=rorg_func,
            rorg_type=rorg_type,
            data_field=data_field,
            device_class=device_class,
            fields=fields,
            attr_name=attr_name,
        )
        self._config_entry = config_entry
        self._last_weeks: int | None = None
        self._attr_extra_state_attributes = {
            "cycle_renouvellement_jours": self._replacement_days(),
        }

    def _replacement_days(self) -> int:
        if self._config_entry is None:
            return DEFAULT_FILTER_REPLACEMENT_DAYS
        raw = self._config_entry.options.get(
            FILTER_REPLACEMENT_DAYS, DEFAULT_FILTER_REPLACEMENT_DAYS
        )
        try:
            days = int(raw)
        except (TypeError, ValueError):
            return DEFAULT_FILTER_REPLACEMENT_DAYS
        return days if days >= 1 else DEFAULT_FILTER_REPLACEMENT_DAYS

    async def async_added_to_hass(self) -> None:
        """Restore state and recalculate immediately when options change."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_OPTIONS_UPDATED, self._options_updated
            )
        )

    @callback
    def _options_updated(self, entry_id: str) -> None:
        if self._config_entry is not None and entry_id != self._config_entry.entry_id:
            return
        replacement_days = self._replacement_days()
        self._attr_extra_state_attributes = {
            "cycle_renouvellement_jours": replacement_days,
        }
        if self._last_weeks is not None:
            self._attr_native_value = max(0, replacement_days - 7 * self._last_weeks - 3)
        self.schedule_update_ha_state()

    @callback
    def value_changed(self, packet) -> None:
        """Update estimated days remaining when a packet carries NBSDMAINT."""
        if not getattr(packet, "parsed", None) or "NBSDMAINT" not in packet.parsed:
            return
        replacement_days = self._replacement_days()
        days = filter_autonomy_days(packet.parsed, replacement_days)
        if days is None:
            return
        weeks_val = raw_field(packet.parsed, "NBSDMAINT")
        if isinstance(weeks_val, (int, float)) and not isinstance(weeks_val, bool):
            self._last_weeks = int(weeks_val)
        self._attr_native_value = days
        self._attr_extra_state_attributes = {
            "cycle_renouvellement_jours": replacement_days,
        }
        self.schedule_update_ha_state()


