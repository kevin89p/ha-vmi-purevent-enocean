"""Offline regression tests for the actual Purevent field and entity methods.

HA-independent methods are loaded from their source AST to avoid importing the
entire Home Assistant runtime. These are unit tests, not lifecycle/USB tests.
"""

import ast
import asyncio
from collections.abc import Mapping
from contextlib import suppress
from errno import ENODEV, ENOENT, ENXIO
import importlib.util
import json
import os
from pathlib import Path
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import yaml
from enocean.communicators import SerialCommunicator
from enocean.protocol.constants import PACKET
from enocean.protocol.packet import MSCPacket, RadioPacket
from serial import Serial

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/enocean"


def load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pv = load_file("purevent_fields_under_test", COMPONENT / "purevent.py")
diag = load_file("purevent_diagnostic_state_under_test", COMPONENT / "diagnostic_state.py")
dashboard = load_file("purevent_dashboard_under_test", ROOT / "tools/render_dashboard.py")


def load_function(filename, name, class_name=None, **context):
    tree = ast.parse((COMPONENT / filename).read_text())
    scope = tree.body
    if class_name:
        scope = next(n for n in scope if isinstance(n, ast.ClassDef) and n.name == class_name).body
    function = next(
        n for n in scope
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    function.decorator_list = []
    module = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), function], type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = dict(context)
    exec(compile(module, filename, "exec"), namespace)
    return namespace[name]


def load_handler(filename, name, class_name, **context):
    purevent_globals = {key: value for key, value in vars(pv).items()
                       if not key.startswith("__")}
    return load_function(filename, name, class_name, **(purevent_globals | context))


def parse_msc(payload):
    packet = RadioPacket(
        PACKET.RADIO_ERP1,
        data=list(bytes.fromhex(payload + " AABBCCDD80")),
        optional=[3, 17, 34, 51, 68, 35, 0],
    )
    packet.parse_eep(rorg_func=1, rorg_type=0, command=packet.cmd)
    return packet


class DashboardInstallationTests(unittest.TestCase):
    build = staticmethod(load_function(
        "dashboard.py", "build_dashboard",
        DASHBOARD_TITLE="VMI Purevent", BOOST_PRESETS=pv.BOOST_PRESETS,
        VENTILATION_MODES=pv.VENTILATION_MODES,
    ))

    def test_registered_controls_and_read_only_experimental_states(self):
        caisson = {
            "mf": "select.ventilation_renommee",
            "boos": "select.boost",
            "etats": "sensor.unit_status",
            "surv": "switch.surventilation",
            "debf": "switch.debit_fixe",
            "tempcsolar": "select.consigne_solaire",
            "pos0": "select.position_sonde",
            "pchauff": "sensor.modulation",
            "refresh_data": "button.actualiser",
        }
        for enabled in (False, True):
            with self.subTest(experimental=enabled):
                configuration = self.build(caisson, {}, experimental=enabled, french=True)
                cards = {
                    card["entity"]: card
                    for view in configuration["views"]
                    for section in view["sections"]
                    for card in section["cards"] if card["type"] == "tile"
                }
                mode = cards[caisson["mf"]]["features"][0]
                self.assertEqual(mode["style"], "buttons")
                self.assertEqual(mode["options"], ["Eco", "Std", "Confort"])
                options = cards[caisson["boos"]]["features"][0]["options"]
                self.assertEqual(options, ["Inactif", "15 min", "30 min", "1 heure", "2 heures", "3 h 20 min"])
                self.assertEqual(cards[caisson["boos"]]["state_content"], "boost_remaining")
                notice, = (
                    card for group in configuration["views"][0]["sections"]
                    for card in group["cards"] if card["type"] == "markdown"
                )
                self.assertEqual(notice["visibility"], [
                    {"condition": "state", "entity": caisson["boos"], "state": "Inactif"},
                    {"condition": "state", "entity": caisson["etats"], "state": "Mode Boost"},
                ])
                for field in ("surv", "debf"):
                    self.assertEqual("features" in cards[caisson[field]], enabled)
                    self.assertEqual(cards[caisson[field]]["icon_tap_action"]["action"], "more-info")
                self.assertNotIn(caisson["tempcsolar"], cards)
                self.assertNotIn(caisson["pos0"], cards)
                self.assertEqual(cards[caisson["pchauff"]]["name"], "Modulation")
                self.assertEqual(cards[caisson["refresh_data"]]["tap_action"]["perform_action"], "button.press")
                graph, = [
                    card for group in configuration["views"][0]["sections"]
                    for card in group["cards"] if card["type"] == "history-graph"
                ]
                self.assertEqual(graph["hours_to_show"], 168)
                self.assertEqual(graph["entities"][0]["entity"], caisson["pchauff"])

    def test_optional_assistant_and_missing_measurements(self):
        dashboard_config = self.build(
            {"debas": "sensor.airflow", "tempext": "sensor.outside",
             "temp0": "sensor.probe_zero", "temp1": "sensor.missing_probe"},
            {"temp": "sensor.indoor"},
            experimental=False, french=False, measured_probes=("temp0",),
            estimated_power="sensor.heating_estimate",
        )
        graphs = [
            card for view in dashboard_config["views"]
            for section in view["sections"] for card in section["cards"]
            if card["type"] in {"custom:purevent-history-chart", "history-graph"}
        ]
        self.assertEqual([x["entity"] for x in graphs[0]["entities"]],
                         ["sensor.outside", "sensor.indoor", "sensor.probe_zero", "sensor.airflow"])
        self.assertEqual([graph["hours_to_show"] for graph in graphs], [24, 168])
        self.assertEqual(graphs[0]["type"], "custom:purevent-history-chart")
        self.assertEqual([x["axis"] for x in graphs[0]["entities"]],
                         ["temperature", "temperature", "temperature", "airflow"])
        self.assertEqual([x["entity"] for x in graphs[0]["entities"] if x.get("area")], ["sensor.outside"])
        self.assertEqual(graphs[1]["title"], "Estimated heating power · 7 days")
        self.assertEqual(graphs[1]["entities"][0]["entity"], "sensor.heating_estimate")
        self.assertNotIn("mdi:water-percent", json.dumps(dashboard_config))

    def test_dashboard_uses_reported_probe_positions_and_reuses_outdoor_reading(self):
        caisson = {
            "tempext": "sensor.outside",
            **{f"{kind}{slot}": f"sensor.{kind}_{slot}"
               for slot in range(3) for kind in ("temp", "hum")},
        }
        positions = {
            0: "En sortie de la boucle d'eau",
            1: "Sortie des resistances",
            2: "Au niveau de l'entree d'air",
        }
        for outdoor_measured in (False, True):
            with self.subTest(outdoor_measured=outdoor_measured):
                configuration = self.build(
                    caisson, {"temp": "sensor.indoor"},
                    experimental=False, french=True,
                    measured_probes=("temp0", "temp1", "temp2"),
                    probe_positions=positions, outdoor_measured=outdoor_measured,
                )
                cards = [
                    card for view in configuration["views"]
                    for section in view["sections"] for card in section["cards"]
                ]
                graph, = (c for c in cards if c["type"] == "custom:purevent-history-chart")
                series = {e["entity"]: (e["name"], e["color"]) for e in graph["entities"]}
                self.assertEqual(series["sensor.outside"], ("Extérieur", "#27824a"))
                self.assertEqual(series["sensor.indoor"], ("Intérieur", "#cf701b"))
                self.assertEqual(series["sensor.temp_0"], ("Sortie boucle d'eau", "#2f6de1"))
                self.assertEqual(series["sensor.temp_1"], ("Sortie résistance", "#d43e45"))
                self.assertEqual("sensor.temp_2" in series, not outdoor_measured)
                tiles = {c["entity"]: c["name"] for c in cards if c["type"] == "tile"}
                self.assertEqual(tiles["sensor.hum_0"], "Sortie boucle d'eau")
                self.assertEqual(tiles["sensor.hum_1"], "Sortie résistance")
                self.assertEqual("sensor.hum_2" in tiles, not outdoor_measured)

    def test_filter_autonomy_uses_the_same_telemetry_and_interval_in_both_views(self):
        config = self.build(
            {"iefil": "sensor.filter_index", "nbsdmaint": "sensor.filter_weeks"}, {},
            experimental=False, french=True, filter_replacement_days=180,
        )
        cards = {
            view["path"]: card
            for view in config["views"] for section in view["sections"] for card in section["cards"]
            if card["type"] == "custom:purevent-filter-autonomy"
        }
        self.assertEqual(set(cards), {"pilotage", "entretien"})
        self.assertTrue(cards["pilotage"]["compact"])
        self.assertFalse(cards["entretien"]["compact"])
        for card in cards.values():
            self.assertEqual(card["entity"], "sensor.filter_index")
            self.assertEqual(card["maintenance_weeks"], "sensor.filter_weeks")
            self.assertEqual(card["replacement_days"], 180)

    def test_maintenance_formats_the_registered_operating_days_sensor(self):
        config = self.build({"dfonc": "sensor.operating_days"}, {}, experimental=False, french=True)
        view, = config["views"]
        self.assertEqual(view["path"], "entretien")
        card, = (c for c in view["sections"][0]["cards"] if c["type"] != "heading")
        self.assertEqual(card["type"], "custom:purevent-service-age")
        self.assertEqual(card["entity"], "sensor.operating_days")
        self.assertEqual(card["grid_options"], {"columns": 6, "rows": 1})

    def test_registry_preserves_renamed_ids_and_ignores_disabled_entities(self):
        device = SimpleNamespace(id="unit", identifiers={("enocean", "aa_bb_cc_dd")}, disabled_by=None)
        entities = [
            SimpleNamespace(device_id=device.id, platform="enocean", unique_id=f"aa_bb_cc_dd-{field}",
                            entity_id=entity_id, domain=entity_id.partition(".")[0], disabled_by=disabled_by)
            for field, entity_id, disabled_by in (
                ("mf", "select.mode", "user"),
                ("etats", "sensor.status", None),
                ("surv_channel_30", "switch.changed_name", None),
                ("iefil", "sensor.filter", "user"),
            )
        ]
        resolve = load_function(
            "dashboard_panel.py", "_dashboard_devices", DOMAIN="enocean",
            dr=SimpleNamespace(async_get=Mock(return_value=SimpleNamespace(async_get=Mock(return_value=device)))),
            er=SimpleNamespace(async_get=Mock(), async_entries_for_config_entry=Mock(return_value=entities)),
        )
        caissons, assistants = resolve(object(), "entry")
        self.assertEqual(caissons["unit"][1], {"etats": "sensor.status", "surv": "switch.changed_name"})
        self.assertEqual(assistants, {})


