"""Transient diagnostic observations with an allowlisted export."""

from dataclasses import dataclass, field

RADIO_SILENCE_SECONDS = 120
SWITCH_NAMES = {"SURV": "surventilation", "DEBF": "fixed_flow"}


def _age(now: float, timestamp: float | None) -> int | None:
    return None if timestamp is None else max(0, int(now - timestamp))


@dataclass(slots=True)
class CommandObservation:
    """Track one switch request independently of concurrent requests."""

    switch: str
    requested_on: bool
    started_at: float
    result: str = "pending"
    write_queued: bool = False

    def as_dict(self, now: float) -> dict:
        return {
            "switch": self.switch,
            "requested_on": self.requested_on,
            "age_seconds": _age(now, self.started_at),
            "result": self.result,
            "write_queued": self.write_queued,
        }


@dataclass(slots=True)
class DiagnosticState:
    """Keep useful observations across reloading a config entry."""

    usb_status: str = "not_started"
    connected_at: float | None = None
    radio_received: dict[str, float] = field(default_factory=dict)
    last_command: CommandObservation | None = None
    last_confirmed_command: CommandObservation | None = None

    def set_usb_status(self, status: str, now: float | None = None) -> None:
        self.usb_status = status
        self.connected_at = now if status == "connected" else None

    def begin_command(self, name: str, enabled: bool, now: float) -> CommandObservation:
        observation = CommandObservation(SWITCH_NAMES[name], enabled, now)
        self.last_command = observation
        return observation

    def as_dict(self, now: float, profile_keys: list[str]) -> dict:
        """Return relative times and anonymous observations only."""
        caissons = []
        for key in profile_keys:
            received_at = self.radio_received.get(key)
            connected_at = self.connected_at
            if connected_at is None:
                status = "adapter_unavailable"
            else:
                received_since_connect = received_at is not None and received_at >= connected_at
                silence_since = connected_at if received_at is None else max(connected_at, received_at)
                if now - silence_since >= RADIO_SILENCE_SECONDS:
                    status = "silent"
                else:
                    status = "receiving" if received_since_connect else "waiting"
            caissons.append({"status": status, "last_reception_age_seconds": _age(now, received_at)})
        # Sort by exported values so the order does not encode radio addresses.
        caissons.sort(key=lambda unit: (
            unit["status"],
            unit["last_reception_age_seconds"] is None,
            unit["last_reception_age_seconds"] or 0,
        ))
        return {
            "usb": {"status": self.usb_status},
            "radio": {"silence_threshold_seconds": RADIO_SILENCE_SECONDS, "caissons": caissons},
            "last_switch_command": None if self.last_command is None else self.last_command.as_dict(now),
            "last_confirmed_switch_command": (
                None if self.last_confirmed_command is None else self.last_confirmed_command.as_dict(now)
            ),
        }
