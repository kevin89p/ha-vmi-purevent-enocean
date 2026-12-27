"""Purevent field handling without Home Assistant or serial dependencies.

Copyright 2026 Purevent for Home Assistant contributors.
SPDX-License-Identifier: Apache-2.0
"""

import asyncio
from collections.abc import Callable, Mapping
from datetime import datetime
from math import ceil
from time import monotonic

PUREVENT_RORG = 0xD1079
EXPERIMENTAL_COMMANDS = "purevent_experimental_commands"
FILTER_REPLACEMENT_DAYS = "purevent_filter_replacement_days"
DEFAULT_FILTER_REPLACEMENT_DAYS = 365
FILTER_REMAINING_FIELD = "FILTER_REMAINING"
FILTER_AUTONOMY_DAYS_FIELD = "FILTER_AUTONOMY_DAYS"
CAISSON_ERROR_FIELD = "CAISSON_ERROR"
ERROR_CODE_FIELDS = ("CERR1", "CERR2")
ERROR_CODE_NONE = 255
FUNCTION_BITS = {"SURV": 0x02, "DEBF": 0x08, "PLH": 0x10, "BYP": 0x20}
FUNCTION_SWITCHES = frozenset({"SURV", "DEBF"})
PROBE_POSITIONS = {
    f"{field}{slot}": f"POS{slot}"
    for slot in range(5)
    for field in ("TEMP", "HUM")
}
PROBE_FIELDS = frozenset(PROBE_POSITIONS) | frozenset(PROBE_POSITIONS.values())
BYPASS_POSITIONS = frozenset({"POSBY1", "POSBY2", "POSBY3"})
TELEMETRY_FIELDS = frozenset({"TEMPEXT", "CPDIFF", "IEFIL", "RCBEAU", "DFONC"})
BYPASS_HYDROR_FIELDS = frozenset({"OUVHYDR"})
RADIO_DIAGNOSTICS = frozenset({"TYPCAI", "VLOG", "VELEC"})
FUNCTION_STATE_MAX_AGE = 30
FUNCTION_REPLY_TIMEOUT = 5
MODE_REPLY_TIMEOUT = 5
VENTILATION_MODES = ("Standby", "Eco", "Std", "Confort")
BOOST_MINUTES = range(2, 201)
BOOST_REPLY_WINDOW = 5
BOOST_ACTIVE_UNKNOWN = "Actif (temps restant inconnu)"
BOOST_LABELS = {
    0: "Inactif",
    **{minute: f"Durée restantes {minute}min" for minute in BOOST_MINUTES},
}
BOOST_PRESETS = {
    BOOST_LABELS[0]: 0,
    "15 min": 15,
    "30 min": 30,
    "1 heure": 60,
    "2 heures": 120,
    "3 h 20 min": 200,
}
BOOST_COMMANDS = {
    **{label: minutes for minutes, label in BOOST_LABELS.items()},
    **BOOST_PRESETS,
}
VACATION_DAYS = range(2, 201)
VACATION_REPLY_WINDOW = 5
VACATION_ACTIVE_UNKNOWN = "Actif (temps restant inconnu)"
VACATION_LABELS = {
    0: "Inactif",
    **{day: f"Durée restantes {day}j" for day in VACATION_DAYS},
}
VACATION_COMMANDS = {label: days for days, label in VACATION_LABELS.items()}


def raw_field(parsed: Mapping, field: str):
    """Return a raw enum without confusing zero with a missing value."""
    value = parsed.get(field)
    if isinstance(value, Mapping):
        if value.get("out_of_range") or value.get("invalid_enum"):
            return None
        return value.get("raw_value", value.get("value"))
    return value


def season_code(parsed: Mapping) -> int | None:
    """Expose the radio season: 0 summer, 1 winter, 2 intermediate."""
    value = raw_field(parsed, "SAIS")
    return value if type(value) is int and value in (0, 1, 2) else None


def ventilation_mode(parsed: Mapping) -> int | None:
    """Read the reported operating mode, including Standby (zero)."""
    value = raw_field(parsed, "MF")
    return value if type(value) is int and 0 <= value < len(VENTILATION_MODES) else None


