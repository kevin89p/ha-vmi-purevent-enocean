#!/usr/bin/env python3
"""Generate a local dashboard from an anonymized JSON template."""

import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def normalize_radio_id(value: str) -> str:
    """Accept eight hex digits or four consistently separated hex bytes."""
    value = value.strip()
    if re.fullmatch(r"[0-9a-fA-F]{8}", value):
        compact = value.lower()
    elif re.fullmatch(r"[0-9a-fA-F]{2}([:_-])[0-9a-fA-F]{2}\1[0-9a-fA-F]{2}\1[0-9a-fA-F]{2}", value):
        compact = re.sub(r"[:_-]", "", value).lower()
    else:
        raise ValueError("L’identifiant doit contenir exactement quatre octets hexadécimaux.")
    return "_".join(compact[i:i + 2] for i in range(0, 8, 2))


def render(template, vmi_id: str, assistant_id: str):
    """Replace tokens in the serialized template, preserving its JSON shape."""
    vmi = normalize_radio_id(vmi_id)
    assistant = normalize_radio_id(assistant_id)
    if vmi == assistant:
        raise ValueError("Le caisson et l’Assistant doivent avoir des identifiants distincts.")
    text = json.dumps(template, ensure_ascii=False)
    return json.loads(text.replace("__VMI_ID__", vmi).replace("__ASSISTANT_ID__", assistant))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vmi-id", required=True)
    parser.add_argument("--assistant-id", required=True)
    parser.add_argument("--template", type=Path, default=ROOT / "examples/dashboard.template.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.name.endswith(".local.json"):
        parser.error("Utilisez un nom finissant par .local.json pour éviter de publier vos identifiants.")
    try:
        result = render(json.loads(args.template.read_text()), args.vmi_id, args.assistant_id)
    except ValueError as exc:
        parser.error(str(exc))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("Tableau généré localement. Vérifiez les noms d’entités avant de l’utiliser dans HA.")


if __name__ == "__main__":
    main()
