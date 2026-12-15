#!/usr/bin/env python3
"""Check syntax, packaging, local links and common accidental private data."""

import ast
import json
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = [
    re.compile(r"/" r"Users/[^/\s]+/"),
    re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"\b(?:ghp_|github_pat_)[A-Za-z0-9_]{20,}\b"),
    re.compile(r"-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----"),
]


def main():
    failures = []
    count = 0
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(p in path.relative_to(ROOT).parts for p in (".git", ".venv", "__pycache__", "dist", ".ruff_cache")):
            continue
        if path.name.endswith((".local.json", ".local.yaml", ".local.yml")):
            continue
        relative = str(path.relative_to(ROOT))
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            failures.append(f"{relative}: fichier binaire à examiner manuellement")
            continue
        count += 1
        try:
            if path.suffix == ".py":
                ast.parse(text, filename=relative)
            elif path.suffix == ".json":
                json.loads(text)
            elif path.suffix in (".yaml", ".yml"):
                yaml.safe_load(text)
        except (SyntaxError, ValueError, yaml.YAMLError) as exc:
            failures.append(f"{relative}: {exc}")
        for pattern in PATTERNS:
            if pattern.search(text):
                failures.append(f"{relative}: motif potentiellement privé")
        if path.suffix == ".md":
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if target.startswith(("https://", "http://", "#")):
                    continue
                if not (path.parent / target.split("#")[0]).exists():
                    failures.append(f"{relative}: lien local introuvable {target}")
    manifest = json.loads((ROOT / "custom_components/enocean/manifest.json").read_text())
    if manifest["domain"] != "enocean" or manifest["requirements"] != ["enocean-extended==1.1.1"]:
        failures.append("Le domaine ou la dépendance diffère du socle documenté.")
    const_text = (ROOT / "custom_components/enocean/const.py").read_text()
    version_match = re.search(r'^INTEGRATION_VERSION\s*=\s*"([^"]+)"', const_text, re.MULTILINE)
    if not version_match or version_match.group(1) != manifest["version"]:
        failures.append("INTEGRATION_VERSION dans const.py ne correspond pas à manifest.json.")
    for tr_path in (ROOT / "custom_components/enocean").glob("**/strings.json"):
        if "[%key:" in tr_path.read_text():
            failures.append(f"{tr_path.relative_to(ROOT)}: macro [%key:...] non résolue dans une intégration custom.")
    for tr_path in (ROOT / "custom_components/enocean/translations").glob("*.json"):
        if "[%key:" in tr_path.read_text():
            failures.append(f"{tr_path.relative_to(ROOT)}: macro [%key:...] non résolue dans une intégration custom.")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"{count} fichiers contrôlés : syntaxe, liens et détection de données privées courantes OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