class SeasonTests(unittest.TestCase):
    def test_numeric_codes_independent_of_labels(self):
        for code in (0, 1, 2):
            with self.subTest(code=code):
                self.assertEqual(pv.season_code({"SAIS": {"raw_value": code, "value": "Libellé traduit"}}), code)

    def test_invalid_missing_and_out_of_range(self):
        for value in (None, True, 1.0, "1", -1, 3, 255):
            self.assertIsNone(pv.season_code({"SAIS": {"raw_value": value}}))
        self.assertIsNone(pv.season_code({}))
        self.assertIsNone(pv.season_code({"SAIS": {"raw_value": 1, "out_of_range": True}}))

    def test_actual_sensor_handler_sets_and_clears_code(self):
        update = load_handler("sensor.py", "value_changed", "DynamicEnOceanSensor")
        sensor = SimpleNamespace(_rorg=pv.PUREVENT_RORG, _data_field="SAIS", _fields=None, _value_template=None, schedule_update_ha_state=Mock())
        sensor._get_parsed_value = lambda packet, field: pv.raw_field(packet.parsed, field)
        update(sensor, SimpleNamespace(data=[0xD1, 0x07], parsed={"SAIS": {"raw_value": 1}}))
        self.assertEqual(sensor._attr_extra_state_attributes["code_saison"], 1)
        update(sensor, SimpleNamespace(data=[0xD1, 0x07], parsed={"SAIS": {"raw_value": 255, "out_of_range": True}}))
        self.assertIsNone(sensor._attr_extra_state_attributes["code_saison"])

    def test_packet_without_season_keeps_previous_code(self):
        update = load_handler("sensor.py", "value_changed", "DynamicEnOceanSensor")
        sensor = SimpleNamespace(_rorg=pv.PUREVENT_RORG, _data_field="SAIS", _fields=None, _value_template=None, _attr_extra_state_attributes={"code_saison": 2}, schedule_update_ha_state=Mock())
        sensor._get_parsed_value = lambda packet, field: pv.raw_field(packet.parsed, field)
        update(sensor, SimpleNamespace(data=[0xD1, 0x07], parsed={"TEMP": 20}))
        self.assertEqual(sensor._attr_extra_state_attributes["code_saison"], 2)
        sensor.schedule_update_ha_state.assert_not_called()


class SwitchTests(unittest.TestCase):
    def test_actual_handler_accepts_msc_without_vld_channel(self):
        update = load_handler("switch.py", "value_changed", "DynamicEnOceanSwitch")
        for field in ("SURV", "DEBF"):
            switch = SimpleNamespace(_rorg=pv.PUREVENT_RORG, _data_field=field, schedule_update_ha_state=Mock())
            update(switch, SimpleNamespace(data=[0xD1, 0x07], parsed={field: {"raw_value": 1, "value": "Actif"}}))
            self.assertTrue(switch._attr_is_on)
            update(switch, SimpleNamespace(data=[0xD1, 0x07], parsed={field: {"raw_value": 0, "value": "Inactif"}}))
            self.assertFalse(switch._attr_is_on)
            update(switch, SimpleNamespace(data=[0xD1, 0x07], parsed={field: {"raw_value": 255}}))
            self.assertFalse(switch._attr_is_on)

    def test_synchronous_commands_never_emit_vld_for_msc(self):
        for method in ("turn_on", "turn_off"):
            command = load_handler(
                "switch.py", method, "DynamicEnOceanSwitch", HomeAssistantError=RuntimeError
            )
            switch = SimpleNamespace(_rorg=pv.PUREVENT_RORG, _command_template=None)
            with self.assertRaises(RuntimeError):
                command(switch)

    def test_msc_lookup_keeps_the_historical_unique_id(self):
        def init_switch(entity, device_id, data_field, channel, **kwargs):
            entity._data_field = entity._attr_unique_id = f"{data_field}_channel_{channel}"

        init = load_handler(
            "switch.py", "__init__", "DynamicEnOceanSwitch",
            DynamicEnoceanEntity=SimpleNamespace(__init__=Mock()),
            EnOceanSwitch=SimpleNamespace(__init__=init_switch),
        )
        switch = SimpleNamespace()
        init(switch, [1, 2, 3, 4], pv.PUREVENT_RORG, 1, 0, "SURV", channel=30)
        self.assertEqual(switch._attr_unique_id, "SURV_channel_30")
        self.assertEqual(switch._data_field, "SURV")
        self.assertIsNone(switch._attr_is_on)

    def test_async_service_uses_the_dongle_without_updating_state_optimistically(self):
        switch = SimpleNamespace(
            _rorg=pv.PUREVENT_RORG, _data_field="SURV", _attr_is_on=None,
            dev_id=[0xAA, 0xBB, 0xCC, 0xDD],
        )
        handler = load_handler(
            "switch.py", "_async_set_purevent_switch", "DynamicEnOceanSwitch",
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle", HomeAssistantError=RuntimeError,
        )
        switch._async_set_purevent_switch = MethodType(handler, switch)
        dongle = SimpleNamespace(async_set_purevent_switch=AsyncMock())
        switch.hass = SimpleNamespace(data={"enocean": {"dongle": dongle}})
        for action, enabled in (("async_turn_on", True), ("async_turn_off", False)):
            with self.subTest(action=action):
                turn = load_handler("switch.py", action, "DynamicEnOceanSwitch")
                asyncio.run(turn(switch))
                dongle.async_set_purevent_switch.assert_awaited_with(switch.dev_id, "SURV", enabled)
                self.assertIsNone(switch._attr_is_on)


def observe_functions(control, flags, now):
    data = bytes([0xD1, 0x07, 0x90, 0x01, flags, *([0] * 13)])
    parsed = {
        field: {"raw_value": int(bool(flags & bit))}
        for field, bit in (pv.FUNCTION_BITS | {"VAC": 0x01}).items()
    }
    control.observe(data, parsed, now)


def create_dongle(state, *, enabled=True):
    device = (0xAA, 0xBB, 0xCC, 0xDD)
    dongle = SimpleNamespace(
        config_entry=SimpleNamespace(options={pv.EXPERIMENTAL_COMMANDS: enabled}),
        base_id=bytes([0x11, 0x22, 0x33, 0x44]),
        _is_purevent_unit=Mock(return_value=True),
        _purevent_controls={device: state},
        diagnostics=diag.DiagnosticState(),
        _send_message_callback=Mock(return_value=True),
    )
    for name in (
        "_require_purevent_controls", "_send_purevent_request",
        "async_set_purevent_switch", "send_purevent_command", "send_purevent_boost",
        "async_set_purevent_mode",
    ):
        handler = load_handler(
            "dongle.py", name, "EnOceanDongle",
            HomeAssistantError=RuntimeError, MSCPacket=MSCPacket, asyncio=asyncio,
        )
        setattr(dongle, name, MethodType(handler, dongle))
    return dongle, list(device)


class ControlTests(unittest.TestCase):
    def test_purevent_mode_reads_standby_zero_and_keeps_confirmed_state(self):
        receive = load_handler(
            "select.py", "value_changed", "DynamicEnOceanSelect",
            PUREVENT_RORG=pv.PUREVENT_RORG, VENTILATION_MODES=pv.VENTILATION_MODES,
            ventilation_mode=pv.ventilation_mode,
        )
        entity = SimpleNamespace(
            _is_purevent_boost=False, _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
            _data_field="MF", _current_option="Eco", schedule_update_ha_state=Mock(),
        )
        receive(entity, parse_msc("D1 07 90 00 22 00 0D 1E 1A 00 00 01 00"))
        self.assertEqual(entity._current_option, "Standby")
        receive(entity, parse_msc("D1 07 90 FF 22 00 0D 1E 1A 00 00 01 00"))
        self.assertEqual(entity._current_option, "Standby")
        entity.schedule_update_ha_state.assert_called_once()

    def test_purevent_mode_select_calls_the_confirmed_command_without_setting_optimistic_state(self):
        select = load_handler(
            "select.py", "async_select_option", "DynamicEnOceanSelect",
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle", PUREVENT_RORG=pv.PUREVENT_RORG,
            VENTILATION_MODES=pv.VENTILATION_MODES, HomeAssistantError=RuntimeError,
        )
        dongle = SimpleNamespace(async_set_purevent_mode=AsyncMock())
        entity = SimpleNamespace(
            _is_purevent_boost=False, _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
            _data_field="MF", _current_option="Eco", _attr_options=list(pv.VENTILATION_MODES),
            dev_id=[0xAA, 0xBB, 0xCC, 0xDD], hass=SimpleNamespace(data={"enocean": {"dongle": dongle}}),
            async_write_ha_state=Mock(),
        )
        asyncio.run(select(entity, "Standby"))
        dongle.async_set_purevent_mode.assert_awaited_once_with(entity.dev_id, 0)
        self.assertEqual(entity._current_option, "Eco")
        entity.async_write_ha_state.assert_not_called()

    def test_standby_waits_for_matching_reply_and_leaves_other_settings_untouched(self):
        state = pv.PureventControls()
        dongle, device = create_dongle(state, enabled=False)
        standby = parse_msc("D1 07 90 00 22 00 0D 1E 1A 00 00 01 00")
        eco = parse_msc("D1 07 90 01 22 00 0D 1E 1A 00 00 01 00")
        dongle._send_message_callback.side_effect = lambda _: state.observe(eco.data, eco.parsed, pv.monotonic()) or True
        with patch.object(pv, "MODE_REPLY_TIMEOUT", 0), self.assertRaisesRegex(RuntimeError, "pas confirmé.*Standby"):
            asyncio.run(dongle.async_set_purevent_mode(device, 0))
        packet = dongle._send_message_callback.call_args.args[0]
        self.assertEqual(bytes(packet.data[:12]), bytes.fromhex("D1 07 90 00 FF FF FF FF FF FF FF 01"))
        dongle._send_message_callback.side_effect = lambda _: state.observe(standby.data, standby.parsed, pv.monotonic()) or True
        asyncio.run(dongle.async_set_purevent_mode(device, 0))

    def test_only_requested_bit_changes_then_waits_for_readback(self):
        state = pv.PureventControls()
        observe_functions(state, 0x32, 0)
        self.assertEqual(state.change_function("DEBF", True, now=1), 0x3A)
        observe_functions(state, 0x32, 2)
        with self.assertRaisesRegex(ValueError, "précédente"):
            state.change_function("SURV", False, now=3)
        with self.assertRaisesRegex(ValueError, "Actualise"):
            state.change_function("SURV", False, now=7)
        observe_functions(state, 0x3A, 8)
        self.assertEqual(state.change_function("SURV", False, now=9), 0x38)

    def test_stale_vacation_and_unknown_bits_prevent_writes(self):
        state = pv.PureventControls()
        observe_functions(state, 0x30, 0)
        with self.assertRaisesRegex(ValueError, "Actualise"):
            state.change_function("DEBF", True, now=31)
        for functions in (0x01, 0x04, 0x40, 0x80):
            observe_functions(state, functions, 32)
            with self.assertRaisesRegex(ValueError, "Commande bloquée"):
                state.change_function("SURV", True, now=33)

    def test_solar_write_needs_reported_module_and_does_not_change_other_fields(self):
        state = pv.PureventControls()
        dongle, device = create_dongle(state)
        state.observe([0xD1, 0x07, 0x94], {"SOLARR": {"raw_value": 0}}, pv.monotonic())
        with self.assertRaisesRegex(RuntimeError, "ne signale pas"):
            dongle.send_purevent_command(device, "TEMPSOL", 22)
        dongle._send_message_callback.assert_not_called()
        state.observe([0xD1, 0x07, 0x94], {"SOLARR": {"raw_value": 1}}, pv.monotonic())
        with self.assertRaisesRegex(RuntimeError, "invalide"):
            dongle.send_purevent_command(device, "TEMPSOL", 17)
        dongle.send_purevent_command(device, "TEMPSOL", 22)
        packet = dongle._send_message_callback.call_args.args[0]
        self.assertEqual(bytes(packet.data[:12]), bytes.fromhex("D1 07 90 FF FF FF FF FF FF FF 16 01"))

    def test_solar_select_uses_raw_enum_value_without_optimistic_state(self):
        select = load_handler(
            "select.py", "async_select_option", "DynamicEnOceanSelect",
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
            HomeAssistantError=RuntimeError,
        )
        dongle = SimpleNamespace(send_purevent_command=Mock())
        entity = SimpleNamespace(
            _is_purevent_boost=False,
            _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
            _data_field="TEMPCSOLAR", _attr_options=["Désactivé", "22°C"],
            _enum_items=[{"description": "Désactivé", "value": 0},
                         {"description": "22°C", "value": 22}],
            _current_option="22°C", dev_id=[0xAA, 0xBB, 0xCC, 0xDD],
            hass=SimpleNamespace(data={"enocean": {"dongle": dongle}}),
        )
        asyncio.run(select(entity, "Désactivé"))
        dongle.send_purevent_command.assert_called_once_with(entity.dev_id, "TEMPSOL", 0)
        self.assertEqual(entity._current_option, "22°C")