def binary_state(parsed: Mapping, field: str) -> bool | None:
    """Read an MSC flag; absent or invalid fields must not overwrite state."""
    value = raw_field(parsed, field)
    if type(value) is int and value in (0, 1):
        return value == 1
    return None


def boost_option(parsed: Mapping) -> str | None:
    """Decode a confirmed Boost state, including both unknown-duration codes."""
    value = raw_field(parsed, "BOOS")
    if type(value) is not int:
        return None
    if value in (1, 255):
        return BOOST_ACTIVE_UNKNOWN
    return BOOST_LABELS.get(value)


def boost_remaining_text(option: str | None, deadline: float | None, now: float) -> str:
    """Format the radio duration, or count down the last request while Boost is active."""
    if option is None:
        return "Inconnu"
    if option == BOOST_ACTIVE_UNKNOWN and deadline is not None:
        minutes = ceil((deadline - now) / 60)
        if minutes <= 0:
            return "Temps restant · 0 h 00 min · caisson encore en Boost"
    else:
        minutes = BOOST_COMMANDS.get(option, 0)
        if not minutes:
            return option
    hours, minutes = divmod(minutes, 60)
    return f"Temps restant · {hours} h {minutes:02d} min"


def vacation_option(parsed: Mapping) -> str | None:
    """Decode a confirmed Vacation state (1-bit active flag or numeric days)."""
    value = raw_field(parsed, "VAC")
    if type(value) is not int:
        return None
    if value in (1, 255):
        return VACATION_ACTIVE_UNKNOWN
    return VACATION_LABELS.get(value)


def vacation_days_remaining(
    option: str | None, end_at: datetime | None, now: datetime
) -> int | None:
    """Return estimated remaining vacation days, or None when inactive/unknown."""
    if option is None or option == VACATION_LABELS[0]:
        return None
    if option == VACATION_ACTIVE_UNKNOWN:
        if end_at is None:
            return None
        delta = (end_at - now).total_seconds()
        return max(0, ceil(delta / 86400))
    days = VACATION_COMMANDS.get(option, 0)
    return days if days > 0 else None


def vacation_remaining_text(
    option: str | None, end_at: datetime | None, now: datetime
) -> str:
    """Format reported vacation days, or count down the last request while active."""
    if option is None:
        return "Inconnu"
    if option == VACATION_ACTIVE_UNKNOWN and end_at is not None:
        days = vacation_days_remaining(option, end_at, now)
        if days == 0:
            return "Temps restant · 0 j · caisson encore en Vacances"
        unit = "jours" if days and days > 1 else "jour"
        return f"Temps restant · {days} {unit}"
    days = VACATION_COMMANDS.get(option, 0)
    if not days:
        return option
    unit = "jours" if days > 1 else "jour"
    return f"Temps restant · {days} {unit}"


def msc_command(data) -> int | None:
    """Return the command nibble for a Ventilairsec radio telegram."""
    if len(data) >= 3 and data[0] == 0xD1 and data[1] == 0x07 and data[2] >> 4 == 9:
        return data[2] & 0x0F
    return None


def is_telemetry_packet(data) -> bool:
    """Recognize a complete Purevent CMD=2 frame, including sender and status."""
    return len(data) >= 15 and msc_command(data) == 2


def is_bypass_hydror_packet(data) -> bool:
    """Recognize a complete Purevent CMD=7 frame, including sender and status."""
    return len(data) >= 15 and msc_command(data) == 7


def probe_measurement(parsed: Mapping, field: str) -> int | float | None:
    """A sample is usable only when its slot reports a known probe position."""
    position = raw_field(parsed, PROBE_POSITIONS[field])
    if type(position) is not int or not 0 <= position <= 4:
        return None
    sample = parsed.get(field)
    if isinstance(sample, Mapping):
        if sample.get("out_of_range") or sample.get("invalid_enum"):
            return None
        sample = sample.get("value", sample.get("raw_value"))
    low, high = (0, 100) if field.startswith("HUM") else (-127, 127)
    if type(sample) in (int, float) and low <= sample <= high:
        return sample
    return None


