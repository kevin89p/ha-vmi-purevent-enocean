"""Constants for the EnOcean integration."""

import logging

from homeassistant.const import Platform

DOMAIN = "enocean"
INTEGRATION_VERSION = "0.3.0"
DATA_ENOCEAN = "enocean"
DATA_PUREVENT_DIAGNOSTICS = "purevent_diagnostics"
ENOCEAN_DONGLE = "dongle"
CONF_DEVICE_PROFILES = "device_profiles"

ERROR_INVALID_DONGLE_PATH = "invalid_dongle_path"

SIGNAL_RECEIVE_MESSAGE = "enocean.receive_message"
SIGNAL_SEND_MESSAGE = "enocean.send_message"
SIGNAL_SENSOR_DETECTED = "enocean.sensor_detected"
SIGNAL_OPTIONS_UPDATED = "enocean.options_updated"

LOGGER = logging.getLogger(__package__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