class BoostTests(unittest.TestCase):
    def fake_boost(self, state=None):
        entity = SimpleNamespace(
            _is_purevent_boost=True, _data_field="BOOS", _current_option=state,
            _boost_deadline=None, _boost_pending_until=0,
            _attr_extra_state_attributes={"boost_remaining": pv.boost_remaining_text(state, None, 100)},
            schedule_update_ha_state=Mock(), async_write_ha_state=Mock(),
        )
        entity._set_boost_remaining = MethodType(
            load_handler("select.py", "_set_boost_remaining", "DynamicEnOceanSelect"), entity,
        )
        return entity

    def test_receive_options_are_unique_and_unknown_duration_is_shown_only_when_active(self):
        receive = load_handler("select.py", "value_changed", "DynamicEnOceanSelect")
        entity = self.fake_boost()
        for raw, expected in (
            (0, "Inactif"),
            (1, pv.BOOST_ACTIVE_UNKNOWN),
            (255, pv.BOOST_ACTIVE_UNKNOWN),
            (30, "Durée restantes 30min"),
            (200, "Durée restantes 200min"),
            (201, None),
            (0, "Inactif"),
        ):
            with self.subTest(raw=raw):
                reply = parse_msc(f"D1 07 90 01 22 {raw:02X} 0D 1E 1A 00 00 01 00")
                receive(entity, reply)
                self.assertEqual(entity._current_option, expected)
                self.assertEqual(entity._attr_options.count(pv.BOOST_ACTIVE_UNKNOWN), int(raw in (1, 255)))
                self.assertEqual(len(entity._attr_options), len(set(entity._attr_options)))
                self.assertIn("Durée restantes 30min", entity._attr_options)
        receive(entity, SimpleNamespace(parsed={"ETATS": "Mode Normal"}))
        self.assertEqual(entity._current_option, "Inactif")

    def test_select_sends_duration_or_stop_without_optimistic_state(self):
        select = load_handler(
            "select.py", "async_select_option", "DynamicEnOceanSelect",
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
            HomeAssistantError=RuntimeError, ServiceValidationError=ValueError,
        )
        dongle = SimpleNamespace(send_purevent_boost=Mock())
        entity = self.fake_boost("Inactif")
        entity.dev_id = [0xAA, 0xBB, 0xCC, 0xDD]
        entity.hass = SimpleNamespace(data={"enocean": {"dongle": dongle}})
        with self.assertRaisesRegex(ValueError, "état reçu"):
            asyncio.run(select(entity, pv.BOOST_ACTIVE_UNKNOWN))
        dongle.send_purevent_boost.assert_not_called()
        for option, minutes in (
            ("Durée restantes 30min", 30), ("Inactif", 0), ("15 min", 15),
            ("30 min", 30), ("1 heure", 60), ("2 heures", 120), ("3 h 20 min", 200),
        ):
            asyncio.run(select(entity, option))
            dongle.send_purevent_boost.assert_called_with(entity.dev_id, minutes)
            self.assertEqual(entity._current_option, "Inactif")
        entity.async_write_ha_state.assert_not_called()

    def test_confirmed_boost_counts_down_the_requested_duration_and_resets_after_stop(self):
        now = Mock(return_value=100)
        entity = self.fake_boost("Inactif")
        entity.dev_id = [0xAA, 0xBB, 0xCC, 0xDD]
        dongle = SimpleNamespace(send_purevent_boost=Mock())
        entity.hass = SimpleNamespace(data={"enocean": {"dongle": dongle}})
        select = load_handler(
            "select.py", "async_select_option", "DynamicEnOceanSelect",
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle", monotonic=now,
        )
        receive = load_handler("select.py", "value_changed", "DynamicEnOceanSelect", monotonic=now)
        tick = load_handler("select.py", "_async_tick_boost", "DynamicEnOceanSelect", monotonic=now)
        inactive = parse_msc("D1 07 90 01 22 00 0D 1E 1A 00 00 01 00")
        active = parse_msc("D1 07 90 01 22 01 0D 1E 1A 00 00 01 00")
        asyncio.run(select(entity, "2 heures"))
        receive(entity, inactive)
        self.assertEqual(entity._attr_extra_state_attributes["boost_remaining"], "Inactif")
        receive(entity, active)
        self.assertEqual(entity._current_option, pv.BOOST_ACTIVE_UNKNOWN)
        self.assertEqual(entity._attr_extra_state_attributes["boost_remaining"], "Temps restant · 2 h 00 min")
        now.return_value += 95 * 60
        tick(entity, None)
        tick(entity, None)
        self.assertEqual(entity._attr_extra_state_attributes["boost_remaining"], "Temps restant · 0 h 25 min")
        entity.async_write_ha_state.assert_called_once()
        now.return_value += 26 * 60
        tick(entity, None)
        self.assertEqual(entity._attr_extra_state_attributes["boost_remaining"],
                         "Temps restant · 0 h 00 min · caisson encore en Boost")
        receive(entity, inactive)
        receive(entity, active)
        self.assertEqual(entity._attr_extra_state_attributes["boost_remaining"], pv.BOOST_ACTIVE_UNKNOWN)

    def test_numeric_radio_duration_is_preferred_over_the_local_countdown(self):
        self.assertEqual(pv.boost_remaining_text("Durée restantes 65min", 7300, 100), "Temps restant · 1 h 05 min")

    def test_only_qualified_boost_bytes_are_sent_without_experimental_opt_in(self):
        dongle, device = create_dongle(pv.PureventControls(), enabled=False)
        for value in (1, 255, 201, True, -2):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "entre 2 et 200"):
                dongle.send_purevent_boost(device, value)
        dongle._send_message_callback.assert_not_called()
        for minutes in (0, 2, 15, 30, 60, 120, 200):
            with self.subTest(minutes=minutes):
                dongle.send_purevent_boost(device, minutes)
                packet = dongle._send_message_callback.call_args.args[0]
                self.assertEqual(
                    bytes(packet.data[:12]),
                    bytes.fromhex(f"D1 07 90 FF FF FF {minutes:02X} FF FF FF FF 01"),
                )


class RadioCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_state_requests_read_and_waits_for_matching_full_write_reply(self):
        state = pv.PureventControls()
        observe_functions(state, 0x30, pv.monotonic() - 31)
        dongle, device = create_dongle(state)
        task = asyncio.create_task(dongle.async_set_purevent_switch(device, "SURV", True))
        try:
            await asyncio.sleep(0)
            [read] = [call.args[0] for call in dongle._send_message_callback.call_args_list]
            self.assertEqual(bytes(read.data[:12]), bytes.fromhex("D1 07 90 FF FF FF FF FF FF FF FF 01"))
            self.assertEqual(list(read.sender), list(dongle.base_id))
            observe_functions(state, 0x30, pv.monotonic() - 1)
            incomplete = parse_msc("D1 07 90 01 38 00 0D 1E 1A 00 00 01 00")
            incomplete.parsed.pop("BYP")
            state.observe(incomplete.data, incomplete.parsed, pv.monotonic())
            await asyncio.sleep(0)
            self.assertEqual(dongle._send_message_callback.call_count, 1)

            reply = parse_msc("D1 07 90 01 38 00 0D 1E 1A 00 00 01 00")
            state.observe(reply.data, reply.parsed, pv.monotonic())
            await asyncio.sleep(0)
            self.assertEqual(dongle._send_message_callback.call_count, 2)
            write = dongle._send_message_callback.call_args.args[0]
            self.assertEqual(bytes(write.data[:12]), bytes.fromhex("D1 07 90 FF 3A FF FF FF FF FF FF 01"))
            self.assertEqual(write.optional, read.optional)

            observe_functions(state, 0x32, pv.monotonic())
            await asyncio.sleep(0)
            self.assertFalse(task.done(), "The other function bits differed")
            observe_functions(state, 0x3A, pv.monotonic())
            await task
            self.assertEqual(dongle.diagnostics.last_command.result, "confirmed")
            self.assertIs(
                dongle.diagnostics.last_confirmed_command, dongle.diagnostics.last_command
            )
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_fresh_state_skips_read_and_same_value_skips_write(self):
        state = pv.PureventControls()
        observe_functions(state, 0x30, pv.monotonic())
        dongle, device = create_dongle(state)
        await dongle.async_set_purevent_switch(device, "DEBF", False)
        dongle._send_message_callback.assert_not_called()
        self.assertEqual(dongle.diagnostics.last_command.result, "already_set")

        def send_and_reply(_packet):
            observe_functions(state, 0x38, pv.monotonic())
            return True

        dongle._send_message_callback.side_effect = send_and_reply
        await dongle.async_set_purevent_switch(device, "DEBF", True)
        dongle._send_message_callback.assert_called_once()
        self.assertEqual(dongle._send_message_callback.call_args.args[0].data[4], 0x38)

    async def test_no_read_response_never_sends_a_write(self):
        dongle, device = create_dongle(pv.PureventControls())
        with patch.object(pv, "FUNCTION_REPLY_TIMEOUT", 0):
            with self.assertRaisesRegex(RuntimeError, "Aucune commande de réglage envoyée"):
                await dongle.async_set_purevent_switch(device, "SURV", True)
        dongle._send_message_callback.assert_called_once()
        self.assertEqual(dongle._send_message_callback.call_args.args[0].data[4], 0xFF)
        observation = dongle.diagnostics.last_command
        self.assertEqual(observation.result, "no_read_response")
        self.assertFalse(observation.write_queued)

    async def test_no_write_confirmation_reports_error_and_clears_the_old_state(self):
        state = pv.PureventControls()
        observe_functions(state, 0x30, pv.monotonic())
        dongle, device = create_dongle(state)
        with patch.object(pv, "FUNCTION_REPLY_TIMEOUT", 0):
            with self.assertRaisesRegex(RuntimeError, "n’a pas confirmé le réglage"):
                await dongle.async_set_purevent_switch(device, "SURV", True)
        self.assertIsNone(state.functions)
        dongle._send_message_callback.assert_called_once()
        observation = dongle.diagnostics.last_command
        self.assertEqual(observation.result, "write_unconfirmed")
        self.assertTrue(observation.write_queued)
        self.assertIsNone(dongle.diagnostics.last_confirmed_command)

    async def test_stopped_serial_reader_does_not_count_as_a_queued_write(self):
        state = pv.PureventControls()
        observe_functions(state, 0x30, pv.monotonic())
        dongle, device = create_dongle(state)
        dongle._send_message_callback.return_value = False
        with self.assertRaisesRegex(RuntimeError, "clé EnOcean est indisponible"):
            await dongle.async_set_purevent_switch(device, "SURV", True)
        observation = dongle.diagnostics.last_command
        self.assertEqual(observation.result, "not_sent")
        self.assertFalse(observation.write_queued)

    async def test_vacation_and_opt_in_guards_apply_to_requests(self):
        state = pv.PureventControls()
        dongle, device = create_dongle(state, enabled=False)
        with self.assertRaisesRegex(RuntimeError, "expérimentales"):
            await dongle.async_set_purevent_switch(device, "SURV", True)
        dongle._send_message_callback.assert_not_called()
        dongle.config_entry.options[pv.EXPERIMENTAL_COMMANDS] = True
        def send_and_reply(_packet):
            observe_functions(state, 0x31, pv.monotonic())
            return True

        dongle._send_message_callback.side_effect = send_and_reply
        with self.assertRaisesRegex(RuntimeError, "vacances"):
            await dongle.async_set_purevent_switch(device, "SURV", True)
        dongle._send_message_callback.assert_called_once()

    async def test_overlapping_command_is_rejected_and_disconnect_aborts_wait(self):
        state = pv.PureventControls()
        dongle, device = create_dongle(state)
        task = asyncio.create_task(dongle.async_set_purevent_switch(device, "SURV", True))
        try:
            await asyncio.sleep(0)
            with self.assertRaisesRegex(RuntimeError, "précédente"):
                await dongle.async_set_purevent_switch(device, "DEBF", True)
            state.disconnect()
            with self.assertRaisesRegex(RuntimeError, "plus disponible"):
                await task
            dongle._send_message_callback.assert_called_once()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class ProbeTests(unittest.TestCase):
    def test_real_parser_distinguishes_invalid_absent_slot_from_zero_degrees(self):
        packet = parse_msc("D1 07 96 03 00 2D FF 00 FF 00")
        update = load_handler("sensor.py", "value_changed", "DynamicEnOceanSensor")
        for field, expected in (("TEMP3", 0), ("HUM3", 45), ("TEMP4", None), ("HUM4", None)):
            with self.subTest(field=field):
                sensor = SimpleNamespace(
                    _rorg=pv.PUREVENT_RORG, _data_field=field,
                    schedule_update_ha_state=Mock(), _attr_native_value=10,
                )
                update(sensor, packet)
                self.assertEqual(sensor._attr_native_value, expected)

    def test_absence_clears_state_but_zero_is_a_valid_present_reading(self):
        update = load_handler("sensor.py", "value_changed", "DynamicEnOceanSensor")
        sensor = SimpleNamespace(
            _rorg=pv.PUREVENT_RORG, _data_field="TEMP3",
            schedule_update_ha_state=Mock(), _attr_native_value=18,
        )
        data = bytes.fromhex("D1 07 96")
        update(sensor, SimpleNamespace(
            data=data, parsed={"POS3": {"raw_value": 255}, "TEMP3": {"value": 0}},
        ))
        self.assertIsNone(sensor._attr_native_value)
        update(sensor, SimpleNamespace(
            data=data, parsed={"POS3": {"raw_value": 3}, "TEMP3": {"value": 0}},
        ))
        self.assertEqual(sensor._attr_native_value, 0)
        update(sensor, SimpleNamespace(
            data=data, parsed={"POS3": {"raw_value": 3},
                               "TEMP3": {"value": 255, "out_of_range": True}},
        ))
        self.assertIsNone(sensor._attr_native_value)
        self.assertEqual(sensor.schedule_update_ha_state.call_count, 3)

    def test_invalid_probe_subfield_does_not_drop_whole_telegram(self):
        handler = load_handler("dongle.py", "_has_out_of_range_fields", "EnOceanDongle")
        dongle = SimpleNamespace(_is_purevent_probe_packet=lambda packet: True)
        parsed = {"HUM3": {"raw_value": 255, "out_of_range": True}}
        self.assertFalse(handler(dongle, SimpleNamespace(parsed=parsed)))
        parsed["OTHER"] = {"out_of_range": True}
        self.assertTrue(handler(dongle, SimpleNamespace(parsed=parsed)))

    def test_observed_firmware_code_and_uncertain_hardware_codes(self):
        self.assertEqual(pv.radio_diagnostic({"VLOG": 100}, "VLOG"), ("6.4", 100))
        self.assertEqual(pv.radio_diagnostic({"VELEC": 48}, "VELEC"), ("0x30", 48))
        self.assertEqual(pv.radio_diagnostic({"TYPCAI": 2}, "TYPCAI"), ("0x02", 2))


def create_packet_validator():
    format_id = load_function("entity.py", "format_device_id_hex")
    dongle = SimpleNamespace(
        _is_purevent_unit=Mock(return_value=False),
        _log_invalid_packet_warning=Mock(),
        _log_invalid_enum_warning=Mock(),
        _trigger_dongle_reset=Mock(),
        _device_warnings={},
        _device_invalid_packet_count={},
        _dongle_reset_threshold=5,
    )
    for name in (
        "_get_device_warnings", "_has_out_of_range_fields", "_has_invalid_enum_fields",
        "_validate_and_track_packet", "reset_invalid_packet_count",
    ):
        handler = load_handler(
            "dongle.py", name, "EnOceanDongle", format_device_id_hex=format_id,
        )
        setattr(dongle, name, MethodType(handler, dongle))
    return dongle


class PacketResetTests(unittest.TestCase):
    def test_interleaved_valid_packets_break_the_invalid_streak(self):
        dongle = create_packet_validator()
        sender = [1, 2, 3, 4]
        invalid = SimpleNamespace(sender=sender, parsed={"VALUE": {"out_of_range": True}})
        valid = SimpleNamespace(sender=sender, parsed={"VALUE": {"value": 10}})
        for _ in range(6):
            self.assertFalse(dongle._validate_and_track_packet(invalid))
            self.assertTrue(dongle._validate_and_track_packet(valid))
        self.assertEqual(dongle._device_invalid_packet_count, {})
        dongle._trigger_dongle_reset.assert_not_called()
        dongle._log_invalid_packet_warning.assert_called_once()

    def test_valid_packet_from_other_sender_leaves_five_packet_threshold_intact(self):
        dongle = create_packet_validator()
        sender = [1, 2, 3, 4]
        invalid_range = SimpleNamespace(sender=sender, parsed={"VALUE": {"out_of_range": True}})
        invalid_enum = SimpleNamespace(sender=sender, parsed={"ENUM": {"invalid_enum": True}})
        other = SimpleNamespace(sender=[5, 6, 7, 8], parsed={"VALUE": {"value": 10}})
        for invalid in (invalid_range, invalid_enum, invalid_range, invalid_enum):
            self.assertFalse(dongle._validate_and_track_packet(invalid))
            self.assertTrue(dongle._validate_and_track_packet(other))
        self.assertEqual(dongle._device_invalid_packet_count, {"01:02:03:04": 4})
        dongle._trigger_dongle_reset.assert_not_called()
        self.assertFalse(dongle._validate_and_track_packet(invalid_range))
        dongle._trigger_dongle_reset.assert_called_once_with("01:02:03:04")