def radio_diagnostic(parsed: Mapping, field: str) -> tuple[str | None, int | None]:
    """Format the radio identifier without claiming the app's full version."""
    value = raw_field(parsed, field)
    if type(value) is not int or not 0 <= value <= 255:
        return None, None
    if field == "VLOG" and value != 255:
        return f"{value >> 4}.{value & 0x0F}", value
    return f"0x{value:02X}", value


def _numeric_field(parsed: Mapping, field: str) -> int | float | None:
    """Return a validated numeric field value without confusing bools for ints."""
    entry = parsed.get(field)
    if isinstance(entry, Mapping):
        if entry.get("out_of_range") or entry.get("invalid_enum"):
            return None
        value = entry.get("value", entry.get("raw_value"))
    else:
        value = entry
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def filter_remaining_percent(parsed: Mapping) -> int | None:
    """Return remaining filter life in percent from IEFIL (0..100), or None."""
    dirt = _numeric_field(parsed, "IEFIL")
    if dirt is None or not 0 <= dirt <= 100:
        return None
    return 100 - round(dirt)


def filter_autonomy_days(
    parsed: Mapping, replacement_days: int = DEFAULT_FILTER_REPLACEMENT_DAYS
) -> int | None:
    """Return estimated filter autonomy in days from NBSDMAINT (0..255 weeks)."""
    weeks = _numeric_field(parsed, "NBSDMAINT")
    if weeks is None or weeks != int(weeks):
        return None
    weeks_int = int(weeks)
    if not 0 <= weeks_int <= 255 or replacement_days < 1:
        return None
    return max(0, replacement_days - 7 * weeks_int - 3)


def caisson_error_status(parsed: Mapping) -> tuple[bool, list[int]] | None:
    """Return (has_error, active_codes) when CERR1/CERR2 are present in a frame.

    On Ventilairsec Purevent, 255 means no active error. Returns None when the
    telegram does not carry error fields so partial frames preserve state.
    """
    present = [field for field in ERROR_CODE_FIELDS if field in parsed]
    if not present:
        return None
    active_codes: list[int] = []
    valid_seen = False
    for field in present:
        code = _numeric_field(parsed, field)
        if code is None or code != int(code):
            continue
        code_int = int(code)
        if not 0 <= code_int <= 255:
            continue
        valid_seen = True
        if code_int != ERROR_CODE_NONE:
            active_codes.append(code_int)
    if not valid_seen:
        return None
    return bool(active_codes), active_codes


class PureventReadTimeout(ValueError):
    """The caisson did not return fresh state before a switch write."""


