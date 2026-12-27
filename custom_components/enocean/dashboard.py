"""Build a native Lovelace dashboard for the selected Purevent devices."""

from .purevent import BOOST_PRESETS, VENTILATION_MODES

DASHBOARD_TITLE = "VMI Purevent"


def build_dashboard(
    caisson: dict[str, str],
    assistant: dict[str, str],
    *,
    experimental: bool,
    french: bool,
    measured_probes: tuple[str, ...] = (),
    probe_positions: dict[int, str] | None = None,
    outdoor_measured: bool = False,
    estimated_power: str | None = None,
    filter_replacement_days: int = 365,
) -> dict:
    """Build cards only for entities present in the selected registries."""

    def label(fr: str, en: str) -> str:
        return fr if french else en

    def tile(
        field: str, name: str, icon: str, color: str, *, columns: int = 6,
        command: str | None = None, indoor: bool = False, optional_reading: bool = False,
    ) -> dict | None:
        entity = (assistant if indoor else caisson).get(field)
        if not entity:
            return None

        card = {
            "type": "tile", "entity": entity, "name": name, "icon": icon,
            "color": color, "grid_options": {"columns": columns, "rows": 1},
            "tap_action": {"action": "more-info"},
            "icon_tap_action": {"action": "more-info"},
        }
        if optional_reading:
            card["visibility"] = [{
                "condition": "state", "entity": entity,
                "state_not": ["unknown", "unavailable"],
            }]
        if command in {"select", "mode", "boost", "vacation", "number", "toggle"}:
            feature = {
                "select": {"type": "select-options"},
                "mode": {
                    "type": "select-options", "style": "buttons",
                    "options": list(VENTILATION_MODES[1:]),
                },
                "boost": {"type": "select-options", "options": list(BOOST_PRESETS)},
                "vacation": {"type": "select-options"},
                "number": {"type": "numeric-input", "style": "buttons"},
                "toggle": {"type": "toggle"},
            }[command]
            card["features"] = [feature]
            card["grid_options"]["rows"] = 2
        if command == "boost":
            card["state_content"] = "boost_remaining"
        if command == "vacation":
            card["state_content"] = "vacation_remaining"
        if command == "refresh":
            action = {
                "action": "perform-action",
                "perform_action": "button.press",
                "target": {"entity_id": entity},
            }
            card.update(hide_state=True, tap_action=action, icon_tap_action=action)
        return card

    def section(heading: str, icon: str, tint: str, *cards: dict | None) -> dict | None:
        available = [card for card in cards if card is not None]
        if not available:
            return None
        return {
            "type": "grid",
            "background": {"color": tint, "opacity": 13},
            "cards": [
                {"type": "heading", "heading": heading, "icon": icon, "heading_style": "title"},
                *available,
            ],
        }

    def view(path: str, name: str, icon: str, sections: list) -> dict:
        return {
            "type": "sections", "path": path, "title": name, "icon": icon,
            "max_columns": 2, "sections": [group for group in sections if group],
        }

    function_command = "toggle" if experimental else None
    def filter_card(*, compact: bool) -> dict | None:
        sensors = {
            key: caisson[field]
            for key, field in (("entity", "iefil"), ("maintenance_weeks", "nbsdmaint"))
            if field in caisson
        }
        if not sensors:
            return None
        return {
            "type": "custom:purevent-filter-autonomy",
            **sensors,
            "replacement_days": filter_replacement_days,
            "compact": compact,
            "grid_options": {"columns": 6, "rows": 1} if compact else {"columns": "full", "rows": "auto"},
        }

    controls = section(
        label("Ventilation", "Ventilation"), "mdi:fan", "#7789ee",
        tile("mf", label("Mode de ventilation", "Ventilation mode"), "mdi:fan", "blue", columns=12, command="mode"),
        tile("boos", "Boost", "mdi:fan-plus", "deep-purple", columns=12, command="boost"),
        tile("vac", label("Vacances", "Holiday"), "mdi:palm-tree", "deep-purple", columns=12, command="vacation"),
        tile("surv", label("Surventilation", "Overventilation"), "mdi:fan-chevron-up", "cyan", command=function_command),
        tile("debf", label("Débit fixe", "Fixed airflow"), "mdi:knob", "cyan", command=function_command),
    )
    boost = caisson.get("boos")
    unit_status = caisson.get("etats")
    readings = section(
        label("Air et fonctionnement", "Air and operating status"), "mdi:weather-windy", "#3bb7ca",
        {
            "type": "markdown",
            "content": label(
                "**Dernier relevé encore en Boost.** L’état du caisson et le débit s’actualiseront à la prochaine transmission.",
                "**Last report still shows Boost.** Unit status and airflow will update with the next transmission.",
            ),
            "visibility": [
                {"condition": "state", "entity": boost, "state": "Inactif"},
                {"condition": "state", "entity": unit_status, "state": "Mode Boost"},
            ],
            "grid_options": {"columns": "full", "rows": "auto"},
        } if boost and unit_status else None,
        tile("etats", label("État du caisson", "Unit status"), "mdi:hvac", "teal"),
        tile("debas", label("Débit d’air", "Airflow"), "mdi:weather-windy", "cyan"),
        tile("tempext", label("Extérieur", "Outdoor"), "mdi:thermometer", "blue"),
        tile("sais", label("Saison", "Season"), "mdi:weather-partly-snowy-rainy", "blue"),
        tile("temp", label("Intérieur", "Indoor"), "mdi:home-thermometer-outline", "orange", indoor=True),
        tile("hum", label("Humidité", "Humidity"), "mdi:water-percent", "cyan", indoor=True),
        tile("pchauff", "Modulation", "mdi:radiator", "orange"),
        filter_card(compact=True),
    )
    if estimated_power:
        heating_name = label("Puissance de chauffe estimée", "Estimated heating power")
        heating_series = estimated_power
    else:
        heating_name = label("Modulation de chauffe", "Heating modulation")
        heating_series = caisson.get("pchauff")

    positions = probe_positions or {}
    # These are the EnOcean EEP position labels reported by the POS entities.
    intake = "Au niveau de l'entree d'air"
    location_styles = {
        "Sortie des resistances": ("Sortie résistance", "Heater outlet", "#d43e45"),
        "En sortie de la boucle d'eau": ("Sortie boucle d'eau", "Water loop outlet", "#2f6de1"),
        intake: ("Entrée d’air", "Air intake", "#9266dd"),
    }
    probe_series = []
    probe_cards = []
    for slot, default_color in enumerate(("#778698", "#9266dd", "#876747", "#dc547b", "#299990")):
        position = positions.get(slot)
        if position == intake and outdoor_measured and "tempext" in caisson:
            continue
        location = location_styles.get(position)
        probe_name = label(*location[:2]) if location else label(f"Sonde {slot}", f"Probe {slot}")
        temp_field = f"temp{slot}"
        if temp_field in measured_probes:
            probe_series.append((caisson.get(temp_field), probe_name, location[2] if location else default_color))
        temperature_name = probe_name if location else label(f"Temp. sonde {slot}", f"Probe {slot} temp.")
        humidity_name = probe_name if location else label(f"Hum. sonde {slot}", f"Probe {slot} humid.")
        probe_cards.extend((
            tile(temp_field, temperature_name, "mdi:thermometer", "orange", optional_reading=True),
            tile(f"hum{slot}", humidity_name, "mdi:water-percent", "cyan", optional_reading=True),
        ))
    combined_series = [
        {
            "entity": entity, "name": name, "color": color, "axis": axis,
            **({"area": True} if entity == caisson.get("tempext") else {}),
        }
        for entity, name, color, axis in [
            (caisson.get("tempext"), label("Extérieur", "Outdoor"), "#27824a", "temperature"),
            (assistant.get("temp"), label("Intérieur", "Indoor"), "#cf701b", "temperature"),
            *((entity, name, color, "temperature") for entity, name, color in probe_series),
            (caisson.get("debas"), label("Débit d’air", "Airflow"), "#21a5d6", "airflow"),
        ]
        if entity
    ]
    graphs = section(
        label("Graphiques", "Charts"), "mdi:chart-line", "#997ce2",
        {
            "type": "custom:purevent-history-chart",
            "title": label("Débit et températures · 24 h", "Airflow and temperatures · 24 h"),
            "hours_to_show": 24,
            "entities": combined_series,
            "grid_options": {"columns": "full", "rows": "auto"},
        } if combined_series else None,
        {
            "type": "history-graph",
            "title": f"{heating_name} · {label('7 jours', '7 days')}",
            "hours_to_show": 24 * 7,
            "entities": [{"entity": heating_series, "name": heating_name, "color": "#e8733b"}],
            "grid_options": {"columns": "full", "rows": 4},
        } if heating_series else None,
    )
    if controls and readings:
        controls["cards"].extend(readings["cards"])
    heating = section(
        label("Consignes de chauffe", "Heating setpoints"), "mdi:radiator", "#dc944e",
        tile("tempcelec", label("Préchauffage électrique", "Electric preheating"), "mdi:radiator", "orange", columns=12, command="select"),
        tile("tempchydror", label("Consigne Hydro’R", "Hydro’R setpoint"), "mdi:thermometer-water", "orange", columns=12, command="select"),
        tile("tempmsouffl", label("Température max. de soufflage", "Maximum supply temperature"), "mdi:thermometer-high", "orange", columns=12, command="number"),
    )
    probes = section(
        label("Sondes du caisson", "Unit probes"), "mdi:thermometer-lines", "#dc944e",
        *probe_cards,
    )
    caisson_error = caisson.get("caisson_error")
    error_sensors = [caisson[key] for key in ("cerr1", "cerr2") if key in caisson]
    error_alert = None
    if caisson_error:
        error_alert = {
            "type": "markdown",
            "content": label(
                f"**Défaut signalé par le caisson.** Codes actifs : {{{{ (state_attr('{caisson_error}', 'codes_erreur') or []) | join(', ') }}}}.",
                f"**Unit fault reported.** Active codes: {{{{ (state_attr('{caisson_error}', 'codes_erreur') or []) | join(', ') }}}}.",
            ),
            "visibility": [
                {"condition": "state", "entity": caisson_error, "state": "on"},
            ],
            "grid_options": {"columns": "full", "rows": "auto"},
        }
    elif error_sensors:
        codes_expr = " + ".join(
            f"([states('{entity}')] if states('{entity}') not in ('255', '255.0', 'unknown', 'unavailable') else [])"
            for entity in error_sensors
        )
        error_alert = {
            "type": "markdown",
            "content": label(
                f"**Défaut signalé par le caisson.** Codes actifs : {{{{ ({codes_expr}) | join(', ') }}}}.",
                f"**Unit fault reported.** Active codes: {{{{ ({codes_expr}) | join(', ') }}}}.",
            ),
            "visibility": [
                {
                    "condition": "or",
                    "conditions": [
                        {
                            "condition": "state",
                            "entity": entity,
                            "state_not": ["255", "255.0", "unknown", "unavailable"],
                        }
                        for entity in error_sensors
                    ],
                }
            ],
            "grid_options": {"columns": "full", "rows": "auto"},
        }

    filter_section = section(
        label("Filtre et entretien", "Filter and maintenance"), "mdi:air-filter", "#39ae94",
        error_alert,
        filter_card(compact=False),
        {
            "type": "custom:purevent-service-age",
            "entity": caisson["dfonc"],
            "grid_options": {"columns": 6, "rows": 1},
        } if "dfonc" in caisson else None,
        tile("cvitm", label("Vitesse moteur", "Motor speed"), "mdi:speedometer", "teal", optional_reading=True),
    )
    radio = section(
        label("Liaison EnOcean", "EnOcean connection"), "mdi:access-point", "#7789ee",
        tile("last_data_received", label("Dernières données reçues", "Last data received"), "mdi:clock-outline", "blue", columns=12),
        tile("rssi", label("Signal du caisson", "Unit signal"), "mdi:signal", "blue"),
        tile("batt", label("Pile Assistant", "Assistant battery"), "mdi:battery", "teal", indoor=True),
        tile("refresh_data", label("Actualiser les données", "Refresh data"), "mdi:refresh", "blue", columns=12, command="refresh"),
    )
    views = [
        view("pilotage", label("Pilotage", "Controls"), "mdi:fan", [controls or readings, graphs]),
        view("chauffe", label("Chauffe et sondes", "Heating and probes"), "mdi:radiator", [heating, probes]),
        view("entretien", label("Entretien", "Maintenance"), "mdi:air-filter", [filter_section, radio]),
    ]
    return {"title": DASHBOARD_TITLE, "views": [panel for panel in views if panel["sections"]]}