class TelemetryTests(unittest.TestCase):
    def test_out_of_range_pressure_preserves_other_measurements(self):
        packet = parse_msc("D1 07 92 08 03 06 4B 22 02 03")
        self.assertTrue(packet.parsed["CPDIFF"]["out_of_range"])
        self.assertEqual(packet.parsed["CPDIFF"]["raw_value"], 774)
        dongle = create_packet_validator()
        dongle._is_purevent_unit.return_value = True
        dongle._device_invalid_packet_count["aa:bb:cc:dd"] = 4
        self.assertTrue(dongle._validate_and_track_packet(packet))
        self.assertEqual(dongle._device_invalid_packet_count, {})
        dongle._log_invalid_packet_warning.assert_not_called()
        dongle._trigger_dongle_reset.assert_not_called()

        update = load_handler("sensor.py", "value_changed", "DynamicEnOceanSensor")
        extract = load_handler("entity.py", "_get_parsed_value", "DynamicEnoceanEntity")
        for field, expected in (
            ("CPDIFF", None), ("TEMPEXT", 8.0), ("IEFIL", 75.0),
            ("RCBEAU", 34.0), ("DFONC", 515.0),
        ):
            with self.subTest(field=field):
                sensor = SimpleNamespace(
                    _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
                    _data_field=field, _fields=None, _value_template=None,
                    _attr_native_value=10, schedule_update_ha_state=Mock(),
                )
                sensor._get_parsed_value = MethodType(extract, sensor)
                update(sensor, packet)
                self.assertEqual(sensor._attr_native_value, expected)
                sensor.schedule_update_ha_state.assert_called_once()
                if field == "CPDIFF":
                    update(sensor, parse_msc("D1 07 92 08 00 00 4B 22 02 03"))
                    self.assertEqual(sensor._attr_native_value, 0)

    def test_range_exception_is_limited_to_complete_purevent_telemetry(self):
        out_of_range = load_handler("dongle.py", "_has_out_of_range_fields", "EnOceanDongle")
        good = parse_msc("D1 07 92 08 03 06 4B 22 02 03")
        dongle = SimpleNamespace(_is_purevent_unit=Mock(return_value=False))
        self.assertTrue(out_of_range(dongle, good))
        dongle._is_purevent_unit.return_value = True
        for data in (good.data[:-1], [*good.data[:2], 0x90, *good.data[3:]]):
            with self.subTest(data=data):
                invalid = SimpleNamespace(data=data, parsed=good.parsed, sender=good.sender)
                self.assertTrue(out_of_range(dongle, invalid))
        good.parsed["UNQUALIFIED"] = {"out_of_range": True}
        self.assertTrue(out_of_range(dongle, good))


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_unload_releases_a_real_serial_port_for_the_next_reader(self):
        if os.name != "posix":
            self.skipTest("A POSIX pseudo-terminal is required")
        import pty

        unload = load_handler(
            "dongle.py", "async_unload", "EnOceanDongle",
            SERIAL_STOP_TIMEOUT=5, HomeAssistantError=RuntimeError,
        )
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        path = os.ttyname(slave)
        ports = []

        def open_serial(*args, **kwargs):
            port = Serial(*args, **kwargs)
            ports.append(port)
            return port

        with patch("enocean.communicators.serialcommunicator.serial.Serial", side_effect=open_serial):
            for _ in range(2):
                reader = SerialCommunicator(port=path)
                reader.start()
                try:
                    disconnect_listener = Mock()
                    cancel_check = Mock()
                    pending_state = Mock()
                    dongle = SimpleNamespace(
                        _communicator=reader, _unload_lock=asyncio.Lock(),
                        base_id=[0x11, 0x22, 0x33, 0x44],
                        _purevent_controls={"device": pending_state},
                        dispatcher_disconnect_handle=disconnect_listener,
                        _cancel_connection_check=cancel_check,
                        _learning_task=None,
                        diagnostics=diag.DiagnosticState(usb_status="connected"),
                        hass=SimpleNamespace(async_add_executor_job=asyncio.to_thread),
                    )
                    self.assertTrue(ports[-1].is_open)
                    await unload(dongle)
                    await unload(dongle)
                    self.assertFalse(ports[-1].is_open)
                    self.assertFalse(reader.is_alive())
                    self.assertIsNone(dongle.base_id)
                    self.assertEqual(dongle.diagnostics.usb_status, "stopped")
                    pending_state.disconnect.assert_called_once()
                    disconnect_listener.assert_called_once()
                    cancel_check.assert_called_once()
                finally:
                    reader.stop()
                    await asyncio.to_thread(reader.join, 5)

    def test_dead_reader_schedules_one_home_assistant_reload(self):
        check = load_handler(
            "dongle.py", "_check_connection", "EnOceanDongle",
            ConfigEntryState=SimpleNamespace(LOADED="loaded"), _LOGGER=Mock(),
        )
        cancel_check = Mock()
        schedule_reload = Mock()
        dongle = SimpleNamespace(
            config_entry=SimpleNamespace(state="loaded", entry_id="test-entry"),
            _closing=False, _cancel_connection_check=cancel_check,
            _communicator=SimpleNamespace(is_alive=Mock(return_value=True)),
            base_id=[0x11, 0x22, 0x33, 0x44],
            diagnostics=diag.DiagnosticState(usb_status="connected"),
            hass=SimpleNamespace(config_entries=SimpleNamespace(async_schedule_reload=schedule_reload)),
        )
        check(dongle, None)
        schedule_reload.assert_not_called()
        dongle._communicator.is_alive.return_value = False
        check(dongle, None)
        check(dongle, None)
        self.assertIsNone(dongle.base_id)
        self.assertEqual(dongle.diagnostics.usb_status, "disconnected")
        schedule_reload.assert_called_once_with("test-entry")
        cancel_check.assert_called_once()

    async def test_unload_keeps_adapter_until_home_assistant_unloads_platforms(self):
        platforms = ["sensor", "switch"]
        unload = load_handler(
            "__init__.py", "async_unload_entry", None,
            PLATFORMS=platforms, DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
        )
        adapter = SimpleNamespace(async_unload=AsyncMock())
        entry = object()
        platform_unload = AsyncMock(return_value=False)
        hass = SimpleNamespace(
            data={"enocean": {"dongle": adapter}},
            config_entries=SimpleNamespace(async_unload_platforms=platform_unload),
        )
        self.assertFalse(await unload(hass, entry))
        adapter.async_unload.assert_not_awaited()
        self.assertEqual(hass.data["enocean"]["dongle"], adapter)

        platform_unload.return_value = True
        self.assertTrue(await unload(hass, entry))
        platform_unload.assert_awaited_with(entry, platforms)
        adapter.async_unload.assert_awaited_once()
        self.assertNotIn("enocean", hass.data)

    async def test_missing_serial_port_requests_home_assistant_setup_retry(self):
        class AdapterNotReady(Exception):
            pass

        entry = SimpleNamespace(entry_id="test-entry", data={"device": "/dev/fake-enocean"})
        constructor = Mock(side_effect=OSError(ENOENT, "Missing adapter"))
        setup = load_handler(
            "__init__.py", "async_setup_entry", None,
            CONF_DEVICE="device", EnOceanDongle=constructor,
            ConfigEntryNotReady=AdapterNotReady,
            DATA_PUREVENT_DIAGNOSTICS="diagnostics", DiagnosticState=diag.DiagnosticState,
            ENOENT=ENOENT, ENODEV=ENODEV, ENXIO=ENXIO,
        )
        hass = SimpleNamespace(data={}, async_add_executor_job=asyncio.to_thread)
        with self.assertRaisesRegex(AdapterNotReady, "port série EnOcean est indisponible"):
            await setup(hass, entry)
        diagnostics = hass.data["diagnostics"]["test-entry"]
        constructor.assert_called_once_with(hass, "/dev/fake-enocean", entry, diagnostics)
        self.assertEqual(diagnostics.usb_status, "missing")


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_export_uses_only_anonymous_observations(self):
        state = diag.DiagnosticState()
        state.set_usb_status("connected", 50)
        first = "170,187,204,221"
        second = "17,34,51,68"
        state.radio_received.update({first: 170, second: 70})
        confirmed = state.begin_command("SURV", True, 160)
        confirmed.write_queued = True
        confirmed.result = "confirmed"
        state.last_confirmed_command = confirmed
        state.begin_command("DEBF", False, 180).result = "not_sent"
        entry = SimpleNamespace(
            entry_id="private-entry-id", state=SimpleNamespace(value="loaded"),
            title="private-machine-name",
            data={
                "device": "/dev/serial/by-id/private-usb-path",
                "serial_number": "private-device-serial",
                "device_profiles": {
                    first: {"rorg": pv.PUREVENT_RORG, "func": 1, "type": 0},
                    second: {"rorg": str(pv.PUREVENT_RORG), "func": 1, "type": 0},
                    "private-assistant-id": {"rorg": pv.PUREVENT_RORG, "func": 0, "type": 0},
                    "invalid-profile": ["private-content"],
                },
            },
            options={pv.EXPERIMENTAL_COMMANDS: True, "token": "private-token"},
        )
        hass = SimpleNamespace(data={"diagnostics": {entry.entry_id: state}})
        export = load_handler(
            "diagnostics.py", "async_get_config_entry_diagnostics", None,
            DATA_PUREVENT_DIAGNOSTICS="diagnostics", CONF_DEVICE_PROFILES="device_profiles",
            DiagnosticState=diag.DiagnosticState, monotonic=lambda: 205,
            Mapping=Mapping, suppress=suppress,
        )
        export_data = await export(hass, entry)
        self.assertEqual(export_data["usb"], {"status": "connected"})
        self.assertEqual(export_data["radio"], {"silence_threshold_seconds": 120, "caissons": [
            {"status": "receiving", "last_reception_age_seconds": 35},
            {"status": "silent", "last_reception_age_seconds": 135},
        ]})
        self.assertEqual(export_data["last_switch_command"]["result"], "not_sent")
        self.assertEqual(export_data["last_confirmed_switch_command"]["result"], "confirmed")
        serialized = json.dumps(export_data)
        for value in (first, second, "private-", "/dev/", "serial_number", "device_profiles"):
            self.assertNotIn(value, serialized)

        state.set_usb_status("missing")
        export_data = await export(hass, entry)
        self.assertEqual(export_data["usb"]["status"], "missing")
        self.assertTrue(all(u["status"] == "adapter_unavailable" for u in export_data["radio"]["caissons"]))
        self.assertEqual(export_data["last_confirmed_switch_command"]["age_seconds"], 45)

    def test_waiting_status_uses_current_connection_and_expires_without_radio(self):
        state = diag.DiagnosticState()
        state.radio_received["device"] = 20
        state.set_usb_status("connected", 100)
        self.assertEqual(state.as_dict(105, ["device"])["radio"]["caissons"], [
            {"status": "waiting", "last_reception_age_seconds": 85}
        ])
        self.assertEqual(state.as_dict(220, ["device"])["radio"]["caissons"], [
            {"status": "silent", "last_reception_age_seconds": 200}
        ])

    def test_only_decoded_purevent_radio_updates_reception_age(self):
        dispatch = load_handler(
            "dongle.py", "_dispatch_received_packet", "EnOceanDongle",
            SIGNAL_RECEIVE_MESSAGE="rx", async_dispatcher_send=Mock(),
        )
        state = diag.DiagnosticState()
        dongle = SimpleNamespace(
            _closing=False, _is_purevent_unit=Mock(return_value=False),
            diagnostics=state, _purevent_controls={}, hass=object(),
        )
        packet = parse_msc("D1 07 92 08 00 64 4B 22 02 03")
        dispatch(dongle, packet, 100)
        self.assertEqual(state.radio_received, {})
        dongle._is_purevent_unit.return_value = True
        dispatch(dongle, packet, 110)
        self.assertEqual(list(state.radio_received.values()), [110])
        packet.parsed.clear()
        dispatch(dongle, packet, 130)
        self.assertEqual(list(state.radio_received.values()), [110])