class PureventControls:
    """Keep the live radio readback needed for reversible, targeted commands."""

    def __init__(self) -> None:
        self.functions: tuple[int, float] | None = None
        self.pending: tuple[int, float] | None = None
        self.solar: tuple[bool, float] | None = None
        self._reply: tuple[asyncio.Future[None], float, int | None] | None = None
        self._mode_reply: tuple[asyncio.Future[None], float, int] | None = None

    def observe(self, data, parsed: Mapping, now: float) -> None:
        command = msc_command(data)
        if command == 4:
            self.solar = (binary_state(parsed, "SOLARR") is True, now)
        if command != 0:
            return

        if self._mode_reply is not None:
            future, requested_at, expected = self._mode_reply
            if not future.done() and now >= requested_at and ventilation_mode(parsed) == expected:
                future.set_result(None)

        self.functions = None
        if len(data) < 10:
            return
        functions = data[4]
        fields = {**FUNCTION_BITS, "VAC": 0x01}
        if any(binary_state(parsed, name) is not bool(functions & bit)
               for name, bit in fields.items()):
            return
        if self.pending:
            target, deadline = self.pending
            if functions != target and now < deadline:
                return
            self.pending = None
        self.functions = (functions, now)
        if self._reply is not None:
            future, requested_at, expected = self._reply
            if not future.done() and now >= requested_at and expected in (None, functions):
                future.set_result(None)

    def disconnect(self) -> None:
        """Invalidate the last state and end any wait for this caisson."""
        self.functions = None
        for reply in (self._reply, self._mode_reply):
            if reply is None:
                continue
            future, _, _ = reply
            if not future.done():
                future.set_exception(ValueError("Le caisson Purevent n’est plus disponible."))

    async def async_change_mode(self, mode: int, send_request: Callable[..., None]) -> None:
        """Wait for the requested mode in a subsequent caisson report."""
        if type(mode) is not int or not 0 <= mode < len(VENTILATION_MODES):
            raise ValueError("Mode de ventilation Purevent inconnu.")
        if self._mode_reply is not None:
            raise ValueError("En attente de la réponse à la commande de mode précédente.")
        future = asyncio.get_running_loop().create_future()
        self._mode_reply = (future, monotonic(), mode)
        try:
            send_request(MODEFONC=mode)
            async with asyncio.timeout(MODE_REPLY_TIMEOUT):
                await future
        except TimeoutError as err:
            raise ValueError(f"Le caisson n’a pas confirmé le mode {VENTILATION_MODES[mode]} par radio.") from err
        finally:
            self._mode_reply = None

    def _fresh_functions(self, now: float) -> int | None:
        if self.functions is None or now - self.functions[1] > FUNCTION_STATE_MAX_AGE:
            return None
        return self.functions[0]

    async def async_change_function(
        self, field: str, enabled: bool, send_request: Callable[..., None]
    ) -> None:
        """Read if necessary, then wait for the full function byte to be echoed."""
        now = monotonic()
        if self._reply is not None or (self.pending is not None and now < self.pending[1]):
            raise ValueError("En attente de la réponse à la commande précédente.")
        if self._fresh_functions(now) is None:
            try:
                await self._async_request_functions(send_request)
            except TimeoutError as err:
                raise PureventReadTimeout(
                    "Le caisson n’a pas répondu à l’actualisation. Aucune commande de réglage envoyée."
                ) from err
        expected = self.change_function(field, enabled)
        if expected is None:
            return
        try:
            await self._async_request_functions(send_request, expected)
        except TimeoutError as err:
            raise ValueError("Le caisson n’a pas confirmé le réglage par radio.") from err

    async def _async_request_functions(
        self, send_request: Callable[..., None], expected: int | None = None
    ) -> None:
        """Wait for a complete radio report received after sending the request."""
        future = asyncio.get_running_loop().create_future()
        self._reply = (future, monotonic(), expected)
        try:
            if expected is None:
                send_request()
            else:
                send_request(FONC=expected)
            async with asyncio.timeout(FUNCTION_REPLY_TIMEOUT):
                await future
        finally:
            self._reply = None

    def change_function(self, field: str, enabled: bool, now: float | None = None) -> int | None:
        """Change one bit, preserving all other supported bits from a fresh reply."""
        now = monotonic() if now is None else now
        if self.pending and now < self.pending[1]:
            raise ValueError("En attente de la réponse à la commande précédente.")
        functions = self._fresh_functions(now)
        if functions is None:
            raise ValueError("Actualise les données du caisson avant la commande.")
        # A vacation flag or an unassigned bit has no qualified write semantics.
        if functions & 0xC5:
            raise ValueError("Commande bloquée en mode vacances ou avec un bit de fonction inconnu.")
        bit = FUNCTION_BITS[field]
        updated = functions | bit if enabled else functions & ~bit
        if updated == functions:
            return None
        # No optimistic state and no reuse before another reply from this caisson.
        self.pending = (updated, now + FUNCTION_REPLY_TIMEOUT)
        self.functions = None
        return updated

    def require_solar(self, now: float | None = None) -> None:
        """Require a recent configuration telegram reporting a Solar’R module."""
        now = monotonic() if now is None else now
        if self.solar is None or now - self.solar[1] > 90:
            raise ValueError("Actualise les données pour confirmer la présence du module Solar’R.")
        if not self.solar[0]:
            raise ValueError("Le caisson ne signale pas de module Solar’R.")