class MappingTests(unittest.TestCase):
    def test_volume_is_diagnostic_and_modulation_is_percent(self):
        mapping = yaml.safe_load((COMPONENT / "eep_platform_mapping.yaml").read_text())
        self.assertEqual(set(mapping), {pv.PUREVENT_RORG})
        entities = {e["name"]: e for e in mapping[pv.PUREVENT_RORG][1][0]["entities"]}
        self.assertEqual(entities["VVENT"]["config"]["entity_category"], "diagnostic")
        self.assertEqual(entities["PCHAUFF"]["config"]["unit"], "%")
        self.assertEqual(entities["DEBAS"]["config"]["unit"], "m³/h")
        self.assertEqual(entities["IEFIL"]["config"]["suggested_display_precision"], 0)
        self.assertEqual(entities["DFONC"]["config"]["suggested_display_precision"], 0)
        self.assertEqual(entities["OUVHYDR"]["config"]["unit"], "%")
        self.assertEqual(entities["OUVHYDR"]["config"]["state_class"], "measurement")
        self.assertEqual(entities["OUVHYDR"]["config"]["suggested_display_precision"], 0)
        self.assertIn(0, mapping[pv.PUREVENT_RORG])
        assistant = {e["name"]: e for e in mapping[pv.PUREVENT_RORG][0][0]["entities"]}
        self.assertEqual(assistant["Batt"]["config"]["suggested_display_precision"], 0)
        self.assertEqual(assistant["TEMP"]["config"]["suggested_display_precision"], 1)

    def test_device_registry_helpers_prefer_non_deprecated_ha_apis(self):
        get_device = load_function("entity.py", "get_device_by_identifier")
        belongs = load_function("entity.py", "device_belongs_to_entry")

        modern_registry = SimpleNamespace(
            async_get_device_by_identifier=Mock(return_value="dev-modern"),
            async_get_device=Mock(side_effect=AssertionError("deprecated API called")),
        )
        self.assertEqual(get_device(modern_registry, ("enocean", "04_23_1c_dc"), "entry-1"), "dev-modern")
        modern_registry.async_get_device_by_identifier.assert_called_once_with(("enocean", "04_23_1c_dc"), "entry-1")

        legacy_registry = SimpleNamespace(async_get_device=Mock(return_value="dev-legacy"))
        self.assertEqual(get_device(legacy_registry, ("enocean", "04_23_1c_dc"), "entry-1"), "dev-legacy")

        modern_device = SimpleNamespace(config_entry_id="entry-1")
        self.assertTrue(belongs(modern_device, "entry-1"))
        self.assertFalse(belongs(modern_device, "entry-2"))

        legacy_device = SimpleNamespace(config_entries={"entry-1"})
        self.assertTrue(belongs(legacy_device, "entry-1"))
        self.assertFalse(belongs(legacy_device, "entry-2"))


class AuditRegressionTests(unittest.IsolatedAsyncioTestCase):
    def test_binary_sensor_updates_on_present_field_and_keeps_state_on_partial_packets(self):
        update = load_handler("binary_sensor.py", "value_changed", "DynamicEnOceanBinarySensor", LOGGER=Mock(), struct=SimpleNamespace(error=Exception))
        sensor = SimpleNamespace(
            _rorg=pv.PUREVENT_RORG, _data_field="HYDROR", _attr_is_on=None,
            _attr_name="HydroR", schedule_update_ha_state=Mock(),
        )
        # Valid CMD=4 reporting HydroR active
        update(sensor, SimpleNamespace(parsed={"HYDROR": {"raw_value": 1, "value": "Present"}}))
        self.assertTrue(sensor._attr_is_on)
        self.assertEqual(sensor.schedule_update_ha_state.call_count, 1)

        # Partial packet (e.g. CMD=2) without HYDROR must NOT overwrite state to False
        update(sensor, SimpleNamespace(parsed={"TEMPEXT": {"raw_value": 13}}))
        self.assertTrue(sensor._attr_is_on)
        self.assertEqual(sensor.schedule_update_ha_state.call_count, 1)

        # Invalid enum must NOT overwrite state
        update(sensor, SimpleNamespace(parsed={"HYDROR": {"raw_value": 255, "invalid_enum": True}}))
        self.assertTrue(sensor._attr_is_on)
        self.assertEqual(sensor.schedule_update_ha_state.call_count, 1)

        # Valid 0 transitions cleanly to False and notifies HA
        update(sensor, SimpleNamespace(parsed={"HYDROR": {"raw_value": 0, "value": "Absent"}}))
        self.assertFalse(sensor._attr_is_on)
        self.assertEqual(sensor.schedule_update_ha_state.call_count, 2)

    def test_cmd7_out_of_range_ouvhydr_preserves_bypass_fields_and_clears_ouvhydr(self):
        # CMD=7 payload: D1 07 97 (cmd=7), OUVBY1=0, POSBY1=FF, OUVBY2=0, POSBY2=FF, OUVBY3=0, POSBY3=FF, OUVHYDR=DC (220)
        packet = parse_msc("D1 07 97 00 FF 00 FF 00 FF DC")
        self.assertTrue(packet.parsed["OUVHYDR"]["out_of_range"])

        out_of_range = load_handler("dongle.py", "_has_out_of_range_fields", "EnOceanDongle")
        dongle = SimpleNamespace(
            _is_purevent_unit=Mock(return_value=True),
            _is_purevent_probe_packet=Mock(return_value=False),
        )
        self.assertFalse(out_of_range(dongle, packet))

        update = load_handler("sensor.py", "value_changed", "DynamicEnOceanSensor")
        extract = load_handler("entity.py", "_get_parsed_value", "DynamicEnoceanEntity")
        sensor = SimpleNamespace(
            _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
            _data_field="OUVHYDR", _fields=None, _value_template=None,
            _attr_native_value=94.0, schedule_update_ha_state=Mock(),
        )
        sensor._get_parsed_value = MethodType(extract, sensor)
        update(sensor, packet)
        self.assertIsNone(sensor._attr_native_value)
        sensor.schedule_update_ha_state.assert_called_once()

        valid_packet = parse_msc("D1 07 97 00 FF 00 FF 00 FF 5E")
        update(sensor, valid_packet)
        self.assertEqual(sensor._attr_native_value, 94.0)

    async def test_command_template_button_runs_in_executor_with_private_eep_attrs(self):
        press = load_handler(
            "button.py", "async_press", "CommandTemplateButton",
            LOGGER=Mock(), HomeAssistantError=RuntimeError,
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
        )
        send_message = Mock()
        button = SimpleNamespace(
            _command_template='{"MSC":"1","CMD":"0","COMMAND":"1"}',
            _attr_name="REFRESH_DATA",
            _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
            _send_message=send_message,
            hass=SimpleNamespace(data={"enocean": {}}, async_add_executor_job=AsyncMock()),
        )
        with self.assertRaisesRegex(RuntimeError, "indisponible"):
            await press(button)

        button.hass.data["enocean"]["dongle"] = SimpleNamespace(base_id=[1, 2, 3, 4])
        await press(button)
        button.hass.async_add_executor_job.assert_awaited_once_with(
            send_message, '{"MSC":"1","CMD":"0","COMMAND":"1"}', None, pv.PUREVENT_RORG, 1, 0,
        )

    async def test_bypass_position_select_is_read_only(self):
        select_option = load_handler(
            "select.py", "async_select_option", "DynamicEnOceanSelect",
            HomeAssistantError=RuntimeError, ServiceValidationError=ValueError,
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
        )
        for field in ("POSBY1", "POSBY2", "POSBY3"):
            with self.subTest(field=field):
                entity = SimpleNamespace(
                    _is_purevent_boost=False, _attr_options=["Inactif", "Manuel"],
                    _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
                    _data_field=field, _command_template=None,
                )
                with self.assertRaisesRegex(RuntimeError, "bypass est lue sur le caisson"):
                    await select_option(entity, "Manuel")

    async def test_purevent_number_coerces_integer_and_checks_dongle(self):
        set_val = load_handler(
            "number.py", "async_set_native_value", "DynamicEnOceanNumber",
            HomeAssistantError=RuntimeError, DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
        )
        send_msg = Mock()
        entity = SimpleNamespace(
            _command_template='{"MSC":"1","CMD":"0","TEMPSOUF":{{value}},"COMMAND":"1","send":"clear"}',
            _rorg=pv.PUREVENT_RORG, _rorg_func=1, _rorg_type=0,
            dev_id=[4, 35, 28, 220], _data_field="TEMPMSOUFFL",
            _send_message=send_msg, async_write_ha_state=Mock(),
            hass=SimpleNamespace(data={"enocean": {}}, async_add_executor_job=AsyncMock()),
        )
        with self.assertRaisesRegex(RuntimeError, "indisponible"):
            await set_val(entity, 32.0)

        entity.hass.data["enocean"]["dongle"] = object()
        await set_val(entity, 32.0)
        args = entity.hass.async_add_executor_job.call_args.args
        self.assertEqual(args[2]["value"], 32)
        self.assertIs(type(args[2]["value"]), int)
        self.assertEqual(entity._attr_native_value, 32)

    def test_detect_finds_ftdi_without_duplicates_and_validate_path_closes_port(self):
        fake_glob = Mock(side_effect=lambda pattern: {
            "/dev/tty*FTOA2PV*": [],
            "/dev/serial/by-id/*EnOcean*": [],
            "/dev/serial/by-id/*FTDI*": ["/dev/serial/by-id/usb-FTDI_FT231X-port0"],
            "/dev/serial/by-id/*": ["/dev/serial/by-id/usb-FTDI_FT231X-port0", "/dev/serial/by-id/usb-other"],
        }[pattern])
        detect_fn = load_function("dongle.py", "detect", glob=SimpleNamespace(glob=fake_glob))
        self.assertEqual(
            detect_fn(),
            ["/dev/serial/by-id/usb-FTDI_FT231X-port0", "/dev/serial/by-id/usb-other"],
        )

        cm = Mock()
        cm.__enter__ = Mock(return_value=cm)
        cm.__exit__ = Mock(return_value=False)
        serial_ctor = Mock(return_value=cm)
        validate_fn = load_function(
            "dongle.py", "validate_path",
            serial=SimpleNamespace(Serial=serial_ctor, SerialException=OSError),
            _LOGGER=Mock(),
        )
        self.assertTrue(validate_fn("/dev/ttyUSB0"))
        cm.__enter__.assert_called_once()
        cm.__exit__.assert_called_once()

    def test_extract_eep_fields_honors_scale_bounds(self):
        from bs4 import BeautifulSoup
        xml = """<profile><data command="7">
            <value shortcut="OUVHYDR" description="Ouverture vanne HydroR" unit="%">
                <range><min>0</min><max>255</max></range>
                <scale><min>10</min><max>90</max></scale>
                <offset>64</offset><size>8</size>
            </value>
        </data></profile>"""
        profile = BeautifulSoup(xml, "xml").find("profile")
        extract = load_function(
            "eep_devices.py", "_extract_eep_fields",
            contextlib=SimpleNamespace(suppress=suppress),
            EEPEntityDef=lambda **kw: SimpleNamespace(**kw),
            _normalize_unit=lambda u: u,
            _classify_entity_type=lambda *a: "sensor",
            _auto_detect_entity_properties=lambda e: None,
        )
        fields = extract(profile, pv.PUREVENT_RORG, 1, 0)
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0].min_value, 10.0)
        self.assertEqual(fields[0].max_value, 90.0)

    def test_actual_inference_does_not_expose_measured_watts(self):
        infer = load_function("eep_devices.py", "_auto_detect_entity_properties", SensorStateClass=SimpleNamespace(MEASUREMENT="measurement"))
        field = SimpleNamespace(rorg=pv.PUREVENT_RORG, data_field="PCHAUFF", description="Puissance chauffage", device_class="power", unit="W", state_class=None)
        infer(field)
        self.assertIsNone(field.device_class)
        self.assertEqual(field.unit, "%")
        self.assertEqual(field.state_class, "measurement")


class V030Tests(unittest.IsolatedAsyncioTestCase):
    def test_mapping_removes_cvtim_keeps_cvitm_and_sets_rcbeau_and_cerr(self):
        mapping = yaml.safe_load((COMPONENT / "eep_platform_mapping.yaml").read_text())
        entities = {e["name"]: e for e in mapping[pv.PUREVENT_RORG][1][0]["entities"]}
        self.assertNotIn("CVTIM", entities)
        self.assertIn("CVITM", entities)
        self.assertEqual(entities["RCBEAU"]["config"]["state_class"], "measurement")
        # IEFIL is a time-based estimate, not a physical sensor: no long-term state_class.
        self.assertNotIn("state_class", entities["IEFIL"]["config"])
        for err_field in ("CERR1", "CERR2"):
            self.assertEqual(entities[err_field]["config"]["entity_category"], "diagnostic")
            self.assertEqual(entities[err_field]["config"]["suggested_display_precision"], 0)

    def test_purevent_derived_filter_and_error_helpers(self):
        self.assertEqual(pv.filter_remaining_percent({"IEFIL": {"value": 93.0}}), 7)
        self.assertEqual(pv.filter_remaining_percent({"IEFIL": {"value": 0}}), 100)
        self.assertIsNone(pv.filter_remaining_percent({"IEFIL": {"value": 105, "out_of_range": True}}))
        self.assertIsNone(pv.filter_remaining_percent({}))

        self.assertEqual(pv.filter_autonomy_days({"NBSDMAINT": {"value": 48.0}}, 365), 26)
        self.assertEqual(pv.filter_autonomy_days({"NBSDMAINT": {"value": 60}}, 365), 0)
        self.assertEqual(pv.filter_autonomy_days({"NBSDMAINT": {"value": 10}}, 540), 467)
        self.assertIsNone(pv.filter_autonomy_days({"NBSDMAINT": {"value": 256}}, 365))

        self.assertIsNone(pv.caisson_error_status({"TEMPEXT": {"value": 12}}))
        self.assertEqual(pv.caisson_error_status({"CERR1": {"value": 255.0}, "CERR2": {"value": 255.0}}), (False, []))
        self.assertEqual(pv.caisson_error_status({"CERR1": {"value": 12.0}, "CERR2": {"value": 255.0}}), (True, [12]))
        self.assertEqual(pv.caisson_error_status({"CERR1": {"value": 4}, "CERR2": {"value": 9}}), (True, [4, 9]))

    def test_derived_filter_and_error_entities_and_last_data_debounce(self):
        rem_update = load_handler("sensor.py", "value_changed", "PureventFilterRemainingSensor")
        rem_sensor = SimpleNamespace(_attr_native_value=None, schedule_update_ha_state=Mock())
        rem_update(rem_sensor, SimpleNamespace(data=b"", parsed={"TEMPEXT": {"value": 12}}))
        self.assertIsNone(rem_sensor._attr_native_value)
        rem_sensor.schedule_update_ha_state.assert_not_called()

        rem_update(rem_sensor, SimpleNamespace(data=b"", parsed={"IEFIL": {"value": 28.0}}))
        self.assertEqual(rem_sensor._attr_native_value, 72)
        rem_sensor.schedule_update_ha_state.assert_called_once()

        days_update = load_handler("sensor.py", "value_changed", "PureventFilterDaysSensor")
        days_opts = load_handler("sensor.py", "_options_updated", "PureventFilterDaysSensor")
        days_rep = load_handler("sensor.py", "_replacement_days", "PureventFilterDaysSensor")
        entry = SimpleNamespace(entry_id="e1", options={pv.FILTER_REPLACEMENT_DAYS: 365})
        days_sensor = SimpleNamespace(
            _config_entry=entry, _last_weeks=None, _attr_native_value=None,
            _attr_extra_state_attributes={}, schedule_update_ha_state=Mock(),
        )
        days_sensor._replacement_days = MethodType(days_rep, days_sensor)
        days_update(days_sensor, SimpleNamespace(parsed={"NBSDMAINT": {"raw_value": 48, "value": 48.0}}))
        self.assertEqual(days_sensor._attr_native_value, 26)
        self.assertEqual(days_sensor._attr_extra_state_attributes["cycle_renouvellement_jours"], 365)

        entry.options[pv.FILTER_REPLACEMENT_DAYS] = 540
        days_opts(days_sensor, "e1")
        self.assertEqual(days_sensor._attr_native_value, 201)
        self.assertEqual(days_sensor._attr_extra_state_attributes["cycle_renouvellement_jours"], 540)

        err_update = load_handler("binary_sensor.py", "value_changed", "PureventErrorBinarySensor")
        err_sensor = SimpleNamespace(
            _attr_is_on=None, _attr_extra_state_attributes={}, schedule_update_ha_state=Mock(),
        )
        err_update(err_sensor, SimpleNamespace(parsed={"CERR1": {"value": 255}, "CERR2": {"value": 255}}))
        self.assertFalse(err_sensor._attr_is_on)
        self.assertEqual(err_sensor._attr_extra_state_attributes, {"codes_erreur": []})
        err_update(err_sensor, SimpleNamespace(parsed={"TEMPEXT": {"value": 15}}))
        self.assertEqual(err_sensor.schedule_update_ha_state.call_count, 1)
        err_update(err_sensor, SimpleNamespace(parsed={"CERR1": {"value": 7}, "CERR2": {"value": 255}}))
        self.assertTrue(err_sensor._attr_is_on)
        self.assertEqual(err_sensor._attr_extra_state_attributes, {"codes_erreur": [7]})

        now = [100.0]
        last_update = load_handler(
            "sensor.py", "value_changed", "LastDataReceivedSensor",
            monotonic=lambda: now[0], LAST_DATA_DEBOUNCE_SECONDS=5.0,
            datetime=SimpleNamespace(now=lambda tz: f"t={now[0]}"), UTC="UTC",
        )
        last_sensor = SimpleNamespace(
            _last_written=None, _attr_native_value=None, schedule_update_ha_state=Mock(),
        )
        last_update(last_sensor, object())
        now[0] = 102.0
        last_update(last_sensor, object())
        now[0] = 104.9
        last_update(last_sensor, object())
        self.assertEqual(last_sensor.schedule_update_ha_state.call_count, 1)
        now[0] = 105.0
        last_update(last_sensor, object())
        self.assertEqual(last_sensor.schedule_update_ha_state.call_count, 2)

    def test_dongle_skips_duplicate_profile_save_and_handles_missing_base_id(self):
        register = load_handler(
            "dongle.py", "register_device_profile", "EnOceanDongle",
            RORG=SimpleNamespace(UNDEFINED=0), _LOGGER=Mock(),
            format_device_id_hex=lambda d: ":".join(f"{b:02x}" for b in d),
        )
        loop = SimpleNamespace(call_soon_threadsafe=Mock())
        dongle = SimpleNamespace(
            _device_profiles={}, config_entry=object(),
            hass=SimpleNamespace(loop=loop), _async_save_device_profiles=object(),
        )
        register(dongle, [4, 35, 28, 220], pv.PUREVENT_RORG, 1, 0)
        register(dongle, [4, 35, 28, 220], pv.PUREVENT_RORG, 1, 0)
        self.assertEqual(loop.call_soon_threadsafe.call_count, 1)

        parse_by_profile = load_handler(
            "dongle.py", "_parse_packet_by_profile", "EnOceanDongle",
            _LOGGER=Mock(), format_device_id_hex=lambda d: ":".join(f"{b:02x}" for b in d),
        )
        dongle_no_base = SimpleNamespace(
            base_id=None,
            _device_profiles={(4, 35, 28, 220): {"rorg": pv.PUREVENT_RORG, "func": 1, "type": 0}},
        )
        pkt = SimpleNamespace(sender=[4, 35, 28, 220], destination=[4, 40, 40, 238], parse_eep=Mock())
        parse_by_profile(dongle_no_base, pkt)
        pkt.parse_eep.assert_not_called()

    async def test_learning_stop_resets_automatic_answer(self):
        stop = load_handler(
            "dongle.py", "async_stop_learning", "EnOceanDongle",
            _LOGGER=Mock(), async_dispatcher_send=Mock(), SIGNAL_LEARNING_MODE_CHANGED="learn",
        )
        comm = SimpleNamespace(teach_in=True, automatic_answer=True)
        dongle = SimpleNamespace(_learning_task=None, _communicator=comm, hass=object())
        await stop(dongle)
        self.assertFalse(comm.teach_in)
        self.assertFalse(comm.automatic_answer)

    def test_dashboard_entretien_includes_conditional_error_alert(self):
        build_dashboard = load_function(
            "dashboard.py", "build_dashboard",
            BOOST_PRESETS=pv.BOOST_PRESETS,
            VENTILATION_MODES=pv.VENTILATION_MODES,
            DASHBOARD_TITLE="VMI Purevent",
        )
        built = build_dashboard(
            {
                "etats": "sensor.vmi_etats",
                "iefil": "sensor.vmi_iefil",
                "nbsdmaint": "sensor.vmi_semaines",
                "caisson_error": "binary_sensor.vmi_defaut_caisson",
            },
            {},
            experimental=False,
            french=True,
        )
        entretien = [v for v in built["views"] if v["path"] == "entretien"][0]
        cards = entretien["sections"][0]["cards"]
        alerts = [c for c in cards if c.get("type") == "markdown"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(
            alerts[0]["visibility"],
            [{"condition": "state", "entity": "binary_sensor.vmi_defaut_caisson", "state": "on"}],
        )

    async def test_reconfigure_flow_preserves_device_profiles(self):
        reconfigure = load_handler(
            "config_flow.py", "async_step_reconfigure", "EnOceanFlowHandler",
            CONF_DEVICE="device", ERROR_INVALID_DONGLE_PATH="invalid_dongle_path",
            dongle=SimpleNamespace(detect=lambda: ["/dev/serial/by-id/new-usb"]),
        )
        entry = SimpleNamespace(
            data={"device": "/dev/ttyUSB0", "device_profiles": {"4,35,28,220": {"rorg": pv.PUREVENT_RORG}}},
        )
        flow = SimpleNamespace(
            MANUAL_PATH_VALUE="manual",
            _get_reconfigure_entry=lambda: entry,
            validate_enocean_conf=AsyncMock(return_value=True),
            async_update_reload_and_abort=Mock(return_value={"type": "abort", "reason": "reconfigure_successful"}),
            hass=SimpleNamespace(async_add_executor_job=AsyncMock(return_value=["/dev/serial/by-id/new-usb"])),
        )
        res = await reconfigure(flow, {"device": "/dev/serial/by-id/new-usb"})
        self.assertEqual(res["reason"], "reconfigure_successful")
        saved_data = flow.async_update_reload_and_abort.call_args.kwargs["data"]
        self.assertEqual(saved_data["device"], "/dev/serial/by-id/new-usb")
        self.assertEqual(saved_data["device_profiles"], entry.data["device_profiles"])


class VacationTests(unittest.IsolatedAsyncioTestCase):
    def test_vacation_option_and_remaining_days_formatting(self):
        from datetime import UTC, datetime, timedelta

        self.assertEqual(pv.vacation_option({"VAC": {"raw_value": 0}}), "Inactif")
        self.assertEqual(pv.vacation_option({"VAC": {"raw_value": 1}}), pv.VACATION_ACTIVE_UNKNOWN)
        self.assertEqual(pv.vacation_option({"VAC": {"raw_value": 5}}), "Durée restantes 5j")
        self.assertIsNone(pv.vacation_option({}))

        start = datetime(2026, 12, 27, 20, 0, tzinfo=UTC)
        end = start + timedelta(days=5)
        self.assertEqual(
            pv.vacation_remaining_text(pv.VACATION_ACTIVE_UNKNOWN, end, start),
            "Temps restant · 5 jours",
        )
        self.assertEqual(
            pv.vacation_days_remaining(pv.VACATION_ACTIVE_UNKNOWN, end, start + timedelta(days=3, hours=12)),
            2,
        )
        self.assertEqual(
            pv.vacation_remaining_text(pv.VACATION_ACTIVE_UNKNOWN, end, start + timedelta(days=4, hours=6)),
            "Temps restant · 1 jour",
        )
        self.assertEqual(
            pv.vacation_remaining_text(pv.VACATION_ACTIVE_UNKNOWN, end, start + timedelta(days=5, minutes=1)),
            "Temps restant · 0 j · caisson encore en Vacances",
        )
        self.assertEqual(
            pv.vacation_remaining_text(pv.VACATION_ACTIVE_UNKNOWN, None, start),
            pv.VACATION_ACTIVE_UNKNOWN,
        )
        self.assertEqual(pv.vacation_remaining_text("Inactif", None, start), "Inactif")

    async def test_vacation_select_counts_down_and_resets_after_stop(self):
        from datetime import UTC, datetime, timedelta

        now_mono = [100.0]
        now_utc = [datetime(2026, 12, 27, 20, 0, tzinfo=UTC)]
        fake_dt = SimpleNamespace(now=lambda tz=None: now_utc[0], fromisoformat=datetime.fromisoformat)
        select_option = load_handler(
            "select.py", "async_select_option", "DynamicEnOceanSelect",
            HomeAssistantError=RuntimeError, ServiceValidationError=ValueError,
            DATA_ENOCEAN="enocean", ENOCEAN_DONGLE="dongle",
            monotonic=lambda: now_mono[0], datetime=fake_dt, UTC=UTC, timedelta=timedelta,
        )
        value_changed = load_handler(
            "select.py", "value_changed", "DynamicEnOceanSelect",
            monotonic=lambda: now_mono[0], datetime=fake_dt, UTC=UTC,
        )
        set_remaining = load_handler(
            "select.py", "_set_vacation_remaining", "DynamicEnOceanSelect",
        )
        dongle = SimpleNamespace(send_purevent_vacation=Mock())
        entity = SimpleNamespace(
            _is_purevent_boost=False, _is_purevent_vacation=True,
            _data_field="VAC",
            _attr_options=list(pv.VACATION_COMMANDS), _current_option="Inactif",
            _vacation_end=None, _vacation_pending_until=0.0,
            _attr_extra_state_attributes={
                "vacation_remaining": "Inactif", "vacation_end": None, "vacation_days_remaining": None,
            },
            dev_id=[4, 35, 28, 220],
            hass=SimpleNamespace(data={"enocean": {"dongle": dongle}}),
            async_write_ha_state=Mock(), schedule_update_ha_state=Mock(),
        )
        entity._set_vacation_remaining = MethodType(set_remaining, entity)

        with self.assertRaises(ValueError):
            await select_option(entity, pv.VACATION_ACTIVE_UNKNOWN)

        await select_option(entity, "Durée restantes 3j")
        dongle.send_purevent_vacation.assert_called_once_with([4, 35, 28, 220], 3)
        self.assertEqual(entity._current_option, "Inactif")
        self.assertEqual(entity._vacation_end, now_utc[0] + timedelta(days=3))

        # Caisson confirms VAC=1 (1-bit active flag)
        value_changed(entity, SimpleNamespace(parsed={"VAC": {"raw_value": 1}}))
        self.assertEqual(entity._current_option, pv.VACATION_ACTIVE_UNKNOWN)
        self.assertIn(pv.VACATION_ACTIVE_UNKNOWN, entity._attr_options)
        self.assertEqual(entity._attr_extra_state_attributes["vacation_remaining"], "Temps restant · 3 jours")
        self.assertEqual(entity._attr_extra_state_attributes["vacation_days_remaining"], 3)
        self.assertIsNotNone(entity._attr_extra_state_attributes["vacation_end"])

        # Two days later: 1 day left
        now_utc[0] = now_utc[0] + timedelta(days=2, hours=1)
        self.assertTrue(entity._set_vacation_remaining(now_mono[0], now_utc[0]))
        self.assertEqual(entity._attr_extra_state_attributes["vacation_remaining"], "Temps restant · 1 jour")
        self.assertEqual(entity._attr_extra_state_attributes["vacation_days_remaining"], 1)

        # Stopping vacation clears state once caisson reports VAC=0
        await select_option(entity, "Inactif")
        dongle.send_purevent_vacation.assert_called_with([4, 35, 28, 220], 0)
        value_changed(entity, SimpleNamespace(parsed={"VAC": {"raw_value": 0}}))
        self.assertEqual(entity._current_option, "Inactif")
        self.assertNotIn(pv.VACATION_ACTIVE_UNKNOWN, entity._attr_options)
        self.assertEqual(entity._attr_extra_state_attributes["vacation_remaining"], "Inactif")
        self.assertIsNone(entity._attr_extra_state_attributes["vacation_end"])
        self.assertIsNone(entity._attr_extra_state_attributes["vacation_days_remaining"])

    def test_send_purevent_vacation_validates_days_and_sends_only_vacs(self):
        send_vac = load_handler(
            "dongle.py", "send_purevent_vacation", "EnOceanDongle",
            HomeAssistantError=RuntimeError,
        )
        dongle = SimpleNamespace(
            _is_purevent_unit=Mock(return_value=True),
            _send_purevent_request=Mock(),
        )
        send_vac(dongle, [4, 35, 28, 220], 7)
        dongle._send_purevent_request.assert_called_once_with([4, 35, 28, 220], VACS=7)
        send_vac(dongle, [4, 35, 28, 220], 0)
        dongle._send_purevent_request.assert_called_with([4, 35, 28, 220], VACS=0)
        for bad in (1, 201, -1, True):
            with self.assertRaises(RuntimeError):
                send_vac(dongle, [4, 35, 28, 220], bad)

    def test_dashboard_vacation_tile_uses_vacation_remaining_state_content(self):
        build_dashboard = load_function(
            "dashboard.py", "build_dashboard",
            BOOST_PRESETS=pv.BOOST_PRESETS,
            VENTILATION_MODES=pv.VENTILATION_MODES,
            DASHBOARD_TITLE="VMI Purevent",
        )
        built = build_dashboard(
            {"mf": "select.vmi_mf", "vac": "select.vmi_vac"},
            {},
            experimental=False,
            french=True,
        )
        pilotage_cards = built["views"][0]["sections"][0]["cards"]
        vac_card = next(c for c in pilotage_cards if c.get("entity") == "select.vmi_vac")
        self.assertEqual(vac_card["state_content"], "vacation_remaining")


class DashboardTests(unittest.TestCase):
    def test_id_validation(self):
        for value in ("AABBCCDD", "AA:BB:CC:DD", "aa_bb_cc_dd", "AA-BB-CC-DD"):
            self.assertEqual(dashboard.normalize_radio_id(value), "aa_bb_cc_dd")
        for value in ("AABBCC", "AABBCCDDEE", "AA:BB_CC:DD", "GGHHIIJJ", "../../file"):
            with self.assertRaises(ValueError):
                dashboard.normalize_radio_id(value)

    def test_both_templates_render_without_tokens(self):
        for path in (ROOT / "examples").glob("*.template.json"):
            with self.subTest(path=path.name):
                result = dashboard.render(json.loads(path.read_text()), "AABBCCDD", "11223344")
                text = json.dumps(result)
                self.assertNotIn("__VMI_ID__", text)
                self.assertNotIn("__ASSISTANT_ID__", text)
                self.assertIn("enocean_aa_bb_cc_dd_", text)
                self.assertIn("enocean_11_22_33_44_", text)

    def test_same_id_is_rejected(self):
        with self.assertRaises(ValueError):
            dashboard.render({}, "AABBCCDD", "AA:BB:CC:DD")


if __name__ == "__main__":
    unittest.main()
